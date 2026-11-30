#!/usr/bin/env python3
"""Check that each new or changed public Rust item cites the Requirement it serves.

The Citations decision of docs/plans/ingest-code-typescript-m2.md asks every
new or changed ``pub``, ``pub(crate)`` or ``pub(super)`` function, struct,
enum, trait, type alias, constant and static under ``src/`` to say
``Serves FR-<n>`` in its own ``///`` Documentation Comment. A grep over whole
files cannot tell which item a citation belongs to, so this script finds each
item, works out the lines it spans from the first line of its Documentation
Comment to its last line, and checks only the items that ``git diff -U0``
shows an added or changed line in. Fields, enum variants, private items and
modules are not checked.

The script enforces that plan decision rather than a product Requirement, so
it serves no ``FR-<n>`` of its own. It uses only the standard library and ``git`` so it runs on any machine that
can build the repository.
"""

import argparse
import re
import subprocess
import sys

#: Matches the declaration line of a checked item and captures its kind and name.
ITEM_PATTERN = re.compile(
    r"^\s*pub(?:\((?:crate|super)\))?\s+"
    r"(?:(?:const|async|unsafe|extern(?:\s+\"[^\"]*\")?)\s+)*"
    r"(?P<kind>fn|struct|enum|trait|type|const|static)\s+"
    r"(?:mut\s+)?(?P<name>r#\w+|\w+)"
)

#: The citation each checked Documentation Comment must contain.
CITATION_PATTERN = re.compile(r"Serves FR-\d+")

#: Item kinds whose declaration ends only at a ``;`` at bracket depth zero.
SEMICOLON_KINDS = {"type", "const", "static"}

#: Matches a ``git diff -U0`` hunk header and captures the new-side start and length.
HUNK_PATTERN = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def code_characters(text, start):
    """Yield ``(offset, character)`` for code characters of ``text`` from ``start``.

    Comments, string literals and character literals are skipped, so that a
    brace or semicolon inside them does not move the bracket depth that
    :func:`item_end` tracks. A ``'`` that does not open a one-character
    literal is a lifetime and is yielded as code.
    """
    index = start
    length = len(text)
    while index < length:
        char = text[index]
        pair = text[index:index + 2]
        if pair == "//":
            newline = text.find("\n", index)
            index = length if newline == -1 else newline
            continue
        if pair == "/*":
            depth = 1
            index += 2
            while index < length and depth:
                if text.startswith("/*", index):
                    depth += 1
                    index += 2
                elif text.startswith("*/", index):
                    depth -= 1
                    index += 2
                else:
                    index += 1
            continue
        raw = re.match(r'b?r(#*)"', text[index:index + 260])
        if raw and (index == 0 or not (text[index - 1].isalnum() or text[index - 1] == "_")):
            closing = '"' + raw.group(1)
            found = text.find(closing, index + raw.end())
            index = length if found == -1 else found + len(closing)
            continue
        if char == '"':
            index += 1
            while index < length and text[index] != '"':
                index += 2 if text[index] == "\\" else 1
            index += 1
            continue
        if char == "'":
            literal = re.match(r"'(?:\\(?:x[0-9a-fA-F]{2}|u\{[0-9a-fA-F]+\}|.)|[^\\'\n])'", text[index:index + 12])
            if literal:
                index += literal.end()
                continue
        yield index, char
        index += 1


def item_end(text, start, kind):
    """Return the offset of the character that ends the item declared at ``start``.

    A function, struct, enum or trait ends at a ``;`` at bracket depth zero or
    at the ``}`` that brings the depth back to zero. A type alias, constant or
    static ends only at a ``;`` at depth zero, so a block value such as
    ``const X: T = { ... };`` is spanned to its semicolon.
    """
    depth = 0
    for index, char in code_characters(text, start):
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
            if depth == 0 and char == "}" and kind not in SEMICOLON_KINDS:
                return index
        elif char == ";" and depth == 0:
            return index
    return len(text) - 1


def doc_start(lines, declaration):
    """Return the 0-based first line of the item's attributes and Documentation Comment.

    Walks up from the declaration line over ``///`` lines and attributes. A
    line that ends in ``]`` without starting with ``#[`` is taken as the tail
    of a multi-line attribute, and the walk continues to the ``#[`` that
    opens it. Returns the comment text along with the start line.
    """
    first = declaration
    doc = []
    index = declaration - 1
    while index >= 0:
        stripped = lines[index].strip()
        if stripped.startswith("///"):
            doc.append(stripped[3:])
        elif stripped.startswith("#["):
            pass
        elif stripped.endswith("]"):
            opener = index - 1
            while opener >= 0 and not lines[opener].strip().startswith("#["):
                opener -= 1
            if opener < 0:
                break
            index = opener
        else:
            break
        first = index
        index -= 1
    return first, "\n".join(reversed(doc))


def find_items(source):
    """Return each checked item in ``source`` as a dict.

    Each dict holds ``name``, ``line`` (1-based declaration line), ``first``
    and ``last`` (1-based span from the first attribute or Documentation
    Comment line to the line that ends the item) and ``doc`` (the ``///``
    text). Declarations inside comments and string literals are not items,
    because only lines that start in code are matched.
    """
    lines = source.split("\n")
    offsets = []
    total = 0
    for line in lines:
        offsets.append(total)
        total += len(line) + 1
    code_lines = set()
    for index, _ in code_characters(source, 0):
        code_lines.add(index)
    items = []
    for number, line in enumerate(lines):
        match = ITEM_PATTERN.match(line)
        if not match or offsets[number] + match.start("kind") not in code_lines:
            continue
        end = item_end(source, offsets[number] + match.start("kind"), match.group("kind"))
        last = source.count("\n", 0, end) + 1
        first, doc = doc_start(lines, number)
        items.append({
            "name": match.group("name"),
            "line": number + 1,
            "first": first + 1,
            "last": last,
            "doc": doc,
        })
    return items


def failing_items(source, changed):
    """Return ``(line, name)`` for each new or changed item that lacks a citation.

    ``changed`` is the set of 1-based line numbers that are added or changed.
    An item is new or changed when any line of its span is in that set.
    """
    failures = []
    for item in find_items(source):
        touched = any(line in changed for line in range(item["first"], item["last"] + 1))
        if touched and not CITATION_PATTERN.search(item["doc"]):
            failures.append((item["line"], item["name"]))
    return failures


def git(*arguments):
    """Run ``git`` with ``arguments`` in the current directory and return its stdout."""
    return subprocess.run(["git", *arguments], capture_output=True, text=True, check=True).stdout


def changed_lines(base, path):
    """Return the 1-based lines of ``path`` that ``git diff -U0 base`` adds or changes.

    A hunk that only deletes lines adds none, so it marks no line.
    """
    changed = set()
    for line in git("diff", "-U0", "--relative", base, "--", path).splitlines():
        hunk = HUNK_PATTERN.match(line)
        if hunk:
            start = int(hunk.group(1))
            count = 1 if hunk.group(2) is None else int(hunk.group(2))
            changed.update(range(start, start + count))
    return changed


def check(base, paths):
    """Print each failing item under ``paths`` and return the process exit code.

    Files come from ``git diff --name-only`` against ``base`` plus untracked
    files, because a new file not yet added to git still differs from the
    base. Every line of an untracked file counts as added.
    """
    tracked = git("diff", "--name-only", "--relative", "--diff-filter=d", base, "--", *paths).split()
    untracked = git("ls-files", "--others", "--exclude-standard", "--", *paths).split()
    failed = False
    for path in sorted(set(tracked) | set(untracked)):
        if not path.endswith(".rs"):
            continue
        with open(path, encoding="utf-8") as handle:
            source = handle.read()
        if path in untracked:
            changed = set(range(1, source.count("\n") + 2))
        else:
            changed = changed_lines(base, path)
        for line, name in failing_items(source, changed):
            print(f"{path}:{line}: {name}")
            failed = True
    return 1 if failed else 0


#: Rust source for :func:`self_test`, with one item per case.
SELF_TEST_SOURCE = """\
/// Parses one file.
pub fn uncited_new() -> u32 {
    1
}

/// Parses one file. Serves FR-3.
pub fn cited_new() -> u32 {
    1
}

/// Parses one file.
pub(crate) fn uncited_body_changed() -> u32 {
    let value = 2;
    value
}

/// Parses one file.
pub fn uncited_unchanged() -> u32 {
    3
}

fn private_changed() -> u32 {
    4
}

/// Holds one value. Serves FR-4.
pub struct Holder {
    pub value: u32,
}
"""


def self_test():
    """Check the item finder and the rule against :data:`SELF_TEST_SOURCE`.

    Each case marks only the lines of its own item as changed, so a result
    from one case cannot hide a fault in another. Returns the exit code.
    """
    lines = SELF_TEST_SOURCE.split("\n")

    def line_of(text):
        """Return the one-based number of the sample line equal to ``text``."""
        return lines.index(text) + 1

    def span(name):
        """Return the line numbers of the sample item called ``name``, from
        the first line of its attributes and comment to its last line."""
        item = next(item for item in find_items(SELF_TEST_SOURCE) if item["name"] == name)
        return set(range(item["first"], item["last"] + 1))

    cases = [
        ("new uncited public function fails", span("uncited_new"), [(line_of("pub fn uncited_new() -> u32 {"), "uncited_new")]),
        ("new cited public function passes", span("cited_new"), []),
        ("body-only change fails", {line_of("    let value = 2;")},
         [(line_of("pub(crate) fn uncited_body_changed() -> u32 {"), "uncited_body_changed")]),
        ("unchanged uncited public function passes", set(), []),
        ("private function is ignored", {line_of("fn private_changed() -> u32 {"), line_of("    4")}, []),
        ("public field is ignored", {line_of("    pub value: u32,")}, []),
    ]
    ok = True
    for label, changed, expected in cases:
        actual = failing_items(SELF_TEST_SOURCE, changed)
        status = "ok" if actual == expected else "FAIL"
        if actual != expected:
            ok = False
        print(f"{status}: {label} (expected {expected}, got {actual})")
    names = {item["name"] for item in find_items(SELF_TEST_SOURCE)}
    if "private_changed" in names or "value" in names:
        print(f"FAIL: item finder returned a private function or field: {sorted(names)}")
        ok = False
    return 0 if ok else 1


def main():
    """Parse the arguments and run either the self-test or the check."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--base", help="commit to diff against")
    parser.add_argument("--self-test", action="store_true", help="check the script against built-in source")
    parser.add_argument("paths", nargs="*", help="paths to check")
    args = parser.parse_args()
    if args.self_test:
        return self_test()
    if not args.base or not args.paths:
        parser.error("--base and at least one path are required unless --self-test is given")
    return check(args.base, args.paths)


if __name__ == "__main__":
    sys.exit(main())
