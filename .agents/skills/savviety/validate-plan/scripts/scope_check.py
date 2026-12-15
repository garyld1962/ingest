#!/usr/bin/env python3
"""Refuse a branch that changes a code file outside every task's write scope.

Usage: scope_check.py --plan <plan-file> --base <commit> --instructions <instruction-file>

Run from the repository root before a plan run starts. The script lists the
files changed in <commit>..HEAD, keeps those whose Change Kind is `code` (as
change_kind.py assigns it), and names each one that no task's `write_scope`
entry owns.

A write-scope entry owns a path the way the run script reads it: an entry with
no wildcard is that file or a folder prefix; in a glob `**` spans folders, and
`*` and `?` stay within one.

Exit 0: every changed code file is inside a write scope. Exit 1: at least one
is not; each is printed. Exit 2: the check could not run.
"""
import argparse
from pathlib import Path
import re
import subprocess
import sys

sys.dont_write_bytecode = True

from change_kind import classify, glob_to_regex, read_globs
from validate_plan import parse_plan

SKILL_PREFIXES = (".agents/skills/", ".claude/skills/", ".github/skills/")


def is_skill_bytecode(path):
    """Ignore Python bytecode emitted by Savviety's own installed scripts in non-Python target repos."""
    return path.startswith(SKILL_PREFIXES) and ("/__pycache__/" in path or path.endswith(".pyc"))


def owns(entry, path):
    """Whether one write-scope entry owns a path."""
    if not re.search(r"[*?]", entry):
        return path == entry or path.startswith(entry.rstrip("/") + "/")
    pattern = re.escape(entry).replace(r"\*\*/", "(?:.*/)?").replace(r"\*\*", ".*")
    pattern = pattern.replace(r"\*", "[^/]*").replace(r"\?", "[^/]")
    return re.fullmatch(pattern, path) is not None


def file_stamp(root, path):
    """Recognize unchanged, pre-existing untracked files without reading their contents."""
    try:
        info = (root / path).lstat()
        return [info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]
    except OSError:
        return None


def snapshot(root, scopes, untracked):
    """Freeze the assigned globs and distinguish the engineer's files from new ones."""
    return {"paths": scopes, "before": {path: file_stamp(root, path) for path in untracked}}


def changed_paths(root, base, before=None):
    """Include both sides of renames, uncommitted edits and non-ignored new files."""
    paths, untracked = set(), set()
    for args in (("diff", "--name-only", "--no-renames", "-z", f"{base}..HEAD", "--"),
                 ("diff", "--name-only", "--no-renames", "-z", "HEAD", "--"),
                 ("ls-files", "--others", "--exclude-standard", "-z")):
        result = subprocess.run(["git", *args], cwd=root, capture_output=True)
        if result.returncode:
            raise ValueError(f"write_scope check failed: {result.stderr.decode(errors='replace').strip()}")
        for raw in result.stdout.split(b"\0"):
            if not raw:
                continue
            path = raw.decode()
            if args[0] == "ls-files":
                if not is_skill_bytecode(path):
                    untracked.add(path)
            else:
                paths.add(path)
    initial = before or {}
    for path in untracked | initial.keys():
        if path not in untracked or not initial.get(path) or initial[path] != file_stamp(root, path):
            paths.add(path)
    return sorted(paths)


def require_scope(root, base, scopes, before=None):
    """Fail closed before acceptance, proof or ledger writes. All file types count."""
    outside = [p for p in changed_paths(root, base, before) if not any(owns(s, p) for s in scopes)]
    if outside:
        raise ValueError("Outside write_scope. Restore these paths to their pre-Task state before retrying:\n"
                         + "\n".join(f"- {p}" for p in outside))


def main():
    parser = argparse.ArgumentParser(description="Check changed code files against the plan's write scopes.")
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--base", required=True, help="the baseSha the run will launch with")
    parser.add_argument("--instructions", required=True, help="the file whose ## Commands lists skill_prose_paths")
    args = parser.parse_args()

    try:
        # The scope check reads the plan for its write scopes; the milestone rule is the launch check's (FR-56).
        plan = parse_plan(args.plan, milestone_every=sys.maxsize)
        text = Path(args.instructions).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"scope_check: cannot read the plan or the instruction file: {exc}", file=sys.stderr)
        return 2
    scopes = [scope for task in plan["tasks"] for scope in task["write_scope"]]
    if not scopes:
        print(f"scope_check: {args.plan} has no task write scope: " + "; ".join(plan["errors"]), file=sys.stderr)
        return 2

    diff = subprocess.run(["git", "diff", "--name-only", "--no-renames", "-z", f"{args.base}..HEAD", "--"],
                          capture_output=True, text=True)
    if diff.returncode != 0:
        print(f"scope_check: git diff {args.base}..HEAD failed: {diff.stderr.strip()}", file=sys.stderr)
        return 2

    globs = [g for g in read_globs(text) or [] if g.lstrip("!")]
    patterns = [glob_to_regex(g) for g in globs if not g.startswith("!")]
    excluded = [glob_to_regex(g[1:]) for g in globs if g.startswith("!")]
    code = [p for p in diff.stdout.split("\0") if p and classify(p, patterns, excluded) == "code"]
    unowned = [p for p in code if not any(owns(scope, p) for scope in scopes)]
    if unowned:
        print(f"FAIL: {len(unowned)} changed code file(s) since {args.base} are outside every task's write scope:\n"
              + "\n".join(f"- {p}" for p in unowned))
        return 1
    print(f"Scope check passed: {len(code)} changed code file(s) since {args.base}, "
          "each inside a task's write scope.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
