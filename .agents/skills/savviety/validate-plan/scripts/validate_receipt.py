#!/usr/bin/env python3
"""Check a Run Receipt against references/run-receipt.md; does not attest evidence truth."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import sys

from verify import consistent_status, judge_gates
from workflow_schema import RECEIPT_VERSIONS, SEVERITIES, receipt_view, valid_judged_severity

STAGES = [
    "PRD validation", "Planning", "Implementation", "Milestone review", "Checkpoint",
    "Domain review", "Adversarial review", "Documentation pass", "Plan alignment", "PRD acceptance",
]
RESULTS = {"Passed", "Failed", "Skipped", "Not reached"}
SKIP_REASONS = {"repo setting", "not applicable", "no milestones", "passed in an earlier run", "reviewer unavailable",
                "not supported"}
SCHEMA_VERSIONS = set(RECEIPT_VERSIONS)
"""The receipt formats this checker reads; a receipt of any other version, or of none, is refused."""
TASK_STATUSES = {"done", "blocked", "parked"}
EVIDENCE_KINDS = {"acceptance", "lint", "build", "test", "test-cases", "comments-only"}
"""The kinds of a check record verify.py prints; `test-cases` is the Test Case check of FR-64."""
NO_COMMAND_KINDS = {"test-cases", "comments-only"}
"""Check kinds that run no command, so a record of one carries no exit code even when it passed or failed."""
EVIDENCE_STATUSES = {"passed", "failed", "not_run"}
SKIP_STAGES = {
    "no milestones": {"Milestone review"},
    "repo setting": {"Adversarial review"},
    # The other vendor's review was asked for and no report came back.
    "reviewer unavailable": {"Adversarial review"},
    # The repo asked for the review and the run's driver cannot run one: the step script starts no vendor's tool.
    "not supported": {"Adversarial review"},
    "not applicable": {"Milestone review", "Adversarial review", "Documentation pass"},
    # A run launched with an earlier run's passed Stages does not repeat them.
    "passed in an earlier run": {"Implementation", "Milestone review", "Domain review", "Adversarial review",
                                 "Documentation pass"},
}
TERMINAL_STATES = {"Success", "Clean no-op", "Blocked", "Approval required", "Exhausted", "No progress"}
FAILED_ENDS = {"Blocked", "Exhausted", "Approval required", "No progress"}
ADVERSARIAL_SETTINGS = {"on", "off"}
LIMITS = {"per_finding", "per_run"}
SETTINGS_FIELDS = ("adversarial_review",)
GATES = {"passed", "failed"}
"""The values of a frozen receipt's `gates`: whether every required check was met on the candidate commit."""
FACT_FIELDS = ("gates", "gate_failures", "pending_decisions", "incomplete_tasks")
"""The fields every frozen receipt carries in place of a verdict; `candidate` joins them when there is evidence."""
RETIRED_FIELDS = ("verdict",)
"""Fields of earlier receipt formats that a receipt may no longer carry."""
PLAN_FAILURE = {"command": "plan", "reason": "absent"}
"""The one gate failure of a run whose plan was not named, did not parse or had changed by the freeze."""
DISPOSITIONS = {"dismissed", "duplicate", "needs_decision", "deferred"}
"""The optional `disposition` of a Finding; a dismissed or duplicate one is Recorded."""
AUTO_RESOLVED_DISPOSITIONS = ("dismissed", "duplicate", "deferred")
"""Dispositions that auto-resolve a Finding with a recorded Triage Judge verdict."""
JUDGED_TYPES = {"outcome": str, "reason": str, "severity": str, "checked": list}
"""The fields of a Finding's `judged`: what the judging of the run's findings decided of it, and what the judge read."""
CHECK_SOURCE = "checkpoint"
CHECK_RULES = {"lint", "build", "tests", "acceptance", "test-cases"}
"""A Finding of this source and one of these rules is a check, which must pass for a run to end Success (design, Levels;
`test-cases` by FR-64)."""
STATES = {"Open", "Fix claimed", "Verified", "Accepted risk", "Unresolved", "Recorded"}
CHANGE_KINDS = {"skill prose", "code", "other"}
# The Documentation Standard ids doc_standard.py prints; `general` is the fallback.
DOC_STANDARDS = {"csharp", "typescript", "python", "rust", "go", "general"}
RECEIPT_FIELDS = ("run_id", "base_sha", "started_at", "stages",
                  "domains", "findings", "settings", "errors", "change_kinds")
"""The fields every receipt carries; `plan_slug` and `plan_sha` are optional, for a review with no plan."""
STAGE_FIELDS = ("name", "result", "recorded_at")
FINDING_FIELDS = ("id", "fingerprint", "severity", "summary", "evidence", "reports", "history", "state")
FINGERPRINT_FIELDS = ("file", "source", "rule", "target")
HISTORY_FIELDS = ("state", "time", "cause")
RECEIPT_TYPES = {"run_id": str, "plan_slug": str, "plan_sha": str, "base_sha": str,
                 "domains": list, "errors": list, "settings": dict, "plan": str, "candidate": str}
FINDING_TYPES = {"summary": str, "evidence": str, "reports": list, "consequence": str, "fix": str,
                 "requirement_ids": list, "quote": str, "quote_source": str, "location": str, "failing_test": str,
                 "judged": dict}
TYPE_NAMES = {str: "a string", list: "a list", dict: "an object"}


def one_of(value, allowed):
    return isinstance(value, str) and value in allowed


def timestamp_ok(value):
    if not isinstance(value, str) or "T" not in value:
        return False
    if value.endswith("Z"):  # fromisoformat rejects Z before Python 3.11
        value = value[:-1] + "+00:00"
    try:
        offset = datetime.fromisoformat(value).utcoffset()
    except ValueError:
        return False
    return offset is not None and not offset


def path_ok(value):
    return isinstance(value, str) and bool(value) and not value.startswith("/") and "\\" not in value


def positive_int(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def duration_ok(record):
    """Whether a record's `duration_ms` is absent or a whole number of zero or more; `True` is not a number here.

    The field is optional on an evidence entry and on a check record: a
    receipt written before `verify.py` timed its checks has none.
    """
    return "duration_ms" not in record or (type(record["duration_ms"]) is int and record["duration_ms"] >= 0)


def domain_ok(value):
    # A Domain is kind/id, with kind from the four the PRD allows (FR-33).
    return isinstance(value, str) and re.fullmatch(
        r"(concept|dialect|platform|business)/[a-z0-9][a-z0-9-]*", value) is not None


def fingerprint_key(value):
    if isinstance(value, dict) and all(isinstance(value.get(k), str) for k in FINGERPRINT_FIELDS):
        return tuple(value[k] for k in FINGERPRINT_FIELDS)
    return None


def check_models(settings):
    """Errors in `settings.models`, the models a run asked for; a receipt written before the field has none.

    `task` and `review` map a lane or a review role to a model alias, `relay`
    lists the aliases the relay clerks run on, and `session` is the model id
    of the session that launched the run, present only when it was given.
    `relay` is absent from a step-script run, which starts no relay clerk.
    """
    if "models" not in settings:
        return []
    models = settings["models"]
    if not isinstance(models, dict):
        return ["settings models must be an object"]
    text = lambda value: isinstance(value, str) and bool(value)  # noqa: E731
    errors = []
    for key in ("task", "review"):
        value = models.get(key)
        if not (isinstance(value, dict) and value and all(text(k) and text(v) for k, v in value.items())):
            errors.append(f"settings models {key} must map names to model names")
    if "relay" in models and not (isinstance(models["relay"], list) and models["relay"]
                                  and all(map(text, models["relay"]))):
        errors.append("settings models relay must be a non-empty list of model names")
    if "session" in models and not text(models["session"]):
        errors.append("settings models session must be a model name")
    return errors


def check_vendors(receipt, settings):
    """The errors in a receipt's vendor record: the allowed list, the vendors sent code, and the review's result.

    `settings.allowed_vendors` is the repo's list of vendors that may be sent code; it must be a
    non-empty list of non-empty strings when the Adversarial review is on. `vendors` is the list
    of vendors a launcher logged; each must be allowed. An Adversarial review Stage that Passed
    needs at least one vendor, since only another vendor's tool performs it.
    """
    errors = []
    allowed = settings.get("allowed_vendors")
    names_ok = isinstance(allowed, list) and all(isinstance(v, str) and v for v in allowed)
    if "allowed_vendors" in settings and not names_ok:
        errors.append("settings allowed_vendors must be a list of non-empty strings")
    if settings.get("adversarial_review") == "on" and not (names_ok and allowed):
        errors.append("settings adversarial_review is on, which needs a non-empty allowed_vendors")
    vendors = receipt.get("vendors", [])
    if not (isinstance(vendors, list) and all(isinstance(v, str) and v for v in vendors)):
        return errors + ["vendors must be a list of non-empty strings"]
    errors += [f"vendors names {v!r}, which is not in settings allowed_vendors"
               for v in vendors if not (names_ok and v in allowed)]
    stages = receipt.get("stages")
    for stage in stages if isinstance(stages, list) else []:
        if isinstance(stage, dict) and stage.get("name") == "Adversarial review" and stage.get("result") == "Passed" \
                and not vendors:
            errors.append("stage 'Adversarial review' Passed but vendors is empty; no vendor's tool was started")
    return errors


def is_check(finding):
    """Whether a Finding is a check: one the run built from a failed record of the verifier script."""
    key = fingerprint_key(finding.get("fingerprint")) if isinstance(finding, dict) else None
    return bool(key) and key[1] == CHECK_SOURCE and key[2] in CHECK_RULES


def auto_resolved(finding, gates):
    """Return whether the Lead Engineer can skip a decision on this Finding.

    A Verified Check counts only when the candidate passed its Gates.
    For other Findings, require the Triage Judge's record of a dismissal,
    duplicate, deferral or verified fix. A Reviewer suggestion alone leaves
    the decision open.
    """
    if gates == "passed" and is_check(finding) and finding.get("state") == "Verified":
        return True
    return isinstance(finding.get("judged"), dict) and (
        finding.get("disposition") in AUTO_RESOLVED_DISPOSITIONS or finding.get("state") == "Verified")


def pending_decisions(findings, gates):
    """How many of the Findings are not auto-resolved, so wait for the engineer's decision."""
    return sum(1 for f in findings if not auto_resolved(f, gates))


def incomplete_tasks(receipt):
    """The ids of the receipt's tasks with status `blocked` or `parked`, in the order the tasks were recorded.

    Both, because `dispose.py sign --parked` must name every task the run did
    not build, whether it failed or was set aside on a question.
    """
    tasks = receipt.get("tasks") if isinstance(receipt.get("tasks"), list) else []
    return [t.get("id") for t in tasks if isinstance(t, dict) and t.get("status") in ("blocked", "parked")]


def set_aside(receipt):
    """The ids of the receipt's tasks with status `parked`, in record order: the tasks whose checks are not owed.

    A `blocked` task is not among them. It failed, so its checks stay required
    and its receipt fails its gates, as before parking existed.
    """
    tasks = receipt.get("tasks") if isinstance(receipt.get("tasks"), list) else []
    return [t.get("id") for t in tasks if isinstance(t, dict) and t.get("status") == "parked"]


REPORT_KEYS = ("report_kind", "judged", "finding")
"""What a parked task may say of its Implementer's report; only a task that asked has a report."""


def answered_by_fix(receipt):
    """The ids, in record order, of the parked tasks whose `finding` names a finding the run fixed with a proof.

    A finding is answered when it, or the finding its `duplicate_of` names, is
    `Verified` with the judged outcome `fix candidate`. `duplicate_of` is
    followed one step and no further: the judging points every duplicate at
    the one finding that speaks for the fault, and only that one is marked
    `Verified` when its fix is proved.

    `follow-on`, the `finished` step and `dispose.py list` call this, so that
    the three cannot disagree about which task needs no answer from the
    engineer. They hand it receipts no one has validated, so it never raises:
    whatever it cannot read is not answered.
    """
    if not isinstance(receipt, dict):
        return []
    tasks = receipt["tasks"] if isinstance(receipt.get("tasks"), list) else []
    listed = receipt["findings"] if isinstance(receipt.get("findings"), list) else []
    findings = {f["id"]: f for f in listed if isinstance(f, dict) and isinstance(f.get("id"), str)}

    def fixed(finding):
        judged = finding.get("judged")
        return finding.get("state") == "Verified" and isinstance(judged, dict) and judged.get("outcome") == "fix candidate"

    def answered(fid):
        finding = findings.get(fid) if isinstance(fid, str) else None
        if finding is None:
            return False
        speaker = finding.get("duplicate_of")
        speaker = findings.get(speaker) if isinstance(speaker, str) else None
        return fixed(finding) or (speaker is not None and fixed(speaker))

    return [t.get("id") for t in tasks
            if isinstance(t, dict) and t.get("status") == "parked" and answered(t.get("finding"))]


def check_parked_task(task, n, tasks, findings):
    """The errors in one task record with status `parked`: it asks a question or waits on tasks that ask, never both.

    `findings` is the receipt's list, which a task that asked may name one of.
    """
    errors = [f"tasks[{n}] is parked and carries {field}" for field in ("commit", "failure") if field in task]
    asks, waits = "question" in task, "waits_on" in task
    if asks == waits:
        return errors + [f"tasks[{n}] is parked and needs exactly one of question and waits_on"]
    if asks:
        looked = task.get("looked")
        if not (isinstance(task["question"], str) and task["question"]):
            errors.append(f"tasks[{n}] question must be a non-empty string")
        if not (isinstance(looked, list) and looked and all(isinstance(item, str) and item for item in looked)):
            errors.append(f"tasks[{n}] with a question needs looked, a non-empty list of non-empty strings")
        if "report_kind" in task and not one_of(task["report_kind"], ("question", "fault")):
            errors.append(f"tasks[{n}] report_kind must be question or fault")
        if "judged" in task and not isinstance(task["judged"], dict):
            errors.append(f"tasks[{n}] judged must be an object")
        # A dangling id would let a reader take the task for one the run made a finding of.
        if "finding" in task and not (isinstance(task["finding"], str)
                                      and any(f.get("id") == task["finding"] for f in findings)):
            errors.append(f"tasks[{n}] finding {task['finding']!r} is not a finding of this receipt")
        return errors
    errors += [f"tasks[{n}] waits and carries {field}" for field in ("looked",) + REPORT_KEYS if field in task]
    waits_on = task["waits_on"]
    # `type(...) is int` and not isinstance: `true` is an int to isinstance and names no task.
    if not (isinstance(waits_on, list) and waits_on and all(type(i) is int for i in waits_on)
            and len(set(waits_on)) == len(waits_on)):
        return errors + [f"tasks[{n}] waits_on must be a non-empty list of integer task ids, without repeats"]
    asking = {t["id"] for t in tasks if isinstance(t, dict) and type(t.get("id")) is int
              and t.get("status") == "parked" and "question" in t}
    for waited in waits_on:
        if waited == task["id"]:
            errors.append(f"tasks[{n}] waits on itself")
        elif waited not in asking:
            errors.append(f"tasks[{n}] waits on task {waited}, which is not a parked task with a question")
    return errors


def check_identity(check):
    """Require scalar, typed gate keys before matching records to required checks."""
    return (isinstance(check, dict) and isinstance(check.get("kind"), str)
            and isinstance(check.get("command"), str)
            and all(type(check[field]) is int for field in ("task", "expected_exit") if field in check))


def check_facts(receipt, terminal, findings):
    """The errors in a frozen receipt's three facts: gates on the candidate, Pending Decisions, and parked tasks.

    The facts must agree with the rest of the receipt. For a Success run the
    gates are judged again here, by `verify.judge_gates` on the stored
    `required_checks` and the evidence, and the receipt must say what that
    judgement says; a receipt whose one failure is `PLAN_FAILURE` says the plan
    could not be judged, which this offline check cannot test, and must have
    `gates: failed`. Any other terminal state has `gates: failed` and no
    failure listed. This check does not read the plan, so it cannot tell
    whether `required_checks` is the plan's true list.
    """
    errors = [f"frozen receipt missing {field}" for field in FACT_FIELDS if field not in receipt]
    gates, failures = receipt.get("gates"), receipt.get("gate_failures")
    if "gates" in receipt and not one_of(gates, GATES):
        errors.append(f"gates {gates!r} is not one of {sorted(GATES)}")
    if "gate_failures" in receipt and not (isinstance(failures, list) and all(isinstance(f, dict) for f in failures)):
        errors.append("gate_failures must be a list of objects")
        failures = None
    evidence = receipt.get("evidence", [])
    if not (isinstance(evidence, list) and all(isinstance(e, dict) and isinstance(e.get("checks", []), list)
                                                and all(check_identity(c) for c in e.get("checks", []))
                                                for e in evidence)):
        return errors  # the evidence is refused where it is checked; there is nothing sound to judge here
    required = receipt.get("required_checks")
    if "required_checks" in receipt and not (isinstance(required, list) and all(map(check_identity, required))):
        errors.append("required_checks must be a list of objects, each with a string kind and command")
        return errors
    if terminal == "Success" and required is None:
        errors.append("a frozen Success receipt needs required_checks")
        return errors
    if terminal == "Success":
        aside = set_aside(receipt)
        errors += [f"required_checks holds a check of task {task}, which is parked: its checks are not required"
                   for task in sorted({c.get("task") for c in required if c.get("task") in aside})]
    judged = judge_gates(required if terminal == "Success" else [], evidence)
    if receipt.get("candidate") != judged["candidate"]:
        errors.append(f"candidate {receipt.get('candidate')!r} is not the commit of the last evidence entry, "
                      f"{judged['candidate']!r}")
    if terminal == "Success":
        if failures == [PLAN_FAILURE]:
            if gates != "failed":
                errors.append("gates must be failed when the plan could not be judged")
        elif "plan_sha" not in receipt or "plan_slug" not in receipt:
            errors.append("a receipt with no plan_slug or plan_sha must have the one gate failure "
                          f"{PLAN_FAILURE}")
        else:
            if failures is not None and failures != judged["failures"]:
                errors.append("gate_failures differs from what the required checks and the evidence give: "
                              f"{len(judged['failures'])} failure(s) judged, {len(failures)} recorded")
            if one_of(gates, GATES) and (gates == "passed") != (not judged["failures"]):
                errors.append(f"gates is {gates} but the required checks and the evidence give "
                              f"{len(judged['failures'])} failure(s)")
    else:
        if "gates" in receipt and gates != "failed":
            errors.append(f"gates must be failed when terminal_state is {terminal!r}")
        if failures:
            errors.append(f"gate_failures must be empty when terminal_state is {terminal!r}")
    if "pending_decisions" in receipt and (type(receipt["pending_decisions"]) is not int
                                    or receipt["pending_decisions"] != pending_decisions(findings, gates)):
        errors.append(f"pending_decisions {receipt['pending_decisions']!r} is not the number of Findings that are not auto-resolved, "
                      f"{pending_decisions(findings, gates)}")
    if "incomplete_tasks" in receipt and receipt["incomplete_tasks"] != incomplete_tasks(receipt):
        errors.append(f"incomplete_tasks {receipt['incomplete_tasks']!r} is not the ids of the blocked and parked tasks, "
                      f"{incomplete_tasks(receipt)}")
    return errors


def evidence_errors(entries, *, timed=True):
    """Validate both receipt entries and the verifier's untimestamped repair evidence."""
    errors = []
    if not isinstance(entries, list):
        return ["evidence must be a list"]
    for n, entry in enumerate(entries or []):
        where = f"evidence[{n}] "
        if not (isinstance(entry, dict) and (not timed or isinstance(entry.get("at"), str) and entry["at"])
                and isinstance(entry.get("commit"), str) and isinstance(entry.get("passed"), bool)
                and isinstance(entry.get("checks"), list)):
            errors.append(f"{where}needs a string at and commit, a boolean passed and a list of checks")
            continue
        if not isinstance(entry.get("dirty"), bool):
            errors.append(f"{where}dirty must be a boolean")
        if not duration_ok(entry):
            errors.append(f"{where}duration_ms must be a whole number of zero or more")
        failed = False
        for check in entry["checks"]:
            if isinstance(check, dict) and not duration_ok(check):
                errors.append(f"{where}has a check whose duration_ms is not a whole number of zero or more")
            ok = (check_identity(check) and one_of(check.get("kind"), EVIDENCE_KINDS)
                  and one_of(check.get("status"), EVIDENCE_STATUSES))
            if ok:
                ok = consistent_status(check)
            if not ok:
                errors.append(f"{where}has a check that is not a kind, command and status, "
                              "with exit codes consistent with its status")
                continue
            failed = failed or check["status"] == "failed"
        # Evidence passes exactly when no check failed: a check that did not run is not a failure,
        # and it is not a pass of that check either.
        if entry["passed"] == failed:
            errors.append(f"{where}passed must be true exactly when no check failed")
    return errors


def validate(receipt, expected=None):
    """Return the list of errors a receipt has against references/run-receipt.md; empty when it is valid.

    A frozen receipt carries no verdict. It carries three facts (`check_facts`):
    whether the gates passed on the candidate commit, how many Findings wait
    for a decision, and which tasks are parked. A Success run may hold a
    Finding of any severity in any frozen state, since the engineer decides
    each one; a check that did not pass still refuses Success.
    """
    if not isinstance(receipt, dict):
        return ["receipt must be a JSON object"]
    errors = [f"missing {field}" for field in RECEIPT_FIELDS if field not in receipt]

    def check_time(value, where):
        if not timestamp_ok(value):
            errors.append(f"{where} is not an ISO 8601 UTC timestamp")

    def check_types(record, types, where):
        for field, kind in types.items():
            if field in record and not isinstance(record[field], kind):
                errors.append(f"{where}{field} must be {TYPE_NAMES[kind]}")

    def check_path(value, where):
        if not path_ok(value):
            errors.append(f"{where} {value!r} must be repo-relative with forward slashes")

    check_types(receipt, RECEIPT_TYPES, "")

    # An unsupported version is refused further down, whatever was found here.
    version = receipt.get("schema_version")
    receipt = receipt_view(receipt)

    if "started_at" in receipt:
        check_time(receipt["started_at"], "started_at")
    frozen = "frozen_at" in receipt
    if frozen:
        check_time(receipt["frozen_at"], "frozen_at")

    stages = receipt.get("stages", [])
    if not isinstance(stages, list) or not all(isinstance(s, dict) for s in stages):
        errors.append("stages must be a list of objects")
        stages = []
    names = [s.get("name") for s in stages]
    if frozen:
        if names != STAGES:
            errors.append("stages must be exactly the ten stage names in order")
    elif names != [n for n in STAGES if n in names]:
        errors.append("unfrozen receipt stages must be distinct stage names in list order")
    terminal = receipt.get("terminal_state")
    for s in stages:
        name = s.get("name")
        where = f"stage {name!r}"
        errors += [f"{where} missing {field}" for field in STAGE_FIELDS if field not in s]
        result = s.get("result")
        if "result" in s and not one_of(result, RESULTS):
            errors.append(f"{where} result {result!r} is not one of {sorted(RESULTS)}")
        if result == "Skipped":
            reason = s.get("skip_reason")
            if not one_of(reason, SKIP_REASONS):
                errors.append(f"{where} is Skipped without a skip_reason from {sorted(SKIP_REASONS)}")
            elif name not in SKIP_STAGES[reason]:
                errors.append(f"{where} cannot be Skipped with reason {reason!r}")
        elif "skip_reason" in s:
            errors.append(f"{where} carries skip_reason but is not Skipped")
        if terminal == "Success" and result in ("Failed", "Not reached"):
            errors.append(f"{where} is {result} but terminal_state Success needs every stage Passed or Skipped")
        if result == "Not reached" and not frozen:
            errors.append(f"{where} is Not reached, which needs a terminal_state other than Success")
        if frozen and result == "Failed" and terminal not in FAILED_ENDS | {"Success"}:
            errors.append(f"{where} is Failed but terminal_state is {terminal!r}; "
                          f"a Failed stage ends the run {', '.join(sorted(FAILED_ENDS))}")
        if "recorded_at" in s:
            check_time(s["recorded_at"], f"{where} recorded_at")
        check_types(s, {"reports": list}, f"{where} ")
        if "domains" in s and not (isinstance(s["domains"], list) and all(map(domain_ok, s["domains"]))):
            errors.append(f"{where} domains must be a list of kind/id strings")

    settings = receipt.get("settings")
    if isinstance(settings, dict):
        errors += [f"settings missing {field}" for field in SETTINGS_FIELDS if field not in settings]


        if "adversarial_review" in settings and not one_of(settings["adversarial_review"], ADVERSARIAL_SETTINGS):
            errors.append(f"settings adversarial_review {settings['adversarial_review']!r} "
                          f"is not one of {sorted(ADVERSARIAL_SETTINGS)}")
        errors += check_models(settings)
    errors += check_vendors(receipt, settings if isinstance(settings, dict) else {})

    if frozen and not one_of(terminal, TERMINAL_STATES):
        errors.append(f"frozen receipt needs terminal_state from {sorted(TERMINAL_STATES)}")
    if "terminal_state" in receipt and not frozen:
        errors.append("terminal_state is set without frozen_at")
    errors += [f"{field} is present; a receipt states gates, pending_decisions and incomplete_tasks and carries no {field}"
               for field in RETIRED_FIELDS if field in receipt]
    if terminal == "Exhausted" and receipt.get("limit_reached") is None:
        errors.append("terminal_state Exhausted needs limit_reached")
    elif receipt.get("limit_reached") is not None:
        reached = receipt["limit_reached"]
        if not isinstance(reached, dict):
            errors.append("limit_reached must be an object with limit and value")
        else:
            if not one_of(reached.get("limit"), LIMITS):
                errors.append(f"limit_reached limit {reached.get('limit')!r} is not one of {sorted(LIMITS)}")
            if not positive_int(reached.get("value")):
                errors.append("limit_reached value must be a positive integer")

    findings = receipt.get("findings", [])
    if not isinstance(findings, list) or not all(isinstance(f, dict) for f in findings):
        errors.append("findings must be a list of objects")
        findings = []
    if terminal == "Success" and receipt.get("errors"):
        errors.append("terminal_state Success with non-empty errors")
    ids, prints = set(), set()
    all_ids = {f["id"] for f in findings if isinstance(f.get("id"), str)}
    for f in findings:
        where = f"finding {f.get('id')!r}"
        errors += [f"{where} missing {field}" for field in FINDING_FIELDS if field not in f]
        fid = f.get("id")
        if "id" in f:
            if not isinstance(fid, str) or not re.fullmatch(r"F-[0-9]+", fid):
                errors.append(f"{where} id does not match F-<n>")
            elif fid in ids:
                errors.append(f"{where} id is not unique")
            else:
                ids.add(fid)
        if "fingerprint" in f:
            key = fingerprint_key(f["fingerprint"])
            if key is None:
                errors.append(f"{where} fingerprint must be an object with string file, source, rule, target")
            else:
                check_path(key[0], f"{where} fingerprint file")
                if key in prints:
                    errors.append(f"{where} fingerprint is not unique")
                else:
                    prints.add(key)
        check_types(f, FINDING_TYPES, f"{where} ")
        if isinstance(f.get("judged"), dict):
            check_types(f["judged"], JUDGED_TYPES, f"{where} judged ")
            if "severity" in f["judged"] and not valid_judged_severity(f["judged"]["severity"], version):
                errors.append(f"{where} invalid judged severity")
            errors += [f"{where} judged missing {field}" for field in ("outcome", "reason") if field not in f["judged"]]
        # bool is an int in Python, and `true` is not a line number.
        if "line" in f and (isinstance(f["line"], bool) or not isinstance(f["line"], int) or f["line"] < 1):
            errors.append(f"{where} line must be a positive integer")
        if isinstance(f.get("requirement_ids"), list) and not all(isinstance(r, str) for r in f["requirement_ids"]):
            errors.append(f"{where} requirement_ids must be a list of strings")
        if f.get("reports") == []:
            errors.append(f"{where} reports must not be empty")
        severity = f.get("severity")
        if "severity" in f and not one_of(severity, SEVERITIES):
            errors.append(f"{where} severity {severity!r} is not one of {sorted(SEVERITIES)}")
        state = f.get("state")
        if "state" in f and not one_of(state, STATES):
            errors.append(f"{where} state {state!r} is not one of {sorted(STATES)}")
        disposition = f.get("disposition")
        set_aside = disposition in ("dismissed", "duplicate")
        if "disposition" in f and not one_of(disposition, DISPOSITIONS):
            errors.append(f"{where} disposition {disposition!r} is not one of {sorted(DISPOSITIONS)}")
        if "disposition" in f and not (isinstance(f.get("disposition_reason"), str) and f["disposition_reason"]):
            errors.append(f"{where} disposition needs a disposition_reason")
        if "disposition_reason" in f and "disposition" not in f:
            errors.append(f"{where} has a disposition_reason without a disposition")
        if set_aside and state != "Recorded":
            errors.append(f"{where} is {disposition} and must be Recorded")
        if disposition == "duplicate":
            target = f.get("duplicate_of")
            if not isinstance(target, str) or target not in all_ids or target == fid:
                errors.append(f"{where} duplicate_of must be the id of another Finding of this receipt")
        elif "duplicate_of" in f:
            errors.append(f"{where} has duplicate_of but is not a duplicate")
        if terminal == "Success" and is_check(f) and state not in ("Verified", "Accepted risk"):
            errors.append(f"{where} is a check that did not pass, so terminal_state cannot be Success")
        if "raised" in f and not (isinstance(f["raised"], list) and f["raised"] and all(
                isinstance(s, dict) and one_of(s.get("from"), SEVERITIES) and isinstance(s.get("report"), str)
                and isinstance(f.get("reports"), list) and s["report"] in f["reports"] for s in f["raised"])):
            errors.append(f"{where} raised must be a non-empty list of objects with a severity `from` "
                          f"and a `report` the Finding cites")
        if frozen and state in ("Open", "Fix claimed"):
            errors.append(f"{where} is {state} in a frozen receipt")
        if "history" in f:
            history = f["history"]
            if not isinstance(history, list) or not history or not all(isinstance(e, dict) for e in history):
                errors.append(f"{where} history must be a non-empty list of objects")
                history = []
            for entry in history:
                errors += [f"{where} history entry missing {field}" for field in HISTORY_FIELDS if field not in entry]
                if "state" in entry and not one_of(entry["state"], STATES):
                    errors.append(f"{where} history state {entry['state']!r} is not one of {sorted(STATES)}")
                if "time" in entry:
                    check_time(entry["time"], f"{where} history time")
            if history and "state" in f and history[-1].get("state") != state:
                errors.append(f"{where} state does not equal the last history entry's state")

    if not all(map(domain_ok, receipt.get("domains") if isinstance(receipt.get("domains"), list) else [])):
        errors.append("domains must be a list of kind/id strings")
    if "file_domains" in receipt:
        file_domains = receipt["file_domains"]
        if not (isinstance(file_domains, dict) and all(
                isinstance(d, list) and all(map(domain_ok, d)) for d in file_domains.values())):
            errors.append("file_domains must map each file to a list of kind/id strings")
            file_domains = {}
        for path in file_domains:
            check_path(path, "file_domains path")

    kinds = receipt.get("change_kinds", {})
    if not isinstance(kinds, dict):
        errors.append("change_kinds must be an object")
        kinds = {}
    for path, kind in kinds.items():
        if not one_of(kind, CHANGE_KINDS):
            errors.append(f"change_kinds {path!r} kind {kind!r} is not one of {sorted(CHANGE_KINDS)}")
        check_path(path, "change_kinds path")

    if type(version) is not int or version not in SCHEMA_VERSIONS:
        # A newer format may mean things this checker cannot judge: stop, do not guess.
        return [f"schema_version {version!r} is not supported; this checker reads {sorted(SCHEMA_VERSIONS)}"]
    if "graph_required" in receipt and receipt["graph_required"] is not True:
        errors.append("graph_required must be true when present")
    if "repo" in receipt and not (isinstance(receipt["repo"], dict)
                                  and isinstance(receipt["repo"].get("root_commit"), str)
                                  and isinstance(receipt["repo"].get("origin"), str)):
        errors.append("repo must hold a string root_commit and origin")
    if "launch" in receipt and not isinstance(receipt["launch"], dict):
        errors.append("launch must be an object")
    if "target" in receipt and not (isinstance(receipt["target"], dict)
                                    and isinstance(receipt["target"].get("branch"), str)
                                    and isinstance(receipt["target"].get("revision"), str)):
        errors.append("target must hold a string branch and revision")
    if "follows" in receipt and not (isinstance(receipt["follows"], str) and receipt["follows"]):
        errors.append("follows must be a non-empty string, the id of the run this one follows")
    if "outside_commits" in receipt:
        made = receipt["outside_commits"]
        if not (isinstance(made, list) and made and all(
                isinstance(c, dict) and all(isinstance(c.get(key), str) and c[key] for key in ("commit", "subject"))
                and isinstance(c.get("files"), list) and all(isinstance(f, str) and f for f in c["files"])
                for c in made)):
            errors.append("outside_commits must be a non-empty list of objects that hold a string commit and "
                          "subject and a list of files")
    if "tasks" in receipt:
        tasks = receipt["tasks"] if isinstance(receipt["tasks"], list) else None
        if tasks is None:
            errors.append("tasks must be a list")
        seen = set()
        for n, task in enumerate(tasks or []):
            # A task the done ledger skipped ran no attempt; every other task ran at least one.
            from_ledger = isinstance(task, dict) and task.get("ledger") is True
            # A parked task may have run none either: one that waits on another's question was never started.
            ok = (isinstance(task, dict) and type(task.get("id")) is int and one_of(task.get("status"), TASK_STATUSES)
                  and type(task.get("attempts")) is int
                  and task["attempts"] >= (0 if from_ledger or task["status"] == "parked" else 1))
            if not ok:
                errors.append(f"tasks[{n}] needs an integer id, a status from {sorted(TASK_STATUSES)} "
                              "and a count of attempts")
                continue
            if task["id"] in seen:
                errors.append(f"tasks[{n}] repeats task {task['id']}")
            seen.add(task["id"])
            if "ledger" in task and task["ledger"] is not True:
                errors.append(f"tasks[{n}] ledger must be true when present")
            elif from_ledger and (task["status"] != "done" or task["attempts"] != 0):
                errors.append(f"tasks[{n}] from the ledger must be done with 0 attempts")
            # A task is done at a commit; a blocked one says why.
            if task["status"] == "done" and not (isinstance(task.get("commit"), str) and task["commit"]):
                errors.append(f"tasks[{n}] is done without a commit")
            if task["status"] == "blocked" and not (isinstance(task.get("failure"), str) and task["failure"]):
                errors.append(f"tasks[{n}] is blocked without a failure")
            if task["status"] == "parked":
                errors += check_parked_task(task, n, tasks, findings)
            else:
                errors += [f"tasks[{n}] is {task['status']} and carries {field}"
                           for field in ("question", "looked", "waits_on") + REPORT_KEYS if field in task]
    if "evidence" in receipt:
        errors += evidence_errors(receipt["evidence"])
    if "doc_standards" in receipt:
        doc_standards = receipt["doc_standards"]
        if not (isinstance(doc_standards, dict) and all(one_of(s, DOC_STANDARDS) for s in doc_standards.values())):
            errors.append(f"doc_standards must map each file to one of {sorted(DOC_STANDARDS)}")
            doc_standards = {}
        for path in doc_standards:
            check_path(path, "doc_standards path")

    if "components" in receipt:
        components = receipt["components"]
        if not isinstance(components, list) or not all(
                isinstance(c, dict) and isinstance(c.get("files"), list) for c in components):
            errors.append("components must be a list of objects, each with a files list")
            components = []
        for c in components:
            for path in c["files"]:
                check_path(path, f"component {c.get('name')!r} file")

    if frozen:
        errors += check_facts(receipt, terminal, findings)

    for fp in expected or []:
        key = fingerprint_key(fp)
        if key is None:
            errors.append(f"fixture fingerprint {fp!r} must have string file, source, rule, target")
        elif key not in prints:
            errors.append(f"fixture fingerprint not found: file={key[0]!r} source={key[1]!r} rule={key[2]!r} target={key[3]!r}")
    return errors


def load(path):
    try:
        return json.loads(Path(path).read_text()), None
    except OSError as exc:
        return None, f"cannot read {path}: {exc.strerror or exc}"
    except RecursionError:
        return None, f"{path} is not valid JSON: nested too deeply"
    except ValueError as exc:  # JSONDecodeError, UnicodeDecodeError, oversized integers
        return None, f"{path} is not valid JSON: {exc}"


def check_reports(receipt, run_dir):
    """Check every Review Report the receipt cites, read from run_dir/reports/."""
    from validate_review_report import validate as validate_report
    cited = []
    records = [r for key in ("stages", "findings") if isinstance(receipt.get(key), list)
               for r in receipt[key] if isinstance(r, dict) and isinstance(r.get("reports"), list)]
    for record in records:
        for rid in record["reports"]:
            if rid not in cited:
                cited.append(rid)
    errors = []
    for rid in cited:
        match = re.fullmatch(r"[^/]+/([a-z0-9-]+)/(r[0-9]+)", rid) if isinstance(rid, str) else None
        if not match:
            errors.append(f"Review Report id {rid!r} is not <run_id>/<stage-slug>/r<round>")
            continue
        path = Path(run_dir) / "reports" / f"{match[1]}-{match[2]}.json"
        report, error = load(path)
        if error:
            errors.append(error)
            continue
        if isinstance(report, dict) and report.get("id") != rid:
            errors.append(f"{path} id {report.get('id')!r} is not the cited id {rid!r}")
        errors += [f"{path}: {e}" for e in validate_report(report, receipt)]
    return errors


def acceptance_line(run_dir, receipt, invalid, use_git):
    """Print whether the run in run_dir is accepted, and return 1 when a decisions file exists and it is not.

    `ACCEPTED` is printed only for a receipt that validated and whose
    decisions file meets `dispose.acceptance`: signed, fully decided and
    unchanged since (plan Closed Decision "`ACCEPTED`"). A run with no
    decisions file is not accepted but is no error, so the exit code of the
    format check stands; a run that was never signed is a normal state, not
    a broken receipt. dispose.py is imported here, not at the top, because
    it imports this module.
    """
    if invalid:
        print("NOT ACCEPTED: the receipt does not validate")
        return 1
    if not (Path(run_dir) / "decisions.json").exists():
        print("NOT ACCEPTED: no decisions file")
        return 0
    from dispose import acceptance
    reasons = acceptance(Path(run_dir), receipt, use_git)
    print("NOT ACCEPTED: " + "; ".join(reasons) if reasons else "ACCEPTED")
    return 1 if reasons else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("receipt", nargs="?")
    source.add_argument("--run-dir", help="run folder: checks its receipt.json and every Review Report it cites")
    parser.add_argument("--fixture", help="Fixture folder holding expected-fingerprints.json")
    parser.add_argument("--git", action="store_true",
                        help="with --run-dir: also check the signed round against the repository")
    args = parser.parse_args(argv)
    if args.git and not args.run_dir:
        parser.error("--git needs --run-dir")
    sys.stdout.reconfigure(errors="backslashreplace")
    if args.run_dir:
        args.receipt = str(Path(args.run_dir) / "receipt.json")
    receipt, error = load(args.receipt)
    errors = [error] if error else []
    if args.fixture and not error and not (isinstance(receipt, dict) and "frozen_at" in receipt):
        errors.append("a Fixture check needs a frozen receipt")
    expected = None
    if args.fixture:
        data, ferror = load(Path(args.fixture) / "expected-fingerprints.json")
        if ferror:
            errors.append(ferror)
        elif not isinstance(data, dict) or not isinstance(data.get("fingerprints"), list):
            errors.append("expected-fingerprints.json must hold a fingerprints list")
        else:
            expected = data["fingerprints"]
    if not error:
        try:
            errors += validate(receipt, expected)
            if args.run_dir and isinstance(receipt, dict):
                errors += check_reports(receipt, args.run_dir)
        except RecursionError:
            errors.append(f"{args.receipt} is nested too deeply to check")
    for line in errors:
        print(f"ERROR: {line}")
    if not errors:
        print(f"PASS: {args.receipt} matches the Run Receipt format")
    status = 1 if errors else 0
    if args.run_dir:
        status = max(status, acceptance_line(args.run_dir, receipt, bool(errors), args.git))
    return status


if __name__ == "__main__":
    sys.exit(main())
