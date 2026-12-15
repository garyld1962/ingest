#!/usr/bin/env python3
"""Print the rules every Domain declares, so reviewers and the run script share one fixed list.

    review_rules.py <folder or Domain file> [<folder or Domain file> ...]
    review_rules.py --list <folder> [<folder> ...]

A Domain file is a `.md` file under a folder whose name does not start with
`_` and whose frontmatter has an `id`. Its `rules` frontmatter maps a
kebab-case rule id to a one-line meaning. The script prints one JSON object:

    {"rules": [{"source": "<kind/id>", "id": "<rule id>", "meaning": "<text>"}, ...],
     "fnv": "<checksum>"}

A Domain file may also carry `level_caps`, a map of one of its own rule ids
to a Level (critical, high, medium or low). A rule it names gains a `cap` key
with that Level; every other rule is printed without the key, so a Domain
with no caps prints exactly as before. The run script reads which rules are
capped from this list rather than from a list of its own, so the cap is
declared in one place, beside the rule it holds (FR-65).

An argument that is a Domain file gives that Domain's rules only. With
`--list` the script prints the Domain files under the folders, in path order,
and no rules:

    {"files": ["<path>", ...], "fnv": "<checksum>"}

A run script reads the rules through an agent that copies this output, and
one wrong character refuses the whole copy. The rules of all Domains come to
tens of thousands of characters, so the run script lists the Domain files
first and then asks for one file at a time, which keeps every copy short.

Files are read in path order across all folders, and each file's rules in
the order written, so the same Domain files always give the same list. The
checksum is FNV-1a over the `rules` value (or the `files` value) in canonical JSON, made the way
verify.py makes its own, so a run script can tell that the agent relaying
this output did not change it.

The script exits 1 and names the file when a Domain file has no `rules`, an
empty `rules`, an id that is not kebab-case, or an id another Domain already
uses, and when `level_caps` names a rule the file does not declare or gives
a Level outside critical, high, medium and low. A rule id must be unique across Domains because the run script matches
a finding to its rule by id alone. Frontmatter is read with the duplicate-key
loader from validate_plan.py, so an id written twice in one file is also an
error rather than a silent overwrite.

[inferred] Serves FR-12 and FR-13: one fixed rule list keeps the rule of a
fingerprint the same in every report of a fault.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys

import yaml

from validate_plan import UniqueLoader, fnv1a

RULE_ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
"""A kebab-case rule id: lower-case letters and digits in words joined by single hyphens."""

LEVELS = ("critical", "high", "medium", "low")
"""The Levels a `level_caps` entry may hold a rule at, highest first."""


class RuleError(Exception):
    """A Domain file whose rules cannot go in the list; the message names the file.

    [inferred] A type of its own lets `main` turn every fault in a Domain file
    into one `FAIL:` line and exit 1, while an error the script did not expect
    still ends with a traceback rather than passing as a faulty Domain file.
    Serves FR-12 and FR-13.
    """


def frontmatter(path):
    """The frontmatter mapping of a Markdown file, or an empty dict when it has none."""
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    if not lines or lines[0] != "---":
        return {}
    try:
        end = lines.index("---", 1)
    except ValueError:
        raise RuleError(f"{path}: frontmatter is unterminated") from None
    try:
        meta = yaml.load("\n".join(lines[1:end]), Loader=UniqueLoader)
    except (yaml.YAMLError, ValueError) as exc:
        raise RuleError(f"{path}: {exc}") from None
    return meta if isinstance(meta, dict) else {}


def domain_files(args):
    """The Domain files the arguments name, each with its frontmatter, in path order.

    A folder gives every Domain file under it. A file argument must itself be
    a Domain file: naming a file that is not one is a mistake in the command,
    not a file to pass over.
    """
    paths = []
    for arg in args:
        if arg.is_dir():
            paths.extend(arg.rglob("*.md"))
        elif arg.is_file():
            if arg.name.startswith("_") or "id" not in frontmatter(arg):
                raise RuleError(f"{arg}: not a Domain file")
            paths.append(arg)
        else:
            raise RuleError(f"{arg}: not a folder or a Domain file")
    found = []
    for path in sorted(set(paths), key=str):
        if path.name.startswith("_"):
            continue
        meta = frontmatter(path)
        if "id" in meta:
            found.append((path, meta))
    return found


def read_rules(args):
    """Every rule the named Domain files declare, in path order then written order.

    A cap is checked against the rules of its own file only, so one Domain
    cannot cap another Domain's rule.
    """
    rules, owner = [], {}
    for path, meta in domain_files(args):
        source, declared = meta["id"], meta.get("rules")
        if not isinstance(declared, dict) or not declared:
            raise RuleError(f"{path}: rules must be a non-empty map of rule id to meaning")
        for rule_id, meaning in declared.items():
            if not RULE_ID.match(rule_id):
                raise RuleError(f"{path}: rule id {rule_id!r} is not kebab-case")
            if rule_id in owner:
                raise RuleError(f"{path}: rule id {rule_id!r} is already used by {owner[rule_id]}")
            owner[rule_id] = source
            rules.append({"source": source, "id": rule_id, "meaning": meaning})
        caps = meta.get("level_caps") or {}
        if not isinstance(caps, dict):
            raise RuleError(f"{path}: level_caps must be a map of rule id to Level")
        for rule_id, level in caps.items():
            if rule_id not in declared:
                raise RuleError(f"{path}: level_caps names rule {rule_id!r}, which this file does not declare")
            if level not in LEVELS:
                raise RuleError(f"{path}: level_caps gives {rule_id!r} the Level {level!r}, not one of {', '.join(LEVELS)}")
            next(r for r in rules if r["source"] == source and r["id"] == rule_id)["cap"] = level
    return rules


def main(argv=None):
    """Print the rule list, or with --list the Domain files, and a checksum; name a faulty file on stderr and exit 1."""
    args = list(sys.argv[1:] if argv is None else argv)
    listing = "--list" in args
    paths = [Path(arg) for arg in args if arg != "--list"]
    if not paths:
        print("usage: review_rules.py [--list] <folder or Domain file> [...]", file=sys.stderr)
        return 2
    try:
        key, value = ("files", [str(path) for path, _ in domain_files(paths)]) if listing \
            else ("rules", read_rules(paths))
    except (RuleError, OSError, UnicodeDecodeError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    canonical = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    print(json.dumps({key: value, "fnv": fnv1a(canonical.encode("ascii"))}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
