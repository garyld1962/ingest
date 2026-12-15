#!/usr/bin/env python3
"""Count how far a repo's TypeScript follows the generated-code rules.

    code_shape.py [--repo <dir>] [--since <commit>] [--rule-paths <dir> ...] [--exclude <glob> ...]

The run script tells Implementers the rules only when the repo sets
`code_rules: on` or `copy_plumbing: on`. This script is how a run with the rules is compared
with a run without them: it prints one JSON object of counts, and the same
counts from two runs of one plan show what the rules changed.

The counts, by rule:

    1  `copies.in_rule_paths`: lines of a copied block inside `--rule-paths`,
       the folders that hold the product rules. The rule asks for none.
    2  `copies.elsewhere`: the same count for the rest. The rule allows these.
    3  `functions`: how long top-level functions are, and `short_single_use`,
       the ones of three lines or fewer that one place calls.
       `named_in_more_than_one_file` lists the helpers written more than
       once, exported or not: copied plumbing by rule 2, a fault by rule 1
       when the helper is a product rule.
    4  `mutable_declarations`: `let` and `var`.
    5  `not_plain`: a class that extends anything but an Error, a decorator,
       and `Proxy`, `Reflect` or `eval`.
    6  `exported_names`: the names exported from more than one file.
    7  `type_escapes`: `any`, an `as` cast that is not `as const`, and a
       non-null `!`.
    9  `boundary_edits`: with `--since`, each commit that changed or deleted a
       test or a migration an earlier commit of the range added.

It counts and never judges: no count fails anything, and what number is too
many is for whoever compares the runs to say.

The files are the `.ts` and `.tsx` files git tracks, less declaration files
and `--exclude`. They are read with regular expressions after comments and
string contents are blanked, as :mod:`symbols` reads them, so the script
needs nothing a repo may not have installed. That reads ordinary code and not
every corner of the grammar. A count may be a little off; it is off the same
way on every run, which is what a comparison needs.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import fnmatch
import json
from pathlib import Path
import re
import statistics
import subprocess
import sys

FRAMEWORK_NAMES = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "default", "metadata",
                   "config", "dynamic", "revalidate", "runtime", "generateMetadata", "proxy", "middleware"}
"""Names a framework dictates, so the same one in two files breaks no rule."""
COPY_WINDOW = 6
"""The number of lines in a row that must match for a block to count as copied.

Shorter, and two unrelated calls with the same arguments count; longer, and a
copied helper of a few lines is missed.
"""
BOUNDARY = re.compile(r"(^|/)(tests?|__tests__|migrations)/|\.(test|spec)\.[cm]?[jt]sx?$")
"""A path that holds a test or a migration: what a later commit should leave alone."""


def blank(source):
    """The source with comments, string contents and regular expressions replaced by spaces.

    Line breaks stay, so a position in the result is the same line of the
    file. The code inside a template's `${...}` is kept: it is code.
    """
    out = []
    i, n = 0, len(source)
    template_depth = []
    last = ""
    def spaces(text):
        return "".join("\n" if c == "\n" else " " for c in text)
    while i < n:
        c = source[i]
        two = source[i:i + 2]
        if two == "//":
            j = source.find("\n", i)
            j = n if j < 0 else j
            out.append(spaces(source[i:j]))
            i = j
        elif two == "/*":
            j = source.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append(spaces(source[i:j]))
            i = j
        elif c in "'\"":
            j = i + 1
            while j < n and source[j] != c and source[j] != "\n":
                j += 2 if source[j] == "\\" else 1
            out.append(c + spaces(source[i + 1:j]) + c)
            i = j + 1
            last = c
        elif c == "`" or (c == "}" and template_depth and template_depth[-1] == 0):
            if c == "}":
                template_depth.pop()
            out.append(c)
            j = i + 1
            while j < n and source[j] != "`" and source[j:j + 2] != "${":
                j += 2 if source[j] == "\\" else 1
            out.append(spaces(source[i + 1:j]))
            if source[j:j + 2] == "${":
                out.append("${")
                template_depth.append(0)
                i = j + 2
            else:
                out.append("`")
                i = j + 1
            last = "`"
        elif c == "/" and last in "(,=:[!&|?{};" + "\n" and source[i + 1:i + 2] not in ("", " ", "\n"):
            # A slash where a value may start opens a regular expression.
            j = i + 1
            in_class = False
            while j < n and source[j] != "\n" and (in_class or source[j] != "/"):
                in_class = source[j] == "[" or (in_class and source[j] != "]")
                j += 2 if source[j] == "\\" else 1
            out.append("/" + spaces(source[i + 1:j]) + "/")
            i = j + 1
            last = "/"
        else:
            if template_depth:
                template_depth[-1] += (c == "{") - (c == "}")
            out.append(c)
            if not c.isspace():
                last = c
            elif c == "\n" and last not in ")]}" and not (last.isalnum() or last in "_$'\"`/"):
                last = "\n"
            i += 1
    return "".join(out)


def tracked(repo, excludes):
    """The TypeScript files git tracks under `repo`, less declaration files and the excluded globs."""
    listed = subprocess.run(["git", "-C", str(repo), "ls-files", "-z", "--", "*.ts", "*.tsx"],
                            capture_output=True, text=True, check=True).stdout.split("\0")
    return sorted(p for p in listed
                  if p and not p.endswith(".d.ts") and not any(fnmatch.fnmatch(p, g) for g in excludes))


IMPORTS = re.compile(r"\b(?:import|export)\b(?:\s+type)?\s*(?:\*\s*as\s+\w+|\{[^}]*\})[^;\n]*")
FUNCTION = re.compile(
    r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?function\*?\s+(\w+)|"
    r"^(?:export\s+)?const\s+(\w+)\s*(?::[^=\n]+)?=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*(?::[^=\n]+)?=>", re.M)
EXPORT = re.compile(r"^export\s+(?:declare\s+)?(?:async\s+)?(?:abstract\s+)?"
                    r"(?:function\*?|const|let|class|type|interface|enum)\s+(\w+)", re.M)


def body_lines(code, start):
    """The number of lines from `start` to the end of the statement that opens there.

    The end is the brace that closes the first one opened, or for an arrow
    function with no braces, the end of its line.
    """
    brace = code.find("{", start)
    line_end = code.find("\n", start)
    arrow = code.find("=>", start)
    if brace < 0 or (0 <= arrow < brace and "\n" in code[arrow:brace] and code[arrow + 2:brace].strip()):
        return 1
    depth, i = 0, brace
    while i < len(code):
        depth += (code[i] == "{") - (code[i] == "}")
        if depth == 0:
            return code.count("\n", start, i) + 1
        i += 1
    return code.count("\n", start, line_end if line_end > 0 else len(code)) + 1


def copied_lines(texts):
    """For each path, the line numbers that lie in a block also found somewhere else.

    A block is `COPY_WINDOW` lines in a row, compared with spaces removed.
    Blank lines, imports and lines of punctuation alone are left out first,
    because every file shares those.
    """
    seen = defaultdict(list)
    kept = {}
    for path, text in texts.items():
        lines = [(at, re.sub(r"\s+", "", line)) for at, line in enumerate(text.split("\n"), 1)]
        lines = [(at, line) for at, line in lines
                 if re.search(r"\w", line) and not line.startswith(("import", "exportimport", "from"))]
        kept[path] = lines
        for i in range(len(lines) - COPY_WINDOW + 1):
            seen[tuple(line for _, line in lines[i:i + COPY_WINDOW])].append((path, i))
    copied = defaultdict(set)
    for places in seen.values():
        # The same block twice in a row in one file is one block that overlaps itself.
        apart = [p for k, p in enumerate(places)
                 if not any(q[0] == p[0] and 0 < p[1] - q[1] < COPY_WINDOW for q in places[:k])]
        if len(apart) < 2:
            continue
        for path, i in places:
            copied[path].update(at for at, _ in kept[path][i:i + COPY_WINDOW])
    return copied


def boundary_edits(repo, since):
    """The commits after `since` that changed or deleted a test or migration an earlier one of them added."""
    log = subprocess.run(["git", "-C", str(repo), "log", "--reverse", "--no-renames", "--name-status",
                          "--format=%x00%h%x09%s", f"{since}..HEAD"],
                         capture_output=True, text=True, check=True).stdout
    added = {}
    edits = []
    for entry in log.split("\0")[1:]:
        head, *rows = [line for line in entry.split("\n") if line]
        commit, subject = head.split("\t", 1)
        for row in rows:
            status, path = row.split("\t", 1)
            if not BOUNDARY.search(path):
                continue
            if status == "A":
                added.setdefault(path, commit)
            elif path in added:
                edits.append({"commit": commit, "subject": subject, "path": path, "status": status,
                              "added_by": added[path],
                              "repair": bool(re.match(r"(review|fix)\b", subject))})
    return edits


def measure(repo, since=None, rule_paths=(), excludes=()):
    """The counts for the TypeScript of `repo`, as the module's docstring lists them."""
    paths = tracked(repo, excludes)
    code = {p: blank((repo / p).read_text(encoding="utf-8", errors="replace")) for p in paths}
    # Import and re-export lists are blanked: a name there is neither a use nor a cast.
    plain_code = {p: IMPORTS.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text) for p, text in code.items()}
    words = defaultdict(int)
    for text in plain_code.values():
        for word in re.findall(r"[A-Za-z_$][\w$]*", text):
            words[word] += 1

    exported = defaultdict(set)
    functions = []
    counts = defaultdict(int)
    for path, text in code.items():
        for name in EXPORT.findall(text):
            if name not in FRAMEWORK_NAMES:
                exported[name].add(path)
        for match in FUNCTION.finditer(text):
            name = match.group(1) or match.group(2)
            functions.append({"path": path, "name": name, "lines": body_lines(text, match.start())})
        counts["let_or_var"] += len(re.findall(r"\b(?:let|var)\s+[\w{\[]", text))
        counts["extends_not_error"] += len([base for base in re.findall(r"\bclass\s+\w+[^{]*?\bextends\s+([\w.]+)", text)
                                            if not base.endswith("Error")])
        counts["decorators"] += len(re.findall(r"^\s*@\w+", text, re.M))
        counts["proxy_reflect_eval"] += len(re.findall(r"\b(?:new\s+Proxy|Reflect\.\w+|eval\s*\()", text))
        plain = plain_code[path]
        counts["any"] += len(re.findall(r"(?<![\w.$])any\b(?!\s*[(:.])", plain))
        counts["as_casts"] += len(re.findall(r"(?<=[\w)\]}>'\"`])\s+as\s+(?!const\b)[\w{(\[]", plain))
        counts["non_null"] += len(re.findall(r"(?<=[\w)\]])!(?=[.\[)\],;\s])(?!\s*=)", plain))

    copied = copied_lines(code)
    in_rules = lambda p: any(p == r or p.startswith(r.rstrip("/") + "/") for r in rule_paths)
    def copies(keep):
        chosen = [p for p in paths if keep(p)]
        return {"lines": sum(len(copied.get(p, ())) for p in chosen),
                "of_lines": sum(len(re.findall(r"\w[^\n]*", code[p])) for p in chosen),
                "files": sorted(p for p in chosen if copied.get(p))}
    lengths = sorted(f["lines"] for f in functions) or [0]
    named = defaultdict(set)
    for f in functions:
        named[f["name"]].add(f["path"])
    twice = {name: sorted(where) for name, where in sorted(exported.items()) if len(where) > 1}
    result = {
        "files": len(paths),
        "copies": {"in_rule_paths": copies(in_rules), "elsewhere": copies(lambda p: not in_rules(p))},
        "functions": {
            "count": len(functions), "median_lines": statistics.median(lengths), "longest_lines": lengths[-1],
            "of_60_lines_or_more": sum(1 for n in lengths if n >= 60),
            "named_in_more_than_one_file": {name: sorted(where) for name, where in sorted(named.items())
                                            if len(where) > 1 and name not in FRAMEWORK_NAMES},
            # The declaration is one mention of the name and the single call is the other.
            # A product rule may be short and called once: rule 3 says to extract it.
            "short_single_use": sorted(f"{f['path']}:{f['name']}" for f in functions
                                       if f["lines"] <= 3 and words[f["name"]] == 2
                                       and f["name"] not in FRAMEWORK_NAMES and not in_rules(f["path"])),
        },
        "mutable_declarations": counts["let_or_var"],
        "not_plain": {key: counts[key] for key in ("extends_not_error", "decorators", "proxy_reflect_eval")},
        "exported_names": {"count": len(exported), "in_more_than_one_file": twice,
                           "median_length": statistics.median(sorted(map(len, exported)) or [0])},
        "type_escapes": {key: counts[key] for key in ("any", "as_casts", "non_null")},
    }
    if since:
        result["boundary_edits"] = boundary_edits(repo, since)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--repo", default=".", type=Path)
    parser.add_argument("--since", help="the commit the run started from; adds boundary_edits")
    parser.add_argument("--rule-paths", nargs="*", default=[],
                        help="the folders that hold the product rules, where no block may be copied")
    parser.add_argument("--exclude", nargs="*", default=[], help="globs of tracked files to leave out")
    args = parser.parse_args(argv)
    try:
        result = measure(args.repo, args.since, args.rule_paths, args.exclude)
    except subprocess.CalledProcessError as error:
        print(f"code_shape: {error.stderr.strip() or error}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
