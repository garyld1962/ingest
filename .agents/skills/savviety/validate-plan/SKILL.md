---
name: validate-plan
description: "Lightweight readiness gate for a plan folder or file: checks structure, task discreteness, acceptance criteria, milestones, and forbidden placeholders."
---

# $validate-plan — Plan Readiness Gate

**Purpose:** Verify a plan file is structurally ready for execution. Fail
fast with actionable errors. This is a lightweight gate, not a deep
critique — it catches mechanical problems that would cause `execute-plan`
to behave unpredictably.

The directory containing this `SKILL.md` is `<this-skill-dir>`. Read
`_internal/` references under the sibling `.rules/` directory.

## When to Use

- Before invoking `$execute-plan` (called automatically by execute-plan's Phase 0).
- When you want to check a plan draft is ready to hand off.

## Arguments

- `<path>` — path to a plan folder or a single plan file. Give it for a folder: when it is omitted, the skill finds the most recent `.md` directly in `docs/plans/`, which is only ever a single-file plan.

A plan to run is a folder: `plan.md` (the index), one file per task under
`tasks/`, and `ledger.jsonl` once a task is done (see "Plan folder" in
[`references/plan-format.md`](references/plan-format.md)). `validate_plan.py`
reads a folder or a single file. `$execute-plan` runs only a folder, so
convert a single-file plan with `python3 "<this-skill-dir>/scripts/plan_split.py" "<plan.md>"`
and validate the folder it writes. For a folder, the file checks below
apply to `plan.md` and the task files together.

## Automated Structural Check (`scripts/validate_plan.py`)

When the plan follows the task-graph contract (`_internal/plan-format`, synced at [`references/plan-format.md`](references/plan-format.md)), run the packaged structural validator first:

```bash
python3 "<this-skill-dir>/scripts/validate_plan.py" "<plan-path>"
```

This deterministically verifies YAML frontmatter (`slug`, `source_prd`, `intent`, `type`), task IDs, acyclic `depends_on` references, disjoint `write_scope` globs across concurrent tasks, `milestone_end` flags, non-empty `**Acceptance:**` blocks whose every bullet is a command and its exit code (check #4), and the Test Cases rules (check #11), and computes the exact `plan_sha` (`--json`). Then apply the semantic/prose checks below.

## What it checks

Run every check below and collect failures. Do not stop at the first failure —
report all failures at once so the author can fix them in one pass.

### 1. Plan file exists and is readable

- File path resolves, is a `.md` file, and is non-empty.
- **Fail:** `Plan file not found at <path>.`

### 2. Plan has a title

- If the file starts with a YAML frontmatter block (a `---` line
  followed by more content and a closing `---` line), skip past it.
- The first non-blank line **after** any frontmatter block is an H1
  (`# ...`).
- **Fail:** `Plan has no H1 title (after optional YAML frontmatter).`

### 3. Plan has discrete tasks

- Plan contains numbered tasks, headed sections, or a task checklist.
  Recognized patterns:
  - `## Task N:` or `### Task N:` headings
  - Numbered list at the top level (`1.`, `2.`, ...)
  - Checkbox list (`- [ ] ...`)
- At least 1 task.
- **Fail:** `Plan has no discrete tasks. Use '## Task N:' headings, a numbered list, or a checkbox list.`

### 4. Each task has verifiable acceptance criteria

In a plan in the task-graph contract, every `**Acceptance:**` bullet is
a command a script can run and the exit code it must return:
`` `<command>` exits <n> `` or `` `<command>` exits with <n> ``, with
the command in backticks at the start of the bullet. Words may follow
the number. `scripts/validate_plan.py` refuses a task with any other
bullet:

`Task 2 (tasks/02-cli-wrapper.md): Acceptance bullet is not a command a script can run; write it as `<command>` exits <n>: <the bullet>`

Report each such error as a check #4 failure. The run reads a bullet
with the same function, so it runs every bullet of a plan that
validates. An observable is written as a command that compares it:
`` `test "$(node bin/greet.mjs World)" = "Hello, World!"` exits 0 ``.

The rest of this check is for a plan that is not in the task-graph
contract, which the script does not read. There, every task must
declare acceptance in a form that can be checked
mechanically — not interpretive prose. An acceptance criterion passes
check #4 when it is expressible as one of:

- **a concrete test file/case** to author or invoke
  (e.g., `tests/validate-plan.test.ts :: rejects prose-only acceptance`)
- **a shell command that exits 0 on success**
  (e.g., `grep -q 'pattern' path/to/file`)
- **an observable state**
  (e.g., `test -f path/to/new/file`, `curl returns HTTP 200`,
   `metric X ≥ threshold`)
- **a schema or type check**
  (e.g., `jq -e '.field' config.json`, `tsc --noEmit passes`)

Task-level frontmatter may declare `verify:` directly (preferred).
Absent frontmatter, the task's `**Acceptance:**` section is parsed.

**Passing example** ✓

```markdown
**Acceptance:** all of the following shell checks exit 0.
- grep -q 'adversarial_triggers' codex/skills/execute-plan/SKILL.md
- test -f codex/skills/.rules/_internal/closed-decisions/stacks/nextjs-app-router.md
```

**Failing example** ✗

```markdown
**Acceptance:**
- Validation has been added.
- Errors are handled correctly.
- The CLI behaves sensibly.
```

Prose-only bullets ("validation added", "handled correctly", "behaves
sensibly") are interpretive — the executor cannot tell when they're
satisfied. Rewrite each as a concrete test/command/observable.

- **Fail:** `Task N has no verifiable acceptance criteria. Each bullet
  must be a test file/case, a shell command (exit 0), an observable
  state, or a schema check. See examples in validate-plan/SKILL.md §4.`
  (One failure per offending task, up to 5 listed.)

See `plan-execute-boundary.md` §3 for the pre-ship smoke test that
verifies plans authored by `$execute-prd` pass this check without
modification.

### 5. Milestones are marked (or plan is flat)

A plan may mark milestones in any of these forms:
- `## Milestone:` or `### Milestone:` headings, or a `milestones:` list in
  frontmatter (old wave/lane format).
- A `milestone_end: true` field in a task's YAML metadata block, per the
  `_internal/plan-format` contract (new dependency-driven format). A plan
  with no `milestone_end: true` task skips the Milestone review. That is
  acceptable only for a short plan: `validate_plan.py` refuses a plan with
  more tasks than `--milestone-every <n>` (default 5, from the repo
  setting `milestone_every`) and no `milestone_end: true` task, unless its
  frontmatter has a nonempty `milestone_waiver` giving the reason.
- Flat — every top-level `##` section is treated as an implicit milestone
  by execute-plan (old format only; the new contract always uses
  `milestone_end` or the no-milestone rule above).

A plan uses exactly one convention — don't mix `## Milestone:` headings
with `milestone_end:` fields. Only fail if the plan mixes explicit
`## Milestone:`/`### Milestone:` headings with orphaned tasks that aren't
under any milestone section.
- **Fail:** `Plan uses explicit milestones but tasks N, M are outside any milestone section.`

### 6. No forbidden placeholders

Scan for patterns that suggest the plan isn't ready:
- `TBD`, `TODO`, `???`, `FIXME` (case-insensitive, whole word)
- Empty headings (e.g., `### ` with nothing after it)
- `[placeholder]`, `<fill in>`, `TK` (in tech-writing sense)

- **Fail:** `Plan contains N placeholder(s): TBD on line 42, TODO on line 78.` (List up to 10 with line numbers.)

### 7. No ambiguous verbs in task titles

Task titles should describe an outcome, not an intention. This check
flags **only** the following closed list of weasel openers at the start
of a task title (case-insensitive, whole-word):

- `Consider`
- `Maybe`
- `Possibly`
- `Look into`
- `Investigate whether`
- `Explore`
- `Think about`

No other verbs are flagged. The intent is to catch signalled-
tentativeness (*"Consider adding X"*) without false-positives on
ordinary outcome-shaped titles.

- **Fail:** `Task N title uses an ambiguous opener ("<verb> X"). Rewrite as a concrete outcome ("Add X", "Extract X", "Remove X").`

**Check #8 — removed.**

Check #8 previously verified that file references in the plan resolved
to existing parent directories. Removed per Task 17 of
`claude-hardening.md`: too many false positives on greenfield
plans and template-copy tasks where the referenced directory is
intentionally created during execution. The numbering is preserved
(check #9 stays #9) so cross-references in existing plans and tests
remain stable.

### 9. Closed Decisions are well-formed (if present)

If the plan has a `## Closed Decisions` section, each entry must be one
of the three permitted forms:

- **Inline decision:** `**Key:** one-line value. Source: <source>.`
  The bullet starts with a bold key, contains a single sentence value,
  and names a source. Use this for repo-specific or plan-specific
  closed decisions that don't belong in the shared library.
- **Library reference:** `@closed-decisions/<category>/<slug>`
  Resolves to a fragment file in the skill's own library at
  `_internal/closed-decisions/<category>/<slug>.md`,
  inside the sibling `.rules/` directory — **not** a path in the
  consumer repo. The library is part of the skill package; consumer
  repos do not ship their own `closed-decisions/` trees.
- **Plain bullet (new `_internal/plan-format` contract):**
  `<Label>: <one-line value>.` A single-sentence bullet, optionally
  prefixed with a short label ending in `:` (e.g. `Chunking: 500-token /
  50-overlap sliding window fallback.`). No bold key and no inline
  `Source:` clause required — the plan's frontmatter `source_prd:` field
  (the new contract's marker, in place of the old format's `source:`
  field) is the attribution for the whole section. **Only valid when the
  plan's frontmatter declares `source_prd:`** — old-format plans
  (`source:` frontmatter) must still use one of the two forms above.

Prose paragraphs and multi-sentence values always fail the check. A
bullet with neither a bold key+`Source:` clause, nor a `@closed-decisions/`
reference, nor (in a `source_prd:` plan) the plain single-sentence form
also fails.

Additionally:

- Every `@closed-decisions/...` reference must resolve to an existing
  fragment file.
- A closed decision must not contradict any task's acceptance criteria
  (e.g., closed decision *"Vitest only"* but a task's acceptance
  invokes `jest`). Contradictions raise a `plan-ambiguity` finding
  (see Refuse contract) with both locations cited.

Every plan must hold a Closed Decisions bullet that starts
`Documentation:` and states the documentation requirement: every agent
that writes or fixes code writes Documentation Comments only where the
Documentation Standard for the file's language calls for one. Plan
validation rejects a plan without it, including a plan with no
`## Closed Decisions` section.

**Fail (documentation):** `Closed Decisions needs a bullet that starts
"Documentation:" stating the documentation requirement`

**Fail (format):** `Closed Decision on line N is prose, not the bullet
format. Rewrite as "**Key:** value. Source: ..." (or, in a source_prd:
plan, "Key: value.").`

**Fail (reference):** `Closed Decision references
@closed-decisions/<path> but fragment file does not exist at
_internal/closed-decisions/<path>.md.`

**Fail (contradiction):** `[plan-ambiguity] Closed Decision
"<key>" contradicts Task N acceptance on line M. Reconcile before
re-running.`

See `_internal/closed-decisions/` for the seed library.

### 10. Parallel Execution section is well-formed (if present)

Plans authored by `$execute-prd` include a `## Parallel Execution`
section. Older or hand-written plans may omit it; omission is not a
validation failure. If the section is present, validate the shape so
`$execute-plan` can rely on it instead of re-planning concurrency.

Required elements when the section is present:

- A mode line exactly shaped as `**Mode:** parallel` or
  `**Mode:** sequential`.
- A `### Ownership` table with these headers:
  `Lane`, `Agent type`, `Tasks`, `Write scope`,
  `Shared-surface owner`, `Dependencies`, `Verification`.
- A `### Barriers` section. For `parallel` mode it must contain at
  least one table row after the header; for `sequential` mode it may
  state `none`.
- A `### Single-Owner Files` section naming root manifests, lockfiles,
  shared exports, public contracts, migrations, or generated files
  that multiple tasks might otherwise edit.
- A `### Parallel Safety Checks` checklist.

For `parallel` mode, the checklist must include entries covering:

- Disjoint write scopes or explicit owner for overlap.
- Shared/public contracts produced before consumers.
- Focused verification per lane.
- Integration lane owns final root gates.
- Worker prompts include multi-agent coordination warning.

**Fail (mode):** `Parallel Execution section missing **Mode:** line.
Expected exactly **Mode:** parallel or **Mode:** sequential.`

**Fail (ownership):** `Parallel Execution Ownership table missing
required headers. Expected: Lane, Agent type, Tasks, Write scope,
Shared-surface owner, Dependencies, Verification.`

**Fail (barriers):** `Parallel Execution mode is parallel but Barriers
section has no rows. Add at least one barrier or downgrade Mode to
sequential.`

**Fail (safety):** `Parallel Execution Safety Checks missing required
entries: <list>.`

### 11. Test Cases are well-formed and owned (if the AERS has a section)

`validate_plan.py` reads the `### Test Cases` section of the `AERS.md`
beside the plan's `source_prd` (format and rules in
`_internal/aers-readiness` § *Test Cases*). With no AERS, or no section in
it, the check is skipped and the result is what it was before the section
existed; a task that carries `test_cases` is then rejected.

When the section exists, plan validation rejects:

- a section that breaks a rule of FR-61: no `Covers:` line, a table without
  the columns Id, Requirement, Kind, Case and Layer, a repeated or malformed
  id, a Requirement the `Covers:` line does not name, a kind other than
  `normal`, `boundary` or `failure`, an empty case, a layer the Verification
  Matrix does not name, or a covered Requirement with no `normal` case that
  is not listed under "Not tested automatically" with a reason;
- a case of a Requirement the plan names that no task's `test_cases` owns
  (a plan that names no Requirement must own every case in the section);
- a case owned by more than one task;
- a task that names a case the section does not hold;
- a task that owns a case and has no test file in its `write_scope`.

Every error names the case, row or Requirement at fault; the error for two
owners names both tasks.

**Fail (examples):** `TC-4 (FR-2) is owned by no task`; `TC-2 is owned by
more than one task: Task 1 and Task 3`; `Task 2 owns TC-5 but its
write_scope holds no test file`.

At run time each owned case is also a `test-cases` check: it passes when a
test file inside the owning task's `write_scope` carries the case id in
a test's name or title, not only in a comment (see `$execute-plan`).

### 12. Contract Lint before implementation

Resolve `validate_plan.py` warnings before freezing the Tasks. Keep cohesive
fast work whole through seven files and 30 KB. Consider vertical v1 → v2
slices for larger contracts, deep work, multiple subsystems or test suites.
Require each behavior and its tests together. A genuinely non-testable Task
must explain why on a `Non-testable:` line. Inline cited rules and outcomes.

The Orchestrator requests one frontier Reviewer on the frozen plan before
the first Implementer, unless `contract_lint: off`. Leave that pass to
`run.py next`. It checks refusal precedence across wrappers, error and
outage classification, single ownership of redirects and guards, helper
quirks and boundary and sort fixtures that distinguish wrong results.
Correct reported defects and validate the changed plan before execution.

### 13. Codebase Reality & Sanity Check (Recommended Before Committing Plan)

The checks above read the plan alone. Before committing the plan, open the
real files each Task touches, read-only, and probe the traps below. Contract
Lint audits the same list at run time, and a blocker there costs a restart.
Report each gap by Task, real file path and probe. This check is advisory.

- **Call-chain and lifecycle ordering.** Open the entry points the plan
  touches: DB openers, migrations, schema init, routers and hooks. No existing
  setup code may run before a new invariant. Examples: a DB is opened or
  migrated before a newer schema version is rejected, or `popstate` fires
  after `window.location` changed and the plan names no way to restore it.
- **Cross-task `write_scope`, flag and retirement ownership.** Trace each
  later Task's deletion and grep gates (`test ! -d`, `rg` forbidden-symbol
  checks). Earlier Tasks must not add imports or feature-flag reads in files
  outside the retirement Task's `write_scope`. A Task that changes shared UI
  chrome, modals or helper entry points lists those files in its `write_scope`.
- **Shell and viewport geometry.** Read the real `App`, header or topbar and
  global CSS. Fixed pixel heights and percentage splits must allow for the
  existing shell chrome without viewport overflow. Every file that needs a
  theme override is in `write_scope`.
- **Global listener ownership.** Find the existing `window` and `document`
  listeners (`Escape`, `keydown`, `popstate`, `beforeunload`). When a drawer
  and a modal or palette would both act on one event, the plan names one
  owner and puts the shared component in `write_scope`.
- **CI and parallel test reality.** Read `.github/workflows/ci.yml` or the
  equivalent config. New E2E and integration specs must pass in a shared
  container with parallel workers and pre-existing data, so they seed their
  own data.
- **Discriminating fixtures.** Each fixture must fail the wrong
  implementation: `apple` before `Bravo` for case-insensitive sort; `9, 10,
  100` for numeric sort; negative ties such as `-1.5` and `-0.5` for
  rounding; a clock advanced before asserting `updated_at` was not rewritten.

## Output

### If all checks pass:

```
Plan validation: PASS

Plan: <path>
Tasks: N
Milestones: M (explicit | implicit)

Ready for execution.
```

### If any check fails:

```
Plan validation: FAIL

Plan: <path>

Errors (N):
- [check 3] Plan has no discrete tasks. Use '## Task N:' headings...
- [check 4] Task 2 has no acceptance criteria.
- [check 6] Plan contains 3 placeholder(s): TBD on line 42, TODO on line 78, ??? on line 94.

Fix the above and re-run $validate-plan.
```

Return a machine-readable verdict as the final line:
```
VERDICT: PASS
```
or
```
VERDICT: FAIL
```

`execute-plan` keys off that final line.

## Refuse contract

A `VERDICT: FAIL` from this skill causes `$execute-plan` preflight
gate 2 to **refuse to execute**. This refusal is non-negotiable except
via the explicit human-only `--force` override (see
`execute-plan/SKILL.md`, preflight gate 2). The contract is the teeth
behind the guiding principle that bad plans are refused up front, not
guessed through at execution time.

## Emitting `plan-ambiguity` findings

In addition to the structural checks above, this skill may emit
`plan-ambiguity` findings when the plan is well-formed structurally
but has a reading-level ambiguity that the executor cannot safely
resolve. Examples:

- Two acceptance criteria contradict each other.
- A task references a concept or artefact not defined earlier in the plan.
- A closed decision (Task 9 primitive) contradicts a task-level acceptance.

`plan-ambiguity` findings block validation (they cause `VERDICT: FAIL`)
with a distinct message class so the author can address them separately
from structural issues:

```
- [plan-ambiguity] Task 3 acceptance invokes `jest` but Closed Decision
  "Testing" names Vitest only. Reconcile before re-running.
```

See the ambiguity taxonomy in `execute-plan/SKILL.md`, preflight gate 4
(pre-execution clarification), for the three ambiguity categories.

## What this skill does NOT do

- Does not critique the plan's strategy, task ordering, or technical approach.
- Does not estimate scope or effort.
- Does not rewrite the plan or propose fixes beyond the error messages.
- Does not run any code or touch the repository.

Those are separate concerns. This skill only answers: *is the plan
structurally ready for `execute-plan` to consume?*

## Contract

- **Inputs:** path to a plan file (markdown with YAML frontmatter).
- **Preconditions:** plan file exists and is readable.
- **Outputs:** `VERDICT: PASS | WARN | FAIL` with a check-by-check breakdown (frontmatter shape, task discreteness, acceptance criteria, milestones, forbidden placeholders, parallel-execution shape if present, etc.); structured findings caller can act on.
- **Postconditions:** caller (`$execute-plan` preflight gate 2, `$execute-prd` step 9) decides whether to proceed (`PASS`), warn (`WARN`), or fix (`FAIL`).
- **Failure modes:** plan file unreadable → `FAIL` with a file-access finding; plan present but parses inconsistently → `FAIL` with a `plan-ambiguity` finding; this skill never edits the plan — it only reports.
