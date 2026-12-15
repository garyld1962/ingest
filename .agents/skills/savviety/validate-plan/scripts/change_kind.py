#!/usr/bin/env python3
"""Assign each changed file one Change Kind: `skill prose`, `code` or `other`.

Usage: change_kind.py --instructions <instruction-file> <path>...
       change_kind.py --instructions <instruction-file> --base <commit>

With --base the script lists the files changed since that commit itself and
prints one JSON object for a run script: the files, each file's Change Kind,
each file's Documentation Standard, and a checksum of all three (FNV-1a over
canonical JSON), so the run script can tell that the agent relaying the output
changed nothing.

A path is `skill prose` when it matches a `skill_prose_paths` glob in the
instruction file's `## Commands` section and no glob that starts with `!`,
otherwise `code` when its extension is in CODE_EXTENSIONS, otherwise `other`.
Without `skill_prose_paths`, no path is `skill prose`.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from doc_standard import normalise, standard_for

CODE_EXTENSIONS = frozenset({
    "cs", "ts", "tsx", "js", "jsx", "mjs", "cjs", "py", "rs", "go", "java",
    "kt", "swift", "rb", "php", "c", "h", "cpp", "hpp", "sh", "sql",
})


FENCE = re.compile(r"(`{3,}|~{3,})")
ITEM = re.compile(r"""\s*-\s+(?:"([^"]*)"|'([^']*)'|(.*?))\s*(?:\s#.*)?$""")
INLINE_ITEM = re.compile(r""""([^"]*)"|'([^']*)'|([^,\s]+)""")


def read_globs(text):
    """Return the `skill_prose_paths` items, or None when the key is absent.

    A fence outside `## Commands` hides its content; a fence inside the section
    is read through, because repos often wrap the section body in one. A
    column-0 `# text` line inside the section is a YAML comment unless blank
    lines surround it, in which case it is a level-1 heading and ends the section.
    """
    globs = None
    in_commands = False
    in_key = False
    after_blank = False
    fence = None
    lines = text.splitlines()
    for index, line in enumerate(lines):
        stripped = line.strip()
        mark = FENCE.match(stripped)
        if fence:
            if mark and mark.group(1)[0] == fence[0] and len(mark.group(1)) >= len(fence) \
                    and stripped == mark.group(1):
                fence = None
                continue
            if not in_commands:
                continue
        elif mark:
            fence = mark.group(1)
            continue
        elif re.match(r"##\s", line):
            in_commands = bool(re.fullmatch(r"##\s+Commands", stripped))
            in_key = False
            continue
        elif re.match(r"#\s", line):
            before = index == 0 or not lines[index - 1].strip()
            after = index + 1 == len(lines) or not lines[index + 1].strip()
            if before and after or not in_commands:
                in_commands = in_key = False
            continue
        if not in_commands:
            continue
        if not stripped:
            after_blank = True
            continue
        blank_before, after_blank = after_blank, False
        key = re.match(r"skill_prose_paths:(.*)$", line)
        if key:
            globs = [] if globs is None else globs
            value = re.sub(r"(^|\s)#.*$", "", key.group(1)).strip()
            in_key = not value
            if value.startswith("[") and value.endswith("]"):
                globs += [a or b or c for a, b, c in INLINE_ITEM.findall(value[1:-1])]
            continue
        if in_key:
            if stripped.startswith("#"):
                continue
            item = ITEM.match(line)
            # An unindented bullet after a blank line is prose, not a list item.
            if item and not (blank_before and not line[:1].isspace()):
                globs.append(next(g for g in item.groups() if g is not None))
            else:
                in_key = False
    return globs


def glob_to_regex(glob):
    glob = re.sub(r"(?:\*\*/){2,}", "**/", glob)
    out = []
    i = 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        elif glob[i] == "*":
            out.append("[^/]*")
            i += 1
        elif glob[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(glob[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def classify(path, patterns, excluded=()):
    norm = path.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    if any(p.match(norm) for p in patterns) and not any(p.match(norm) for p in excluded):
        return "skill prose"
    name = norm.rsplit("/", 1)[-1]
    if "." in name and name.rsplit(".", 1)[-1].lower() in CODE_EXTENSIONS:
        return "code"
    return "other"


def fnv1a(data):
    value = 0x811C9DC5
    for byte in data:
        value = ((value ^ byte) * 0x01000193) & 0xFFFFFFFF
    return f"{value:08x}"


def main():
    parser = argparse.ArgumentParser(description="Classify changed files by Change Kind.")
    parser.add_argument("--instructions", required=True)
    parser.add_argument("--base", help="list the files changed since this commit and print the checked JSON")
    parser.add_argument("paths", nargs="*")
    args = parser.parse_args()
    if bool(args.base) == bool(args.paths):
        parser.error("give either --base <commit> or one or more paths")

    try:
        text = Path(args.instructions).read_text(encoding="utf-8-sig")
    except OSError as exc:
        print(f"change_kind: cannot read instruction file {args.instructions}: {exc}", file=sys.stderr)
        return 1
    except UnicodeDecodeError as exc:
        print(f"change_kind: instruction file {args.instructions} is not valid UTF-8: {exc}", file=sys.stderr)
        return 1

    globs = read_globs(text)
    if globs is not None and not any(g and not g.startswith("!") for g in globs):
        print(f"change_kind: warning: skill_prose_paths in {args.instructions} lists no globs; "
              "no file is skill prose", file=sys.stderr)
    globs = [g for g in globs or [] if g.lstrip("!")]
    patterns = [glob_to_regex(g) for g in globs if not g.startswith("!")]
    excluded = [glob_to_regex(g[1:]) for g in globs if g.startswith("!")]
    if args.base:
        diff = subprocess.run(["git", "diff", "--name-only", f"{args.base}..HEAD"], capture_output=True, text=True)
        if diff.returncode != 0:
            print(f"change_kind: git diff {args.base}..HEAD failed: {diff.stderr.strip()}", file=sys.stderr)
            return 1
        files = [line for line in diff.stdout.splitlines() if line]
        content = {"files": files,
                   "kinds": [{"path": p, "kind": classify(p, patterns, excluded)} for p in files],
                   "standards": [{"path": p, "standard": standard_for(normalise(p))} for p in files]}
        canonical = json.dumps(content, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
        print(json.dumps({**content, "fnv": fnv1a(canonical.encode("ascii"))}))
        return 0
    print(json.dumps({p: classify(p, patterns, excluded) for p in args.paths}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
