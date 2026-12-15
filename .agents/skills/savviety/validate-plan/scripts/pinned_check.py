#!/usr/bin/env python3
"""Refuse a plan whose acceptance checks compare files with a commit they no longer match.

Usage: pinned_check.py --plan <plan-folder-or-file>

Run from the repository root before a plan run starts. A task can hold a
check such as `git diff --quiet f170cbe -- docs/prds`: the files must still be
what that commit holds when the task is checked. When the files were changed
after the plan was written, by a new version of the spec for one, the check
names a commit that is out of date and fails only at the end of a run that
took hours. This script runs each such comparison now.

Only a comparison with a commit given as a hash is read. One with `HEAD`, a
branch or no commit says nothing about a fixed version, so it is left to the
run. A task that is meant to change the files it pins cannot pass its own
check, so the script does not allow for one.

Exit 0: every pinned path matches its commit, or the plan pins none. Exit 1:
at least one does not; each is printed with its task. Exit 2: the check could
not run, or a check names a commit the repository does not have.
"""
import argparse
from pathlib import Path
import re
import shlex
import subprocess
import sys

from validate_plan import parse_plan

PINNED = re.compile(r"git diff --quiet\s+([0-9a-f]{7,40})\s+--\s+([^`&;|]+)")
"""A comparison of paths with a commit named by its hash, as an acceptance check writes it."""


def git(*args):
    """Runs git in the working directory and returns the finished process."""
    return subprocess.run(["git", *args], capture_output=True, text=True)


def main():
    parser = argparse.ArgumentParser(description="Check the plan's pinned paths against the commits they name.")
    parser.add_argument("--plan", required=True, type=Path)
    args = parser.parse_args()
    try:
        tasks = parse_plan(args.plan)["tasks"]
    except (OSError, UnicodeError, ValueError, KeyError) as exc:
        print(f"pinned_check: cannot read the plan {args.plan}: {exc}")
        return 2
    pinned = [(task["id"], commit, shlex.split(paths))
              for task in tasks for line in task["acceptance"] for commit, paths in PINNED.findall(line)]
    unknown, differing = [], []
    for task, commit, paths in pinned:
        if git("rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}").returncode:
            unknown.append(f"- Task {task}: the repository has no commit {commit}")
            continue
        changed = git("diff", "--name-only", commit, "--", *paths)
        if changed.returncode:
            print(f"pinned_check: git diff failed for Task {task}: {changed.stderr.strip()}")
            return 2
        for path in changed.stdout.splitlines():
            differing.append(f"- Task {task}: {path} differs from {commit}")
    if unknown:
        print("pinned_check: a check names a commit that does not exist:\n" + "\n".join(unknown))
        return 2
    if differing:
        print("Pinned paths that no longer match the commit their check names:\n" + "\n".join(differing))
        return 1
    print(f"Pinned paths match: {len(pinned)} comparison(s) checked.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
