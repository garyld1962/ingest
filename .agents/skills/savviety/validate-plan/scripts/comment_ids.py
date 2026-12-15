#!/usr/bin/env python3
"""List the plan and requirement ids that sit in comments.

    comment_ids.py --plan <plan folder or file> [--since <commit>] [--stats] [paths...]

A comment that says "Serves FR-13" tells a later reader nothing they can use
without the plan open, so the Documentation Standards forbid it. An agent
asked to notice every such id misses some; this script finds them the same
way each time, for the Documentation pass, its re-check, and for comparing
one run's code with another's.

It is a diagnostic: it prints what it finds and exits 0 either way. Exit 2
means it could not start (a plan it cannot read, a commit git does not know).
It changes no file and starts nothing but git.

Which tokens are ids is read from the project, not fixed here, because each
project names its own. A prefix is an id family when the plan folder or the
folder of the plan's source_prd uses it with at least two different numbers;
`SHA-256` alone is then not an id and `FR-1`, `FR-2` make `FR-99` one. The
hyphen is optional, so `F4` and `F14` make `F` a family too. "story
<n>" and "task <n>" always count.

Comments are found with a scanner of this file's own. verify.py reads the
same languages but returns the code with the comments gone and the layout
collapsed, which cannot say what line a comment is on. The two share the
extension tables so they cannot disagree about which files they read.
"""
import argparse
import ast
import io
import json
import re
import subprocess
import sys
import tokenize
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify import C_LIKE, HASH  # noqa: E402

# The hyphen is optional because some projects number without one (`F14` for
# an ontology fact); the two-number rule below keeps `H2` or `V8` out.
TOKEN = re.compile(r"(?<![A-Za-z0-9_])([A-Z]{1,4})-?(\d+)[a-z]?(?![A-Za-z0-9])")
WORDED = re.compile(r"(?<![A-Za-z0-9_])(?:story|task)\s+\d+(?![A-Za-z0-9])", re.IGNORECASE)
DECISION_PATH = re.compile(r"docs/decisions/\S+")


def git(root, *args):
    done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    if done.returncode:
        raise ValueError(done.stderr.strip() or f"git {args[0]} failed")
    return done.stdout


def families(root, plan):
    """The id prefixes this project uses, from its plan and requirements."""
    plan = Path(plan)
    if not plan.is_absolute():
        plan = root / plan
    if plan.is_dir():
        index, files = plan / "plan.md", sorted(plan.rglob("*.md"))
    else:
        index, files = plan, [plan]
    try:
        head = index.read_text()
    except OSError as error:
        raise ValueError(f"cannot read the plan at {index}: {error.strerror}")
    source = re.search(r"(?m)^source_prd:\s*(\S+)\s*$", head)
    if source:
        folder = (root / source.group(1)).parent
        if folder.is_dir():
            files += sorted(folder.glob("*.md"))
    numbers = {}
    for path in files:
        try:
            text = path.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        for prefix, number in TOKEN.findall(text):
            numbers.setdefault(prefix, set()).add(number)
    return sorted(prefix for prefix, seen in numbers.items() if len(seen) >= 2)


def scan(text, line, block, quotes, after_space=False):
    """For each line number, the comment text on it and whether it also holds code.

    The marks and the string rule are verify.py's `without_comments`, read the
    other way round: what that function drops is what this one keeps.
    """
    comment, code = {}, set()
    row, i = 1, 0

    def keep(chunk, into_comment):
        nonlocal row
        for n, part in enumerate(chunk.split("\n")):
            if n:
                row += 1
            if into_comment:
                comment[row] = comment.get(row, "") + part
            elif part.strip():
                code.add(row)

    while i < len(text):
        ch = text[i]
        if ch in quotes:
            j = i + 1
            while j < len(text) and text[j] != ch:
                j += 2 if text[j] == "\\" else 1
            keep(text[i:j + 1], False)
            i = j + 1
        elif block and text.startswith(block[0], i):
            end = text.find(block[1], i + len(block[0]))
            end = len(text) if end < 0 else end + len(block[1])
            keep(text[i:end], True)
            i = end
        elif text.startswith(line, i) and (not after_space or i == 0 or text[i - 1].isspace()):
            end = text.find("\n", i)
            end = len(text) if end < 0 else end
            keep(text[i:end], True)
            i = end
        else:
            keep(ch, False)
            i += 1
    return comment, code


def python_comments(text):
    """`#` comments and docstrings of a Python file, by line.

    A docstring is a statement that is only a string, the same test verify.py
    uses to leave it out of the code.
    """
    comment, code = {}, set()
    rows = text.split("\n")
    doc_rows = set()
    for node in ast.walk(ast.parse(text)):
        for field in ("body", "orelse", "finalbody"):
            stmts = getattr(node, field, None)
            # A lambda and a conditional expression also have a `body`, and it is one expression, not a list.
            for stmt in stmts if isinstance(stmts, list) else []:
                if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) \
                        and isinstance(stmt.value.value, str):
                    for row in range(stmt.lineno, stmt.end_lineno + 1):
                        doc_rows.add(row)
                        comment[row] = rows[row - 1]
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        row = tok.start[0]
        if tok.type == tokenize.COMMENT:
            comment[row] = comment.get(row, "") + tok.string
        elif tok.type not in (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
                              tokenize.ENDMARKER) and row not in doc_rows:
            for covered in range(row, tok.end[0] + 1):
                code.add(covered)
    return comment, code


def comments_of(path, text):
    """(comment text by line, lines that hold code), or None for a file type that cannot be read."""
    kind = Path(path).suffix.lstrip(".").lower()
    try:
        if kind == "py":
            return python_comments(text)
        if kind in C_LIKE:
            return scan(text, "//", ("/*", "*/"), "\"'`")
        if kind == "sql":
            return scan(text, "--", ("/*", "*/"), "\"'")
        if kind in HASH:
            return scan(text, "#", None, "\"'", after_space=True)
    except (SyntaxError, tokenize.TokenError):
        return None
    return None


def ids_in(comment, prefixes, in_code=()):
    """The ids in one line's comment text, in order.

    A token written without a hyphen that the code itself uses is a name of the
    program, not of the plan: a comment may say that a trigger raises `PL003`
    when the SQL beside it does. A hyphenated id counts wherever else it
    appears, because a test's title may rightly carry its case id.
    """
    text = DECISION_PATH.sub(lambda m: " " * len(m.group(0)), comment)
    found = [(m.start(), m.group(0)) for m in WORDED.finditer(text)]
    found += [(m.start(), m.group(0)) for m in TOKEN.finditer(text)
              if m.group(1) in prefixes and not ("-" not in m.group(0) and m.group(0) in in_code)]
    return [word for _, word in sorted(found)]


def changed_lines(root, since, path):
    """The line numbers of `path` that the commits after `since` added or changed."""
    rows = set()
    for line in git(root, "diff", "-U0", since, "HEAD", "--", path).splitlines():
        hunk = re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", line)
        if hunk:
            start, count = int(hunk.group(1)), int(hunk.group(2) or 1)
            rows.update(range(start, start + count))
    return rows


def code_tokens(path, text, code):
    """The id-shaped tokens on the lines of a file that hold code."""
    rows = text.split("\n")
    return {m.group(0) for row in code if row <= len(rows) for m in TOKEN.finditer(rows[row - 1])}


def survey(root, plan, since=None, paths=()):
    """Every id in comment text, with the counts `--stats` prints.

    Returns {"ids": [{"file", "line", "id"}], "stats": {folder: {...}}, "skipped": [paths]}.
    """
    prefixes = families(root, plan)
    if paths:
        files = list(paths)
    elif since:
        files = git(root, "diff", "--name-only", "--no-renames", "--diff-filter=AM", since, "HEAD").splitlines()
    else:
        files = git(root, "ls-files").splitlines()
    ids, stats, skipped, read_files, in_code = [], {}, [], [], set()
    for path in sorted(files):
        try:
            text = (root / path).read_text()
        except (OSError, UnicodeDecodeError):
            skipped.append(path)
            continue
        read = comments_of(path, text)
        if read is None:
            skipped.append(path)
            continue
        comment, code = read
        in_code |= code_tokens(path, text, code)
        read_files.append((path, text, comment, code))
    # The program's own names come from the whole repository, not only the
    # files being listed: a change to one file may mention an error code that
    # an unchanged migration raises.
    if since or paths:
        for path in sorted(set(git(root, "ls-files").splitlines()) - set(files)):
            try:
                text = (root / path).read_text()
            except (OSError, UnicodeDecodeError):
                continue
            read = comments_of(path, text)
            if read is not None:
                in_code |= code_tokens(path, text, read[1])
    for path, text, comment, code in read_files:
        only = changed_lines(root, since, path) if since else None
        folder = path.split("/", 1)[0] if "/" in path else "."
        entry = stats.setdefault(folder, {"comment_lines": 0, "lines": 0, "ids": 0})
        entry["lines"] += len(text.splitlines())
        entry["comment_lines"] += sum(1 for row, body in comment.items() if body.strip() and row not in code)
        for row in sorted(comment):
            if only is not None and row not in only:
                continue
            for word in ids_in(comment[row], prefixes, in_code):
                ids.append({"file": path, "line": row, "id": word})
                entry["ids"] += 1
    return {"families": prefixes, "ids": ids, "stats": stats, "skipped": skipped}


def main(argv=None):
    parser = argparse.ArgumentParser(description="List the plan and requirement ids that sit in comments.")
    parser.add_argument("--plan", required=True, help="the plan folder or plan file")
    parser.add_argument("--since", metavar="COMMIT", help="read only what changed from this commit to HEAD")
    parser.add_argument("--stats", action="store_true", help="also print comment and line counts per folder")
    parser.add_argument("--json", action="store_true", help="print the whole result as JSON")
    parser.add_argument("paths", nargs="*")
    args = parser.parse_args(argv)
    try:
        root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").strip())
        if args.since:
            git(root, "rev-parse", "--verify", "--quiet", f"{args.since}^{{commit}}")
        found = survey(root, args.plan, args.since, args.paths)
    except ValueError as error:
        print(f"comment_ids: {error}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(found, indent=2, sort_keys=True))
        return 0
    for hit in found["ids"]:
        print(f"{hit['file']}:{hit['line']}: {hit['id']}")
    if args.stats:
        for folder, entry in sorted(found["stats"].items()):
            print(f"stats {folder}: comment_lines={entry['comment_lines']} lines={entry['lines']} ids={entry['ids']}")
        print(f"stats skipped: {len(found['skipped'])} files of a type that cannot be read")
    return 0


if __name__ == "__main__":
    sys.exit(main())
