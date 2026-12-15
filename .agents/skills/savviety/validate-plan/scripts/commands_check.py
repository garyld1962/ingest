#!/usr/bin/env python3
"""Refuse a `## Commands` section that holds a setting name the pipeline does not know.

Usage: commands_check.py [--instructions CLAUDE.md]

Run from the repository root before a plan run starts. A setting the run
script does not know is ignored without a word, so a misspelt name
(`copy_plumbin: on`) leaves a run on its default and nobody is told; planner
run 9 ran with a retired setting that way. This script reads the names at the
start of a line in the section and compares them with the ones
`_internal/repo-delivery` documents.

It also refuses a value other than `on` or `off` for a setting that takes only
those, because the run script reads any other value as the default.

The step script is the only supported task runner.

A retired name is printed and passes: an older repo may still hold one, and a
plan can pin its instruction file to a commit, so the name cannot always be
removed.

Exit 0: every name is known. Exit 1: an unknown name or a wrong value; each is
printed with its line. Exit 2: the file or the section is missing.
"""
import argparse
import difflib
from pathlib import Path
import re
import sys

KNOWN = {
    "install", "lint", "build", "test", "test_fast", "default_branch", "package_manager",
    "adversarial_triggers", "adversarial_review", "allowed_vendors", "review_models", "task_models",
    "milestone_every", "code_rules", "copy_plumbing", "accepted_risks", "triage_issues",
    "auto_accept_deviations", "auto_generated_paths", "runtime_probes", "skill_prose_paths", "task_runner",
    "auto_fix", "auto_fix_severity", "auto_defer", "auto_dispose_minor", "story_runner", "dual_spec_review", "contract_lint",
}
"""The setting names `_internal/repo-delivery` documents. A new setting is added here with its documentation."""

RETIRED = {
    "fix_cycle_limit": "the run no longer limits fix cycles by this setting",
    "on_fix_limit": "the run no longer limits fix cycles by this setting",
    "minimum_grade": "the retired grade no longer applies",
    "code_style": "replaced by code_rules and copy_plumbing",
}
"""Names the pipeline once read and now ignores, each with why, for the note a repo that still has one is given."""

ON_OFF = {"contract_lint", "adversarial_review", "code_rules", "copy_plumbing", "triage_issues", "auto_fix", "auto_defer", "auto_dispose_minor"}
"""Settings whose only values are `on` and `off`."""

CHOICES = {"dual_spec_review": ("auto", "always"), "task_runner": ("steps",), "story_runner": ("steps",),
           "auto_fix_severity": ("all", "high")}
"""Settings with a fixed list of values other than on and off."""

DEFAULTS = {"dual_spec_review": "auto", "task_runner": "steps", "story_runner": "steps",
            "auto_fix_severity": "all"}
"""Defaults for settings in CHOICES when the repo does not set them."""

NAME = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*):\s*(.*)$")
"""A setting at the start of a line: nested entries are indented, so they do not match."""


def settings(text):
    """Each setting of the `## Commands` section as (line number, name, value), or None when there is no section."""
    found, inside, fenced, seen = [], False, False, False
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith("```"):
            fenced = not fenced
        elif line.startswith("## ") and not fenced:
            inside = line.strip() == "## Commands"
            seen = seen or inside
        elif inside and not fenced:
            match = NAME.match(line)
            if match:
                found.append((number, match.group(1), match.group(2).split("#")[0].strip()))
    return found if seen else None


def main():
    """Prints each unknown name, wrong value and retired name, and exits as the module says."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--instructions", default="CLAUDE.md")
    args = parser.parse_args()
    path = Path(args.instructions)
    try:
        found = settings(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError) as error:
        print(f"commands_check: cannot read {path}: {error}", file=sys.stderr)
        return 2
    if found is None:
        print(f"commands_check: {path} has no ## Commands section", file=sys.stderr)
        return 2
    faults = 0
    for number, name, value in found:
        if name in RETIRED:
            print(f"{path}:{number}: note: `{name}` is retired and ignored: {RETIRED[name]}")
        elif name not in KNOWN:
            close = difflib.get_close_matches(name, sorted(KNOWN), n=1)
            hint = f"; did you mean `{close[0]}`?" if close else ""
            print(f"{path}:{number}: unknown setting `{name}`{hint}")
            faults += 1
        elif name in ON_OFF and value not in ("on", "off"):
            print(f"{path}:{number}: `{name}` takes `on` or `off`, not `{value}`")
            faults += 1
        elif name in CHOICES and value not in CHOICES[name]:
            print(f"{path}:{number}: `{name}` takes {' or '.join(f'`{c}`' for c in CHOICES[name])}, not `{value}`; "
                  f"without the setting it is `{DEFAULTS[name]}`")
            faults += 1
    if faults:
        print(f"{faults} setting(s) in {path} ## Commands would be ignored or misread. "
              f"The names are listed in _internal/repo-delivery.")
        return 1
    print(f"Settings known: {len(found)} checked in {path}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
