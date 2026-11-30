# Run Receipt: ingest-code-typescript-m2--20261130T054437Z

Terminal state: No progress

## Stages

| Stage | Result | Skip reason | Recorded |
|---|---|---|---|
| PRD validation | Passed |  | 2026-11-30T05:46:24Z |
| Planning | Passed |  | 2026-11-30T05:46:24Z |
| Implementation | Passed |  | 2026-11-30T06:33:35Z |
| Milestone review | Skipped | not applicable | 2026-11-30T06:33:35Z |
| Checkpoint | Failed |  | 2026-11-30T06:41:54Z |
| Domain review | Not reached |  | 2026-11-30T06:41:54Z |
| Adversarial review | Not reached |  | 2026-11-30T06:41:54Z |
| Documentation pass | Not reached |  | 2026-11-30T06:41:54Z |
| Professional review | Not reached |  | 2026-11-30T06:41:54Z |
| Plan alignment | Not reached |  | 2026-11-30T06:41:54Z |
| PRD acceptance | Not reached |  | 2026-11-30T06:41:54Z |

## Tasks

| Task | Result | Attempts | Model | Commit |
|---|---|---|---|---|
| 1 | done | 1 | opus | 4d84e95404ca |
| 2 | done | 1 | opus | 5e85350 |
| 3 | done | 1 | opus | 5f1856f04bd7 |
| 4 | done | 1 | opus | 32104cf30259 |
| 5 | done | 1 | opus | 8a73c9d |
| 6 | done | 1 | opus | fbeeb7a |
| 7 | done | 1 | opus | 361bdda05df4 |
| 8 | done | 1 | opus | 8ec418e |
| 9 | done | 1 | opus | 315079a |
| 10 | done | 1 | opus | 651060e |

## Findings

| ID | Severity | State | File | Rule | Summary |
|---|---|---|---|---|---|
| F-1 | major | Unresolved | docs/plans/ingest-code-typescript-m2.md | acceptance | acceptance check failed at 651060e: `sh -c '! git diff --name-only e914400 -- src \| grep -q .'` exited 1, expected 0 |

## Evidence

| Checked at | Commit | Result | Checks | Failed or not run |
|---|---|---|---|---|
| Task 1 attempt 1 | 4d84e95 (uncommitted changes) | passed | 8 |  |
| Task 2 attempt 1 | 5e85350 (uncommitted changes) | passed | 9 |  |
| Task 3 attempt 1 | 5f1856f (uncommitted changes) | passed | 9 |  |
| Task 4 attempt 1 | 32104cf (uncommitted changes) | passed | 6 |  |
| Task 5 attempt 1 | 8a73c9d (uncommitted changes) | passed | 10 |  |
| Task 6 attempt 1 | fbeeb7a (uncommitted changes) | passed | 9 |  |
| Task 7 attempt 1 | 361bdda (uncommitted changes) | passed | 10 |  |
| Task 8 attempt 1 | 8ec418e (uncommitted changes) | passed | 12 |  |
| Task 9 attempt 1 | 315079a (uncommitted changes) | passed | 15 |  |
| Task 10 attempt 1 | 651060e (uncommitted changes) | passed | 21 |  |
| checkpoint:r1 | 651060e (uncommitted changes) | failed | 92 | failed: sh -c '! git diff --name-only e914400 -- src \| grep -q .'; failed: sh -c '! git diff --name-only e914400 -- src \| grep -q .' |
