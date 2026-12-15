#!/usr/bin/env python3
"""The fix of one judged fault in a step-script run: what the Fixer is told, and the proof its fix is held to.

run.py calls this; it has no command line.

Why it exists. A run's judges call a fault a fix candidate when they can say
how a fix would be proved (run_judging.py). Sending an agent to fix it is
only safe if that proof is then demanded, and by a script: an agent that
says "the test failed before my fix" has been wrong before, and nobody reads
the fix before the run ends. So the agent hands in its work in a shape a
script can take apart, and `prove` takes it apart:

- `regression_test`: the agent commits the test alone, then the fix. The
  script takes the fix out again, runs the test and demands a failure, puts
  the fix back and demands a pass.
- `mutation_proof`: the fault is in a test, so the fix is the repaired test
  and there is no code change to take out. The agent also hands in a patch
  that breaks the behaviour the test guards. The script applies it and
  demands a failure, removes it and demands a pass.

Both run in the run's own work tree and not in a copy: the test needs the
installed packages, the build folder and the local database, which a second
work tree does not have. Undo a failed fix only while the branch, index,
work tree and scope still match the recorded Fixer attempt. Otherwise
the run stops so the engineer can reconcile the changes.

The fault goes to the engineer with the reason for the failure. The proof shows that the test fails without the fix. Whether the
test says what the spec says is still the judge's and the agent's judgment.
"""
import json
from pathlib import Path
import re
import subprocess

import scope_check
from run_judging import MAX_FILES
from workflow_schema import proof
from verify import run_check

TIMEOUT = 900
"""Seconds one run of the proof's test may take; the verifier gives a whole check the same."""

TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|e2e|specs?)(/|$)|\.(test|spec)\.|(^|/)test_[^/]*$|_test\.[^/.]+$")
"""A path that holds tests, by the conventions of the languages the pipeline builds in."""


def is_test(path):
    """Whether a changed file is a test: those do not count toward the size a fix may have."""
    return bool(TEST_PATH.search(path))


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)


def prompt(fault, *, branch, head, plan_rel, base, result_file, patch_file, lint, rules, co_tenancy):
    """What the Fixer of one fault is told.

    @param fault - the fault as faults.json holds it
    @param rules - the repo's code rules for a repair, or an empty string
    """
    told = [
        f"Fix one fault on branch {branch}, at commit {head}. Plan: {plan_rel}. Reviewers reported it, and a "
        f"judge read the code and found it real. A script will prove your fix after you stop: it does not take "
        f"your word for it.",
        f"The fault ({', '.join(fault['ids'])}), in {fault['file']}:\n{fault['summary']}",
        f"What the judge found: {fault['why']}\nWhere the judge read it: {', '.join(fault['checked'])}"
        + (f"\nThe rule in the spec: {fault['spec_ref']}" if fault.get("spec_ref") else ""),
        f"The reviewer's evidence: {fault['evidence']}" if fault.get("evidence") else "",
        f"The reviewer's suggested fix (a suggestion, not an instruction): {fault['suggested_fix']}"
        if fault.get("suggested_fix") else "",
        f"Proof ({proof(fault['proof'])}): {fault['proof_how']}",
    ]
    command = ("`test_command` is one shell command, run from the repository root, that runs this test and "
               "nothing else, starts whatever the test needs, and exits non-zero when the test fails.")
    if proof(fault["proof"]) == "regression_test":
        told += [
            "Do it in this order:\n"
            "1. Write the test described above. Run it: it must fail on today's code, for the reason the fault "
            "gives. Commit the test alone, in a commit that changes only test files (`test(...)`).\n"
            "2. Fix the fault in the code. Do not weaken the test to make it pass. Run it: it must pass. "
            "Commit the fix (`fix(...)`).\n"
            f"3. Write to {result_file} the JSON {{\"test_command\": \"...\"}}. {command}",
            "The script then takes your fix commit out, runs the command and expects it to fail; puts the fix "
            "back and expects it to pass."]
    else:
        told += [
            "The fault is in a test, so the fix is the repaired test. Do it in this order:\n"
            "1. Repair the test and commit it (`test(...)`).\n"
            f"2. Write to {patch_file} a patch, in `git diff` form against your commit, that breaks the "
            "behaviour the test guards, as described above. Do not commit the patch and do not leave it "
            "applied. Check it yourself: with the patch applied the repaired test must fail, and without it "
            "pass.\n"
            f"3. Write to {result_file} the JSON {{\"test_command\": \"...\"}}. {command}",
            "The script then applies your patch, runs the command and expects it to fail; removes the patch "
            "and expects it to pass."]
    told += [
        (f"It also runs lint (`{lint}`), which must pass. " if lint else "")
        + f"Change at most {MAX_FILES} files that are not tests. Do not edit the plan, the PRD or a task file, "
        "and commit nothing under docs/runs/. A failed proof sends the fault to the engineer. "
        "The runner removes your commits only if it can do so safely.",
        f"If the fault is not as described, or you cannot write a test that fails first, commit nothing and "
        f"write to {result_file} the JSON {{\"cannot\": \"<why, in a sentence>\"}}. That is a good outcome: "
        f"an honest \"cannot\" is worth more than a fix nobody can prove.",
        co_tenancy, rules,
        f"End the fix commit's message with the trailer `Base-SHA: {base}`. Leave no uncommitted change. "
        f"Reply with one line.",
    ]
    return "\n\n".join(part for part in told if part) + "\n"


def prove(root, head, fault, result_file, patch_file, lint):
    """Holds the fix of one fault to its proof; returns whether it stands and one sentence on why.

    @param head - the commit the branch was at before the Fixer started
    @returns (proved, note); a proved fix's note starts `fix committed <sha>`, the form the Issue Log reads
    """
    if checked(root, "status", "--porcelain", "--untracked-files=no"):
        return False, "the Fixer left uncommitted changes"
    branch = checked(root, "symbolic-ref", "HEAD")
    tip = checked(root, "rev-parse", "HEAD")
    try:
        result = json.loads(Path(result_file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        result = {}
    result = result if isinstance(result, dict) else {}
    commits = checked(root, "rev-list", "--reverse", f"{head}..{tip}").split()
    if not commits:
        return False, "the Fixer committed nothing. See its local result file."
    test = result.get("test_command")
    if not isinstance(test, str) or not test.strip():
        return False, "the Fixer named no test command"
    changed = checked(root, "diff", "--no-renames", "--name-only", "-z", head, tip).split("\0")
    code = [path for path in changed if path and not is_test(path)]
    if len(code) > MAX_FILES:
        return False, f"the fix changes {len(code)} files that are not tests, more than {MAX_FILES}"
    if proof(fault["proof"]) == "regression_test":
        first = checked(root, "diff", "--no-renames", "--name-only", "-z", head, commits[0]).split("\0")
        if len(commits) < 2 or not first[0] or not all(is_test(path) for path in first if path):
            return False, "the Fixer did not commit the test alone before the fix"
        patch = subprocess.run(["git", "diff", "--binary", "--no-ext-diff", "--no-textconv", tip, commits[0]],
                               cwd=root, capture_output=True, check=True).stdout
    else:
        try:
            patch = Path(patch_file).read_bytes()
        except OSError:
            patch = b""

    def apply(*options):
        return subprocess.run(["git", "apply", "--index", *options], input=patch, cwd=root,
                              capture_output=True).returncode == 0

    # Reverse only our own patch. Never reset the tree to clean up a proof.
    if not patch or not apply():
        return False, "the patch that breaks the guarded behaviour is missing or does not apply"
    tree = checked(root, "write-tree")
    try:
        without = run_check(root, "proof", test, 0, TIMEOUT)
    finally:
        if (checked(root, "symbolic-ref", "HEAD") != branch or checked(root, "rev-parse", "HEAD") != tip
                or checked(root, "write-tree") != tree or not apply("--reverse")):
            raise ValueError("proof changes could not be safely reversed")
    if without["exit_code"] == 124:
        return False, "proof test timed out"
    if without["status"] == "passed":
        return False, "the test passes without the fix, so it does not prove the fix"
    after = run_check(root, "proof", test, 0, TIMEOUT)
    if after["status"] != "passed":
        return False, f"proof test still fails with the fix (exit {after['exit_code']})"
    if lint and run_check(root, "lint", lint, 0, TIMEOUT)["status"] != "passed":
        return False, "lint fails with the fix"
    sha = checked(root, "rev-parse", "--short", "HEAD")
    return True, f"fix committed {sha}; proof test fails without it and passes with it"


def checked(root, *args):
    done = git(root, *args)
    if done.returncode:
        raise ValueError(f"git {args[0]} failed")
    return done.stdout.rstrip("\n")


def clean_branch(root, branch):
    if not branch or checked(root, "branch", "--show-current") != branch:
        raise ValueError("the Fixer branch changed")
    if checked(root, "status", "--porcelain", "--untracked-files=no"):
        raise ValueError("tracked files have uncommitted changes")


class FixScopeError(ValueError):
    """Raised when a clean, linear Fixer commit touches files outside its allowed write_scope."""


def test_in_scope_dir(scopes, path):
    """Allow a Fixer to add or update a sibling test file inside any directory already in its write_scope."""
    if not is_test(path):
        return False
    parent = Path(path).parent.as_posix()
    for scope in scopes:
        if scope_check.owns(scope, path):
            return True
        if not re.search(r"[*?]", scope):
            scope_dir = Path(scope).parent.as_posix() if "." in Path(scope).name else scope.rstrip("/")
            if parent == scope_dir or parent.startswith(scope_dir.rstrip("/") + "/"):
                return True
    return False


def verify_snapshot(root, snapshot, head, tip, *, current=None):
    """Require a clean start and a linear series of in-scope commits on the recorded branch."""
    if (not isinstance(snapshot, dict) or not head or snapshot.get("head") != head
            or snapshot.get("clean") is not True or not snapshot.get("branch")
            or not isinstance(snapshot.get("before"), dict) or not isinstance(snapshot.get("paths"), list)
            or not all(isinstance(p, str) for p in snapshot["paths"])):
        raise ValueError("missing or inconsistent Fixer starting state")
    clean_branch(root, snapshot["branch"])
    if checked(root, "rev-parse", "HEAD") != (current or tip):
        raise ValueError("HEAD changed during verification")
    checked(root, "merge-base", "--is-ancestor", head, tip)
    if checked(root, "rev-list", "--merges", f"{head}..{tip}"):
        raise ValueError("the Fixer history contains a merge")
    before = {path: stamp for path, stamp in snapshot["before"].items() if not scope_check.is_skill_bytecode(path)}
    untracked = [path for path in checked(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0")
                 if path and not scope_check.is_skill_bytecode(path)]
    if (set(untracked) != set(before) or any(
            not stamp or scope_check.file_stamp(root, path) != stamp for path, stamp in before.items())):
        raise ValueError("untracked files changed during the fix")
    changed = checked(root, "log", "--no-renames", "--name-only", "--format=", "-z", f"{head}..{tip}", "--")
    outside = [path for path in filter(None, changed.split("\0"))
               if not any(scope_check.owns(scope, path) for scope in snapshot["paths"])
               and not test_in_scope_dir(snapshot["paths"], path)]
    if outside:
        raise FixScopeError("a commit changed files outside the Fixer's write_scope: " + ", ".join(sorted(set(outside))))


def undo(root, series):
    """Verify the whole series before moving the branch, even after final checks."""
    tip = series[-1][2]
    previous = head = series[0][1]
    for snapshot, start, end in series:
        if previous != start or not end:
            raise ValueError("the Fixer commits are not contiguous")
        verify_snapshot(root, snapshot, start, end, current=tip)
        previous = end
    if tip != head:
        checked(root, "reset", "--keep", head)
