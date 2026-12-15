#!/usr/bin/env python3
"""The judging of a run's findings: judges establish facts about each finding, and a table decides what becomes of it.

Usage:
  run_judging.py check --batch <batch file> --file <verdict file>
  run_judging.py check --faults <faults file> --file <second-pass file>
  run_judging.py check --report <report file> --file <report judge's file>

run.py calls the rest; `check` is for a judge to run on its own file before it
stops. It prints one JSON object and exits 0 unless its arguments are wrong.

Reviewers can report the same Defect through different lenses. Triage Judges
check those claims and group related Findings before the Lead Engineer sees them.

The judges do not decide. A judge reads the code and states facts about each
finding: whether it is real, what the spec says, how a fix could be proved,
how many files a fix touches. `decide` then applies one table to those facts,
so the same facts always give the same outcome and the rule can be read and
changed here, in one place.

There are two passes. In the first, the findings are split into batches by
file and each batch has a judge of its own, so no judge reads a hundred
findings. A judge names the findings in its batch that are one fault. In the
second, one judge sees every fault and reads none of them again: it merges
the faults that two batches each reported, and where two judges stated facts
that cannot both be true it settles the question from the code and the spec.
A run whose findings fit one batch has no second pass.

Nothing is fixed here. The outcome `fix candidate` says a fix could be held
to a proof and is small; sending an agent to make it is a later decision.

One more judge works in the middle of a build and not at its end: the judge
of a report an Implementer wrote when it could not finish its task. It has a
prompt and a check of its own (`report_prompt`, `report_errors`), because it
reads one report and not a batch, and states other facts. The table above
is not applied to what it answers.
"""
import argparse
import json
from pathlib import Path
import shlex
import sys

from prompt_slices import Sources
import run_review
from workflow_schema import VERSION, SEVERITIES, proof

BATCH = 20
"""Findings one judge is given at most, unless one file alone has more. The trial's judges had 10 to 24 each."""

MAX_FILES = 3
"""A fix that touches more files than this is no fix candidate: it is a change an engineer should plan."""

REAL = ("yes", "partly", "no")
SEVERITY = ("none", *reversed(SEVERITIES))
"""A judge's grades, lowest first. `none` is for a finding that is not real."""

HIGH = SEVERITIES[:2]
SPEC = ("states", "silent", "contradicts")
PROOFS = ("regression_test", "mutation_proof")
FIX_KINDS = ("code", "test", "docs", "migration", "spec")

IMPLEMENTER_SOURCE = "implementer-report"
"""The source of a finding made from an Implementer's report. run.py writes such a finding under this name, and
`decide` knows by it that a fault stopped a task."""

FIX, ASK, RECORD, DROP = "fix candidate", "ask the owner", "record", "drop"
"""The outcomes, in the order the engineer reads them."""

REPORT_KEYS = ("real", "checked", "why", "spec", "spec_ref", "needs_owner", "owner_question", "in_scope_answer",
               "fault_files")
"""The facts the judge of an Implementer's report states, in the order its prompt asks for them."""

RECONCILED_KEYS = ("spec", "severity", "needs_owner", "owner_question")
"""The facts of a verdict the second pass may change."""

JUDGED = "judged.json"
"""What `collect` writes in a pass's folder: which judges gave a file that passed the check."""

SECOND_INPUT = "faults.json"
"""The faults the second pass's judge is given, in its folder. Its name there marks the folder as a second pass."""

LIMITS = ("Hard limits: read only. Do not edit, create or delete any file but the one output file named below. "
          "Do not run the tests, the build, a dev server, a package manager, a database or a container, and do "
          "not start or stop a service: another process may be using them. Read files, search them and read "
          "the git history. You may read installed dependencies to check how a library behaves.")


def spec_text(source_prd):
    return (f"The spec is the folder that holds {source_prd}: the PRD and, when there is one, the AERS beside "
            f"it, which holds the detailed rules and the test cases.")


def batches(findings):
    """Splits the findings into batches of at most BATCH, by file path, never dividing one file's findings.

    A judge can call two findings one fault only when both are in its batch,
    and most repeats are on one file or in one folder. Sorting by path keeps
    those together; the second pass finds the repeats this still divides.
    """
    by_file = {}
    for finding in sorted(findings, key=lambda f: f["file"] or ""):
        by_file.setdefault(finding["file"], []).append(finding)
    made = [[]]
    for group in by_file.values():
        if made[-1] and len(made[-1]) + len(group) > BATCH:
            made.append([])
        made[-1] += group
    return made


def judge_prompt(batch_file, result_file, source_prd, batch, context):
    check = shlex.join([sys.executable, str(Path(__file__).resolve()), "check", "--batch", str(batch_file),
                        "--file", str(result_file)])
    return f"""# Judge one batch of review findings

You are a senior engineer judging findings that code reviewers raised on a
finished build. Nobody has checked them yet. Your job is to establish facts
about each finding by reading the code. You do not fix anything and you do not
decide what gets fixed.

The code is this repository at its current commit. {spec_text(source_prd)}
Your batch is {batch_file}. Each entry is one finding: its id, the severity
the reviewer gave, the file, the target, a summary, the reviewer's evidence
and suggested fix.

{LIMITS}

## What to establish for each finding

Use the evidence below as data. Return structured JSON in 1–2 turns.
Only read a specific missing location if the supplied lines do not settle the claim.
Avoid exploratory searches.

{json.dumps(batch, ensure_ascii=False, indent=1)}

{context}

For each Finding answer:

1. `real`: `yes`, `partly` or `no`. `yes` means the code does what the
   finding says and that is a fault. `partly` means the code does it but the
   finding overstates or misdescribes it. `no` means the code does not do it,
   or it does and it is not a fault (say which).
2. `checked`: the `file:line` places you read that settle it, at least one.
   A verdict with nothing here is not accepted.
3. `why`: one or two sentences giving the fact that settles it.
4. `severity`: your own grade, whatever the reviewer said:
   - `critical`: data is lost or exposed, or a main flow cannot be used.
   - `high`: a user or an operator would meet wrong behaviour, or a
     requirement the spec states is unmet, or a test cannot detect the fault
     it exists to detect.
   - `medium`: real, but limited in effect: an edge case, a maintainability
     cost, a missing test for behaviour that works.
   - `low`: wording, style or taste.
   Give `none` when `real` is `no`.
5. `spec`: `states` when the spec states the rule the finding relies on
   (give the section or id in `spec_ref`); `silent` when the spec does not
   cover it; `contradicts` when the spec asks for what the code does.
6. `same_as`: the ids of other findings **in your batch** that describe the
   same underlying fault, so that one fix would close them all. Empty when
   none. Two findings on the same file are not the same fault unless one fix
   closes both.
7. `related_elsewhere`: free text, only when you can see that the same fault
   also lives in a file outside your batch (name the file). Otherwise empty.
8. `proof`: how a fix could be proved, one of:
   - `regression_test`: a test can be written that fails on today's code and
     passes once it is fixed.
   - `mutation_proof`: the fault is in a test, or in a rule of the form
     "only this code may do X". The proof is to break the guarded behaviour
     on purpose and see the repaired test fail.
   - `none`: neither works (a doc wording, a comment, a design preference).
   Say in `proof_how` what the test or the break would be, in one sentence.
9. `fix_kind`: `code`, `test`, `docs`, `migration` or `spec` (the spec itself
   has to change or be decided).
10. `fix_files`: your estimate of how many files a fix touches (a number).
11. `needs_owner`: `true` only when fixing it needs a decision the spec does
    not make (say which decision in `owner_question`). Needing proof or
    effort is not a reason.

Do not add findings of your own. If you notice something else, leave it out.

## Output

Write a JSON array to {result_file}, one object per finding, in the batch's
order, with exactly these keys:

`id`, `real`, `checked` (list of strings), `why`, `severity`, `spec`,
`spec_ref`, `same_as` (list), `related_elsewhere`, `proof`, `proof_how`,
`fix_kind`, `fix_files`, `needs_owner`, `owner_question`.

Then run `{check}` and correct the file until it prints "ok": true.

Your final message: one line with the count of `yes`, `partly` and `no`.
"""


def second_prompt(faults_file, result_file, judges, source_prd):
    check = shlex.join([sys.executable, str(Path(__file__).resolve()), "check", "--faults", str(faults_file),
                        "--file", str(result_file)])
    return f"""# Second pass: merge repeats across batches and reconcile disagreements

{judges} judges each checked one batch of review findings against this
codebase and could not see each other's batches. Their verdicts were merged
into the faults in {faults_file} (one object per fault, id `X-<n>`). You see
all of them. Your job:

1. **Find repeats across batches.** Two faults are the same when one fix
   would close both (the same missing test reported under the test file and
   under the code file, the same unguarded call reported in two places that
   one change repairs). Two faults that need two separate changes are not
   the same, even when they have one cause: list those as `linked` instead.
2. **Find disagreements.** Where two faults that are the same or linked
   carry facts that cannot both be right (one says the spec states the rule
   and the other says the spec is silent or needs the owner; different
   severities for the same thing), reconcile them by reading the code and the
   spec yourself. Cite what you read.

The code is this repository at its current commit. {spec_text(source_prd)}

{LIMITS} Do not re-judge faults that are not in a repeat or a disagreement,
and add no findings of your own.

Write one file, {result_file}:

```
{{"merge": [{{"faults": ["X-3", "X-41"], "why": "one sentence"}}],
 "linked": [{{"faults": ["X-2", "X-30"], "why": "one sentence"}}],
 "reconciled": [{{"faults": ["X-2", "X-30"], "question": "what they disagreed on",
              "answer": "the fact", "checked": ["file:line"],
              "set": {{"spec": "states|silent|contradicts", "severity": "critical|high|medium|low",
                      "needs_owner": true, "owner_question": "..."}}}}]}}
```

`set` holds only the facts that change, and applies to every fault listed.
Every `reconciled` entry needs a non-empty `checked`. All three lists must be
present, empty when there is nothing to list.

Then run `{check}` and correct the file until it prints "ok": true.

Final message: one line with the counts of merge, linked and reconciled.
"""


def report_prompt(report_file, task_file, write_scope, result_file, source_prd):
    """The prompt of the judge of one report an Implementer wrote in the middle of a build.

    The judge is started on a model alone, with no agent definition that
    takes its write tools away, so the prompt is all that holds it to
    reading. The script cannot tell whether a file is the Implementer's own to
    edit as the task means it, so the prompt asks the judge to.

    @param write_scope - the task's write scope, as the paths its front matter lists
    """
    check = shlex.join([sys.executable, str(Path(__file__).resolve()), "check", "--report", str(report_file),
                        "--file", str(result_file)])
    scope = "\n".join(f"- `{path}`" for path in write_scope)
    return f"""# Judge one report from an Implementer

You are a senior engineer reading one report that an Implementer wrote in the
middle of a build, before its task is set aside. Nobody has checked the
report yet. Your job is to establish facts about it by reading the code and
the spec. You fix nothing and you decide nothing.

You edit and create no file but your result file, {result_file}, and you
commit nothing. Nothing but this prompt holds you to that.

The report is {report_file}. The task the Implementer was building is
{task_file}. The code is this repository at its current commit.
{spec_text(source_prd)}

The Implementer may edit only the files in the task's write scope:

{scope}

{LIMITS}

## What the report holds

The report is one JSON object. Its `kind` is `question` or `fault`; a
report with no `kind` is a question.

- A question says the Implementer met a choice it could not make alone. It holds
  the question and `looked`, the places the Implementer read before asking.
- A fault says the task cannot be finished because code outside its write
  scope is wrong. It holds `fault` (what is wrong), `files` (the files the
  Implementer says are wrong), `failing` (the test or command of this task
  that cannot pass) and `looked`.

## What to establish

Read the task, then the places the report names, then the spec. Answer:

1. `real`: `yes`, `partly` or `no`. For a fault: whether the files named are
   wrong as the Implementer says. For a question: whether the choice is open as
   the Implementer says. `partly` means there is something in it but the report
   overstates or misdescribes it. A fault whose files are all inside the
   task's own write scope is `no`: the Implementer may edit those files, so it
   can make the repair itself. Nothing else makes this test, so make it.
2. `checked`: the `file:line` places you read that settle it, at least one.
   An answer with nothing here is not accepted.
3. `why`: one or two sentences giving the fact that settles it.
4. `spec`: `states` when the spec states the rule the report turns on (give
   the section or id in `spec_ref`); `silent` when the spec does not cover
   it; `contradicts` when the spec asks for what the code does today.
5. `needs_owner`: `true` only when the spec does not settle the matter. Then
   say in `owner_question` which decision is missing. Needing proof or
   effort is not a reason.
6. `in_scope_answer`: `true` only when the spec answers the Implementer and the
   task can be built with no change outside its write scope. It needs a
   `spec_ref`, and it cannot be `true` when `needs_owner` is.
7. `fault_files`: the files you found the fault in, as paths from the top of
   the repository (`src/store.ts`, never `/home/...` and never with `..`).
   Empty when you found none. Give what you found, which may differ from
   what the Implementer named.

`needs_owner: true` sends the report to the engineer as a question, and the
run then makes no fix for it. Say it only when the spec does not settle the
matter.

Add no findings of your own. If you notice something else, leave it out.

## Output

Write one JSON object to {result_file}, with exactly these keys:

`real`, `checked` (list of strings), `why`, `spec`, `spec_ref`,
`needs_owner` (true or false), `owner_question`, `in_scope_answer` (true or
false), `fault_files` (list of strings).

Then run `{check}` and correct the file until it prints "ok": true.

Your final message: one line with `real`, `needs_owner` and
`in_scope_answer`.
"""


def write_manifest(out, judges):
    """The manifest run.py reads a review's agents from, under the name and with the keys run_review.py gives it."""
    (out / run_review.MANIFEST).write_text(json.dumps({"reviewers": judges}, indent=1) + "\n", encoding="utf-8")


def prepare(out, findings, source_prd, model, root=None, plan_rel=None):
    """Writes the first pass's batches, prompts and manifest in `out`.

    @param findings - the receipt's findings, each with its id, fingerprint, severity, summary and evidence
    """
    out.mkdir(parents=True, exist_ok=True)
    judges = []
    sources = Sources(root or Path.cwd(), "HEAD", source_prd, plan_rel)
    for number, batch in enumerate(batches([{
            "id": f["id"], "reported_severity": f["severity"], "domain": f["fingerprint"].get("source"),
            "file": f["fingerprint"].get("file"), "target": f["fingerprint"].get("target"),
            "rule": f["fingerprint"].get("rule"), "summary": f["summary"], "evidence": f["evidence"],
            "suggested_fix": f.get("fix"),
            **{k: f[k] for k in ("line", "quote", "quote_source", "location", "acceptance_criterion",
                                 "requirement_ids", "spec_ref") if k in f}} for f in findings]), 1):
        name = f"judge-{number}"
        batch_file, result_file = out / f"{name}.batch.json", out / f"{name}.result.json"
        batch_file.write_text(json.dumps(batch, indent=1) + "\n", encoding="utf-8")
        prompt_file = out / f"{name}.prompt.md"
        prompt_file.write_text(judge_prompt(batch_file, result_file, source_prd, batch,
                                            sources.batch_context(batch)), encoding="utf-8")
        judges.append({"name": name, "model": model, "prompt_file": str(prompt_file),
                       "result_file": str(result_file), "batch_file": str(batch_file)})
    write_manifest(out, judges)


def prepare_second(out, first_out, source_prd, model):
    """Writes the second pass's faults, prompt and manifest in `out`, from the first pass's verdicts."""
    out.mkdir(parents=True, exist_ok=True)
    findings, verdicts = judged(first_out)
    faults = []
    for number, ids in enumerate(groups(verdicts), 1):
        members = [verdicts[i] for i in ids]
        lead = leader(members)
        faults.append({"fault": f"X-{number}", "findings": ids, "file": findings[lead["id"]]["file"],
                       "real": lead["real"], "severity": lead["severity"], "summary": findings[lead["id"]]["summary"],
                       "judge_why": lead["why"], "checked": lead["checked"],
                       **{key: lead.get(key) for key in ("spec", "spec_ref", "proof", "fix_kind", "needs_owner",
                                                         "owner_question", "related_elsewhere")}})
    faults_file, result_file = out / SECOND_INPUT, out / "second-pass.result.json"
    faults_file.write_text(json.dumps(faults, indent=1) + "\n", encoding="utf-8")
    prompt_file = out / "second-pass.prompt.md"
    ok = sum(1 for judge in json.loads((first_out / JUDGED).read_text(encoding="utf-8"))["judges"]
             if judge["status"] == "ok")
    prompt_file.write_text(second_prompt(faults_file, result_file, ok, source_prd), encoding="utf-8")
    write_manifest(out, [{"name": "second-pass", "model": model, "prompt_file": str(prompt_file),
                          "result_file": str(result_file)}])


def one_of(value, allowed):
    return isinstance(value, str) and value in allowed


def verdict_errors(batch, verdicts):
    """What is wrong with a judge's file for its batch; empty when it can be used.

    The table reads every one of these facts, so a verdict that lacks one
    cannot be decided. `checked` is required because a verdict that cites
    nothing the judge read is another unchecked claim.
    """
    if not isinstance(verdicts, list) or not all(isinstance(v, dict) for v in verdicts):
        return ["the file must hold a JSON array of objects"]
    ids = [finding["id"] for finding in batch]
    given = [v.get("id") for v in verdicts]
    errors = [f"no verdict for {i}" for i in ids if i not in given]
    errors += [f"{i} is not in the batch" for i in given if i not in ids]
    errors += [f"{i} has more than one verdict" for i in sorted(set(ids)) if given.count(i) > 1]
    for v in (v for v in verdicts if v.get("id") in ids):
        said = []
        for key, allowed in (("real", REAL), ("severity", SEVERITY), ("spec", SPEC), ("proof", (*PROOFS, "none")),
                             ("fix_kind", FIX_KINDS)):
            value = proof(v.get(key)) if key == "proof" else v.get(key)
            if not one_of(value, allowed):
                said.append(f"{key} must be one of {', '.join(allowed)}")
        checked = v.get("checked")
        if not isinstance(checked, list) or not checked or not all(isinstance(c, str) and c for c in checked):
            said.append("checked must be a non-empty list of file:line strings")
        if not isinstance(v.get("why"), str) or not v["why"]:
            said.append("why must be a sentence")
        if not isinstance(v.get("same_as", []), list):
            said.append("same_as must be a list of ids")
        if isinstance(v.get("fix_files"), bool) or not isinstance(v.get("fix_files"), int):
            said.append("fix_files must be a whole number")
        if not isinstance(v.get("needs_owner"), bool):
            said.append("needs_owner must be true or false")
        errors += [f"{v['id']}: {text}" for text in said]
    return errors


def second_errors(faults, given):
    """What is wrong with the second pass's file for the faults it was given; empty when it can be used."""
    if not isinstance(given, dict):
        return ["the file must hold one JSON object"]
    known = {fault["fault"] for fault in faults}
    errors = []
    for name in ("merge", "linked", "reconciled"):
        entries = given.get(name)
        if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
            errors.append(f"{name} must be a list of objects")
            continue
        for at, entry in enumerate(entries, 1):
            listed = entry.get("faults")
            if not isinstance(listed, list) or not listed or not all(x in known for x in listed):
                errors.append(f"{name} {at}: faults must be a non-empty list of fault ids from the faults file")
            if name != "reconciled":
                continue
            if not isinstance(entry.get("checked"), list) or not entry["checked"]:
                errors.append(f"reconciled {at}: checked must be a non-empty list")
            changed = entry.get("set", {})
            if not isinstance(changed, dict) or any(key not in RECONCILED_KEYS for key in changed):
                errors.append(f"reconciled {at}: set may hold only {', '.join(RECONCILED_KEYS)}")
                continue
            if "spec" in changed and not one_of(changed["spec"], SPEC):
                errors.append(f"reconciled {at}: set.spec must be one of {', '.join(SPEC)}")
            if "severity" in changed and not one_of(changed["severity"], SEVERITY[1:]):
                errors.append(f"reconciled {at}: set.severity must be one of {', '.join(SEVERITY[1:])}")
            if "needs_owner" in changed and not isinstance(changed["needs_owner"], bool):
                errors.append(f"reconciled {at}: set.needs_owner must be true or false")
    return errors


def repo_path(value):
    """Whether a value is a path from the top of the repository: not absolute, with no backslash and no `..` part.

    run.py holds an Implementer's report to the same rule under the same name.
    The two modules do not import each other, so a change to one of them
    has to be made in both.
    """
    return (isinstance(value, str) and bool(value.strip()) and not value.startswith("/") and "\\" not in value
            and ".." not in value.split("/"))


def report_errors(report, verdict):
    """What is wrong with the file of the judge of an Implementer's report; empty when it can be used.

    The run parks the task, gives it to an Implementer again or asks the
    engineer on these facts alone, so an answer that lacks one cannot be
    acted on. An answer that says the task can go on names the place in
    the spec that says so, because the next Implementer is told to read it.

    @param report - the Implementer's object. Nothing here reads it: `check` gives every checker what its judge was given.
    """
    if not isinstance(verdict, dict):
        return ["the file must hold one JSON object"]
    errors = [f"{key} is missing" for key in REPORT_KEYS if key not in verdict]
    if errors:
        return errors
    for key, allowed in (("real", REAL), ("spec", SPEC)):
        if not one_of(verdict[key], allowed):
            errors.append(f"{key} must be one of {', '.join(allowed)}")
    checked = verdict["checked"]
    if not isinstance(checked, list) or not checked or not all(isinstance(c, str) and c for c in checked):
        errors.append("checked must be a non-empty list of file:line strings")
    if not isinstance(verdict["why"], str) or not verdict["why"]:
        errors.append("why must be a sentence")
    for key in ("needs_owner", "in_scope_answer"):
        if not isinstance(verdict[key], bool):
            errors.append(f"{key} must be true or false")
    if verdict["in_scope_answer"] is True:
        if not isinstance(verdict["spec_ref"], str) or not verdict["spec_ref"].strip():
            errors.append("in_scope_answer is true, so spec_ref must name the place in the spec")
        if verdict["needs_owner"] is True:
            errors.append("in_scope_answer and needs_owner cannot both be true")
    files = verdict["fault_files"]
    if not isinstance(files, list):
        errors.append("fault_files must be a list of paths")
    else:
        errors += [f"fault_files must be a list of paths from the top of the repository, which {path!r} is not"
                   for path in files if not repo_path(path)]
    return errors


def check(given_file, against_file, errors_of):
    """Checks one judge's file against what the judge was given, as the object `check` prints."""
    try:
        errors = errors_of(json.loads(against_file.read_text(encoding="utf-8")),
                           json.loads(given_file.read_text(encoding="utf-8")))
    except (OSError, ValueError, RecursionError) as error:
        errors = [f"a file cannot be read as JSON: {error}"]
    return {"ok": not errors, "errors": errors}


def collect(out):
    """Checks each judge's file of a pass and writes which can be used; returns what `review-done` reads.

    A file that fails the check is not used at all, as with a reviewer's
    report: its judge is run again, and after that its findings go to the
    engineer unjudged.
    """
    manifest = json.loads((out / run_review.MANIFEST).read_text(encoding="utf-8"))
    judges = []
    for judge in manifest["reviewers"]:
        path = Path(judge["result_file"])
        entry = {"name": judge["name"], "result_file": str(path)}
        if not path.is_file():
            judges.append({**entry, "status": "missing", "errors": ["the judge wrote no file"]})
            continue
        checked = (check(path, Path(judge["batch_file"]), verdict_errors) if "batch_file" in judge
                   else check(path, out / SECOND_INPUT, second_errors))
        judges.append({**entry, "status": "ok"} if checked["ok"]
                      else {**entry, "status": "invalid", "errors": checked["errors"]})
    problems = [judge for judge in judges if judge["status"] != "ok"]
    result = {"ok": not problems, "judges": judges, "problems": problems}
    (out / JUDGED).write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return result


def judged(first_out):
    """The first pass's findings by id, and the verdicts of the judges whose file passed the check, by id."""
    manifest = json.loads((first_out / run_review.MANIFEST).read_text(encoding="utf-8"))
    usable = {judge["name"] for judge in json.loads((first_out / JUDGED).read_text(encoding="utf-8"))["judges"]
              if judge["status"] == "ok"}
    findings, verdicts = {}, {}
    for judge in manifest["reviewers"]:
        findings.update({f["id"]: f for f in json.loads(Path(judge["batch_file"]).read_text(encoding="utf-8"))})
        if judge["name"] in usable:
            verdicts.update({v["id"]: v for v in json.loads(Path(judge["result_file"]).read_text(encoding="utf-8"))})
    for verdict in verdicts.values():
        verdict["proof"] = proof(verdict.get("proof"))
    return findings, verdicts


def number_of(finding_id):
    """A finding id's number, so F-10 sorts after F-9."""
    return int(finding_id.rsplit("-", 1)[1])


def groups(verdicts, also=()):
    """The findings that are one fault, as lists of ids: those a judge joined with `same_as`, and those in `also`."""
    parent = {i: i for i in verdicts}

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    joined = [[i, *(v.get("same_as") or [])] for i, v in verdicts.items()] + list(also)
    for ids in joined:
        ids = [i for i in ids if i in parent]
        for other in ids[1:]:
            parent[root(other)] = root(ids[0])
    found = {}
    for i in sorted(verdicts, key=number_of):
        found.setdefault(root(i), []).append(i)
    return list(found.values())


def leader(members):
    """The verdict that speaks for a fault: the gravest of those that found it real, or of all when none did."""
    real = [m for m in members if m["real"] != "no"]
    return max(real or members, key=lambda m: SEVERITY.index(m["severity"]))


def outcome(members, grave=False):
    """The decision table: what becomes of a fault, and why. The rows are tried in order and the first that fits decides.

    Ask the Product Owner when the spec leaves the decision open. A Defect
    that stopped a Task counts as high impact. A lower-severity test gap
    needs both a rule in the spec and an independent proof to qualify.

    @param grave - whether the fault stopped a task, so that the judges' grade does not decide its row
    """
    real = [m for m in members if m["real"] != "no"]
    if not real:
        return DROP, "no judge found it real"
    lead = leader(members)
    if any(m["needs_owner"] for m in real) or lead["fix_kind"] == "spec" or lead["spec"] == "contradicts":
        return ASK, "the spec does not decide it"
    high = grave or lead["severity"] in HIGH
    provable = proof(lead["proof"]) in PROOFS
    if not high and lead["fix_kind"] == "test" and not (provable and lead["spec"] == "states"):
        return RECORD, "a lower-severity gap in the tests"
    backed = high or lead["spec"] == "states"
    if provable and backed and lead["fix_files"] <= MAX_FILES:
        # The reason is kept in the receipt, and must not claim a grade the judges did not give.
        graded = "stopped a task" if grave else lead["severity"]
        return FIX, f"{graded}, spec {lead['spec']}, proof by {proof(lead['proof'])}"
    if not provable:
        return RECORD, "no proof a fix could be held to"
    if not backed:
        return RECORD, "medium or low that the spec does not state"
    return RECORD, f"a fix touches more than {MAX_FILES} files"


def decide(first_out, second_out):
    """Makes the run's faults from both passes' files and gives each its outcome; returns what faults.json holds.

    @param second_out - the second pass's folder, or None when the run had none

    A finding no judge gave a usable verdict on is kept as a fault of its
    own with the outcome `record`, so the judging can lose no finding.

    A fault with a finding made from an Implementer's report carries `grave`.
    Its `severity` stays the judges' grade, and no other fault has the key.
    """
    findings, verdicts = judged(first_out)
    second = {"merge": [], "linked": [], "reconciled": []}
    members_of = {}
    if second_out and json.loads((second_out / JUDGED).read_text(encoding="utf-8"))["ok"]:
        second = json.loads((second_out / "second-pass.result.json").read_text(encoding="utf-8"))
        members_of = {fault["fault"]: fault["findings"]
                      for fault in json.loads((second_out / SECOND_INPUT).read_text(encoding="utf-8"))}
    for entry in second["reconciled"]:
        for fault in entry["faults"]:
            for i in members_of[fault]:
                verdicts[i] = {**verdicts[i], **entry.get("set", {})}
    merged = [[i for fault in entry["faults"] for i in members_of[fault]] for entry in second["merge"]]
    faults = []
    for ids in groups(verdicts, merged):
        members = [verdicts[i] for i in ids]
        lead = leader(members)
        grave = any(findings[i]["domain"] == IMPLEMENTER_SOURCE for i in ids)
        result, reason = outcome(members, grave)
        # A rejected claim has no judge grade. Keep its reported severity for the audit.
        level = findings[lead["id"]]["reported_severity"] if lead["severity"] == "none" else lead["severity"]
        faults.append({"ids": ids, "lead": lead["id"], "outcome": result, "reason": reason, "severity": level,
                       "file": findings[lead["id"]]["file"], "summary": findings[lead["id"]]["summary"],
                       "evidence": findings[lead["id"]]["evidence"],
                       "suggested_fix": findings[lead["id"]].get("suggested_fix") or "",
                       "why": lead["why"], "checked": lead["checked"], "proof": lead["proof"],
                       "proof_how": lead.get("proof_how") or "", "fix_kind": lead["fix_kind"], "spec": lead["spec"],
                       "spec_ref": lead.get("spec_ref") or "",
                       "owner_question": next((m["owner_question"] for m in members if m.get("owner_question")), ""),
                       "related_elsewhere": "; ".join(m["related_elsewhere"] for m in members
                                                      if m.get("related_elsewhere")),
                       **({"grave": True} if grave else {})})
    not_judged = sorted((i for i in findings if i not in verdicts), key=number_of)
    faults += [{"ids": [i], "outcome": RECORD, "reason": "no judge gave a verdict on it",
                "severity": findings[i]["reported_severity"], "file": findings[i]["file"],
                "summary": findings[i]["summary"]} for i in not_judged]
    faults.sort(key=lambda f: ((FIX, ASK, RECORD, DROP).index(f["outcome"]), -SEVERITY.index(f["severity"]),
                               f["file"] or ""))
    return {"schema_version": VERSION, "findings": len(findings), "not_judged": not_judged, "faults": faults,
            "outcomes": {name: sum(1 for f in faults if f["outcome"] == name) for name in (FIX, ASK, RECORD, DROP)},
            "linked": [{"findings": [members_of[fault] for fault in entry["faults"]], "why": entry.get("why", "")}
                       for entry in second["linked"]]}


def fix_eligible(fault, fix_severity="all"):
    """Whether a fix candidate meets the repo's `auto_fix_severity` threshold (`all` or `high`)."""
    if fault.get("outcome") != FIX:
        return False
    if fix_severity == "high":
        return fault.get("severity") in HIGH or bool(fault.get("grave"))
    return True


def marks(decided, auto_defer, fix, fix_severity="all"):
    """What the receipt is told of each judged finding, by finding id: its `judged` and, mostly, a disposition.

    This is where an outcome becomes something the engineer does or does not
    have to read. The receipt counts a finding as waiting for him unless it
    is dismissed, a duplicate or deferred here, or fixed later.

    - `drop`: every finding of the fault is dismissed.
    - A fault of several findings: the one that speaks for it carries the
      fault's mark, and the others are its duplicates, so the Issue Log
      files one Issue.
    - `ask the owner`, and a high or critical fault that is only recorded:
      needs a decision.
    - A fault that stopped a task (`grave`) and is only recorded: needs a
      decision whatever its grade, and is never deferred. Its task stays
      parked until someone acts on it.
    - A fix candidate gets no disposition while the run is to fix it
      (`auto_fix`): run.py gives it one when the fix is proved or removed,
      and a disposition cannot be taken back. With `auto_fix` off it needs
      a decision.
    - `record` at medium or low: deferred when the repo lets the run dispose
      of those (`auto_defer`), and otherwise left waiting.

    A finding no judge gave a verdict on gets no mark and waits as before.

    @param decided - what `decide` returned
    @param fix - whether the run goes on to fix the fix candidates
    """
    found = {}
    for fault in decided["faults"]:
        if "lead" not in fault:
            continue
        judged = {"outcome": fault["outcome"], "reason": fault["reason"], "severity": fault["severity"],
                  "checked": fault["checked"]}
        if fault["outcome"] == DROP:
            lead_mark = {"disposition": "dismissed", "disposition_reason": fault["why"]}
        elif fault["outcome"] == ASK:
            lead_mark = {"disposition": "needs_decision", "disposition_reason": fault["owner_question"] or fault["why"]}
        elif fault["outcome"] == FIX:
            if fix and fix_eligible(fault, fix_severity):
                lead_mark = {}
            elif fix:
                if auto_defer:
                    lead_mark = {
                        "disposition": "deferred",
                        "disposition_reason": f"deferred by auto_fix_severity ({fix_severity}): {fault['reason']}",
                        "reentry_condition": "Reassess when a later run reports the same file, rule and target.",
                    }
                else:
                    lead_mark = {
                        "disposition": "needs_decision",
                        "disposition_reason": f"a fix candidate below auto_fix_severity ({fix_severity}): {fault['reason']}",
                    }
            else:
                lead_mark = {"disposition": "needs_decision",
                             "disposition_reason": f"a fix candidate, and auto_fix is off: {fault['reason']}"}
        elif fault["severity"] in HIGH or fault.get("grave"):
            lead_mark = {"disposition": "needs_decision", "disposition_reason": fault["reason"]}
        elif auto_defer:
            lead_mark = {"disposition": "deferred", "disposition_reason": fault["reason"],
                         "reentry_condition": "Reassess when a later run reports the same file, rule and target."}
        else:
            lead_mark = {}
        for i in fault["ids"]:
            if i == fault["lead"] or fault["outcome"] == DROP:
                found[i] = {"judged": judged, **lead_mark}
            else:
                found[i] = {"judged": judged, "disposition": "duplicate", "duplicate_of": fault["lead"],
                            "disposition_reason": f"one fix closes it and {fault['lead']}"}
    return found


def main(argv=None):
    """Runs `check` and prints its JSON object; exit 0 unless the arguments are wrong."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    checker = parser.add_subparsers(dest="command", required=True).add_parser("check")
    given = checker.add_mutually_exclusive_group(required=True)
    given.add_argument("--batch", help="the batch a first-pass judge was given")
    given.add_argument("--faults", help="the faults the second pass's judge was given")
    given.add_argument("--report", help="the Implementer's report the report's judge was given")
    checker.add_argument("--file", required=True, help="the file the judge wrote")
    args = parser.parse_args(argv)
    if args.batch:
        result = check(Path(args.file), Path(args.batch), verdict_errors)
    elif args.faults:
        result = check(Path(args.file), Path(args.faults), second_errors)
    else:
        result = check(Path(args.file), Path(args.report), report_errors)
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
