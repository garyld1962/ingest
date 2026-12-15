#!/usr/bin/env python3
"""Run a plan's checks and report what really happened: command, exit code and commit.

A run script takes an agent's word that a task is done and that the build and
tests pass. This script runs the checks itself:

    verify.py --plan <plan> [--tasks 1,2 | --all-tasks] [--base COMMIT]
              [--lint CMD] [--build CMD] [--test CMD]

Task completion supplies the first attempt's base commit. Before running
any command, reject paths outside the selected Tasks' write_scope. Standalone
acceptance checks without a base have no attempt range to inspect.

Every acceptance bullet has the form "`<command>` exits <n>": the command is
run and its exit code compared with <n>. The form is read by
`validate_plan.acceptance_check`, which is also what refuses a plan with any
other bullet, so validation and this script cannot disagree. This script
refuses a plan that does not validate, so no bullet is left unrun.

Each Test Case a checked task owns in its `test_cases` gets a check of kind
`test-cases` (FR-64): it passes when a test file that exists in the repo, is
matched by the task's `write_scope` and carries the case id is found. The
record's `command` is the case id and it carries no exit code, since no
command ran. A plan that owns no case gets no such record. The check lives
here, beside the other checks, so the run script gets it through the same
evidence and the same checksum (plan Closed Decision "Check, where").

The script prints one JSON object and exits 0 whether or not the checks passed:

    {"evidence": {"commit", "dirty", "passed", "checks": [...]}, "fnv": "<checksum>"}

The checksum is FNV-1a over the evidence in canonical JSON, so a run script can
tell that the agent relaying this output did not change it.

Every record with status `passed` or `failed` carries `duration_ms`, the whole
milliseconds the check took by a clock that cannot go backwards: the time a
command ran, up to the moment it was stopped when it timed out, or the time
spent deciding one Test Case. The `comments-only` record carries the time of
its proof whatever its status, because the proof runs even when it finds a
code change. The evidence carries a `duration_ms` of its own, the time of the whole
call, which also covers what no check is charged for: parsing the plan,
listing the repo's files and reading the test files. A duration is a
measurement and not part of a check's identity (`IDENTITY`).

`commit` is `HEAD`, read from git before the first check and again after the
last. When a check moved it, by committing or checking out, the checks cannot
be attributed to one commit: the evidence carries an `error` that names both
commits, `passed` is false and `commit` is the second.

With `--save FILE` the object above is written to FILE and a summary is
printed in its place, under a checksum of its own. The summary keeps the
checks that did not pass and replaces the ones that passed with `counts`, the
number passed of each kind, and it names the file and the file's checksum in
`saved` and `saved_fnv`. A full Checkpoint has about two hundred records, and
an agent that relays them drops some now and then; the summary of a passing
run is a few lines, and `run_receipt.py` reads the records from the file.
`--reprint FILE` prints the summary of a saved file again and runs no check,
so a relay that was altered does not cost a second run of the checks.

`--ignore-dirty PATH`, which may be given more than once, leaves the files
under PATH (relative to the repository root) out of `dirty`. `dispose.py
round` passes the run folder and `docs/issues/`: they hold the run's own
documents, such as `decisions.json`, which change after the candidate
without changing the code that was checked. Without it a decision recorded
in a tracked `decisions.json` would make a repair round's evidence dirty,
and dirty evidence meets no required check.

`--required --plan <plan> [--lint CMD] [--build CMD] [--test CMD]` prints, as
a JSON list, every check a run of the plan must pass (`required_checks`) and
runs none of them. `judge_gates` compares that list with a receipt's evidence.

`--without 2,3`, with `--all-tasks` or `--required`, leaves those tasks'
Acceptance and Test Case checks out. A task set aside on a question has no
code, so its checks cannot pass and are not owed. The repo's lint, build and
test commands stay. The evidence does not say which tasks were left out:
that is the caller's to record.
"""
from __future__ import annotations

import ast
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import time

from scope_check import owns, require_scope
from validate_plan import acceptance_check, fnv1a, is_test_file, parse_plan

OUTPUT_TAIL = 300


def git(root, *args):
    done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else ""


def elapsed_ms(start):
    """The whole milliseconds since start, a reading of `time.monotonic`: never negative, whatever the wall clock does."""
    return int((time.monotonic() - start) * 1000)


def run_check(root, kind, command, expected, timeout, task=None):
    """Run one command through the shell and compare its exit code with the expected one.

    The record's `duration_ms` is the time the command ran, or the time until
    it was stopped when it timed out.
    """
    check = {"kind": kind, "command": command, "expected_exit": expected}
    if task is not None:
        check["task"] = task
    start = time.monotonic()
    try:
        done = subprocess.run(["bash", "-c", command], cwd=root, capture_output=True, text=True,
                              timeout=timeout, stdin=subprocess.DEVNULL)
        check["exit_code"] = done.returncode
        output = (done.stdout + done.stderr).strip()
    except subprocess.TimeoutExpired:
        check["exit_code"] = 124
        output = f"timed out after {timeout} seconds"
    check["duration_ms"] = elapsed_ms(start)
    check["status"] = "passed" if check["exit_code"] == expected else "failed"
    if check["status"] == "failed":
        # Enough of the output to act on; the rest stays out of the receipt.
        check["output"] = output[-OUTPUT_TAIL:]
    return check


def required_acceptance(task):
    """The required check of each Acceptance bullet of a task, in the bullets' order.

    `validate_plan.acceptance_check` gives each bullet's command and expected
    exit code. The task comes from a plan that validates, so it reads every
    bullet.
    """
    required = []
    for bullet in task["acceptance"]:
        command, expected = acceptance_check(bullet)
        required.append({"kind": "acceptance", "task": task["id"], "command": command, "expected_exit": expected})
    return required


def acceptance_checks(root, task, timeout):
    """One evidence record for each Acceptance bullet of a task, each from running the bullet's command.

    The records are built from `required_acceptance`, so each compares equal
    with its required check on kind, command, task and expected exit code.
    """
    return [run_check(root, "acceptance", required["command"], required["expected_exit"], timeout, required["task"])
            for required in required_acceptance(task)]


def repo_files(root):
    """The files git tracks that exist on disk.

    An untracked file does not count, because `dirty` does not see it: a
    `test-cases` pass in a clean entry must rest on a test that is in the
    commit the entry names (plan Closed Decision "Gates rule"). A tracked file
    deleted from the work tree does not count either.
    """
    listed = git(root, "ls-files", "-z", "--cached")
    return sorted({path for path in listed.split("\0") if path and (root / path).is_file()})


def carries_case(text, case):
    """Whether text holds the case id as TC-<n> or TC_<n>, in either letter case.

    The id may not follow a letter or digit nor precede a digit, so a test
    named `test_tc_2_empty_export` carries TC-2 and not TC-20 (plan Closed
    Decision "Case id in a test").
    """
    number = case.split("-", 1)[1]
    return re.search(rf"(?<![A-Za-z0-9])TC[-_]{number}(?![0-9])", text, re.IGNORECASE) is not None


def required_cases(task):
    """The required `test-cases` check of each Test Case a task owns: the case id is the `command`."""
    return [{"kind": "test-cases", "task": task["id"], "command": case} for case in task.get("test_cases", [])]


def case_checks(root, task, files):
    """One `test-cases` record for each case the task owns (FR-64), built from `required_cases`.

    A case passes when a test file among files that one of the task's
    `write_scope` entries owns, matched as scope_check.py matches it, carries
    the case id. A file the task's scope does not own does not count, even when
    it carries the id (AERS, TC-18).

    The id must be in the file's code: a test's name or its title string. An
    id that sits only in a comment proves no test exists, and a file holding
    nothing but `# TC-2` used to pass. A file this script cannot read as code
    (an unknown type, or Python that does not parse) is searched whole.

    Each record's `duration_ms` is the time spent deciding that one case.
    Reading the files is charged to the whole call, not to a case.
    """
    candidates = [path for path in files
                  if is_test_file(path) and any(owns(scope, path) for scope in task["write_scope"])]
    texts = {}
    for path in candidates:
        try:
            text = (root / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        try:
            code = code_of(path, text)
        except (SyntaxError, ValueError):
            code = None
        texts[path] = text if code is None else code
    checks = []
    for check in required_cases(task):
        case = check["command"]
        start = time.monotonic()
        if any(carries_case(text, case) for text in texts.values()):
            check["status"] = "passed"
        else:
            check["status"] = "failed"
            check["output"] = (f"no test file in Task {task['id']}'s write_scope carries {case} "
                               f"in a test's name or title; an id in a comment does not count")
        check["duration_ms"] = elapsed_ms(start)
        checks.append(check)
    return checks


REPO_KINDS = ("lint", "build", "test")
"""The kinds of the repo's own commands, in the order they are run and required."""

IDENTITY = ("kind", "command", "task", "expected_exit")
"""The fields a required check and an evidence record of it must agree on; a field absent on both sides agrees."""


def without_ids(plan, text):
    """The task ids of a `--without` value, as a set; raises ValueError for an id the plan does not hold."""
    ids = {int(part) for part in text.split(",")} if text else set()
    unknown = sorted(ids - {task["id"] for task in plan["tasks"]})
    if unknown:
        raise ValueError(f"--without: plan has no task(s) {unknown}")
    return ids


def required_checks(plan, commands, without=()):
    """Every check a run of the plan must pass, in a fixed order, computed from the plan and never from evidence.

    `plan` is the object `validate_plan.parse_plan` returns and `commands`
    holds the repo's `lint`, `build` and `test` commands that are set. The
    order is the plan's tasks, each with its Acceptance bullets and then its
    Test Cases, and then the repo's commands. The same command in two tasks is
    two required checks. A task whose id is in `without` gives no check: it
    was set aside on a question and has no code to check.
    """
    required = []
    for task in plan["tasks"]:
        if task["id"] in without:
            continue
        required += required_acceptance(task)
        required += required_cases(task)
    for kind in REPO_KINDS:
        if commands.get(kind):
            required.append({"kind": kind, "command": commands[kind], "expected_exit": 0})
    return required


def public_evidence(entry):
    """Keep diagnostics in the local verifier output, out of receipts and repair rounds."""
    def without_output(record):
        return {key: value for key, value in record.items() if key not in {"output", "stdout", "stderr"}}

    result = without_output(entry)
    if isinstance(entry.get("checks"), list):
        result["checks"] = [without_output(c) if isinstance(c, dict) else c for c in entry["checks"]]
    return result


def consistent_status(check):
    """A command's outcome follows from its exit codes, even in saved evidence."""
    if check.get("kind") in ("comments-only", "test-cases") or check.get("status") == "not_run":
        return "exit_code" not in check
    actual, expected = check.get("exit_code"), check.get("expected_exit")
    return (type(actual) is int and type(expected) is int
            and check.get("status") == ("passed" if actual == expected else "failed"))


def judge_gates(required, evidence):
    """Judge a receipt's evidence against the required checks: the candidate commit and each check that falls short.

    The candidate is the commit of the last evidence entry, or None when there
    is no evidence or that entry names no commit. A required check is met only
    when its last record at the candidate, in an entry that is not dirty, has
    status `passed`; the record must agree with it on every field of
    `IDENTITY`. Each unmet check is returned in `failures`, in the order of
    `required`, as the check plus a `reason`:

    - `failed` or `not_run`: the status of the deciding record;
    - `earlier_commit`: no record at the candidate, and a `passed` one in an
      entry for another commit or in a dirty entry;
    - `absent`: no record at the candidate and no `passed` one anywhere.

    An Acceptance check with no `expected_exit` is never met, whatever its
    records say. `required_checks` gives none now, since a plan with a bullet
    no script can run does not validate, but a list made before that rule
    may hold one: its reason is
    `not_run`, or `absent` when there is no evidence at all. An entry counts
    as dirty when its `dirty` is anything true, not `True` alone. A
    `comments-only` record is of its own kind, so it meets nothing.
    """
    def identity(check):
        return tuple(check.get(field) for field in IDENTITY)

    candidate = (evidence[-1].get("commit") or None) if evidence else None
    deciding, passed_elsewhere = {}, set()
    for entry in evidence:
        counts = candidate is not None and entry.get("commit") == candidate and not entry.get("dirty")
        for record in entry.get("checks", []):
            status = record.get("status") if consistent_status(record) else "failed"
            if counts:
                deciding[identity(record)] = status
            elif status == "passed":
                passed_elsewhere.add(identity(record))
    failures = []
    for check in required:
        key = identity(check)
        if check.get("kind") == "acceptance" and "expected_exit" not in check:
            # No command ran for it, so no record of it is a pass (plan Closed Decision "Required checks").
            reason = "not_run" if evidence else "absent"
        elif key in deciding:
            if deciding[key] == "passed":
                continue
            reason = "not_run" if deciding[key] == "not_run" else "failed"
        else:
            reason = "earlier_commit" if key in passed_elsewhere else "absent"
        failures.append({**check, "reason": reason})
    return {"candidate": candidate, "failures": failures}


C_LIKE = {"js", "mjs", "cjs", "jsx", "ts", "tsx", "mts", "cts", "java", "c", "h", "cc", "cpp", "hpp", "cs",
          "go", "rs", "swift", "kt", "kts", "scala", "dart"}
"""File extensions whose comments are `//` to the end of the line and `/* */`."""

HASH = {"sh", "bash", "zsh", "rb", "yaml", "yml", "toml"}
"""File extensions whose comments run from a `#` at the start of a line or after a space."""


def without_comments(text, line, block, quotes, after_space=False, layout=True):
    """The text with its comments removed, then its blank lines and trailing spaces.

    This heuristic helps locate test case IDs. It cannot establish that
    two programs behave alike. Only code_change decides evidence reuse.
    """
    out, i = [], 0
    while i < len(text):
        ch = text[i]
        if ch in quotes:
            j = i + 1
            while j < len(text) and text[j] != ch:
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif block and text.startswith(block[0], i):
            end = text.find(block[1], i + len(block[0]))
            i = len(text) if end < 0 else end + len(block[1])
        elif text.startswith(line, i) and (not after_space or i == 0 or text[i - 1].isspace()):
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
        else:
            if not layout and ch in "})]":
                while out and out[-1] in (";", ","):
                    out.pop()
            # A formatter starts a union type that it spreads over lines with a `|`; `=|` is no code otherwise.
            leading_bar = not layout and ch == "|" and out and out[-1] == "="
            if (layout or not ch.isspace()) and not leading_bar:
                out.append(ch)
            i += 1
    return "\n".join(kept for kept in (row.rstrip() for row in "".join(out).split("\n")) if kept)


def python_code(text):
    """A Python file's syntax tree with every statement that is only a string removed.

    Such a statement is a docstring or a note under an assignment and does
    nothing when the file runs. `#` comments are not in the tree at all.
    """
    tree = ast.parse(text)
    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            block = getattr(node, field, None)
            if isinstance(block, list):
                setattr(node, field, [s for s in block if not (
                    isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) and isinstance(s.value.value, str))])
    return ast.dump(tree)


def code_of(path, text):
    """The text of a file with its comments left out, or None for a file type this script cannot read."""
    kind = Path(path).suffix.lstrip(".").lower()
    if kind == "py":
        return python_code(text)
    if kind in C_LIKE:
        return without_comments(text, "//", ("/*", "*/"), "\"'`", layout=False)
    if kind == "sql":
        return without_comments(text, "--", ("/*", "*/"), "\"'", layout=False)
    if kind in HASH:
        return without_comments(text, "#", None, "\"'", after_space=True)
    return None


def code_change(root, since, documentation=False, protected=()):
    """Why changes since a commit are not comments alone (plus ordinary docs when opted in).

    Only Python has a syntax-aware comparison. Keep docstrings, type
    comments and encoding declarations significant. A change of file
    mode also requires a full run.
    With `documentation`, README.md and Markdown under docs/ may change;
    instruction files, skill prose, plan/PRD folders and `protected` paths
    still require full checks. The runner protects the active plan and PRD.
    """
    def show(*args):
        done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
        if done.returncode:
            raise ValueError(done.stderr.strip() or f"git {args[0]} failed")
        return done.stdout
    try:
        for row in show("diff", "--name-status", "--no-renames", since, "HEAD").splitlines():
            status, path = row.split("\t", 1)
            # Instruction files, skill prose, plans and PRDs are executable inputs, even as Markdown.
            ordinary_doc = (path == "README.md" or (path.startswith("docs/") and path.endswith(".md")
                            and not path.startswith(("docs/plans/", "docs/prds/"))
                            and Path(path).name not in {"CLAUDE.md", "AGENTS.md", "SKILL.md", "ONTOLOGY.md"}))
            if documentation and ordinary_doc and not any(path == p or path.startswith(p + "/") for p in protected):
                continue
            if status != "M":
                return f"{path} was added or removed"
            if not path.endswith(".py"):
                return f"{path} is of a type whose comments this script cannot tell from code"
            if show("diff", "--summary", since, "HEAD", "--", path):
                return f"{path} changed file mode"
            trees = []
            for rev in (since, "HEAD"):
                raw = subprocess.check_output(["git", "show", f"{rev}:{path}"], cwd=root)
                trees.append(ast.dump(ast.parse(raw, type_comments=True)))
            if trees[0] != trees[1]:
                return f"{path} changed outside its comments"
    except (ValueError, SyntaxError, subprocess.CalledProcessError) as exc:
        return f"could not compare: {exc}"
    return ""


def verify(args):
    """Runs the checks the arguments ask for and returns the evidence: the commit, whether the tree is dirty,
    whether no check failed, one record per check, and `duration_ms`, the time this whole call took.

    `HEAD` is read before the first check and after the last. When it moved, the evidence carries an `error`
    naming both commits and does not pass: the checks ran against more than one commit, so no commit names
    the code that was checked.

    The checks are each asked task's acceptance bullets and `test-cases` records (FR-64), then the lint, build
    and test commands given. The repo's files are listed only when an asked task owns a Test Case.
    """
    started = time.monotonic()
    root = Path(args.root).resolve()
    head = git(root, "rev-parse", "HEAD")
    checks = []
    if args.tasks or args.all_tasks:
        # The milestone rule is a launch check with a number the repo sets
        # (FR-56). Verification reads the plan for its tasks only, so the
        # rule is not applied here with a default the launch did not use.
        plan = parse_plan(Path(args.plan), milestone_every=sys.maxsize)
        if plan["errors"]:
            raise ValueError(f"plan {args.plan} does not validate: {plan['errors'][0]}")
        wanted = None if args.all_tasks else {int(t) for t in args.tasks.split(",")}
        # run.py, ledger.py and dispose.py build the arguments themselves, so the option may be absent.
        left_out = without_ids(plan, getattr(args, "without", None))
        tasks = [t for t in plan["tasks"] if (wanted is None or t["id"] in wanted) and t["id"] not in left_out]
        if wanted and len(tasks) != len(wanted):
            raise ValueError(f"plan has no task(s) {sorted(wanted - {t['id'] for t in tasks})}")
        base = getattr(args, "base", None)
        if base is not None:
            snapshot = getattr(args, "snapshot", {})
            scopes = snapshot.get("paths", [scope for task in tasks for scope in task["write_scope"]])
            require_scope(root, base, scopes, snapshot.get("before"))
        files = repo_files(root) if any(task.get("test_cases") for task in tasks) else []
        for task in tasks:
            checks += acceptance_checks(root, task, args.timeout)
            checks += case_checks(root, task, files)
    comments_only = False
    since = getattr(args, "comments_only_since", None)  # ledger.py calls this with arguments of its own
    if since:
        proof_started = time.monotonic()
        reason = code_change(root, since, documentation=getattr(args, "documentation_only", False),
                             protected=getattr(args, "documentation_protected", ()))
        comments_only = not reason
        # The proof ran whatever it found, so the record carries its time under either status.
        checks.append({"kind": "comments-only", "command": f"{since}..HEAD",
                       "status": "passed" if comments_only else "not_run", **({"note": reason} if reason else {}),
                       "duration_ms": elapsed_ms(proof_started)})
    for kind in REPO_KINDS:
        command = getattr(args, kind)
        # Tests cannot fail on a change to comments alone, so they are skipped once that is proved.
        if command and not (kind == "test" and comments_only):
            checks.append(run_check(root, kind, command, 0, args.timeout))
    after = git(root, "rev-parse", "HEAD")
    evidence = {
        "commit": after,
        # Uncommitted changes mean the commit alone does not name the code that was checked.
        # Paths the caller names as the run's own documents are left out (see --ignore-dirty).
        "dirty": bool(git(root, "status", "--porcelain", "--untracked-files=no", "--", ":(top)",
                          *(f":(top,exclude){path}" for path in getattr(args, "ignore_dirty", None) or []))),
        "passed": not any(c["status"] == "failed" for c in checks),
        "checks": checks,
    }
    if after != head:
        evidence["passed"] = False
        evidence["error"] = f"HEAD moved from {head} to {after} while the checks ran"
    evidence["duration_ms"] = elapsed_ms(started)
    return evidence


def signed(evidence):
    """The printed object: the evidence and the FNV-1a checksum of its canonical JSON."""
    canonical = json.dumps(evidence, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return {"evidence": evidence, "fnv": fnv1a(canonical.encode("ascii"))}


def summary(saved, path):
    """The summary of a saved object: its evidence with the passed checks counted, not listed."""
    evidence = saved["evidence"]
    counts = {}
    for check in evidence["checks"]:
        if check["status"] == "passed":
            counts[check["kind"]] = counts.get(check["kind"], 0) + 1
    return signed({**evidence, "checks": [c for c in evidence["checks"] if c["status"] != "passed"],
                   "counts": counts, "saved": path, "saved_fnv": saved["fnv"]})


def unsave(path):
    """Remove an earlier result at path, so a reader waiting for the file never takes an old one for this run's."""
    if path:
        Path(path).unlink(missing_ok=True)


def emit(evidence, save=None):
    """The object to print for evidence: all of it, or its summary once it is saved to `save`.

    The file appears in one step, by a rename, so a reader that finds it finds
    all of it.
    """
    full = signed(evidence)
    if not save:
        return full
    target = Path(save)
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".partial")
    partial.write_text(json.dumps(full), encoding="utf-8")
    partial.replace(target)
    return summary(full, save)


def reprint(path):
    """The summary of the result saved at path, or evidence that carries an `error` when the file cannot be used."""
    try:
        saved = json.loads(Path(path).read_text(encoding="utf-8"))
        if signed(saved["evidence"])["fnv"] != saved["fnv"]:
            raise ValueError("its checksum does not match its evidence")
        return summary(saved, path)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return signed({"commit": "", "dirty": False, "passed": False, "checks": [],
                       "error": f"cannot read the saved result {path}: {exc}"})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--plan")
    parser.add_argument("--base", help="pre-Task commit for the write_scope gate before any checks")
    parser.add_argument("--tasks", help="comma-separated task ids whose acceptance checks to run")
    parser.add_argument("--all-tasks", action="store_true", help="run every task's acceptance checks")
    parser.add_argument("--without", metavar="IDS",
                        help="comma-separated task ids whose checks to leave out of --all-tasks or --required")
    parser.add_argument("--lint")
    parser.add_argument("--build")
    parser.add_argument("--test")
    parser.add_argument("--comments-only-since", metavar="COMMIT",
                        help="skip the test command when the commits after COMMIT change comments alone")
    parser.add_argument("--root", default=".", help="repository root the commands run in")
    parser.add_argument("--ignore-dirty", metavar="PATH", action="append",
                        help="leave uncommitted changes under PATH out of `dirty`; may be repeated")
    parser.add_argument("--timeout", type=int, default=900, help="seconds per command")
    parser.add_argument("--save", metavar="FILE", help="write the evidence to FILE and print a summary of it")
    parser.add_argument("--reprint", metavar="FILE", help="print the summary of a saved FILE; runs no check")
    parser.add_argument("--required", action="store_true",
                        help="print the checks a run of --plan must pass, as a JSON list; runs no check")
    args = parser.parse_args(argv)
    if args.reprint:
        print(json.dumps(reprint(args.reprint)))
        return 0
    if args.base is not None and not (args.tasks or args.all_tasks):
        parser.error("--base needs --tasks or --all-tasks")
    if args.without and (args.tasks or not (args.all_tasks or args.required)):
        parser.error("--without needs --all-tasks or --required, and not --tasks")
    if args.required:
        if not args.plan:
            parser.error("--required needs --plan")
        try:
            plan = parse_plan(Path(args.plan), milestone_every=sys.maxsize)
        except OSError as exc:
            parser.error(f"cannot read plan {args.plan}: {exc}")
        if plan["errors"]:
            parser.error(f"plan {args.plan} does not validate: {plan['errors'][0]}")
        try:
            left_out = without_ids(plan, args.without)
        except ValueError as exc:
            parser.error(str(exc))
        print(json.dumps(required_checks(plan, {kind: getattr(args, kind) for kind in REPO_KINDS}, left_out)))
        return 0
    if (args.tasks or args.all_tasks) and not args.plan:
        parser.error("--tasks and --all-tasks need --plan")
    unsave(args.save)
    try:
        evidence = verify(args)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        evidence = {"commit": "", "dirty": False, "passed": False, "checks": [], "error": str(exc)}
    print(json.dumps(emit(evidence, args.save)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
