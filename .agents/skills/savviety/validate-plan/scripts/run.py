#!/usr/bin/env python3
"""The step script of a plan run: it names the next step, runs each task's checks itself and keeps the run's state.

Usage:
  run.py next   --plan <plan-folder>     print the next step as one JSON object
  run.py done   --step <id>              check the task the step built and record it
  run.py review-done --review <id>       read the reports of a Milestone review's agents
  run.py fix-done --fix <id>             prove the fix of a judged fault, and remove one that is not proved
  run.py report-judged --report <id>     read what the judge of an Implementer's report wrote, and act on it
  run.py checkpoint --plan <plan-folder> run the whole plan's checks; names a Fixer when one fails
  run.py readiness-done --plan <plan-folder>  read PRD validation's result
  run.py doc-pass-done --plan <plan-folder>   check the Documentation pass's commit
  run.py final-checks --plan <plan-folder>    run the whole plan's checks on the last commit
  run.py restart --plan <plan-folder>    give up a run that stopped and start a new one on the same branch
  run.py follow-on --plan <plan-folder>  build a finished run's parked tasks in a new run, once they are answered
  run.py status [--plan <plan-folder>]   print the run and its steps
  run.py continue-note                     print a reminder when a run is unfinished (for a SessionStart hook)

Run from the repository root. This is how /execute-plan runs a plan. It covers every Stage but the Adversarial
review, which it records as not supported: tasks are built one at a time,
in plan order, up to three attempts each. There are no parallel tasks yet.

The first `next` reports ignored settings under `settings_not_read`. Sessions
continue by calling `next` from the repository root.

What holds the state:
  - The plan's ledger (`ledger.jsonl`, committed by ledger.py) says which
    tasks are done. It is the only record of "done"; this script never
    marks a task done itself.
  - A SQLite file at `<git common dir>/savviety/run.db` holds each run's id and
    one row per attempt. It is inside `.git` so that it is never committed
    and every worktree of the repository sees the same run. Deleting it loses
    the attempt counts and the run id, never a finished task.

A step is an attempt at one task. `next` gives the same step again while it
is open, so a session that died mid-task does not use up an attempt. Before
it does, it checks whether the task was in fact built (the Implementer committed
and the session died before `done`): then it records the task and moves on,
so nothing finished is built twice.

An Implementer that meets a choice the PRD, the spec and the plan do not settle
commits nothing and writes a question file, which its prompt names. The
script then parks the task and every task that depends on it: it puts the
branch back to where the task's first attempt started, removes the untracked
files the Implementer left, and records the question in the `parked` table. The
other tasks are built. Only a question parks a task; one that fails its
check three times still stops the run. `done` and `next` both look for the
question before anything else (`take_up`), so a session lost after the
Implementer asked starts no second Implementer. A run that parked a task and built
nothing stops as `blocked`: its reviews would have no change to read.

One judge reads the Implementer's file before the park. The command that finds
the file records it in the `report` table and moves it; the step stays
open. `next` names the judge, and names it again until `report-judged` has
read its file. A judge's file that fails its check is asked for once more,
and after a second the task is parked on the Implementer's word alone.

A parked report that names a fault in a file outside the task's write scope
becomes a finding of the receipt when the last task is built or parked
(`implementer_findings`), so the judging and the fix step at the end of the run
treat it as they treat a reviewer's. A report the judge gave to the owner of
the spec makes none: it stays a question for the engineer.

A Milestone review does not hold up the tasks. When a task that ends a
milestone is recorded, the script writes the selected Reviewers' prompts
(run_review.py) and `next` names them once, to be started in the background;
the next task is built meanwhile. The run finishes only when every review's
reports are read. What they found is committed with the run's id, for the
engineer, and judged with the run's other findings when the Stages are done.

When every task is built, `next` names the Checkpoint: one command,
`checkpoint`, which runs every task's checks and the repository's lint,
build and tests on the whole change (verify.py, called here and not through
an agent). A failed check is the one thing a Fixer is sent for: the
command prints its step, and is run again when the agent stops, up to three
rounds. The rounds are committed with the run's id.

When the checks pass, one agent does what a script cannot: it tries
the changed flow end to end. It is started
and read as a Milestone review's reviewers are, and what it finds is
recorded with the Checkpoint for the engineer.

The Domain review starts at the same moment, on the whole change: one
reviewer for each Domain that applies (run_domain_review.py), all in the
background. Its findings are committed with the run's id.

Before the first task, PRD validation: the readiness the plan records
stands while its PRD is unchanged, and otherwise one agent scores the PRD.
After the Domain review come the Documentation pass (one agent edits
comments, a script checks its commit, a reviewer re-checks), Plan alignment
and PRD acceptance, whose three reviewers run together. When the
Documentation pass or a fix committed anything, the final checks judge the
last commit. Proved documentation/comment-only changes carry forward the complete
Checkpoint's results; code changes run the whole plan's checks again.

Then the run's findings are judged (run_judging.py). Each finding is still a
reviewer's claim, and two Domains often report one fault. Judges read the
code and state facts about each finding, a second judge merges the faults
two batches each reported, and a table gives each fault an outcome: a fix
candidate, a question for the owner of the spec, a record, or dropped as not
real. The run then acts on the outcomes, so that the engineer reads only
what needs him. It marks each finding in the receipt: not real is dismissed,
a repeat is a duplicate, a real fault at medium or low is deferred, and a
question or a grave fault nobody can prove a fix for needs a decision. It
sends one agent at a time to fix each fix candidate and holds the fix to its
proof itself (run_fix.py, `fix-done`): a fix that is not proved is removed.
The last full run of the checks comes after the fixes, and when it fails
with fixes in place they are all removed and it runs again, so a review's
finding cannot cost a run its checks. The faults are committed as
`faults.json` beside the receipt, and how each fix ended as `fixes.json`,
which the Run Report counts the fixes from.

The run has a Run Receipt (run_step_receipt.py), started with the run. It
holds every task, every round of checks and every finding of every review.
Every command ends by adding what the run has learned since the last one, so
each Stage is recorded when it gets its result and a run that stops has a
receipt of what it did. When the last Stage has a result it is frozen as
Success and committed, the Issue Log is brought up to date, and one agent
writes the Run Report. A run that stops before that says why and leaves its
receipt unfrozen, in `.git`, and names the file.

A run that stopped (`next` says `blocked`: a task failed three times, the
PRD is not ready, the Checkpoint still fails, the Documentation pass's
commit failed a check) gives the same answer however often it is asked.
`restart` is the way on: it freezes that run's receipt as Blocked, commits
it, and starts a new run of the same plan folder on the same branch. The
plan folder's current run is always the last one started; the earlier runs
stay in the database and in `docs/runs`.

Every command is logged with its times, and the finished run commits
`timeline.json`: how long each agent, each review and each run of checks
took. measure.py cannot say that for a run made here, because it reads the
records Claude Code keeps of a Workflow, and this run has none.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import shlex
import sys
import tempfile
import time

# Never emit __pycache__/*.pyc inside target repos whose .gitignore omits Python bytecode.
sys.dont_write_bytecode = True

import ledger
import run_domain_review
import run_fix
import run_judging
import run_last_stages
import run_receipt
import run_report
import run_review
import scope_check
from workflow_schema import receipt_view
from run_prompts import CO_TENANCY, TEST_GUIDANCE, implementer_prompt, code_rules
import run_step_receipt
import verify
from validate_plan import MILESTONE_EVERY, parse_plan
from validate_receipt import REPORT_KEYS, STAGES, answered_by_fix, set_aside

ATTEMPTS = 3
"""Attempts a task gets before the run stops and says so; the Workflow script allows the same."""

CHECK_ROUNDS = 3
"""Times the Checkpoint runs the whole plan's checks: the first, and once after each of two Fixers."""

FLOW_CHECK = "checkpoint"
"""What the `tasks` column of a review holds for the Checkpoint's agent, which reviews no milestone."""

DOMAINS = "domain-review"
"""What the `tasks` column of a review holds for the Domain review, which reads the whole run."""

DOC_CHECK, ALIGNMENT, ACCEPTANCE = "documentation-pass", "plan-alignment", "prd-acceptance"
"""What the `tasks` column holds for the one reviewer of each of the last three Stages."""

JUDGING, SECOND_PASS = "judging", "judging-second-pass"
"""What the `tasks` column holds for the two passes of the judging of the run's findings (run_judging.py).

The judges are started, waited for and run again as a review's agents are,
so each pass is a row of `review`. It is a review of no Stage: its files are
verdicts on findings, not findings, and nothing of it goes in the receipt.
"""

JUDGES = (JUDGING, SECOND_PASS)

NOT_MILESTONES = (FLOW_CHECK, DOMAINS, DOC_CHECK, ALIGNMENT, ACCEPTANCE, *JUDGES)
"""Every review that reads the whole run and so is no Milestone review."""

STAGE_OF = {FLOW_CHECK: "Checkpoint", DOMAINS: "Domain review", DOC_CHECK: "Documentation pass",
            ALIGNMENT: "Plan alignment", ACCEPTANCE: "PRD acceptance"}
"""The Stage whose Review Report each of those reviews writes."""

READY = ("Ready", "Partially ready")
"""The verdicts of PRD validation a run goes on after."""

OUTPUT_TAIL = 1500
"""Characters of a failed check's output a retry is shown: enough for the error, not a whole log."""


def git(root, *args):
    """The output of a git command in root, stripped; an empty string when it fails."""
    done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else ""


def state_dir(root):
    """The folder that holds the run's database and prompt files: `savviety` in the git common directory."""
    common = git(root, "rev-parse", "--git-common-dir")
    if not common:
        raise ValueError(f"{root} is not a git repository")
    folder = (root / common).resolve() / "savviety"
    (folder / "steps").mkdir(parents=True, exist_ok=True)
    return folder


TABLES = """
    CREATE TABLE IF NOT EXISTS run (run_id TEXT PRIMARY KEY, plan TEXT NOT NULL, started TEXT NOT NULL,
                                    base TEXT NOT NULL, finished TEXT, after TEXT);
    CREATE TABLE IF NOT EXISTS step (id INTEGER PRIMARY KEY AUTOINCREMENT, plan TEXT NOT NULL,
                                     task INTEGER NOT NULL, attempt INTEGER NOT NULL,
                                     state TEXT NOT NULL, head TEXT NOT NULL, started TEXT NOT NULL,
                                     ended TEXT, note TEXT, run TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS review (id INTEGER PRIMARY KEY AUTOINCREMENT, plan TEXT NOT NULL,
                                       range TEXT NOT NULL, tasks TEXT NOT NULL, out TEXT NOT NULL,
                                       state TEXT NOT NULL, tries INTEGER NOT NULL DEFAULT 0,
                                       run TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS checkpoint (id INTEGER PRIMARY KEY AUTOINCREMENT, plan TEXT NOT NULL,
                                           head TEXT NOT NULL, passed INTEGER NOT NULL, summary TEXT NOT NULL,
                                           run TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS fact (run TEXT NOT NULL, name TEXT NOT NULL, value TEXT NOT NULL,
                                     PRIMARY KEY (run, name));
    CREATE TABLE IF NOT EXISTS fix (id INTEGER PRIMARY KEY AUTOINCREMENT, plan TEXT NOT NULL, run TEXT NOT NULL,
                                    fault TEXT NOT NULL, head TEXT NOT NULL, state TEXT NOT NULL, note TEXT,
                                    started TEXT NOT NULL, ended TEXT);
    CREATE TABLE IF NOT EXISTS event (id INTEGER PRIMARY KEY AUTOINCREMENT, plan TEXT NOT NULL,
                                      command TEXT NOT NULL, started REAL NOT NULL, ended REAL NOT NULL,
                                      result TEXT NOT NULL, run TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS parked (run TEXT NOT NULL, task INTEGER NOT NULL, question TEXT, looked TEXT,
                                       waits_on TEXT, attempts INTEGER NOT NULL, at TEXT NOT NULL,
                                       PRIMARY KEY (run, task));
    CREATE TABLE IF NOT EXISTS report (id INTEGER PRIMARY KEY AUTOINCREMENT, run TEXT NOT NULL,
                                       task INTEGER NOT NULL, step INTEGER NOT NULL, kind TEXT NOT NULL,
                                       text TEXT NOT NULL, file TEXT NOT NULL, tries INTEGER NOT NULL DEFAULT 0,
                                       verdict TEXT, outcome TEXT, finding TEXT, at TEXT NOT NULL);
"""
"""The run database. A plan folder can have several runs, one after another, so every row names its run.

`after` is the stopped run a run was started in place of. `run` is the last
column of the tables that also keep `plan`, because that is where a database
made before runs had rows of their own gets it added.

`parked` has one row for each task a run set aside. The task whose Implementer
asked has `question` and `looked`. A task set aside because it depends on
one that asked has `waits_on`, the ids of every asking task it depends on,
directly or through another. `looked` and `waits_on` are JSON lists.

`report` has one row for each report an Implementer wrote, a question or a fault,
from the command that took it up. It is a table of its own, and `parked`
has no column for it, because `open_db` gives an older database a table it
lacks and never a column. `text` is the Implementer's object as JSON, kept
because the file is not read a second time. `file` is where the report file
was moved to. `tries` is the number of the judge's files read. `verdict` is
the judge's object as JSON, once a file of the judge has passed its check.
`outcome` is NULL while the run has still to act on the report: its step
stays open all that time, and this is all that says the Implementer is not to
be started again. `finding` is the id of the receipt's finding made from
the report.
"""


def keyed_by_plan(db):
    """Whether the database was made while a plan folder could have one run only, and so is keyed by the plan."""
    columns = [row["name"] for row in db.execute("PRAGMA table_info(run)")]
    return bool(columns) and "after" not in columns


def key_by_run(db):
    """Changes a database keyed by the plan into one keyed by the run, in place, keeping every row.

    `CREATE TABLE IF NOT EXISTS` leaves an existing table as it is, so
    without this an older database would keep `plan` as the key of `run` and
    a second run of a plan could not be stored. Each plan had exactly one
    run, so every row's run is known from its plan. It is one transaction:
    a command that dies in it leaves the old database whole, and one that
    waited for it finds the work done and does nothing.
    """
    db.execute("BEGIN IMMEDIATE")
    try:
        if keyed_by_plan(db):
            tables = {row["name"] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            db.execute("ALTER TABLE run RENAME TO run_by_plan")
            db.execute("CREATE TABLE run (run_id TEXT PRIMARY KEY, plan TEXT NOT NULL, started TEXT NOT NULL, "
                       "base TEXT NOT NULL, finished TEXT, after TEXT)")
            db.execute("INSERT INTO run (run_id, plan, started, base, finished) "
                       "SELECT run_id, plan, started, base, finished FROM run_by_plan ORDER BY started")
            db.execute("DROP TABLE run_by_plan")
            for table in tables & {"step", "review", "checkpoint", "event"}:
                db.execute(f"ALTER TABLE {table} ADD COLUMN run TEXT NOT NULL DEFAULT ''")
                db.execute(f"UPDATE {table} SET run = COALESCE((SELECT run_id FROM run WHERE run.plan = {table}.plan), '')")
            if "fact" in tables:
                db.execute("ALTER TABLE fact RENAME TO fact_by_plan")
                db.execute("CREATE TABLE fact (run TEXT NOT NULL, name TEXT NOT NULL, value TEXT NOT NULL, "
                           "PRIMARY KEY (run, name))")
                db.execute("INSERT INTO fact (run, name, value) SELECT run.run_id, old.name, old.value "
                           "FROM fact_by_plan old JOIN run ON run.plan = old.plan")
                db.execute("DROP TABLE fact_by_plan")
        db.commit()
    except BaseException:
        db.rollback()
        raise


def open_db(root):
    """The run database, created on first use, and re-keyed on first use when an older script made it."""
    db = sqlite3.connect(state_dir(root) / "run.db", timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    if keyed_by_plan(db):
        key_by_run(db)
    db.executescript(TABLES)
    # Existing checkouts keep their run IDs, attempts and dependency history.
    with db:
        db.execute("BEGIN IMMEDIATE")
        for table in ("step", "parked", "report", "review"):
            old, new = ("stories", "tasks") if table == "review" else ("story", "task")
            if any(row["name"] == old for row in db.execute(f"PRAGMA table_info({table})")):
                db.execute(f"ALTER TABLE {table} RENAME COLUMN {old} TO {new}")
    return db


def current_run(db, plan_rel):
    """The plan folder's run: the last one started, since a new run replaces the stopped one before it. None before the first."""
    return db.execute("SELECT * FROM run WHERE plan = ? ORDER BY rowid DESC LIMIT 1", (plan_rel,)).fetchone()


def run_by_id(db, run_id):
    return db.execute("SELECT * FROM run WHERE run_id = ?", (run_id,)).fetchone()


def fact(db, run_id, name):
    """One thing a run has closed outside the tasks and reviews (PRD validation's result, say), or None."""
    row = db.execute("SELECT value FROM fact WHERE run = ? AND name = ?", (run_id, name)).fetchone()
    return row["value"] if row else None


def set_fact(db, run_id, name, value):
    db.execute("INSERT OR REPLACE INTO fact (run, name, value) VALUES (?, ?, ?)", (run_id, name, value))
    db.commit()


def drop_fact(db, run_id, name):
    db.execute("DELETE FROM fact WHERE run = ? AND name = ?", (run_id, name))
    db.commit()


def now():
    """The current time in UTC, to the second."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def repo_settings(root):
    """The `## Commands` section of the repository's CLAUDE.md: each setting's text, and one level of nesting.

    The section is not read as YAML. A command is free text (`find . -name "*.py" | xargs ...`), and a
    YAML reader turns `lint: true` into a boolean and stops at a colon inside a command. A setting with
    no value on its line and indented `key: value` lines under it (`task_models`) becomes a mapping,
    and one with `- item` lines under it (`allowed_vendors`) becomes a list.
    """
    try:
        lines = (root / "CLAUDE.md").read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    settings, inside, parent = {}, False, None
    for line in lines:
        if line.startswith("## "):
            inside = line.strip() == "## Commands"
            continue
        top = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*):\s*(.*)$", line) if inside else None
        nested = re.match(r"^\s+([A-Za-z_][A-Za-z0-9_-]*):\s*(\S.*)$", line) if inside else None
        item = re.match(r"^\s*-\s+(\S.*)$", line) if inside and parent else None
        if item:
            if not isinstance(settings[parent], list):
                settings[parent] = []
            settings[parent].append(item.group(1).split("#")[0].strip().strip("\"'"))
        elif top:
            name, value = top.group(1), top.group(2).strip()
            parent = name if not value else None
            settings[name] = value if value else {}
        elif nested and parent:
            settings[parent][nested.group(1)] = nested.group(2).split("#")[0].strip()
    if "auto_dispose_minor" in settings:
        settings.setdefault("auto_defer", settings["auto_dispose_minor"])
    return settings


def switch(settings, name):
    """An on/off setting's value without a trailing comment, or None when the repository does not set it."""
    value = settings.get(name)
    return value.split("#")[0].strip() if isinstance(value, str) else None


def listed(settings, name):
    """A list setting's items, written `[a, b]` on the setting's line or as `- a` lines under it.

    An empty list when the repository sets none, or writes the setting some
    other way: a bare `allowed_vendors: openai` names no vendor, because the
    receipt's checker takes a list and nothing else.
    """
    value = settings.get(name)
    if isinstance(value, list):
        return [item for item in value if item]
    inline = re.fullmatch(r"\[(.*)\]", value.split("#")[0].strip()) if isinstance(value, str) else None
    return [item.strip().strip("\"'") for item in inline.group(1).split(",") if item.strip().strip("\"'")] if inline else []


IGNORED_SETTINGS = {
    "milestone_every": f"the plan is held to the default, a milestone or a waiver once it has more than "
                       f"{MILESTONE_EVERY} tasks",
    "accepted_risks": "no finding is recorded as an accepted risk; each one is judged, and decided by the engineer",
}
"""Retired runner settings, each with what this script does in its place.

`milestone_every` is fixed in every script of this path that reads the plan
(here, run_review.py and run_domain_review.py), so reading it in one of them
alone would validate one plan under two rules.
"""


def settings_not_read(settings):
    """One line for each ignored setting the repository sets, for the first `next` of a run to print."""
    return [f"`{name}` is ignored by the step script: {instead}"
            for name, instead in IGNORED_SETTINGS.items() if name in settings]


def model_for(task, attempt, settings):
    """The model a task's Implementer runs on: its lane's, and the deep one for a retry of a fast task.

    A failed attempt is evidence the task is harder than its lane said, which
    is why the Workflow script moves a fast task up, and this does the same.
    """
    given = settings.get("task_models")
    models = {**run_review.platform_models(__file__), **(given if isinstance(given, dict) else {})}
    lane = task.get("lane") or "deep"
    return models["deep"] if lane == "fast" and attempt > 1 else models.get(lane, models["deep"])


REVIEW_DEFAULTS = run_review.platform_review_defaults(__file__)
"""The model each review role runs on when the repo names none: resolved for the installed platform."""


def models_asked(settings):
    """The models this run will ask for, by task lane and by review role, for the receipt's settings.

    The receipt of a step-script run used to hold no models, so its
    certificate could name only the model each built task ran on and
    printed `not recorded` for the reviews and fixes. They are worked out
    here once, when the run starts, by the same two functions the steps
    use, so that what is recorded is what a step would be told. A value
    that is not text is recorded as text: the receipt's validator takes
    only names, and a repo with such a setting is refused by preflight.
    """
    review_defaults = run_review.platform_review_defaults(__file__)
    return {"task": {lane: str(model_for({"lane": lane}, 1, settings)) for lane in ("fast", "deep")},
            "review": {role: str(review_model(settings, role, default))
                       for role, default in review_defaults.items()}}


def standards_dir():
    """Where the Documentation Standards are: in the `domain-review` folder beside this script's skill.

    That is `<skills>/domain-review` for an installed copy and
    `shared/domain-review`, the source of every platform's copy, for the one
    under `shared/`.
    """
    return Path(__file__).resolve().parents[2] / "domain-review" / "standards"


def receipts_dir(root):
    """Where the run's receipt is kept until the step script finishes: in `.git`, beside the run database.

    In the work tree it would be an untracked file while the tasks are
    built, and an Implementer's `git add -A` would commit it half written.
    """
    return state_dir(root) / "receipts"


def start_receipt(db, root, run_id, plan, base):
    """Starts the run's receipt with the commands the run's checks use, which the gates are later judged from.

    A follow-on run's receipt names the run it follows. That is read from
    the run's fact here, and not handed in, because the command that starts
    the receipt may not be the one that started the run.
    """
    settings = repo_settings(root)
    commands = {name: settings[key] for name, key in (("lint", "lint"), ("build", "build"), ("test", "test"),
                                                      ("defaultBranch", "default_branch"))
                if isinstance(settings.get(key), str) and settings[key]}
    run_step_receipt.start(receipts_dir(root), run_id, plan["plan_sha"], base,
                           git(root, "branch", "--show-current"), commands,
                           switch(settings, "adversarial_review") == "on", listed(settings, "allowed_vendors"),
                           fact(db, run_id, FOLLOWS), json.loads(fact(db, run_id, OUTSIDE) or "[]"),
                           models_asked(settings))


def the_run(db, plan_rel, plan, root):
    """The plan folder's current run, started on first use. Its id is kept, so a later session has the same one.

    `base` is the commit the run started from, which every Implementer's commit
    names in its trailer and the reviews later read the change from.
    """
    return current_run(db, plan_rel) or new_run(db, root, plan_rel, plan, git(root, "rev-parse", "HEAD"), None)


FOLLOWS = "follows"
"""The fact a follow-on run carries: the id of the finished run whose parked tasks it builds."""


OUTSIDE = "outside_commits"
"""The fact a restarted run carries: the commits made by hand while the run before it was stopped, as JSON."""


def new_run(db, root, plan_rel, plan, base, after, follows=None, outside=None):
    """Starts a run of the plan folder with an id of its own, and its receipt; returns its row.

    `follows` is written in the transaction that inserts the run's row, so
    no follow-on run exists without it. Written after, a session that
    stopped between the two would leave a run that `next` goes on with as an
    ordinary one, with no `follows` in its receipt. `outside` is written
    there too, for the same reason.

    The id ends in the second the run started, and the receipt's folder is
    named by it. A run started in the second another run of the same plan
    took would share that folder, so this waits for the next one.
    """
    while True:
        run_id = f"{plan['metadata']['slug']}--{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
        if run_by_id(db, run_id) is None:
            break
        time.sleep(0.2)
    db.execute("INSERT INTO run (run_id, plan, started, base, after) VALUES (?, ?, ?, ?, ?)",
               (run_id, plan_rel, now(), base, after))
    if follows:
        # Not `set_fact`, which commits on its own.
        db.execute("INSERT INTO fact (run, name, value) VALUES (?, ?, ?)", (run_id, FOLLOWS, follows))
    if outside:
        db.execute("INSERT INTO fact (run, name, value) VALUES (?, ?, ?)", (run_id, OUTSIDE, json.dumps(outside)))
    db.commit()
    try:
        start_receipt(db, root, run_id, plan, base)
    except run_step_receipt.Refused:
        # The tasks do not wait on a receipt; every later command tries again, and the end reports the refusal.
        pass
    return run_by_id(db, run_id)


def check_task(root, plan_path, task, run_id, base, snapshot):
    """Runs the task's checks through ledger.py, which commits its ledger line when they pass; returns the evidence."""
    commands = repo_settings(root)
    return ledger.record(argparse.Namespace(
        plan=str(plan_path), tasks=str(task), run=run_id, root=str(root), timeout=900, base=base, snapshot=snapshot,
        lint=commands.get("lint") or None, build=commands.get("build") or None, test=commands.get("test_fast") or None))


def failure_note(evidence):
    """What a retry is told: why no ledger line was written, and the end of each failed check's output."""
    parts = [evidence.get("error") or evidence.get("ledger", {}).get("reason", "checks failed")]
    for check in evidence.get("checks", []):
        if check.get("status") == "failed":
            parts.append(f"$ {check['command']}  (exit {check.get('exit_code')})\n"
                         f"{(check.get('output') or '')[-OUTPUT_TAIL:]}")
    return "\n\n".join(parts)


def question_file(root, run_id, task, attempt, head):
    """The file one attempt's Implementer writes its report in: a question, or a fault in a file outside its write scope.

    The name carries the task, the attempt and the commit the attempt
    started from, and the folder the run, so a file left by an earlier
    attempt, an earlier run or a rebuilt branch is never read for this one.
    The folder is the run's review folder: an agent may write there, and it
    is ignored by this clone, so no `git add -A` commits the file and the
    clean-up of a parked task's untracked files does not list it.
    """
    return review_dir(root, run_id) / "questions" / f"task-{task}-attempt-{attempt}-{head[:12]}.json"


def repo_path(value):
    """Whether a value is a path that starts at the top of the repository: not absolute, no backslash, no `..` part.

    The judge of a report states the same rule in `run_judging.py`, which
    cannot import this script; change the two together.
    """
    return (isinstance(value, str) and bool(value.strip()) and not value.startswith("/") and "\\" not in value
            and ".." not in value.split("/"))


def read_question(path):
    """An Implementer's report, as (report, problem): the object, or what is wrong with the file; both None with no file.

    The file's `kind` is `question`, which is also what a file with no
    `kind` is, or `fault`. The object always has `kind`, `question` and
    `looked`, so a park needs to know nothing of the kind: a fault's
    `question` is its text and the files it names. A fault's object also
    keeps `fault`, `files` and `failing`.
    """
    if not path.is_file():
        return None, None
    try:
        asked = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return None, f"the question file {path} cannot be read as JSON: {error}"
    if not isinstance(asked, dict):
        return None, f"the question file {path} must hold one JSON object"
    kind, looked = asked.get("kind", "question"), asked.get("looked")
    if kind not in ("question", "fault"):
        return None, f"the question file {path} has a `kind` that is neither `question` nor `fault`"
    report = {"kind": kind}
    if kind == "question":
        question = asked.get("question")
        if not (isinstance(question, str) and question.strip()):
            return None, f"the question file {path} needs `question`, a non-empty string"
        report["question"] = question
    else:
        fault, files, failing = asked.get("fault"), asked.get("files"), asked.get("failing")
        if not (isinstance(fault, str) and fault.strip()):
            return None, f"the question file {path} needs `fault`, a non-empty string"
        if not (isinstance(files, list) and files and all(isinstance(item, str) and item.strip() for item in files)):
            return None, f"the question file {path} needs `files`, a non-empty list of the files at fault"
        wrong = [item for item in files if not repo_path(item)]
        if wrong:
            return None, (f"the question file {path} names `{wrong[0]}` in `files`: each path starts at the top of "
                          f"the repository, with no leading `/`, no backslash and no `..`")
        if not (isinstance(failing, str) and failing.strip()):
            return None, (f"the question file {path} needs `failing`, a non-empty string: the test or command of "
                          f"this task that cannot pass")
        report.update(question=f"{fault} Files: {', '.join(files)}", fault=fault, files=files, failing=failing)
    if not (isinstance(looked, list) and looked and all(isinstance(item, str) and item.strip() for item in looked)):
        return None, f"the question file {path} needs `looked`, a non-empty list of the files and sections read"
    report["looked"] = looked
    return report, None


def report_dir(root, run_id, report_id):
    """The folder of one Implementer's report: the report file, moved here, and the prompt and the result of its judge.

    It is under the run's review folder for the reasons `question_file`
    gives: the judge may write there, and no commit and no clean-up of a
    parked task takes the files. It is named for the report and not for
    the task, the attempt and the commit as the question file is: a task
    given to its Implementer again has all three unchanged and may report again.
    """
    return review_dir(root, run_id) / "implementer-reports" / str(report_id)


def pending_report(db, run_id, step_id=None):
    """The run's report that the run has not acted on yet, or None. With `step_id`, only that step's."""
    if step_id is None:
        return db.execute("SELECT * FROM report WHERE run = ? AND outcome IS NULL ORDER BY id LIMIT 1",
                          (run_id,)).fetchone()
    return db.execute("SELECT * FROM report WHERE run = ? AND step = ? AND outcome IS NULL ORDER BY id LIMIT 1",
                      (run_id, step_id)).fetchone()


def parked_rows(db, run_id):
    """The tasks a run has parked, by task, each with its question and what it read, or the tasks it waits on.

    A task parked on a report also has `report_kind`, `judged` (the
    verdict of the judge who read the report, when one of its files passed
    the check) and `finding` (the id of the receipt's finding made from the
    report, once there is one). A task parked by a script from before the
    `report` table has none of the three, and neither has one whose park
    died before it wrote the report's outcome, until the next command
    writes it.
    """
    rows = db.execute(
        "SELECT parked.*, report.kind AS report_kind, report.verdict AS judged, report.finding AS finding "
        "FROM parked LEFT JOIN report ON report.run = parked.run AND report.task = parked.task "
        "AND report.outcome = 'parked' WHERE parked.run = ? ORDER BY parked.task, report.id", (run_id,)).fetchall()
    found = {}
    for row in rows:
        # One row for a task, whatever the `report` table holds: ten callers count these rows.
        found.setdefault(row["task"], {
            "task": row["task"], "attempts": row["attempts"], "at": row["at"],
            **({"question": row["question"], "looked": json.loads(row["looked"])} if row["question"] is not None
               else {"waits_on": json.loads(row["waits_on"])}),
            **({"report_kind": row["report_kind"]} if row["report_kind"] is not None else {}),
            **({"judged": json.loads(row["judged"])} if row["judged"] is not None else {}),
            **({"finding": row["finding"]} if row["finding"] is not None else {})})
    return list(found.values())


def parked_tasks(db, run_id, plan):
    """The tasks a run has parked as a step shows them: the id, the title, and the question or what it waits on.

    A task parked on a report shows the judge's facts and its finding too.
    """
    titles = {task["id"]: task["title"] for task in plan["tasks"]}
    return [{"task": row["task"], "title": titles.get(row["task"], ""),
             **{key: row[key] for key in ("question", "looked", "waits_on", *REPORT_KEYS) if key in row}}
            for row in parked_rows(db, run_id)]


def without_parked(db, run_id):
    """The run's parked tasks as verify.py's `without` takes them, or None when there is none.

    A parked task has no code, so its checks cannot pass and are not owed.
    Every run of the whole plan's checks leaves them out.
    """
    return ",".join(str(row["task"]) for row in parked_rows(db, run_id)) or None


def record_parked(receipt, db, run, plan, settings):
    """Writes the run's parked tasks to its receipt as task records, the asking ones first.

    It is called once, just before a freeze, and not as each task is
    parked: the receipt keeps one record for a task and never changes it,
    and a task's `waits_on` can still grow until the last task is built.
    The receipt's checker wants every `waits_on` id to name a parked task
    with a question that is already there, which is why those go first.
    """
    rows = parked_rows(db, run["run_id"])
    for row in sorted(rows, key=lambda row: "question" not in row):
        if "question" in row:
            task = next(task for task in plan["tasks"] if task["id"] == row["task"])
            receipt.task({"id": row["task"], "status": "parked", "attempts": row["attempts"],
                          "question": row["question"], "looked": row["looked"],
                          "model": model_for(task, row["attempts"], settings),
                          **{key: row[key] for key in REPORT_KEYS if key in row}})
        else:
            receipt.task({"id": row["task"], "status": "parked", "attempts": 0, "waits_on": row["waits_on"]})


def parked_faults(db, run_id):
    """The run's parked reports that become findings, in task order, as rows of the `report` table.

    A `fault` report does, with or without a verdict: when no judge's file
    passed its check nobody has read it, so the judges at the end of the
    run must. A `question` does when its judge found it real, or partly,
    and named the files at fault: the Implementer asked where it should have
    reported.

    A report the judge gave to the owner of the spec never does, whatever
    its kind and whatever files the judge named. A finding made from a
    Implementer's report counts as grave, so a Fixer would be sent, would
    pick one answer to a question the spec leaves open, and would prove it
    with a test for that answer. The follow-on run would then start with no
    answer from the engineer.
    """
    found = []
    for row in db.execute("SELECT * FROM report WHERE run = ? AND outcome = 'parked' ORDER BY task, id", (run_id,)):
        verdict = json.loads(row["verdict"]) if row["verdict"] else None
        if verdict and verdict["needs_owner"]:
            continue
        if row["kind"] == "fault" or (verdict and verdict["real"] != "no" and verdict["fault_files"]):
            found.append(row)
    return found


IMPLEMENTER_RULE = "fault-outside-write-scope"
"""The rule every finding made from an Implementer's report cites: the one thing such a report can say."""


def implementer_target(task):
    """The target of the finding made from a task's report. With the source it names the finding, since a task is parked once."""
    return f"task-{task}"


def implementer_findings(db, run):
    """The findings to make of the run's parked reports, one for each of `parked_faults`, as `Receipt.finding` reads them.

    The severity is `high` for every one: no judge has graded the fault
    yet, and it stopped a task. The judging counts it as grave whatever
    grade it gives, by its source.

    The evidence is all a judge at the end of the run has of the report,
    because a park takes the task's code out of the work tree: what the
    Implementer wrote and read, what the mid-run judge found, and the ref that
    keeps the code. The mid-run judge's answer is evidence and no more. It
    was asked whether the spec answers the Implementer, not what becomes of the
    fault.
    """
    made = []
    for row in parked_faults(db, run["run_id"]):
        asked, verdict = json.loads(row["text"]), json.loads(row["verdict"]) if row["verdict"] else None
        task = row["task"]
        files = (verdict["fault_files"] if verdict else None) or asked["files"]
        if row["kind"] == "fault":
            said = asked["fault"]
            parts = [f"The Implementer of task {task} reported a fault: {asked['fault']}",
                     f"The test or command of the task that cannot pass: {asked['failing']}"]
        else:
            said = verdict["why"]
            parts = [f"The Implementer of task {task} asked: {asked['question']}"]
        if len(files) > 1:
            parts.append(f"The other files named: {', '.join(files[1:])}")
        parts.append(f"The Implementer read: {'; '.join(asked['looked'])}")
        if verdict:
            parts.append(f"A judge read the report before the task was parked and found it real: {verdict['real']}. "
                         f"Why: {verdict['why']} Checked: {'; '.join(str(item) for item in verdict['checked'])}. "
                         f"The spec: {verdict['spec']}"
                         + (f", at {verdict['spec_ref']}" if verdict["spec_ref"] else "") + ".")
        else:
            parts.append("No judge read the report before the task was parked: no judge's file passed its check.")
        parts.append(f"The task's code is not in the work tree: it is kept at {parked_ref(run['run_id'], task)}.")
        made.append({"file": files[0], "source": run_judging.IMPLEMENTER_SOURCE, "rule": IMPLEMENTER_RULE,
                     "target": implementer_target(task), "severity": "high",
                     "summary": f"Task {task} was stopped: {said}", "evidence": "\n".join(parts)})
    return made


def link_findings(db, receipt, run_id):
    """Writes on each report that became a finding the id the receipt gave it, where the `report` row lacks it.

    The receipt is asked, by the finding's source and target, and the id
    `Receipt.review` returned is not kept: a command that died after the
    receipt was written and before the row was would have lost it. A
    finding the receipt refused is not there, so its row keeps no id, and
    the parked task then names no finding.
    """
    waiting = [row for row in parked_faults(db, run_id) if row["finding"] is None]
    if not waiting:
        return
    held = {found["fingerprint"]["target"]: found["id"] for found in receipt.read()["findings"]
            if found["fingerprint"]["source"] == run_judging.IMPLEMENTER_SOURCE}
    for row in waiting:
        if implementer_target(row["task"]) in held:
            db.execute("UPDATE report SET finding = ? WHERE id = ?", (held[implementer_target(row["task"])], row["id"]))
    db.commit()


def git_or_stop(root, *args, **more):
    """The output of a git command in root, as it is; ValueError when the command fails.

    Parking deletes what git says is new and resets to what git says is the
    task's start. `git`, which gives an empty string for a failed command,
    would there make a failure read as "nothing to keep", so every git call
    a park's decisions rest on goes through this one and stops the park.
    """
    done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, **more)
    if done.returncode != 0:
        raise ValueError(f"`git {' '.join(args)}` failed, so nothing more was done: "
                         f"{done.stderr.strip() or f'exit {done.returncode}'}")
    return done.stdout


def untracked(root):
    """The untracked files git lists in root, without the ignored ones; a folder that is a repository ends in `/`."""
    return [path for path in git_or_stop(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0") if path]


def ignored_at(root, commit, paths):
    """Those of `paths` that the repository's ignore rules, as committed at `commit`, ignore.

    The rules in the work tree are no guide: an Implementer can take a rule out
    of `.gitignore` and commit the file it hid. So the `.gitignore` files of
    `commit` and this clone's `info/exclude` are written to an empty
    repository, and git is asked there.
    """
    if not paths:
        return []
    with tempfile.TemporaryDirectory() as folder:
        scratch = Path(folder)
        git_or_stop(scratch, "init", "-q")
        for name in git_or_stop(root, "ls-tree", "-r", "--name-only", "-z", commit).split("\0"):
            if name.rsplit("/", 1)[-1] == ".gitignore":
                (scratch / name).parent.mkdir(parents=True, exist_ok=True)
                # As bytes: a `.gitignore` need not be UTF-8, and git reads it as it is.
                shown = subprocess.run(["git", "show", f"{commit}:{name}"], cwd=root, capture_output=True)
                if shown.returncode != 0:
                    raise ValueError(f"`git show {commit}:{name}` failed, so nothing more was done")
                (scratch / name).write_bytes(shown.stdout)
        exclude = root / git_or_stop(root, "rev-parse", "--git-path", "info/exclude").strip()
        if exclude.is_file():
            (scratch / ".git/info").mkdir(parents=True, exist_ok=True)
            shutil.copy(exclude, scratch / ".git/info/exclude")
        asked = subprocess.run(["git", "check-ignore", "--no-index", "-z", "--stdin"], cwd=scratch,
                               input="\0".join(paths), capture_output=True, text=True)
        if asked.returncode not in (0, 1):  # 1 says that none is ignored
            raise ValueError(f"`git check-ignore` failed, so nothing more was done: {asked.stderr.strip()}")
        return [path for path in asked.stdout.split("\0") if path]


def dependents(plan, task_id):
    """The ids of every task that depends on the task given, directly or through another, in plan order."""
    found = {task_id}
    # A plan lists a task after the ones it depends on, so one pass in plan order reaches every level.
    for task in plan["tasks"]:
        if found & set(task["depends_on"]):
            found.add(task["id"])
    return [task["id"] for task in plan["tasks"] if task["id"] in found and task["id"] != task_id]


def cannot_put_back(root, run, first):
    """Why the branch cannot be put back to `first`, the commit a task's first attempt started from; None when it can.

    The reset removes every commit after `first`. Tasks are built one at a
    time and the run commits nothing else while one is open, so those are the
    task's own attempts, and the three checks here are what holds the script
    to that: a rebuilt branch, another branch, or a commit somebody else made
    is not removed. Nothing makes an Implementer write the trailer, so one that
    left it off and then asked stops the run here; that is the safe side.

    Two more things the reset would destroy stop it. A change to a tracked
    file that is not committed, staged or not: the script cannot tell the
    Implementer's from the engineer's, who may be answering an earlier question
    in the PRD while the run goes on. And a file the task's commits added
    that the ignore rules hid when the task began: it may have been there
    before, the list of untracked files does not hold an ignored one, and
    the reset deletes it.
    """
    head = git_or_stop(root, "rev-parse", "HEAD").strip()
    if subprocess.run(["git", "merge-base", "--is-ancestor", first, "HEAD"], cwd=root,
                      capture_output=True).returncode != 0:
        return f"the task cannot be parked: {first}, where its first attempt started, is not in the history of {head}"
    try:
        launched = json.loads((receipts_dir(root) / run["run_id"] / "receipt.json").read_text(encoding="utf-8"))
        launched = (launched.get("launch") or {}).get("branch")
    except (OSError, ValueError):
        launched = None
    if not launched:
        return "the task cannot be parked: the run has no receipt that names its branch"
    branch = git(root, "branch", "--show-current")
    if branch != launched:
        return (f"the task cannot be parked: the run's branch is {launched} and the repository is on "
                f"{branch or 'a detached HEAD'}")
    trailer = f"Base-SHA: {run['base']}"
    foreign = [commit for commit in git_or_stop(root, "rev-list", f"{first}..HEAD").split()
               if trailer not in git_or_stop(root, "show", "-s", "--format=%B", commit).splitlines()]
    if foreign:
        return (f"the task cannot be parked: parking would remove {', '.join(foreign)}, which "
                f"{'does' if len(foreign) == 1 else 'do'} not carry the trailer `{trailer}` that this run's Implementers "
                f"write, so the script cannot tell that the run made {'it' if len(foreign) == 1 else 'them'}")
    # Porcelain lines are "XY path"; the path starts at column 3.
    changed = [line[3:] for line in git_or_stop(root, "status", "--porcelain", "--untracked-files=no").splitlines()]
    if changed:
        return (f"the task cannot be parked: parking resets the branch, and these tracked files have changes that "
                f"are not committed, which the reset would destroy: {', '.join(changed)}. Put them aside, with "
                f"`git stash` say, run `next` again, and bring them back after it")
    added = [path for path in git_or_stop(root, "diff", "--name-only", "--diff-filter=A", "-z", first, "HEAD").split("\0")
             if path]
    hidden = ignored_at(root, first, added)
    if hidden:
        return (f"the task cannot be parked: its commits added {', '.join(hidden)}, which the ignore rules hid when "
                f"the task began, so the script cannot tell whether the file was there before, and the reset would "
                f"delete it")
    return None


def parking_dir(root, run, task):
    """Where a park keeps what it takes out of the work tree: in `.git`, by run and task, and never deleted by the script."""
    return state_dir(root) / "parking" / f"{run['run_id']}-{task}"


def parked_ref(run_id, task):
    """The ref a park points at what the branch held before it, so that no commit it takes off is ever unreachable.

    The list of untracked files and the ignore rules cannot name every file
    of the engineer's that an Implementer's `git add -A` swept into a commit: one
    hidden by this clone's `info/exclude` or by a rule outside the
    repository is in neither. Whatever was committed is still in the commit,
    and this ref keeps git from ever collecting it.
    """
    return f"refs/savviety/parked/{run_id}-{task}"


class NotPutBack(ValueError):
    """git would not move the branch back, and left the branch, the index and the work tree as they were."""


def free_name(path):
    """`path`, or `path` with `.2`, `.3` and so on added when something is there: nothing kept for the engineer is written over."""
    found, number = path, 1
    while found.exists() or found.is_symlink():
        number += 1
        found = path.with_name(f"{path.name}.{number}")
    return found


def same_file(one, other):
    """Whether two paths hold the same thing: two links to one target, or two plain files with the same bytes."""
    if one.is_symlink() or other.is_symlink():
        return one.is_symlink() and other.is_symlink() and os.readlink(one) == os.readlink(other)
    return one.is_file() and other.is_file() and one.read_bytes() == other.read_bytes()


def put_back(root, run, task, first, saved):
    """Resets the branch to `first` and keeps the files of `saved` that the reset would delete; returns those not written back.

    `saved` is the untracked files that were there before the task's first
    attempt. An Implementer's `git add -A` tracks such a file, and the reset then
    deletes it. So each one is copied aside first and written back after,
    untracked, as it was: a link is copied as a link, dangling or not. The
    copies are made in a folder that gets its name only when all are there:
    a command that died while copying left nothing that will be read.

    The copies are trusted only once `HEAD` is `first`, which is after the
    reset. Before it the files are still in the work tree, and a set left by
    a command that died between the copy and the reset may be older than
    they are, so it is made again. After it, something else that is now
    where a copy belongs is not written over: the copy goes to the folder of
    removed files and its path is returned.

    The reset is `git reset --keep`, not `--hard`. The tracked files were
    clean when `cannot_put_back` looked, and `--hard` would destroy an edit
    made since, and write over an untracked file at a path the reset
    restores. `--keep` carries an edit across when the reset does not touch
    its file, and refuses the whole reset otherwise; that refusal raises
    `NotPutBack`. Before it the ref of `parked_ref` is pointed at `HEAD`.
    """
    folder = parking_dir(root, run, task)
    aside = folder / "kept"
    listed = lambda *args: {path for path in git_or_stop(root, *args).split("\0") if path}  # noqa: E731
    head = git_or_stop(root, "rev-parse", "HEAD").strip()
    ref = parked_ref(run["run_id"], task)
    if subprocess.run(["git", "rev-parse", "--verify", "--quiet", ref], cwd=root, capture_output=True).returncode != 0:
        # Once, and before anything is moved: a later call finds the branch already put back.
        git_or_stop(root, "update-ref", ref, head)
    if head != first:
        # The tracked files are clean (`cannot_put_back`), so what `HEAD` tracks is what the reset deletes.
        doomed = sorted(path for path in set(saved) & (listed("ls-tree", "-r", "--name-only", "-z", "HEAD")
                                                       - listed("ls-tree", "-r", "--name-only", "-z", first))
                        if (root / path).is_file() or (root / path).is_symlink())
        shutil.rmtree(aside, ignore_errors=True)
        if doomed:
            partial = aside.with_name(aside.name + ".partial")
            shutil.rmtree(partial, ignore_errors=True)
            for path in doomed:
                (partial / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(root / path, partial / path, follow_symlinks=False)
            partial.rename(aside)
        done = subprocess.run(["git", "reset", "--keep", first], cwd=root, capture_output=True, text=True)
        if done.returncode != 0:
            raise NotPutBack(f"git would not put the branch back to {first} without losing work that is not "
                             f"committed, and changed nothing: {done.stderr.strip()}")
    not_written = []
    if aside.is_dir():
        for copy in sorted(path for path in aside.rglob("*") if path.is_file() or path.is_symlink()):
            rel = copy.relative_to(aside)
            target = root / rel
            if same_file(copy, target):
                continue
            if target.exists() or target.is_symlink():
                kept = free_name(folder / "removed" / rel)
                kept.parent.mkdir(parents=True, exist_ok=True)
                copy.replace(kept)
                not_written.append(rel.as_posix())
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(copy, target, follow_symlinks=False)
        shutil.rmtree(aside)
    return not_written


def remove_left_behind(root, saved, into):
    """Moves the untracked files that are not in `saved` to the folder `into`, and removes the folders that leaves empty.

    Returns the paths. They are moved and not deleted: a file the engineer
    made while the task was being built is not in `saved` either, and the
    script cannot tell it from the Implementer's. Nothing already in `into` is
    written over: a second arrival at a path gets a name of its own
    (`free_name`). A path that ends in `/` is a folder with a repository of
    its own, which git lists as one entry; it is moved whole.
    """
    removed = [path for path in untracked(root) if path not in saved]
    for path in removed:
        source, target = root / path.rstrip("/"), into
        if not (source.exists() or source.is_symlink()):
            continue
        for part in Path(path.rstrip("/")).parts[:-1]:
            # A file kept earlier may have the name this path needs for a folder; the folder then gets another.
            target, number = target / part, 1
            while (target.exists() or target.is_symlink()) and (target.is_symlink() or not target.is_dir()):
                number += 1
                target = target.with_name(f"{part}.{number}")
        target.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(free_name(target / source.name)))
        folder = source.parent
        while folder != root and not any(folder.iterdir()):
            folder.rmdir()
            folder = folder.parent
    return removed


def park_task(db, root, plan, run, step, question):
    """Sets a task aside on its Implementer's question, with every task that depends on it; returns what was done.

    The one operation that parks a task, and it can be repeated. In order:
    check that the branch can be put back, put it back, move the new
    untracked files out of the work tree, and then, in one transaction, record the parked tasks
    and close the step as `parked`. Each of the first three does nothing when
    it was already done, and the record is written last, so a command that
    died anywhere in it is finished by the next one. The receipt lock is held
    throughout and the step is read again under it, so a second command that
    arrives late finds the step parked and touches nothing.

    Returns `{"already": <state>}` for a step that is no longer open,
    `{"refused": <reason>}` when the branch cannot be put back (nothing is
    reset or moved), and otherwise `parked`, `removed`, `removed_to`, the
    folder that holds what was removed, and `kept_ref`, the ref that holds
    what the branch held. A git command that fails raises ValueError;
    `park_reported` turns that into a refusal, so the step stays open.
    """
    with receipt_lock(root):
        step = db.execute("SELECT * FROM step WHERE id = ?", (step["id"],)).fetchone()
        if step["state"] != "open":
            return {"already": step["state"]}
        task = step["task"]
        first = db.execute("SELECT head FROM step WHERE run = ? AND task = ? AND attempt = 1 ORDER BY id DESC LIMIT 1",
                           (run["run_id"], task)).fetchone()["head"]
        kept = fact(db, run["run_id"], f"untracked_before:{task}")
        if kept is None:
            # Without the list the reset would delete a file that was there before the task and that its Implementer
            # went on to commit, and nothing would say it was the engineer's.
            return {"refused": (f"the task cannot be parked: no list of the untracked files from before task {task} "
                                f"was kept, so the script cannot tell which files the reset may delete. Give the run "
                                f"up with `restart`")}
        saved = json.loads(kept)
        refusal = cannot_put_back(root, run, first)
        if refusal:
            return {"refused": refusal}
        folder = parking_dir(root, run, task)
        untracked(root)  # asked before the reset, so a git that cannot list the files stops the park with nothing changed
        try:
            not_written = put_back(root, run, task, first, saved)
        except NotPutBack as error:
            return {"refused": f"the task cannot be parked: {error}"}
        removed = remove_left_behind(root, saved, folder / "removed")
        note = (f"not written back, because a different file is there now: {', '.join(not_written)}. The copies are "
                f"in {folder / 'removed'}") if not_written else None
        done_ids = {line["id"] for line in ledger.standing(root / step["plan"], root)}
        waiting = [other for other in dependents(plan, task) if other not in done_ids]
        stamp = now()
        try:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR IGNORE INTO parked (run, task, question, looked, attempts, at) VALUES (?, ?, ?, ?, ?, ?)",
                       (run["run_id"], task, question["question"], json.dumps(question["looked"]), step["attempt"],
                        stamp))
            for other in waiting:
                row = db.execute("SELECT waits_on FROM parked WHERE run = ? AND task = ?",
                                 (run["run_id"], other)).fetchone()
                if row is None:
                    db.execute("INSERT INTO parked (run, task, waits_on, attempts, at) VALUES (?, ?, ?, 0, ?)",
                               (run["run_id"], other, json.dumps([task]), stamp))
                elif row["waits_on"] is not None:
                    db.execute("UPDATE parked SET waits_on = ? WHERE run = ? AND task = ?",
                               (json.dumps(sorted({*json.loads(row["waits_on"]), task})), run["run_id"], other))
            db.execute("UPDATE step SET state = 'parked', ended = ? WHERE id = ?", (stamp, step["id"]))
            db.commit()
        except BaseException:
            db.rollback()
            raise
        return {"parked": [task, *waiting], "removed": removed, "kept_ref": parked_ref(run["run_id"], task),
                **({"removed_to": str(folder / "removed")} if removed or not_written else {}),
                **({"note": note} if note else {})}


def move_report(source, report):
    """Moves a report file from the name its Implementer wrote it under to its report's folder; returns a refusal or None.

    The row is written before the move, so a command that died between the
    two left the file at its old name, and every later command comes here
    until the move is made. A source that is gone was moved already.
    """
    destination = Path(report["file"])
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        if source.is_file():
            os.replace(source, destination)
    except OSError as error:
        # Not left to `main`, whose `blocked` names no run: the run would not be marked as stopped, and `restart`
        # would refuse it.
        return {"kind": "refused", "reason": (f"the report of task {report['task']} cannot be moved to "
                                              f"{destination}: {error}")}
    return None


def take_up(db, root, plan, run, step):
    """Looks for the report of an open step's Implementer and records it, once; `done` and `next` both start here.

    Nothing is parked here: a judge reads the report first, and `next`
    names it. The report file leaves the name the Implementer wrote it under,
    because a task given to its Implementer again has the same name for its
    next report.

    Returns an object whose `kind` is `none` (no report file: the step is
    checked as usual), `reported` (with the `report`'s id; with `already`
    when an earlier command took the report up, and otherwise with
    `report_kind` and `task`), `failed` (the file is there and is no
    report: the step is closed as failed with the problem as its note, and
    no check is run, since a report the script cannot show the engineer is
    no report) or `refused` (the report file could not be moved; the step
    stays open and the row stays, so the next command tries again).
    """
    run_id = run["run_id"]
    path = question_file(root, run_id, step["task"], step["attempt"], step["head"])
    pending = pending_report(db, run_id, step["id"])
    if pending is not None:
        return move_report(path, pending) or {"kind": "reported", "report": pending["id"], "already": True}
    question, problem = read_question(path)
    if problem:
        note = (f"{problem}. Write it as the JSON object {{\"question\": ..., \"looked\": [...]}} or "
                f"{{\"kind\": \"fault\", \"fault\": ..., \"files\": [...], \"failing\": ..., \"looked\": [...]}}, "
                f"or build the task and write no such file.")
        db.execute("UPDATE step SET state = 'failed', ended = ?, note = ? WHERE id = ? AND state = 'open'",
                   (now(), note, step["id"]))
        db.commit()
        return {"kind": "failed", "note": note}
    if question is None:
        return {"kind": "none"}
    try:
        db.execute("BEGIN IMMEDIATE")
        # Read again now that no other command can write: `done` and a `next` of a second session may both have
        # found the file, and two rows would be two judges for one report.
        pending = pending_report(db, run_id, step["id"])
        if pending is None:
            report_id = db.execute("INSERT INTO report (run, task, step, kind, text, file, at) VALUES (?, ?, ?, ?, ?, '', ?)",
                                   (run_id, step["task"], step["id"], question["kind"], json.dumps(question),
                                    now())).lastrowid
            db.execute("UPDATE report SET file = ? WHERE id = ?",
                       (str(report_dir(root, run_id, report_id) / "report.json"), report_id))
            db.commit()
        else:
            db.rollback()
    except BaseException:
        db.rollback()
        raise
    if pending is not None:
        return move_report(path, pending) or {"kind": "reported", "report": pending["id"], "already": True}
    report = db.execute("SELECT * FROM report WHERE id = ?", (report_id,)).fetchone()
    return move_report(path, report) or {"kind": "reported", "report": report_id, "report_kind": question["kind"],
                                         "task": step["task"]}


def report_files(report):
    """Where the judge of a report finds its prompt and writes its result: beside the report file."""
    folder = Path(report["file"]).parent
    return folder / "judge.prompt.md", folder / "judge.result.json"


def judge_step(db, root, plan, plan_rel, run, report, settings):
    """The step that starts the judge of an Implementer's report; `next` gives it again until the judge's file is read.

    The judge is started on a model alone, as every agent of this script
    is. No agent definition is named: the read-only one has no Write tool,
    and this judge must write its result file. Its prompt holds it to that
    one file.
    """
    task = next(task for task in plan["tasks"] if task["id"] == report["task"])
    prompt_file, result_file = report_files(report)
    prompt_file.write_text(run_judging.report_prompt(
        Path(report["file"]), f"{plan_rel}/{task['file']}", task["write_scope"], result_file, plan["prd"]["source"]),
        encoding="utf-8")
    model = review_model(settings, "judge")
    return {"kind": "agent", "run_id": run["run_id"], "for": f"report of task {report['task']}",
            "report": report["id"], "task": report["task"], "model": model, "prompt_file": str(prompt_file),
            "result_file": str(result_file),
            "do": (f"Task {report['task']}'s Implementer wrote a report, and a judge reads it before the task is set "
                   f"aside. Start one agent on the model `{model}` with exactly this prompt: \"Read {prompt_file} "
                   f"and do what it says.\" Wait for it. Do not judge the report yourself and do not start the "
                   f"task's Implementer. When the agent stops, whatever it says, run: "
                   f"{command(root, 'report-judged', '--report', report['id'])} . Then run: "
                   f"{command(root, 'next', '--plan', plan_rel)}")}


def park_reported(db, root, plan, run, report):
    """Parks the task of a report and writes the report's outcome; returns what was done, by `kind`.

    `parked` carries the question and what `park_task` returned. It
    carries `already` alone when the step was parked before: the command
    that parked it died before it wrote the outcome, and this one writes
    it. `refused` carries `park_task`'s reason; no outcome is written and
    the step stays open, so `next` says `blocked` and the run can be given
    up with `restart`.
    """
    step = db.execute("SELECT * FROM step WHERE id = ?", (report["step"],)).fetchone()
    asked = json.loads(report["text"])
    try:
        done = park_task(db, root, plan, run, step, asked)
    except (OSError, ValueError, sqlite3.Error) as error:
        # Not left to `main`, whose `blocked` names no run: the run would not be marked as stopped, and `restart`,
        # the only way on from a park that cannot be made, would refuse it.
        done = {"refused": f"the task cannot be parked: {error}"}
    if "refused" in done:
        return {"kind": "refused", "reason": done["refused"]}
    db.execute("UPDATE report SET outcome = 'parked' WHERE id = ?", (report["id"],))
    db.commit()
    if "already" in done:
        return {"kind": "parked", "already": done["already"]}
    return {"kind": "parked", "question": asked["question"], **done}


def given_again(db, run_id, task):
    """The report on which a run gave a task to its Implementer again, or None. A run does so once for a task."""
    return db.execute("SELECT * FROM report WHERE run = ? AND task = ? AND outcome = 'given_again' ORDER BY id LIMIT 1",
                      (run_id, task)).fetchone()


def act_on_report(db, root, plan, run, report):
    """Does what a judged report calls for; `report-judged` and `next` both come here, so they cannot differ.

    The rows are tried in order, and the first that fits decides:

    1. The judge gave the report to the owner of the spec (`needs_owner`):
       the task is parked.
    2. The judge found the answer in the spec (`in_scope_answer`): the task
       is given to its Implementer again with the place in the spec, once in a
       run. A second such answer for the task parks it: the Implementer has
       had the answer and still could not build.
    3. A `fault` report the judge found not real (`real` is `no`): the
       attempt fails with the judge's reason as its note, and is counted as
       any failed attempt is. The Implementer is wrong, and a failed attempt
       with the reason is how a run treats a wrong Implementer, on a first
       report or a later one.
    4. Anything else: the task is parked.

    A `question` never reaches row 3: a question that is not real is still
    an Implementer that could not go on, and nothing says it should have.

    Before the rows, a step that is already parked has the report's outcome
    written and nothing else done, whatever the verdict. The command that
    parked it died before it wrote the outcome, and without this a verdict
    could mark a parked step failed or give a parked task again.

    Returns an object whose `kind` is `parked` or `refused`, as
    `park_reported` returns them, `given_again` (with `spec_ref` and `why`;
    the step is not touched: it is the same open row, so the attempt is not
    counted) or `failed` (with the step's `note`).
    """
    step = db.execute("SELECT * FROM step WHERE id = ?", (report["step"],)).fetchone()
    if step["state"] == "parked":
        db.execute("UPDATE report SET outcome = 'parked' WHERE id = ?", (report["id"],))
        db.commit()
        return {"kind": "parked", "already": "parked"}
    verdict = json.loads(report["verdict"])
    if verdict["needs_owner"]:
        return park_reported(db, root, plan, run, report)
    if verdict["in_scope_answer"]:
        if given_again(db, report["run"], report["task"]) is not None:
            return park_reported(db, root, plan, run, report)
        db.execute("UPDATE report SET outcome = 'given_again' WHERE id = ?", (report["id"],))
        db.commit()
        return {"kind": "given_again", "spec_ref": verdict["spec_ref"], "why": verdict["why"]}
    if report["kind"] == "fault" and verdict["real"] == "no":
        note = f"A judge read the fault report and found it not real: {verdict['why']}"
        try:
            # Together: a step closed with the outcome unwritten would have `next` act on the report again, and a
            # failed step is not the parked one the guard above knows.
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE step SET state = 'failed', ended = ?, note = ? WHERE id = ? AND state = 'open'",
                       (now(), note, step["id"]))
            db.execute("UPDATE report SET outcome = 'failed' WHERE id = ?", (report["id"],))
            db.commit()
        except BaseException:
            db.rollback()
            raise
        return {"kind": "failed", "note": note}
    return park_reported(db, root, plan, run, report)


def finish_report(root, report_id):
    """Reads the file of a report's judge and acts on it, as the object `report-judged` prints.

    The judge is never the reason a run stops: a file that fails its check
    is asked for once more, and after a second the task is parked with no
    judge's facts. A try is counted in the transaction that stores what the
    file held, so a command that dies before it has an answer spends none.
    Asked again at any point, it goes on from what the row says and reads
    no file twice.

    Two objects have `ok` false with a `reason` and are told apart by a
    third key: `failed` when the judge found a fault report not real and the
    attempt failed, `refused` when a park could not be made.
    """
    db = open_db(root)
    report = db.execute("SELECT * FROM report WHERE id = ?", (report_id,)).fetchone()
    if report is None:
        return {"ok": False, "reason": f"there is no report {report_id}"}
    step = db.execute("SELECT * FROM step WHERE id = ?", (report["step"],)).fetchone()
    plan_rel = step["plan"]
    onward = f"Run: {command(root, 'next', '--plan', plan_rel)}"
    named = {"report": report_id, "for": f"report of task {report['task']}"}
    if report["outcome"] is not None:
        return {"ok": True, **named, "already": report["outcome"], "do": onward}
    run, current = run_by_id(db, report["run"]), current_run(db, plan_rel)
    if run is None or current is None or run["finished"] or current["run_id"] != run["run_id"]:
        # A report left by a run that stopped or ended. Its park would reset the branch a newer run is building on.
        return {"ok": False, **named, "do": onward,
                "reason": (f"report {report_id} belongs to run {report['run']}, which is over or has been given up; "
                           f"the plan's run is now {current['run_id'] if current else 'none'}. Nothing was done")}
    plan = parse_plan(root / plan_rel)
    if plan["errors"]:
        return {"ok": False, **named, "reason": f"the plan does not validate: {plan['errors'][0]}"}
    told = {"run_id": run["run_id"], "step": step["id"], "task": step["task"], "attempt": step["attempt"], **named}
    prompt_file, result_file = report_files(report)
    if report["verdict"] is None and report["tries"] < 2:
        checked = run_judging.check(result_file, Path(report["file"]), run_judging.report_errors)
        verdict = result_file.read_text(encoding="utf-8") if checked["ok"] else None
        db.execute("UPDATE report SET tries = tries + 1, verdict = ? WHERE id = ?", (verdict, report_id))
        db.commit()
        report = db.execute("SELECT * FROM report WHERE id = ?", (report_id,)).fetchone()
        if verdict is None and report["tries"] < 2:
            model = review_model(repo_settings(root), "judge")
            return {"ok": False, **told, "errors": checked["errors"],
                    "do": (f"The judge's file cannot be used. Start one agent on the model `{model}` again with "
                           f"exactly this prompt: \"Read {prompt_file} and do what it says.\" Wait for it. When it "
                           f"stops, whatever it says, run this command again: "
                           f"{command(root, 'report-judged', '--report', report_id)}")}
    # With no verdict here, two files have failed: the task is parked on the Implementer's word alone.
    done = (act_on_report if report["verdict"] is not None else park_reported)(db, root, plan, run, report)
    if done["kind"] == "refused":
        return {"ok": False, **told, "refused": True, "reason": done["reason"], "do": onward}
    if done["kind"] == "given_again":
        return {"ok": True, **named, "task": step["task"], "given_again": True, "spec_ref": done["spec_ref"],
                "do": (f"The judge found the answer to the report in the spec, so task {step['task']} is given to "
                       f"its Implementer again, with that answer. {onward}")}
    if done["kind"] == "failed":
        return {"ok": False, **named, "task": step["task"], "failed": True, "reason": done["note"], "do": onward}
    if "already" in done:
        # `next` prepares the review this park may have completed.
        return {"ok": True, **named, "already": "parked", "do": onward}
    # The park may have completed a milestone group: its last open task is now parked.
    reviews = start_reviews(db, root, root / plan_rel, run)
    return {"ok": True, **told, "parked": done["parked"], "question": done["question"], "removed": done["removed"],
            **{key: done[key] for key in ("kept_ref", "removed_to", "note") if key in done},
            **({"judged": json.loads(report["verdict"])} if report["verdict"] is not None else {}),
            **({"milestone_review": reviews[0]} if reviews else {}),
            "do": (f"Task {step['task']} is set aside on its Implementer's question, with the tasks that depend "
                   f"on it. Start no Implementer for it. {onward}")}


def built_earlier(root, run, done):
    """The ids of the entries of `done`, the ledger's, whose commit is the run's base or comes before it.

    An earlier run built them, and this run's reviews read from its base:
    their code is in the repository and in no diff of this run.
    """
    return {line["id"] for line in done if subprocess.run(
        ["git", "merge-base", "--is-ancestor", str(line["commit"]), run["base"]], cwd=root,
        capture_output=True).returncode == 0}


def built_nothing(root, run, done, parked):
    """Whether a run that parked a task has built no task at all, so that its reviews would have no change to read.

    True when `parked` is not empty and no entry of `done`, the ledger's
    entries, has a commit that comes after the run's base. A task an
    earlier run built on this base counts as built: a restarted run has the
    stopped run's base, and its reviews read that change. With nothing
    parked it is false whatever the ledger holds, so a run restarted after a
    failed Checkpoint with every task in the ledger goes on to the
    Checkpoint. Testing "no step of this run is done" instead would stop
    that run.
    """
    if not parked:
        return False
    return len(built_earlier(root, run, done)) == len(done)


def close_step(db, root, plan_path, step, run_id):
    """Checks the task a step built and closes the step as done or failed; returns what `done` prints."""
    # A retry cannot absorb a previous attempt's stray commit into its base.
    first = db.execute("SELECT head FROM step WHERE run = ? AND task = ? AND attempt = 1 ORDER BY id DESC LIMIT 1",
                       (run_id, step["task"])).fetchone()
    snapshot = json.loads(fact(db, run_id, f"scope:{step['task']}") or "{}")
    evidence = check_task(root, plan_path, step["task"], run_id, first["head"], snapshot)
    written = evidence.get("ledger", {}).get("written", False)
    passed = sum(1 for check in evidence.get("checks", []) if check.get("status") == "passed")
    db.execute("UPDATE step SET state = ?, ended = ?, note = ? WHERE id = ?",
               ("done" if written else "failed", now(), None if written else failure_note(evidence), step["id"]))
    db.commit()
    result = {"ok": written, "step": step["id"], "task": step["task"], "attempt": step["attempt"],
              "checks_passed": passed, "check_ms": evidence.get("duration_ms")}
    result["do"] = f"Run: {command(root, 'next', '--plan', step['plan'])}"
    if written:
        result["commit"] = evidence["commit"]
        reviews = start_reviews(db, root, plan_path, run_by_id(db, run_id))
        if reviews:
            result["milestone_review"] = reviews[0]
    else:
        result["reason"] = evidence.get("error") or evidence.get("ledger", {}).get("reason", "checks failed")
    return result


def review_dir(root, run_id):
    """The folder a run's reviewers write their reports in: in the work tree, and ignored by this clone.

    It cannot be in `.git` with the rest of the state: Claude Code refuses an
    agent's write there, and in the first live trial two of three reviewers
    could not save a report. It is listed in `.git/info/exclude`, which
    changes no tracked file, so an Implementer's `git add -A` does not commit a
    report. What the reviews found is committed apart, by `record_reviews`.
    """
    pattern = "docs/runs/*/reviews/"
    exclude = (root / git(root, "rev-parse", "--git-common-dir")).resolve() / "info" / "exclude"
    listed = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
    if pattern not in listed.splitlines():
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text(listed + ("" if listed.endswith("\n") or not listed else "\n") + pattern + "\n",
                           encoding="utf-8")
    return root / "docs" / "runs" / run_id / "reviews"


def manifest_of(review):
    """The reviewers of a prepared review; the Domain review keeps its list under a name of its own."""
    name = run_domain_review.MANIFEST if review["tasks"] == DOMAINS else run_review.MANIFEST
    return json.loads((Path(review["out"]) / name).read_text(encoding="utf-8"))


def reader_of(review):
    """The module whose `collect` reads what a review's agents wrote."""
    if review["tasks"] in JUDGES:
        return run_judging
    return run_domain_review if review["tasks"] == DOMAINS else run_review


def milestone_groups(tasks):
    """The plan's milestone groups, each a list of task ids: from the task after one milestone's end to the next end.

    The tasks after the last `milestone_end` task are in no group.
    """
    groups, group = [], []
    for task in tasks:
        group.append(task["id"])
        if task["milestone_end"]:
            groups.append(group)
            group = []
    return groups


def progress_of(db, root, plan, run):
    """What a reviewer of the whole run is told of the tasks its diff does not hold; empty when it holds them all.

    Those are the tasks the run parked and the ones an earlier run built
    before this run's base.
    """
    parked = {row["task"] for row in parked_rows(db, run["run_id"])}
    done = ledger.standing(root / run["plan"], root)
    earlier = built_earlier(root, run, done)
    if not parked and not earlier:
        return ""
    return run_review.progress_text(plan, {line["id"] for line in done}, parked, earlier)


def start_reviews(db, root, plan_path, run):
    """Prepares the Milestone review of each group that has just become complete; returns the reviews' ids.

    It is called after every task that is recorded and after every park,
    and by `next`, so a command that died between the two loses no review.
    A group is reviewed when every task of it is done or parked, at least
    one is done, at least one was built by a step of this run, no review of
    this run holds one of its tasks, and a task of the plan is still
    neither done nor parked. The last rule is that the last milestone gets
    no review: nothing is left to build on it, and the Domain review that
    follows reads the same change. "Built by this run" keeps a run started
    in place of a stopped one from reviewing a group the stopped run built
    and reviewed. The review's tasks are the group's tasks this run
    built. Every review of one call reads from the same start, the end of
    the review before or the run's base, so none gets an empty range.
    """
    plan = parse_plan(plan_path)
    tasks = plan["tasks"]
    done = ledger.standing(plan_path, root)
    done_ids = {line["id"] for line in done}
    parked = {row["task"] for row in parked_rows(db, run["run_id"])}
    if all(task["id"] in done_ids | parked for task in tasks):
        return []
    built_here = {row["task"] for row in db.execute("SELECT task FROM step WHERE run = ? AND state = 'done'",
                                                     (run["run_id"],))}
    reviewed = {int(task) for row in db.execute(
        f"SELECT tasks FROM review WHERE run = ? AND tasks NOT IN ({', '.join('?' * len(NOT_MILESTONES))})",
        (run["run_id"], *NOT_MILESTONES)) for task in row["tasks"].split(",") if task}
    due = [group for group in milestone_groups(tasks)
           if set(group) <= done_ids | parked and set(group) & done_ids and set(group) & built_here
           and not set(group) & reviewed]
    if not due:
        return []
    last = db.execute("SELECT range FROM review WHERE run = ? ORDER BY id DESC LIMIT 1", (run["run_id"],)).fetchone()
    if last is None:
        # A run started in place of a stopped one has the first run's base, and the stopped run read the
        # milestones before this one. Reading them again costs a review and repeats its findings in a second receipt.
        last = db.execute(f"SELECT range FROM review WHERE plan = ? AND run != ? AND state = 'collected' AND tasks "
                          f"NOT IN ({', '.join('?' * len(NOT_MILESTONES))}) ORDER BY id DESC LIMIT 1",
                          (run["plan"], run["run_id"], *NOT_MILESTONES)).fetchone()
        # A branch rebuilt since then no longer holds the commit that review ended at. And a follow-on run's base
        # comes after that review's end: its first review starts at its base, or it would read the first run's work.
        ancestor = lambda early, late: subprocess.run(  # noqa: E731
            ["git", "merge-base", "--is-ancestor", early, late], cwd=root, capture_output=True).returncode == 0
        if last and not (ancestor(last["range"].split("..")[1], "HEAD")
                         and ancestor(run["base"], last["range"].split("..")[1])):
            last = None
    start = last["range"].split("..")[1] if last else run["base"]
    commit_range = f"{start}..{git(root, 'rev-parse', 'HEAD')}"
    prepared_ids = []
    for group in due:
        batch = [task for task in group if task in built_here]
        review_id = db.execute(
            "INSERT INTO review (plan, run, range, tasks, out, state) VALUES (?, ?, ?, ?, '', 'ready')",
            (run["plan"], run["run_id"], commit_range, ",".join(map(str, batch)))).lastrowid
        out = review_dir(root, run["run_id"]) / str(review_id)
        prepared = run_review.prepare(root, plan_path, commit_range, out, run_review.domains_dir(None), set(batch),
                                      parked, built_earlier(root, run, done), run_base=run["base"])
        # Keep preparation failures so the next step blocks before approval.
        db.execute("UPDATE review SET out = ?, state = ? WHERE id = ?",
                   (str(out), "ready" if prepared["ok"] else "failed: " + prepared.get("reason", ""), review_id))
        db.commit()
        prepared_ids.append(review_id)
    return prepared_ids


def review_step(db, root, plan_rel, run):
    """The step that starts a prepared review's agents, once; None when no review waits to be started."""
    review = db.execute("SELECT * FROM review WHERE run = ? AND state = 'ready' ORDER BY id", (run["run_id"],)).fetchone()
    if review is None:
        return None
    manifest = manifest_of(review)
    db.execute("UPDATE review SET state = 'started' WHERE id = ?", (review["id"],))
    db.commit()
    return {"kind": "review", "review": review["id"], "tasks": review["tasks"], "range": review["range"],
            **{k: manifest[k] for k in ("review_mode", "review_reason") if k in manifest},
            "reviewers": manifest["reviewers"],
            "do": (f"Start one agent for each reviewer, all in the background and all at once, each on its `model` "
                   f"and with exactly this prompt: \"Read <its prompt_file> and do what it says.\" Do not review "
                   f"the change yourself and do not wait for them: run "
                   f"{command(root, 'next', '--plan', plan_rel)} now and go on with the tasks. When all "
                   f"all of them have stopped, whatever they say, run: "
                   f"{command(root, 'review-done', '--review', review['id'])}")}


def waiting_reviews(db, root, plan_rel, run):
    """The reviews whose agents were started and whose reports are not read yet, with the reports still missing."""
    waiting = []
    for review in db.execute("SELECT * FROM review WHERE run = ? AND state = 'started' ORDER BY id", (run["run_id"],)):
        manifest = manifest_of(review)
        waiting.append({"review": review["id"],
                        "no_report_yet": [r["name"] for r in manifest["reviewers"]
                                          if not Path(r["result_file"]).is_file()],
                        "when_its_agents_have_stopped": command(root, "review-done", "--review", review["id"])})
    return waiting


def finish_review(root, review_id):
    """Reads a review's reports, as the object `review-done` prints.

    A reviewer whose report is missing or does not pass the check is run once
    more. After that the review is closed with what it has, and the problem
    stays in its record: a run must not wait for ever on one agent.
    """
    db = open_db(root)
    review = db.execute("SELECT * FROM review WHERE id = ?", (review_id,)).fetchone()
    if review is None:
        return {"ok": False, "reason": f"there is no review {review_id}"}
    if review["state"] in ("collected", "incomplete"):
        return {"ok": review["state"] == "collected", "review": review_id, "already": review["state"]}
    collected = reader_of(review).collect(Path(review["out"]))
    result = {"ok": collected["ok"], "review": review_id, "by_severity": collected.get("by_severity"),
              "problems": collected.get("problems", []), "do": f"Run: {command(root, 'next', '--plan', review['plan'])}"}
    if not collected["ok"] and review["tries"] == 0 and collected.get("problems"):
        db.execute("UPDATE review SET tries = 1 WHERE id = ?", (review_id,))
        db.commit()
        manifest = manifest_of(review)
        again = [r for r in manifest["reviewers"] if r["name"] in {p["name"] for p in collected["problems"]}]
        result["run_again"] = again
        result["do"] = (f"Start an agent again for each reviewer under `run_again`, on its `model`, with the prompt "
                        f"\"Read <its prompt_file> and do what it says.\" When they have stopped, run: "
                        f"{command(root, 'review-done', '--review', review_id)}")
        return result
    state = "collected" if collected["ok"] else "incomplete"
    db.execute("UPDATE review SET state = ? WHERE id = ?", (state, review_id))
    result["state"] = state
    db.commit()
    return result


def record_reviews(db, root, plan_rel, run):
    """Commits what the run's Milestone reviews found, once, and returns the summary `finished` carries.

    The reports are in `.git`, which a clone does not have. The findings are
    for the engineer, so they are committed under the run's id beside the
    receipts, where the run's other records go.
    """
    reviews = db.execute(f"SELECT * FROM review WHERE run = ? AND tasks NOT IN ({', '.join('?' * len(NOT_MILESTONES))}) "
                         "ORDER BY id", (run["run_id"], *NOT_MILESTONES)).fetchall()
    if not reviews:
        return None
    record, totals = [], {}
    for review in reviews:
        found = Path(review["out"]) / "findings.json" if review["out"] else None
        entry = {"review": review["id"], "tasks": review["tasks"], "range": review["range"],
                 "state": review["state"]}
        if found and found.is_file():
            manifest = manifest_of(review)
            entry.update({k: manifest[k] for k in ("review_mode", "review_reason") if k in manifest})
            collected = json.loads(found.read_text(encoding="utf-8"))
            entry.update(findings=collected["findings"], problems=collected["problems"])
            for level, count in collected["by_severity"].items():
                totals[level] = totals.get(level, 0) + count
        record.append(entry)
    rel = f"docs/runs/{run['run_id']}/milestone-reviews.json"
    path = root / rel
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"run": run["run_id"], "reviews": record}, indent=1) + "\n", encoding="utf-8")
        subprocess.run(["git", "add", "--", rel], cwd=root, capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", f"chore(run): record the milestone reviews of {run['run_id']}",
                        "--", rel], cwd=root, capture_output=True)
    return {"file": rel, "by_severity": totals,
            "not_reviewed": [entry["review"] for entry in record if entry["state"] != "collected"],
            # A review can close with a reviewer that never gave a valid report; say so where the counts are read.
            "reviewers_without_a_report": [f"review {entry['review']}: {problem['name']}"
                                           for entry in record for problem in entry.get("problems", [])]}


def checkpoint_rounds(db, run_id):
    """The Checkpoint rounds a run has finished, oldest first, each as its summary."""
    return [json.loads(row["summary"]) for row in
            db.execute("SELECT summary FROM checkpoint WHERE run = ? ORDER BY id", (run_id,))]


def checkpoint_scopes(plan, failed, without):
    """A repo-wide failure may implicate any built Task, a Task check only its owner."""
    ids = {check.get("task") for check in failed}
    return [scope for task in plan["tasks"] if task["id"] not in without
            and (None in ids or task["id"] in ids) for scope in task["write_scope"]]


def fix_step(root, plan_rel, run, round_no, evidence, settings, scopes):
    """The step that sends one Fixer for the checks a Checkpoint round failed.

    One agent takes all of them: they are the same change seen by different
    commands, and two agents repairing one tree would undo each other.
    """
    failed = [check for check in evidence["checks"] if check["status"] == "failed"]
    model = review_model(settings, "fix")
    rules = code_rules(switch(settings, "code_rules") != "off", switch(settings, "copy_plumbing") == "on", True)
    lines = [f"Fix the checks that fail on branch {git(root, 'branch', '--show-current')}, at commit "
             f"{evidence['commit']}. Plan: {plan_rel}. A script ran every task's checks and the repository's "
             f"lint, build and tests; these failed:", ""]
    for check in failed:
        task = f" (task {check['task']})" if check.get("task") else ""
        if check["kind"] == "test-cases":
            lines.append(f"- test-cases{task}: no test in the task's write scope carries `{check['command']}` in its name")
        else:
            lines.append(f"- {check['kind']}{task}: `{check['command']}` exited {check.get('exit_code')}, "
                         f"expected {check.get('expected_exit')}\n\n```\n{(check.get('output') or '')[-OUTPUT_TAIL:]}\n```")
    lines += ["", f"Write scope: {', '.join(scopes)}", TEST_GUIDANCE,
              "Find the cause of each and fix it in the code. Change a test only when the test is wrong, "
              "and say why in the commit message. Do not edit the plan, the PRD or a task file. "
              "Check the repair with targeted tests. "
              + CO_TENANCY.format(ask="say so in your reply"),
              *([rules] if rules else []),
              f"Commit your work with a `fix(...)` message that ends with the trailer `Base-SHA: {run['base']}`. "
              "Leave no uncommitted change. Reply with one line."]
    prompt_file = state_dir(root) / "steps" / f"checkpoint-fix-{round_no}.prompt.md"
    prompt_file.parent.mkdir(parents=True, exist_ok=True)
    prompt_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"kind": "agent", "run_id": run["run_id"], "fix_for": "checkpoint", "round": round_no, "model": model,
            "failed": [f"{check['kind']}: {check['command']}" for check in failed], "prompt_file": str(prompt_file),
            "do": (f"Start one agent on the model `{model}` with exactly this prompt: \"Read {prompt_file} and do "
                   f"what it says.\" Do not fix anything yourself. When the agent stops, whatever it says, run: "
                   f"{command(root, 'checkpoint', '--plan', plan_rel)}")}


def run_checkpoint(root, plan_path):
    """Runs one Checkpoint round, as the object `checkpoint` prints.

    A round that passed at the commit the branch is still at is not run
    again, so a session that lost the reply can ask twice. A failed round
    always leads to a new one when asked, even when the Fixer committed
    nothing: that uses up a round, so an agent that cannot fix the check
    ends the Checkpoint and does not loop.
    """
    plan_rel = plan_path.relative_to(root).as_posix()
    db = open_db(root)
    run = current_run(db, plan_rel)
    if run is None:
        return {"ok": False, "reason": f"no run of {plan_rel} has started; run `next` first"}
    onward = f"Run: {command(root, 'next', '--plan', plan_rel)}"
    rounds = checkpoint_rounds(db, run["run_id"])
    head = git(root, "rev-parse", "HEAD")
    if rounds and rounds[-1]["passed"] and rounds[-1]["commit"] == head:
        return {"ok": True, "already": "passed", "round": len(rounds), "do": onward}
    if rounds and not rounds[-1]["passed"]:
        last = rounds[-1]
        snapshot = json.loads(fact(db, run["run_id"], f"checkpoint_scope:{last['round']}") or "{}")
        scopes = snapshot["paths"] if snapshot else checkpoint_scopes(parse_plan(plan_path), last["failed"], last["without"])
        try:
            scope_check.require_scope(root, last["commit"], scopes, snapshot.get("before"))
        except ValueError as error:
            return {"ok": False, "reason": str(error), "do": "Clean up the Fixer's changes and retry checkpoint."}
    if len(rounds) >= CHECK_ROUNDS:
        return {"ok": False, "reason": f"the Checkpoint has run {CHECK_ROUNDS} times", "do": onward}
    if git(root, "status", "--porcelain", "--untracked-files=no"):
        return {"ok": False, "reason": "tracked files have uncommitted changes; the checks would not name a commit",
                "do": "Commit or discard them, then run this command again."}
    settings = repo_settings(root)
    without = without_parked(db, run["run_id"])
    evidence = verify.verify(argparse.Namespace(
        plan=str(plan_path), tasks=None, all_tasks=True, without=without, root=str(root), timeout=900,
        lint=settings.get("lint") or None, build=settings.get("build") or None, test=settings.get("test") or None))
    round_no = len(rounds) + 1
    checks = evidence["checks"]
    summary = {"round": round_no, "commit": evidence["commit"], "passed": evidence["passed"],
               "checks": len(checks), "duration_ms": evidence["duration_ms"],
               # The parked tasks, whose checks this round left out.
               "without": [int(task) for task in without.split(",")] if without else [],
               **({"error": evidence["error"]} if evidence.get("error") else {}),
               "failed": [{"kind": c["kind"], "command": c["command"], "task": c.get("task"),
                           "exit_code": c.get("exit_code")} for c in checks if c["status"] == "failed"],
               # A bullet that is not an exit-code check was not run, which is not a pass: it is listed for the engineer.
               "not_run": [{"task": c.get("task"), "command": c["command"]} for c in checks
                           if c["kind"] == "acceptance" and c["status"] == "not_run"]}
    db.execute("INSERT INTO checkpoint (plan, run, head, passed, summary) VALUES (?, ?, ?, ?, ?)",
               (plan_rel, run["run_id"], evidence["commit"], int(evidence["passed"]), json.dumps(summary)))
    db.commit()
    # The receipt lists every check of every round, which the summary above does not keep.
    evidence_file(root, run["run_id"], f"checkpoint-{round_no}").write_text(json.dumps(evidence), encoding="utf-8")
    result = {"ok": evidence["passed"], **summary, "do": onward}
    if not evidence["passed"] and summary["failed"] and round_no < CHECK_ROUNDS:
        scopes = checkpoint_scopes(parse_plan(plan_path), summary["failed"], summary["without"])
        snapshot = scope_check.snapshot(root, scopes, untracked(root))
        set_fact(db, run["run_id"], f"checkpoint_scope:{round_no}", json.dumps(snapshot))
        result["fix"] = fix_step(root, plan_rel, run, round_no, evidence, settings, scopes)
        result["do"] = result["fix"]["do"]
    return result


def review_model(settings, role, default=None):
    """Resolve the model for an assignment and its Run Receipt entry."""
    if default is None:
        default = run_review.platform_review_defaults(__file__)[role]
    models = settings.get("review_models")
    models = models if isinstance(models, dict) else {}
    if role == "contract_lint":
        # Existing platform installs already name their strongest Task model.
        tasks = settings.get("task_models")
        return models.get(role, tasks.get("deep", default) if isinstance(tasks, dict) else default)
    if role == "tests":
        return models.get(role, models.get("first_round", default))
    return models.get(role, default)


def start_reviewer(db, root, plan_rel, run, name, model, prompt, quotes):
    """Prepares a review of the whole run that one agent does; `review_step` then names it.

    `prompt` is given the commit range and the file the agent reports in,
    and returns what the agent is told. The report is read as a Milestone
    review's reviewers' are.

    @param quotes - whether the agent's findings are about code, so each
      must quote its line or name where something is missing; the prompt
      must ask for the same (`run_review.report_text`)
    """
    head = git(root, "rev-parse", "HEAD")
    commit_range = f"{run['base']}..{head}"
    review_id = db.execute("INSERT INTO review (plan, run, range, tasks, out, state) VALUES (?, ?, ?, ?, '', 'ready')",
                           (plan_rel, run["run_id"], commit_range, name)).lastrowid
    out = review_dir(root, run["run_id"]) / str(review_id)
    out.mkdir(parents=True, exist_ok=True)
    result_file = out / f"{name}.result.json"
    prompt_file = out / f"{name}.prompt.md"
    prompt_file.write_text(prompt(commit_range, result_file), encoding="utf-8")
    reviewers = [{"name": name, "model": model, "prompt_file": str(prompt_file), "result_file": str(result_file)}]
    (out / run_review.MANIFEST).write_text(
        json.dumps({"plan": plan_rel, "range": commit_range, **run_review.reviewed(root, head, quotes),
                    "reviewers": reviewers}, indent=1) + "\n", encoding="utf-8")
    db.execute("UPDATE review SET out = ? WHERE id = ?", (str(out), review_id))
    db.commit()


def start_flow_check(db, root, plan, plan_rel, run, settings):
    """Prepares the Checkpoint's agent, once the checks have passed; `review_step` then names it.

    The wording is the Workflow script's Checkpoint prompt, but for how the
    agent hands in its report: as a file, like every reviewer here.
    """
    start_reviewer(db, root, plan_rel, run, FLOW_CHECK, review_model(settings, "first_round"),
                   lambda commit_range, result_file: (
        f"Final quality gate on branch {git(root, 'branch', '--show-current')}. Lint, build, tests and the plan's "
        f"acceptance checks have been run by a script; do not run them again. "
        f"If the diff {commit_range} touches product source (not just tests/docs/config), "
        f"exercise the changed flow end-to-end yourself: run the changed entry point "
        f"(CLI, script, server route, or exported function) with a realistic input and "
        f"compare what it does with the plan's intent (\"{plan['metadata']['intent']}\"). Do NOT invoke the "
        f"built-in /verify skill; it refuses model invocation. If nothing changed can be "
        f"run, add one severity 'low' finding with rule 'end-to-end' that says the end-to-end check did not run and why. "
        f"Report each failure as a finding with source 'checkpoint' and rule 'end-to-end', "
        f"severity 'high'. target = the failing rule or flow; file = the file at fault. "
        f"Do NOT edit files. Write no findings if everything passed.\n\n"
        f"{run_review.report_text(result_file, False)}\n"
        + (f"\n{progress_of(db, root, plan, run)}\n" if progress_of(db, root, plan, run) else "")), False)


def start_domain_review(db, root, plan_path, plan_rel, run):
    """Prepares the Domain review of the whole run; `review_step` then names its reviewers.

    The runner records preparation failures and blocks until restart.
    """
    commit_range = f"{run['base']}..{git(root, 'rev-parse', 'HEAD')}"
    review_id = db.execute("INSERT INTO review (plan, run, range, tasks, out, state) VALUES (?, ?, ?, ?, '', 'ready')",
                           (plan_rel, run["run_id"], commit_range, DOMAINS)).lastrowid
    out = review_dir(root, run["run_id"]) / str(review_id)
    try:
        prepared = run_domain_review.prepare(root, plan_path, commit_range, out, run_review.domains_dir(None), [],
                                             {row["task"] for row in parked_rows(db, run["run_id"])},
                                             built_earlier(root, run, ledger.standing(plan_path, root)))
    except (OSError, ValueError) as error:
        prepared = {"ok": False, "reason": str(error)}
    db.execute("UPDATE review SET out = ?, state = ? WHERE id = ?",
               (str(out), "ready" if prepared["ok"] else "failed: " + prepared.get("reason", ""), review_id))
    db.commit()


def record_domain_review(db, root, plan_rel, run):
    """Commits what the Domain review found under the run's id, once; returns the summary `finished` carries."""
    review = db.execute("SELECT * FROM review WHERE run = ? AND tasks = ?", (run["run_id"], DOMAINS)).fetchone()
    if review is None:
        return None
    found = Path(review["out"]) / "findings.json"
    if not found.is_file():
        return {"state": review["state"]}
    collected = json.loads(found.read_text(encoding="utf-8"))
    rel = f"docs/runs/{run['run_id']}/domain-review.json"
    path = root / rel
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"run": run["run_id"], "range": review["range"], **{
            key: collected[key] for key in ("findings", "by_severity", "by_domain", "problems")}}, indent=1) + "\n",
            encoding="utf-8")
        subprocess.run(["git", "add", "--", rel], cwd=root, capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", f"chore(run): record the Domain review of {run['run_id']}",
                        "--", rel], cwd=root, capture_output=True)
    return {"file": rel, "by_severity": collected["by_severity"], "by_domain": collected["by_domain"],
            "reviewers_without_a_report": [problem["name"] for problem in collected["problems"]]}


def record_checkpoint(db, root, plan_rel, run):
    """Commits the Checkpoint's rounds and its agent's findings under the run's id, once; returns the summary `finished` carries."""
    rounds = checkpoint_rounds(db, run["run_id"])
    flow = db.execute("SELECT * FROM review WHERE run = ? AND tasks = ?", (run["run_id"], FLOW_CHECK)).fetchone()
    found = Path(flow["out"]) / "findings.json" if flow else None
    agent = json.loads(found.read_text(encoding="utf-8")) if found and found.is_file() else None
    rel = f"docs/runs/{run['run_id']}/checkpoint.json"
    path = root / rel
    if rounds and not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"run": run["run_id"], "rounds": rounds,
                                    # None when the checks never passed, so the agent was not sent.
                                    "agent": agent and {"findings": agent["findings"], "problems": agent["problems"]}},
                                   indent=1) + "\n", encoding="utf-8")
        subprocess.run(["git", "add", "--", rel], cwd=root, capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", f"chore(run): record the Checkpoint of {run['run_id']}",
                        "--", rel], cwd=root, capture_output=True)
    if not rounds:
        return None
    last = rounds[-1]
    return {"file": rel, "passed": last["passed"], "rounds": len(rounds), "checks": last["checks"],
            "still_failing": last["failed"], "not_run": last["not_run"],
            # A round saved by the script from before parking has no such list.
            "without": last.get("without", []),
            "agent_findings": agent and agent["by_severity"],
            "agent_gave_no_report": bool(agent and agent["problems"])}


def evidence_file(root, run_id, name):
    """The file that keeps what verify.py returned for one run of checks, until the receipt is written."""
    return state_dir(root) / "steps" / f"{run_id}-{name}.evidence.json"


@contextmanager
def receipt_lock(root):
    """Holds the one lock on this repository's receipts while a command reads and adds to one.

    Reviews run together, so two `review-done` commands can run at once. The
    record writer reads the receipt, changes it and writes it back, and without
    a lock the second command's write drops the first one's records. The lock
    is a write transaction on a database of its own: SQLite waits for it on
    every platform, and the run database stays free for the command's own writes.
    """
    receipts_dir(root).mkdir(parents=True, exist_ok=True)
    lock = sqlite3.connect(receipts_dir(root) / "lock.db", timeout=120, isolation_level=None)
    try:
        lock.execute("BEGIN IMMEDIATE")
        yield
    finally:
        lock.close()


def review_report(receipt, db, plan, review):
    """Adds a read review's findings and Review Report to the receipt; returns the report's id, or None.

    None is a review nobody read: one still running, one that could not be
    prepared, or one whose reports gave nothing to read. The Milestone
    reviews share a Stage, so each is a round of it, numbered in the order
    the reviews were prepared, which does not change when one is read late.
    """
    found = Path(review["out"]) / "findings.json" if review["out"] else None
    if review["tasks"] in JUDGES or review["state"] not in ("collected", "incomplete") or not found or not found.is_file():
        return None
    collected = json.loads(found.read_text(encoding="utf-8"))
    if review["tasks"] not in NOT_MILESTONES:
        earlier = db.execute(f"SELECT COUNT(*) FROM review WHERE run = ? AND id < ? AND tasks NOT IN "
                             f"({', '.join('?' * len(NOT_MILESTONES))})",
                             (review["run"], review["id"], *NOT_MILESTONES)).fetchone()[0]
        return receipt.review("Milestone review", earlier + 1, collected)
    if review["tasks"] == ACCEPTANCE:
        collected = run_step_receipt.scope_to_plan(collected, plan["requirements"])
    return receipt.review(STAGE_OF[review["tasks"]], 1, collected)


def stage_result(name, db, root, plan, run, done_ids, reports, adversarial_asked):
    """The result of one Stage as the receipt records it, or None while the run does not know it yet.

    `reports` maps each read review's `tasks` value to its report id; the
    Milestone reviews' ids are under "milestones", as a list.
    `adversarial_asked` is whether the receipt's settings have the
    Adversarial review on.
    """
    pending = lambda *where: db.execute(  # noqa: E731
        f"SELECT 1 FROM review WHERE run = ? AND state IN ('ready', 'started') AND tasks {where[0]}",
        (run["run_id"], *where[1:])).fetchone() is not None
    one = lambda kind: db.execute("SELECT * FROM review WHERE run = ? AND tasks = ?",  # noqa: E731
                                  (run["run_id"], kind)).fetchone()
    read = lambda kind: {"result": "Passed", "reports": [reports[kind]]} if kind in reports else None  # noqa: E731
    for row in db.execute("SELECT tasks FROM review WHERE run = ? "
                          "AND (state = 'incomplete' OR state LIKE 'failed: %')", (run["run_id"],)):
        kind = row["tasks"]
        if kind not in JUDGES and STAGE_OF.get(kind, "Milestone review") == name:
            ids = reports.get("milestones", []) if kind not in NOT_MILESTONES else (
                [reports[kind]] if kind in reports else [])
            return {"result": "Failed", "reports": ids, "notes": "Required review incomplete"}
    if name == "PRD validation":
        kept = fact(db, run["run_id"], "readiness")
        readiness = json.loads(kept) if kept else None
        return readiness and {"result": "Passed" if readiness["verdict"] in READY else "Failed",
                              "notes": f"{readiness['verdict']}; {readiness['by']}"}
    if name == "Planning":
        # The plan was written and validated before the run; a run that got past PRD validation has it.
        return {"result": "Passed"}
    if name == "Implementation":
        parked = parked_rows(db, run["run_id"])
        if not all(task["id"] in done_ids | {row["task"] for row in parked} for task in plan["tasks"]):
            return None
        # From the `parked` table and not the receipt's tasks, which hold no parked task until the freeze. A run
        # that parked what was left and built nothing has not passed: it stops, and `restart` marks this Stage Failed.
        if parked and built_nothing(root, run, ledger.standing(root / run["plan"], root), parked):
            return None
        return {"result": "Passed"}
    if name == "Milestone review":
        if pending(f"NOT IN ({', '.join('?' * len(NOT_MILESTONES))})", *NOT_MILESTONES):
            return None
        if reports.get("milestones"):
            modes = []
            for row in db.execute("SELECT * FROM review WHERE run = ? ORDER BY id", (run["run_id"],)):
                if row["tasks"] not in NOT_MILESTONES and row["state"] == "collected":
                    manifest = manifest_of(row)
                    if "review_mode" in manifest:
                        modes.append(f"Tasks {row['tasks']} {manifest['review_mode']} ({manifest['review_reason']})")
            return {"result": "Passed", "reports": reports["milestones"],
                    **({"notes": " / ".join(modes)} if modes else {})}
        taken = json.loads(fact(db, run["run_id"], "prior_passes") or "{}")
        built_here = db.execute("SELECT 1 FROM step WHERE run = ?", (run["run_id"],)).fetchone() is not None
        if "Milestone review" in taken.get("stages", []) and not built_here:
            # The stopped run reviewed every milestone, and this run built no task for a reviewer to read.
            return {"result": "Skipped", "skip_reason": "passed in an earlier run",
                    "notes": f"passed in {taken['run_id']}, whose receipt holds its findings"}
        earlier = db.execute(f"SELECT run FROM review WHERE plan = ? AND run != ? AND state = 'collected' AND tasks "
                             f"NOT IN ({', '.join('?' * len(NOT_MILESTONES))}) ORDER BY id DESC",
                             (run["plan"], run["run_id"], *NOT_MILESTONES)).fetchone()
        if earlier:
            # The plan has milestones, but each one this run could have reviewed was built and read before it.
            return {"result": "Skipped", "skip_reason": "not applicable",
                    "notes": f"the milestones built before this run were reviewed in {earlier['run']}, "
                             "whose receipt holds the findings"}
        # A plan whose only milestone is its last task has one group, the whole plan, which the Domain review reads.
        mid_plan = any(task["milestone_end"] for task in plan["tasks"][:-1])
        return {"result": "Skipped", "skip_reason": "not applicable" if mid_plan else "no milestones"}
    if name == "Checkpoint":
        rounds = checkpoint_rounds(db, run["run_id"])
        if rounds and rounds[-1]["passed"]:
            # The checks passed, and the Stage waits for the agent that tries the changed flow.
            sent = one(FLOW_CHECK)
            if sent is None or pending("= ?", FLOW_CHECK):
                return None
            return {"result": "Passed", "reports": [reports[FLOW_CHECK]] if FLOW_CHECK in reports else []}
        return {"result": "Failed", "reports": []} if len(rounds) >= CHECK_ROUNDS else None
    if name == "Domain review":
        if DOMAINS not in reports:
            return None
        collected = json.loads((Path(one(DOMAINS)["out"]) / "findings.json").read_text(encoding="utf-8"))
        return {"result": "Passed", "domains": [reviewer["domain"] for reviewer in collected["reviewers"]],
                "reports": [reports[DOMAINS]]}
    if fact(db, run["run_id"], "changes") is None:
        return None
    code, standards = code_files(db, root, run)
    if name == "Adversarial review":
        # Only another vendor's tool performs it, and the step script starts none. A repo that asked for the
        # review gets a reason of its own: `repo setting` would say the repo had switched it off.
        return {"result": "Skipped",
                "skip_reason": ("not supported" if adversarial_asked else "repo setting") if code else "not applicable"}
    if name == "Documentation pass":
        asked = fact(db, run["run_id"], "doc_pass") or ""
        if not code:
            return {"result": "Skipped", "skip_reason": "not applicable"}
        if asked.startswith("failed"):
            return {"result": "Failed", "notes": asked.split(": ", 1)[1]}
        general = sorted(path for path, standard in standards.items() if standard == "general")
        passed = read(DOC_CHECK)
        return passed and {**passed, **({"notes": f"fallback documentation standard used: {', '.join(general)}"}
                                        if general else {})}
    return read(ALIGNMENT if name == "Plan alignment" else ACCEPTANCE)


def sync_receipt(db, root, plan_path, plan_rel, run, plan, settings):
    """Adds to the run's receipt everything the run has learned that the receipt lacks; returns the refusal, or None.

    Every command ends with this, so a Stage is recorded by the command that
    gave it its result. It works from the run's state and not from what the
    command just did: a command that died before it got here loses nothing,
    because the next one adds what is missing. A Stage is recorded only after
    every Stage before it, since the receipt keeps them in list order, and
    nothing after a Failed one.
    """
    run_id = run["run_id"]
    try:
        with receipt_lock(root):
            start_receipt(db, root, run_id, plan, run["base"])
            receipt = run_step_receipt.Receipt(receipts_dir(root), run_id)
            if receipt.frozen():
                return None
            reports = {}
            for review in db.execute("SELECT * FROM review WHERE run = ? ORDER BY id", (run_id,)).fetchall():
                rid = review_report(receipt, db, plan, review)
                if rid and review["tasks"] in NOT_MILESTONES:
                    reports[review["tasks"]] = rid
                elif rid:
                    reports.setdefault("milestones", []).append(rid)

            def keep_refused():
                if receipt.not_recorded:
                    kept = json.loads(fact(db, run["run_id"], "not_recorded") or "[]")
                    set_fact(db, run["run_id"], "not_recorded",
                             json.dumps(kept + [line for line in receipt.not_recorded if line not in kept]))
            keep_refused()
            # The freeze takes the last entry's commit as the candidate, so the runs of checks go in as they happened.
            checks = [(f"checkpoint-{number}", f"checkpoint:r{number}")
                      for number in range(1, len(checkpoint_rounds(db, run["run_id"])) + 1)]
            for name, at in [*checks, ("doc-pass", "Documentation pass edits"), ("final", "final candidate")]:
                if evidence_file(root, run_id, name).exists():
                    receipt.evidence(at, json.loads(evidence_file(root, run_id, name).read_text(encoding="utf-8")))
            done = ledger.standing(plan_path, root)
            for line in done:
                # Only this run's attempts count: a task an earlier run tried and this one built is this one's work.
                attempts = db.execute("SELECT COUNT(*) FROM step WHERE run = ? AND task = ?",
                                      (run_id, line["id"])).fetchone()[0]
                task = next(task for task in plan["tasks"] if task["id"] == line["id"])
                receipt.task({"id": line["id"], "status": "done", "attempts": attempts, "commit": line["commit"],
                              # A task that was in the ledger before the run began was built by no step of it.
                              **({"model": model_for(task, attempts, settings)} if attempts else {"ledger": True})})
            recorded = {stage["name"]: stage["result"] for stage in receipt.read()["stages"]}
            # The receipt's setting and not the repo's of today: it was read when the run started.
            asked = receipt.read()["settings"].get("adversarial_review") == "on"
            for name in STAGES:
                if name not in recorded:
                    result = stage_result(name, db, root, plan, run, {line["id"] for line in done}, reports, asked)
                    if result is None:
                        break
                    if name == "Implementation":
                        if pending_report(db, run_id) is not None:
                            # A park that died before it wrote its report's outcome: the task is parked and the
                            # report is not yet one of `implementer_findings`. The Stage is recorded once, so it waits
                            # for the `next` that writes the outcome, or the finding would never be made.
                            break
                        made = implementer_findings(db, run)
                        if made:
                            # Here and not as each task is parked: a finding must cite a Review Report of a Stage,
                            # and this Stage is the only one that always has its result once the last park is made.
                            # No task is parked after it, so one report holds every such finding.
                            rid = receipt.review("Implementation", 1, {"findings": made, "reviewers": []})
                            result = {**result, "reports": [rid]}
                            keep_refused()
                    if name == "Adversarial review":
                        changed = json.loads(fact(db, run["run_id"], "changes"))
                        receipt.set(change_kinds={entry["path"]: entry["kind"] for entry in changed["kinds"]},
                                    doc_standards=code_files(db, root, run)[1])
                    receipt.stage(name, **result)
                    recorded[name] = result["result"]
                if recorded[name] == "Failed":
                    break
            if "Implementation" in recorded:
                # On every command, not only the one that recorded the Stage, which may have died before this.
                link_findings(db, receipt, run_id)
    except (run_step_receipt.Refused, OSError, ValueError, KeyError, TypeError) as error:
        return str(error)
    return None


def record_receipt(db, root, plan_path, plan_rel, run, plan, settings, terminal_state=None, closing=None):
    """Brings the run's receipt up to date and returns the summary a step carries.

    With no `terminal_state` the run is not over: the receipt stays in
    `.git`, unfrozen, and the summary names that file. With one it is frozen
    in that state, copied to `docs/runs/<run id>/` and committed, once, and
    the summary carries its facts. `closing` is given the receipt just before
    the freeze, to add what only a run that is ending records. A receipt that
    cannot be written is reported as an `error`; the files `record_reviews` and the others commit
    still hold the findings.
    """
    run_id = run["run_id"]
    rel = f"docs/runs/{run_id}/receipt.json"
    kept = receipts_dir(root) / run_id
    if not (root / rel).exists():
        refused = sync_receipt(db, root, plan_path, plan_rel, run, plan, settings)
        if refused:
            return {"error": f"the receipt could not be written: {refused}"}
        if terminal_state is None:
            return {"file": str(kept / "receipt.json"), **receipt_counts(db, run, kept / "receipt.json")}
        try:
            with receipt_lock(root):
                receipt = run_step_receipt.Receipt(receipts_dir(root), run_id)
                if closing and not receipt.frozen():
                    closing(receipt)
                receipt.freeze(terminal_state, plan_rel)
        except (run_step_receipt.Refused, OSError, ValueError, KeyError, TypeError) as error:
            return {"error": f"the receipt could not be written: {error}"}
        folder = root / "docs" / "runs" / run_id
        shutil.copytree(kept, folder, dirs_exist_ok=True)
        artifacts = ("receipt.json", "receipt.md", "reports", "context_graph.jsonld", "shacl_report.json")
        paths = [f"docs/runs/{run_id}/{name}" for name in artifacts if (folder / name).exists()]
        subprocess.run(["git", "add", "--", *paths], cwd=root, capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", f"chore(run): record the receipt of {run_id}", "--", *paths],
                       cwd=root, capture_output=True)
    receipt = receipt_view(json.loads((root / rel).read_text(encoding="utf-8")))
    return {"file": rel, **receipt_counts(db, run, root / rel),
            **{key: receipt[key] for key in ("terminal_state", "gates", "gate_failures", "candidate", "pending_decisions",
                                             "incomplete_tasks", "frozen_at") if key in receipt}}


def receipt_counts(db, run, path):
    """How many findings a receipt holds, and the findings it refused, which are in no receipt."""
    receipt = json.loads(Path(path).read_text(encoding="utf-8"))
    return {"findings": len(receipt["findings"]), "not_recorded": json.loads(fact(db, run["run_id"], "not_recorded") or "[]")}


def lint_block(root, plan_rel, run_id, reason):
    return {"kind": "blocked", "run_id": run_id, "reason": reason,
            "do": "Correct, validate and commit the contracts, then start a new run with "
                  + command(root, "restart", "--plan", plan_rel)}


CONTRACT_LINT_MAX_PASSES = 2
"""Cap Contract Lint at 1 open-ended pass + 1 narrow verification pass so restarts cannot loop indefinitely."""


def contract_lint_step(db, root, plan, plan_rel, run, settings):
    """Review a frozen plan once, with at most one narrow verification recheck after restart."""
    if switch(settings, "contract_lint") == "off":
        return None
    run_id = run["run_id"]
    revision = plan["plan_sha"] + "-" + plan["prd"]["sha"]
    if fact(db, run_id, "contract_lint") == revision:
        return None
    pass_no = int(fact(db, run_id, "contract_lint_pass") or "1")
    if pass_no > CONTRACT_LINT_MAX_PASSES:
        set_fact(db, run_id, "contract_lint", revision)
        return None
    folder = review_dir(root, run_id)
    folder.mkdir(parents=True, exist_ok=True)
    result = folder / f"contract-lint-{revision}.json"
    if result.exists():
        try:
            blockers = json.loads(result.read_text(encoding="utf-8"))["blockers"]
            if not isinstance(blockers, list) or not all(isinstance(b, str) and b.strip() for b in blockers):
                raise ValueError("expected a list of nonempty strings")
        except (OSError, KeyError, TypeError, ValueError) as error:
            return {"kind": "blocked", "run_id": run_id, "reason": f"Invalid Contract Lint report {result}: {error}"}
        if blockers:
            reason = "Contract Lint: " + " / ".join(blockers)
            set_fact(db, run_id, "contract_lint_block", reason)
            set_fact(db, run_id, "contract_lint_blockers", json.dumps(blockers))
            return lint_block(root, plan_rel, run_id, reason)
        set_fact(db, run_id, "contract_lint", revision)
        return None

    prompt = state_dir(root) / "steps" / f"{run_id}-contract-lint.prompt.md"
    files = [f"{plan_rel}/{task['file']}" for task in plan["tasks"]]
    prior_raw = fact(db, run_id, "contract_lint_prior_blockers")
    prior_blockers = json.loads(prior_raw) if prior_raw else []
    if pass_no >= 2 and prior_blockers:
        prompt.write_text("\n".join([
            "# Contract Lint (Verification Pass 2 of 2)",
            f"Verify ONLY whether the Pass 1 blockers below are now resolved in {plan_rel}/plan.md, "
            f"{plan['prd']['source']} and these frozen Task contracts:",
            *files,
            "",
            "## Pass 1 blockers to verify",
            *(f"{idx}. {item}" for idx, item in enumerate(prior_blockers, 1)),
            "",
            "Do NOT introduce new unrelated findings or fresh scope expansions on this verification pass.",
            "Report ONLY Pass 1 blockers from the numbered list above that remain unresolved or contradictory.",
            f'Write only {result} as JSON {{"blockers": ["..."]}}. Use an empty list when every Pass 1 blocker is resolved.',
        ]), encoding="utf-8")
    else:
        prompt.write_text("\n".join([
            "# Contract Lint",
            f"Review these frozen Task contracts against {plan_rel}/plan.md, {plan['prd']['source']} and its AERS.",
            *files, *plan.get("warnings", []),
            "For every frozen Task, audit all eight failure classes where applicable. Open and inspect the real "
            "repository files each Task touches. Do not review the plan in isolation.",
            "1. Dependency / provider outages: require a logged HTTP 500 for auth service, database or key-fetch "
            "failures. Never mask an outage as a 401 or a fake fallback. Trace refusal precedence across all wrappers.",
            "2. Failed or unreadable client responses: require explicit tests for both transport rejection "
            "(TypeError / offline) and non-JSON HTTP error bodies (for example an HTML 502), with zero unhandled "
            "rejections escaping UI event handlers.",
            "3. Discriminating test fixtures: show how the wrong implementation fails. Case-insensitive sorting "
            "needs apple before Bravo and Zebra. Numeric sorting needs out-of-order multi-digit IDs or ordinals "
            "such as 9, 10, 100 or 2, 10, so a default string sort fails. Rounding needs negative and zero boundary "
            "ties such as -1.5 and -0.5, not only positive ties. A preserved-timestamp or no-write assertion must "
            "advance the injected or manual clock before asserting that updated_at or metadata was not rewritten. "
            "Pin the server clock for date boundaries and assert exact preserved timestamp equality on edit. "
            "Check ties, exact counts and TC IDs.",
            "4. Scaffold defaults and shell geometry: check generated dark-mode CSS, auth settings and framework "
            "boilerplate against each Closed Decision, and require explicit overrides for conflicts. Inspect the "
            "actual shell components (App, header or topbar, global CSS) against the layout specs. Fixed pixel "
            "heights and percentage splits must account for existing shell chrome such as the header or topbar "
            "height without viewport overflow. Every file that needs a theme override must be in the Task's "
            "write_scope.",
            "5. Pre-existing call-chain and lifecycle ordering: open the actual entry points the plan touches "
            "(DB openers and migrations, schema init, routers, hooks). No existing setup code may run before the "
            "new invariant. Examples: opening or migrating a DB before rejecting a newer schema version, or "
            "popstate firing after window.location has already changed with no specified restoration mechanism.",
            "6. Cross-task write_scope, flag and retirement ownership: trace every later Task's deletion, grep "
            "and retirement gates (test ! -d, rg forbidden-symbol checks). Earlier Tasks must be forbidden from "
            "adding imports or feature-flag reads in files outside the retirement Task's write_scope. Every Task "
            "that must modify shared UI chrome, modals or helper entry points must list those files in its "
            "write_scope.",
            "7. Global listener and overlay ownership: inspect existing window and document event listeners "
            "(Escape, keydown, popstate, beforeunload) for multi-owner collisions, such as a stacked drawer and a "
            "modal or palette both dismissing on one Escape. The plan must name one owner, with the shared "
            "component in write_scope.",
            "8. CI and parallel test-runner reality: inspect .github/workflows/ci.yml or the equivalent CI and "
            "test config. New E2E and integration specs must work in the real CI environment: shared container, "
            "parallel workers and pre-existing data. They must seed their own data, not rely on clean local-only "
            "scripts.",
            "Check that redirects and guards have one owner. Verify helper quirks against their implementations.",
            "Open and verify the real source files and CI config before reporting a blocker. Report ONLY concrete "
            "contradictions, missing write_scope files, or spec omissions that would cause a broken build or "
            "false-green test, never speculative style nits. Cite Task, real file path, and rule.",
            f'Write only {result} as JSON {{"blockers": ["..."]}}. Use an empty list when clear.',
        ]), encoding="utf-8")
    model = review_model(settings, "contract_lint")
    return {"kind": "agent", "run_id": run_id, "for": "contract-lint", "model": model,
            "prompt_file": str(prompt), "result_file": str(result),
            "do": f'Start one Reviewer on `{model}` with "Read {prompt} and do what it says." '
                  f"Then run: {command(root, 'next', '--plan', plan_rel)}"}


def readiness_step(db, root, plan, plan_rel, run, settings):
    """PRD validation: the step that settles it, or None once the run may go on.

    The plan's author scored the PRD when the plan was written and recorded
    the verdict with the PRD's hash. While the PRD is unchanged that verdict
    stands, so the same PRD does not get a different verdict on every run.
    Only a plan that records none, or a PRD that has changed, is scored here.
    """
    kept = fact(db, run["run_id"], "readiness")
    if kept is None:
        if not plan["prd"]["exists"]:
            return {"kind": "blocked", "run_id": run["run_id"],
                    "reason": f"source_prd \"{plan['prd']['source']}\" does not resolve to a file"}
        if not plan["readiness"]["current"]:
            result_file = review_dir(root, run["run_id"]) / "prd-validation.result.json"
            result_file.parent.mkdir(parents=True, exist_ok=True)
            prompt_file = state_dir(root) / "steps" / f"{run['run_id']}-prd-validation.prompt.md"
            prompt_file.write_text(run_last_stages.readiness_prompt(plan["prd"]["source"], result_file),
                                   encoding="utf-8")
            model = review_model(settings, "first_round")
            return {"kind": "agent", "run_id": run["run_id"], "for": "prd-validation", "model": model,
                    "prompt_file": str(prompt_file),
                    "do": (f"Start one agent on the model `{model}` with exactly this prompt: \"Read {prompt_file} "
                           f"and do what it says.\" Do not score the PRD yourself. When the agent stops, whatever "
                           f"it says, run: {command(root, 'readiness-done', '--plan', plan_rel)}")}
        kept = json.dumps({**plan["readiness"]["recorded"], "by": "recorded in the plan for a PRD that is unchanged"})
        set_fact(db, run["run_id"], "readiness", kept)
    readiness = json.loads(kept)
    if readiness["verdict"] not in READY:
        return {"kind": "blocked", "run_id": run["run_id"],
                "reason": f"PRD validation: {readiness['verdict']}; gaps: {'; '.join(readiness.get('gaps') or [])}"}
    return None


def finish_readiness(root, plan_path):
    """Reads the readiness an agent scored, as the object `readiness-done` prints."""
    plan_rel = plan_path.relative_to(root).as_posix()
    db = open_db(root)
    run = current_run(db, plan_rel)
    if run is None:
        return {"ok": False, "reason": f"no run of {plan_rel} has started; run `next` first"}
    onward = f"Run: {command(root, 'next', '--plan', plan_rel)}"
    if fact(db, run["run_id"], "readiness") is not None:
        return {"ok": True, "already": "read", "do": onward}
    readiness, problem = run_last_stages.read_readiness(review_dir(root, run["run_id"]) / "prd-validation.result.json")
    if problem:
        return {"ok": False, "reason": problem,
                "do": "Start the agent again with the same prompt, then run this command again."}
    set_fact(db, run["run_id"], "readiness", json.dumps(readiness))
    return {"ok": True, "verdict": readiness["verdict"], "do": onward}


def code_files(db, root, run):
    """The code files the run changed that still exist, and the Documentation Standard of each."""
    changed = json.loads(fact(db, run["run_id"], "changes"))
    ignored = tuple(f"{folder}/" for folder in run_review.installed_skill_prefixes(root))
    code = [entry["path"] for entry in changed["kinds"]
            if entry["kind"] == "code" and not entry["path"].startswith(ignored) and (root / entry["path"]).is_file()]
    return code, {entry["path"]: entry["standard"] for entry in changed["standards"] if entry["path"] in code}


def doc_pass_step(root, plan_rel, run):
    """The step that sends the Documentation pass's agent; the same one again for a session that lost it."""
    prompt_file = state_dir(root) / "steps" / f"{run['run_id']}-doc-pass.prompt.md"
    return {"kind": "agent", "run_id": run["run_id"], "for": DOC_CHECK, "prompt_file": str(prompt_file),
            # The Workflow script names no model for this agent either: it edits comments across the whole change.
            "model": "the session's own",
            "do": (f"Start one agent, on your own model, with exactly this prompt: \"Read {prompt_file} and do "
                   f"what it says.\" Do not edit files yourself. When the agent stops, whatever it says, run: "
                   f"{command(root, 'doc-pass-done', '--plan', plan_rel)}")}


def repo_checks(root, plan_path, **asked):
    """Runs verify.py on the repository's lint, build and test commands, with what else is asked for."""
    settings = repo_settings(root)
    if asked.get("documentation_only"):
        plan = verify.parse_plan(plan_path, milestone_every=sys.maxsize)
        asked["documentation_protected"] = (plan["prd"]["source"], plan_path.relative_to(root).as_posix())
    return verify.verify(argparse.Namespace(**{
        "plan": str(plan_path), "tasks": None, "all_tasks": False, "root": str(root), "timeout": 900,
        "lint": settings.get("lint") or None, "build": settings.get("build") or None,
        "test": settings.get("test") or None, **asked}))


def finish_doc_pass(root, plan_path):
    """Checks the commit the Documentation pass made, as the object `doc-pass-done` prints.

    Lint and the build run on it, and the tests only when the script cannot
    prove that the commit changed comments or ordinary docs alone. A commit that fails stops
    the run: no Fixer is sent after an agent that was told to change no
    code and did.
    """
    plan_rel = plan_path.relative_to(root).as_posix()
    db = open_db(root)
    run = current_run(db, plan_rel)
    asked = fact(db, run["run_id"], "doc_pass") if run else None
    onward = f"Run: {command(root, 'next', '--plan', plan_rel)}"
    if asked is None or not asked.startswith("asked:"):
        return {"ok": bool(asked) and not asked.startswith("failed"), "already": asked, "do": onward}
    if git(root, "status", "--porcelain", "--untracked-files=no"):
        return {"ok": False, "reason": "tracked files have uncommitted changes; the checks would not name a commit",
                "do": "Commit or discard them, then run this command again."}
    before, head = asked.split(":", 1)[1], git(root, "rev-parse", "HEAD")
    if head == before:
        set_fact(db, run["run_id"], "doc_pass", "done")
        return {"ok": True, "commit": None, "do": onward}
    evidence = repo_checks(root, plan_path, comments_only_since=before, documentation_only=True)
    evidence_file(root, run["run_id"], "doc-pass").write_text(json.dumps(evidence), encoding="utf-8")
    failed = [f"{check['kind']}: {check['command']}" for check in evidence["checks"] if check["status"] == "failed"]
    if not evidence["passed"]:
        set_fact(db, run["run_id"], "doc_pass", "failed: after the Documentation pass edits, at "
                 f"{evidence['commit']}: {evidence.get('error') or '; '.join(failed)}")
        return {"ok": False, "commit": evidence["commit"], "failed": failed, "do": onward}
    set_fact(db, run["run_id"], "doc_pass", "done: committed")
    return {"ok": True, "commit": evidence["commit"], "checks": len(evidence["checks"]), "do": onward}


def final_checks_step(db, root, plan_rel, run):
    """The step that runs the whole plan's checks once more, or None when the last full run stands.

    Code changes run every check again. A proved documentation/comment-only
    change carries forward the clean Checkpoint's checks and runs lint and build at
    the candidate, with the original commit named on each carried record.
    """
    reasons = [reason for reason, applies in (
        ("the Documentation pass changed files", fact(db, run["run_id"], "doc_pass") == "done: committed"),
        ("a fix changed files", bool(kept_fixes(db, run))),
        # The freeze judges the gates without the parked tasks' checks, on the last evidence. The run of the
        # checks that leaves them out as the plan stands at the end is this one.
        ("the run parked a task", bool(parked_rows(db, run["run_id"])))) if applies]
    if fact(db, run["run_id"], "final") is not None or not reasons:
        return None
    return {"kind": "final-checks", "run_id": run["run_id"], "because": reasons,
            "do": (f"Because {' and '.join(reasons)}, run the whole plan's checks on the last commit with: "
                   f"{command(root, 'final-checks', '--plan', plan_rel)} . It can take ten minutes or more: run "
                   f"it in the background and wait for it, and do not stop it. Whatever it prints, send no fix "
                   f"agent: the result goes in the receipt as it is. Then run `next` again.")}


def final_check_evidence(db, root, plan_path, run, without):
    """Carry forward a complete Checkpoint only across proved documentation/comment changes.

    The proof covers the entire range since that Checkpoint, including any
    intervening fix. Dirty or incomplete evidence and an unprovable diff
    fall back to all checks. Reused records retain their source commit and
    duration separately, so they do not claim another test execution.
    """
    rounds = checkpoint_rounds(db, run["run_id"])
    previous = evidence_file(root, run["run_id"], f"checkpoint-{len(rounds)}")
    if rounds and previous.exists():
        checkpoint = json.loads(previous.read_text(encoding="utf-8"))
        settings = repo_settings(root)
        plan = verify.parse_plan(plan_path, milestone_every=sys.maxsize)
        required = verify.required_checks(plan, settings, verify.without_ids(plan, without))
        if (checkpoint["passed"] and not checkpoint["dirty"]
                and not git(root, "status", "--porcelain", "--untracked-files=no")
                and not verify.judge_gates(required, [checkpoint])["failures"]
                and not verify.code_change(root, checkpoint["commit"], documentation=True,
                                           protected=(plan["prd"]["source"], plan_path.relative_to(root).as_posix()))):
            evidence = repo_checks(root, plan_path, comments_only_since=checkpoint["commit"], documentation_only=True)
            # Carry forward only on a clean, passing verification whose proof still names the checked HEAD.
            if evidence["passed"] and not evidence["dirty"] and any(
                    check["kind"] == "comments-only" and check["status"] == "passed" for check in evidence["checks"]):
                ran = {tuple(check.get(key) for key in verify.IDENTITY) for check in evidence["checks"]}
                evidence["checks"] += [
                    {**check, "verified_at": checkpoint["commit"],
                     "source_duration_ms": check.get("duration_ms", 0), "duration_ms": 0}
                    for check in checkpoint["checks"]
                    if tuple(check.get(key) for key in verify.IDENTITY) not in ran]
            return evidence
    return repo_checks(root, plan_path, all_tasks=True, without=without)


def run_final_checks(root, plan_path):
    """Runs the last full run of the checks, as the object `final-checks` prints. Its result is recorded whatever it is."""
    plan_rel = plan_path.relative_to(root).as_posix()
    db = open_db(root)
    run = current_run(db, plan_rel)
    if run is None:
        return {"ok": False, "reason": f"no run of {plan_rel} has started; run `next` first"}
    onward = f"Run: {command(root, 'next', '--plan', plan_rel)}"
    if reason := fact(db, run["run_id"], "fix_block"):
        return {"ok": False, "kind": "blocked", "reason": reason, "do": reason}
    if fact(db, run["run_id"], "final") is not None:
        return {"ok": fact(db, run["run_id"], "final") == "passed", "already": "run", "do": onward}
    failed = lambda evidence: [f"{check['kind']}: {check['command']}" for check in evidence["checks"]  # noqa: E731
                               if check["status"] == "failed"]
    without = without_parked(db, run["run_id"])
    evidence = final_check_evidence(db, root, plan_path, run, without)
    undone = []
    if not evidence["passed"] and kept_fixes(db, run):
        # Each fix passed its own proof, so one of them broke something else, and nothing says which. A review's
        # finding must not cost the run its checks: all of them are removed and the faults go to the engineer.
        # The checks run again here, in the same command, so the receipt's last evidence is of the commit it ends on.
        undone = [row["fault"] for row in kept_fixes(db, run)]
        try:
            run_fix.undo(root, [(fix_snapshot(db, row), row["head"], fact(db, row["run"], f"fix_tip:{row['id']}"))
                                for row in kept_fixes(db, run)])
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            return reconciliation(db, run, error)
        db.execute("UPDATE fix SET state = 'undone', note = ? WHERE run = ? AND state = 'proved'",
                   ("the whole plan's checks failed, so every fix was removed", run["run_id"]))
        db.commit()
        evidence = repo_checks(root, plan_path, all_tasks=True, without=without)
    evidence_file(root, run["run_id"], "final").write_text(json.dumps(evidence), encoding="utf-8")
    set_fact(db, run["run_id"], "final", "passed" if evidence["passed"] else "failed")
    return {"ok": evidence["passed"], "commit": evidence["commit"], "checks": len(evidence["checks"]),
            "failed": failed(evidence), **({"fixes_removed": undone} if undone else {}), "do": onward}


def last_stages(db, root, plan, plan_path, plan_rel, run, settings):
    """The next step of the Documentation pass, Plan alignment and PRD acceptance; None when all are started.

    The last full run of the checks is not here: it follows the judging and
    the fixes, which come after these (`next_step`).
    """
    asked = fact(db, run["run_id"], "doc_pass")
    if asked is None:
        set_fact(db, run["run_id"], "changes", json.dumps(run_last_stages.changes(root, run["base"])))
        code, standards = code_files(db, root, run)
        if code:
            prompt_file = state_dir(root) / "steps" / f"{run['run_id']}-doc-pass.prompt.md"
            prompt_file.write_text(run_last_stages.doc_pass_prompt(
                code, standards, standards_dir(), git(root, "branch", "--show-current"), plan_rel, plan, run["base"]),
                encoding="utf-8")
        asked = f"asked:{git(root, 'rev-parse', 'HEAD')}" if code else "skipped"
        set_fact(db, run["run_id"], "doc_pass", asked)
    if asked.startswith("asked:"):
        return doc_pass_step(root, plan_rel, run)
    if asked.startswith("failed"):
        return {"kind": "blocked", "run_id": run["run_id"], "reason": asked.split(": ", 1)[1]}
    if fact(db, run["run_id"], "last_reviews") is None:
        # The three read the same commit and edit nothing, so they start together; `next` names one at a time.
        model = review_model(settings, "recheck")
        code, standards = code_files(db, root, run)
        progress = progress_of(db, root, plan, run)
        if asked != "skipped":
            start_reviewer(db, root, plan_rel, run, DOC_CHECK, model, lambda commit_range, result_file:
                           run_last_stages.recheck_prompt(code, standards, standards_dir(), plan_rel, run["base"],
                                                          result_file), True)
        outside = json.loads(fact(db, run["run_id"], OUTSIDE) or "[]")
        start_reviewer(db, root, plan_rel, run, ALIGNMENT, model, lambda commit_range, result_file:
                       run_last_stages.alignment_prompt(plan_rel, commit_range, result_file, progress,
                                                        outside_commits=outside), False)
        start_reviewer(db, root, plan_rel, run, ACCEPTANCE, model, lambda commit_range, result_file:
                       run_last_stages.acceptance_prompt(plan["prd"]["source"], git(root, "branch", "--show-current"),
                                                         result_file, plan_rel, progress), False)
        set_fact(db, run["run_id"], "last_reviews", "started")
        return review_step(db, root, plan_rel, run)
    return None


def start_judges(db, root, plan_rel, run, kind, prepare):
    """Prepares one pass of the judging as a review, so that `review_step` names its judges.

    @param prepare - given the pass's folder, writes its prompts and its manifest there
    """
    commit_range = f"{run['base']}..{git(root, 'rev-parse', 'HEAD')}"
    review_id = db.execute("INSERT INTO review (plan, run, range, tasks, out, state) VALUES (?, ?, ?, ?, '', 'ready')",
                           (plan_rel, run["run_id"], commit_range, kind)).lastrowid
    out = review_dir(root, run["run_id"]) / str(review_id)
    prepare(out)
    db.execute("UPDATE review SET out = ? WHERE id = ?", (str(out), review_id))
    db.commit()


def judging_step(db, root, plan, plan_rel, run, settings):
    """The next step of the judging of the run's findings; None when it is over, or the run has no finding.

    It comes after the last review, when the receipt holds every finding
    the run will have, and before the fixes it leads to and the last run of
    the checks, which has to see those fixes. The judges read the code and
    run nothing.

    The fact `judging` says how far it is: unset, `first` while the first
    pass is out, `second` while the second is, then `done`. `next` waits for
    a pass that is out before it comes here again.
    """
    run_id = run["run_id"]
    state = fact(db, run_id, "judging")
    if state == "done":
        return None
    model, source_prd = review_model(settings, "judge"), plan["prd"]["source"]
    if state is None:
        findings = json.loads((receipts_dir(root) / run_id / "receipt.json").read_text(encoding="utf-8"))["findings"]
        if not findings:
            set_fact(db, run_id, "judging", "done")
            return None
        start_judges(db, root, plan_rel, run, JUDGING,
                     lambda out: run_judging.prepare(out, findings, source_prd, model, root, plan_rel))
        set_fact(db, run_id, "judging", "first")
        return review_step(db, root, plan_rel, run)
    if state == "first":
        first = Path(db.execute("SELECT out FROM review WHERE run = ? AND tasks = ?",
                                (run_id, JUDGING)).fetchone()["out"])
        usable = [judge for judge in json.loads((first / run_judging.JUDGED).read_text(encoding="utf-8"))["judges"]
                  if judge["status"] == "ok"]
        # One judge saw every finding it judged, so there is no repeat across batches for a second to find.
        if len(usable) > 1:
            start_judges(db, root, plan_rel, run, SECOND_PASS,
                         lambda out: run_judging.prepare_second(out, first, source_prd, model))
            set_fact(db, run_id, "judging", "second")
            return review_step(db, root, plan_rel, run)
    judge_faults(db, root, run, settings)
    set_fact(db, run_id, "judging", "done")
    return None


def faults_file(root, run):
    """Where the run keeps its judged faults until it ends: beside the reviewers' reports, in no commit.

    The last run of the checks comes after the judging, and the receipt's
    candidate is the commit those checks ran on. A record committed in
    between would be that candidate, in place of the last commit that
    changed the code. So the list is committed with the run's other records,
    when the run ends (`record_faults`).
    """
    return review_dir(root, run["run_id"]) / "faults.json"


def auto_fix_severity(settings):
    """Return the repo's `auto_fix_severity` threshold (`high` or `all`, default `all`)."""
    return "high" if str(settings.get("auto_fix_severity", "")).strip().lower() == "high" else "all"


def judge_faults(db, root, run, settings):
    """Makes the faults of the judged findings and marks the receipt with them, once.

    The receipt is marked before the list is written, and a finding is
    marked once, so a command that died half way is finished by the next.
    A mark the receipt refuses costs that finding its mark, which is named:
    the finding then waits for the engineer, as an unjudged one does.
    """
    path = faults_file(root, run)
    if path.exists():
        return
    passes = {row["tasks"]: Path(row["out"]) for row in db.execute(
        "SELECT * FROM review WHERE run = ? AND tasks IN (?, ?)", (run["run_id"], *JUDGES))}
    decided = run_judging.decide(passes[JUDGING], passes.get(SECOND_PASS))
    not_marked = []
    with receipt_lock(root):
        receipt = run_step_receipt.Receipt(receipts_dir(root), run["run_id"])
        for fid, mark in run_judging.marks(decided, switch(settings, "auto_defer") != "off",
                                           switch(settings, "auto_fix") != "off",
                                           fix_severity=auto_fix_severity(settings)).items():
            try:
                receipt.judge(fid, mark)
            except run_step_receipt.Refused as refused:
                not_marked.append(f"{fid}: {refused}")
    path.write_text(json.dumps({"run": run["run_id"], **decided, "not_marked": not_marked}, indent=1) + "\n",
                    encoding="utf-8")


def record_faults(db, root, run):
    """Commits the run's judged faults under its id, once; returns the summary `finished` carries.

    None when the run had no finding to judge.
    """
    kept = faults_file(root, run)
    if not kept.is_file():
        return None
    rel = f"docs/runs/{run['run_id']}/faults.json"
    path = root / rel
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(kept, path)
        subprocess.run(["git", "add", "--", rel], cwd=root, capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", f"chore(run): record the judged faults of {run['run_id']}",
                        "--", rel], cwd=root, capture_output=True)
    decided = json.loads(path.read_text(encoding="utf-8"))
    return {"file": rel, "findings": decided["findings"], "faults": len(decided["faults"]),
            "outcomes": decided["outcomes"], "not_judged": decided["not_judged"],
            **({"not_marked": decided["not_marked"]} if decided.get("not_marked") else {})}


def kept_fixes(db, run):
    """The run's fixes that passed their proof and are in the branch."""
    return db.execute("SELECT * FROM fix WHERE run = ? AND state = 'proved' ORDER BY id", (run["run_id"],)).fetchall()


def fix_files(root, run, fix_id):
    """Where a Fixer writes its result and, for a mutation_proof, its patch: beside the reviewers' reports.

    That folder is in the work tree, where an agent may write, and is ignored
    by this clone, so neither file can be committed with the fix.
    """
    folder = review_dir(root, run["run_id"]) / "fixes"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{fix_id}.result.json", folder / f"{fix_id}.break.patch"


def fix_scopes(root, plan_rel, fault):
    """A review Fixer inherits the scope of the Task owning the cited file."""
    return [scope for task in parse_plan(root / plan_rel)["tasks"]
            if any(scope_check.owns(entry, fault["file"] or "") for entry in task["write_scope"])
            for scope in task["write_scope"]]


def reconciliation(db, run, error):
    reason = (f"Reconciliation required. Automatic rollback stopped ({error}). "
              "Preserve local work, inspect the branch and Fixer commits, then reconcile them before restart.")
    set_fact(db, run["run_id"], "fix_block", reason)
    return {"ok": False, "kind": "blocked", "run_id": run["run_id"], "reason": reason, "do": reason}


def fix_snapshot(db, row):
    return json.loads(fact(db, row["run"], f"fix_scope:{row['id']}") or "{}")


def prove_fix(db, root, run, row, settings):
    """Holds an open fix to its proof and closes it as proved, or removes it; returns (proved, note)."""
    faults = json.loads(faults_file(root, run).read_text(encoding="utf-8"))["faults"]
    fault = next(fault for fault in faults if fault.get("lead") == row["fault"])
    try:
        snapshot = fix_snapshot(db, row)
        tip = run_fix.checked(root, "rev-parse", "HEAD")
        run_fix.verify_snapshot(root, snapshot, row["head"], tip)
        proved, note = run_fix.prove(root, row["head"], fault, *fix_files(root, run, row["id"]),
                                     settings.get("lint") or None)
        if not proved:
            run_fix.undo(root, [(snapshot, row["head"], tip)])
        else:
            run_fix.verify_snapshot(root, snapshot, row["head"], tip)
            set_fact(db, run["run_id"], f"fix_tip:{row['id']}", tip)
    except run_fix.FixScopeError as scope_err:
        # Branch, tracked tree, untracked files, and linear non-merge history were already verified clean above:
        # roll back only this single out-of-scope Fixer attempt and continue the run instead of blocking.
        try:
            if tip != row["head"]:
                run_fix.checked(root, "reset", "--keep", row["head"])
        except (OSError, ValueError, subprocess.SubprocessError) as reset_err:
            return False, reconciliation(db, run, reset_err)["reason"]
        proved, note = False, str(scope_err)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return False, reconciliation(db, run, error)["reason"]
    db.execute("UPDATE fix SET state = ?, note = ?, ended = ? WHERE id = ?",
               ("proved" if proved else "undone", note, now(), row["id"]))
    db.commit()
    return proved, note


def fixing_step(db, root, plan_rel, run, settings):
    """The step that sends a Fixer for the next fix candidate; None when none is left, or the repo wants none.

    One fault at a time, each by an agent of its own: two agents in one tree
    undo each other, and the proof takes the fix out of that tree and puts
    it back. A fault gets one attempt. A fix that was committed before its
    session was lost is proved here and not made again.
    """
    path = faults_file(root, run)
    if switch(settings, "auto_fix") == "off" or not path.is_file():
        return None
    rows = {row["fault"]: row for row in db.execute("SELECT * FROM fix WHERE run = ?", (run["run_id"],))}
    severity_gate = auto_fix_severity(settings)
    for fault in json.loads(path.read_text(encoding="utf-8"))["faults"]:
        if not run_judging.fix_eligible(fault, severity_gate):
            continue
        row = rows.get(fault["lead"])
        if row and row["state"] != "open":
            continue
        head = git(root, "rev-parse", "HEAD")
        try:
            branch = run_step_receipt.Receipt(receipts_dir(root), run["run_id"]).read()["launch"]["branch"]
            run_fix.clean_branch(root, branch)
            if row:
                snapshot = fix_snapshot(db, row)
                if head == row["head"]:
                    run_fix.verify_snapshot(root, snapshot, row["head"], head)
            else:
                snapshot = scope_check.snapshot(root, fix_scopes(root, plan_rel, fault), untracked(root))
                snapshot.update(head=head, branch=branch, clean=True)
        except (OSError, ValueError, KeyError) as error:
            return reconciliation(db, run, error)
        if row and head != row["head"]:
            prove_fix(db, root, run, row, settings)
            if reason := fact(db, run["run_id"], "fix_block"):
                return {"kind": "blocked", "run_id": run["run_id"], "reason": reason, "do": reason}
            continue
        if row is None:
            fix_id = db.execute("INSERT INTO fix (plan, run, fault, head, state, started) VALUES (?, ?, ?, ?, 'open', ?)",
                                (plan_rel, run["run_id"], fault["lead"], head, now())).lastrowid
            set_fact(db, run["run_id"], f"fix_scope:{fix_id}", json.dumps(snapshot))
        else:
            fix_id = row["id"]
        result_file, patch_file = fix_files(root, run, fix_id)
        prompt_file = result_file.with_name(f"{fix_id}.prompt.md")
        scopes = snapshot["paths"]
        scope_note = (", ".join(scopes) + " (plus sibling test files in those directories)"
                      if scopes else "none. Report that this fix has no owning Task")
        prompt_file.write_text(f"Write scope: {scope_note}. {TEST_GUIDANCE}\n" + run_fix.prompt(
            fault, branch=git(root, "branch", "--show-current"), head=head, plan_rel=plan_rel, base=run["base"],
            result_file=result_file, patch_file=patch_file, lint=settings.get("lint") or None,
            rules=code_rules(switch(settings, "code_rules") != "off", switch(settings, "copy_plumbing") == "on", True),
            co_tenancy=CO_TENANCY.format(ask="say so in your reply")), encoding="utf-8")
        model = review_model(settings, "fix")
        return {"kind": "agent", "run_id": run["run_id"], "for": f"fix of {fault['lead']}", "fix": fix_id,
                "fault": fault["ids"], "model": model, "prompt_file": str(prompt_file),
                "result_file": str(result_file), "patch_file": str(patch_file),
                "do": (f"Start one agent on the model `{model}` with exactly this prompt: \"Read {prompt_file} and "
                       f"do what it says.\" Do not fix anything yourself. When the agent stops, whatever it says, "
                       f"run: {command(root, 'fix-done', '--fix', fix_id)} . It proves the fix and removes one "
                       f"that is not proved. Then run: {command(root, 'next', '--plan', plan_rel)}")}
    return None


def finish_fix(root, fix_id):
    """Proves a fix after its agent has stopped, as the object `fix-done` prints."""
    db = open_db(root)
    row = db.execute("SELECT * FROM fix WHERE id = ?", (fix_id,)).fetchone()
    if row is None:
        return {"ok": False, "reason": f"there is no fix {fix_id}"}
    onward = f"Run: {command(root, 'next', '--plan', row['plan'])}"
    what = f"fix of {row['fault']}"
    if row["state"] != "open":
        return {"ok": row["state"] == "proved", "fix": fix_id, "for": what, "already": row["state"], "do": onward}
    if reason := fact(db, row["run"], "fix_block"):
        return {"ok": False, "kind": "blocked", "reason": reason, "do": reason}
    proved, note = prove_fix(db, root, run_by_id(db, row["run"]), row, repo_settings(root))
    if reason := fact(db, row["run"], "fix_block"):
        return {"ok": False, "kind": "blocked", "reason": reason, "do": reason}
    return {"ok": proved, "fix": fix_id, "for": what, "note": note, "do": onward}


def record_fixes(db, root, run):
    """Tells the receipt how each fix ended and commits the list under the run's id, once; returns the summary `finished` carries.

    It runs when the last run of the checks is over and not when a fix is
    proved, because those checks can still remove a proved fix, and a
    finding's state in the receipt is not taken back.

    A run that made no fix writes the file too, with an empty list. The Run
    Report counts the fixes from this file, so that its numbers can be made
    again when the run database is gone, and a missing file has to mean
    "this run kept no such record", not "no fix".
    """
    rel = f"docs/runs/{run['run_id']}/fixes.json"
    path = root / rel
    if not path.exists():
        rows = db.execute("SELECT * FROM fix WHERE run = ? AND state != 'open' ORDER BY id", (run["run_id"],)).fetchall()
        if rows:
            with receipt_lock(root):
                receipt = run_step_receipt.Receipt(receipts_dir(root), run["run_id"])
                for row in rows:
                    if row["state"] == "proved":
                        receipt.fixed(row["fault"], row["note"])
                    else:
                        receipt.needs_decision(row["fault"], f"a fix was tried and removed: {row['note']}")
        # Written after the receipt is told, so a command that died between the two tells it again.
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"run": run["run_id"], "fixes": [
            {"fault": row["fault"], "state": row["state"], "note": row["note"]} for row in rows]}, indent=1) + "\n",
            encoding="utf-8")
    # Not only when the file was just written: a command that died between the write and the commit left the
    # file there, and the next one has to commit it. With nothing to commit, git does nothing.
    subprocess.run(["git", "add", "--", rel], cwd=root, capture_output=True)
    subprocess.run(["git", "commit", "-q", "-m", f"chore(run): record the fixes of {run['run_id']}", "--", rel],
                   cwd=root, capture_output=True)
    fixes = json.loads(path.read_text(encoding="utf-8"))["fixes"]
    return {"file": rel, "proved": [fix["fault"] for fix in fixes if fix["state"] == "proved"],
            "removed": [{"fault": fix["fault"], "why": fix["note"]} for fix in fixes if fix["state"] == "undone"]}


def prompt_for(root, plan, task, plan_rel, run, attempt, earlier, settings, asks_in, parked, answer):
    """The Implementer's task, the same as the Workflow script's but for how it replies.

    It is written to a file the agent reads, so the session never carries its text.
    `parked` is the tasks the run has set aside, which the Implementer must not write about as if they were built.
    `answer` is the `spec_ref` and `why` of the judge that found the answer to this task's report in the spec, or
    None. It is given on every attempt after that, a retry too: an Implementer that fails its check still needs it.
    """
    import context_graph
    return implementer_prompt(
        task, plan_path=plan_rel, branch=git(root, "branch", "--show-current"),
        graph_context=context_graph.prompt(root, task["write_scope"], [task["id"]], plan["metadata"]["slug"]),
        closed_decisions=plan["closed_decisions"], case_rows=plan.get("test_cases", []),
        lint=settings.get("lint") or None, plan_sha=plan["plan_sha"], base_sha=run["base"],
        doc_standard=Path(__file__).resolve().parent / "doc_standard.py", standards_dir=standards_dir(),
        # `code_rules` is on unless the repo turns it off; `copy_plumbing` is off unless it turns it on.
        code_rules_on=switch(settings, "code_rules") != "off", copy_plumbing_on=switch(settings, "copy_plumbing") == "on",
        attempt=attempt, prior_failure=earlier or "", steps=True, question_file=asks_in, parked=parked, answer=answer) + "\n"


def run_records(db, root, plan_rel, run):
    """What each kind of the run's records holds, by the name a step carries it under; each is read when called."""
    return {"milestone_reviews": lambda: record_reviews(db, root, plan_rel, run),
            "checkpoint": lambda: record_checkpoint(db, root, plan_rel, run),
            "domain_review": lambda: record_domain_review(db, root, plan_rel, run),
            "faults": lambda: record_faults(db, root, run),
            "fixes": lambda: record_fixes(db, root, run)}


def frozen_as(root, run_id):
    """The terminal state of the run's receipt as committed at `HEAD`, or None when `HEAD` holds no such receipt."""
    committed = ledger.at_commit(root, "HEAD", f"docs/runs/{run_id}/receipt.json")
    try:
        return json.loads(committed).get("terminal_state") if committed is not None else None
    except (ValueError, AttributeError):
        return None


def end_of_run(db, root, plan, plan_path, plan_rel, run, settings):
    """The steps after the last Stage: the frozen receipt, the Issue Log, the Run Report's agent, then `finished`.

    A run that is over comes here on every `next`, without the ledger being
    read. `tasks_done` is therefore the frozen receipt's, which does not
    change when a built task's file is edited after the run.
    """
    summary = {name: record() for name, record in run_records(db, root, plan_rel, run).items()}
    receipt = record_receipt(db, root, plan_path, plan_rel, run, plan, settings, "Success",
                             lambda receipt: record_parked(receipt, db, run, plan, settings))
    if "error" in receipt:
        return {"kind": "blocked", "run_id": run["run_id"], "reason": receipt["error"], **summary}
    frozen = json.loads((root / receipt["file"]).read_text(encoding="utf-8"))
    tasks = frozen.get("tasks", [])
    if fact(db, run["run_id"], "issue_log") is None:
        set_fact(db, run["run_id"], "issue_log",
                 run_last_stages.sync_issue_log(root, run["run_id"], plan["plan_sha"]) if receipt["findings"]
                 else "nothing to record")
    if fact(db, run["run_id"], "report") is None:
        set_fact(db, run["run_id"], "report", "asked")
        prompt_file = state_dir(root) / "steps" / f"{run['run_id']}-report.prompt.md"
        prompt_file.write_text(run_last_stages.report_prompt(run["run_id"], tasks), encoding="utf-8")
        model = review_model(settings, "report")
        return {"kind": "agent", "run_id": run["run_id"], "for": "run-report", "model": model,
                "prompt_file": str(prompt_file),
                "do": (f"The receipt is frozen. Start one agent on the model `{model}` with exactly this "
                       f"prompt: \"Read {prompt_file} and do what it says.\" When it stops, whatever it "
                       f"says, run: {command(root, 'next', '--plan', plan_rel)}")}
    report = f"docs/runs/{run['run_id']}/report.html"
    # The frozen receipt says which faults the fix step mended, and `follow-on` reads the same receipt: the two agree.
    fixed = set(answered_by_fix(frozen))
    set_aside = [{**row, **({"answered_by": "fix"} if row["task"] in fixed else {})}
                 for row in parked_tasks(db, run["run_id"], plan)]
    questions = ""
    if set_aside:
        asking = [row for row in set_aside if "question" in row]
        to_answer = [row for row in asking if "answered_by" not in row]
        follow = command(root, "follow-on", "--plan", plan_rel)
        questions = "".join(
            (f"Task {row['task']} (\"{row['title']}\") was not built: a fault outside its write scope stopped "
             f"it. The run fixed the fault and proved the fix ({row['finding']}), so it needs no answer. ")
            if "answered_by" in row else
            f"Task {row['task']} (\"{row['title']}\") was not built. Its Implementer asks: {row['question']} "
            for row in asking)
        # The session is told where the new run starts and not to start it: when a follow-on run begins is the
        # engineer's call, as it is after an answer.
        questions += (f"Put each question to the engineer before anything else. Once the engineer has answered "
                      f"by editing the PRD, the spec or the plan and committed the answer, build the parked "
                      f"tasks in a new run with: {follow} . " if to_answer else
                      f"No answer is needed: the parked tasks can be built in a new run with: {follow} . ")
    return {"kind": "finished", "run_id": run["run_id"], "run_dir": f"docs/runs/{run['run_id']}",
            "parked_tasks": set_aside,
            "timeline": record_timeline(db, root, plan_rel, run, time.time()),
            "tasks_done": sorted(task["id"] for task in tasks if task["status"] == "done"),
            "base": run["base"], **summary,
            "numbers": run_report.numbers(root / "docs" / "runs" / run["run_id"]), "receipt": receipt,
            "issue_log": fact(db, run["run_id"], "issue_log"),
            **({"report": report} if (root / report).is_file() else {}),
            "do": (questions + "The run is over and its receipt is frozen. Do not launch the Workflow. Report the "
                   "receipt's facts and take the engineer's decisions on its findings as /execute-plan "
                   "describes under \"Interpreting the result\". When `faults` is there, report its counts "
                   "and put each `ask the owner` question in its file to the engineer; fix nothing.")}


def apply_until(db, run_id, plan, until=None):
    """Defer tasks after `--until N` as parked rows so partial runs still complete review and freeze cleanly."""
    if until is not None:
        if until < 1:
            raise ValueError("--until must be a positive task id")
        set_fact(db, run_id, "until_task", str(until))
    stored = fact(db, run_id, "until_task")
    if stored is None:
        return
    limit = int(stored)
    existing = {row["task"] for row in parked_rows(db, run_id)}
    deferred = [task["id"] for task in plan["tasks"] if task["id"] > limit and task["id"] not in existing]
    if not deferred:
        return
    question = f"Deferred past --until {limit}; resume with follow-on when ready."
    looked = json.dumps([f"run.py --until {limit}"])
    stamp = now()
    for task_id in deferred:
        db.execute(
            "INSERT OR IGNORE INTO parked (run, task, question, looked, waits_on, attempts, at) "
            "VALUES (?, ?, ?, ?, NULL, 0, ?)",
            (run_id, task_id, question, looked, stamp),
        )
    db.commit()


def next_step(root, plan_path, until=None):
    """The next step of the run, as the object `next` prints.

    It carries `asked`, a task's id, when this command took up that task's
    report, so that the run's log counts the report once.
    The step that starts a run carries `settings_not_read` when the repository
    sets a setting only a Workflow run reads.
    """
    noted = {}
    return {**choose_step(root, plan_path, noted, until=until), **noted}


def choose_step(root, plan_path, noted, until=None):
    """The next step of the run. `noted` is given what this command did on the way that the step does not say."""
    plan = parse_plan(plan_path)
    if plan["errors"]:
        return {"kind": "blocked", "reason": f"the plan does not validate: {plan['errors'][0]}"}
    plan_rel = plan_path.relative_to(root).as_posix()
    settings = repo_settings(root)
    branch = git(root, "branch", "--show-current")
    if not branch or branch == settings.get("default_branch"):
        # Every task is a commit, and the run's commits are reviewed and merged as one branch.
        return {"kind": "blocked", "reason": f"the run needs a branch of its own, not {branch or 'a detached HEAD'}"}
    db = open_db(root)
    if switch(settings, "adversarial_review") == "on" and not listed(settings, "allowed_vendors"):
        # The run itself goes on without the review (`stage_result`). But the receipt's checker refuses `on`
        # with no vendor list, and it is better refused here than at the freeze, after every task is built.
        return {"kind": "blocked", "reason": "`adversarial_review: on` needs the vendors that may be sent code: "
                                             "add `allowed_vendors: [<vendor>]` to CLAUDE.md, or set "
                                             "`adversarial_review: off`"}
    if current_run(db, plan_rel) is None and settings_not_read(settings):
        # Said once, with the step that starts the run: the engineer set these, and nothing else on this path
        # would tell them that the run does not apply them.
        noted["settings_not_read"] = settings_not_read(settings)
    run = the_run(db, plan_rel, plan, root)
    if run["finished"] and frozen_as(root, run["run_id"]) == "Success":
        # Before the ledger is read or a task chosen: an answer that edits a built task's file takes that task
        # out of the ledger's done ones, and an Implementer must never start inside a run whose receipt is frozen.
        return end_of_run(db, root, plan, plan_path, plan_rel, run, settings)
    apply_until(db, run["run_id"], plan, until=until)
    if reason := fact(db, run["run_id"], "fix_block"):
        return {"kind": "blocked", "run_id": run["run_id"], "reason": reason, "do": reason}
    stopped = fact(db, run["run_id"], "contract_lint_block")
    if stopped:
        return lint_block(root, plan_rel, run["run_id"], stopped)
    # Unjudged Findings go to the Lead Engineer. A required Reviewer cannot be replaced this way.
    missing = db.execute("SELECT tasks, state FROM review WHERE run = ? "
                         "AND (state = 'incomplete' OR state LIKE 'failed: %') "
                         "AND tasks NOT IN (?, ?) ORDER BY id LIMIT 1", (run["run_id"], *JUDGES)).fetchone()
    if missing:
        detail = "after retry" if missing["state"] == "incomplete" else missing["state"]
        return {"kind": "blocked", "run_id": run["run_id"],
                "reason": f"Required review incomplete {detail}: {missing['tasks']}",
                "do": f"Resolve the missing reports and restart with {command(root, 'restart', '--plan', plan_rel)}"}
    not_ready = readiness_step(db, root, plan, plan_rel, run, settings)
    if not_ready:
        return not_ready
    open_step = db.execute("SELECT * FROM step WHERE run = ? AND state = 'open'", (run["run_id"],)).fetchone()
    continued = False
    taken = take_up(db, root, plan, run, open_step) if open_step is not None else {"kind": "none"}
    if taken["kind"] == "refused":
        return {"kind": "blocked", "run_id": run["run_id"], "task": open_step["task"], "reason": taken["reason"]}
    if taken["kind"] == "reported" and "already" not in taken:
        noted["asked"] = open_step["task"]
    if taken["kind"] == "failed":
        # The step is closed and stays closed: a question file that cannot be read fails the attempt here as it
        # does in `done`, whatever the Implementer committed.
        open_step = None
    report = pending_report(db, run["run_id"])
    if report is not None:
        # Before the open step is looked at: its Implementer is not started again while its report waits.
        if report["verdict"] is None and report["tries"] < 2:
            return judge_step(db, root, plan, plan_rel, run, report, settings)
        # With two files failed and no verdict, a third judge would never be the last one: the park is finished
        # here, or refused, and a refusal has to say `blocked` for `restart` to take the run.
        acted = (act_on_report if report["verdict"] is not None else park_reported)(db, root, plan, run, report)
        if acted["kind"] == "refused":
            return {"kind": "blocked", "run_id": run["run_id"], "task": report["task"], "reason": acted["reason"]}
        if acted["kind"] != "given_again":
            # The step is parked or failed, and stays closed. A task given again keeps its open step, which is
            # handed out below as a lost session's is: the same attempt, since the Implementer did not fail.
            open_step = None
    if open_step is not None:
        # The session that started this step is gone. When the Implementer got as far as a commit on a
        # clean tree, the task may be finished: check it now, so a finished task is not built twice.
        moved = git(root, "rev-parse", "HEAD") != open_step["head"]
        clean = not git(root, "status", "--porcelain", "--untracked-files=no")
        closed = close_step(db, root, plan_path, open_step, run["run_id"]) if moved and clean else {}
        if closed.get("ok") or "write_scope" in closed.get("reason", ""):
            open_step = None
        else:
            # Not finished: the same step again, so a lost session does not use up an attempt.
            db.execute("UPDATE step SET state = 'open', ended = NULL, note = NULL WHERE id = ?", (open_step["id"],))
            db.commit()
            continued = True
    # Here too, and not only where a task is recorded or parked: a command that died between closing a step and
    # preparing the review, or a park this command made above, would otherwise leave a group without its review.
    start_reviews(db, root, plan_path, run)
    to_start = review_step(db, root, plan_rel, run)
    if to_start:
        return to_start
    waiting = waiting_reviews(db, root, plan_rel, run)
    done = ledger.standing(plan_path, root)
    done_ids = {line["id"] for line in done}
    parked = parked_rows(db, run["run_id"])
    parked_ids = {row["task"] for row in parked}
    todo = [task for task in plan["tasks"] if task["id"] not in done_ids and task["id"] not in parked_ids]
    if todo and open_step is None:
        lint = contract_lint_step(db, root, plan, plan_rel, run, settings)
        if lint:
            return lint
    if not todo and built_nothing(root, run, done, parked):
        asking = [row for row in parked if "question" in row]
        return {"kind": "blocked", "run_id": run["run_id"],
                "parked_tasks": parked_tasks(db, run["run_id"], plan),
                "reason": ("every task left is parked and the run built nothing, so there is no change to review. "
                           "Answer in the PRD, the spec or the plan: "
                           + "; ".join(f"task {row['task']} asks: {row['question']}" for row in asking))}
    if not todo and waiting:
        # Reviewers may share build output and the test database with the final checks.
        return {"kind": "wait", "run_id": run["run_id"], "reviews_running": waiting,
                "do": ("Every task is built. Wait for the review agents you started to stop, then run each "
                       "review's `when_its_agents_have_stopped` command, then `next` again. If this session did "
                       "not start them (it is a new session), run each of those commands now: it names the "
                       "reviewers to start again.")}
    if not todo:
        rounds = checkpoint_rounds(db, run["run_id"])
        if not rounds or (not rounds[-1]["passed"] and len(rounds) < CHECK_ROUNDS):
            # After a failed round the same command runs the next one; the Fixer's step came with its reply,
            # and a session that lost it is better served by a new round, which names the agent again.
            return {"kind": "checkpoint", "run_id": run["run_id"], "round": len(rounds) + 1,
                    "do": (f"Every task is built. Run the whole plan's checks with: "
                           f"{command(root, 'checkpoint', '--plan', plan_rel)} . It can take ten minutes or "
                           f"more: run it in the background and wait for it, and do not stop it. "
                           f"Then follow the `do` of what it prints.")}
        if rounds[-1]["passed"] and db.execute("SELECT 1 FROM review WHERE run = ? AND tasks = ?",
                                               (run["run_id"], FLOW_CHECK)).fetchone() is None:
            # Both read the change the checks passed, so both start now; `next` names one, then the other.
            start_flow_check(db, root, plan, plan_rel, run, settings)
            start_domain_review(db, root, plan_path, plan_rel, run)
            return review_step(db, root, plan_rel, run)
        records = run_records(db, root, plan_rel, run)
        if not rounds[-1]["passed"]:
            checkpoint = records["checkpoint"]()
            return {"kind": "blocked", "run_id": run["run_id"], "tasks_done": sorted(done_ids), "base": run["base"],
                    "reason": f"the Checkpoint still fails after {checkpoint['rounds']} rounds: see `still_failing`",
                    "checkpoint": checkpoint, "milestone_reviews": records["milestone_reviews"]()}
        later = (last_stages(db, root, plan, plan_path, plan_rel, run, settings)
                 or judging_step(db, root, plan, plan_rel, run, settings)
                 or fixing_step(db, root, plan_rel, run, settings)
                 or final_checks_step(db, root, plan_rel, run))
        if later:
            return later
        if run["finished"] is None:
            db.execute("UPDATE run SET finished = ? WHERE run_id = ?", (now(), run["run_id"]))
            db.commit()
        return end_of_run(db, root, plan, plan_path, plan_rel, run, settings)
    task = next((t for t in todo if set(t["depends_on"]) <= done_ids), None)
    if task is None:
        return {"kind": "blocked", "run_id": run["run_id"],
                "reason": f"no task left can start: {[t['id'] for t in todo]} wait on tasks that are not done"}
    # A new run counts its own attempts: the engineer started it because the cause of the old failures is put right.
    failed = db.execute(
        "SELECT * FROM step WHERE run = ? AND task = ? AND state = 'failed' AND id > "
        "(SELECT coalesce(max(id), 0) FROM step WHERE run = ? AND task = ? AND state = 'done') ORDER BY id",
        (run["run_id"], task["id"], run["run_id"], task["id"])).fetchall()
    if open_step is not None and open_step["task"] == task["id"]:
        step_id, attempt, head = open_step["id"], open_step["attempt"], open_step["head"]
    else:
        if len(failed) >= ATTEMPTS:
            return {"kind": "blocked", "run_id": run["run_id"], "task": task["id"],
                    "reason": f"task {task['id']} failed its check {ATTEMPTS} times. "
                              f"See step {failed[-1]['id']} in the local run database."}
        attempt, head = len(failed) + 1, git(root, "rev-parse", "HEAD")
        if attempt == 1:
            # What is untracked now is the engineer's. If the task is parked, only what came after is moved out.
            try:
                before = untracked(root)
            except ValueError as error:
                return {"kind": "blocked", "run_id": run["run_id"], "task": task["id"],
                        "reason": f"task {task['id']} cannot start: {error}"}
            set_fact(db, run["run_id"], f"untracked_before:{task['id']}", json.dumps(before))
            snapshot = scope_check.snapshot(root, task["write_scope"], before)
            set_fact(db, run["run_id"], f"scope:{task['id']}", json.dumps(snapshot))
        step_id = db.execute(
            "INSERT INTO step (plan, run, task, attempt, state, head, started) VALUES (?, ?, ?, ?, 'open', ?, ?)",
            (plan_rel, run["run_id"], task["id"], attempt, head, now())).lastrowid
        db.commit()
    # A step given again has the same attempt and the same head, so the same question file.
    asks_in = question_file(root, run["run_id"], task["id"], attempt, head)
    asks_in.parent.mkdir(parents=True, exist_ok=True)
    prompt_file = state_dir(root) / "steps" / f"{step_id}.prompt.md"
    given = given_again(db, run["run_id"], task["id"])
    answer = json.loads(given["verdict"]) if given is not None else None
    prompt_file.write_text(prompt_for(root, plan, task, plan_rel, run, attempt,
                                      failed[-1]["note"] if failed else None, settings, asks_in,
                                      parked_tasks(db, run["run_id"], plan),
                                      answer and {"spec_ref": answer["spec_ref"], "why": answer["why"]}),
                           encoding="utf-8")
    model = model_for(task, attempt, settings)
    return {"kind": "agent", "run_id": run["run_id"], "step": step_id, "task": task["id"], "title": task["title"],
            "attempt": attempt, "model": model, "continued": continued, "prompt_file": str(prompt_file),
            "question_file": str(asks_in),
            **({"reviews_running": waiting} if waiting else {}),
            # Each step says what to do with it, so a session whose context was summarized, or a new
            # one, needs nothing but this object to carry on.
            "do": (f"Start one agent on the model `{model}` with exactly this prompt: \"Read {prompt_file} and do what it says.\" "
                   f"Do not build the task yourself and do not edit files. When the agent stops, whatever "
                   f"it says, run: {command(root, 'done', '--step', step_id)} . Then run: "
                   f"{command(root, 'next', '--plan', plan_rel)} . Repeat until `kind` is `finished` or `blocked`.")}


def give_up(db, root, plan_path, plan_rel, run, plan, settings, reason):
    """Freezes a stopped run's receipt as Blocked and commits its records; returns the receipt's summary.

    Nothing the run did is dropped or changed. The receipt gains only what
    says how it ended: the task that used up its attempts, as a blocked
    task, and `Failed` on the Stage that stopped the run, which is the first
    Stage with no result, since a run records its Stages in order.
    """
    run_id = run["run_id"]
    for review in db.execute("SELECT * FROM review WHERE run = ? AND state = 'started'", (run_id,)).fetchall():
        # Its agents may have reported after the run stopped. Whatever reports are there are read now,
        # because nothing can be added to the receipt once it is frozen.
        collected = reader_of(review).collect(Path(review["out"]))
        db.execute("UPDATE review SET state = ? WHERE id = ?",
                   ("collected" if collected["ok"] else "incomplete", review["id"]))
        db.commit()

    def closing(receipt):
        record_parked(receipt, db, run, plan, settings)
        done_ids = {task["id"] for task in receipt.read().get("tasks", [])}
        spent = db.execute("SELECT task, COUNT(*) AS attempts, MAX(id) AS last FROM step WHERE run = ? AND "
                           "state = 'failed' GROUP BY task HAVING COUNT(*) >= ? ORDER BY task",
                           (run_id, ATTEMPTS)).fetchall()
        for spent_row in spent:
            if spent_row["task"] not in done_ids:
                task = next(task for task in plan["tasks"] if task["id"] == spent_row["task"])
                # The step note contains local diagnostics, including command output.
                receipt.task({"id": spent_row["task"], "status": "blocked", "attempts": spent_row["attempts"],
                              "failure": f"Check failed. See step {spent_row['last']} in the local run database.",
                              "model": model_for(task, spent_row["attempts"], settings)})
        stages = receipt.read()["stages"]
        if all(stage["result"] != "Failed" for stage in stages):
            recorded = {stage["name"] for stage in stages}
            stopped_at = next((name for name in STAGES if name not in recorded), None)
            if stopped_at:
                receipt.stage(stopped_at, "Failed", notes=reason)

    summary = record_receipt(db, root, plan_path, plan_rel, run, plan, settings, "Blocked", closing)
    if "error" in summary:
        return summary
    # The same files a finished run commits, so what the stopped run's reviews and checks found is in the branch.
    record_reviews(db, root, plan_rel, run)
    record_checkpoint(db, root, plan_rel, run)
    record_domain_review(db, root, plan_rel, run)
    if fact(db, run_id, "issue_log") is None:
        set_fact(db, run_id, "issue_log", run_last_stages.sync_issue_log(root, run_id, plan["plan_sha"])
                 if summary["findings"] else "nothing to record")
    record_timeline(db, root, plan_rel, run, time.time())
    return {**summary, "issue_log": fact(db, run_id, "issue_log")}


def made_since(root, commit):
    """The commits on the branch after `commit`, oldest first, each with its subject and the files it changed.

    Between a run stopping and `restart`, the run commits nothing: `next`
    only repeats `blocked`. So every commit found here was made by the
    session or the engineer, with no write scope, no check and no proof
    behind it. The new run's receipt lists them so that its record says so
    and the engineer reads them; without this the only trace of such an edit
    is a commit that looks like any other.
    """
    if not commit or not git(root, "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}"):
        return []
    return [{"commit": sha, "subject": git(root, "show", "-s", "--format=%s", sha) or "(no subject)",
             "files": [name for name in git(root, "show", "--name-only", "--format=", sha).splitlines() if name]}
            for sha in git(root, "rev-list", "--reverse", f"{commit}..HEAD").split()]


def restart(root, plan_path, until=None):
    """Gives up the plan's stopped run and starts a new one on the same branch, as the object `restart` prints.

    A run that is `blocked` gives the same answer for ever, and its state
    cannot be wound back: the attempts are spent and the rounds are run. So
    the work goes on as the pipeline's rule for a run that ended says: the
    stopped run is frozen as Blocked and kept, and a new run with a new id
    takes over. The new run has the first run's base commit, so its reviews
    read the earlier commits too. It skips the tasks in the ledger and
    counts its own attempts and rounds from nothing. It runs every Stage
    again but one: the Milestone review is taken over when the stopped run
    passed it and this run builds no task (`run_receipt.prior_passes` says which
    Stages a frozen run passed). The other reviews read the whole change,
    and that has changed, or the run would not have stopped.
    """
    plan_rel = plan_path.relative_to(root).as_posix()
    db = open_db(root)
    run = current_run(db, plan_rel)
    onward = f"Run: {command(root, 'next', '--plan', plan_rel)}"
    if run is None:
        return {"ok": False, "reason": f"no run of {plan_rel} has started; run `next` first", "do": onward}
    reason = fact(db, run["run_id"], STOPPED)
    if reason is None:
        if run["after"] and not run["finished"] and fact(db, run["run_id"], FOLLOWS) is None:
            # A follow-on run has `after` too, and it is no restarted run.
            # Asked twice: the new run is there already, and a second one would give up a run that has not stopped.
            return {"ok": True, "already": "restarted", "run_id": run["run_id"], "after": run["after"], "do": onward}
        return {"ok": False, "run_id": run["run_id"], "do": onward,
                "reason": (f"run {run['run_id']} is over: its receipt is frozen" if run["finished"] else
                           f"run {run['run_id']} has not stopped: only a run whose last `next` said `blocked` "
                           f"can be given up")}
    plan = parse_plan(plan_path)
    if plan["errors"]:
        return {"ok": False, "reason": f"the plan does not validate: {plan['errors'][0]}"}
    # Read before the stopped run's records are committed, which would count as commits made since.
    outside = made_since(root, fact(db, run["run_id"], STOPPED_AT))
    frozen = give_up(db, root, plan_path, plan_rel, run, plan, repo_settings(root), reason)
    if "error" in frozen:
        return {"ok": False, "run_id": run["run_id"], "reason": frozen["error"]}
    db.execute("UPDATE run SET finished = COALESCE(finished, ?) WHERE run_id = ?", (now(), run["run_id"]))
    db.commit()
    # A run started in place of a follow-on run is a follow-on run of the same first run.
    started = new_run(db, root, plan_rel, plan, run["base"], run["run_id"], fact(db, run["run_id"], FOLLOWS), outside)
    prior_until = fact(db, run["run_id"], "until_task")
    effective_until = until if until is not None else (int(prior_until) if prior_until is not None else None)
    if effective_until is not None:
        apply_until(db, started["run_id"], plan, until=effective_until)
    if fact(db, run["run_id"], "contract_lint_block"):
        prior_pass = int(fact(db, run["run_id"], "contract_lint_pass") or "1")
        set_fact(db, started["run_id"], "contract_lint_pass", str(prior_pass + 1))
        if prior_blockers := fact(db, run["run_id"], "contract_lint_blockers"):
            set_fact(db, started["run_id"], "contract_lint_prior_blockers", prior_blockers)
    try:
        taken = run_receipt.prior_passes(root / "docs" / "runs" / run["run_id"])
    except (run_receipt.Refused, OSError, ValueError, KeyError):
        # The branch no longer holds the commit the stopped run last checked, so none of its Stages stands.
        taken = None
    if taken:
        set_fact(db, started["run_id"], "prior_passes", json.dumps(taken))
    return {"ok": True, "run_id": started["run_id"], "after": run["run_id"], "base": started["base"],
            "frozen": frozen, "takes_over": [name for name in (taken or {}).get("stages", []) if name == "Milestone review"],
            **({"outside_commits": outside} if outside else {}),
            "do": onward}


def answered(root, plan, plan_rel, candidate):
    """Whether the PRD's folder or the plan folder differs between `candidate` and `HEAD`.

    The engineer answers an Implementer's question by editing the PRD, the spec
    or the plan. Three paths are left out, because the run itself commits to
    them after its candidate: its records under `docs/runs`, the Issue Log
    and the plan's ledger. With them in, a PRD kept in `docs/` would always
    look answered. A PRD at the repository root has the whole tree for its
    folder, where any commit would pass for an answer, so the root's `*.md`
    files stand in for it.

    A fault the run fixed is no answer by this test: the fix is committed
    before the candidate, and it is code, not the PRD or the plan.
    `follow_on` asks the receipt for those, with `answered_by_fix`.
    """
    folder = Path(str(plan["metadata"].get("source_prd") or "")).parent.as_posix()
    prd = ":(glob)*.md" if folder in (".", "") else folder
    return subprocess.run(
        ["git", "diff", "--quiet", candidate, "HEAD", "--", prd, plan_rel, ":(exclude)docs/runs",
         ":(exclude)docs/issues", f":(exclude){plan_rel}/{ledger.LEDGER_FILE}"], cwd=root,
        capture_output=True).returncode != 0


def follow_on(root, plan_path):
    """Starts the run that builds a finished run's parked tasks, as the object `follow-on` prints.

    The new run's base is `HEAD`, so its reviews, its Documentation pass and
    its judging read what it builds, not what the first run built and the
    engineer has decided on. It skips the tasks that stand in the ledger,
    which are the first run's, and its gates are judged on the whole plan's
    checks. Its `parked` table starts empty: a task that asks again is
    parked again, in this run. Nothing is written to the first run's folder.
    Asked twice it starts one run.

    It needs one answer for the whole run, not one for each parked task:
    an edit to the PRD folder or the plan, or one parked task whose fault
    the finished run fixed with a proof. A parked task that has no answer
    costs little, since its Implementer asks again and it is parked again, and
    a test for each task would hold back the ones that can be built.
    """
    plan_rel = plan_path.relative_to(root).as_posix()
    db = open_db(root)
    run = current_run(db, plan_rel)
    onward = f"Run: {command(root, 'next', '--plan', plan_rel)}"
    if run is None:
        return {"ok": False, "reason": f"no run of {plan_rel} has started; run `next` first", "do": onward}
    refuse = lambda reason, do=onward: {"ok": False, "run_id": run["run_id"], "reason": reason, "do": do}  # noqa: E731
    if fact(db, run["run_id"], STOPPED) is not None:
        return refuse(f"run {run['run_id']} has stopped: give it up and start a new run with `restart`",
                      f"Run: {command(root, 'restart', '--plan', plan_rel)}")
    follows = fact(db, run["run_id"], FOLLOWS)
    if follows is not None and not run["finished"]:
        return {"ok": True, "already": "started", "run_id": run["run_id"], "follows": follows, "base": run["base"],
                "do": onward}
    if not run["finished"]:
        return refuse(f"run {run['run_id']} is not finished: a follow-on run builds the parked tasks of a run "
                      f"that is over")
    committed = ledger.at_commit(root, "HEAD", f"docs/runs/{run['run_id']}/receipt.json")
    try:
        receipt = json.loads(committed) if committed is not None else None
    except ValueError:
        receipt = None
    if not isinstance(receipt, dict):
        return refuse(f"run {run['run_id']} has no receipt committed at HEAD")
    if receipt.get("terminal_state") != "Success":
        return refuse(f"run {run['run_id']} ended {receipt.get('terminal_state')}, not Success: `follow-on` builds "
                      f"what a run that passed set aside")
    parked_before = set_aside(receipt)
    if not parked_before:
        return refuse(f"run {run['run_id']} parked no task, so there is nothing for a follow-on run to build")
    head = git(root, "rev-parse", "HEAD")
    candidate = str(receipt.get("candidate"))
    if subprocess.run(["git", "merge-base", "--is-ancestor", candidate, head], cwd=root,
                      capture_output=True).returncode != 0:
        return refuse(f"the branch no longer holds {candidate}, the commit run {run['run_id']} checked")
    changed = git(root, "status", "--porcelain", "--untracked-files=no")
    if changed:
        return refuse("tracked files have uncommitted changes: commit the answer first")
    plan = parse_plan(plan_path)
    fixed = answered_by_fix(receipt)
    if not plan["errors"] and not fixed and not answered(root, plan, plan_rel, candidate):
        # There is no way past this: an Implementer given the same text asks the same question, after a whole run.
        return refuse("the PRD folder and the plan are as the Implementer read them; the question has no answer on "
                      "disk, and no parked task's fault was fixed by the run. Answer by editing the PRD, the spec "
                      "or the plan, and commit the answer")
    if plan["errors"]:
        return refuse(f"the plan does not validate: {plan['errors'][0]}")
    started = new_run(db, root, plan_rel, plan, head, run["run_id"], run["run_id"])
    return {"ok": True, "run_id": started["run_id"], "follows": run["run_id"], "base": started["base"],
            "parked_before": parked_before, **({"answered_by_fix": fixed} if fixed else {}), "do": onward}


def finish_step(root, step_id):
    """Closes a step after its agent has stopped, as the object `done` prints."""
    db = open_db(root)
    step = db.execute("SELECT * FROM step WHERE id = ?", (step_id,)).fetchone()
    if step is None:
        return {"ok": False, "reason": f"there is no step {step_id}"}
    if step["state"] != "open":
        # Calling `done` twice must not run the checks twice or change the record. A parked step is not a failure.
        return {"ok": step["state"] in ("done", "parked"), "step": step_id, "task": step["task"],
                "already": step["state"]}
    onward = f"Run: {command(root, 'next', '--plan', step['plan'])}"
    run, current = run_by_id(db, step["run"]), current_run(db, step["plan"])
    if run is None or current is None or run["finished"] or current["run_id"] != run["run_id"]:
        # A step left open by a run that stopped or ended. Closing it now would record a task under that run, and
        # a question file of its Implementer would reset the branch a newer run is building on.
        return {"ok": False, "step": step_id, "task": step["task"], "do": onward,
                "reason": (f"step {step_id} belongs to run {step['run']}, which is over or has been given up; the "
                           f"plan's run is now {current['run_id'] if current else 'none'}. Nothing was done")}
    plan = parse_plan(root / step["plan"])
    if plan["errors"]:
        return {"ok": False, "step": step_id, "reason": f"the plan does not validate: {plan['errors'][0]}"}
    taken = take_up(db, root, plan, run, step)
    told = {"run_id": run["run_id"], "step": step_id, "task": step["task"], "attempt": step["attempt"]}
    if taken["kind"] == "refused":
        return {"ok": False, **told, "reason": taken["reason"], "do": onward}
    if taken["kind"] == "failed":
        return {"ok": False, **told, "reason": taken["note"], "do": onward}
    if taken["kind"] == "reported":
        # No check is run and nothing is parked: the step stays open until the report's judge has answered.
        waiting = {"ok": True, **told, "awaiting": "judge", "report": taken["report"]}
        if "already" in taken:
            return {**waiting, "do": onward}
        return {**waiting, "asked": step["task"], "report_kind": taken["report_kind"],
                "do": (f"Task {step['task']}'s Implementer wrote a report. A judge reads it before the task is set "
                       f"aside. Start no Implementer for it. {onward}")}
    return close_step(db, root, root / step["plan"], step, step["run"])


def command(root, *args):
    """A run.py command line a session can paste, with this script's own path."""
    return shlex.join(["python3", str(Path(__file__).resolve()), *(str(a) for a in args)])


def status(root):
    """Every run in the repository with its steps, for a person or a new session to read."""
    db = open_db(root)
    runs = []
    for run in db.execute("SELECT * FROM run ORDER BY rowid").fetchall():
        steps = [dict(row) for row in db.execute(
            "SELECT id, task, attempt, state, started, ended FROM step WHERE run = ? ORDER BY id", (run["run_id"],))]
        reports = [{**dict(row), "text": json.loads(row["text"]),
                    "verdict": json.loads(row["verdict"]) if row["verdict"] else None}
                   for row in db.execute("SELECT * FROM report WHERE run = ? ORDER BY id", (run["run_id"],))]
        runs.append({**dict(run), "steps": steps, "parked": parked_rows(db, run["run_id"]), "reports": reports})
    return {"runs": runs}


def continue_note(root):
    """A reminder for a session that starts while a run is unfinished; nothing when there is none."""
    try:
        db_file = state_dir(root) / "run.db"
    except ValueError:
        return ""
    if not db_file.exists():
        return ""
    rows = open_db(root).execute("SELECT * FROM run WHERE finished IS NULL").fetchall()
    return "".join(
        f"A plan run is unfinished in this repository: {row['run_id']} (plan {row['plan']}). To continue it, "
        f"run `{command(root, 'next', '--plan', row['plan'])}` and follow the `do` of the step it prints.\n"
        for row in rows)


EVENT_KEYS = ("kind", "for", "ok", "step", "task", "attempt", "review", "tasks", "round", "model", "already",
              "asked", "awaiting")
"""What the log keeps of each command's result: enough to say what a step was, and none of its instructions.

`asked` is the id of the task whose report the command took up, whether
it was `done` or a `next` that found the report of a lost session. It is on
that command and not on the one that parked the task, which comes after
the judge. A command repeated while the judge is out, or on a parked step,
does not carry it, so a run's events hold one for each report.

`awaiting` is on a `done` that ran no check because the step's report
waits for its judge.
"""


def run_of(db, root, args):
    """The run a command acts on: the current run of the plan named, or the run its step, fix, report or review belongs to."""
    if getattr(args, "plan", None):
        return current_run(db, (root / args.plan).resolve().relative_to(root).as_posix())
    table, key = {"done": ("step", getattr(args, "step", None)),
                  "fix-done": ("fix", getattr(args, "fix", None)),
                  "report-judged": ("report", getattr(args, "report", None)),
                  }.get(args.command, ("review", getattr(args, "review", None)))
    row = db.execute(f"SELECT run FROM {table} WHERE id = ?", (key,)).fetchone()
    return run_by_id(db, row["run"]) if row else None


STOPPED = "stopped"
"""The fact a run carries while its last `next` said `blocked`: the reason. `restart` gives up only such a run."""

STOPPED_AT = "stopped_at"
"""The commit the branch was at when the run first said `blocked`; `restart` reads what was committed after it."""


def after_command(root, args, result):
    """Brings the receipt up to date after a command, and tells a run that stopped how to go on.

    A run that is over has a frozen receipt, which nothing is added to.
    """
    db = open_db(root)
    run = run_of(db, root, args)
    if run is None:
        return
    plan_rel = run["plan"]
    if args.command == "next":
        if result.get("kind") == "blocked" and result.get("run_id") == run["run_id"]:
            if fact(db, run["run_id"], STOPPED) is None:
                # Only the first time: a `next` asked again after a hand edit must not move the mark past it.
                set_fact(db, run["run_id"], STOPPED_AT, git(root, "rev-parse", "HEAD"))
            set_fact(db, run["run_id"], STOPPED, result["reason"])
            result.setdefault("do", (
                f"Stop and report the reason. Putting the cause right is the engineer's: do not edit product "
                f"code, the plan or the spec yourself. You may make one kind of edit without asking: to a test "
                f"file that a reviewer or Implementer of this run already named as faulty, when the edit only narrows "
                f"what the test reads and removes or loosens no assertion. Commit it on its own and tell the "
                f"engineer. Once the cause is put right, run `next` again. If it still says "
                f"`blocked`, this run cannot go on: give it up and start a new run on this branch with: "
                f"{command(root, 'restart', '--plan', plan_rel)} . That freezes this run's receipt as Blocked, "
                f"skips the tasks already built, and lists every commit made since the run stopped in the "
                f"new run's receipt as `outside_commits`."))
        else:
            drop_fact(db, run["run_id"], STOPPED)
            drop_fact(db, run["run_id"], STOPPED_AT)
    if run["finished"]:
        return
    plan = parse_plan(root / plan_rel)
    if plan["errors"]:
        return
    summary = record_receipt(db, root, root / plan_rel, plan_rel, run, plan, repo_settings(root))
    if args.command == "next" and result.get("kind") == "blocked" and "run_id" in result:
        result.setdefault("receipt", summary)
        set_aside = parked_tasks(db, run["run_id"], plan)
        if set_aside:
            # Whatever stopped the run, the engineer has these questions to answer too.
            result.setdefault("parked_tasks", set_aside)


def log_event(root, args, started, result):
    """Adds one command to its run's log."""
    db = open_db(root)
    run = run_of(db, root, args)
    if run is None:
        return
    kept = {key: result[key] for key in EVENT_KEYS if key in result}
    if "reviewers" in result:
        kept["model"] = sorted({reviewer["model"] for reviewer in result["reviewers"]})
    db.execute("INSERT INTO event (plan, run, command, started, ended, result) VALUES (?, ?, ?, ?, ?, ?)",
               (run["plan"], run["run_id"], args.command, started, time.time(), json.dumps(kept)))
    db.commit()


def spans(events, end):
    """How long each agent, review and run of checks took, from the log of commands.

    An agent's time runs from the `next` that named it to the command the
    session ran when it stopped, so it includes the session's own delay in
    starting it. A review's time runs to the `review-done` that closed it.
    A command that runs checks is its own span. `end` closes what was still
    open when the run finished, which is the Run Report's agent.
    """
    closes = {"prd-validation": "readiness-done", DOC_CHECK: "doc-pass-done"}
    checks = {"done": "check of task {task}", "checkpoint": "Checkpoint checks, round {round}",
              "doc-pass-done": "check of the Documentation pass's commit", "final-checks": "final checks",
              "fix-done": "proof of the {for}"}
    found, open_spans, Implementers = [], {}, {}
    def close(key, at):
        span = open_spans.pop(key, None)
        if span:
            found.append({**span, "seconds": round(at - span.pop("from"), 1)})
    for event in events:
        result, command = json.loads(event["result"]), event["command"]
        if command == "done":
            close(("step", result.get("step")), event["started"])
        elif command == "review-done" and (result.get("ok") or "run_again" not in result):
            close(("review", result.get("review")), event["started"])
        elif command == "fix-done" or (command == "report-judged" and "errors" not in result):
            # A judge's file that failed its check is followed by a second judge, timed with the first.
            close(result.get("for"), event["started"])
        elif command in closes.values():
            close(next(name for name, done in closes.items() if done == command), event["started"])
        elif command == "next":
            close("contract-lint", event["started"])
            close("run-report", event["started"])
            if "asked" in result:
                # The session that ran the Implementer never ran `done`; this command read the question in its place.
                close(Implementers.get(result["asked"]), event["started"])
        if command == "done" and "asked" in result:
            # No check ran: the command took the Implementer's report up.
            found.append({"what": f"question of task {result['asked']}",
                          "seconds": round(event["ended"] - event["started"], 1)})
        elif command in checks and "already" not in result and "awaiting" not in result:
            found.append({"what": checks[command].format(**{"task": "?", "round": "?", **result}),
                          "seconds": round(event["ended"] - event["started"], 1)})
        if command != "next" or result.get("kind") not in ("agent", "review"):
            continue
        if result["kind"] == "review":
            key, what = ("review", result["review"]), f"review of {result['tasks']}"
        elif "for" in result:
            key, what = result["for"], f"agent for {result['for']}"
        else:
            key, what = ("step", result["step"]), f"Implementer of task {result['task']}, attempt {result['attempt']}"
            Implementers[result["task"]] = key
        # A step named again for a session that lost it keeps its first start.
        open_spans.setdefault(key, {"what": what, "model": result.get("model"), "from": event["ended"]})
    for key in list(open_spans):
        close(key, end)
    return found


def record_timeline(db, root, plan_rel, run, started):
    """Commits the run's timeline under its id, once; returns the file."""
    rel = f"docs/runs/{run['run_id']}/timeline.json"
    path = root / rel
    if not path.exists():
        events = db.execute("SELECT * FROM event WHERE run = ? ORDER BY id", (run["run_id"],)).fetchall()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"run": run["run_id"], "spans": spans(events, started)}, indent=1) + "\n",
                        encoding="utf-8")
        subprocess.run(["git", "add", "--", rel], cwd=root, capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", f"chore(run): record the timeline of {run['run_id']}",
                        "--", rel], cwd=root, capture_output=True)
    return rel


PLAN_COMMANDS = {"checkpoint": run_checkpoint, "readiness-done": finish_readiness,
                 "doc-pass-done": finish_doc_pass, "final-checks": run_final_checks, "restart": restart,
                 "follow-on": follow_on}
"""The commands that take the plan folder and act on its run."""


def main(argv=None):
    """Runs one command and prints its JSON object; exit 0 unless the arguments are wrong."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=".", help="repository root")
    commands = parser.add_subparsers(dest="command", required=True)
    next_parser = commands.add_parser("next")
    next_parser.add_argument("--plan", required=True)
    next_parser.add_argument("--until", type=int, default=None, help="stop after task N and defer later tasks")
    commands.add_parser("done").add_argument("--step", type=int, required=True)
    commands.add_parser("review-done").add_argument("--review", type=int, required=True)
    commands.add_parser("fix-done").add_argument("--fix", type=int, required=True)
    commands.add_parser("report-judged").add_argument("--report", type=int, required=True)
    for name in ("checkpoint", "readiness-done", "doc-pass-done", "final-checks", "follow-on"):
        commands.add_parser(name).add_argument("--plan", required=True)
    restart_parser = commands.add_parser("restart")
    restart_parser.add_argument("--plan", required=True)
    restart_parser.add_argument("--until", type=int, default=None, help="stop after task N and defer later tasks")
    commands.add_parser("status")
    commands.add_parser("continue-note")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    # The receipt writer asks git which repository this is, and it asks from the working directory.
    os.chdir(root)
    if args.command == "continue-note":
        sys.stdout.write(continue_note(root))
        return 0
    started = time.time()
    try:
        if args.command == "next":
            result = next_step(root, (root / args.plan).resolve(), until=args.until)
        elif args.command == "restart":
            result = restart(root, (root / args.plan).resolve(), until=args.until)
        elif args.command == "done":
            result = finish_step(root, args.step)
        elif args.command in PLAN_COMMANDS:
            result = PLAN_COMMANDS[args.command](root, (root / args.plan).resolve())
        elif args.command == "review-done":
            result = finish_review(root, args.review)
        elif args.command == "fix-done":
            result = finish_fix(root, args.fix)
        elif args.command == "report-judged":
            result = finish_report(root, args.report)
        else:
            result = status(root)
    except (OSError, ValueError, sqlite3.Error) as error:
        result = {"kind": "blocked", "ok": False, "reason": str(error)}
    if args.command != "status":
        try:
            after_command(root, args, result)
        except (OSError, ValueError, sqlite3.Error) as error:
            # A step must not be lost for its receipt: the next command adds what this one could not.
            result["receipt_not_updated"] = str(error)
        try:
            log_event(root, args, started, result)
        except (OSError, ValueError, sqlite3.Error):
            # The log is for measuring a run; a step must never fail for it.
            pass
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
