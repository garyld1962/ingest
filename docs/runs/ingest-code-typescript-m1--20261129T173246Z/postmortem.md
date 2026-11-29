# Postmortem

## Run reference
- **Plan:** docs/plans/ingest-code-typescript-m1.md
- **Verdict:** none (terminal state `Exhausted`)  Gate: stopped in the Documentation pass
- **Branch / base / head:** execute-plan/ingest-code-typescript-m1-20261129T165259Z / cfde27b / c17a263 at freeze
- **Trigger:** terminal state not `Success`
- **Mode:** full

## What happened
All ten tasks committed and every plan acceptance check passes. The run then spent its 20 fix cycles on documentation-accuracy Findings and stopped in the Documentation pass with three major Findings unsettled (F-18, F-29, F-30). Professional review, Plan alignment and PRD acceptance never ran. An earlier run of the same plan stopped at Task 10 on a write-scope question.

## What worked
The mechanical acceptance checks held: the formatting commit is provably only `cargo fmt` output, and the document tests and fixtures are byte-identical to `34caf0c`. Reviewers caught 27 comments that misdescribed the code before they merged; 24 were fixed and verified.

## What broke down

### Tool and skill usage
The plan asked agents to write `[inferred]` reasoning for about 17 document-pipeline files they did not write. Each review round read more of that code and found new inaccurate comments (F-29 and F-30 first appeared in round 3), so the per-run limit of 20 was consumed by one class of defect. Task 10's write scope omitted `src/llm/mod.rs`, which cost a full extra run.

### Requirements fit
FR-2 extends documentation to "any other `src/` file this work touches", and a repository-wide format commit touches most of the crate. That turned a formatting cleanup into a documentation rewrite of the document pipeline. The acceptance criterion "every public item cites `Serves FR-<n>`" was checked per file, not per item, and reviewers recorded it as partly met (F-15, F-17).

## What the process missed
Nothing verifies an `[inferred]` comment against the code except review, so the number of Findings scales with the lines documented. The plan had no cap on that surface. F-23 notes that the Roslyn helper's compiler diagnostic ranges are 3 bytes early in files with a byte-order mark, which conflicts with the byte-fidelity rule in `CLAUDE.md`; that is a pre-existing behaviour, not a change made here.

## Recommendations

| # | Target | Type | Summary |
|---|---|---|---|
| 1 | `plan-template` | add-rubric-rule | When a formatting-only commit touches a file, do not pull it into documentation scope; document only files with a logic change |
| 2 | `claude-md/commands` | tune-threshold | Raise `fix_cycle_limit.per_run` for documentation-heavy plans, or split documentation into its own plan |
| 3 | `execute-prd-skill` | improve-prompt | Make a per-item acceptance criterion mechanical per item, or word the plan's tick rule so a per-file check cannot tick it |
| 4 | `plan-template` | add-rubric-rule | A task that enforces a rule across files needs write scope over every file the rule can fail on |
