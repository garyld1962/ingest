# Postmortem

## Run reference
- **Plan:** docs/plans/ingest-code-typescript-m2.md
- **Verdict:** none (terminal state `Exhausted`, `per_finding` limit 3)  Gate: stopped in the Domain review
- **Branch / base / head:** execute-plan/ingest-code-typescript-m2-20261130T054437Z / 76622ea / 1498798 at freeze
- **Trigger:** terminal state not `Success`
- **Mode:** lightweight

## What happened
The run reused the ten task commits, passed the Checkpoint, and entered the Domain review. Review found two major correctness faults, both fixed and verified: local TypeScript declarations shared a logical identity with top-level ones (F-1), and the new `dist`, `build` and `coverage` skip removed C# source and project inputs (F-2). A third major Finding (F-3) said the `index` help text described the command as C# only. One commit fixed the command's own text. The re-check then reported the `--semantic` option's text under the same Finding three times, and each time the fix agent answered with the same earlier commit, so the Finding reached its limit of three attempts. The five later Stages did not run.

## What broke down
A fix agent may answer a reopened Finding with a commit that predates the reopening, and the run counts that as an attempt. Three attempts were spent without one new line of code. The remaining fault was a two-line help text, corrected by hand after the freeze.

## Recommendations

| # | Target | Type | Summary |
|---|---|---|---|
| 1 | `execute-plan-skill` | tighten-gate | Refuse a fix claim whose commit is older than the report that reopened the Finding, and give the fix agent the re-check's latest evidence |
| 2 | `plan-template` | add-rubric-rule | When a task adds a Language to a command, its acceptance greps the help text of every option the change affects |
