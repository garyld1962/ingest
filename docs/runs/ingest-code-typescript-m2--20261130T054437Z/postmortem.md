# Postmortem

## Run reference
- **Plan:** docs/plans/ingest-code-typescript-m2.md
- **Verdict:** none (terminal state `No progress`)  Gate: stopped in the Checkpoint
- **Branch / base / head:** execute-plan/ingest-code-typescript-m2-20261130T054437Z / 76622ea / 651060e at freeze
- **Trigger:** terminal state not `Success`
- **Mode:** lightweight

## What happened
All ten tasks committed on their first attempt. The Checkpoint then re-ran every task's acceptance checks against the final commit, and one check from Tasks 1 and 2 failed (F-1): it asserts that `src/` is unchanged since `e914400`. That was true when those tasks ran and is false by design once Tasks 5 to 9 land. No fix agent could commit a fix, because the only correct fix is to the plan, so the run stopped before any review Stage.

## What broke down
The plan author wrote an acceptance check that holds only at the moment its task finishes. The Checkpoint replays every acceptance check at the head commit, so such a check always fails at the end of a plan whose later tasks do the forbidden thing on purpose. Plan validation cannot see this: the bullet is mechanical and well formed.

## Recommendations

| # | Target | Type | Summary |
|---|---|---|---|
| 1 | `plan-template` | add-rubric-rule | Every acceptance check must stay true at the final commit; state an ordering rule over commit history, not over the working tree at task time |
| 2 | `execute-plan-skill` | add-gate | Before launch, flag an acceptance check that compares the whole tree to a base commit over a path a later task has in its write scope |
