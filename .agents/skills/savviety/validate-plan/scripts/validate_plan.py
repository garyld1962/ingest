#!/usr/bin/env python3
"""Read-only task-graph validation. Requires Python 3 and PyYAML.

When the AERS beside the plan's source_prd holds a Test Cases section, the
validator also checks that section against FR-61 and checks that the plan's
tasks own its cases as FR-63 requires. Without such a section the result is
the same object, with the same checksum, as before that check existed, so
older plans keep working (FR-63).

A task may carry `lane` (fast or deep) and `lane_reason`; both are checked
and printed only when present, so a plan with no lane also keeps its object
and checksum (FR-67).

The plan may be one file or a folder: `plan.md` as the index and one file per
task in `tasks/`, each task then carrying its file's hash.

`--json --save FILE` writes the whole object to FILE and prints an index of
it: every key but `tasks` and `test_cases`, and `parts`, the checksums of the
parts those two lists were cut into. `FILE --part N` prints part N of a saved
file. A run script cannot read a file, and an agent cannot copy a whole plan
through its reply once the plan passes about 80 KB, so the run script asks for
the index and then for each part.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
from pathlib import Path
import re
import sys

try:
    import yaml
except ImportError:
    sys.exit("FAIL: PyYAML is required; install it in the project's Python environment.")


class UniqueLoader(yaml.SafeLoader):
    pass


# Treat date-like metadata as strings, so --json has the same read-only behavior.
UniqueLoader.yaml_implicit_resolvers = {
    key: [(tag, pattern) for tag, pattern in values if tag != "tag:yaml.org,2002:timestamp"]
    for key, values in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def unique_mapping(loader, node, deep=False):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if not isinstance(key, str):
            raise ValueError("YAML mapping keys must be strings")
        if key in result:
            raise ValueError(f"duplicate YAML key: {key}")
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, unique_mapping)
TASK = re.compile(r"^## Task ([1-9][0-9]*):\s+(.+)$")
GLOB = re.compile(r"[*?\[]")
PLACEHOLDER = re.compile(r"^(?:TBD|TODO|FIXME|<FILL IN>|\?\?\?)$", re.I)
# The one grammar of an Acceptance bullet: a command in backticks, `exits` or
# `exits with`, the expected exit code, then any words. `verify.py` runs a
# bullet through `acceptance_check` too, so a bullet this script accepts is
# one that script runs. `exit` without its `s` is read as well, as `verify.py`
# read it before, so no bullet that ran then is refused now.
ACCEPTANCE_CHECK = re.compile(r"^`(.+)`\s+exits?\s+(?:with\s+)?(\d+)\b")


def mapping(text, label, errors):
    try:
        result = yaml.load(text, Loader=UniqueLoader)
        if not isinstance(result, dict):
            raise ValueError("expected a YAML mapping")
        return result
    except (yaml.YAMLError, ValueError, TypeError, RecursionError) as exc:
        errors.append(f"{label}: {exc}")
        return {}


def acceptance_check(bullet):
    """The command and expected exit code of an Acceptance bullet, or None when a script cannot run it."""
    match = ACCEPTANCE_CHECK.match(bullet)
    return (match.group(1), int(match.group(2))) if match else None


def outside_fences(lines):
    """Yield line numbers outside both backtick and tilde fenced code blocks."""
    fence = None
    for i, line in enumerate(lines):
        marker = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
        elif fence is None:
            yield i


def valid_scope(scope):
    return (isinstance(scope, str) and bool(scope) and not scope.startswith(("/", "~", "!"))
            and not any(c in scope for c in "\\{}:\n\r")
            and not any(part in ("", ".", "..") for part in scope.split("/")))


def overlap(a, b):
    ag, bg = GLOB.search(a), GLOB.search(b)
    if not ag and not bg:
        return a == b
    if not ag:
        return fnmatch.fnmatchcase(a, b)
    if not bg:
        return fnmatch.fnmatchcase(b, a)
    ap, bp = a[:ag.start()], b[:bg.start()]
    return ap.startswith(bp) or bp.startswith(ap)


def documentation_bullet(body, visible):
    """Return whether a `## Closed Decisions` section has a `Documentation:` bullet with text (FR-30).

    The section runs to the next H1 or H2 heading. Only lines outside code
    fences count, so an example plan quoted in a fence cannot satisfy it.
    """
    in_section = False
    for i in visible:
        line = body[i]
        if re.match(r"^#{1,2}\s", line):
            in_section = bool(re.fullmatch(r"##\s+Closed Decisions\s*", line))
        elif in_section and re.match(r"^[-*]\s+Documentation:\s*\S", line):
            return True
    return False


def section_lines(body, visible, title):
    """Lines of the `## <title>` section outside code fences, up to the next H1 or H2 heading."""
    found, inside = [], False
    for i in visible:
        line = body[i]
        if re.match(r"^#{1,2}\s", line):
            inside = bool(re.fullmatch(rf"##\s+{title}\s*", line))
        elif inside:
            found.append(line)
    return found


def requirement_ids(lines):
    """Every Requirement id the lines name, with a range such as FR-27 to FR-32 written out.

    A PRD may prefix its ids, as in PZA-FR-1 to PZA-FR-14. The prefix is
    dropped and the range still written out, so the result is always plain
    FR-<n> ids; without this a prefixed range gave only its two ends, and the
    PRD acceptance Stage then treated every other Requirement as outside the
    plan (FR-26).
    """
    text = "\n".join(lines)
    numbers = {int(n) for n in re.findall(r"FR-(\d+)", text)}
    prefix = r"(?:[A-Za-z][A-Za-z0-9]*-)*"
    for low, high in re.findall(rf"FR-(\d+)\s*(?:to|through|[-–—])\s*{prefix}FR-(\d+)", text):
        numbers.update(range(int(low), int(high) + 1))
    return [f"FR-{n}" for n in sorted(numbers)]


def fnv1a(data):
    value = 0x811C9DC5
    for byte in data:
        value = ((value ^ byte) * 0x01000193) & 0xFFFFFFFF
    return f"{value:08x}"


def prd_sha(source_prd):
    """Hash of the requirements a plan was written against: every .md file beside its source_prd.

    The folder is hashed, not the one file, because readiness is judged on the
    PRD, the AERS and the ontology together.
    """
    folder = Path(source_prd).parent
    digest = hashlib.sha256()
    for path in sorted(folder.glob("*.md")):
        digest.update(path.name.encode("utf-8") + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


READINESS_VERDICTS = ("Ready", "Partially ready", "Not ready")


def recorded_readiness(meta, errors):
    """The readiness verdict a plan's frontmatter records, or None when it records none.

    The plan's author scores the PRD once and writes the result here with the
    hash of the PRD it was scored on. A run carries forward it while that hash still
    matches, so the same PRD does not get a different verdict on each run.
    """
    block = meta.get("readiness")
    if block is None:
        return None
    ok = (isinstance(block, dict) and block.get("verdict") in READINESS_VERDICTS
          and isinstance(block.get("prd_sha"), str) and re.fullmatch(r"[0-9a-f]{64}", block["prd_sha"])
          and type(block.get("structural")) is int and type(block.get("composite")) is int
          and isinstance(block.get("ontology"), str)
          and isinstance(block.get("gaps", []), list) and all(isinstance(g, str) for g in block.get("gaps", [])))
    if not ok:
        errors.append("frontmatter readiness needs verdict (Ready, Partially ready or Not ready), prd_sha "
                      "(64 hex characters), integer structural and composite, string ontology and a list of gaps")
        return None
    return {"verdict": block["verdict"], "prd_sha": block["prd_sha"], "structural": block["structural"],
            "ontology": block["ontology"], "composite": block["composite"], "gaps": block.get("gaps", [])}


def content_fnv(result):
    """Checksum of what a run script acts on, so it can tell that an agent relayed the plan unchanged.

    FNV-1a over canonical JSON (sorted keys, no spaces, ASCII escapes): the
    same form the run script builds for receipt records. The Test Case rows
    the plan owns are covered when the result carries them (FR-63).
    """
    content = {key: result[key] for key in ("tasks", "closed_decisions", "expected_findings", "requirements",
                                            "prd", "readiness")}
    # Only a plan whose AERS holds a Test Cases section carries the key, so
    # every other plan keeps the checksum it had before (FR-63).
    if "test_cases" in result:
        content["test_cases"] = result["test_cases"]
    return fnv1a(json.dumps(content, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii"))


PART_CHARS = 6000
"""The most canonical JSON one part holds, unless a single task or row is longer.

The run script's own batch size for a relay: one wrong character refuses a
whole part, so a part is kept short.
"""


def canonical(value):
    """The canonical JSON the checksums are taken over: sorted keys, no spaces, ASCII escapes."""
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def plan_parts(result):
    """Cuts the tasks and the Test Case rows of a result into parts of about PART_CHARS.

    The tasks come first and a part never holds both kinds. A task or row
    longer than PART_CHARS is a part of its own. Joined in order, the parts'
    lists are the result's lists.
    """
    parts = []
    for key in ("tasks", "test_cases"):
        batch, size = [], 0
        for item in result.get(key, []):
            length = len(canonical(item))
            if batch and size + length > PART_CHARS:
                parts.append({key: batch})
                batch, size = [], 0
            batch.append(item)
            size += length
        if batch:
            parts.append({key: batch})
    numbered = []
    for number, part in enumerate(parts, 1):
        content = {"tasks": part.get("tasks", []), "test_cases": part.get("test_cases", [])}
        numbered.append({"part": number, **content, "fnv": fnv1a(canonical(content).encode("ascii"))})
    return numbered


def plan_index(result):
    """What `--save` prints: the result without its two long lists, and the checksum of each part.

    `has_test_cases` says whether the result carries `test_cases` at all,
    since a plan can carry the key with no rows and `content_fnv` covers the
    key only when it is there. `index_fnv` covers what the index adds to
    `content_fnv` and the part checksums, so an altered index is asked for
    again before any part is.
    """
    index = {key: value for key, value in result.items() if key not in ("tasks", "test_cases")}
    index["has_test_cases"] = "test_cases" in result
    index["parts"] = [part["fnv"] for part in plan_parts(result)]
    covered = {key: index[key] for key in ("closed_decisions", "expected_findings", "requirements", "prd",
                                           "readiness", "has_test_cases", "parts")}
    index["index_fnv"] = fnv1a(canonical(covered).encode("ascii"))
    return index


CASE_ID = re.compile(r"TC-[1-9][0-9]*")
"""The form of a Test Case id in the AERS and in a task's `test_cases` (FR-61)."""

CASE_KINDS = ("normal", "boundary", "failure")
"""The kinds a Test Case may have (FR-61)."""

CASE_COLUMNS = ["id", "requirement", "kind", "case", "layer"]
"""The columns of the Test Cases table, in order, compared without letter case (FR-61)."""

TEST_FOLDERS = {"test", "tests", "__tests__", "spec", "specs"}
"""Folder names that make every path under them a test file (plan Closed Decision "Test file")."""

TEST_FILE_NAMES = ("test_*", "*_test.*", "*.test.*", "*.spec.*", "*Test.*", "*Tests.*")
"""File-name patterns that make a path a test file (plan Closed Decision "Test file")."""


def is_test_file(path):
    """Whether a repo path, or a `write_scope` entry read as a path, names a test file.

    It is one when a folder on the path is named as in :data:`TEST_FOLDERS` or
    its file name matches a pattern of :data:`TEST_FILE_NAMES`. The rule covers
    the usual layouts of Python, TypeScript, C#, Go and Rust without knowing
    the language (plan Closed Decisions "Test file" and "Test file, in a write
    scope").
    """
    parts = path.split("/")
    return (any(part in TEST_FOLDERS for part in parts[:-1])
            or any(fnmatch.fnmatchcase(parts[-1], pattern) for pattern in TEST_FILE_NAMES))


def table_cells(line):
    """The trimmed cells of a Markdown table row, without the outer pipes."""
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]
    return [cell.strip() for cell in text.split("|")]


def is_separator(cells):
    """Whether table cells are the `---` row under a table's header."""
    return all(re.fullmatch(r":?-+:?", cell) for cell in cells)


def matrix_layers(lines, visible):
    """The layer names in the first column of the Verification Matrix table of an AERS.

    The matrix is the table in the `## Verification Matrix` section before any
    lower heading; a Test Case's layer must be one of these (FR-61).
    """
    layers, inside, rows = set(), False, 0
    for i in visible:
        line = lines[i]
        if re.match(r"^#{1,3}\s", line):
            if rows:
                break
            inside = bool(re.match(r"^##\s+Verification Matrix\b", line))
        elif inside and line.strip().startswith("|"):
            cells = table_cells(line)
            rows += 1
            if rows > 1 and not is_separator(cells) and cells[0]:
                layers.add(cells[0])
        elif inside and rows:
            break
    return layers


def untested_requirements(lines):
    """Requirements the "Not tested automatically" list names with a reason (FR-61).

    An entry counts when it starts with Requirement ids and goes on to give a
    reason; an entry that names no Requirement, such as one about a property
    of the whole change, adds none.
    """
    found, inside = set(), False
    entry = re.compile(r"^[-*]\s+(FR-\d+(?:\s*(?:,|and|to|through|[-–—])\s*FR-\d+)*)\s*[,:.;—–-]?\s*(\S.*)?$")
    for line in lines:
        if re.fullmatch(r"\**Not tested automatically:?\**:?\s*", line.strip()):
            inside = True
        elif inside and line.strip() and not re.match(r"^\s*[-*]\s|^\s+\S", line):
            inside = False
        elif inside:
            match = entry.match(line)
            if match and match.group(2):
                found.update(requirement_ids([match.group(1)]))
    return found


def read_test_cases(aers_path):
    """Read and check the Test Cases section of the AERS at aers_path.

    Returns (rows, errors): rows is None when the AERS holds no `### Test Cases`
    heading, and otherwise the list of rows as dicts with the keys id,
    requirement, kind, case and layer. Every error is one line that names the
    row, id or Requirement at fault (FR-61).
    """
    lines = aers_path.read_text(encoding="utf-8-sig").splitlines()
    visible = list(outside_fences(lines))
    heading = next((i for i in visible if re.fullmatch(r"###\s+Test Cases\s*", lines[i], re.I)), None)
    if heading is None:
        return None, []
    errors = []
    parent = next((lines[i] for i in reversed(visible) if i < heading and re.match(r"^#{1,2}\s", lines[i])), "")
    if not re.match(r"^##\s+Verification Matrix\b", parent):
        errors.append("Test Cases: the ### Test Cases section must sit under the ## Verification Matrix section")
    section = []
    for i in visible:
        if i <= heading:
            continue
        if re.match(r"^#{1,3}\s", lines[i]):
            break
        section.append(lines[i])
    covers_line = next((line for line in section if re.match(r"^Covers:", line.strip())), None)
    covered = set(requirement_ids([covers_line])) if covers_line else set()
    if not covered:
        errors.append("Test Cases: the section needs a `Covers:` line that names the Requirements it covers")
    table = [table_cells(line) for line in section if line.strip().startswith("|")]
    if not table or [cell.lower() for cell in table[0]] != CASE_COLUMNS:
        errors.append("Test Cases: the table needs the columns Id, Requirement, Kind, Case and Layer")
        return [], errors
    layers = matrix_layers(lines, visible)
    rows, seen = [], set()
    for number, cells in enumerate((c for c in table[1:] if not is_separator(c)), start=1):
        if len(cells) != len(CASE_COLUMNS):
            errors.append(f"Test Cases: row {number} needs 5 cells (Id, Requirement, Kind, Case, Layer)")
            continue
        row = dict(zip(CASE_COLUMNS, cells))
        name = f"row {row['id']}" if row["id"] else f"row {number}"
        if not CASE_ID.fullmatch(row["id"]):
            errors.append(f"Test Cases: {name} needs an id of the form TC-<number>")
        elif row["id"] in seen:
            errors.append(f"Test Cases: the id {row['id']} is used by more than one row")
        seen.add(row["id"])
        if not re.fullmatch(r"FR-\d+", row["requirement"]) or row["requirement"] not in covered:
            errors.append(f"Test Cases: {name} names the Requirement {row['requirement'] or '(none)'}, "
                          "which the Covers: line does not name")
        if row["kind"] not in CASE_KINDS:
            errors.append(f"Test Cases: {name} has the kind {row['kind'] or '(none)'}, "
                          "which is not normal, boundary or failure")
        if not row["case"]:
            errors.append(f"Test Cases: {name} needs a case sentence")
        if row["layer"] not in layers:
            errors.append(f"Test Cases: {name} names the layer {row['layer'] or '(none)'}, "
                          "which the Verification Matrix does not name")
        rows.append(row)
    untested = untested_requirements(section)
    normal = {row["requirement"] for row in rows if row["kind"] == "normal"}
    for requirement in sorted(covered - normal - untested, key=lambda r: int(r[3:])):
        errors.append(f"Test Cases: {requirement} has no case of kind normal and is not listed "
                      'under "Not tested automatically" with a reason')
    return rows, errors


def case_ownership(tasks, raw_cases, rows, requirements, errors):
    """Check which task owns each Test Case, and return the rows the plan owns (FR-63).

    raw_cases holds each task's `test_cases` value, or None where the task has
    none. Each task's checked list is set as its `test_cases`. Every case of a
    Requirement the plan names needs exactly one owner; a plan that names no
    Requirement owns every case in the section, because it is checked against
    every Acceptance Criterion (plan Closed Decision "Ownership, no Requirement
    named"). Every error names the case, and the one for two owners also names
    both tasks (AERS, TC-10 to TC-13).
    """
    known = {row["id"] for row in rows}
    owners = {}
    for task, raw in zip(tasks, raw_cases):
        label = f"Task {task['id']}"
        cases = []
        if raw is not None and (not isinstance(raw, list) or not all(isinstance(c, str) for c in raw)):
            errors.append(f"{label}: test_cases must be a list of Test Case ids such as TC-1")
            raw = []
        for case in raw or []:
            if case in cases:
                errors.append(f"{label}: test_cases names {case} more than once")
                continue
            cases.append(case)
            if case not in known:
                errors.append(f"{label}: test_cases names {case}, which the AERS Test Cases section does not hold")
            owners.setdefault(case, []).append(task["id"])
        task["test_cases"] = cases
        if cases and not any(is_test_file(scope) for scope in task["write_scope"]):
            errors.append(f"{label} owns {', '.join(cases)} but its write_scope holds no test file")
    for case, ids in owners.items():
        if len(ids) > 1:
            errors.append(f"{case} is owned by more than one task: " + " and ".join(f"Task {i}" for i in ids))
    named = set(requirements)
    for row in rows:
        if row["id"] not in owners and (not named or row["requirement"] in named):
            errors.append(f"{row['id']} ({row['requirement']}) is owned by no task")
    return [row for row in rows if row["id"] in owners]


MILESTONE_EVERY = 5
"""The default milestone interval: the most tasks a plan may have with no milestone (FR-56).

5 is the owner's guess, to be checked against a re-run (Closed Decision
"Milestone rule").
"""


LANES = ("fast", "deep")
"""The lanes a task's `lane` may name (FR-67). A plan names a lane, never a model."""


def task_lane(task_meta, label, errors):
    """The `lane` and `lane_reason` a task's settings block carries, checked, as a dict (FR-67).

    Returns an empty dict when the block carries neither key, so a plan with
    no lane prints the same object and checksum as before lanes existed.
    Plan validation never adds a default lane: the run script is the one
    place that treats a task with no lane as deep (plan Closed Decision "Lane
    field, no default"). Each error names the task.
    """
    has_lane, has_reason = "lane" in task_meta, "lane_reason" in task_meta
    if not has_lane and not has_reason:
        return {}
    lane, reason = task_meta.get("lane"), task_meta.get("lane_reason")
    if not has_lane:
        errors.append(f"{label}: lane_reason needs a lane (fast or deep)")
        return {}
    if lane not in LANES:
        errors.append(f"{label}: lane must be fast or deep, not {lane!r}")
    if not isinstance(reason, str) or not reason.strip():
        errors.append(f"{label}: lane needs a nonempty lane_reason, one sentence saying why")
        return {}
    return {"lane": lane, "lane_reason": reason} if lane in LANES else {}


def milestone_error(meta, tasks, every):
    """The milestone rule's error for a plan, or None when the plan keeps the rule (FR-56).

    A plan with more than `every` tasks needs a task with `milestone_end: true`,
    unless its frontmatter gives the reason for having none in a nonempty
    `milestone_waiver`.
    """
    if len(tasks) <= every or any(t["milestone_end"] is True for t in tasks):
        return None
    waiver = meta.get("milestone_waiver")
    if isinstance(waiver, str) and waiver.strip():
        return None
    return (f"milestone rule: a plan with more than {every} tasks needs a task with milestone_end: true, "
            f"or a nonempty milestone_waiver in its frontmatter giving the reason ({len(tasks)} tasks, no milestone)")


CITATIONS = re.compile(r"\b(?:CD-[\w-]+|AERS|TC-[\w-]+)\b")


def contract_warnings(task, size):
    """Count declared paths without expanding globs against a partial checkout."""
    body, scopes = task["body"], set(task["write_scope"])
    warnings = []
    tests = {s for s in scopes if is_test_file(s) or s in TEST_FOLDERS}
    production = [s for s in scopes - tests if "src" in s.split("/")]
    if production and not tests and not re.search(r"(?im)^\s*(?:\*\*)?non-testable:(?:\*\*)?[ \t]+\S", body):
        warnings.append("horizontal split: include tests with src/ changes or give a Non-testable: reason")

    missing = set(task.get("test_cases", []))
    pinned = set()
    for line in body.splitlines():
        refs = set(CITATIONS.findall(line))
        if not refs:
            continue
        words = re.findall(r"\w+", CITATIONS.sub("", line).lower())
        if (len(words) < 2 or re.match(r"^[\s*\x60-]*(?:see|read|follow|consult|refer to|as per)\b", line, re.I)
                or set(words) <= {"and", "or", "per", "in", "the", "md", "see", "cases", "test", "tests"}):
            missing.update(refs)
        else:
            pinned.update(refs)
    if missing - pinned:
        warnings.append("inline rule text or expected behavior for " + ", ".join(sorted(missing - pinned)))
    for criterion in task["acceptance"]:
        check = acceptance_check(criterion)
        if check and check[0].strip() in ("true", ":", "exit 0"):
            warnings.append("replace self-passing Acceptance with a discriminating command")
            break

    reasons = []
    if len(scopes) > 7:
        reasons.append(f"{len(scopes)} write_scope entries")
    if size > 30 * 1024:
        reasons.append(f"{size} bytes (>30 KB)")
    subsystems = set()
    for path in scopes - tests:
        parts = path.split("/")
        if "src" in parts:
            start = parts.index("src") + 1
            subsystems.add(tuple(parts[:start + 1] if len(parts) > start + 1 else parts[:start]))
        elif len(parts) > 1 and parts[0] in ("apps", "packages", "services", "api", "web", "db", "ui"):
            subsystems.add(tuple(parts[:2] if len(parts) > 2 else parts[:1]))
    if len(subsystems) >= 2:
        reasons.append("multiple subsystems")
    if len({str(Path(t).parent) for t in tests}) >= 2:
        reasons.append("multiple test suites")
    if task.get("lane") == "deep":
        reasons.append("deep lane")
    if reasons and not re.search(r"\bv[1-9]\d*\b", task["title"], re.I):
        warnings.append(f"{', '.join(reasons)}: consider vertical v1 → v2 slices with tests in each")
    return [f"Task {task['id']}: {message}" for message in warnings]


def parse_plan(path, milestone_every=MILESTONE_EVERY):
    """Validate the plan at path and return what a run script acts on, with its checksum.

    milestone_every is the most tasks the plan may have with no milestone.
    """
    result = read_plan(path, milestone_every)
    warnings = []
    for task in result["tasks"]:
        # Preserve the legacy single-document plan object and its checksum.
        if "file" in task:
            warnings.extend(contract_warnings(task, (path / task["file"]).stat().st_size))
    if warnings:
        result["warnings"] = warnings
    result["content_fnv"] = content_fnv(result)
    return result


TASK_FILE = re.compile(r"([0-9]+)-[a-z0-9]+(?:-[a-z0-9]+)*\.md")
"""The name of a task file in a plan folder's `tasks/`: its task number, then a kebab-case title."""

TASK_KEYS = {"task", "title", "depends_on", "write_scope", "milestone_end", "test_cases", "lane", "lane_reason"}
"""The frontmatter keys a task file may carry; any other key is an error, so a typo is not silently ignored."""


def task_hash(path):
    """The hash a task is known by: `sha256:` and the hex SHA-256 of its file's bytes.

    The ledger records this value when a task is done, and a later run skips
    the task only while its file still has it, so any edit to the file
    reruns the task.
    """
    return "sha256:" + hashlib.sha256(Path(path).read_bytes()).hexdigest()


def task_directory(folder):
    """Prefer tasks even if empty. Hash the original paths of legacy plans."""
    current = folder / "tasks"
    legacy = folder / "stories"
    return legacy if legacy.is_dir() and not current.exists() else current


def folder_sha(folder):
    """The SHA-256 of a plan folder: one `<path>\\0<sha256 hex>\\n` line per file, sorted by path.

    It covers `plan.md` and every `tasks/*.md` and nothing else, so
    appending to `ledger.jsonl` as tasks finish does not change the plan's
    hash.
    """
    paths = [folder / "plan.md", *task_directory(folder).glob("*.md")]
    lines = sorted(f"{p.relative_to(folder).as_posix()}\0{hashlib.sha256(p.read_bytes()).hexdigest()}\n"
                   for p in paths if p.is_file())
    return hashlib.sha256("".join(lines).encode("utf-8")).hexdigest()


def new_result(plan_file, plan_sha, errors):
    """The empty result a plan's checks fill in, shared by a plan file and a plan folder."""
    return {"plan_file": str(plan_file), "plan_sha": plan_sha,
            "metadata": {}, "tasks": [], "closed_decisions": [], "expected_findings": [],
            "requirements": [], "prd": {"source": "", "exists": False, "sha": ""},
            "readiness": {"recorded": None, "current": False}, "errors": errors}


def frontmatter(lines, errors, label=""):
    """Return (text, end): the YAML frontmatter text of lines and the index of its closing `---`, or None on an error."""
    if not lines or lines[0] != "---":
        errors.append(f"{label}required YAML frontmatter is missing")
        return None
    try:
        end = lines.index("---", 1)
    except ValueError:
        errors.append(f"{label}YAML frontmatter is unterminated")
        return None
    return "\n".join(lines[1:end]), end


def read_index(lines, result, errors):
    """Check a plan's frontmatter and the text before its first task, and fill in the plan-wide fields.

    Returns (meta, body, visible, starts): the frontmatter mapping, the lines
    after it, the indexes of those outside code fences and the `## Task N:`
    headings found. Returns None when
    the frontmatter is missing or unterminated, since nothing else can be read.
    """
    split = frontmatter(lines, errors)
    if split is None:
        return None
    text, end = split
    meta = mapping(text, "frontmatter", errors)
    try:
        json.dumps(meta, allow_nan=False)
    except (ValueError, TypeError, RecursionError):
        errors.append("frontmatter must contain finite JSON-compatible YAML values")
        meta = {}
    result["metadata"] = meta
    source = meta.get("source_prd")
    if isinstance(source, str) and Path(source).is_file():
        result["prd"] = {"source": source, "exists": True, "sha": prd_sha(source)}
    elif isinstance(source, str):
        result["prd"]["source"] = source
    recorded = recorded_readiness(meta, errors)
    result["readiness"] = {"recorded": recorded,
                           "current": bool(recorded and recorded["prd_sha"] == result["prd"]["sha"])}
    for field in ("slug", "source_prd", "intent", "type"):
        value = meta.get(field)
        if not isinstance(value, str) or not value.strip() or PLACEHOLDER.fullmatch(value):
            errors.append(f"frontmatter requires a substantive string: {field}")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", str(meta.get("slug", ""))):
        errors.append("slug must be kebab-case")
    if meta.get("type") not in ("bug", "feature", "refactor", "infra"):
        errors.append("type must be bug, feature, refactor, or infra")
    body = lines[end + 1:]
    visible = list(outside_fences(body))
    nonblank = [body[i] for i in visible if body[i].strip()]
    if not nonblank or not nonblank[0].startswith("# "):
        errors.append("first content after frontmatter must be an H1 title")
    starts = [(i, TASK.fullmatch(body[i])) for i in visible if TASK.fullmatch(body[i])]
    header_end = starts[0][0] if starts else len(body)
    header = [body[i] for i in visible if i < header_end]
    if not any(re.match(r"^\*\*Source:\*\*\s+\S", line) for line in header):
        errors.append("a nonempty **Source:** line is required before tasks")
    result["closed_decisions"] = [re.sub(r"^[-*]\s+", "", line).strip()
                                  for line in section_lines(body, visible, "Closed Decisions")
                                  if re.match(r"^[-*]\s+\S", line)]
    # `critical` is set only when the entry carries the marker, so a plan
    # without one keeps its content checksum.
    result["expected_findings"] = [
        {"file": m.group(1), "target": m.group(2), **({"critical": True} if m.group(3) else {}),
         "reason": m.group(4).strip()}
        for m in (re.match(r"^[-*]\s+`([^`]+)`\s+—\s+`([^`]+)`\s+—\s+(?:(critical)\s+—\s+)?(\S.*)$", line)
                  for line in section_lines(body, visible, "Expected Findings")) if m]
    result["requirements"] = requirement_ids(
        [line for line in header if line.startswith("**Source:**")]
        + section_lines(body, visible, "Requirement trace"))
    if not documentation_bullet(body, visible):
        errors.append('Closed Decisions needs a bullet that starts "Documentation:" '
                      "stating the documentation requirement")
    for i in visible:
        if re.match(r"^## (?:Waves\b|Parallel Execution\b|--- WAVE\b)", body[i]):
            errors.append(f"line {end + i + 2}: migrate legacy wave/lane metadata to dependencies")
        if re.match(r"^#{1,6}\s+Task\b", body[i]) and not TASK.fullmatch(body[i]):
            errors.append(f"invalid task heading: {body[i]}")
    return meta, body, visible, starts


def read_task(task_id, title, task_meta, chunk, label, errors):
    """Check one task's settings and body, and return (task, raw_cases).

    task_meta is the task's settings mapping, from a task's yaml block or a
    task file's frontmatter, and chunk the body lines after it. raw_cases is
    the task's `test_cases` value as written, or None, for the Test Case
    ownership check. Every error starts with label.
    """
    deps, scopes = task_meta.get("depends_on"), task_meta.get("write_scope")
    if not isinstance(deps, list) or not all(type(d) is int and d > 0 for d in deps):
        errors.append(f"{label}: depends_on must be a list of positive integer IDs")
        deps = []
    if len(set(deps)) != len(deps):
        errors.append(f"{label}: duplicate dependencies")
    if not isinstance(scopes, list) or not scopes or not all(valid_scope(s) for s in scopes):
        errors.append(f"{label}: write_scope requires nonempty repository-relative paths/globs")
        scopes = []
    if type(task_meta.get("milestone_end")) is not bool:
        errors.append(f"{label}: milestone_end must be a YAML boolean")
    acceptance, in_acceptance = [], False
    for i in outside_fences(chunk):
        line = chunk[i].strip()
        if line == "**Acceptance:**":
            in_acceptance = True
        elif in_acceptance and (line.startswith("#") or re.match(r"^\*\*.+:\*\*", line)):
            in_acceptance = False
        elif in_acceptance and re.match(r"^[-*] \S", line):
            criterion = line[2:].strip()
            if PLACEHOLDER.fullmatch(criterion):
                errors.append(f"{label}: placeholder acceptance criterion")
            elif not acceptance_check(criterion):
                errors.append(f"{label}: Acceptance bullet is not a command a script can run; "
                              f"write it as `<command>` exits <n>: {criterion}")
            acceptance.append(criterion)
    if not acceptance:
        errors.append(f"{label}: missing nonempty **Acceptance:** bullets")
    # The lane keys are added only when the task carries them, so tasks
    # sit inside content_fnv and a lane-free plan keeps its checksum (FR-67).
    task = {"id": task_id, "title": title,
            "depends_on": deps, "write_scope": scopes,
            "milestone_end": task_meta.get("milestone_end"),
            **task_lane(task_meta, label, errors),
            "acceptance": acceptance,
            "body": "\n".join(chunk).strip()}
    return task, task_meta.get("test_cases")


def read_plan(path, milestone_every=MILESTONE_EVERY):
    """Parse and check the plan at path; every problem found is listed in the result's errors.

    path is a plan file or a plan folder (see :func:`read_folder`). When the
    AERS beside the plan's source_prd holds a Test Cases section, the section
    and the tasks' ownership of its cases are checked too, and the result
    gains `test_cases`, the rows the plan owns (FR-61, FR-63).
    """
    if path.is_dir():
        return read_folder(path, milestone_every)
    errors = []
    raw = path.read_bytes()
    lines = raw.decode("utf-8-sig").splitlines()
    result = new_result(path, hashlib.sha256(raw).hexdigest(), errors)
    parsed = read_index(lines, result, errors)
    if parsed is None:
        return result
    meta, body, visible, starts = parsed
    if not starts:
        errors.append("no ## Task N: Title sections")
    raw_cases = []
    for index, (start, match) in enumerate(starts):
        stop = starts[index + 1][0] if index + 1 < len(starts) else len(body)
        # A later non-task H2 ends the task; its bullets cannot prove this task.
        stop = next((i for i in visible if start < i < stop and body[i].startswith("## ")), stop)
        chunk = body[start + 1:stop]
        while chunk and not chunk[0].strip():
            chunk.pop(0)
        task_id = int(match.group(1))
        label = f"Task {task_id}"
        task_meta = {}
        if not chunk or chunk[0].strip() != "```yaml":
            errors.append(f"{label}: first content must be a fenced yaml metadata block")
        else:
            try:
                close = next(i for i in range(1, len(chunk)) if chunk[i].strip() == "```")
                task_meta = mapping("\n".join(chunk[1:close]), label, errors)
                chunk = chunk[close + 1:]
            except StopIteration:
                errors.append(f"{label}: unterminated metadata block")
        task, cases = read_task(task_id, match.group(2), task_meta, chunk, label, errors)
        result["tasks"].append(task)
        raw_cases.append(cases)
    return check_graph(result, meta, raw_cases, milestone_every)


def read_task_file(folder, path, errors):
    """Read one task file of a plan folder, and return (task, raw_cases), or None when it has no usable id.

    The file's frontmatter holds the task's settings plus `task` and
    `title`; the rest of the file is the task's body. The task also carries
    `hash` (:func:`task_hash`) and `file`, its path in the folder; both sit
    inside `content_fnv`. Every error names the file.
    """
    rel = path.relative_to(folder).as_posix()
    lines = path.read_bytes().decode("utf-8-sig").splitlines()
    split = frontmatter(lines, errors, f"{rel}: ")
    if split is None:
        return None
    text, end = split
    meta = mapping(text, rel, errors)
    if path.parent.name == "stories" and "story" in meta and "task" not in meta:
        meta["task"] = meta.pop("story")
    for key in sorted(set(meta) - TASK_KEYS):
        errors.append(f"{rel}: unknown frontmatter key {key}")
    task, title = meta.get("task"), meta.get("title")
    if type(task) is not int or task < 1:
        errors.append(f"{rel}: task must be a positive integer")
        return None
    if int(TASK_FILE.fullmatch(path.name).group(1)) != task:
        errors.append(f"{rel}: the file's number must equal its task value {task}")
    if not isinstance(title, str) or not title.strip():
        errors.append(f"{rel}: title must be a nonempty string")
        title = ""
    chunk = lines[end + 1:]
    task, cases = read_task(task, title, meta, chunk, f"Task {task} ({rel})", errors)
    task.update({"hash": task_hash(path), "file": rel})
    return task, cases


def read_folder(folder, milestone_every=MILESTONE_EVERY):
    """Parse and check a plan folder: `plan.md`, the index, and one file per task in `tasks/`.

    `plan.md` is checked as a plan file is, but holds no `## Task` heading;
    each task lives in `tasks/<number>-<kebab-title>.md` instead. Tasks are
    listed in task order, and the graph, overlap, milestone and Test Case
    checks run on them as on a plan file's tasks. `plan_sha` is
    :func:`folder_sha`. Errors from `plan.md` start with `plan.md:`.
    """
    errors = []
    lines = (folder / "plan.md").read_bytes().decode("utf-8-sig").splitlines()
    result = new_result(folder, folder_sha(folder), errors)
    index_errors = []
    parsed = read_index(lines, result, index_errors)
    errors.extend(f"plan.md: {e}" for e in index_errors)
    if parsed is None:
        return result
    meta, body, _, starts = parsed
    for start, _ in starts:
        errors.append(f"plan.md: a task belongs in tasks/, not under a heading: {body[start]}")
    directory = task_directory(folder)
    entries = sorted(directory.iterdir()) if directory.is_dir() else []
    tasks, seen = [], {}
    for path in entries:
        rel = path.relative_to(folder).as_posix()
        if not path.is_file() or not TASK_FILE.fullmatch(path.name):
            errors.append(f"{rel}: not a task file; tasks/ holds only <number>-<kebab-title>.md files")
            continue
        read = read_task_file(folder, path, errors)
        if read is None:
            continue
        task_id = read[0]["id"]
        if task_id in seen:
            errors.append(f"{rel}: task {task_id} is also the task of {seen[task_id]}")
            continue
        seen[task_id] = rel
        tasks.append(read)
    if not tasks:
        errors.append("tasks/ holds no task file")
    tasks.sort(key=lambda read: read[0]["id"])
    result["tasks"] = [task for task, _ in tasks]
    return check_graph(result, meta, [cases for _, cases in tasks], milestone_every)


def check_graph(result, meta, raw_cases, milestone_every):
    """Run the checks that span a plan's tasks, shared by a plan file and a plan folder, and return result.

    These are Test Case ownership, unique ascending ids, known dependencies,
    cycles, write_scope overlap between unordered tasks and the milestone rule.
    """
    errors = result["errors"]
    source = meta.get("source_prd")
    aers = Path(source).parent / "AERS.md" if result["prd"]["exists"] else None
    rows, section_errors = read_test_cases(aers) if aers and aers.is_file() else (None, [])
    errors.extend(section_errors)
    if rows is None:
        for task, raw in zip(result["tasks"], raw_cases):
            if raw is not None:
                errors.append(f"Task {task['id']}: test_cases needs a Test Cases section in the AERS "
                              "beside source_prd, and there is none")
    else:
        result["test_cases"] = case_ownership(result["tasks"], raw_cases, rows, result["requirements"], errors)
    tasks = result["tasks"]
    ids = [t["id"] for t in tasks]
    if ids != sorted(set(ids)):
        errors.append("task IDs must be unique and ascending")
    by_id = {t["id"]: t for t in tasks}
    for task in tasks:
        for dep in task["depends_on"]:
            if dep not in by_id or dep == task["id"]:
                errors.append(f"Task {task['id']}: unknown or self dependency {dep}")
    ancestors = {}
    def visit(task_id, trail):
        if task_id in trail:
            raise ValueError(f"dependency cycle involving Task {task_id}")
        if task_id not in ancestors:
            found = set()
            for dep in by_id[task_id]["depends_on"]:
                if dep in by_id:
                    found.add(dep)
                    found.update(visit(dep, trail | {task_id}))
            ancestors[task_id] = found
        return ancestors[task_id]
    try:
        for task_id in by_id:
            visit(task_id, set())
    except (ValueError, RecursionError) as exc:
        errors.append(str(exc))
        return result
    for i, a in enumerate(tasks):
        for b in tasks[i + 1:]:
            if a["id"] in ancestors[b["id"]] or b["id"] in ancestors[a["id"]]:
                continue
            collision = next(((x, y) for x in a["write_scope"] for y in b["write_scope"] if overlap(x, y)), None)
            if collision:
                errors.append(f"Tasks {a['id']} and {b['id']} may overlap: {collision}; narrow scopes or add a dependency")
    milestone = milestone_error(meta, tasks, milestone_every)
    if milestone:
        errors.append(milestone)
    return result


def repo_commands(instructions):
    """The lint, build and test commands of an instruction file's `## Commands` section, by kind.

    A file that is missing, or has no such section, gives none, so a plan is
    then checked as before.
    """
    try:
        lines = instructions.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return {}
    commands, inside = {}, False
    for line in lines:
        if line.startswith("## "):
            inside = line.strip() == "## Commands"
        elif inside:
            match = re.match(r"^(lint|build|test):\s*(\S.*)$", line)
            if match:
                commands[match.group(1)] = match.group(2).strip()
    return commands


def repeated_commands(tasks, commands):
    """One error for each Acceptance bullet that is exactly a repo command.

    The run script runs the repo's lint, build and test commands once after
    every task's commit, so a bullet that names one of them alone makes the
    task's agent and the task's check each run it again. A bullet that joins
    the command to another with `&&` proves something more and is left alone.
    """
    by_command = {command: kind for kind, command in commands.items()}
    errors = []
    for task in tasks:
        for bullet in task.get("acceptance", []):
            command, expected = acceptance_check(bullet) or ("", None)
            kind = by_command.get(command.strip()) if expected == 0 else None
            if kind:
                errors.append(f"Task {task['id']}: Acceptance repeats the repo's {kind} command "
                              f"`{command.strip()}`, which the run script runs after every task; "
                              "remove the bullet")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="a plan file, or a plan folder holding plan.md and tasks/")
    parser.add_argument("--json", action="store_true", help="emit parsed graph, plan hash and errors")
    parser.add_argument("--prd-sha", action="store_true",
                        help="print the hash of the PRD folder that holds the given requirements file, and stop")
    parser.add_argument("--milestone-every", type=int, default=MILESTONE_EVERY, metavar="N",
                        help=f"the most tasks a plan may have with no milestone (default {MILESTONE_EVERY})")
    parser.add_argument("--instructions", type=Path, default=Path("CLAUDE.md"), metavar="FILE",
                        help="the file whose ## Commands names the repo's lint, build and test commands "
                             "(default CLAUDE.md in the working directory)")
    parser.add_argument("--save", type=Path, metavar="FILE",
                        help="with --json: write the object to FILE and print its index in place of it")
    parser.add_argument("--part", type=int, metavar="N",
                        help="print part N of the file --save wrote, which is given as the path, and stop")
    args = parser.parse_args()
    if args.milestone_every < 1:
        parser.error("--milestone-every must be a positive integer")
    if args.save and not args.json:
        parser.error("--save needs --json")
    if args.part is not None:
        try:
            parts = plan_parts(json.loads(args.path.read_text(encoding="utf-8")))
        except (OSError, UnicodeError, ValueError) as exc:
            print(f"FAIL: {args.path} is not a saved plan: {exc}")
            return 1
        if not 1 <= args.part <= len(parts):
            print(f"FAIL: {args.path} has parts 1 to {len(parts)}, not {args.part}")
            return 1
        print(canonical(parts[args.part - 1]))
        return 0
    if args.prd_sha:
        if not args.path.is_file():
            print(f"FAIL: {args.path} is not a file")
            return 1
        print(prd_sha(args.path))
        return 0
    try:
        result = parse_plan(args.path, args.milestone_every)
    except (OSError, UnicodeError, ValueError) as exc:
        result = {"errors": [str(exc)]}
    result["errors"].extend(repeated_commands(result.get("tasks", []), repo_commands(args.instructions)))
    # A plan that could not be read at all has nothing to cut into parts, so it is printed whole.
    if not args.json:
        for warning in result.get("warnings", []):
            print(f"WARNING: {warning}")
    if args.json and args.save and "tasks" in result:
        args.save.parent.mkdir(parents=True, exist_ok=True)
        args.save.write_text(json.dumps(result), encoding="utf-8")
        print(json.dumps(plan_index(result), indent=2))
    elif args.json:
        print(json.dumps(result, indent=2))
    elif result["errors"]:
        print("FAIL:\n" + "\n".join(f"- {e}" for e in result["errors"]))
    else:
        print(f"Structural validation passed: {args.path}; semantic/readiness review still required.")
    return int(bool(result["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
