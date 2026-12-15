#!/usr/bin/env python3
"""Convert a single-file plan into a plan folder: `plan.md` and one file per task in `tasks/`.

Usage: plan_split.py <plan.md>

The folder is `<plan without .md>/`. Each `## Task N: Title` section leaves
`plan.md` and becomes `tasks/NN-<kebab-title>.md`: frontmatter with `task`
and `title` followed by the task's yaml settings, then the task's text after
that block, unchanged. The source file is removed and the folder path is
printed. The script exits 1 and writes nothing when the plan does not
validate or the folder exists. After writing, it reads the folder back and
compares it with the source; on a difference it removes the folder, keeps the
source and exits 1.
"""
from __future__ import annotations

from pathlib import Path
import re
import shutil
import sys

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_plan import frontmatter, outside_fences, parse_plan  # noqa: E402

KEPT = ("closed_decisions", "expected_findings", "requirements", "metadata")
"""The plan-wide results the round trip compares, besides the tasks."""

MAX_TITLE = 50
"""The most characters of a task's title kept in its task file's name."""

TRAILING = frozenset(("a", "an", "the", "and", "or", "of", "to", "in", "for", "with", "on", "at", "by"))
"""The words a cut file name does not end on."""


def kebab(title):
    """The title in lower-case kebab form, at most :data:`MAX_TITLE` characters, or `task` when nothing is left.

    A longer title is cut after its last whole word that fits. A name that
    ends mid-word (`...and-the-filtere.md`) reads as a slip, and a clerk that
    relays the plan completes the word, which its checksum then refuses. One
    word longer than the limit is cut to it, since there is no earlier place
    to cut. A cut name also loses the words of :data:`TRAILING` at its end,
    because `...the-week-view-and-the.md` looks as unfinished as a half word
    does. A title that fits keeps every word.
    """
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    if len(slug) > MAX_TITLE:
        whole = slug[:MAX_TITLE + 1].rpartition("-")[0]
        words = (whole or slug[:MAX_TITLE]).split("-")
        kept = len(words)
        while kept > 1 and words[kept - 1] in TRAILING:
            kept -= 1
        # A cut that leaves only such words is kept as it is, so the name is never one of them alone.
        slug = "-".join(words if words[kept - 1] in TRAILING else words[:kept])
    return slug or "task"


def task_files(source):
    """Cut the source's task sections out and return (plan.md text, {task file name: text}).

    A section runs from its `## Task N:` heading to the next task heading or
    the next other `## ` heading outside a code fence, so text after the last
    task that belongs to another section stays in `plan.md`. The source has
    already validated, so every section starts with a yaml block.
    """
    lines = source.read_bytes().decode("utf-8-sig").splitlines()
    end = frontmatter(lines, [])[1]
    body = lines[end + 1:]
    visible = list(outside_fences(body))
    heads = [i for i in visible if re.match(r"^## Task [1-9][0-9]*:\s+\S", body[i])]
    keep, tasks, cursor = list(lines[:end + 1]), {}, 0
    for n, start in enumerate(heads):
        stop = heads[n + 1] if n + 1 < len(heads) else len(body)
        stop = next((i for i in visible if start < i < stop and body[i].startswith("## ")), stop)
        keep += body[cursor:start]
        cursor = stop
        number, title = re.match(r"^## Task ([0-9]+):\s+(.+)$", body[start]).groups()
        chunk = body[start + 1:stop]
        while chunk and not chunk[0].strip():
            chunk.pop(0)
        close = next(i for i in range(1, len(chunk)) if chunk[i].strip() == "```")
        head = yaml.safe_dump({"title": title}, width=10**6, allow_unicode=True).rstrip("\n")
        settings = "\n".join(chunk[1:close])
        text = f"---\ntask: {int(number)}\n{head}\n{settings}\n---\n" + "\n".join(chunk[close + 1:]).strip() + "\n"
        tasks[f"{int(number):02d}-{kebab(title)}.md"] = text
    keep += body[cursor:]
    return "\n".join(keep).rstrip("\n") + "\n", tasks


def without_files(task):
    """The task with the `hash` and `file` keys a folder adds taken off, for comparing with a single-file task."""
    return {k: v for k, v in task.items() if k not in ("hash", "file")}


def split(path):
    """Convert the single-file plan at path into a folder, remove the file and return the folder's path.

    Raises ValueError, leaving the source and the file system as they were,
    when the plan does not validate, the folder exists, or the folder read
    back differs from the source.
    """
    if path.suffix != ".md":
        raise ValueError(f"{path} is not a .md file")
    folder = path.with_suffix("")
    if folder.exists():
        raise ValueError(f"{folder} already exists")
    before = parse_plan(path)
    if before["errors"]:
        raise ValueError("the plan does not validate:\n" + "\n".join(f"- {e}" for e in before["errors"]))
    index, tasks = task_files(path)
    try:
        (folder / "tasks").mkdir(parents=True)
        (folder / "plan.md").write_text(index, encoding="utf-8")
        for name, text in tasks.items():
            (folder / "tasks" / name).write_text(text, encoding="utf-8")
        after = parse_plan(folder)
        problems = [f"the folder has errors: {e}" for e in after["errors"]]
        if [without_files(t) for t in after["tasks"]] != before["tasks"]:
            problems.append("tasks differ from the source")
        problems += [f"{key} differs from the source" for key in KEPT if after[key] != before[key]]
        if problems:
            raise ValueError("the folder does not match the source:\n" + "\n".join(f"- {p}" for p in problems))
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    path.unlink()
    return folder


def main(argv=None):
    """Run the converter on the plan file named in argv; return the exit code, 1 on any refusal."""
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: plan_split.py <plan.md>", file=sys.stderr)
        return 1
    try:
        print(split(Path(args[0])))
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
