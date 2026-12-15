#!/usr/bin/env python3
"""Record a done task once in a committed ledger, and list the tasks that are done.

A plan folder's `ledger.jsonl` holds one JSON line per task that passed its
checks. A later run skips those tasks with no agent call, so a task is
built, checked and asked about once (docs/design/2026-12-02-software-pipeline-redesign.md,
"Continue"):

    ledger.py record --plan <folder> --tasks 2[,3] --run <run-id>
                     [--lint CMD] [--build CMD] [--test CMD] [--root .] [--timeout 900]
    ledger.py done --plan <folder> [--root .]

`record` runs the tasks' checks once through verify.py and, when they pass
on a clean tree, appends one line per task and commits the ledger file alone
with the subject `chore(ledger): task <ids> done`. It prints what verify.py
prints, with a `ledger` entry added to the evidence, and exits 0.

`done` prints `{"done": [{"id", "hash", "commit"}], "fnv"}`. It reads the
ledger from `HEAD`, never the working file: git is the truth, so a line that
was appended and never committed is not a ledger line. A task is done when
its latest line has the hash of its file on disk now and names a commit that
is an ancestor of `HEAD`. Editing a done task reruns that task alone; the
test suite is the only re-check of finished work (plan Decision 5, a stated
exception to hashing a task with its dependencies).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

sys.dont_write_bytecode = True

from validate_plan import fnv1a, parse_plan
from verify import OUTPUT_TAIL, emit, owns, unsave, verify

LEDGER_FILE = "ledger.jsonl"
"""The ledger's file name inside a plan folder."""

TASK_FIELDS = ("v", "kind", "task", "hash", "commit", "tests", "checks", "run", "at")
"""The fields every line of kind `task` carries."""


def git(root, *args):
    """Run git in root and return the finished process, with stdout and stderr as bytes."""
    return subprocess.run(["git", *args], cwd=root, capture_output=True)


def at_commit(root, commit, rel):
    """The bytes of the file at rel (relative to root) as committed at commit, or None when it holds none.

    The `./` prefix makes git read rel from root, so root need not be the
    repository's top folder.
    """
    shown = git(root, "show", f"{commit}:./{rel}")
    return shown.stdout if shown.returncode == 0 else None


def canonical(value):
    """value as canonical JSON bytes, the form both checksums are taken over."""
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def restore(root, rel):
    """Make the ledger file at rel match `HEAD`, or remove it when `HEAD` has none.

    A run killed between appending a line and committing it leaves the line
    in the work tree. It is not a ledger line, and as a change to a tracked
    file it would make every later record find the tree dirty, so it goes
    before the checks run.
    """
    if at_commit(root, "HEAD", rel) is None:
        git(root, "rm", "-q", "--cached", "--ignore-unmatch", "--", rel)
        (root / rel).unlink(missing_ok=True)
    else:
        git(root, "checkout", "HEAD", "--", rel)


def active_run_id(root: Path, plan_rel: str):
    """Return the active (unfinished) run_id for `plan_rel` in `.git/savviety/run.db`, or None."""
    common = git(root, "rev-parse", "--git-common-dir")
    if common.returncode != 0:
        return None
    db_path = (root / common.stdout.decode("utf-8", "replace").strip()).resolve() / "savviety" / "run.db"
    if not db_path.is_file():
        return None
    try:
        conn = sqlite3.connect(str(db_path))
        try:
            row = conn.execute(
                "SELECT run_id FROM run WHERE plan = ? AND finished IS NULL ORDER BY started DESC LIMIT 1",
                (plan_rel,),
            ).fetchone()
            return str(row[0]) if row else None
        finally:
            conn.close()
    except sqlite3.Error:
        return None


def record(args) -> dict:
    """Run the tasks' checks once and commit one ledger line per task when they pass; return the evidence.

    A line is written only when the evidence passed, holds no error, the
    tracked files are clean and no asked task's `write_scope` owns an
    untracked file, so the commit on the line names exactly the code that was
    checked. Each line's hash is the task file's hash at that
    commit, not on disk, for the same reason. The evidence gains
    `ledger`: `{"written": true, "tasks": [...]}` or
    `{"written": false, "reason": "..."}`. A bad argument, such as a plan
    outside the root, becomes the evidence's `error`, as in verify.py, so the
    command still prints one object and exits 0.
    """
    root = Path(args.root).resolve()
    plan = Path(args.plan).resolve()
    try:
        plan_rel = plan.relative_to(root).as_posix()
    except ValueError as exc:
        evidence = {"commit": "", "dirty": False, "passed": False, "checks": [], "error": str(exc)}
        evidence["ledger"] = {"written": False, "reason": "checks failed"}
        return evidence
    active = active_run_id(root, plan_rel)
    if active and active != args.run:
        reason = (f"active run {active} owns {plan_rel}; advance tasks through run.py instead of "
                  f"recording directly under {args.run!r}")
        return {"commit": "", "dirty": False, "passed": False, "checks": [], "error": reason,
                "ledger": {"written": False, "reason": reason}}
    try:
        rel = (plan / LEDGER_FILE).relative_to(root).as_posix()
        ids = sorted({int(s) for s in args.tasks.split(",")})
        restore(root, rel)
        evidence = verify(argparse.Namespace(plan=str(plan), tasks=args.tasks, all_tasks=False, lint=args.lint,
                                             build=args.build, test=args.test, root=str(root),
                                             timeout=args.timeout, base=getattr(args, "base", None),
                                             snapshot=getattr(args, "snapshot", {})))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        evidence = {"commit": "", "dirty": False, "passed": False, "checks": [], "error": str(exc)}
        evidence["ledger"] = {"written": False, "reason": "checks failed"}
        return evidence
    evidence["ledger"] = write_lines(root, plan, rel, evidence, ids, args.run)
    return evidence


def write_lines(root, plan, rel, evidence, ids, run):
    """Append and commit the ledger lines for tasks ids when the evidence earns them; return the `ledger` entry.

    A refusal's reason names the files to commit, so the task's retry knows
    what to do. An untracked file that a task's `write_scope` owns is refused
    because a task made only of new files would otherwise be recorded at a
    commit that holds none of its code. Untracked files no asked task owns,
    and ignored files, do not block. When the commit fails the file is
    restored, so no uncommitted line is left behind.
    """
    if not evidence["passed"] or "error" in evidence:
        return {"written": False, "reason": "checks failed"}
    if evidence["dirty"]:
        # Porcelain lines are "XY path"; the path starts at column 3.
        status = git(root, "status", "--porcelain", "--untracked-files=no").stdout.decode("utf-8", "replace")
        changed = [line[3:] for line in status.splitlines()]
        return {"written": False, "reason": f"tracked files have uncommitted changes: {', '.join(changed)}"}
    commit = evidence["commit"]
    # verify() parsed this plan without error, so every asked task is in it.
    tasks = {task["id"]: task for task in parse_plan(plan, milestone_every=sys.maxsize)["tasks"]}
    # -z keeps paths unquoted, so a path with unusual characters still matches its scope. The list ends
    # with an empty entry, which a `**` scope would own, so empty entries are dropped.
    listed = git(root, "ls-files", "-z", "--others", "--exclude-standard").stdout.decode("utf-8", "replace")
    untracked = [path for path in listed.split("\0") if path]
    for task in ids:
        new = [path for path in untracked if any(owns(scope, path) for scope in tasks[task]["write_scope"])]
        if new:
            return {"written": False, "reason": f"task {task} has new files that are not committed: {', '.join(new)}"}
    at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    passed = sum(1 for check in evidence["checks"] if check["status"] == "passed")
    latest = {line["task"]: line for line in ledger_lines(root, rel) if line["kind"] == "task"}
    lines = []
    for task in ids:
        task_rel = (plan / tasks[task]["file"]).relative_to(root).as_posix()
        committed = at_commit(root, commit, task_rel)
        if committed is None:
            return {"written": False, "reason": f"task {task}'s file is not committed"}
        line = {"v": 5, "kind": "task", "task": task, "hash": "sha256:" + hashlib.sha256(committed).hexdigest(),
                "commit": commit, "tests": "passed", "checks": passed, "run": run, "at": at}
        # A second `record` for a task already recorded, with nothing but the ledger changed since its
        # line, would add a line that says nothing new, so the task keeps its one line.
        held = latest.get(task)
        if (held and held["hash"] == line["hash"]
                and git(root, "diff", "--quiet", str(held["commit"]), commit, "--", ".", f":(exclude){rel}").returncode == 0):
            continue
        lines.append(canonical(line).decode("ascii") + "\n")
    if not lines:
        return {"written": True, "tasks": ids}
    with (root / rel).open("a", encoding="utf-8") as handle:
        handle.writelines(lines)
    subject = f"chore(ledger): task {', '.join(str(s) for s in ids)} done"
    for step in (["add", "--", rel], ["commit", "-q", "-m", subject, "--", rel]):
        ran = git(root, *step)
        if ran.returncode != 0:
            restore(root, rel)
            tail = (ran.stdout + ran.stderr).decode("utf-8", "replace").strip()[-OUTPUT_TAIL:]
            return {"written": False, "reason": f"git commit failed: {tail}"}
    return {"written": True, "tasks": ids}


def ledger_lines(root, rel):
    """The ledger's lines as committed at `HEAD`, parsed; none when `HEAD` holds no ledger.

    A line that is not a JSON object, or a `task` line missing a field,
    raises ValueError naming its line number: a broken committed line is never
    guessed around.
    """
    committed = at_commit(root, "HEAD", rel)
    if committed is None:
        return []
    lines = []
    for number, text in enumerate(committed.decode("utf-8").splitlines(), start=1):
        try:
            line = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{LEDGER_FILE} line {number}: not JSON ({exc.msg})") from None
        if not isinstance(line, dict):
            raise ValueError(f"{LEDGER_FILE} line {number}: not a JSON object")
        if "kind" not in line:
            raise ValueError(f"{LEDGER_FILE} line {number}: missing field kind")
        if line["kind"] == "story":
            if "story" not in line or "task" in line or line.get("v") == 5:
                raise ValueError(f"{LEDGER_FILE} line {number}: invalid legacy task")
            line["kind"] = "task"
            line["task"] = line.pop("story")
        if line["kind"] == "task":
            missing = [field for field in TASK_FIELDS if field not in line]
            if missing:
                raise ValueError(f"{LEDGER_FILE} line {number}: missing field {', '.join(missing)}")
        lines.append(line)
    return lines


def done(plan: Path, root: Path) -> list:
    """The done tasks of the plan folder, as `{"id", "hash", "commit"}` sorted by id.

    Only a task's latest line counts, so a task edited and then edited back
    is not skipped on an older line whose hash matches. The line's commit must
    be an ancestor of `HEAD`, so a line written on a branch since rebuilt does
    not count. Lines of another kind (phase 2 adds wave lines) and lines for a
    task the plan no longer holds are skipped.
    """
    root = root.resolve()
    plan = plan.resolve()
    result = parse_plan(plan, milestone_every=sys.maxsize)
    if result["errors"]:
        raise ValueError(f"plan {plan} does not validate: {result['errors'][0]}")
    latest = {}
    for line in ledger_lines(root, (plan / LEDGER_FILE).relative_to(root).as_posix()):
        if line["kind"] == "task":
            latest[line["task"]] = line
    listed = []
    for task in result["tasks"]:
        line = latest.get(task["id"])
        if line is None or line["hash"] != task["hash"]:
            continue
        if git(root, "merge-base", "--is-ancestor", str(line["commit"]), "HEAD").returncode == 0:
            listed.append({"id": task["id"], "hash": task["hash"], "commit": line["commit"]})
    return listed


def standing(plan: Path, root: Path) -> list:
    """The entries of `done` that stand: the tasks a step-script run does not build again.

    A task's checks passed against the code its dependencies had then. So a
    task stands only when it is in `done`, every task it depends on stands,
    and each dependency's ledger commit is an ancestor of, or the same as,
    the task's own. A task built before a dependency was built again is
    built again. One more case stands: nothing but the ledger file differs
    between the two commits. `record` keeps a task's one line when it is
    recorded again with no change, and its dependency may by then have a
    line at a later commit; without this case such a task could never
    stand. The Workflow path keeps `done`, where editing a done task reruns
    that task alone.
    """
    root = root.resolve()
    plan = plan.resolve()
    listed = {entry["id"]: entry for entry in done(plan, root)}
    needs = {task["id"]: task["depends_on"] for task in parse_plan(plan, milestone_every=sys.maxsize)["tasks"]}
    rel = (plan / LEDGER_FILE).relative_to(root).as_posix()
    stands = {}

    def built_on(dependency, task):
        """Whether the task's line was written on the code the dependency's line names."""
        before, own = str(listed[dependency]["commit"]), str(listed[task]["commit"])
        return (git(root, "merge-base", "--is-ancestor", before, own).returncode == 0
                or git(root, "diff", "--quiet", before, own, "--", ".", f":(exclude){rel}").returncode == 0)

    def stand(task):
        if task not in stands:
            stands[task] = False  # a task that depends on itself, which the plan's checker refuses, never stands
            stands[task] = task in listed and all(stand(dependency) and built_on(dependency, task)
                                                    for dependency in needs.get(task, []))
        return stands[task]

    return [entry for entry in listed.values() if stand(entry["id"])]


def main(argv=None) -> int:
    """Run `record` or `done` and print its one JSON object.

    `record` exits 0 whatever the checks found, as verify.py does. `done`
    exits 1 with the problem on stderr when the plan or a committed ledger
    line is broken.
    """
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    rec = commands.add_parser("record", help="run tasks' checks once and commit their ledger lines")
    rec.add_argument("--plan", required=True)
    rec.add_argument("--tasks", "--stories", required=True, help="comma-separated task ids")
    rec.add_argument("--run", required=True, help="the run id each line records")
    rec.add_argument("--base", help="pre-Task commit for scope verification")
    rec.add_argument("--lint")
    rec.add_argument("--build")
    rec.add_argument("--test")
    rec.add_argument("--root", default=".", help="repository root the commands run in")
    rec.add_argument("--timeout", type=int, default=900, help="seconds per command")
    rec.add_argument("--save", metavar="FILE", help="write the evidence to FILE and print a summary, as verify.py does")
    listing = commands.add_parser("done", help="list the done tasks")
    listing.add_argument("--plan", required=True)
    listing.add_argument("--root", default=".", help="repository root")
    args = parser.parse_args(argv)
    if args.command == "record":
        unsave(args.save)
        print(json.dumps(emit(record(args), args.save)))
        return 0
    try:
        listed = done(Path(args.plan), Path(args.root))
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(json.dumps({"done": listed, "fnv": fnv1a(canonical(listed))}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
