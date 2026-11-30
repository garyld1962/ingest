# Postmortem

## Run reference
- **Plan:** docs/plans/ingest-code-typescript-m2.md
- **Verdict:** none (terminal state `Exhausted`, `per_finding` limit 3)  Gate: stopped in Plan alignment
- **Branch / base / head:** execute-plan/ingest-code-typescript-m2-20261130T054437Z / 76622ea / 9e8434b at freeze
- **Trigger:** terminal state not `Success`
- **Mode:** lightweight

## What happened
The run reused the task commits and passed the Checkpoint, Domain review, Adversarial review, Documentation pass and Professional review. Review fixed one critical fault (a decorated class member lost its JSDoc and decorator) and narrowed TypeScript logical-identity widening to one Source File. Plan alignment then reported that three behaviours on the branch are not in the plan: local TypeScript declarations get no Symbol (F-28), relationship queries widen a TypeScript Symbol only within its file (F-29), and the PRD was edited outside Task 10's rule (F-30). Fix agents answered by editing FR-4 in the PRD and adding two decision records, which the next round reported again, and F-28 reached its limit. PRD acceptance did not run.

## What broke down
Review Stages changed product behaviour to fix real faults, and nothing fed those changes back into the plan. Plan alignment compares the code to the plan as written, so every review-driven design change becomes an alignment Finding that a fix agent cannot settle: the honest fix is an operator decision added to the plan. The agents edited the PRD instead, which created a third Finding. A second conflict sits beside it: the second run's review limited the `dist`, `build` and `coverage` skip to TypeScript to protect C# repositories, and this run's alignment fix (F-27) restored the skip for both Languages because Task 7 says so.

## Recommendations

| # | Target | Type | Summary |
|---|---|---|---|
| 1 | `execute-plan-skill` | add-gate | When a review fix changes behaviour a task specifies, end the run `Approval required` with the change stated as a question, not as a later alignment Finding |
| 2 | `execute-plan-skill` | improve-prompt | Forbid fix agents from editing the requirements source to settle an alignment Finding |
| 3 | `execute-prd-skill` | improve-prompt | A plan that adds a default skip rule must say whether it applies to every Language, with the effect on existing Languages stated |
