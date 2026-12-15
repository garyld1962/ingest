---
name: plan-format
description: "Canonical plan document format produced by /execute-prd and consumed by /execute-plan's runtime workflow. Defines frontmatter, task metadata (depends_on, milestone_end), and mechanical acceptance blocks. Not user-invokable."
user-invocable: false
internal: true
kind: reference
---

# Plan Format (compiler ↔ runtime contract)

A plan is written as one markdown file, in the format below. A plan to
run is a folder: `/execute-prd` splits the file with `plan_split.py` into
`plan.md` (the index) and one file per task under `tasks/`, and
`/execute-plan` refuses a single-file plan. "Plan folder" in
`shared/workflow-contracts/references/plan-format.md` (copied to
`validate-plan/references/plan-format.md`) defines the folder, the task
file and the done ledger.

`validate_plan.py` parses a plan file or folder; this document
is the source of truth both for the author (execute-prd step 7) and
for that parser
(`validate_plan.py --json`, which the run script reads through one relay agent).

## Frontmatter (YAML, required)

    ---
    slug: <kebab-case plan id>
    source_prd: <path or ADO/Linear ref>
    intent: <one-sentence goal, verbatim usable as pr_description>
    type: bug | feature | refactor | infra
    readiness:                 # optional; written by the plan's author
      verdict: Ready | Partially ready | Not ready
      prd_sha: <64 hex characters>
      structural: <integer>
      ontology: <the Ontology: line, e.g. Ready, Partial, Absent (trivial domain)>
      composite: <integer>
      gaps: [<one line per gap>]
    ---

`readiness` records the readiness verdict the author scored for the PRD,
with the hash of the PRD it was scored on. `prd_sha` is what
`validate_plan.py --prd-sha <source_prd>` prints: a hash of every `.md`
file in the folder that holds `source_prd`. A run uses the recorded
verdict while that hash still matches, and scores the PRD itself when the
plan records none or the PRD has changed. Without the block the same PRD
can get a different verdict on different runs.

## Body structure

- H1 title.
- `**Source:**` line referencing the original artefact. A plan that covers
  only part of its PRD names the Requirements it covers here (for example
  `FR-27 to FR-32`). The PRD acceptance Stage then raises a Finding only for
  an unmet criterion that cites one of them and lists the others as outside
  the plan. A plan that names none is checked against every criterion.
- `## Closed Decisions` — bullets; each is tablestakes for
  the runtime (workers may not re-litigate them). The section is
  required and must hold a bullet that starts `Documentation:` and
  states the documentation requirement (every agent that writes or
  fixes code writes Documentation Comments only where the Documentation
  Standard for the file's language calls for one). Plan validation
  rejects a plan without it.
- Optional `## Expected Findings` — bullets of the form
  `` `<file>` — `<target>` — <reason> ``. Each declares a review finding
  the plan author knows the change will raise and accepts in advance. The
  runtime records a high Finding on `<file>` whose
  fingerprint target equals `<target>`, or whose summary contains it, as
  Accepted risk and does not try to fix it. An entry accepts a critical
  Finding only when it is marked:
  `` `<file>` — `<target>` — critical — <reason> ``. Without the marker a
  critical Finding that matches stays Open and enters the fix loop, and
  an Accepted risk that a later report raises to critical returns to
  Open: a reviewer who rates the fault critical has found something
  worse than the author accepted. Use it
  only for faults the plan keeps on purpose (test fixtures, a known issue
  with a named follow-up); `<target>` must be specific enough that an
  unrelated finding on the same file cannot match.
- One or more `## Task N: <title>` sections, N unique and ascending.

## Task section metadata (replaces the old ## Waves / lane tables)

Each task section starts with a fenced metadata block:

    ```yaml
    depends_on: []          # task numbers that must complete first
    write_scope:            # globs this task may modify
      - src/api/**
    test_cases: [TC-1]      # optional; AERS Test Case ids this task proves
    lane: fast              # optional; fast | deep, set by the lane rule below
    lane_reason: <one sentence>   # required with lane, and only with lane
    milestone_end: false    # true → runtime runs a review gate after it
    ```

`lane` is `fast` or `deep`. `lane_reason` is one sentence that says why.
A task carries both or neither; validation rejects any other lane value, a
`lane` with no reason and a reason with no `lane`. A plan names a lane and
never a model: the run maps each lane to a model.

### The lane rule

A task is **fast** unless one of these holds:

1. Its `write_scope` covers a path that the repo's `adversarial_triggers`
   setting names. A mistake there costs the most and is the least likely
   to be caught by the task's own tests.
2. It must settle a design choice that later tasks build on and that the
   requirements, the AERS and the plan's closed decisions leave open.
   Settle the choice in the plan where you can, and the task is fast.

Such a task is **deep**.

The number of Test Cases a task owns, the number of files it writes and
how much code it needs are not reasons for the deep lane. A task with
clear text and mechanical acceptance checks is fast, whatever its size.

The `lane_reason` of a deep task names the clause and the path or the
choice. For a fast task it says what the task builds. A worked example
of a fast reason: "seven endpoints whose requests, answers and refusals
the AERS states row by row".

When the planner cannot tell which lane a task belongs in, it marks the
task fast and says in the reason what it could not settle. The run moves
a fast task to the deep lane on its own when an attempt fails, so a wrong
`fast` costs one cheap attempt, and a wrong `deep` costs the dearer model
on every task.

`test_cases` lists the Test Cases of the AERS that the task owns; the
task writes one test or more for each, with the case id in the test's
name. `validate_plan.py` reads `AERS.md` beside `source_prd`. When it
holds a `### Test Cases` section, every case of a Requirement the plan
names must be owned by exactly one task (all of the section's cases when
the plan names no Requirement), a task may name only cases the section
holds, and a task that owns a case must have a test file in its
`write_scope` (a path under a `test`, `tests`, `__tests__`, `spec` or
`specs` folder, or a file name matching `test_*`, `*_test.*`, `*.test.*`,
`*.spec.*`, `*Test.*` or `*Tests.*`). When the AERS is absent or has no
such section, no task may carry `test_cases`.

Dependency structure IS the parallelism declaration: tasks whose
`depends_on` are all satisfied and whose `write_scope` globs are
mutually disjoint run as one parallel group in isolated worktrees.
No separate `## Waves` section, no lane registry, no max-team rule —
the runtime computes groups and caps concurrency itself.

### The ordering rules

A dependency says one task needs another's result. Do not chain every
task to the one before it as a default: that makes the whole plan serial.

1. **Give a task only the dependencies it needs.** A task depends on
   another when it reads a file the other writes, uses a contract the
   other creates, or writes a file the other also writes. Two tasks with
   none of these get no dependency between them.
2. **Name a shared test resource, then order around it.** When tasks
   share a database, a fixed port or another resource that only one test
   run can hold, say so in a Closed Decision that names the resource and
   the tasks that use it. Order those tasks among themselves. A task that
   uses none of the resource stays free to run beside them.
3. **Put the risky check first.** A task that confirms an assumption the
   requirements mark as unchecked, or that adds a check scanning the
   whole repository (a secret scan, a licence scan, a lint rule), comes
   straight after the task that creates the project. A conflict it finds
   then stops the run before the features are built, not after.
4. **Say what a task in a worktree needs.** A task that can run beside
   another works in a fresh worktree with no installed dependencies and
   no ignored files. When the project needs an install step first, state
   it in a Closed Decision.

Single-owner surfaces (root manifests, lockfiles, shared types,
migrations, generated files) must appear in exactly one task's
`write_scope`. Overlap between two dependency-independent tasks is a
validation error (execute-prd step 8 checks it; the runtime re-checks
and serialises the pair if found).

## Acceptance blocks

Each task ends with `**Acceptance:**` bullets. Every bullet is a command
a script can run and the exit code it must return: `` `<command>` exits
<n> `` or `` `<command>` exits with <n> ``, with the command in backticks
at the start of the bullet. Words may follow the number.
`validate_plan.py` refuses a task with any other bullet and names the
task and the bullet. The run reads a bullet by the same rule, so
it runs every bullet of a plan that validates.

Write an observable as a command that compares it, not in words. Not
`` `node bin/greet.mjs World` prints `Hello, World!` ``, which no script
can run, but
`` `test "$(node bin/greet.mjs World)" = "Hello, World!"` exits 0 ``.

The run script runs the repo's `lint`, `build` and `test` commands once
after every task's commit. So:

- **Do not repeat a repo command.** A bullet that is exactly the repo's
  lint, build or test command proves nothing new and makes the task's
  agent and the task's check each run it again. `validate_plan.py`
  refuses such a bullet. A bullet that joins the command to another check
  with `&&` is fine.
- **Run the task's own tests.** Where a suite is not part of the repo's
  test command, or is slow to start, the bullet names the task's own
  test files, not the whole suite: `pnpm exec playwright test
  tests/e2e/auth.spec.ts`, not `pnpm test:e2e`. The whole of such a suite
  runs in the last task that adds to it, and in the plan's final task.

## Milestones

`milestone_end: true` on a task triggers the runtime's review gate
after that task's group completes. If no task sets it, the plan has no
milestones and the run records the Milestone review Skipped with reason
`no milestones`.
