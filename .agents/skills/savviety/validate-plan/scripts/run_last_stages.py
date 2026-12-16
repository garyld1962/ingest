#!/usr/bin/env python3
"""What the step script (run.py) sends the agents of the Stages around the tasks and the reviews.

These are PRD validation, before the first task, and the Documentation
pass, Plan alignment, PRD acceptance and the Run Report, after the Domain
review. run.py decides when each runs and reads what comes back; this file
holds what each agent is told. It has no command line.

"""
import json
import shlex
import subprocess
import sys
from pathlib import Path

import run_review

HERE = Path(__file__).resolve().parent

VERDICTS = ("Ready", "Partially ready", "Not ready")
"""The verdicts of PRD validation; a run goes on after the first two."""

RECHECK_RULES = ("restating-doc-comment", "plan-reference-in-comment", "stale-doc-comment")
"""The rules the Documentation pass re-check reports under.

A missing reason is not among them: nobody but the code's author can supply
it, so a later pass that reported one would ask for a guess.
"""

BULK_RULES = ("restating-doc-comment", "plan-reference-in-comment")
"""The two rules reported once per file, with the file's path as target."""


def script_command(script, *args):
    return shlex.join([sys.executable, str(HERE / script), *map(str, args)])


def changes(root, base):
    """Every file the run changed, with its Change Kind and Documentation Standard, as change_kind.py prints them."""
    done = subprocess.run([sys.executable, str(HERE / "change_kind.py"), "--instructions", "CLAUDE.md", "--base", base],
                          cwd=root, capture_output=True, text=True)
    if done.returncode != 0:
        raise ValueError(f"change_kind.py failed: {done.stderr.strip()}")
    return json.loads(done.stdout)


def rules_of(name, file="SKILL.md"):
    """How a prompt names a skill whose rules an agent is to follow: the name and, when found, the file.

    An agent on Claude can call a skill by name. An agent on another
    platform has no such skill and no `claude/` folder, so a prompt that
    gave only the name left it to guess the rules. The file is looked for
    under the folder that holds this script's skill: the installed skills,
    or `shared/` in this repository. A platform may keep its rules in a
    hidden folder there, so the search goes down the whole tree.
    """
    found = sorted(HERE.parents[1].glob(f"**/{name}/{file}"))
    return f"the {name} skill (read its rules in {found[0]})" if found else f"the {name} skill"


def readiness_prompt(source_prd, result_file):
    """PRD validation, for a plan that records no readiness or whose PRD has changed since it did."""
    return (
        "PRD validation. Do NOT edit files.\n"
        f"Compute the \"Automated readiness check (for callers)\" of {rules_of('_internal/aers-readiness')}, with "
        f"{rules_of('_internal/ontology-readiness')} for the ontology half, on the folder that holds {source_prd}. "
        "Do not interview anyone.\n"
        f"Write one JSON object to the file {result_file} and no other file: verdict (Ready, Partially ready or "
        "Not ready, read from the composite score), scores {structural, ontology, composite} and gaps (a list of "
        "strings, one line per gap). Then reply with one line: the verdict.\n")


def read_readiness(result_file):
    """The readiness an agent wrote, or the reason it cannot be used."""
    try:
        given = json.loads(Path(result_file).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return None, f"{result_file} cannot be read: {error}"
    gaps = given.get("gaps", []) if isinstance(given, dict) else None
    if not isinstance(given, dict) or given.get("verdict") not in VERDICTS \
            or not (isinstance(gaps, list) and all(isinstance(gap, str) for gap in gaps)):
        return None, f"{result_file} must hold a verdict from {list(VERDICTS)} and gaps as a list of strings"
    scores = given.get("scores") if isinstance(given.get("scores"), dict) else {}
    return {"verdict": given["verdict"], "gaps": gaps, **scores, "by": "scored by this run"}, None


def standard_list(files, standards, standards_dir):
    return "\n".join(f"- {path}: {standards_dir}/{standards[path]}.md" for path in files)


def doc_pass_prompt(files, standards, standards_dir, branch, plan_rel, plan, base):
    """The Documentation pass: correct what is wrong and remove what says nothing, editing comments only.

    No reviewer's finding is sent to a Fixer, so this pass is the one
    place a restating comment or a plan id is taken out. It is told to keep
    text when unsure whether it is a reason, because a deleted reason cannot
    be got back.
    """
    closed = plan["closed_decisions"]
    return "\n\n".join([
        f"Documentation pass on branch {branch}. In the changed code files below, check the code elements this "
        f"run added or changed in logic against each file's Documentation Standard (file: standard):\n"
        f"{standard_list(files, standards, standards_dir)}",
        f"`git diff {base}..HEAD` shows what the run changed. A change of whitespace or layout alone changes no "
        f"element, and an element the run left unchanged is outside the standard: leave its comment as it is, "
        f"present or absent.",
        "Correct each comment on an element in scope that no longer matches the code. When a comment agrees with "
        "a Requirement and the code does not, the code is at fault: change nothing and name the element in your "
        "reply.",
        "Comments are for the outliers: the places where a competent developer reading the code would stop and "
        "ask why it is done this way. Delete a comment or tag on an element in scope that does not answer such a "
        "question: one that says what the code does, or what the name, the signature and the types say; a "
        "summary of a function, a type or a file; one that only says the code implements a requirement or points "
        "to a document. In a comment that mixes a summary with a reason, keep the reason and delete the rest. An "
        "element with no comment needs none from you.",
        f"Run `{script_command('comment_ids.py', '--plan', plan_rel, '--since', base)}`. It lists the plan "
        f"and requirement ids in comments. Remove each id: keep the rest of a comment that gives a reason, and "
        f"delete a comment that holds nothing else. In a test file, leave a comment that holds a Test Case id "
        f"when no test name in that file carries the same id, and name the file in your reply.",
        "Never delete a reason: text that says why the code is not written the usual way, or a fact about a "
        "value that a reader would otherwise get wrong (a zero that does not mean off, an unexpected unit, an "
        "order a caller relies on). When unsure whether text is a reason, keep it; when it only describes, "
        "delete it. Leave tool directives and licence headers alone.",
        "Add reasoning only where a Decision Record, the plan or a Requirement states it, in plain words and "
        "without its id; otherwise leave the reasoning out. Do not write [inferred] text. Edit only comments in "
        "these files; change no code and no other file.",
        (("Closed decisions (your edits must not contradict any of them):\n- " + "\n- ".join(closed) + "\n")
         if closed else "") +
        f"The acceptance checks of the plan ({plan_rel}) must still pass after your edits. Where correcting or "
        f"adding a comment would contradict a closed decision or make an acceptance check fail (a file the plan "
        f"requires to be an unchanged copy, say), leave that file as it is and name it in your reply.",
        "NEVER stage or commit anything under docs/runs/.",
        f"Do not run the build or the tests: a script checks your commit. If you changed anything, commit with "
        f"subject \"docs(documentation-pass): <summary>\" and trailer \"Plan-SHA: {plan['plan_sha']}\", with no "
        f"\"Task N from\" footer. Leave no uncommitted change. Reply with one line.",
    ]) + "\n"


def recheck_prompt(files, standards, standards_dir, plan_rel, base, result_file):
    """The Documentation pass re-check, which edits nothing and reports what the pass left wrong."""
    return (
        f"Documentation pass re-check. Do NOT edit files. In the changed code files below, check the code "
        f"elements this run added or changed in logic (`git diff {base}..HEAD` shows them; a change of "
        f"whitespace or layout alone changes no element) against each file's Documentation Standard "
        f"(file: standard):\n{standard_list(files, standards, standards_dir)}\n"
        f"Report nothing about an element the run left unchanged, and nothing about an element that has no "
        f"comment. Missing reasoning is not a fault here: reasoning is written with the code or taken from a "
        f"source, never guessed by a later pass.\n"
        f"Run `{script_command('comment_ids.py', '--plan', plan_rel, '--since', base)}` and report what it "
        f"still lists.\n"
        f"Report each fault as a severity 'high' finding with source 'documentation-pass' and one of these "
        f"rules: {', '.join(RECHECK_RULES)}. For stale-doc-comment, target = the name of the element at fault. "
        f"For {' and '.join(BULK_RULES)}, report at most one finding per file under each rule, with target = the "
        f"file's path and every element at fault named in the evidence. List each file you checked in inspected."
        f"\n\n{run_review.report_text(result_file, True)}\n")


PARKED_CRITERION = (
    "A criterion that only a parked task could meet is no finding: list it under not_verified as "
    "`parked: <criterion id> waits on task <n>`. A criterion that built and parked tasks share is checked for "
    "the built part, and an unmet built part is a finding as usual.")
"""What PRD acceptance does with a criterion a parked task was to meet; `claude/prd-acceptance/SKILL.md` says the same."""


def alignment_prompt(plan_rel, commit_range, result_file, progress="", outside_commits=None):
    """Plan alignment: each task as specified, and no change no task asked for.

    `progress` is the text that says which tasks ran and which are parked
    (`run_review.progress_text`); with none the prompt is what it was
    before a run could park a task.
    """
    told = f"\n\n{progress} Raise no `task-not-implemented` finding for a parked task." if progress else ""
    if outside_commits:
        shas = ", ".join(entry["commit"] for entry in outside_commits)
        told += (
            f"\n\nPre-restart commits (outside_commits): {shas}. "
            f"Only in these commits, treat edits to the plan folder {plan_rel} or its PRD, AERS, ONTOLOGY, or ADR "
            "documents as authorized pre-run amendments (for example, to resolve a Contract Lint blocker). "
            "Put these amendments in considered_rejected and do not report them as 'unplanned-change' in findings. "
            "Review application and test code in these commits normally, even alongside an amendment."
        )
    return (
        f"Plan-alignment check: re-read {plan_rel} and compare it with the diff {commit_range}. Do NOT edit "
        f"files. Raise a severity 'high' finding with source 'plan-alignment' and rule 'task-not-implemented' "
        f"for each task not implemented as specified (target = \"Task <n>\"), and one with rule "
        f"'unplanned-change' for each change no task asked for (target = the changed symbol or path). "
        f"Documentation Comments required by a Documentation Standard are planned work, not an unplanned change. "
        f"Put lock-file changes, semver patch-only version bumps, formatter-only changes (whitespace or quotes, "
        f"no AST change; if unsure it does not qualify) and generated-file changes in considered_rejected, not "
        f"in findings. Leave the files under docs/runs/ out: they are the run's own records."
        f"\n\n{run_review.report_text(result_file, False)}{told}\n")


def acceptance_prompt(source_prd, branch, result_file, plan_rel="", progress=""):
    """PRD acceptance: every Acceptance Criterion against the work on the branch.

    With `progress`, the text that says which tasks ran and which are
    parked, the reviewer is given the plan folder too, so that it can read
    what each task covers, and the rule for a criterion a parked task was
    to meet. With none the prompt is what it was before a run could park.
    """
    folder = str(Path(source_prd).parent)
    told = (f"\n\nThe work was built from the plan in {plan_rel}; read its tasks to see what each covers. "
            f"{progress} {PARKED_CRITERION}") if progress else ""
    return (
        f"Apply {rules_of('prd-acceptance')} in pipeline mode on the PRD folder {folder}. Do NOT edit "
        f"files. Check every Acceptance Criterion against the work on branch {branch}. List each criterion you "
        f"checked (its id) in inspected. Return each unmet criterion as a severity 'high' finding with source "
        f"'prd-acceptance', rule 'unmet-criterion', target = the criterion's id, acceptance_criterion = the "
        f"criterion's id, requirements = a list of the Requirement ids (FR-<n>) the criterion cites, file = the "
        f"file most responsible, and its evidence. Return no finding for a met criterion."
        f"\n\n{run_review.report_text(result_file, False)}{told}\n")


def report_prompt(run_id, tasks):
    """The Run Report: one agent writes the plain-words parts and a script writes every number.

    The agent reads no code, so it explains the Issues as they were recorded.
    Every count, state, commit and path in the page comes from the receipt
    and the log through run_report.py.
    """
    run_dir, prose = f"docs/runs/{run_id}", f"docs/runs/{run_id}/report-prose.json"
    def line(task):
        # Only a done task has a commit: a parked one was set aside on a question, and a blocked one failed.
        if task["status"] == "parked":
            return (f"- task {task['id']}: parked, asks: {task['question']}" if "question" in task else
                    f"- task {task['id']}: parked, waits on {', '.join(str(i) for i in task['waits_on'])}")
        if task["status"] == "blocked":
            return f"- task {task['id']}: blocked"
        return f"- task {task['id']}: {task['status']} at {task['commit']}"
    listed = [line(task) for task in tasks] or ["- none ran"]
    parked = ["Say in `outcome` how many tasks were parked and that each waits for an answer. Do not answer a "
              "question yourself."] if any(task["status"] == "parked" for task in tasks) else []
    return "\n".join([
        "You write the plain-words parts of a Run Report for a person. Read no code and edit no file but the one "
        "named below, and never stage or commit anything.",
        f"The run {run_id} is frozen. Its tasks:", *listed, *parked,
        f"1. Run `{script_command('issue_log.py', 'list', '--issues-dir', 'docs/issues', '--run', run_id)}`. It "
        f"prints the Issues this run sighted. Read their summary, consequence, evidence, level and state.",
        f"2. Read the rules of {rules_of('simplify', 'references/output.md')} and write to {prose} the JSON "
        "{\"outcome\": \"<one or two sentences on how the run ended>\", \"issues\": {\"<issue id>\": \"<text>\"}}. "
        "For each Issue say what goes wrong, for whom and how likely, in plain words. Use only ids from step 1. "
        "Leave out counts, commits and paths: the script adds them.",
        f"3. Run `{script_command('run_report.py', '--run-dir', run_dir, '--issues-dir', 'docs/issues', '--prose', prose)}`."
        " It prints the report's path. If it exits non-zero, fix the prose file as its message says "
        "and run it once more.",
        "4. Reply with one line: the path it printed, or what went wrong.",
    ]) + "\n"


def sync_issue_log(root, run_id, plan_sha):
    """Applies the frozen receipt to the Issue Log and commits what changed under docs/issues; returns a note.

    A sync that fails changes nothing about the run: its receipt is frozen
    already. The note says what happened, for the session to pass on.
    """
    done = subprocess.run([sys.executable, str(HERE / "issue_log.py"), "sync", "--run-dir", f"docs/runs/{run_id}"],
                          cwd=root, capture_output=True, text=True)
    if done.returncode != 0:
        return f"the sync failed: {(done.stderr or done.stdout).strip()}"
    changed = subprocess.run(["git", "status", "--porcelain", "--", "docs/issues"], cwd=root, capture_output=True,
                             text=True).stdout.strip()
    if not changed:
        return "nothing to record"
    paths = ["docs/issues"]
    folder = root / "docs/runs" / run_id
    if (folder / "context_graph.jsonld").exists():
        from context_graph import refresh
        refresh(folder)
        paths.extend(str(folder.relative_to(root) / name) for name in ("context_graph.jsonld", "shacl_report.json"))
    subprocess.run(["git", "add", "--", *paths], cwd=root, capture_output=True)
    committed = subprocess.run(["git", "commit", "-q", "-m", f"chore(issues): record the issues of {run_id}",
                                "-m", f"Plan-SHA: {plan_sha}", "--", *paths], cwd=root, capture_output=True,
                               text=True)
    return "committed" if committed.returncode == 0 else f"the commit failed: {committed.stderr.strip()}"
