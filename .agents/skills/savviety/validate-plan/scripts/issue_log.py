#!/usr/bin/env python3
"""Keep the Issue Log: one JSON file per Issue under docs/issues/ and a generated INDEX.md.

A Run Receipt lives and dies with its run; the Issue Log carries what the
runs found from one run to the next. ``sync`` applies one frozen receipt to
the log and ``list`` reads it back as JSON. The Issue id hashes the same
file, rule and target that the run script's ``faultKey`` joins on, so the
same fault seen by two runs, or by two sources in one run, is one Issue.
Each Issue is its own file so that a person can edit one (its level, say)
and the change shows as a small diff. Files are written atomically and only
when their text changes, so a second sync of the same run leaves the
working tree clean and the relay agent has nothing to commit. The contract
is ``references/issue-log.md``. Serves FR-52.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

# The Checkpoint rules that make a Finding a check, which never enters the
# log. The receipt checker holds the one list both scripts read (FR-53).
from validate_receipt import CHECK_RULES
from workflow_schema import SEVERITIES as LEVELS, read_receipt


STATES = ("Open", "Needs decision", "Deferred", "Fixed", "Accepted", "Dismissed")
"""The Issue states, in the order INDEX.md lists them within a Level."""

PINNED = {"Accepted", "Dismissed"}
"""States a later sighting does not change: a person or a run has already decided them."""


FIX_COMMIT = re.compile(r"fix committed ([0-9a-f]{7,40})")
"""Matches the history cause the run script writes when a Fixer commits."""


class Refused(Exception):
    """A receipt the log cannot take: unfrozen, unreadable or with a broken duplicate link."""


def issue_id(file: str, rule: str, target: str) -> str:
    """Returns ``I-`` and the first 10 hex digits of the SHA-256 of ``file\\nrule\\ntarget``.

    The source is left out, as ``faultKey`` leaves it out, so two reviewers
    reporting one fault give one Issue.
    """
    digest = hashlib.sha256(f"{file}\n{rule}\n{target}".encode()).hexdigest()
    return f"I-{digest[:10]}"


def write_atomic(path: Path, text: str) -> None:
    """Writes ``text`` to ``path`` through a temporary file and a rename, as ``run_receipt.py`` does."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def is_check(finding: dict) -> bool:
    """Whether a Finding is a check: a Checkpoint Finding whose rule is one of :data:`CHECK_RULES`."""
    fp = finding["fingerprint"]
    return fp.get("source") == "checkpoint" and fp.get("rule") in CHECK_RULES


def issue_state(finding: dict) -> str:
    """Maps a receipt Finding to its Issue state.

    The disposition is read first, since a dismissed Finding is also
    ``Recorded`` and a needs-decision one is ``Unresolved`` or open. A
    receipt written before dispositions existed has none, and its Findings
    map by state alone.
    """
    disposition = finding.get("disposition")
    if disposition == "dismissed":
        return "Dismissed"
    if disposition == "needs_decision":
        return "Needs decision"
    if disposition == "deferred":
        # Not in PINNED: a later run that grades the fault higher, or fixes it, replaces the state.
        return "Deferred"
    return {"Verified": "Fixed", "Accepted risk": "Accepted"}.get(finding["state"], "Open")


def fix_commit(finding: dict) -> str | None:
    """Returns the commit of the last ``fix committed <sha>`` history entry, or None."""
    for entry in reversed(finding.get("history", [])):
        match = FIX_COMMIT.search(entry.get("cause", ""))
        if match:
            return match.group(1)
    return None


def finding_issue_id(finding: dict) -> str:
    """Returns the Issue id of a Finding's fingerprint."""
    fp = finding["fingerprint"]
    return issue_id(fp["file"], fp["rule"], fp["target"])


def duplicate_target(finding: dict, by_id: dict) -> dict:
    """Follows ``duplicate_of`` links to the first Finding that is not itself a duplicate.

    Raises :class:`Refused` when a link names no Finding of the receipt,
    loops, or ends at a check, since the sighting would otherwise be lost
    without notice.
    """
    seen = {finding["id"]}
    current = finding
    while current.get("disposition") == "duplicate":
        target = by_id.get(current.get("duplicate_of"))
        if target is None or target["id"] in seen:
            raise Refused(f"{finding['id']}: duplicate_of does not lead to a Finding of this receipt")
        seen.add(target["id"])
        current = target
    if is_check(current):
        raise Refused(f"{finding['id']}: duplicate_of leads to a check")
    return current


def run_sightings(findings: list[dict]) -> tuple[dict, set]:
    """Groups a receipt's levelled Findings by Issue id.

    Returns the Findings each Issue was reported through, and the ids that
    only a duplicate points at in this run (they gain a sighting and no
    other change, unless a Finding of their own is also present).
    """
    by_id = {f["id"]: f for f in findings}
    groups: dict[str, list[dict]] = {}
    duplicate_only = set()
    for f in findings:
        if is_check(f) or f.get("disposition") == "duplicate":
            continue
        groups.setdefault(finding_issue_id(f), []).append(f)
    for f in findings:
        if f.get("disposition") == "duplicate" and not is_check(f):
            iid = finding_issue_id(duplicate_target(f, by_id))
            if iid not in groups:
                duplicate_only.add(iid)
    return groups, duplicate_only


def representative(group: list[dict]) -> tuple[dict, str]:
    """Picks the Finding and the state that speak for an Issue seen more than once in one run.

    The state is the most open of the group, in the order of :data:`STATES`,
    so one source's fix does not hide another source's open report; the text
    comes from the Finding with the highest severity.
    :data:`LEVELS` lists the severities from critical down to low,
    so the highest severity is the one with the lowest index.
    """
    states = [issue_state(f) for f in group]
    state = min(states, key=STATES.index)
    lead = min(group, key=lambda f: LEVELS.index(f["severity"]))
    return lead, state


def new_issue(iid: str, lead: dict, state: str, group: list[dict], run_id: str) -> dict:
    """Builds the Issue a run sees for the first time."""
    return {
        "id": iid,
        "fingerprint": lead["fingerprint"],
        "level": lead["severity"],
        "level_set_by": "run",
        "state": state,
        "summary": lead["summary"],
        "consequence": lead.get("consequence"),
        "evidence": lead["evidence"],
        "fix": lead.get("fix"),
        **({"reentry_condition": lead["reentry_condition"]}
           if state == "Deferred" and "reentry_condition" in lead else {}),
        "first_seen": run_id,
        "sightings": [run_id],
        "fixed_by": next(filter(None, map(fix_commit, group)), None) if state == "Fixed" else None,
        "duplicate_of": None,
        "notes": [],
    }


def update_issue(issue: dict, lead: dict, state: str, group: list[dict], run_id: str) -> None:
    """Applies a later run's sighting to an Issue already in the log.

    A pinned Issue only gains the sighting. Otherwise the run's view
    replaces the level (unless a person set it), the state and the text. A
    Fixed Issue sighted again has come back: it takes the new state, which is
    Open unless this run fixed it again, and gains a note. Applying a
    Verified re-sighting as Fixed, not Open, is the rule the owner confirmed
    on 2026-12-01 (FR-52): the run that saw it come back also saw it fixed,
    so Open would be out of date at once. The note records that it came
    back, and INDEX.md shows the count.
    """
    issue["sightings"].append(run_id)
    if issue["state"] in PINNED:
        return
    if issue.get("level_set_by") != "person":
        issue["level"] = lead["severity"]
    if issue["state"] == "Fixed":
        issue.setdefault("notes", []).append(f"came back in {run_id} after the fix {issue.get('fixed_by') or '(commit not recorded)'}")
    issue["state"] = state
    if state == "Deferred" and "reentry_condition" in lead:
        issue["reentry_condition"] = lead["reentry_condition"]
    elif state != "Deferred":
        issue.pop("reentry_condition", None)
    if state == "Fixed":
        issue["fixed_by"] = next(filter(None, map(fix_commit, group)), None)
    for key in ("summary", "evidence"):
        issue[key] = lead[key]
    for key in ("consequence", "fix"):
        if lead.get(key) is not None:
            issue[key] = lead[key]


def render_index(issues: list[dict]) -> str:
    """Renders INDEX.md: Issues by Level, then state, one line each with the consequence first.

    The consequence leads because it says what goes wrong, which is what a
    reader triages by; an Issue without one shows its summary instead.
    """
    lines = ["# Issues", "", "Generated by `issue_log.py sync`. Edit the Issue files, not this one.", ""]
    for level in LEVELS:
        lines += [f"## {level.capitalize()}", ""]
        mine = sorted((i for i in issues if i["level"] == level),
                      key=lambda i: (STATES.index(i["state"]) if i["state"] in STATES else len(STATES), i["id"]))
        for i in mine:
            text = (i.get("consequence") or i["summary"]).replace("\n", " ")
            back = sum(1 for note in i.get("notes", []) if note.startswith("came back"))
            came_back = f", came back {back} time{'s' if back > 1 else ''}" if back else ""
            lines.append(f"- {text} `{i['id']}` {i['state']}{came_back}, `{i['fingerprint']['file']}`")
        if not mine:
            lines.append("None.")
        lines.append("")
    return "\n".join(lines)


def load_issues(issues_dir: Path) -> dict[str, dict]:
    """Reads every ``I-*.json`` file in the folder, keyed by id; a missing folder gives none.

    A person may edit an Issue file, so each one is checked as it is read. A
    file that is not valid JSON, or whose ``level``, ``state`` or
    ``sightings`` is not what the contract allows, is refused with a message
    that names the file and the fault: left unchecked, one bad edit drops the
    Issue from INDEX.md without notice and ends ``list`` and the Run Report
    in a traceback for every later run.
    """
    if not issues_dir.is_dir():
        return {}
    issues = {}
    for p in sorted(issues_dir.glob("I-*.json")):
        try:
            issue = json.loads(p.read_text())
        except (OSError, ValueError) as err:
            raise Refused(f"cannot read {p}: {err}") from err
        if not isinstance(issue, dict):
            raise Refused(f"{p} does not hold a JSON object")
        if issue.get("level") not in LEVELS:
            raise Refused(f"{p} has level {issue.get('level')!r}; use one of {', '.join(LEVELS)}")
        if issue.get("state") not in STATES:
            raise Refused(f"{p} has state {issue.get('state')!r}; use one of {', '.join(STATES)}")
        if not isinstance(issue.get("sightings"), list):
            raise Refused(f"{p} has no list of sightings")
        issues[p.stem] = issue
    return issues


def sync(run_dir: Path, issues_dir: Path) -> list[str]:
    """Applies the frozen receipt in ``run_dir`` to the log and returns the paths it changed.

    A run already in an Issue's sightings has been applied to it, so that
    Issue is left alone; this makes a repeated sync change nothing. A receipt
    with no levelled Finding creates no folder and no file, so the run makes
    no log commit.
    """
    try:
        receipt = read_receipt(json.loads((run_dir / "receipt.json").read_text()))
    except (OSError, ValueError) as err:
        raise Refused(f"cannot read {run_dir / 'receipt.json'}: {err}") from err
    if not receipt.get("frozen_at"):
        raise Refused("the receipt is not frozen")
    run_id = receipt["run_id"]
    groups, duplicate_only = run_sightings(receipt.get("findings", []))
    issues = load_issues(issues_dir)
    if not groups and not duplicate_only and not issues:
        return []
    changed = set()
    for iid, group in groups.items():
        issue = issues.get(iid)
        if issue is not None and run_id in issue["sightings"]:
            continue
        lead, state = representative(group)
        if issue is None:
            issues[iid] = new_issue(iid, lead, state, group, run_id)
        else:
            update_issue(issue, lead, state, group, run_id)
        changed.add(iid)
    for iid in duplicate_only:
        issue = issues.get(iid)
        if issue is not None and run_id not in issue["sightings"]:
            issue["sightings"].append(run_id)
            changed.add(iid)
    issues_dir.mkdir(parents=True, exist_ok=True)
    written = []
    outputs = {f"{iid}.json": json.dumps(issues[iid], indent=2) + "\n" for iid in sorted(changed)}
    outputs["INDEX.md"] = render_index(list(issues.values()))
    for name, text in outputs.items():
        path = issues_dir / name
        if not path.exists() or path.read_text() != text:
            write_atomic(path, text)
            written.append(str(path))
    return written


def list_issues(issues_dir: Path, level: str | None, state: str | None, run: str | None = None) -> list[dict]:
    """Returns the Issues at ``level`` or above, in ``state`` and sighted by ``run``, highest Level first.

    ``run`` keeps the Issues whose sightings hold that run id, so the report
    agent reads one run's Issues and not the whole log, which grows with
    every run.
    """
    issues = list(load_issues(issues_dir).values())
    if run:
        issues = [i for i in issues if run in i["sightings"]]
    if level:
        allowed = LEVELS[: LEVELS.index(level) + 1]
        issues = [i for i in issues if i["level"] in allowed]
    if state:
        issues = [i for i in issues if i["state"] == state]
    return sorted(issues, key=lambda i: (LEVELS.index(i["level"]), i["id"]))


def main(argv: list[str] | None = None) -> int:
    """Parses the command line, runs ``sync`` or ``list`` and prints JSON; exits 1 on a refused receipt."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p_sync = sub.add_parser("sync", help="apply a frozen receipt to the log and rewrite INDEX.md")
    p_sync.add_argument("--run-dir", required=True, type=Path)
    p_sync.add_argument("--issues-dir", default=Path("docs/issues"), type=Path)
    p_list = sub.add_parser("list", help="print Issues as JSON")
    p_list.add_argument("--issues-dir", default=Path("docs/issues"), type=Path)
    p_list.add_argument("--level", type=str.lower, choices=LEVELS)
    p_list.add_argument("--state", choices=STATES)
    p_list.add_argument("--run", metavar="RUN_ID", help="only the Issues this run sighted")
    args = parser.parse_args(argv)
    if args.command == "sync":
        try:
            print(json.dumps(sync(args.run_dir, args.issues_dir), indent=2))
        except Refused as err:
            print(f"issue_log: {err}", file=sys.stderr)
            return 1
        return 0
    try:
        print(json.dumps(list_issues(args.issues_dir, args.level, args.state, args.run), indent=2))
    except Refused as err:
        print(f"issue_log: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
