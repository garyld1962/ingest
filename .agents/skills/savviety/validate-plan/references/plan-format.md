# Task graph plan contract

This contract is shared by the native Claude, Codex, AGY and Copilot workflows. Its source
is `shared/workflow-contracts/`; the installer ships a complete copy with each
platform. Run `bin/sync-native-contracts` after changing the source.

An execution plan has required YAML frontmatter, an H1, a `**Source:**` line,
and unique, ascending `## Task N: Title` sections. The source can be a file or
ticket reference. Supported types are `bug`, `feature`, `refactor`, and `infra`.

````markdown
---
slug: add-export
source_prd: docs/plans/PRD-export.md
intent: Let users export their own saved items.
type: feature
---
# Add item export

**Source:** docs/plans/PRD-export.md

## Closed Decisions
- **Format:** CSV with a header. Source: PRD acceptance criterion AC-1.
- Documentation: every agent that writes or fixes code in this plan writes Documentation Comments only where the Documentation Standard for the file's language calls for one, and those comments are planned work.

## Task 1: Define the export contract
```yaml
depends_on: []
write_scope: [src/contracts/export.ts, tests/export-contract.test.ts]
milestone_end: false
```
Define fields and serialization rules without changing the public API.

**Acceptance:**
- `npm test -- export-contract` exits 0, including a quoted-comma fixture.

## Task 2: Implement export
```yaml
depends_on: [1]
write_scope: [src/export/**, tests/export.test.ts]
milestone_end: true
```
Implement AC-1 against the contract from Task 1.

**Acceptance:**
- `npm test -- export` exits 0; a two-item export has one header and two rows.
````

## Plan folder

`/execute-plan` runs only a plan folder. `docs/plans/<name>/` holds:

- `plan.md`, the index: the frontmatter, H1, `**Source:**` line, Closed
  Decisions and any other plan-wide section, with no `## Task` heading.
- `tasks/NN-<kebab-title>.md`, one file per task. The file's number is
  its task number.
- `ledger.jsonl`, the done ledger. It is absent until the first task is
  done.

Dependencies and scope live only in the task files; a script derives the
order. A task file has YAML frontmatter, then the body and its
`**Acceptance:**` bullets:

```markdown
---
task: 2
title: Implement export
depends_on: [1]
write_scope: [src/export/**, tests/export.test.ts]
milestone_end: true
test_cases: [TC-4]
---
Implement AC-1 against the contract from Task 1.

**Acceptance:**
- `npm test -- export` exits 0
```

`test_cases`, `lane` and `lane_reason` are optional, as they are on a task.
Any other key is an error. A task is task `id: N` in `--json`, which also
gives each task its file's `hash` (`sha256:` and the SHA-256 of the file)
and its `file`. For a folder, `plan_sha` covers `plan.md` and the task
files, not `ledger.jsonl`, so recording a done task does not change it.

`plan_split.py <plan.md>` converts a single-file plan into a folder of the
same name and removes the file.

`ledger.py record` writes one JSON object per line when a task's checks
pass, and commits the ledger file alone with the subject
`chore(ledger): task <ids> done`:

```json
{"at":"2026-12-03T14:22:10Z","checks":5,"commit":"<40 hex>","hash":"sha256:<64 hex>","kind":"task","run":"planner-app--20261203T140000Z","task":2,"tests":"passed","v":5}
```

A task is skipped when its file's hash equals the hash on its latest
ledger line and that line's commit is an ancestor of `HEAD`. Editing a done
task reruns that task alone. This is a stated exception to hashing a task
with its dependencies: the test suite is the only re-check of finished work.

That is the Workflow path's rule. The step script (`run.py`) also builds
again every task that depends on a task built again: there a task counts
as done only when every task it depends on does, and each dependency's
ledger commit is an ancestor of, or the same as, the task's own, or differs
from it in nothing but the ledger file (`ledger.standing`).

## Ownership and ordering

- The first nonblank content after each task heading is its YAML block.
  `depends_on` is a list of integer task IDs; `write_scope` is a nonempty list
  of repository-relative paths or globs; `milestone_end` is a boolean.
- Paths have no absolute roots, traversal, backslashes, brace expansion, or
  negation. Name a directory's descendants with `path/**`. Quote glob values
  beginning with `*` so YAML does not interpret them as aliases.
- Dependencies must exist, be acyclic, and include prerequisites such as
  contracts, migrations, or generated clients. Transitive dependencies count.
- Tasks that can run concurrently must have provably disjoint write scopes.
  Serialize overlapping tasks with a dependency, even when their current
  edits happen to touch different lines. Assign manifests, lockfiles, shared
  exports, migrations and generated files to an explicit owner at a time.
- The validator conservatively compares glob prefixes. If it cannot prove
  disjointness, narrow the scopes or serialize the tasks. It cannot discover
  undeclared writes: the executor must also check the actual changed files.
- `milestone_end: true` pauses dispatch for review after that task's group
  finishes. A plan with no `milestone_end: true` task skips the Milestone
  review (recorded Skipped with reason `no milestones`). Final repository
  gates always run, regardless of milestone placement.
- Milestone rule: a plan with more than 5 tasks needs at least one task with
  `milestone_end: true`. `validate_plan.py --milestone-every <n>` changes the
  number, and the repo setting `milestone_every` carries it. A plan that
  should have no milestone gives the reason in a nonempty frontmatter string,
  `milestone_waiver: <reason>`; without one, the validator reports an error
  that starts `milestone rule:`.
- Each Milestone review reads only the diff of its own milestone: from the
  commit the previous milestone's tasks ended at (the run's base commit for
  the first milestone) to `HEAD`. Its Findings go through the Triage Judge and
  Triage Policy like any other Stage's.
- `test_cases` is an optional list of Test Case ids, such as
  `test_cases: [TC-1, TC-2]`. It names the cases of the AERS Test Cases
  section that the task proves. The task writes one test or more for each,
  with the case id in the test's name.
- `lane` is optional and is `fast` or `deep`; `lane_reason` is one sentence
  saying why. A task carries both or neither: the validator rejects any other
  lane value, a `lane` with no `lane_reason` or an empty one, and a
  `lane_reason` with no `lane`, each error naming the task. A plan names a
  lane, never a model. `--json` prints `lane` and `lane_reason` on a task only
  when the task carries them, and `content_fnv` covers them, so a plan with no
  lane prints the same object and checksum as before lanes existed. The
  validator never adds a lane; the run script runs a task with no lane in the
  deep lane. The rule for choosing a lane lives in
  `claude/_internal/plan-format/SKILL.md`.
- A task depends on another only when it reads a file the other writes, uses
  a contract the other creates, or writes a file the other also writes. A
  plan does not chain every task to the one before it by default. Tasks that
  share a resource only one test run can hold, such as a database or a fixed
  port, are ordered among themselves, and a Closed Decision names the
  resource. A task that confirms an unchecked assumption, or adds a check
  that scans the whole repository, comes straight after the task that
  creates the project.
- Dependencies are the scheduling authority. Do not also author `## Waves`,
  lane tables, `## Parallel Execution`, or wave markers. Migrate older plans
  explicitly, preserving requirements and dependencies, before executing them.

## Acceptance and decisions

Each task has an `**Acceptance:**` block with nonempty bullets. Every bullet
is a command a script can run and the exit code it must return:

```markdown
- `<command>` exits <n>
- `<command>` exits with <n>
```

The command is in backticks at the start of the bullet, and words may follow
the number. `validate_plan.py` refuses a task with a bullet of any other
form, with an error that names the task and the bullet:
`Task 2 (tasks/02-cli.md): Acceptance bullet is not a command a script can
run`. `verify.py` reads a bullet with the same function, so every bullet of a
plan that validates is run. Before this rule a bullet in words was never run,
and its task's gate was never met.

Write an observable as a command that compares it. For output, compare the
output: `` `test "$(node bin/greet.mjs World)" = "Hello, World!"` exits 0 ``.
A command must prove the promised behavior. The script checks the form; the
reviewer checks relevance and sufficiency.

The run script runs the repo's lint, build and test commands once after every
task's commit, so an Acceptance bullet does not repeat one. `validate_plan.py`
reads those commands from the `## Commands` section of `CLAUDE.md` in the
working directory, or of the file given with `--instructions`, and rejects a
bullet that is exactly one of them with an error that starts
`Task <id>: Acceptance repeats the repo's <kind> command`. A bullet that joins
the command to another check with `&&` passes. With no such file or section
the check is skipped. A bullet for a suite the test command does not include
names the task's own test files, and the whole of that suite runs in the last
task that adds to it and in the final task.

An optional `## Expected Findings` section lists bullets of the form
`` `<file>` — `<target>` — <reason> ``. A high Finding on that
file whose fingerprint target equals `<target>`, or whose summary contains it,
becomes Accepted risk and does not enter the fix loop. An entry accepts a
critical Finding only when it is written
`` `<file>` — `<target>` — critical — <reason> ``; without the marker a
critical Finding that matches stays Open and is fixed.

Every plan has a `## Closed Decisions` section with a bullet that starts
`Documentation:` followed by the documentation requirement. Use this wording:

```markdown
- Documentation: every agent that writes or fixes code in this plan writes Documentation Comments only where the Documentation Standard for the file's language calls for one, and those comments are planned work.
```

`validate_plan.py` rejects a plan without such a bullet with the error
`Closed Decisions needs a bullet that starts "Documentation:" stating the
documentation requirement`. The section runs to the next H1 or H2 heading, and
a bullet inside a code fence does not count.

## Test Cases

`validate_plan.py` reads the file `AERS.md` in the folder of the plan's
`source_prd`. When that AERS holds a `### Test Cases` section under its
Verification Matrix, the validator checks the section and the plan's
`test_cases` lines:

- The section has a `Covers:` line naming the Requirements it covers and a
  table with the columns Id, Requirement, Kind, Case and Layer. Each id is
  `TC-<number>` and unique; each Requirement is one the `Covers:` line names;
  each kind is `normal`, `boundary` or `failure`; each layer is one the
  Verification Matrix names. Every covered Requirement has a case of kind
  `normal`, unless an entry under a list headed "Not tested automatically"
  starts with its id and gives a reason.
- Every case of a Requirement the plan names (on its `**Source:**` line or
  in `## Requirement trace`) is owned by exactly one task. A plan that names
  no Requirement owns every case in the section.
- A task names only cases the section holds.
- A task that owns a case has a test file in its `write_scope`. An entry is a
  test file when one of its folders is named `test`, `tests`, `__tests__`,
  `spec` or `specs`, or its file name matches `test_*`, `*_test.*`,
  `*.test.*`, `*.spec.*`, `*Test.*` or `*Tests.*`.

Each error names the case, row, Requirement or task at fault. With a section,
`--json` prints each task's `test_cases` and a top-level `test_cases` list of
the rows the plan owns (`id`, `requirement`, `kind`, `case`, `layer`), and
`content_fnv` covers them. When there is no AERS or no section, no task may
carry `test_cases`, and the result and its `content_fnv` are as they were
before Test Cases existed.

Retain requirement IDs, scope limits, rollback obligations and closed decisions.
Record the authority for each closed decision. Check referenced decision records
before changing governed files. Do not turn unresolved product choices into
assumptions. Explicitly list open decisions; block only those affecting execution.

`validate_plan.py` needs Python 3 and PyYAML. It only reads the plan and emits
diagnostics or JSON (`--json`), including a SHA-256 of the exact plan bytes.
It never executes acceptance commands. Missing prerequisites or malformed YAML
are failures, not permission to skip validation.

## Existing plans

Read `stories/NN-*.md` and its `story` field only when `tasks/` is absent.
Keep the original paths and bytes when checking hashes. The Completion Ledger
reads old `story` entries alongside new `task` entries. Append only v5 entries.
