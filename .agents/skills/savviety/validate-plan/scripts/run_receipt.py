#!/usr/bin/env python3
"""Apply checked records to a Run Receipt; the only writer of receipts and Review Reports."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from validate_plan import parse_plan
from workflow_schema import VERSION as SCHEMA_VERSION, SEVERITIES, receipt_view
from validate_receipt import PLAN_FAILURE, STAGES, incomplete_tasks, set_aside, pending_decisions, validate
from validate_review_report import validate as validate_report
from verify import judge_gates, public_evidence, required_checks

STAGE_KEYS = {"name", "result", "skip_reason", "reports", "domains", "notes"}
DISPOSITION_KEYS = {"reentry_condition", "disposition", "disposition_reason", "duplicate_of", "consequence"}
"""The fields the Triage Judge's verdict adds to a Finding, on a new record or an update (FR-53, FR-54)."""
FINDING_NEW_KEYS = {"id", "fingerprint", "severity", "summary", "evidence", "fix", "reports", "state", "cause",
                    "acceptance_criterion", "pattern", "convention", "requirement_ids", "quote",
                    "quote_source", "line", "location", "failing_test"} | DISPOSITION_KEYS
FINDING_UPDATE_KEYS = {"id", "state", "cause", "reports", "severity", "raised_by", "fix", "judged"} | DISPOSITION_KEYS
"""The fields a Finding record may carry, new or as an update.

`fix` is the reviewer's suggested fix. The Issue Log copies it into the Issue (FR-52), so the
receipt has to hold it; an update may replace it when a later report raises the severity.

`line`, `quote`, `quote_source` and `location` say where the fault is, as the report check held
the reviewer to (run_review.py). They are set when the Finding is registered and never updated:
a key that is not listed here refuses the whole record, so the Finding would be lost with it.
"""
SEVERITY_ORDER = SEVERITIES[::-1]
TASK_KEYS = {"id", "status", "attempts", "commit", "model", "lane", "failure", "ledger", "question", "looked",
             "waits_on", "report_kind", "judged", "finding"}
# The receipt format this writer produces. A reader refuses a version it does not know.

SET_KEYS = {"domains", "file_domains", "components", "change_kinds", "doc_standards", "evidence", "errors",
            "vendors_log"}


class Refused(Exception):
    pass


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fnv1a(data):
    value = 0x811C9DC5
    for byte in data:
        value = ((value ^ byte) * 0x01000193) & 0xFFFFFFFF
    return value


def write_atomic(path, text):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def cell(value):
    return str(value).replace("|", "\\|").replace("\n", " ")


def render_md(receipt):
    lines = [f"# Run Receipt: {receipt['run_id']}", "",
             f"Terminal state: {receipt.get('terminal_state', 'running')}"]
    if "gates" in receipt:
        failures = len(receipt["gate_failures"])
        lines += [f"Gates: {receipt['gates']}" + (f" ({failures} required check(s) not met)" if failures else ""),
                  f"Candidate: {receipt.get('candidate', 'none; the run recorded no evidence')}",
                  f"Pending Decisions: {receipt['pending_decisions']}",
                  f"Incomplete Tasks: {', '.join(str(i) for i in receipt['incomplete_tasks']) or 'none'}"]
    lines += ["", "## Stages", "", "| Stage | Result | Skip reason | Recorded |", "|---|---|---|---|"]
    lines += [f"| {cell(s['name'])} | {cell(s['result'])} | {cell(s.get('skip_reason', ''))} | {s['recorded_at']} |"
              for s in receipt["stages"]]
    if receipt.get("tasks"):
        lines += ["", "## Tasks", "", "| Task | Result | Attempts | Model | Commit |", "|---|---|---|---|---|"]
        lines += [f"| {t['id']} | {cell(t['status'])} | {t.get('attempts', '')} | {cell(t.get('model', ''))} "
                  f"| {cell(t.get('commit', ''))[:12]} |" for t in receipt["tasks"]]
    not_built = [t for t in receipt.get("tasks") or [] if t["status"] in ("parked", "blocked")]
    if not_built:
        lines += ["", "## Tasks not built", ""]
        for t in not_built:
            if t["status"] == "blocked":
                lines.append(f"- Task {t['id']}: blocked: {t.get('failure', '')}")
            elif "question" in t:
                lines.append(f"- Task {t['id']}: parked, question: {t['question']}")
            else:
                lines.append(f"- Task {t['id']}: parked, waits on {', '.join(str(i) for i in t.get('waits_on', []))}")
    lines += ["", "## Findings", "", "| ID | Severity | State | File | Rule | Summary |", "|---|---|---|---|---|---|"]
    lines += [f"| {f['id']} | {f['severity']} | {f['state']} | {cell(f['fingerprint']['file'])} "
              f"| {cell(f['fingerprint']['rule'])} | {cell(f['summary'])} |" for f in receipt["findings"]]
    if receipt.get("evidence"):
        lines += ["", "## Evidence", "", "| Checked at | Commit | Result | Checks | Failed or not run |",
                  "|---|---|---|---|---|"]
        for e in receipt["evidence"]:
            other = [f"{c['status']}: {c['command']}" for c in e["checks"] if c["status"] != "passed"]
            lines.append(f"| {cell(e['at'])} | {e['commit'][:7]}{' (uncommitted changes)' if e.get('dirty') else ''} "
                         f"| {'passed' if e['passed'] else 'failed'} | {len(e['checks'])} | {cell('; '.join(other))} |")
    return "\n".join(lines) + "\n"


def fields(record, key, allowed):
    value = record.get(key)
    if not isinstance(value, dict):
        raise Refused(f"{record['op']} record needs a {key} object")
    extra = set(value) - allowed
    if extra:
        raise Refused(f"{key} has fields that cannot be written: {sorted(extra)}")
    return value


def clean_origin(remote):
    """Drop URL credentials and parameters. Preserve scp-style Git remotes."""
    from urllib.parse import urlsplit
    remote = remote.split("?", 1)[0].split("#", 1)[0]
    if "://" not in remote:
        return remote
    try:
        parts = urlsplit(remote)
        return parts._replace(netloc=parts.netloc.rsplit("@", 1)[-1]).geturl()
    except ValueError:
        return ""


def repo_identity():
    """Which repository this is, wherever it is checked out: its first commit and its origin.

    A Host Session can continue the run in another worktree.
    """
    def git(*args):
        done = subprocess.run(["git", *args], capture_output=True, text=True)
        return done.stdout.strip() if done.returncode == 0 else ""
    roots = git("rev-list", "--max-parents=0", "HEAD").splitlines()
    if not roots:
        return None
    return {"root_commit": sorted(roots)[0], "origin": clean_origin(git("config", "--get", "remote.origin.url"))}


def install_source():
    """Freeze just the skills revision and its local modification flag at launch."""
    path = Path(__file__).resolve().parents[2] / ".savviety-source.json"
    try:
        stamp = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None
    if (isinstance(stamp, dict) and isinstance(stamp.get("commit"), str)
            and re.fullmatch("[0-9a-f]{7,64}", stamp["commit"]) and isinstance(stamp.get("dirty"), bool)):
        return {"commit": stamp["commit"], "dirty": stamp["dirty"]}


def op_init(receipt, record, run_id):
    if receipt is not None:
        return receipt  # Continue: the unfrozen receipt stays as it is
    receipt = {"schema_version": SCHEMA_VERSION, "run_id": run_id, "plan_slug": record["run"]["plan_slug"]}
    # A review of a pull request with no plan has no plan hash; its gates then fail at the freeze.
    if record.get("plan_sha") is not None:
        receipt["plan_sha"] = record["plan_sha"]
    receipt["base_sha"] = record.get("base_sha")
    if record.get("prd_slug") is not None:
        receipt["prd_slug"] = record["prd_slug"]
    if source := install_source():
        receipt["skills_source"] = source
    repo = repo_identity()
    if repo:
        receipt["repo"] = repo
    # The options the run was launched with: they define what the run was allowed to do.
    if record.get("launch") is not None:
        receipt["launch"] = record["launch"]
    if "follows" in record:
        if not (isinstance(record["follows"], str) and record["follows"]):
            raise Refused("follows must be a non-empty string, the id of the run this one follows")
        receipt["follows"] = record["follows"]
    if record.get("outside_commits"):
        receipt["outside_commits"] = record["outside_commits"]
    receipt.update({"started_at": now(), "settings": record.get("settings"), "stages": [], "domains": [],
                    "findings": [], "errors": [], "change_kinds": {}})
    if isinstance(record.get("settings"), dict) and record["settings"].get("adversarial_review") == "on":
        # No record can name a vendor (`op_set`), so the empty list is made here. A run that was asked for the
        # review and started no vendor's tool then says so, where a missing field would say nothing.
        receipt["vendors"] = []
    return receipt


def op_stage(receipt, record):
    stage = fields(record, "stage", STAGE_KEYS)
    name = stage.get("name")
    if name not in STAGES:
        raise Refused(f"unknown Stage {name!r}")
    recorded = [s["name"] for s in receipt["stages"]]
    if name in recorded:
        raise Refused(f"Stage {name!r} already has a result")
    if recorded and STAGES.index(name) < STAGES.index(recorded[-1]):
        raise Refused(f"Stage {name!r} is out of list order after {recorded[-1]!r}")
    receipt["stages"].append({**stage, "recorded_at": now()})
    return receipt


def op_finding(receipt, record):
    """Register a new Finding, or update an existing one by id.

    The Triage Judge's fields (`consequence`, `disposition`, `disposition_reason`, `duplicate_of`) may
    be set on a new record or an update; the checker judges them when the result is validated
    (FR-53, FR-54). The suggested `fix` may be set the same way, and an update replaces it.
    """
    data = record.get("finding")
    fid = data.get("id") if isinstance(data, dict) else None
    existing = next((f for f in receipt["findings"] if f["id"] == fid), None)
    if existing is None:
        data = fields(record, "finding", FINDING_NEW_KEYS)
        if "state" not in data or "cause" not in data:
            raise Refused("a new Finding needs state and cause")
        finding = {k: v for k, v in data.items() if k != "cause"}
        finding["history"] = [{"state": data["state"], "time": now(), "cause": data["cause"]}]
        receipt["findings"].append(finding)
        return receipt
    data = fields(record, "finding", FINDING_UPDATE_KEYS)
    if ("state" in data) != ("cause" in data):
        raise Refused("a Finding history entry needs both state and cause")
    if "state" in data:
        existing["history"].append({"state": data["state"], "time": now(), "cause": data["cause"]})
        existing["state"] = data["state"]
    for key in (DISPOSITION_KEYS | {"fix", "judged"}) & set(data):
        existing[key] = data[key]
    for rid in data.get("reports", []):
        if rid not in existing["reports"]:
            existing["reports"].append(rid)
    if "severity" in data or "raised_by" in data:
        # A later report may raise the severity, never lower it. The step is
        # kept in raised so each earlier report's outcome can still be checked.
        severity, old = data.get("severity"), existing["severity"]
        if severity not in SEVERITY_ORDER or old not in SEVERITY_ORDER \
                or SEVERITY_ORDER.index(severity) <= SEVERITY_ORDER.index(old):
            raise Refused(f"Finding {fid} severity may only be raised above {old!r}")
        if data.get("raised_by") not in existing["reports"]:
            raise Refused(f"Finding {fid} severity must be raised_by a report that cites it")
        existing.setdefault("raised", []).append({"from": old, "report": data["raised_by"]})
        existing["severity"] = severity
    return receipt


def op_task(receipt, record):
    """One result per task: what finished, after how many attempts, on which model."""
    task = fields(record, "task", TASK_KEYS)
    if any(t.get("id") == task.get("id") for t in receipt.get("tasks", [])):
        raise Refused(f"task {task.get('id')!r} already has a result")
    receipt.setdefault("tasks", []).append(task)
    return receipt


def op_set(receipt, record):
    data = fields(record, "set", SET_KEYS)
    for domain in data.get("domains", []):
        if domain not in receipt["domains"]:
            receipt["domains"].append(domain)
    for path, domains in data.get("file_domains", {}).items():
        # which Domains were applied to which file; later rounds only add
        known = receipt.setdefault("file_domains", {}).setdefault(path, [])
        known[:] = sorted(set(known) | set(domains))
    for path, kind in data.get("change_kinds", {}).items():
        if receipt["change_kinds"].get(path, kind) != kind:
            raise Refused(f"change_kinds {path!r} is already {receipt['change_kinds'][path]!r}")
        receipt["change_kinds"][path] = kind
    for path, standard in data.get("doc_standards", {}).items():
        # a file's standard is fixed once recorded, as its Change Kind is
        known = receipt.setdefault("doc_standards", {})
        if known.get(path, standard) != standard:
            raise Refused(f"doc_standards {path!r} is already {known[path]!r}")
        known[path] = standard
    if "components" in data:
        if "components" in receipt:
            raise Refused("components are already set")
        receipt["components"] = data["components"]
    # Evidence is a log: what was checked, at which commit, with which result.
    # Later entries never replace earlier ones.
    if data.get("evidence"):
        receipt.setdefault("evidence", []).extend(public_evidence(saved_checks(entry)) for entry in data["evidence"])
    receipt["errors"].extend(data.get("errors", []))
    if "vendors_log" in data:
        # The list only grows: a vendor the launcher logged was sent code, whatever came back.
        known = receipt.setdefault("vendors", [])
        known.extend(v for v in logged_vendors(data["vendors_log"]) if v not in known)
    return receipt


def logged_vendors(path):
    """The vendors a peer-review launcher's log names, in the order it first names them.

    The log is a file of JSON lines, each `{"vendor": <name>, "at": <time>}`, which
    peer_review.py writes before it starts a vendor's tool. A missing file is an empty
    log, and a line that is not such an object names no vendor.
    """
    if not isinstance(path, str):
        raise Refused("set.vendors_log must be the path of the launcher's log")
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    vendors = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        vendor = entry.get("vendor") if isinstance(entry, dict) else None
        if isinstance(vendor, str) and vendor and vendor not in vendors:
            vendors.append(vendor)
    return vendors


def saved_checks(entry):
    """An evidence entry with every check record: read from the file a summary names, or as given.

    verify.py, given `--save`, prints a summary that lists only the checks that
    did not pass and names the file that holds them all. The receipt keeps
    them all, so they are read here, where no agent copies them. The file must
    carry the checksum the summary named and the commit the entry states.
    """
    if "saved" not in entry:
        return entry
    path = entry["saved"]
    try:
        saved = json.loads(Path(path).read_text(encoding="utf-8"))
        evidence, checksum = saved["evidence"], saved["fnv"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise Refused(f"cannot read the saved evidence {path!r}: {exc}") from None
    if f"{fnv1a(canonical_json(evidence)):08x}" != checksum or checksum != entry.get("saved_fnv"):
        raise Refused(f"the saved evidence {path!r} does not carry the checksum {entry.get('saved_fnv')!r}")
    if evidence.get("commit") != entry.get("commit"):
        raise Refused(f"the saved evidence {path!r} is for commit {evidence.get('commit')!r}, not {entry.get('commit')!r}")
    kept = {key: value for key, value in entry.items() if key not in ("saved", "saved_fnv", "counts")}
    return {**kept, "checks": evidence["checks"]}


def judged_gates(receipt, plan_path):
    """The gates of a Success run: the required checks of the plan at plan_path, and their failures in the evidence.

    Returns the required list and the failures. The plan is parsed as
    verify.py parses it, with no milestone rule, so a repo's own milestone
    number cannot fail the parse. When no plan is named, the plan does not
    parse, or its hash is not the receipt's `plan_sha`, the run's obligations
    are unknown: the one failure is `PLAN_FAILURE`, and the required list is
    empty unless the plan parsed.
    """
    if not isinstance(plan_path, str) or not plan_path:
        return [], [dict(PLAN_FAILURE)]
    try:
        plan = parse_plan(Path(plan_path), milestone_every=sys.maxsize)
    except (OSError, ValueError, KeyError, TypeError):
        return [], [dict(PLAN_FAILURE)]
    if plan["errors"]:
        return [], [dict(PLAN_FAILURE)]
    commands = (receipt.get("launch") or {}).get("commands") or {}
    # From the task records, never from receipt["incomplete_tasks"]: `op_freeze` writes that list after this call, and
    # in a receipt from before parking it names tasks that failed, whose checks stay required.
    required = required_checks(plan, commands, without=set(set_aside(receipt)))
    if "plan_sha" not in receipt or plan["plan_sha"] != receipt["plan_sha"]:
        return required, [dict(PLAN_FAILURE)]
    return required, judge_gates(required, receipt.get("evidence", []))["failures"]


def target_of(receipt):
    """The branch the work merges into and its revision now, or None when the launch names no branch or git has none."""
    branch = ((receipt.get("launch") or {}).get("commands") or {}).get("defaultBranch")
    if not isinstance(branch, str) or not branch:
        return None
    done = subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"{branch}^{{commit}}"],
                          capture_output=True, text=True)
    revision = done.stdout.strip()
    return {"branch": branch, "revision": revision} if done.returncode == 0 and revision else None


def op_freeze(receipt, record):
    """Freeze the receipt at its terminal state and state its three facts in place of a verdict.

    The facts are `gates` with `candidate` and `gate_failures`, `pending_decisions`
    and `incomplete_tasks` (plan Closed Decisions "The three facts" and "Gates rule" of
    docs/plans/2026-12-04-pipeline-fix-phase-1). What they were judged from is
    stored beside them: `plan`, `required_checks` and `target`. Only a Success
    run can have `gates: passed`; any other terminal state has `gates: failed`
    with no failure listed, because its checks were not judged.
    """
    terminal = record.get("terminal_state")
    stamp = now()
    for f in receipt["findings"]:
        if f["state"] in ("Open", "Fix claimed"):
            f["history"].append({"state": "Unresolved", "time": stamp, "cause": terminal})
            f["state"] = "Unresolved"
    by_name = {s["name"]: s for s in receipt["stages"]}
    receipt["stages"] = [by_name.get(name) or {"name": name, "result": "Not reached", "recorded_at": stamp}
                         for name in STAGES]
    receipt["terminal_state"] = terminal
    plan_path = record.get("plan")
    if isinstance(plan_path, str) and plan_path:
        receipt["plan"] = plan_path
    candidate = judge_gates([], receipt.get("evidence", []))["candidate"]
    if candidate is not None:
        receipt["candidate"] = candidate
    failures = []
    if terminal == "Success":
        receipt["required_checks"], failures = judged_gates(receipt, plan_path)
    receipt["gates"] = "passed" if terminal == "Success" and not failures else "failed"
    receipt["gate_failures"] = failures
    receipt["pending_decisions"] = pending_decisions(receipt["findings"], receipt["gates"])
    receipt["incomplete_tasks"] = incomplete_tasks(receipt)
    target = target_of(receipt)
    if target:
        receipt["target"] = target
    if terminal == "Exhausted":
        receipt["limit_reached"] = record.get("limit_reached")
    receipt["graph_required"] = True
    receipt["frozen_at"] = stamp
    return receipt


def write_report(run_dir, record, run_id, receipt):
    report = record.get("report")
    if not isinstance(report, dict):
        raise Refused("report record needs a report object")
    stage, rnd = report.get("stage"), report.get("round")
    if stage not in STAGES or not isinstance(rnd, int) or isinstance(rnd, bool) or rnd < 1:
        raise Refused("report needs a Stage name and a positive integer round")
    slug = stage.lower().replace(" ", "-")
    report = {"id": f"{run_id}/{slug}/r{rnd}", **report, "schema_version": SCHEMA_VERSION}
    text = json.dumps(report, indent=2) + "\n"
    path = run_dir / "reports" / f"{slug}-r{rnd}.json"
    if path.exists():
        if path.read_text() == text:
            return  # a repeated report: already written
        raise Refused(f"report {path.name} already exists")
    errors = validate_report(report, receipt)
    if errors:
        raise Refused("; ".join(errors))
    path.parent.mkdir(exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
        os.link(tmp, path)  # never replaces an existing report
    except FileExistsError:
        raise Refused(f"report {path.name} already exists") from None
    finally:
        Path(tmp).unlink(missing_ok=True)


def apply(runs_root, record_path, fnv, consume=False):
    data = sys.stdin.buffer.read() if record_path == "-" else Path(record_path).read_bytes()
    # A record file is a hand-over, not part of the work: once read it is
    # deleted, whether or not the record is then applied, so no later agent
    # finds it or commits it.
    if consume and record_path != "-":
        Path(record_path).unlink()
    try:
        expected = int(fnv, 16)
    except ValueError:
        raise Refused(f"--fnv {fnv!r} is not hex") from None
    try:
        record = json.loads(data)
    except ValueError as exc:
        raise Refused(f"record is not valid JSON: {exc}") from None
    # The file holds one record, or a batch: a list of records applied in order.
    batch = record if isinstance(record, list) else [record]
    if not batch or not all(isinstance(r, dict) for r in batch):
        raise Refused("record must be a JSON object or a non-empty list of JSON objects")
    # The checksum covers the content in canonical form (sorted keys, no
    # spaces, ASCII escapes), not the file's bytes: the agent that relays a
    # record may unescape \uXXXX or reflow the JSON without changing it.
    if fnv1a(canonical_json(record)) != expected:
        raise Refused(f"checksum {fnv1a(canonical_json(record)):08x} does not match --fnv {fnv}")
    # Each record is its own atomic write, so a batch refused part-way keeps
    # the records before the refusal; sending the batch again skips them.
    for one in batch:
        try:
            run_id = apply_one(runs_root, one)
        except Refused as exc:
            raise Refused(f"seq {one.get('seq')}: {exc}" if len(batch) > 1 else str(exc)) from None
    return run_id


def frozen_summary(runs_root, run_id):
    """What a frozen receipt says about how the run ended; empty until the freeze."""
    receipt = receipt_view(json.loads((Path(runs_root) / run_id / "receipt.json").read_text()))
    if "frozen_at" not in receipt:
        return {}
    keys = ("terminal_state", "gates", "candidate", "pending_decisions", "incomplete_tasks", "limit_reached", "frozen_at")
    return {k: receipt[k] for k in keys if k in receipt}


def canonical_json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def apply_one(runs_root, record):
    # The replay guard keeps each record's own checksum, whether it arrived alone or in a batch.
    checksum = fnv1a(canonical_json(record))
    seq, run, op = record.get("seq"), record.get("run"), record.get("op")
    if not isinstance(seq, int) or isinstance(seq, bool):
        raise Refused("record seq must be an integer")
    if not isinstance(run, dict):
        raise Refused("record run must be an object")
    slug, started = run.get("plan_slug"), run.get("started")
    if not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        raise Refused(f"plan_slug {slug!r} must be lower-case letters, digits and hyphens")
    if not isinstance(started, str) or not re.fullmatch(r"[0-9]{8}T[0-9]{6}Z", started):
        raise Refused(f"started {started!r} must be written YYYYMMDDTHHMMSSZ")
    run_id = f"{slug}--{started}"
    run_dir = Path(runs_root) / run_id
    receipt_path = run_dir / "receipt.json"

    receipt = json.loads(receipt_path.read_text()) if receipt_path.exists() else None
    if receipt is not None and receipt.get("schema_version") != SCHEMA_VERSION:
        raise Refused("only schema v5 receipts are writable")
    # The applied seqs live in the receipt, so a record and its replay guard land in one atomic write.
    applied = receipt.get("applied", {}) if receipt is not None else {}
    if str(seq) in applied:
        if applied[str(seq)] == checksum:
            # a repeated record: already applied; receipt.md may be behind if the writer was killed
            write_atomic(run_dir / "receipt.md", render_md(receipt))
            if op == "freeze":
                from context_graph import refresh
                refresh(run_dir)
            return run_id
        raise Refused(f"seq {seq} was already applied with a different checksum")
    if receipt is not None and "frozen_at" in receipt:
        raise Refused(f"receipt {run_id} is frozen")
    if receipt is None and op != "init":
        raise Refused(f"receipt {run_id} does not exist; init it first")

    if op == "report":
        write_report(run_dir, record, run_id, receipt)
        updated = receipt
    else:
        handlers = {"stage": op_stage, "finding": op_finding, "task": op_task, "set": op_set, "freeze": op_freeze}
        if op == "init":
            updated = op_init(receipt, record, run_id)
        elif op in handlers:
            updated = handlers[op](receipt, record)
        else:
            raise Refused(f"unknown op {op!r}")
        errors = validate(updated)
        if errors:
            raise Refused("; ".join(errors))
    updated.setdefault("applied", {})[str(seq)] = checksum
    run_dir.mkdir(parents=True, exist_ok=True)
    write_atomic(receipt_path, json.dumps(updated, indent=2) + "\n")
    write_atomic(run_dir / "receipt.md", render_md(updated))
    if op == "freeze":
        from context_graph import refresh
        refresh(run_dir)
    return run_id


REUSABLE = ("Implementation", "Milestone review", "Domain review", "Adversarial review",
            "Documentation pass")
"""The Stages a later run may take from a frozen run; the run script holds the same list."""


def prior_passes(run_dir):
    """What a new run of the same plan may take from a frozen run: its passed Stages and done tasks.

    A frozen run cannot be continued, so the work goes on in a new run. The value
    printed here is that run's `prior_passes` argument, which lets it skip the Stages
    this run passed. The run must be frozen, because an unfrozen one is continued
    instead. Its last checked commit must be in the history of HEAD: a branch
    that was rebuilt since no longer holds the code those Stages passed.
    """
    receipt = receipt_view(json.loads((Path(run_dir) / "receipt.json").read_text()))
    if "frozen_at" not in receipt:
        raise Refused(f"run {receipt.get('run_id')} is not frozen: continue it, do not start a new run from it")
    commits = [e["commit"] for e in receipt.get("evidence", []) if isinstance(e, dict) and e.get("commit")]
    if commits:
        done = subprocess.run(["git", "merge-base", "--is-ancestor", commits[-1], "HEAD"], capture_output=True)
        if done.returncode != 0:
            raise Refused(f"commit {commits[-1]}, the last one run {receipt['run_id']} checked, "
                          "is not in the history of HEAD")
    # A Stage this run itself took from an earlier run still stands as passed,
    # so a third run can take it too.
    passed = {s["name"] for s in receipt["stages"]
              if s.get("result") == "Passed" or s.get("skip_reason") == "passed in an earlier run"}
    keys = ("id", "status", "commit", "attempts", "model", "lane")
    return {"run_id": receipt["run_id"], "plan_sha": receipt.get("plan_sha"), "base_sha": receipt["base_sha"],
            "stages": [name for name in REUSABLE if name in passed],
            "tasks": [{k: t[k] for k in keys if k in t} for t in receipt.get("tasks", []) if t.get("status") == "done"]}


ISSUE_LABEL = "pipeline-finding"
"""The label every issue filed from a Finding carries; an open issue with it is searched for a fingerprint key."""


def triage_issues(run_dir):
    """One issue for each Finding a frozen run left for a person: its key, title, body and labels.

    These are the Findings the run did not fix and did not stop for: every
    Recorded one that the Triage Judge neither dismissed nor found a duplicate,
    and, in a run that ended Success, every Unresolved one. A dismissed
    Finding is not a fault, and a duplicate's fault is filed under the
    Finding it points to.
    An Unresolved Finding of a run that stopped is that run's blocker and is
    already in front of the operator. The key is a checksum of the
    fingerprint, so the same fault found by a later run maps to the same issue.
    """
    receipt = receipt_view(json.loads((Path(run_dir) / "receipt.json").read_text()))
    if "frozen_at" not in receipt:
        raise Refused(f"run {receipt.get('run_id')} is not frozen")
    left = ("Recorded", "Unresolved") if receipt.get("terminal_state") == "Success" else ("Recorded",)
    issues = []
    for f in receipt["findings"]:
        if f["state"] not in left or f.get("disposition") in ("dismissed", "duplicate"):
            continue
        fp = f["fingerprint"]
        key = fnv1a(canonical_json(fp))
        title = f"[{f['severity']}] {fp['rule']}: {fp['target']} in {fp['file']}"
        body = "\n".join([
            f["summary"], "",
            f"**Evidence:** {f['evidence']}", "",
            f"- Severity: {f['severity']}",
            f"- File: `{fp['file']}`",
            f"- Target: `{fp['target']}`",
            f"- Rule: `{fp['rule']}` ({fp['source']})",
            f"- Left because: {f['history'][-1]['cause']}",
            f"- Run: `{receipt['run_id']}` ({f['id']})", "",
            f"Fingerprint: `{key}`",
        ])
        issues.append({"key": key, "finding": f["id"], "title": title if len(title) <= 200 else title[:197] + "...",
                       "body": body, "labels": [ISSUE_LABEL, f"severity:{f['severity']}"]})
    return issues


def file_issues(issues):
    """Create a GitHub issue, through `gh`, for each entry that has no open issue yet.

    An open issue that carries the label and the entry's fingerprint key is
    the same fault, reported by an earlier run, so it is not filed twice.
    """
    def gh(*args):
        done = subprocess.run(["gh", *args], capture_output=True, text=True)
        if done.returncode != 0:
            raise Refused(f"gh {' '.join(args[:2])} failed: {done.stderr.strip() or done.stdout.strip()}")
        return done.stdout.strip()
    open_issues = json.loads(gh("issue", "list", "--state", "open", "--label", ISSUE_LABEL,
                                "--limit", "1000", "--json", "url,body") or "[]")
    created, existing, labelled = [], [], set()
    for issue in issues:
        marker = f"Fingerprint: `{issue['key']}`"
        match = next((o for o in open_issues if marker in (o.get("body") or "")), None)
        if match:
            existing.append({"finding": issue["finding"], "url": match["url"]})
            continue
        for label in issue["labels"]:
            if label not in labelled:
                gh("label", "create", label, "--force")
                labelled.add(label)
        url = gh("issue", "create", "--title", issue["title"], "--body", issue["body"],
                 *[arg for label in issue["labels"] for arg in ("--label", label)])
        created.append({"finding": issue["finding"], "url": url.splitlines()[-1] if url else ""})
        open_issues.append({"url": created[-1]["url"], "body": issue["body"]})
    return {"created": created, "existing": existing}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("apply", help="apply one record, or a list of records in order, to its run's receipt")
    cmd.add_argument("--runs-root", required=True)
    cmd.add_argument("--record", required=True, help="path of the JSON file, or - to read it from standard input")
    cmd.add_argument("--fnv", required=True, help="FNV-1a 32-bit checksum of the file's JSON value in canonical form, in hex")
    cmd.add_argument("--consume", action="store_true", help="delete the record file once it has been read")
    cmd = sub.add_parser("prior_passes", help="print the prior_passes argument a new run takes from a frozen run")
    cmd.add_argument("--run-dir", required=True, help="the frozen run's folder")
    cmd = sub.add_parser("issues", help="print the issues a frozen run leaves for triage, or file them with gh")
    cmd.add_argument("--run-dir", required=True, help="the frozen run's folder")
    cmd.add_argument("--create", action="store_true", help="create each issue that is not open yet, with gh")
    args = parser.parse_args(argv)
    try:
        if args.command == "issues":
            issues = triage_issues(args.run_dir)
            print(json.dumps(file_issues(issues) if args.create else issues))
            return 0
        if args.command == "prior_passes":
            print(json.dumps(prior_passes(args.run_dir)))
            return 0
        run_id = apply(args.runs_root, args.record, args.fnv, args.consume)
    except Refused as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))
        return 1
    summary = frozen_summary(args.runs_root, run_id)
    # The vendors are printed after every record, so the run can tell a review that was sent from one that was not.
    vendors = json.loads((Path(args.runs_root) / run_id / "receipt.json").read_text()).get("vendors", [])
    print(json.dumps({"ok": True, "run_id": run_id, "vendors": vendors, **({"receipt": summary} if summary else {})}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
