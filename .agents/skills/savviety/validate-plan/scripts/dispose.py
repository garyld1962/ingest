#!/usr/bin/env python3
"""List the Findings of a finished run for the engineer, record the engineer's decisions, and sign the run.

A frozen Run Receipt states how many Findings wait for a decision; this
script is where the engineer makes them. ``list`` prints every Finding,
grouped and ordered so the ones that cite a requirement come first, and
``decide`` appends one decision to ``<run-dir>/decisions.json``. The receipt
is read and never written: it is the run's evidence, and a decision is the
engineer's, so the two are kept in separate files and the decisions file
records the digest of the receipt it was opened against.

A decision to fix is not the end of a Finding. ``round`` starts a repair
round on a later commit: it runs every required check again, keeps that
evidence beside the first, and carries forward what is still open.
``recheck`` records whether a requested fix worked, ``add`` records a fault
the second review found, ``reviewed`` records that the changed files were
read again, and ``sign`` records the engineer's signature on the round.
:func:`acceptance` holds the one rule for when a run is accepted;
``validate_receipt.py --run-dir`` prints its result.

The script starts no model and no agent; it runs only ``git`` and
``verify.py``. A mark a model left on a Finding (dismissed, duplicate,
accepted in advance, reported fixed) is printed as a suggestion and settles
nothing. Which Findings need no decision is not judged here:
:func:`validate_receipt.auto_resolved` holds that one rule for the receipt writer,
the validator and this script, and a round's gates are judged by
:func:`verify.judge_gates`, as the receipt's are.

A Finding the run's judges auto-resolved needs no decision but takes one: the
engineer may overrule a judge (:func:`overrulable`). From that decision on
the Finding is read everywhere as one that needs a decision, and the frozen
receipt's ``pending_decisions`` still says what the run left.

The contract is ``references/decisions.md``. Serves the Closed Decisions
"Decisions file", "Auto-resolved without a decision", "`dispose.py` starts
nothing", "Repair rounds keep the first round's obligations", "Signature"
and "`ACCEPTED`" of docs/plans/2026-12-04-pipeline-fix-phase-1/plan.md.
"""
from __future__ import annotations

import argparse
from collections.abc import Iterator
import contextlib
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from validate_plan import frontmatter, mapping, outside_fences, parse_plan
from validate_receipt import evidence_errors, timestamp_ok, REPORT_KEYS, answered_by_fix, is_check, set_aside, auto_resolved
from verify import REPO_KINDS, judge_gates, public_evidence, signed

from workflow_schema import RECEIPT_VERSIONS, SEVERITIES, VERSION, nonempty, read_receipt, read_rounds, receipt_view

DECISIONS = ("waive", "fix", "dismiss")
"""The three decisions: take the Finding as it is, ask for a repair, or say it is not a fault."""

RESULTS = ("fixed", "still_present")
"""The two results of a re-check of a requested fix."""

COUNT_OF = {"waive": "waived", "fix": "fix_requested", "dismiss": "dismissed"}
"""The name of the count each decision adds to in the ``counts`` of ``list``."""

GROUPS = (("requirements", "Findings that cite a requirement"),
          ("failing_test", "Findings with a failing test"),
          ("other", "Other findings"))
"""The three groups of Findings that need a decision, as (key, heading), in the order they are listed."""

AUTO_RESOLVED_HEADING = "Auto-resolved, no decision needed"
"""The heading of the Findings that need no decision, which come last."""

ISSUES_DIR = "docs/issues/"
"""The Issue Log's folder: with the run folder, the only place a commit after the candidate may change."""

PRD_REPORT = re.compile(r"prd-acceptance-r([0-9]+)\.json")
"""The file name of a PRD acceptance Review Report in a run's ``reports/``; the group is its round."""

CRITERIA_HEADING = re.compile(r"(#{1,6})\s+Acceptance Criteria\s*", re.IGNORECASE)
"""A PRD's "Acceptance Criteria" heading; the group gives its level."""

HEADING = re.compile(r"(#{1,6})\s")
"""The start of any Markdown heading; the group gives its level."""

CHECKBOX = re.compile(r"\s*[-*]\s+\[[ xX]\]")
"""The start of a checkbox list item, ticked or not."""

ADDED_ID = re.compile(r"R([0-9]+)-([0-9]+)")
"""The id of a finding a later round added: its round, then its number in that round."""


class Refused(Exception):
    """A request the script will not carry out; nothing was written when it is raised."""


def now() -> str:
    """Returns the current UTC time in the form the Run Receipt uses for its timestamps."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_atomic(path: Path, text: str) -> None:
    """Writes ``text`` to ``path`` through a temporary file and a rename, as ``run_receipt.py`` does.

    A reader therefore sees the old decisions file or the new one, never a
    half-written one.
    """
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def git(root: Path, *args: str) -> str | None:
    """Returns the trimmed output of ``git`` run in ``root``, or None when the command fails."""
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if done.returncode:
        return None
    return done.stdout if "-z" in args else done.stdout.strip()


def repo_root(run_dir: Path) -> Path:
    """Returns the root of the repository that holds the run folder, or the working directory when git gives none.

    The receipt's ``plan`` path and a plan's ``source_prd`` are relative to
    the repo root. Finding the root from the run folder lets a command run
    from any folder of the checkout read them.
    """
    top = git(run_dir, "rev-parse", "--show-toplevel")
    return Path(top) if top else Path.cwd()


def target_revision(root: Path, branch: object) -> str | None:
    """Returns the commit the target branch points at now, or None when there is no such branch."""
    if not isinstance(branch, str) or not branch:
        return None
    return git(root, "rev-parse", "--verify", "--quiet", f"{branch}^{{commit}}") or None


def own_paths(root: Path, run_dir: Path) -> list[str]:
    """Returns the repo-relative folders that hold the run's own documents: the run folder, when it is in the repo, and the Issue Log.

    They change after the candidate without changing the product: the
    decisions file, a round's evidence and the Issues a sync writes.
    """
    try:
        return [run_dir.resolve().relative_to(root.resolve()).as_posix() + "/", ISSUES_DIR]
    except ValueError:
        return [ISSUES_DIR]


def outside_run(root: Path, run_dir: Path, paths: list[str]) -> list[str]:
    """Returns the repo-relative ``paths`` that are neither in the run folder nor in the Issue Log."""
    own = tuple(own_paths(root, run_dir))
    return [p for p in paths if p and not p.startswith(own)]


@contextlib.contextmanager
def locked(run_dir: Path) -> Iterator[None]:
    """Holds an exclusive lock on the run for the length of the ``with`` block, so one command at a time reads and writes its decisions.

    Without it two commands could each read the file and the second write
    would drop the first one's change, or a decision could land in a round
    while it is being signed. The lock is taken on ``receipt.json``, opened
    for reading: every run has that file, it is never written, and no lock
    file is left in the run folder.
    """
    try:
        handle = open(run_dir / "receipt.json", "rb")
    except OSError as err:
        raise Refused(f"cannot read {run_dir / 'receipt.json'}: {err}") from err
    with handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def load_receipt(run_dir: Path) -> tuple[dict, str]:
    """Returns the run's frozen v4 or v5 receipt and the digest of its bytes.

    Raises :class:`Refused` for a receipt that cannot be read, is not schema
    version 4 or 5 or is not frozen. The format is not checked beyond what this
    script reads: ``validate_receipt.py`` does that, and running it here
    would make ``list`` fail on a receipt the engineer still needs to see.
    """
    path = run_dir / "receipt.json"
    try:
        raw = path.read_bytes()
        receipt = json.loads(raw)
    except (OSError, ValueError, RecursionError) as err:
        raise Refused(f"cannot read {path}: {err}") from err
    if not isinstance(receipt, dict):
        raise Refused(f"{path} is not a Run Receipt")
    if receipt.get("schema_version") not in RECEIPT_VERSIONS:
        raise Refused(f"the receipt is schema version {receipt.get('schema_version')!r}, expected 4 or 5")
    if not receipt.get("frozen_at"):
        raise Refused("the receipt is not frozen")
    findings = receipt.get("findings")
    if not isinstance(findings, list) or not all(isinstance(f, dict) and isinstance(f.get("id"), str) for f in findings):
        raise Refused(f"{path} has no list of Findings with ids")
    try:
        receipt = read_receipt(receipt)
    except ValueError as error:
        raise Refused(str(error)) from error
    return receipt, "sha256:" + hashlib.sha256(raw).hexdigest()


def new_file(receipt: dict, digest: str) -> dict:
    """Returns a decisions file for ``receipt`` with round 1 and no decision.

    Round 1 copies what the receipt was judged on (candidate, target and its
    revision) and the digest of the receipt itself, so a later reader can
    tell which evidence the decisions were made against. A value the receipt
    lacks is stored as ``null``.
    """
    target = receipt.get("target") if isinstance(receipt.get("target"), dict) else {}
    return {
        "v": VERSION,
        "schema_version": VERSION,
        "run_id": receipt.get("run_id"),
        "opened_at": now(),
        "rounds": [{
            "round": 1,
            "candidate": receipt.get("candidate"),
            "target": target.get("branch"),
            "target_revision": target.get("revision"),
            "evidence_digest": digest,
            "previous": None,
            "decisions": [],
        }],
    }


def load_decisions(run_dir: Path, receipt: dict, digest: str) -> tuple[dict, bool]:
    """Returns the run's decisions file and whether it is new, that is, not yet on disk.

    Raises :class:`Refused` for a file that cannot be read, has an incompatible version,
    names another run, or was opened against a receipt whose bytes have
    since changed. The last two would attach the engineer's decisions to
    evidence the engineer did not see.
    """
    path = run_dir / "decisions.json"
    if not path.exists():
        return new_file(receipt, digest), True
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError, RecursionError) as err:
        raise Refused(f"cannot read {path}: {err}") from err
    rounds = doc.get("rounds") if isinstance(doc, dict) else None
    version = receipt["schema_version"]
    allowed = (1, 4) if version == 4 else (VERSION,)
    if (not isinstance(rounds, list) or not rounds or doc.get("v") not in allowed
            or doc.get("schema_version", version) != version
            or not all(isinstance(r, dict) and isinstance(r.get("decisions"), list) for r in rounds)):
        raise Refused(f"{path} is not a compatible decisions file")
    if doc.get("run_id") != receipt.get("run_id"):
        raise Refused(f"{path} belongs to run {doc.get('run_id')!r}, not {receipt.get('run_id')!r}")
    if rounds[0].get("evidence_digest") != digest:
        raise Refused(f"receipt.json has changed since {path} was opened")
    try:
        read_rounds(rounds, version)
    except (ValueError, TypeError, AttributeError) as error:
        raise Refused(f"invalid decisions: {error}") from error
    return doc, False


def save(run_dir: Path, doc: dict) -> None:
    """Writes the decisions file ``doc`` to the run folder."""
    write_atomic(run_dir / "decisions.json", json.dumps(doc, indent=2) + "\n")
    if (run_dir / "context_graph.jsonld").exists():
        from context_graph import refresh
        refresh(run_dir)


@contextlib.contextmanager
def opened(run_dir: Path, *, reading=False) -> Iterator[tuple[dict, dict, bool]]:
    """Yields the run's receipt, its decisions file and whether that file is new, with the run locked.

    Every command works inside this block, so what it read is still what is
    on disk when it writes.
    """
    with locked(run_dir):
        receipt, digest = load_receipt(run_dir)
        doc, is_new = load_decisions(run_dir, receipt, digest)
        if not reading and receipt["schema_version"] != VERSION:
            raise Refused("schema v4 runs are read-only")
        yield receipt, doc, is_new


def unsigned(doc: dict) -> dict:
    """Returns the current round, the last one, or raises :class:`Refused` when it is signed.

    A signed round is never changed (Closed Decision "Repair rounds keep the
    first round's obligations"); ``round`` is the only way on from it.
    """
    current = doc["rounds"][-1]
    if current.get("signature"):
        raise Refused(f"round {current.get('round')} is signed; start the next round with `round`")
    return current


def named(value: str, what: str) -> str:
    """Returns ``value`` without surrounding spaces, or raises :class:`Refused` when nothing is left; ``what`` names it."""
    value = value.strip()
    if not value:
        raise Refused(f"{what} must not be empty")
    return value


def added_findings(doc: dict) -> list[dict]:
    """Returns the findings the rounds after the first added, oldest first."""
    return [f for entry in doc["rounds"] for f in entry.get("added") or [] if isinstance(f, dict)]


def overrulable(finding: dict, gates: object) -> bool:
    """Whether a auto-resolved Finding takes a decision all the same: one the run's judges auto-resolved, so one that carries ``judged``.

    A judge can grade a real fault too low or dismiss one that is real, and
    the engineer who sees that needs a way to say so (end-game plan, part
    B). A check that only the candidate's evidence auto-resolved is left out:
    there the proof is a command's exit code, and no judgement was made
    that an engineer could overrule.
    """
    return auto_resolved(finding, gates) and isinstance(finding.get("judged"), dict)


def needing(receipt: dict, doc: dict) -> dict[str, dict]:
    """Returns, by id, every finding that needs a decision: the receipt's pending and overruled Findings, then the added ones.

    Auto-resolved is judged with the receipt's ``gates`` in every round, so the
    set the receipt counted as ``pending_decisions`` never shrinks when a later
    round's gates pass. It grows only by an overruled Finding: one the
    judges auto-resolved that the decisions file holds a decision on. Every reader
    of what is open or decided comes through here, which is what keeps the
    list, the signature, ``ACCEPTED`` and the Run Report in step on it.
    """
    gates = receipt.get("gates")
    decided = {fid for entry in doc["rounds"] for decision in entry["decisions"] for fid in decision.get("ids", [])}
    found = {f["id"]: f for f in receipt["findings"]
             if not auto_resolved(f, gates) or (f["id"] in decided and overrulable(f, gates))}
    found.update({f["id"]: f for f in added_findings(doc)})
    return found


def standing(doc: dict) -> dict[str, dict]:
    """Returns, for each decided id, what stands: its latest ``decision``, the ``round`` it was made in and the latest ``recheck`` since.

    Every decision and re-check stays in the file; a later decision on an id
    replaces the earlier one only here, in what is read back. Inside a round
    the re-checks are read before the decisions: ``recheck`` refuses an id
    whose latest decision is not an earlier round's ``fix``, so a decision
    and a re-check of one id in one round can only be in that order.
    """
    latest = {}
    for entry in doc["rounds"]:
        for recheck in entry.get("rechecks") or []:
            if recheck.get("id") in latest:
                latest[recheck["id"]]["recheck"] = recheck
        for decision in entry["decisions"]:
            for fid in decision.get("ids", []):
                latest[fid] = {"decision": decision, "round": entry.get("round"), "recheck": None}
    return latest


def is_open(state: dict | None) -> bool:
    """Whether an id that needs a decision is still open, given what stands for it.

    It is open with no decision, and with a ``fix`` whose latest re-check in
    a later round is not ``fixed``. A decision made after a ``still_present``
    re-check closes it or, when it is another ``fix``, opens it for the next
    round's re-check.
    """
    if not state:
        return True
    if state["decision"].get("decision") != "fix":
        return False
    return not state["recheck"] or state["recheck"].get("result") != "fixed"


def open_ids(receipt: dict, doc: dict) -> list[str]:
    """Returns the ids that are open, in the order ``list`` shows findings inside a group."""
    latest = standing(doc)
    need = needing(receipt, doc)
    return sorted((fid for fid in need if is_open(latest.get(fid))), key=lambda fid: order(need[fid]))


def round_gates(receipt: dict, entry: dict) -> tuple[object, list]:
    """Returns the gates a round was judged to have and its failures: the receipt's for round 1, the round's own after."""
    source = receipt if entry.get("round") == 1 else entry
    return source.get("gates"), source.get("gate_failures") or []


def last_cause(finding: dict) -> str:
    """Returns the cause of the Finding's last history entry, or an empty string when it has none."""
    history = finding.get("history")
    last = history[-1] if isinstance(history, list) and history and isinstance(history[-1], dict) else {}
    return str(last.get("cause") or "")


def suggestion(finding: dict) -> dict | None:
    """Returns the mark a model left on a Finding that needs a decision, as ``kind`` and ``text``, or None.

    The mark is shown to the engineer and decides nothing. A dismissed or
    duplicate mark gives the Triage Judge's ``disposition_reason``, or the last
    history cause when the receipt holds no reason; a state mark gives the
    last history cause. A dismissed or duplicate Finding has the state
    Recorded, so a Finding has at most one mark. A Verified check on a run
    whose gates failed gets none: the verifier script marked it, not a
    model, and the listed gate failures say why it is not auto-resolved.
    """
    reason = finding.get("disposition_reason") or last_cause(finding)
    if finding.get("disposition") == "dismissed":
        return {"kind": "dismissal", "text": f"Suggested dismissal: {reason}"}
    if finding.get("disposition") == "duplicate":
        return {"kind": "duplicate", "text": f"Suggested duplicate of {finding.get('duplicate_of')}: {reason}"}
    if finding.get("state") == "Accepted risk":
        return {"kind": "accepted_in_advance", "text": f"Accepted in advance: {last_cause(finding)}"}
    if finding.get("state") == "Verified" and not is_check(finding):
        return {"kind": "reported_fixed", "text": f"Reported fixed: {last_cause(finding)}"}
    return None


def judged_mark(finding: dict) -> dict | None:
    """Returns what a step-script run's judging decided of a Finding, or None for one no judge read.

    ``as`` is how the run left it (``dismissed``, ``duplicate``,
    ``deferred``, ``needs_decision`` or ``fixed``) and is absent when the run
    left no such mark; ``outcome`` is the judge's own word. ``reason`` is
    chosen as the Run Report chooses it: for a fix the last history cause,
    which names the commit and the proof, and otherwise the run's reason for
    the mark or the judge's.

    It is kept apart from :func:`suggestion` because the two are read
    differently. A suggestion is one model's word and settles nothing. A
    judged mark auto-resolved the Finding, so on an overruled Finding it is what
    the engineer disagreed with, and calling it "Suggested" or "Reported
    fixed" would hide that a proof or a judge stood behind it.
    """
    judged = finding.get("judged")
    if not isinstance(judged, dict):
        return None
    fixed = finding.get("state") == "Verified"
    kind = "fixed" if fixed else finding.get("disposition")
    out = {"as": kind} if kind else {}
    out["outcome"] = judged.get("outcome")
    out["reason"] = last_cause(finding) if fixed else finding.get("disposition_reason") or judged.get("reason")
    if kind == "duplicate":
        out["duplicate_of"] = finding.get("duplicate_of")
    return out


def shown(finding: dict, state: dict | None, is_auto_resolved: bool) -> dict:
    """Returns what ``list`` shows of one finding: its fields, its suggestion or judged mark, and the decision and re-check that stand.

    An auto-resolved Finding carries no suggestion: its Verified state is proved by
    the candidate's evidence, not reported by a model. Nor does a Finding
    the judges read, auto-resolved or overruled: it carries ``judged``
    (:func:`judged_mark`). An added finding has
    no fingerprint, so its file is its own and its rule and evidence are
    ``null``; ``added`` says which round raised it and who recorded it.
    """
    fingerprint = finding.get("fingerprint") if isinstance(finding.get("fingerprint"), dict) else {}
    out = {"id": finding["id"], "severity": finding.get("severity"),
           "file": fingerprint.get("file", finding.get("file")), "rule": fingerprint.get("rule"),
           "summary": finding.get("summary"), "evidence": finding.get("evidence")}
    for key in ("requirement_ids", "quote", "failing_test"):
        if finding.get(key):
            out[key] = finding[key]
    match = ADDED_ID.fullmatch(finding["id"])
    if match and "fingerprint" not in finding:
        out["added"] = {"round": int(match[1]), "by": finding.get("by"), "at": finding.get("at")}
    verdict = judged_mark(finding)
    mark = None if is_auto_resolved or verdict else suggestion(finding)
    if verdict:
        out["judged"] = verdict
    if mark:
        out["suggestion"] = mark
    if state:
        out["decision"] = {key: state["decision"].get(key) for key in ("decision", "reason", "by", "at")}
        if state["recheck"]:
            out["recheck"] = {key: state["recheck"].get(key) for key in ("result", "evidence", "by", "at")}
    if not is_auto_resolved:
        out["open"] = is_open(state)
    return out


def order(entry: dict) -> tuple[int, int, int]:
    """Returns the sort key of a finding inside its group: severity, then receipt Findings before added ones, then the number.

    A receipt Finding sorts by the number in its id. An added finding comes
    after the receipt's of the same severity, by its round and then its
    number, so a list keeps its order when a round adds to it.
    """
    severity = entry.get("severity")
    rank = SEVERITIES.index(severity) if severity in SEVERITIES else len(SEVERITIES)
    match = ADDED_ID.fullmatch(entry["id"])
    if match:
        return rank, int(match[1]), int(match[2])
    numbers = re.findall(r"[0-9]+", entry["id"])
    return rank, 0, int(numbers[-1]) if numbers else 0


def group_of(entry: dict) -> str:
    """Returns the key of the group a shown finding belongs to; one that cites a requirement is in the first even with a failing test."""
    if entry.get("requirement_ids"):
        return "requirements"
    return "failing_test" if entry.get("failing_test") else "other"


def checked_criteria(run_dir: Path) -> list | None:
    """Returns the entries the PRD acceptance reviewer lists as inspected, or None when none is recorded.

    They are the ``inspected`` list of the PRD acceptance report with the
    highest round number in the run's ``reports/``. The list is the
    reviewer's own account and nothing checks it against the PRD. It is not
    only criterion ids: run 5's reviewer listed 36 criteria it numbered
    itself and 8 commands and paths, so the entries are shown as entries and
    never called criteria checked.
    """
    rounds = {}
    reports = run_dir / "reports"
    for path in reports.iterdir() if reports.is_dir() else []:
        match = PRD_REPORT.fullmatch(path.name)
        if match:
            rounds[int(match[1])] = path
    if not rounds:
        return None
    try:
        report = json.loads(rounds[max(rounds)].read_text())
    except (OSError, ValueError, RecursionError):
        return None
    inspected = report.get("inspected") if isinstance(report, dict) else None
    return inspected if isinstance(inspected, list) else None


def prd_criteria(receipt: dict, root: Path) -> int | None:
    """Returns the number of checkboxes under the "Acceptance Criteria" headings of the run's PRD, or None when not found.

    The PRD is the ``source_prd`` of the plan at the receipt's ``plan`` path;
    both paths are relative to ``root``, the repo root. A section runs from
    its heading to the next heading of the same or a higher level, and the
    sections of a PRD with several such headings are added up. A line inside
    a fenced code block is an example, so it is neither a heading nor a
    criterion. A PRD with no such heading gives None, not 0: the script
    found no list to count.
    """
    plan = receipt.get("plan")
    if not isinstance(plan, str) or not plan:
        return None
    index = root / plan / "plan.md" if (root / plan).is_dir() else root / plan
    try:
        split = frontmatter(index.read_text(encoding="utf-8-sig").splitlines(), [])
        source = mapping(split[0], "frontmatter", []).get("source_prd") if split else None
        if not isinstance(source, str) or not source:
            return None
        lines = (root / source).read_text(encoding="utf-8-sig").splitlines()
    except (OSError, ValueError):
        return None
    count, level, found = 0, None, False
    for number in outside_fences(lines):
        line = lines[number]
        heading = HEADING.match(line)
        if heading:
            criteria = CRITERIA_HEADING.fullmatch(line)
            if criteria:
                level, found = len(criteria[1]), True
            elif level is not None and len(heading[1]) <= level:
                level = None
        elif level is not None and CHECKBOX.match(line):
            count += 1
    return count if found else None


def not_built(receipt: dict) -> list[dict]:
    """Returns the tasks the run did not build, in the order the receipt records them.

    One entry for each task with status ``parked`` or ``blocked``:
    ``task`` and ``status``, with ``question`` and ``looked`` for a task
    whose Implementer asked, ``waits_on`` for one that depends on a task that
    asked, or ``failure`` for one that failed. A task parked on a report
    carries what its task record says of the report (``report_kind``,
    ``judged``, ``finding``), and ``answered_by: "fix"`` when the run fixed
    the fault with a proof, so that the engineer is not asked what the run
    has already mended. It reads the frozen receipt
    and nothing else, because the run database may be gone by the time the
    engineer reads the list or the Run Report.
    """
    tasks = receipt.get("tasks") if isinstance(receipt.get("tasks"), list) else []
    fixed = set(answered_by_fix(receipt))
    return [{"task": task.get("id"), "status": task["status"],
             **{key: task[key] for key in (("failure",) if task["status"] == "blocked" else
                                           ("question", "looked", "waits_on", *REPORT_KEYS)) if key in task},
             **({"answered_by": "fix"} if task.get("id") in fixed else {}),
             # The ref `run.py` points at what the branch held before it parked the task. Its name is made from the
             # run and the task alone, so the frozen receipt needs no field for it.
             **({"kept_ref": f"refs/savviety/parked/{receipt.get('run_id')}-{task.get('id')}"}
                if task["status"] == "parked" and "question" in task else {})}
            for task in tasks if isinstance(task, dict) and task.get("status") in ("parked", "blocked")]


def not_built_line(entry: dict) -> str:
    """Returns one task of :func:`not_built` as a sentence, without markup: what it asks, waits on or failed with."""
    if entry["status"] == "blocked":
        return f"failed: {entry.get('failure', '')}"
    if "question" in entry:
        judged = entry["judged"] if isinstance(entry.get("judged"), dict) else None
        spec_ref = str(judged.get("spec_ref") or "") if judged else ""
        return (f"asks: {entry['question']} Looked in: {', '.join(entry.get('looked') or [])}."
                + (f" A judge read it: {str(judged.get('why') or '').rstrip('.')}"
                   f"{f' ({spec_ref})' if spec_ref else ''}." if judged else "")
                + (f" It is finding {entry['finding']} of this run." if entry.get("finding") else "")
                + (" The run fixed it and proved the fix, so the follow-on run builds this task with no answer."
                   if entry.get("answered_by") else "")
                + (f" What the branch held before the park is kept at {entry['kept_ref']}, in the clone that ran it."
                   if entry.get("kept_ref") else ""))
    waits_on = entry.get("waits_on") or []
    return f"waits on {'task' if len(waits_on) == 1 else 'tasks'} {', '.join(str(i) for i in waits_on)}."


def round_summary(receipt: dict, entry: dict) -> dict:
    """Returns what ``list`` shows of one round: its fields without the decisions, re-checks and added findings, which the findings show.

    Round 1 has no gates of its own, so the receipt's are filled in.
    """
    out = {key: value for key, value in entry.items() if key not in ("decisions", "rechecks", "added")}
    out["gates"], out["gate_failures"] = round_gates(receipt, entry)
    return out


def build_list(receipt: dict, doc: dict, run_dir: Path, root: Path) -> dict:
    """Returns everything ``list`` prints, as the object ``--format json`` gives.

    The Markdown form is rendered from this object, so the two formats
    cannot disagree. ``facts`` gives the gates, candidate and gate failures
    of the current round, since that is the round the engineer signs.
    """
    current = doc["rounds"][-1]
    latest = standing(doc)
    need = needing(receipt, doc)
    carried = set(current.get("carried") or [])
    groups = {key: [] for key, _ in GROUPS}
    done = []
    counts = dict.fromkeys(("shown", "auto_resolved", "to_decide", "decided", "waived", "fix_requested", "dismissed",
                            "fixed", "open", "overruled", "suggested_duplicates", "suggested_dismissals",
                            "reported_fixed"), 0)
    of_kind = {"duplicate": "suggested_duplicates", "dismissal": "suggested_dismissals",
               "reported_fixed": "reported_fixed"}
    for finding in receipt["findings"] + added_findings(doc):
        counts["shown"] += 1
        if finding["id"] not in need:
            counts["auto_resolved"] += 1
            done.append(shown(finding, None, True))
            continue
        entry = shown(finding, latest.get(finding["id"]), False)
        counts["overruled"] += overrulable(finding, receipt.get("gates"))
        if finding["id"] in carried:
            entry["carried"] = True
        groups[group_of(entry)].append(entry)
        if "decision" in entry:
            counts["decided"] += 1
            counts[COUNT_OF[entry["decision"]["decision"]]] += 1
            if entry["decision"]["decision"] == "fix" and not entry["open"]:
                counts["fixed"] += 1
        else:
            counts["to_decide"] += 1
        counts["open"] += entry["open"]
        kind = entry.get("suggestion", {}).get("kind")
        if kind in of_kind:
            counts[of_kind[kind]] += 1
    gates, failures = round_gates(receipt, current)
    signature = current.get("signature") if isinstance(current.get("signature"), dict) else {}
    facts = {
        "run_id": receipt.get("run_id"),
        "terminal_state": receipt.get("terminal_state"),
        "gates": gates,
        "candidate": current.get("candidate"),
        "gate_failures": failures,
        "pending_decisions": receipt.get("pending_decisions"),
        "incomplete_tasks": receipt.get("incomplete_tasks") or [],
        "incomplete_task_details": not_built(receipt),
        "checked_criteria": checked_criteria(run_dir),
        "prd_criteria_count": prd_criteria(receipt, root),
        # The run whose parked tasks this one built. Its findings and the decisions on them are in its own folder.
        **({"follows": receipt["follows"]} if receipt.get("follows") else {}),
        # Commits nobody's Implementer or Fixer made. The engineer reads them here because no check of the run
        # stood between them and the branch.
        **({"outside_commits": receipt["outside_commits"]} if receipt.get("outside_commits") else {}),
    }
    return {"facts": facts,
            "groups": [{"name": key, "title": title, "findings": sorted(groups[key], key=order)}
                       for key, title in GROUPS],
            "auto_resolved": sorted(done, key=order),
            "counts": counts,
            "round": current.get("round"),
            "rounds": [round_summary(receipt, entry) for entry in doc["rounds"]],
            "opened_at": doc.get("opened_at"),
            "signed_at": signature.get("at")}


def criteria_lines(facts: dict) -> list[str]:
    """Returns the header lines that put the PRD's count of criteria beside what the reviewer lists as inspected.

    The two are shown as they are and never compared: the PRD gives its
    criteria no ids, so no script can match one list to the other (plan,
    "Decision, 2026-12-04", point 2). The entries go on a line of
    their own so that a long list does not bury the two numbers.
    """
    count, checked = facts["prd_criteria_count"], facts["checked_criteria"]
    prd = "PRD criteria not found" if count is None else f"PRD lists {count} criteria"
    if checked is None:
        return [f"- **PRD criteria:** {prd}; inspected entries: none recorded."]
    lines = [f"- **PRD criteria:** {prd}; the reviewer lists {len(checked)} inspected entries."]
    if checked:
        lines.append(f"  - Inspected: {', '.join(str(c) for c in checked)}")
    return lines


def failure_line(failure: dict) -> str:
    """Returns one ``gate_failures`` entry as text: its reason, then the check that fell short."""
    if not isinstance(failure, dict):
        return str(failure)
    kind = f"{failure['kind']} " if failure.get("kind") else ""
    task = f" (task {failure['task']})" if failure.get("task") is not None else ""
    return f"{failure.get('reason')}: {kind}`{failure.get('command')}`{task}"


def round_lines(view: dict) -> list[str]:
    """Returns the header lines on the current round: its number and signature, what is open, and what must be read again.

    They follow the three facts because they say what still stands between
    this round and a signature.
    """
    current = view["rounds"][-1]
    signature = current.get("signature")
    signed = f"signed by {signature.get('by')} at {signature.get('at')}" if isinstance(signature, dict) else "not signed"
    still = [f["id"] for group in view["groups"] for f in sorted(group["findings"], key=order) if f["open"]]
    lines = [f"- **Round:** {view['round']}, {signed}.",
             f"- **Open:** {', '.join(still) or 'none'}."]
    if view["round"] != 1:
        counts = view["counts"]
        lines.append(f"- **Fixes:** {counts['fixed']} of {counts['fix_requested']} requested fixes confirmed by a re-check.")
        files = current.get("review_again") or []
        reviewed_by = current.get("reviewed")
        state = (f"reviewed by {reviewed_by.get('by')} at {reviewed_by.get('at')}" if isinstance(reviewed_by, dict)
                 else "not yet reviewed")
        lines.append(f"- **Review again:** {len(files)} files changed since round {current.get('previous')}, {state}.")
        lines += [f"  - `{path}`" for path in files]
    return lines


def finding_lines(entry: dict) -> list[str]:
    """Returns the Markdown lines of one shown finding: a heading, the summary, then a bullet for each other field it has."""
    rule = f" · {entry['rule']}" if entry.get("rule") else ""
    lines = [f"### {entry['id']} · {entry['severity']} · `{entry['file']}`{rule}", "", str(entry["summary"]), ""]
    if entry.get("evidence"):
        lines.append(f"- Evidence: {entry['evidence']}")
    if "added" in entry:
        lines.append(f"- Added in round {entry['added']['round']} by {entry['added']['by']}")
    if entry.get("carried"):
        lines.append("- Carried into this round")
    if "requirement_ids" in entry:
        lines.append(f"- Requirements: {', '.join(str(r) for r in entry['requirement_ids'])}")
    if "quote" in entry:
        lines.append(f"- Quote: {entry['quote']}")
    if "failing_test" in entry:
        lines.append(f"- Failing test: {entry['failing_test']}")
    if "suggestion" in entry:
        lines.append(f"- {entry['suggestion']['text']}")
    if "judged" in entry:
        j = entry["judged"]
        how = {"duplicate": f"duplicate of {j.get('duplicate_of')}", "needs_decision": "to need a decision"}.get(
            j.get("as"), j.get("as") or j["outcome"])
        lines.append(f"- Judged {how}: {j['reason']}")
    if "decision" in entry:
        d = entry["decision"]
        lines.append(f"- **Decision: {d['decision']}** by {d['by']} at {d['at']}: {d['reason']}")
    if "recheck" in entry:
        r = entry["recheck"]
        lines.append(f"- **Re-check: {r['result']}** by {r['by']} at {r['at']}: {r['evidence']}")
    return lines + [""]


def markdown(view: dict) -> str:
    """Returns the list as Markdown, written to be pasted into a pull request.

    The header states the three facts before any Finding, so a reader who
    stops there still knows whether the gates passed, how many Findings wait
    and which tasks are parked.
    """
    facts, counts = view["facts"], view["counts"]
    candidate = f"candidate `{facts['candidate']}`" if facts["candidate"] else "no candidate: the run recorded no evidence"
    lines = [f"# Findings of run `{facts['run_id']}`", "",
             f"- **Gates:** {facts['gates']} on {candidate}. The run ended {facts['terminal_state']}."]
    lines += [f"  - {failure_line(f)}" for f in facts["gate_failures"]]
    lines += [
        (f"- **Findings:** {counts['shown']} shown: {counts['auto_resolved']} auto-resolved, {counts['decided']} decided "
         f"({counts['waived']} waived, {counts['fix_requested']} to fix, {counts['dismissed']} dismissed), "
         f"{counts['to_decide']} still to decide."),
        f"- **Incomplete Tasks:** {', '.join(str(p) for p in facts['incomplete_tasks']) or 'none'}.",
    ]
    if facts.get("follows"):
        lines.append(f"- **Follows:** run `{facts['follows']}`, whose findings and decisions are in "
                     f"`docs/runs/{facts['follows']}/`.")
    for made in facts.get("outside_commits", []):
        lines.append(f"- **Made by hand between runs:** `{made['commit'][:7]}` {made['subject']} "
                     f"({', '.join(made['files']) or 'no files'}). No Implementer or Fixer made this commit.")
    lines += criteria_lines(facts) + round_lines(view) + [""]
    if facts["incomplete_task_details"]:
        # Before any Finding: a question waits on the engineer whatever he decides about the rest.
        lines += [f"## Incomplete Tasks ({len(facts['incomplete_task_details'])})", ""]
        lines += [f"- **Task {entry['task']}** {not_built_line(entry)}" for entry in facts["incomplete_task_details"]]
        lines += [""]
    sections = [(g["title"], g["findings"]) for g in view["groups"]] + [(AUTO_RESOLVED_HEADING, view["auto_resolved"])]
    for title, entries in sections:
        lines += [f"## {title} ({len(entries)})", ""]
        if not entries:
            lines += ["None.", ""]
        for entry in entries:
            lines += finding_lines(entry)
    return "\n".join(lines).rstrip("\n") + "\n"


def list_findings(run_dir: Path, fmt: str) -> str:
    """Returns the run's list in ``fmt`` (``md`` or ``json``), creating the decisions file when the run has none.

    The file is created here so that ``opened_at`` is the time the engineer
    first saw the list, which the plan's measure of deciding time starts
    from.
    """
    with opened(run_dir, reading=True) as (receipt, doc, is_new):
        if is_new and receipt["schema_version"] == VERSION:
            save(run_dir, doc)
        view = build_list(receipt, doc, run_dir, repo_root(run_dir))
    return json.dumps(view, indent=2) + "\n" if fmt == "json" else markdown(view)


def decide(run_dir: Path, ids: str, decision: str, reason: str, by: str) -> str:
    """Appends one decision on the comma-separated ``ids`` to the current round and returns a line that confirms it.

    Raises :class:`Refused`, having written nothing, for a signed round, an
    empty reason or name, no id, an id that is neither the receipt's nor an
    added finding's, and an id of a auto-resolved Finding that no judge auto-resolved
    (:func:`overrulable`). All of the ids are checked before the one write,
    so a decision is recorded for every id it names or for none.
    """
    with opened(run_dir) as (receipt, doc, _):
        current = unsigned(doc)
        decision = "waive" if decision == "accept" else decision
        if decision not in DECISIONS:
            raise Refused("unknown decision")
        reason, by = named(reason, "the reason"), named(by, "the name of who decides")
        wanted = list(dict.fromkeys(part.strip() for part in ids.split(",") if part.strip()))
        if not wanted:
            raise Refused("a decision needs at least one id")
        need = needing(receipt, doc)
        known = {f["id"]: f for f in receipt["findings"]}
        for fid in wanted:
            if fid not in need and not (fid in known and overrulable(known[fid], receipt.get("gates"))):
                raise Refused(f"{fid} is auto-resolved and takes no decision" if fid in known
                              else f"the run holds no finding {fid}")
        current["decisions"].append({"ids": wanted, "decision": decision, "reason": reason, "by": by, "at": now()})
        save(run_dir, doc)
        left = build_list(receipt, doc, run_dir, repo_root(run_dir))["counts"]["to_decide"]
    return f"recorded {decision} for {', '.join(wanted)}; {left} still to decide"


def checked_plan(receipt: dict) -> None:
    """Raises :class:`Refused` unless the plan at the receipt's ``plan`` path still has the receipt's ``plan_sha``.

    A round is judged against the receipt's stored ``required_checks``, and
    those were read from that plan. On a changed plan ``verify.py`` would
    run other checks than the stored list names. The working directory must
    be the repo root, as the plan parser reads the plan's own paths from it.
    """
    plan = receipt.get("plan")
    if not isinstance(plan, str) or not plan:
        raise Refused("the receipt names no plan")
    try:
        parsed = parse_plan(Path(plan), milestone_every=sys.maxsize)
    except (OSError, ValueError, KeyError, TypeError) as err:
        raise Refused(f"cannot read the plan at {plan}: {err}") from err
    if parsed["errors"]:
        raise Refused(f"the plan at {plan} does not validate: {parsed['errors'][0]}")
    if parsed["plan_sha"] != receipt.get("plan_sha"):
        raise Refused(f"the plan at {plan} has changed since the run: a round keeps the first round's obligations")


def run_checks(receipt: dict, root: Path, path: Path, head: str) -> dict:
    """Runs ``verify.py`` for every task and the launch's lint, build and test commands, saves the result to ``path`` and returns its evidence.

    ``verify.py`` is told to leave the run folder and the Issue Log out of
    its dirty check: a decision recorded in a tracked ``decisions.json``
    changes no code, and dirty evidence would meet no required check.
    Raises :class:`Refused`, and leaves no file, when ``verify.py`` could not
    run the checks or ``HEAD`` moved while they ran: such a file is evidence
    of nothing, and left in place it would block the round's number.
    """
    commands = (receipt.get("launch") or {}).get("commands") or {}
    args = [sys.executable, str(Path(__file__).with_name("verify.py")), "--plan", receipt["plan"], "--all-tasks",
            "--root", str(root)]
    for own in own_paths(root, path.parent.parent):
        args += ["--ignore-dirty", own]
    # Only a task recorded `parked`: a task that failed is under the receipt's `parked` too, and its checks stay.
    aside = set_aside(receipt)
    if aside:
        args += ["--without", ",".join(str(task) for task in aside)]
    for kind in REPO_KINDS:
        if commands.get(kind):
            args += [f"--{kind}", commands[kind]]
    done = subprocess.run(args, cwd=root, capture_output=True, text=True)
    try:
        evidence = json.loads(done.stdout)["evidence"]
        problem = evidence.get("error") or (evidence.get("commit") != head and "HEAD moved while the checks ran")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as err:
        evidence, problem = None, f"verify.py saved no result: {err}"
    if problem:
        path.unlink(missing_ok=True)
        raise Refused(f"the checks could not be run: {problem}")
    evidence = public_evidence(evidence)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, json.dumps(signed(evidence), indent=2) + "\n")
    return evidence


def start_round(run_dir: Path) -> str:
    """Starts the next round on ``HEAD``: runs every required check there, records the round and returns a line on its gates.

    Raises :class:`Refused`, having written nothing, for a run that did not
    end ``Success``, a changed plan, a ``HEAD`` that does not descend from
    the current candidate or is that candidate with the target unmoved, and
    uncommitted changes outside the run folder and the Issue Log. A file
    git does not track counts as such a change unless git ignores it: the
    checks would run with it present, and the commit does not hold it. The
    target's revision is read before the checks run, so a
    signature can later be refused when the target has moved since
    (Closed Decision "Signature"). Earlier rounds and their evidence are
    not touched.
    """
    with opened(run_dir) as (receipt, doc, _):
        root = repo_root(run_dir)
        os.chdir(root)  # the plan parser and verify.py read the plan's paths from the repo root
        if receipt.get("terminal_state") != "Success":
            raise Refused(f"the run ended {receipt.get('terminal_state')}: a run that did not finish is run again, not repaired")
        if not isinstance(receipt.get("required_checks"), list):
            raise Refused("the receipt stores no required checks")
        checked_plan(receipt)
        previous = doc["rounds"][-1]
        head = git(root, "rev-parse", "HEAD")
        if not head:
            raise Refused(f"cannot read HEAD of the repository at {root}")
        candidate = previous.get("candidate")
        if not candidate or git(root, "merge-base", "--is-ancestor", candidate, head) is None:
            raise Refused(f"HEAD {head} does not descend from the candidate of round {previous.get('round')}, {candidate}")
        revision = target_revision(root, doc["rounds"][0].get("target"))
        if head == candidate and revision == previous.get("target_revision"):
            raise Refused(f"round {previous.get('round')} already covers HEAD and the target has not moved")
        loose = ((git(root, "diff", "--name-only", "HEAD") or "").splitlines()
                 + (git(root, "ls-files", "--others", "--exclude-standard") or "").splitlines())
        dirty = outside_run(root, run_dir, loose)
        if dirty:
            raise Refused(f"uncommitted changes outside the run folder: {', '.join(dirty)}")
        number = len(doc["rounds"]) + 1
        name = f"rounds/{number}-evidence.json"
        path = run_dir / name
        if path.exists():
            raise Refused(f"{path} already exists and is not overwritten")
        evidence = run_checks(receipt, root, path, head)
        failures = judge_gates(receipt["required_checks"], [evidence])["failures"]
        changed = (git(root, "diff", "--name-only", candidate, head) or "").splitlines()
        entry = {
            "round": number,
            "candidate": head,
            "target": doc["rounds"][0].get("target"),
            "target_revision": revision,
            "evidence_file": name,
            "evidence_digest": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest(),
            "previous": previous.get("round"),
            "carried": open_ids(receipt, doc),
            "review_again": outside_run(root, run_dir, changed),
            "gates": "failed" if failures else "passed",
            "gate_failures": failures,
            "decisions": [],
            "added": [],
            "rechecks": [],
        }
        doc["rounds"].append(entry)
        save(run_dir, doc)
    lines = [(f"round {number} on {head}: gates {entry['gates']}; {len(entry['carried'])} carried; "
              f"{len(entry['review_again'])} files to review again")]
    return "\n".join(lines + [f"  {failure_line(f)}" for f in failures])


def add(run_dir: Path, file: str, severity: str, summary: str, by: str) -> str:
    """Adds a finding the second review raised to the current round, with the id ``R<round>-<n>``, and returns a line that names it.

    Raises :class:`Refused` in round 1, whose findings are the receipt's, and
    in a signed round.
    """
    with opened(run_dir) as (_, doc, _new):
        current = unsigned(doc)
        if current.get("round") == 1:
            raise Refused("round 1 holds the receipt's Findings; a finding is added in a later round")
        entries = current.setdefault("added", [])
        finding = {"id": f"R{current['round']}-{len(entries) + 1}", "file": named(file, "the file"), "severity": severity,
                   "summary": named(summary, "the summary"), "by": named(by, "the name of who adds it"), "at": now()}
        entries.append(finding)
        save(run_dir, doc)
    return f"added {finding['id']}; it needs a decision"


def reviewed(run_dir: Path, by: str) -> str:
    """Records that the current round's ``review_again`` files were reviewed again, and returns a line that confirms it.

    Raises :class:`Refused` in round 1, which has no such files, and in a
    signed round.
    """
    with opened(run_dir) as (_, doc, _new):
        current = unsigned(doc)
        if current.get("round") == 1:
            raise Refused("round 1 has no files to review again")
        current["reviewed"] = {"by": named(by, "the name of who reviewed"), "at": now()}
        save(run_dir, doc)
    return f"recorded the review of {len(current.get('review_again') or [])} files in round {current['round']}"


def recheck(run_dir: Path, fid: str, result: str, evidence: str, by: str) -> str:
    """Records a re-check of a requested fix in the current round, and returns a line that confirms it.

    Raises :class:`Refused` for a signed round, an id whose latest decision
    is not ``fix``, and a re-check in the round that requested the fix: a
    repair is checked on a new candidate, not on the one it was asked on.
    """
    with opened(run_dir) as (_, doc, _new):
        current = unsigned(doc)
        state = standing(doc).get(fid)
        if not state or state["decision"].get("decision") != "fix":
            raise Refused(f"the latest decision on {fid} is not fix")
        if state["round"] == current.get("round"):
            raise Refused(f"the fix of {fid} was requested in this round; re-check it in the next, on a new candidate")
        current.setdefault("rechecks", []).append({
            "id": fid, "result": result, "evidence": named(evidence, "the evidence"),
            "by": named(by, "the name of who re-checked"), "at": now()})
        save(run_dir, doc)
    return f"recorded {result} for {fid}"


def sign(run_dir: Path, by: str, parked: str | None) -> str:
    """Signs the current round and returns a line that confirms it, creating the decisions file for a run that has none.

    Raises :class:`Refused` when the round is signed, an id is open,
    ``parked`` is not exactly the receipt's parked ids, a round after the
    first is not reviewed, the round's gates did not pass, a round's
    evidence no longer gives what the round records, the round has no
    target revision, or the target branch has moved since the round's checks
    ran. The signature records a name and is not proof of identity (Closed
    Decision "Signature").
    """
    with opened(run_dir) as (receipt, doc, _):
        current = unsigned(doc)
        by = named(by, "the name of who signs")
        still = open_ids(receipt, doc)
        if still:
            raise Refused(f"{len(still)} open: {', '.join(still)}")
        held = receipt.get("incomplete_tasks") or []
        given = sorted(part.strip() for part in (parked or "").split(",") if part.strip())
        if given != sorted(str(p) for p in held):
            raise Refused(f"--incomplete-tasks must name exactly the incomplete tasks: {', '.join(str(p) for p in held) or 'none'}")
        if current.get("round") != 1 and not current.get("reviewed"):
            raise Refused("the files changed since the last round are not recorded as reviewed again")
        if round_gates(receipt, current)[0] != "passed":
            raise Refused(f"the gates of round {current.get('round')} did not pass")
        broken = round_reasons(receipt, doc, run_dir)
        if broken:
            raise Refused("; ".join(broken))
        if not current.get("target_revision"):
            raise Refused(f"round {current.get('round')} has no target revision")
        if target_revision(repo_root(run_dir), current.get("target")) != current["target_revision"]:
            raise Refused(f"the target branch {current.get('target')} moved after the checks ran; a new round is needed")
        current["signature"] = {"by": by, "at": now(), "candidate": current.get("candidate"),
                                "target": current.get("target"), "target_revision": current["target_revision"],
                                "incomplete_tasks": held}
        save(run_dir, doc)
    return f"signed round {current['round']} on {current.get('candidate')}"


def round_reasons(receipt: dict, doc: dict, run_dir: Path) -> list[str]:
    """Returns why the rounds of ``doc`` do not hold together as the record of this receipt; empty when they do.

    Round 1 must be the receipt's. Each later round must follow the one
    before it, its evidence file must have the digest the round records, and
    judging that file again against the receipt's ``required_checks`` must
    give the round's ``gates``. So a round cannot claim gates its evidence
    does not show, and the evidence cannot change after the round was made.
    """
    reasons = []
    first, target = doc["rounds"][0], receipt.get("target") if isinstance(receipt.get("target"), dict) else {}
    if (first.get("round"), first.get("candidate"), first.get("target"), first.get("target_revision")) != (
            1, receipt.get("candidate"), target.get("branch"), target.get("revision")):
        reasons.append("round 1 does not have the receipt's candidate and target")
    required = receipt.get("required_checks") if isinstance(receipt.get("required_checks"), list) else []
    if receipt.get("terminal_state") == "Success":
        if not receipt.get("evidence") or not isinstance(receipt.get("required_checks"), list):
            reasons.append("round 1 needs evidence and required checks")
        else:
            reasons += evidence_errors(receipt["evidence"])
    for position, entry in enumerate(doc["rounds"], 1):
        if (not nonempty(entry.get("target")) or entry["target"].startswith("-")
                or re.search(r"[\s~^:?*\[\\]", entry["target"])
                or any(not isinstance(entry.get(key), str)
                       or not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", entry[key])
                       or not entry[key].strip("0") for key in ("candidate", "target_revision"))):
            reasons.append(f"round {position} needs a candidate, target branch and target revision")
        signature = entry.get("signature")
        if signature is not None and (
                not isinstance(signature, dict) or not nonempty(signature.get("by"))
                or not timestamp_ok(signature.get("at"))
                or any(signature.get(k) != entry.get(k) for k in ("candidate", "target", "target_revision"))):
            reasons.append(f"invalid signature on round {position}")
    for position, entry in enumerate(doc["rounds"][1:], 2):
        label = f"round {position}"
        if entry.get("round") != position or entry.get("previous") != position - 1:
            reasons.append(f"{label} does not follow round {position - 1}")
        try:
            if entry.get("evidence_file") != f"rounds/{position}-evidence.json":
                raise ValueError("invalid evidence file name")
            raw = (run_dir / entry["evidence_file"]).read_bytes()
            evidence = json.loads(raw)["evidence"]
            invalid = evidence_errors([evidence], timed=False)
            if invalid:
                raise ValueError("; ".join(invalid))
            judged = judge_gates(required, [evidence])
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as err:
            reasons.append(f"{label}: its evidence cannot be read: {err}")
            continue
        if "sha256:" + hashlib.sha256(raw).hexdigest() != entry.get("evidence_digest"):
            reasons.append(f"{label}: its evidence changed after the round was made")
            continue
        if judged["candidate"] != entry.get("candidate"):
            reasons.append(f"{label}: its evidence is not of its candidate")
        if ("failed" if judged["failures"] else "passed") != entry.get("gates"):
            reasons.append(f"{label}: its evidence does not give the gates it records")
    return reasons


def git_reasons(doc: dict, run_dir: Path) -> list[str]:
    """Returns why the repository no longer matches the signed round; each reason says the signature is void.

    The offline rule trusts the files in the run folder. This one asks git
    whether the signed candidate is still what would merge: the candidates
    descend from one another, the last is in ``HEAD``, no commit after it
    touches the product, and the target is where it was signed.
    """
    void = "the signature is void: "
    top = git(run_dir, "rev-parse", "--show-toplevel")
    if not top:
        return [void + "cannot locate the repository"]
    root = Path(top)
    candidates = [entry.get("candidate") for entry in doc["rounds"]]
    reasons = []
    for position, (older, newer) in enumerate(zip(candidates, candidates[1:]), 2):
        if not older or not newer or git(root, "merge-base", "--is-ancestor", older, newer) is None:
            reasons.append(f"{void}the candidate of round {position} does not descend from round {position - 1}'s")
    last = candidates[-1]
    if not last or git(root, "merge-base", "--is-ancestor", last, "HEAD") is None:
        reasons.append(f"{void}the latest candidate is not in HEAD")
    else:
        # Show each merge against its first parent, but traverse every parent.
        touched = git(root, "log", "--diff-merges=first-parent", "--no-renames", "-z",
                      "--name-only", "--format=", f"{last}..HEAD", "--")
        if touched is None:
            return [void + "cannot inspect commits after the candidate"]
        product = sorted(set(outside_run(root, run_dir, touched.split("\0"))))
        if product:
            reasons.append(f"{void}a commit after the candidate changes {', '.join(product)}")
    current = doc["rounds"][-1]
    signature = current.get("signature") if isinstance(current.get("signature"), dict) else {}
    if not signature.get("target_revision") or (
            target_revision(root, current.get("target")) != signature["target_revision"]):
        reasons.append(f"{void}the target branch {current.get('target')} is not at the signed revision")
    return reasons


def acceptance(run_dir: Path, receipt: dict, use_git: bool = False) -> list[str]:
    """Returns the reasons a run with a decisions file is not accepted; an empty list means ``ACCEPTED``.

    The caller, ``validate_receipt.py --run-dir``, has already checked the
    receipt's format. A run is accepted only when it ended ``Success``, its
    rounds hold together (:func:`round_reasons`), and its latest round has
    passed gates, no open id, a recorded second review when it is not the
    first, and a signature on that round's candidate and target that names
    the receipt's incomplete tasks. ``use_git`` adds :func:`git_reasons`. The
    rule lives here, beside the commands that write the file, so that
    ``sign`` and the validator cannot come to read "open" differently.
    """
    _, reasons = checked_decisions(run_dir, receipt, use_git)
    return reasons


def checked_decisions(run_dir: Path, receipt: dict, use_git: bool) -> tuple[dict | None, list[str]]:
    """Return the exact decisions checked so the certificate never rereads a different signature."""
    run_dir = Path(run_dir).resolve()
    try:
        receipt = receipt_view(receipt)
        digest = "sha256:" + hashlib.sha256((run_dir / "receipt.json").read_bytes()).hexdigest()
        doc, _ = load_decisions(run_dir, receipt, digest)
        still = open_ids(receipt, doc)
    except (OSError, Refused, KeyError, TypeError, AttributeError) as err:
        return None, [f"the decisions file cannot be used: {err}"]
    reasons = []
    if receipt.get("terminal_state") != "Success":
        reasons.append(f"the run ended {receipt.get('terminal_state')}, not Success")
    reasons += round_reasons(receipt, doc, run_dir)
    current = doc["rounds"][-1]
    label = f"round {current.get('round')}"
    if round_gates(receipt, current)[0] != "passed":
        reasons.append(f"the gates of {label} did not pass")
    if still:
        reasons.append(f"{len(still)} open: {', '.join(still)}")
    if current.get("round") != 1 and not current.get("reviewed"):
        reasons.append(f"{label} is not recorded as reviewed again")
    signature = current.get("signature")
    if not isinstance(signature, dict):
        reasons.append(f"{label} is not signed")
    else:
        if any(signature.get(key) != current.get(key) for key in ("candidate", "target", "target_revision")):
            reasons.append(f"the signature is not on the candidate and target of {label}")
        if signature.get("incomplete_tasks") != (receipt.get("incomplete_tasks") or []):
            reasons.append("the signature does not name the receipt's incomplete tasks")
    if not reasons and receipt.get("schema_version") == VERSION:
        from context_graph import approval_errors
        reasons += approval_errors(run_dir, required=receipt.get("graph_required", False))
    if use_git and not reasons:
        try:
            reasons += git_reasons(doc, run_dir)
        except (OSError, ValueError) as error:
            reasons.append(f"cannot verify repository: {error}")
    return doc, reasons


def main(argv: list[str] | None = None) -> int:
    """Parses the command line and runs one command; exits 1, with the reason on stderr, on a refusal."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    def command(name: str, text: str) -> argparse.ArgumentParser:
        """Returns a new sub-command that takes the run folder."""
        added = sub.add_parser(name, help=text)
        added.add_argument("--run-dir", required=True, type=Path)
        return added

    p_list = command("list", "print the run's Findings and create decisions.json if it is absent")
    p_list.add_argument("--format", choices=("md", "json"), default="md")
    p_decide = command("decide", "append one decision on one or more Findings")
    p_decide.add_argument("--ids", required=True, help="comma-separated Finding ids, such as F-3,F-9")
    p_decide.add_argument("--decision", required=True, choices=(*DECISIONS, "accept"))
    p_decide.add_argument("--reason", required=True)
    p_decide.add_argument("--by", required=True, help="the name of the engineer who decides")
    command("round", "start the next round on HEAD: run every required check and carry the open ids")
    p_add = command("add", "add a finding the second review raised to the current round")
    p_add.add_argument("--file", required=True)
    p_add.add_argument("--severity", required=True, choices=SEVERITIES)
    p_add.add_argument("--summary", required=True)
    p_add.add_argument("--by", required=True)
    p_reviewed = command("reviewed", "record that the files changed since the last round were reviewed again")
    p_reviewed.add_argument("--by", required=True)
    p_recheck = command("recheck", "record whether a requested fix worked")
    p_recheck.add_argument("--id", required=True)
    p_recheck.add_argument("--result", required=True, choices=RESULTS)
    p_recheck.add_argument("--evidence", required=True)
    p_recheck.add_argument("--by", required=True)
    p_sign = command("sign", "sign the current round")
    p_sign.add_argument("--by", required=True)
    p_sign.add_argument("--incomplete-tasks", "--parked", dest="parked", help="comma-separated ids of the incomplete tasks, to acknowledge them")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(errors="backslashreplace")
    run_dir = args.run_dir.resolve()
    try:
        if args.command == "list":
            sys.stdout.write(list_findings(run_dir, args.format))
        elif args.command == "decide":
            print(decide(run_dir, args.ids, args.decision, args.reason, args.by))
        elif args.command == "round":
            print(start_round(run_dir))
        elif args.command == "add":
            print(add(run_dir, args.file, args.severity, args.summary, args.by))
        elif args.command == "reviewed":
            print(reviewed(run_dir, args.by))
        elif args.command == "recheck":
            print(recheck(run_dir, args.id, args.result, args.evidence, args.by))
        else:
            print(sign(run_dir, args.by, args.parked))
    except Refused as err:
        print(f"dispose: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
