#!/usr/bin/env python3
"""Map each changed file to the id of the Documentation Standard it must meet (FR-27).

Usage: doc_standard.py <path>...

Prints one JSON object mapping each path to `csharp`, `typescript`, `python`,
`rust`, `go` or `general`. The lookup is by extension alone, ignoring case, so
the run script can record it before any review reads a file; every extension
without its own standard falls back to `general`, and the receipt then shows
that the fallback was used. JavaScript extensions map to `typescript` because
one standard serves both languages (owner decision, 2026-11-24).
"""
import argparse
import json
import sys

STANDARDS = {
    "cs": "csharp",
    "ts": "typescript", "tsx": "typescript", "js": "typescript",
    "mjs": "typescript", "cjs": "typescript", "jsx": "typescript",
    "py": "python",
    "rs": "rust",
    "go": "go",
}
"""Lower-case extension to standard id; any extension not listed is `general`."""


def normalise(path):
    """Return `path` with forward slashes and no leading `./`, as change_kind.py reads it.

    The receipt accepts only repo-relative paths with forward slashes, so the
    keys this script prints are the normalised paths, not the raw arguments.
    """
    norm = path.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm


def standard_for(path):
    """Return the standard id for a normalised `path`, judged by its file name's last extension."""
    name = path.rsplit("/", 1)[-1]
    extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return STANDARDS.get(extension, "general")


def main():
    """Print the path-to-standard map for the paths on the command line."""
    parser = argparse.ArgumentParser(description="Map changed files to Documentation Standard ids.")
    parser.add_argument("paths", nargs="+")
    args = parser.parse_args()
    print(json.dumps({normalise(p): standard_for(normalise(p)) for p in args.paths}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
