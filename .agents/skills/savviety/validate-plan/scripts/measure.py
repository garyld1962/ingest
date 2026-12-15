#!/usr/bin/env python3
"""Measure a finished run from the host's own records and write `measurements.json` beside its receipt.

    measure.py --run-dir <run folder> [--workflow <file>]... [--quiet]

The run folder holds a frozen `receipt.json` of schema version 4 or 5. Each
`--workflow` names one Workflow record Claude Code kept for the run; a run that
was continued has several. The script reads them and each agent's transcript and
writes the tokens and the time of every agent call. From the receipt alone it
writes the time of every check, the checks by command, the Checkpoint rounds
and the Findings. It then prints the rows of the roadmap's baseline table;
`--quiet` prints the path of the file only. It starts nothing: it calls no
model and no agent, runs no check and no other script, and changes no file but
`measurements.json`, which appears in one step, by a rename. The receipt is
not changed, and `validate_receipt.py` does not read the file this writes.

`commands` is how often `verify.py` ran each command and for how long. It is
not a count of suite launches: one command can start several suites and stop
at the first that fails, and an Implementer starts suites that no evidence records.
`list_opened_at` is read from `decisions.json`; this script never runs
`dispose.py`, which would create that file and so set the time itself.

Where the host keeps its records (Claude Code, as read on 2026-12-04; the
layout is one host version's and not a documented contract):

    <project>/<session>/workflows/<workflow id>.json                      the Workflow record
    <project>/<session>/subagents/workflows/<workflow id>/agent-<id>.jsonl  one agent's transcript
    <project>/<session>.jsonl                                             the session's own transcript

So the other two are found from the record's own path, and nothing is searched
for. A record must be the receipt's run: its `args.timestamp` and the last part
of `args.planPath` give the `run_id`, and its `args.planSha` and `args.baseSha`
equal the receipt's `plan_sha` and `base_sha`.

A measure is `{"value", "counted", "missing"}`: the sum of the parts that could
be read, how many they were, and how many could not be read. When no part
could be read and at least one is missing the value is the string
`"unavailable"`. A single reading that cannot be read is `"unavailable"`
beside a reason. No unknown number is ever written as 0: a later phase
compares these numbers with a baseline, and a 0 that means "not known" would
read as a saving.

The script refuses, with exit code 2, one line on stderr and no file written:
a folder with no receipt, a receipt that is not frozen, a receipt whose
`schema_version` is outside 4 and 5, and a Workflow record that is another run's. A
record that cannot be read is not refused: it is listed in
`workflows_unreadable` and its agents are missing.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from validate_receipt import auto_resolved
from workflow_schema import RECEIPT_VERSIONS, receipt_view

UNAVAILABLE = "unavailable"
"""What stands for a number that could not be read. Never 0."""

RELAY_KINDS = ("receipt", "change-kinds", "symbols", "review-rules", "parse-plan")
"""The kinds of agent call that only relay a script's output. `verify` is counted on its own and is not one."""

NO_COMMAND_KINDS = ("test-cases", "comments-only")
"""The kinds of check record that run no command, so they are counted apart from `commands`."""

TOKEN_FIELDS = {"input": "input_tokens", "output": "output_tokens", "cache_read": "cache_read_input_tokens",
                "cache_creation": "cache_creation_input_tokens"}
"""Each token field of a measure, and the field of a message's `usage` it is read from."""


class Refused(Exception):
    """The run folder or a Workflow record cannot be measured; the message is the one line printed."""


def whole(value):
    """Whether value is a whole number of zero or more; a boolean is not a number here."""
    return type(value) is int and value >= 0


def measure(parts, tokens=False):
    """The measure of a list of parts, where a part that could not be read is None.

    With `tokens` each part is an object of the four `TOKEN_FIELDS` and so is
    the value; otherwise each is a number. A sum of no parts at all is a true
    zero. A sum whose every part is missing is `"unavailable"`.
    """
    known = [part for part in parts if part is not None]
    missing = len(parts) - len(known)
    if not known and missing:
        value = UNAVAILABLE
    elif tokens:
        value = {field: sum(part[field] for part in known) for field in TOKEN_FIELDS}
    else:
        value = sum(known)
    return {"value": value, "counted": len(known), "missing": missing}


def whole_value(measured):
    """A measure's value when every one of its parts was read, else None.

    A sum over agents takes an agent whole or not at all: an agent whose
    tokens are partly missing is a missing part of the sum, and its known
    tokens are left out, so the sum is always of whole agents.
    """
    return None if measured["missing"] or measured["value"] == UNAVAILABLE else measured["value"]


def timestamp(value):
    """The time an ISO 8601 text names, as an aware datetime, or None when it names none."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def iso(moment):
    """A datetime as ISO 8601 UTC text to the millisecond, as the host writes its own timestamps."""
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def read_messages(path):
    """The assistant messages of a transcript, and how many of its lines are not JSON.

    Returns `(messages, bad_lines)`, or `(None, reason)` when the file cannot
    be read. Each message is `{"usage", "timestamp"}`. The host can write one
    message on several lines; they share a `message.id` and are one message
    here, with the largest value of each token field among its lines. `usage`
    is None for a message none of whose lines holds all four fields as whole
    numbers: a field that is absent is not known to be 0.
    """
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"cannot read the transcript {path.name}: {exc.__class__.__name__}"
    messages, bad = {}, 0
    for number, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if not isinstance(row, dict) or row.get("type") != "assistant":
            continue
        message = row.get("message") if isinstance(row.get("message"), dict) else {}
        # A message with no id cannot be matched with another line, so it stands alone.
        key = message.get("id") if isinstance(message.get("id"), str) else f"line-{number}"
        kept = messages.setdefault(key, {"usage": None, "timestamp": row.get("timestamp")})
        usage = message.get("usage")
        if isinstance(usage, dict) and all(whole(usage.get(source)) for source in TOKEN_FIELDS.values()):
            read = {field: usage[source] for field, source in TOKEN_FIELDS.items()}
            kept["usage"] = read if kept["usage"] is None else {
                field: max(kept["usage"][field], read[field]) for field in TOKEN_FIELDS}
    return list(messages.values()), bad


def agent_tokens(path):
    """One agent's tokens as a measure whose parts are its messages, and why it is unavailable, if it is.

    A line that is not JSON and a message with no usable `usage` are each one
    missing part beside the sum of what was read. A transcript that is absent,
    cannot be read or holds no assistant message is one missing part with
    nothing read, so the value is `"unavailable"`.
    """
    if not path.is_file():
        return measure([None], tokens=True), "the agent has no transcript"
    messages, bad = read_messages(path)
    if messages is None:
        return measure([None], tokens=True), bad
    if not messages and not bad:
        return measure([None], tokens=True), "the transcript holds no assistant message"
    return measure([message["usage"] for message in messages] + [None] * bad, tokens=True), None


def load_receipt(run_dir):
    """The frozen v4 or v5 receipt of the run folder; anything else is refused."""
    path = run_dir / "receipt.json"
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        raise Refused(f"{run_dir} holds no receipt.json") from None
    except ValueError as exc:
        raise Refused(f"{path} is not JSON: {exc}") from None
    if not isinstance(receipt, dict):
        raise Refused(f"{path} is not a receipt")
    # Old receipt formats are not read: their fields mean other things.
    if receipt.get("schema_version") not in RECEIPT_VERSIONS:
        raise Refused(f"{path} has schema_version {receipt.get('schema_version')!r}; only versions 4 and 5 are measured")
    if not receipt.get("frozen_at"):
        raise Refused(f"{path} is not frozen; a run is measured after its freeze")
    return receipt_view(receipt)


def load_record(path, receipt):
    """One Workflow record, checked to be the receipt's run.

    Returns the record, or a text that says why the file cannot be read. A
    record that reads and is another run's is refused: measuring it would
    put one run's tokens beside another run's receipt.
    """
    try:
        record = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        return f"cannot read the file: {exc.__class__.__name__}"
    except ValueError:
        return "the file is not JSON"
    if not isinstance(record, dict):
        return "the file is not a Workflow record"
    args = record.get("args")
    if isinstance(args, str):  # the host has written the arguments both ways
        try:
            args = json.loads(args)
        except ValueError:
            args = None
    if not isinstance(args, dict):
        raise Refused(f"the Workflow record {path} has no args to match with the receipt")
    run_id = f"{Path(str(args.get('planPath', '')).rstrip('/')).name}--{args.get('timestamp')}"
    for what, theirs, ours in (("run id", run_id, receipt.get("run_id")),
                               ("planSha", args.get("planSha"), receipt.get("plan_sha")),
                               ("baseSha", args.get("baseSha"), receipt.get("base_sha"))):
        if theirs != ours:
            raise Refused(f"the Workflow record {path} is not this run's: its {what} is {theirs!r}, "
                          f"the receipt's is {ours!r}")
    return record


def read_agents(records):
    """Every agent call of the records, once per `agentId`, in order, each with its tokens and time.

    Returns the agent entries and the number of `workflow_agent` entries read,
    which counts an agent that two records of a continued run both list twice,
    as the hosts' own `agentCount`s do.
    """
    agents, seen, read = [], set(), 0
    for path, record in records:
        progress = record.get("workflowProgress")
        for entry in progress if isinstance(progress, list) else []:
            if not isinstance(entry, dict) or entry.get("type") != "workflow_agent":
                continue
            read += 1
            agent_id = entry.get("agentId") if isinstance(entry.get("agentId"), str) and entry.get("agentId") else None
            if agent_id in seen:
                continue
            if agent_id:
                seen.add(agent_id)
                tokens, reason = agent_tokens(path.parent.parent / "subagents/workflows" / path.stem
                                              / f"agent-{agent_id}.jsonl")
            else:
                tokens, reason = measure([None], tokens=True), "the agent entry has no agentId to find a transcript by"
            label = entry.get("label") if isinstance(entry.get("label"), str) else ""
            agents.append({
                "agent_id": agent_id, "label": label,
                # A label is `<kind>:<the rest>`; a label with no colon is its own kind.
                "kind": label.split(":", 1)[0] or "unknown",
                "phase": entry.get("phaseTitle"),
                # Recorded and deciding nothing: a run with slim agents off has no agent types.
                "agent_type": entry.get("agentType"), "model": entry.get("model"),
                "duration_ms": entry["durationMs"] if whole(entry.get("durationMs")) else UNAVAILABLE,
                "tokens": tokens, **({"tokens_reason": reason} if reason else {})})
    return agents, read


def duration_parts(agents):
    """Each agent's time as a part of a measure: None for an agent whose entry had no `durationMs`."""
    return [None if agent["duration_ms"] == UNAVAILABLE else agent["duration_ms"] for agent in agents]


def by_kind(agents):
    """For each kind of agent call, in first-seen order: its calls, and its time and tokens as measures over agents."""
    kinds = {}
    for agent in agents:
        kinds.setdefault(agent["kind"], []).append(agent)
    return {kind: {"calls": len(group), "duration_ms": measure(duration_parts(group)),
                   "tokens": measure([whole_value(agent["tokens"]) for agent in group], tokens=True)}
            for kind, group in kinds.items()}


def totals(agents):
    """The run's agent totals: its calls, the relay and verify calls among them, and their time and tokens."""
    relay = [agent for agent in agents if agent["kind"] in RELAY_KINDS]
    verify = [agent for agent in agents if agent["kind"] == "verify"]
    return {"agent_calls": len(agents), "relay_calls": len(relay), "verify_calls": len(verify),
            "relay_duration_ms": measure(duration_parts(relay)),
            "verify_duration_ms": measure(duration_parts(verify)),
            "agent_duration_ms": measure(duration_parts(agents)),
            "tokens": measure([whole_value(agent["tokens"]) for agent in agents], tokens=True)}


def session_window(records):
    """The tokens of the host session's own messages while the Workflow ran, or why they are unavailable.

    The window runs from the first record's `startTime` to the last record's
    `startTime` plus `durationMs`. It is everything the session did in that
    time, which can include talk that is not about the run, and it leaves out
    the messages that launched it. So it is reported on its own and is in no
    total. Returns the object, or `(None, reason)`.
    """
    spans = []
    for path, record in records:
        if not (whole(record.get("startTime")) and whole(record.get("durationMs"))):
            return None, f"the Workflow record {path.name} has no startTime and durationMs to bound the window"
        spans.append((record["startTime"], record["startTime"] + record["durationMs"]))
    start, end = (datetime.fromtimestamp(ms / 1000, timezone.utc)
                  for ms in (min(span[0] for span in spans), max(span[1] for span in spans)))
    parts = []
    # A continued run's records can sit under more than one session; each session's transcript is read once.
    for transcript in dict.fromkeys(path.parent.parent.with_suffix(".jsonl") for path, _ in records):
        if not transcript.is_file():
            return None, f"the session has no transcript {transcript.name}"
        messages, bad = read_messages(transcript)
        if messages is None:
            return None, bad
        # A line that is not JSON may be a message inside the window, so it is a missing part of it.
        parts += [None] * bad
        for message in messages:
            at = timestamp(message["timestamp"])
            if at is None:
                parts.append(None)
            elif start <= at <= end:
                parts.append(message["usage"])
    return {"from": iso(start), "to": iso(end), "tokens": measure(parts, tokens=True),
            "note": "Everything the session did in the window, which can include talk that is not about the run; "
                    "it leaves out the messages that launched the run and is in no total."}, None


def ran(record):
    """Whether a check record is of a check that ran: its status is `passed` or `failed`."""
    return record.get("status") in ("passed", "failed")


def duration_of(record):
    """A record's or an entry's `duration_ms` as a part of a measure: None when it carries none."""
    return record["duration_ms"] if whole(record.get("duration_ms")) else None


def check_measures(receipt):
    """What the receipt's evidence says of the checks: `verify`, `checks`, `evidence`, `checkpoints`, `commands`
    and `no_command_checks`.

    A receipt written before `verify.py` timed its checks has no durations,
    so each of its durations is `"unavailable"`. A record that ran with no
    `duration_ms` and an entry with none are missing parts.
    """
    entries = [entry for entry in receipt.get("evidence") or [] if isinstance(entry, dict)]

    def records(entry):
        """The check records of one evidence entry."""
        return [record for record in entry.get("checks") or [] if isinstance(record, dict)]
    every = [record for entry in entries for record in records(entry)]
    commands = {}
    for record in every:
        if ran(record) and record.get("kind") not in NO_COMMAND_KINDS:
            commands.setdefault((record.get("kind"), record.get("command")), []).append(record)
    by_command = [{"kind": kind, "command": command, "runs": len(group),
                   "failed": sum(record["status"] == "failed" for record in group),
                   "duration_ms": measure([duration_of(record) for record in group])}
                  for (kind, command), group in commands.items()]
    # The longest first; a command whose time is not known has no place in that order, so it goes last.
    by_command.sort(key=lambda entry: (entry["duration_ms"]["value"] == UNAVAILABLE,
                                       0 if entry["duration_ms"]["value"] == UNAVAILABLE
                                       else -entry["duration_ms"]["value"]))
    return {
        "verify": {"calls": len(entries), "duration_ms": measure([duration_of(entry) for entry in entries])},
        "checks": {"records": len(every), "ran": sum(ran(record) for record in every),
                   "not_run": sum(not ran(record) for record in every),
                   "duration_ms": measure([duration_of(record) for record in every if ran(record)])},
        "evidence": [{"at": entry.get("at"), "commit": entry.get("commit"), "records": len(records(entry)),
                      "duration_ms": UNAVAILABLE if duration_of(entry) is None else duration_of(entry),
                      "checks_duration_ms": measure([duration_of(r) for r in records(entry) if ran(r)])}
                     for entry in entries],
        # One Checkpoint round each: the roadmap's "Checkpoint checks" is one number per round.
        "checkpoints": [{"at": entry["at"], "records": len(records(entry))} for entry in entries
                        if isinstance(entry.get("at"), str) and entry["at"].startswith("checkpoint:")],
        "commands": by_command,
        # The comments-only proof runs whatever it finds, so its record is timed under either status.
        "no_command_checks": {kind: {"records": sum(record.get("kind") == kind for record in every),
                                     "duration_ms": measure([duration_of(record) for record in every
                                                             if record.get("kind") == kind])}
                              for kind in NO_COMMAND_KINDS},
    }


def finding_counts(receipt, run_dir):
    """The Findings the engineer is shown, how many are auto-resolved and how many wait for a decision, and when the
    list was first opened.

    `auto_resolved` is judged by `validate_receipt.auto_resolved`, the rule the receipt's
    own `pending_decisions` was counted with. `list_opened_at` is read from
    `decisions.json` and is `"unavailable"` when that file is absent: only
    `dispose.py list` may create it, since its `opened_at` is the time the
    engineer first saw the list.
    """
    findings = [finding for finding in receipt.get("findings") or [] if isinstance(finding, dict)]
    out = {"shown": len(findings),
           "auto_resolved": sum(auto_resolved(finding, receipt.get("gates")) for finding in findings),
           "to_decide": receipt["pending_decisions"] if whole(receipt.get("pending_decisions")) else UNAVAILABLE}
    decisions = run_dir / "decisions.json"
    opened, reason = None, "the run folder has no decisions.json: the list has not been opened"
    if decisions.is_file():
        try:
            doc = json.loads(decisions.read_text(encoding="utf-8"))
            opened = doc.get("opened_at") if isinstance(doc, dict) else None
            reason = "decisions.json names no opened_at"
        except (OSError, ValueError):
            reason = "decisions.json cannot be read"
    if isinstance(opened, str) and opened:
        out["list_opened_at"] = opened
    else:
        out["list_opened_at"], out["list_opened_reason"] = UNAVAILABLE, reason
    return out


def shown(measured, convert=str):
    """A measure, or a single reading, as the table prints it.

    An unknown value prints as the word `unavailable`, never as 0 or a blank,
    and a value with missing parts is followed by how many of its parts are
    missing, so a reader does not take a part for the whole.
    """
    if not isinstance(measured, dict):
        return UNAVAILABLE if measured == UNAVAILABLE or measured is None else convert(measured)
    text = UNAVAILABLE if measured["value"] == UNAVAILABLE else convert(measured["value"])
    if measured["missing"]:
        text += f" ({measured['missing']} of {measured['counted'] + measured['missing']} missing)"
    return text


def minutes(milliseconds):
    """Milliseconds as minutes to one decimal place."""
    return f"{milliseconds / 60000:.1f}"


def table(data):
    """The rows of the roadmap's baseline table as plain text, one measure per row."""
    totals_ = data["totals"]
    seconds = data["start_to_freeze_seconds"]
    findings = data["findings"]
    rows = [
        ("Start to freeze", UNAVAILABLE if seconds == UNAVAILABLE else f"{seconds} s ({seconds / 60:.1f} min)"),
        ("Agent calls", shown(totals_["agent_calls"])),
        ("Relay calls", shown(totals_["relay_calls"])),
        ("Relay minutes", shown(totals_["relay_duration_ms"], minutes)),
        ("Verify calls", shown(totals_["verify_calls"])),
        ("Verify minutes", shown(totals_["verify_duration_ms"], minutes)),
        ("Minutes inside verify.py", shown(data["verify"]["duration_ms"], minutes)),
        ("Checkpoint checks", ", ".join(f"{round_['at'].split(':', 1)[1]}: {round_['records']}"
                                        for round_ in data["checkpoints"]) or "no Checkpoint round"),
        ("All check records", str(data["checks"]["records"])),
        ("Findings shown", str(findings["shown"])),
        ("Findings auto_resolved", str(findings["auto_resolved"])),
        ("Pending Decisions", shown(findings["to_decide"])),
        ("List opened", shown(findings["list_opened_at"])),
        ("Gates", shown(data["gates"])),
        ("Total tokens", shown(totals_["tokens"], lambda value: ", ".join(
            f"{field.replace('_', ' ')} {value[field]}" for field in TOKEN_FIELDS))),
    ]
    width = max(len(name) for name, _ in rows)
    return "\n".join(f"{name.ljust(width)}  {value}" for name, value in rows)


def measurements(receipt, workflows, run_dir, now=None):
    """The whole measurements object for a receipt, the Workflow records named for it and its run folder."""
    out = {"version": 1, "run_id": receipt.get("run_id"), "measured_at": iso(now or datetime.now(timezone.utc)),
           "host": "claude-code"}
    started, frozen = timestamp(receipt.get("started_at")), timestamp(receipt.get("frozen_at"))
    if started and frozen:
        # The roadmap's "wall time": to the freeze, so without the issue log and the report written after
        # it, and with any time a continued run stood stopped.
        out["start_to_freeze_seconds"] = int((frozen - started).total_seconds())
    else:
        out["start_to_freeze_seconds"] = UNAVAILABLE
        out["start_to_freeze_reason"] = "the receipt's started_at or frozen_at is not a time"

    records, unreadable = [], []
    for path in workflows:
        record = load_record(path, receipt)
        if isinstance(record, str):
            unreadable.append({"path": str(path), "reason": record})
        else:
            records.append((Path(path).resolve(), record))
    if unreadable:
        out["workflows_unreadable"] = unreadable
    if not records:
        reason = ("no Workflow record was given with --workflow" if not workflows
                  else "no Workflow record that was given could be read")
        if workflows:
            out["workflows"] = [str(path) for path in workflows]
        else:
            out["workflows"], out["workflows_reason"] = UNAVAILABLE, reason
        # Without a record nothing is known of the agents, and nothing known is not zero agents.
        out.update(workflow_duration_ms=UNAVAILABLE, host_agent_count=UNAVAILABLE, agents_read=UNAVAILABLE,
                   agents_complete=False, agents=UNAVAILABLE, by_kind=UNAVAILABLE,
                   totals={key: UNAVAILABLE for key in ("agent_calls", "relay_calls", "verify_calls",
                                                        "relay_duration_ms", "verify_duration_ms",
                                                        "agent_duration_ms", "tokens")},
                   agents_reason=reason, session_window=UNAVAILABLE, session_window_reason=reason)
    else:
        out["workflows"] = [str(path) for path in workflows]
        out["workflow_duration_ms"] = measure(
            [record["durationMs"] if whole(record.get("durationMs")) else None for _, record in records]
            + [None] * len(unreadable))
        agents, read = read_agents(records)
        counts = [record.get("agentCount") for _, record in records]
        known = all(whole(count) for count in counts) and not unreadable
        # The host is asked how many agents it started, so a record that lists fewer shows as a gap.
        out["host_agent_count"] = sum(counts) if known else UNAVAILABLE
        out["agents_read"] = read
        out["agents_complete"] = known and sum(counts) == read
        out["agents"], out["by_kind"], out["totals"] = agents, by_kind(agents), totals(agents)
        window, reason = session_window(records)
        out["session_window"] = window or UNAVAILABLE
        if reason:
            out["session_window_reason"] = reason
    out.update(check_measures(receipt))
    out["findings"] = finding_counts(receipt, run_dir)
    out["gates"] = receipt.get("gates", UNAVAILABLE)
    out["terminal_state"] = receipt.get("terminal_state", UNAVAILABLE)
    vendors = receipt.get("vendors")
    if isinstance(vendors, list) and vendors:
        out["note"] = (f"The run started another vendor's tool ({', '.join(map(str, vendors))}). That vendor's "
                       "tokens are not counted: a Claude reviewer that starts such a tool has a transcript that "
                       "holds the Claude side only.")
    return out


def write(run_dir, data):
    """Write `measurements.json` in the run folder in one step, replacing an earlier one, and return its path."""
    target = run_dir / "measurements.json"
    partial = target.with_name(target.name + ".partial")
    partial.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    partial.replace(target)
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run-dir", required=True, help="the run folder, which holds the frozen receipt.json")
    parser.add_argument("--workflow", action="append", default=[], metavar="FILE",
                        help="a Workflow record of the run; give one per record of a continued run")
    parser.add_argument("--quiet", action="store_true", help="print the path of the file written and nothing else")
    args = parser.parse_args(argv)
    run_dir = Path(args.run_dir)
    try:
        data = measurements(load_receipt(run_dir), [Path(path) for path in args.workflow], run_dir)
    except Refused as exc:
        print(f"measure.py: {exc}", file=sys.stderr)
        return 2
    print(write(run_dir, data))
    if not args.quiet:
        print(table(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
