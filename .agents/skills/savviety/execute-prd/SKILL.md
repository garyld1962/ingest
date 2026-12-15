---
name: execute-prd
description: "Use when a written requirements source exists (PRD, RFC, prompt.md, spec file, or ADO/Linear ticket) and the user wants it planned and built — phrases like 'build this PRD', 'execute prompt.md', 'turn this RFC into a plan and run it'. Not for vague ideas. Use $execute-plan for a validated plan."
---

# $execute-prd — PRD to Plan Compiler

Converts a requirements source into a plan conforming to
`_internal/plan-format`, validates it, and hands off to
`$execute-plan`. After the plan is written, the plan governs
execution; the PRD is used only for traceability.

Read `_internal/` references under the sibling `.rules/`
directory. Before the first user update, read the
[writing guidance](../simplify/references/output.md). Apply its
output guidance to every assistant-written progress update, readiness or plan
summary, blocker, decision request, and handoff. Explain the actual gap and next
action before internal scores or labels. Keep technical artifacts unchanged.

## Arguments

- `<path>` — path to the requirements source. If not provided and no
  ticket flag is set, resolve it by the order in step 2.
- `--ado <id>` — fetch the requirements source from Azure DevOps via
  the configured tracker connection instead of a file.
- `--linear <id>` — fetch the requirements source from Linear via
  the configured tracker connection instead of a file.
- `--type <bug|feature|refactor|infra>` — force the plan type instead of
  inferring it in step 2.
- Pass-through flag — `--force` is forwarded verbatim to
  `$execute-plan` in step 10.

At most one of `<path>` / `--ado` / `--linear` may be set.

## Workflow

1. **Load repo contract** — `CLAUDE.md ## Commands` per
   `_internal/repo-delivery`; missing → halt (same message as
   $execute-plan preflight gate 1).

2. **Load requirements source.**

   If `--ado <id>` or `--linear <id>` was supplied, use the configured Azure DevOps or Linear connection
   to read the ticket and render its fields as Markdown. If the connection is
   unavailable, request the ticket as a file. The planner persists
   that rendered markdown to `docs/prds/<source-slug>/PRD.md` (creating
   the directory if needed) so the rest of the flow has a stable file to
   reference. Extract title, description, acceptance criteria, and
   work-item type from the rendered markdown. The plan header carries
   `**Source:** ADO #<id> — <title>` (or `Linear <id> — <title>`).
   Reject if more than one of `<path>` / `--ado` / `--linear` is set.

   Otherwise resolve the requirements artifact from the filesystem.

   Resolution order — first match wins:

   1. The explicit `<path>` argument, if one was supplied.
   2. The most recently modified `docs/prds/*/AERS.md`.
   3. `./AERS.md` (legacy root location).
   4. The most recently modified `docs/prds/*/PRD.md`.
   5. `./PRD.md`.
   6. `./prompt.md`.

   If two or more candidates tie within the same tier, do not guess: ask the
   operator which is canonical (interactive) or emit a `plan-ambiguity` finding
   and stop (autonomous).

   Sibling artifacts — `ONTOLOGY.md`, `UBIQUITOUS_LANGUAGE.md`, and `PRD.md` —
   resolve relative to the directory of the resolved requirements file, not the
   repo root.

   **Classify plan type.** Use `--type` if supplied. Otherwise infer
   from the requirements source:

   | Type | Signals |
   |---|---|
   | `bug` | "fix", "broken", error messages, stack traces; ADO/Linear `Bug` work-item type |
   | `feature` | "add", "implement", "create", new behaviour; ADO/Linear `User Story` / `Feature` types |
   | `refactor` | "rename", "extract", "move", "clean up", "restructure" with no new behaviour |
   | `infra` | "deploy", "config", "CI", "k8s", manifest paths, Dockerfiles, terraform |

   The classification governs plan shape in step 7. When the source
   spans types (e.g. a feature that includes a config change), pick the
   dominant type and represent the secondary as separate tasks.

3. **Audit current state** — inspect the repository, its tests, and the relevant entry points. During the audit, never assume the source describes the repo accurately. Record what already exists, what is missing, and the files that support each finding. Use this audit in the readiness and design checks.

4. **Readiness gate.**

   Before extracting non-negotiables or drafting the plan, score the
   requirements source using the **Automated readiness check** in
   `_internal/aers-readiness/SKILL.md`. That check is a **composite**:
   structural points plus the ontology contribution produced by
   `_internal/ontology-readiness/SKILL.md` over the sibling
   `ONTOLOGY.md` resolved in step 2. Report both the structural verdict
   and the `Ontology:` line — the point values live in those rubrics and
   are not restated here. The audit from step 3 is an input — readiness
   is judged against *this repo*, not in the abstract.

   ```
   Readiness: Not ready / Partially ready / Ready
   Ontology: Ready / Partial / Absent

   Structural score: <n>
   Ontology contribution: <0 | +2 | +4>
   Composite: <n>

   Gaps:
   - ...
   ```

   Both lines are always emitted, even when the ontology contribution
   is 0. The structural verdict is the structural score read against the
   same bands (see `_internal/aers-readiness`).

   Behaviour by composite verdict:

   - **Ready:** proceed silently to step 5.
   - **Partially ready:**
     - Interactive operator → ask the gap questions inline (one at a
       time, via the Codex question tool) and record answers as **closed
       decisions** in the generated plan (step 7). Do not invent
       answers. Suggest a requirements interview if the operator prefers a
       structured review of the requirements.
     - Autonomous → proceed and log the gap list in the plan as a
       known risk under `## Open Decisions`. Do not auto-invoke
       a requirements interview.
   - **Not ready:**
     - Interactive operator → halt; suggest a requirements interview to close
       gaps. Do not invoke it automatically — it's an interview, not a
       gate.
     - Autonomous → abort with a `requirements-incomplete` finding
       listing the rubric points and the unresolved high-risk
       ambiguities. Do not draft a plan against an unready PRD.

   **Ontology halt.** Halt only when the ontology line is a bare
   `Ontology: Absent` **and** the structural verdict is
   `Partially ready` or worse. A structural verdict of `Ready` with a
   bare `Absent` proceeds and logs the missing ontology as a known
   risk. `Ontology: Absent (trivial domain)` never halts.

   On a halt: interactive operator → halt and suggest an ontology interview;
   autonomous → halt with a `requirements-incomplete` finding. Do not
   auto-invoke an ontology interview — it requires the owner to answer. When the run proceeds on a bare
   `Absent`, log the missing ontology in the plan as a known risk under
   `## Open Decisions`.

   **Ontology revision halt.** The reopened-decision halt extends to
   the ontology. An `addition` entry in the `ONTOLOGY.md` Extension Log
   passes.

   A **revision** — one of exactly five kinds per
   `_internal/ontology-readiness` § *Completeness and Extension* Rule 4:
   changed Identity Key, homonym split, tightened constraint,
   reclassified modality, retrofitted temporality — is mode-dependent, and
   the mode is read from the `mode:` header of `ONTOLOGY.md`: in `feature`
   mode any `revision` entry in the Extension Log is a halt condition and
   halts with an `ontology-revision` finding; `refresh` mode follows the
   `feature` rule, so any `revision` entry halts the same way; in
   `greenfield` mode a `revision` entry is itself a defect — nothing
   existed to revise — and halts the same way; in `rewrite` mode a
   `revision` entry must be matched by a confirmed closed decision in the
   PRD, and is a halt — the same `ontology-revision` finding — only if it
   is not.

   The readiness gate's purpose is to refuse the most expensive failure
   mode this skill exists to prevent: a beautifully-validated plan built
   on top of an ambiguous PRD.

   Step 4 is an authoring gate: it decides whether a plan gets written
   and writes nothing to a Run Receipt. Its verdict is recorded in the
   plan (step 7). The PRD validation Stage of a Pipeline Run is recorded
   by `run.py` in `$execute-plan`. It uses that recorded
   verdict while the PRD is unchanged, and repeats the automated
   readiness check only when the plan records none or the PRD has changed
   since.

5. **Extract non-negotiables** — MUST/SHOULD requirements,
   invariants, acceptance criteria, forbidden behaviours; carry into
   task acceptance blocks and the final traceability task.

6. **Design-it-twice gate** — fire only when: type is
   feature/refactor AND the audit reveals a significant new
   architectural decision (service boundary, data model, public API,
   module interface) AND no closed decision resolves it. When it
   fires, start two separate Codex agents with the same decision, context and
   audit evidence. Ask one for the smallest usable interface and the other
   for a design that supports the wider set of uses. Each supplies an
   interface, an example, what it hides and its tradeoffs. Give both designs
   to a third agent to compare simplicity, ease of correct use and cost of
   implementation. Record its recommendation and the rejected options as a
   Closed Decision. If independent agents are unavailable, report the gate
   as blocked.

7. **Draft the plan** in the `_internal/plan-format` contract:
   frontmatter (slug/source_prd/intent/type), Closed Decisions,
   `## Task N:` sections each with the yaml metadata block
   (depends_on / write_scope / milestone_end, and test_cases when the
   AERS holds a Test Cases section) and `**Acceptance:**` bullets, each
   a command and its exit code: `` `<command>` exits <n> ``.

   **Order and checks.** Set each task's `depends_on` by the ordering
   rules in `_internal/plan-format`: only the dependencies the task
   needs, tasks that share a test resource ordered among themselves, and
   the risky check straight after the task that creates the project.
   Write Acceptance by its rules too: every bullet is a command a
   script can run and the exit code it must return, so an observable is
   written as a command that compares it and never in words; no bullet
   repeats the repo's lint, build or test command; and a bullet for any
   other suite names the task's own test files. The validator refuses a
   plan with a bullet of any other form.

   **Lanes.** Give every task a `lane` and a `lane_reason` in its yaml
   metadata block, by the lane rule in `_internal/plan-format`. Fast is
   the default: a task is deep only when its write scope covers an
   `adversarial_triggers` path or it must settle a design choice that
   later tasks build on. The reason of a deep task names the clause, and
   the reason of a fast task says what it builds. Name a lane, never a
   model. When you cannot tell, mark the task fast and say in the reason
   what you could not settle.

   Record the readiness verdict from step 4 in the frontmatter as a
   `readiness:` block (see `_internal/plan-format`): `verdict`,
   `structural`, `ontology`, `composite`, `gaps`, and `prd_sha` set to what
   `python3 <validate-plan-scripts>/validate_plan.py --prd-sha <source_prd>`
   prints (`<validate-plan-scripts>` is the `scripts/` folder of the sibling
   `validate-plan` skill). `$execute-plan` then uses this verdict while the PRD is
   unchanged and does not score the PRD again.

   Every plan carries a Closed Decisions bullet that starts
   `Documentation:`; plan validation rejects a plan without one. Use
   this wording, adding the owner and date:

       - Documentation: every agent that writes or fixes code in this plan writes Documentation Comments only where the Documentation Standard for the file's language calls for one, and those comments are planned work (owner, <date>).

   **Test Cases.** When the `AERS.md` beside `source_prd` holds a
   `### Test Cases` section (`_internal/aers-readiness` § *Test Cases*),
   give every task a `test_cases` list in its yaml metadata block: the ids
   of the cases that task proves, or `[]` for a task that proves none.
   Every case of the Requirements the plan names on its `**Source:**` line
   and in its Requirement trace goes to exactly one task; a plan that names
   no Requirement owns every case in the section. A task that owns a case
   has a test file in its `write_scope` (a path under a `test`, `tests`,
   `__tests__`, `spec` or `specs` folder, or a file name such as `test_*`,
   `*_test.*`, `*.test.*`, `*.spec.*`, `*Test.*` or `*Tests.*`), and its
   agent writes at least one test per case with the case id in the test's
   name, such as `test_tc_4_unknown_order_is_404`. When the AERS holds no
   section, no task carries `test_cases`.

   **Shape the tasks by plan type** (from step 2):

   - **bug** — reproduce-with-failing-test → root-cause → minimal fix →
     regression tests → full-suite verify.
   - **feature** — interface/types → failing tests for each behaviour →
     implementation → integration → edge cases.
   - **refactor** — **characterization tests first** (capture current
     behaviour) → transform in small steps → verify existing +
     characterization tests still pass → clean up. Refactor plans without
     characterization tests will be flagged `unproved` by execute-plan's
     proof accounting; the plan must include them.
   - **infra** — config/manifest changes → apply to target env →
     smoke test end-to-end → documented rollback.

   **Plan Authoring Rules:**

   - Make every task independently understandable, with explicit
     file/package ownership.
   - Put shared contracts, schemas, generated clients, and root workspace
     setup before consumers.
   - Use package/module ownership so worker write scopes are disjoint
     where possible.
   - Keep root manifests, lockfiles, shared exports, migrations, and
     public API contracts single-owner.
   - Include focused verification commands per task or lane, plus final
     repo gates.
   - Preserve all source acceptance criteria and non-negotiables; add
     tests before implementation when a task names behaviour not currently
     covered.
   - Prefer contract-first tasks: shared public types/constants, API
     response mapping, generated clients, schemas, and migrations should
     precede consumers.
   - Require explicit JSON/runtime boundary mapping where server values
     differ from wire values, such as `Date` objects becoming ISO strings.
   - Record open product decisions as closed decisions only when the PRD
     or user has resolved them. Otherwise include a clear question and
     stop before execution.

   Dependency metadata replaces the old `## Waves` / lane tables
   entirely: contract-producing tasks are simply dependencies of their
   consumers, and single-owner surfaces appear in exactly one task's
   write_scope.

   Keep this draft in one file through the author-side checks. The drafting
   step ends here, before validation, splitting or committing.

   Keep a cohesive fast Task whole when it spans one subsystem, at most
   seven files and 30 KB. Pin the rule text, helper behavior, exact test
   counts and expected results beside each CD, AERS or TC reference.
   Split vertically (v1 → v2) for deep work, multiple layers or test suites,
   eight files or more, or over 30 KB. Review auth, proxy, middleware,
   shared `_lib/handler`, security, CSRF and migrations for deep work.
   Each slice delivers behavior with its tests. Never defer tests to v2.
   Freeze the validated Task files for the single Contract Lint pass.

8. **Static plan checks** (author-side, before $validate-plan):
   every depends_on references an existing task id; no two
   dependency-independent tasks share a write_scope glob; every
   acceptance bullet has the form `` `<command>` exits <n> ``; and, when the AERS holds a Test Cases
   section, each case of the Requirements the plan names is in the
   `test_cases` of exactly one task, every id a task names is in the
   section, and every task that owns a case has a test file in its
   `write_scope`. Also check that every task has both a `lane` and a
   `lane_reason`. Fix violations before validating.

   Before handing off, show the person a summary table of task, lane and
   reason, the count of tasks in each lane, and the tasks whose lane
   you could not tell.

9. **Validate** — run `$validate-plan`; fix-and-revalidate at most 3
   times, then surface the top blocking finding and ask the operator
   (escalate to readiness / manual override / abandon). When it passes
   on the file, split the file into a plan folder with `python3
   <validate-plan-scripts>/plan_split.py <plan-path>`, then run
   `$validate-plan` on the folder. Commit the plan folder and the removed
   plan file together: `ledger.py` records no task while tracked files
   have uncommitted changes, while a task has new files that are not
   committed, or while a task's file is not committed.
   `$execute-plan` runs only a committed plan folder.

10. **Execute** — invoke `$execute-plan <plan-folder>` with any
    pass-through flags.

## Things you must not do

- Do not skip the repository audit. Greenfield assumptions on a populated
  repo are the most expensive failure mode this skill exists to prevent.
- Do not skip the readiness gate (step 4). Drafting a plan against
  an unready PRD is the second most expensive failure mode.
- Do not skip `$validate-plan`. A bad plan silently guessed through is
  the third most expensive failure mode.
- Do not draft and execute in one shot — the staged validation is the
  point.
- Do not loop on `$validate-plan` without bound. Three attempts then
  surface to the operator (see step 9).
- Do not invent product decisions to close ambiguity. Halt and ask.

## Contract

- **Inputs:** one requirements source — `<path>`, `--ado <id>`, or
  `--linear <id>` — resolved per step 2; optional `--type`; pass-through
  flags forwarded to `$execute-plan`. Calls the configured tracker (ticket fetch),
  the repository audit, `_internal/aers-readiness` (composite
  readiness scoring), `_internal/ontology-readiness` (the `Ontology:`
  verdict line, reached through aers-readiness), three independent Codex agents (step 6,
  conditional), `$validate-plan` (plan gate), and `$execute-plan`
  (execution). Consults `_internal/plan-format` and
  `_internal/repo-delivery`.
- **Preconditions:** repo has a `CLAUDE.md ## Commands` section; the
  requirements source resolves to exactly one artifact; for `--ado` /
  `--linear`, the relevant tracker is connected. Step 6 needs separate agents when its gate fires.
- **Outputs:** a plan file in the `_internal/plan-format` contract
  (frontmatter, Closed Decisions, `## Task N:` sections with dependency
  metadata and mechanical acceptance bullets), then the plan folder
  `plan_split.py` makes of it (`plan.md` and one file per task under
  `tasks/`), which replaces the file; for a ticket source, the
  fetched work item persisted to `docs/prds/<source-slug>/PRD.md`; then
  the execution receipt and run report from `$execute-plan`.
- **Postconditions:** the repository audit, the readiness gate, and
  `$validate-plan` all ran before execution; every non-negotiable from the
  requirements source appears in a task acceptance block or the final
  traceability task; no product decision was invented to close ambiguity.
- **Failure modes:** missing `CLAUDE.md ## Commands` → halt with the same
  message as `$execute-plan` preflight gate 1; more than one of `<path>` /
  `--ado` / `--linear` → reject; several plausible requirements sources and
  none named → ask the operator (interactive) or abort with a
  `plan-ambiguity` finding (autonomous); readiness `Not ready` → halt and
  suggest a requirements interview (interactive) or abort with a
  `requirements-incomplete` finding (autonomous); a bare
  `Ontology: Absent` with a structural verdict of `Partially ready` or
  worse → halt and suggest an ontology interview (interactive) or halt with a
  `requirements-incomplete` finding (autonomous), never auto-invoke
  an ontology interview (a structural `Ready` with a bare `Absent` proceeds and
  logs a known risk under `## Open Decisions`, and
  `Absent (trivial domain)` never halts); an ontology revision — changed
  Identity Key, homonym split, tightened constraint, reclassified
  modality, retrofitted temporality — in `feature` mode → halt with an
  `ontology-revision` finding, and in `rewrite` mode → the same halt
  unless the `revision` entry is matched by a confirmed closed decision
  in the PRD (mode read from the `mode:` header of `ONTOLOGY.md`), while
  `addition` entries pass; `$validate-plan` still
  failing after three fix cycles → surface the top blocking finding and ask
  the operator; if independent agents are unavailable when step 6 fires, report the blocked design decision.

## When NOT to Use

- A validated plan already exists — `$execute-plan` directly.
- One-or-two-file change — edit directly.
- The PRD is open-ended or the user wants to think interactively —
  a requirements interview or an interactive design discussion first.

## Execution Plan handoff

Keep User Stories in `PRD.md`. Write one Task per `tasks/NN-*.md` file with
a numeric `task` and a Task Check under `**Acceptance:**`. Use `plan_split.py`
to convert a single-file plan. Validate the resulting folder before handoff.
