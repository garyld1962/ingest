#!/usr/bin/env python3
"""The Run Receipt of a run the step script drives: its tasks, its checks and every finding of its reviews.

run.py calls this; it has no command line. It writes through run_receipt.py's
own record writer, so a receipt made here is checked by the same rules as one
the Workflow script makes.

Why it exists. The step script first kept what its reviews found in files of
its own (`milestone-reviews.json` and the like) and left the receipt to the
Workflow script, which starts a run of its own after the hand-over. That run
cannot take a finding from another run, so its receipt recorded the Milestone
review as Skipped. Planner run 13 ended Success with eleven findings to
decide while 39 more, six of them high, sat in a file nothing pointed to.

Each record is added when the run learns it: a task when its check passes,
a review's findings when its reports are read, a Stage when it has a result.
So a run that stops has a receipt of what it did, and each Stage's
`recorded_at` is the time it finished. Written in one pass at the end, as it
first was, every Stage carried the same time and a stopped run had nothing.

A session may run any command twice, and a command may die half way. So
nothing here remembers what it sent: every method reads the receipt and adds
only what the receipt lacks. That is also why one fault named by two reviews
stays one finding: the findings already recorded are looked up in the receipt,
not in this process.

The receipt is frozen once the last Stage has a result, or as Blocked when a
stopped run is given up for a new one. Until then it is unfrozen, because a
frozen receipt says the run is over.
"""
import json
import re
from pathlib import Path

from run_receipt import SEVERITY_ORDER, Refused, apply_one
from validate_receipt import FINGERPRINT_FIELDS
from validate_review_report import derived_outcome
from verify import public_evidence

CAUSE = "recorded for the engineer"
"""Why a finding is Recorded and not Open: the step script sends no Fixer for a review's finding."""

LISTS = ("inspected", "not_verified", "considered_rejected")
"""The lists of a reviewer's report that a stored Review Report carries, merged across a review's reviewers."""


def start(runs_root, run_id, plan_sha, base, branch, commands, adversarial, allowed_vendors, follows=None,
          outside_commits=None, models=None):
    """Starts the run's receipt, once. `started_at` is the moment of this call, so it is made when the run starts.

    `adversarial` is whether the repo has the Adversarial review on, and
    `allowed_vendors` its list of vendors. Both are recorded as the repo
    sets them, though the step script runs no such review: a receipt that
    said `off` for a repo that asked for the review would hide that the
    review did not happen. `follows` is the id of the finished run whose
    parked tasks this run builds, when it is such a run. `outside_commits`
    are the commits made on the branch between the run this one replaces
    stopping and this one starting, which no agent of either run made.
    `models` are the models the run will ask for, by task lane and by
    review role, which the certificate prints.
    """
    if (Path(runs_root) / run_id / "receipt.json").exists():
        return
    slug, stamp = run_id.rsplit("--", 1)
    apply_one(runs_root, {"seq": 1, "op": "init", "run": {"plan_slug": slug, "started": stamp}, "plan_sha": plan_sha,
                          "base_sha": base, "launch": {"branch": branch, "commands": commands},
                          **({"follows": follows} if follows else {}),
                          **({"outside_commits": outside_commits} if outside_commits else {}),
                          "settings": {"adversarial_review": "on" if adversarial else "off",
                                       **({"allowed_vendors": allowed_vendors} if allowed_vendors else {}),
                                       **({"models": models} if models else {}),
                                       "task_runner": "steps"}})


class Receipt:
    """One run's receipt on disk, and the records the step script adds to it.

    Two commands of one run can be running at once (two reviews read
    together, say), and the record writer reads the file, changes it and
    writes it back. The caller must therefore hold a lock from before the
    first method call to after the last, or one command's record is lost.
    """

    def __init__(self, runs_root, run_id):
        self.folder, self.runs_root, self.run_id = Path(runs_root) / run_id, runs_root, run_id
        slug, stamp = run_id.rsplit("--", 1)
        self.run = {"plan_slug": slug, "started": stamp}
        self.not_recorded = []
        """The findings the receipt refused in this process, one line each, for the caller to keep."""

    def read(self):
        return json.loads((self.folder / "receipt.json").read_text(encoding="utf-8"))

    def send(self, op, **body):
        """Adds one record under the next free number.

        A number is used once: the record writer refuses one it has seen with
        other content. A record it refuses leaves its number free.
        """
        seq = max(int(number) for number in self.read()["applied"]) + 1
        apply_one(self.runs_root, {"seq": seq, "op": op, "run": self.run, **body})

    def stage(self, name, result, **more):
        """Records a Stage's result unless it has one; a Stage is recorded once and never changed."""
        if all(stage["name"] != name for stage in self.read()["stages"]):
            self.send("stage", stage={"name": name, "result": result, **more})

    def task(self, task):
        if all(known["id"] != task["id"] for known in self.read().get("tasks", [])):
            self.send("task", task=task)

    def evidence(self, at, evidence):
        """Adds one run of checks under the label `at`, once. The last entry's commit is the candidate, so order matters."""
        if all(entry["at"] != at for entry in self.read().get("evidence", [])):
            self.send("set", set={"evidence": [evidence_entry(at, evidence)]})

    def finding(self, rid, found):
        """Records one finding of the report rid, or adds the report to the finding that names the same fault.

        Returns the finding's id, or None when the receipt refused it: that
        costs the one finding, which the caller is told, and not the rest.
        A new finding takes the next id, so the ids run in the order found.
        """
        key = tuple(found.get(field) for field in FINGERPRINT_FIELDS)
        findings = self.read()["findings"]
        known = next((held for held in findings
                      if tuple(held["fingerprint"].get(field) for field in FINGERPRINT_FIELDS) == key), None)
        if known is None:
            fid = f"F-{len(findings) + 1}"
            record = {"id": fid, "fingerprint": dict(zip(FINGERPRINT_FIELDS, key)), "severity": found["severity"],
                      "summary": found["summary"], "evidence": found["evidence"], "reports": [rid],
                      "state": "Recorded", "cause": CAUSE}
            record.update({key: found[key] for key in ("fix", "acceptance_criterion", "quote", "quote_source",
                                                       "location", "failing_test")
                           if isinstance(found.get(key), str)})
            # A line the receipt's check would refuse is left out, which costs the line and not the finding.
            if isinstance(found.get("line"), int) and not isinstance(found["line"], bool) and found["line"] >= 1:
                record["line"] = found["line"]
            if isinstance(found.get("requirements"), list):
                record["requirement_ids"] = [str(item) for item in found["requirements"]]
            try:
                self.send("finding", finding=record)
            except Refused as refused:
                self.not_recorded.append(f"{rid}: {found.get('file')}: {found['summary']} ({refused})")
                return None
            return fid
        update = {"id": known["id"]}
        if rid not in known["reports"]:
            update["reports"] = [rid]
        if SEVERITY_ORDER.index(found["severity"]) > SEVERITY_ORDER.index(known["severity"]):
            update.update(severity=found["severity"], raised_by=rid)
        if len(update) > 1:
            self.send("finding", finding=update)
        return known["id"]

    def judge(self, fid, mark):
        """Adds to a finding what the judging decided of it, once: its `judged` and, when it has one, its disposition."""
        if "judged" not in next(held for held in self.read()["findings"] if held["id"] == fid):
            self.send("finding", finding={"id": fid, **mark})

    def fixed(self, fid, cause):
        """Records that a finding's fault was fixed and the fix proved, once. `cause` names the commit and the proof."""
        if next(held for held in self.read()["findings"] if held["id"] == fid)["state"] != "Verified":
            self.send("finding", finding={"id": fid, "state": "Verified", "cause": cause})

    def needs_decision(self, fid, reason):
        """Hands a finding to the engineer with the reason, unless it has a disposition already."""
        if "disposition" not in next(held for held in self.read()["findings"] if held["id"] == fid):
            self.send("finding", finding={"id": fid, "disposition": "needs_decision", "disposition_reason": reason})

    def review(self, stage, round_no, collected):
        """Records a review's findings and its Review Report, once; returns the report's id.

        One report stands for all the review's reviewers, as in the Workflow
        script. A reviewer that gave no report is listed under `not_verified`,
        so the receipt shows what nobody read. The report file is written
        last, so a review that has one is whole and is not sent again.
        """
        slug = stage.lower().replace(" ", "-")
        rid = f"{self.run_id}/{slug}/r{round_no}"
        if (self.folder / "reports" / f"{slug}-r{round_no}.json").exists():
            return rid
        cited = []
        for found in collected["findings"]:
            fid = self.finding(rid, found)
            if fid and fid not in cited:
                cited.append(fid)
        report = {name: [] for name in LISTS}
        claims = []
        missing, skipped = [], []
        if not collected["reviewers"] and stage != "Implementation":
            missing.append(stage)
        for reviewer in collected["reviewers"]:
            if reviewer["status"] == "skipped" and reviewer.get("optional") is True:
                skipped.append(reviewer["name"])
                continue
            if reviewer["status"] != "ok":
                missing.append(reviewer["name"])
                report["not_verified"].append(f"reviewer {reviewer['name']} gave no report")
                continue
            given = json.loads(Path(reviewer["result_file"]).read_text(encoding="utf-8"))
            for name in LISTS:
                report[name] += [item for item in given.get(name, []) if item not in report[name]]
            claims += given.get("absence_claims", [])
        report["considered_rejected"] += collected.get("outside_the_plan", [])
        # One reviewer may claim that a surface holds no fault while another could not check it;
        # the report format then asks for the claim to be listed as dropped.
        unchecked = set(report["not_verified"])
        dropped = [claim for claim in claims if claim["surface"] in unchecked]
        by_id = {held["id"]: held["severity"] for held in self.read()["findings"]}
        self.send("report", report={
            "stage": stage, "round": round_no, "outcome": "Block" if missing else derived_outcome({by_id[fid] for fid in cited}),
            "incomplete_reviewers": missing, "skipped_optional_reviewers": skipped,
            **report, "findings": cited, "absence_claims": [claim for claim in claims if claim not in dropped],
            **({"dropped_absence_claims": dropped} if dropped else {})})
        return rid

    def set(self, **values):
        self.send("set", set=values)

    def frozen(self):
        return "frozen_at" in self.read()

    def freeze(self, terminal_state, plan):
        if not self.frozen():
            self.send("freeze", terminal_state=terminal_state, plan=plan)
        elif not (self.folder / "shacl_report.json").exists():
            from context_graph import refresh
            refresh(self.folder)


def requirement_id(value):
    """A Requirement id as the plan's and a criterion's ids are compared: upper-case, without a PRD's prefix.

    A criterion that cites PZA-FR-5 must match the FR-5 the plan lists, or
    every criterion of a PRD with prefixed ids counts as outside the plan.
    """
    text = str(value).strip().upper()
    found = re.search(r"(?:^|-)(FR-[0-9]+)$", text)
    return found.group(1) if found else text


def scope_to_plan(collected, requirements):
    """PRD acceptance's findings without the criteria that cite only Requirements this plan does not cover.

    A plan may cover one phase of a larger PRD. Such a criterion is not this
    plan's to meet, so it is listed under considered_rejected and is no
    finding. A plan that names no Requirement, or a criterion that cites
    none, is checked in full.
    """
    covered = {requirement_id(item) for item in requirements}
    covered = {item for item in covered if re.fullmatch(r"FR-[0-9]+", item)}
    if not covered:
        return collected
    def outside(found):
        cited = found.get("requirements") or []
        return bool(cited) and not any(requirement_id(item) in covered for item in cited)
    return {**collected, "findings": [found for found in collected["findings"] if not outside(found)],
            "outside_the_plan": [
                f"outside this plan: {found.get('acceptance_criterion') or found['target']} cites "
                f"{', '.join(requirement_id(item) for item in found['requirements'])}, which this plan does not cover"
                for found in collected["findings"] if outside(found)]}


def evidence_entry(at, evidence):
    """One entry of the receipt's evidence: what was checked at which commit, without the checks' output.

    The output of a check is for the Fixer; a receipt keeps what ran and how it ended.
    """
    return {"at": at, **{key: value for key, value in public_evidence(evidence).items()
                        if key in ("commit", "dirty", "passed", "duration_ms", "checks")}}
