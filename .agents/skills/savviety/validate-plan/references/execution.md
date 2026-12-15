# Native execution contract

Read `plan-format.md`, `reporting.md`, and the repository command contract.
Use native editing, shell, review and optional agent tools. This workflow has
no dependency on another platform's orchestration host or scripts.

Read [the simplify output guidance](../../simplify/references/output.md) before
the first user update. Apply it to every assistant-written progress message,
task/milestone summary, blocker, decision request, and final response throughout
execution and continue. Internal check names and report schemas remain evidence;
explain their effect on the user's goal in the console.

## Preflight and continue

- Resolve one explicit plan. If omitted, use a unique execution plan candidate
  under `docs/plans/`; do not select an unrelated PRD merely because it is newer.
- Validate structure and semantic readiness before editing. A human's explicit
  force request may waive named semantic findings; malformed/cyclic graphs and
  unknown dependencies still cannot be scheduled. Log any waiver as a risk.
- Read governing decisions and probe declared tools in the same environment
  used for execution. Do not replace failed checks with weaker checks silently.
- Record plan SHA-256, base commit, branch, required gates and initial user
  changes. Create a working branch for nontrivial work when on the default
  branch; this is part of the requested implementation, not a new approval gate.
- Resolve referent, existing-state and scope-boundary ambiguities from code
  first. Ask only if a material choice remains; in batch mode stop and record
  `plan-ambiguity`. Ordinary implementation uncertainty is not a blocker.
- Continue only if plan hash, base and task evidence match the saved run and
  referenced commits are ancestors of the current branch. Verify working tree
  state and the last completed boundary. A task footer alone proves no success.
  A changed plan requires revalidation and an explicit reconciliation of work.

## Scheduling and task loop

Default to sequential execution. Delegate only when the user or governing
instructions authorize it and the current host exposes the tools; authorization
already given in this session remains valid. A graph describes safe ordering,
not permission to create agents. Report the actual mode used.

Choose tasks whose dependencies have succeeded. Only dispatch disjoint scopes
together; cap concurrency at the available/requested budget. At a milestone,
finish the active group and review before starting another group. Include the
plan hash, objective, scope, read-only context, dependencies, acceptance,
governing decisions and a warning to preserve other work in each worker brief.

For each task:
1. Model lane (controller, before dispatch). The controller runs the task on
   the model its plan `lane` maps to: `fast` or `deep`, through the repo
   setting `task_models`. A task with no `lane` runs in the deep lane. A
   worker's model is fixed when it starts, so the controller applies the lane
   when it chooses the worker profile. A retry never runs on a weaker model
   than the attempt before it: a fast task that fails once runs its later
   attempts in the deep lane. Record the lane, the model and the reason (the
   plan's `lane_reason`) with the task evidence. Running sequentially (no
   delegation), the model cannot change: record the lane the plan gives.
2. Inspect current code and the requirement before editing.
3. Implement the scoped behavior. Add a failing regression/characterization test
   when behavior demands it; do not write tests that only restate prose edits.
4. Check the diff against the Task's `write_scope` before running commands.
5. Run each acceptance check and applicable declared build/test checks. Record
   command, exit code or observation, evidence location and verified commit.
   For each Test Case the task owns in `test_cases`, run the `test-cases`
   check: it passes when a test file in the task's `write_scope` carries the
   case id. `scripts/verify.py` runs it with the other checks.
6. Inspect actual changed paths, including new/untracked files, against ownership.
   Re-plan and revalidate before writing outside scope.
7. Commit a verified task when repository policy requires commits. Include
   `Task N from <plan>`, `Plan-SHA: <sha256>` and `Base-SHA: <commit>` trailers.
   Review-fix commits name the finding and never impersonate task completion.
8. Record completion only with proof; a worker saying `done` is not proof.

If isolated branches/worktrees are used, integrate in dependency order and
reverify affected acceptance after integration. Never resolve a conflict by
blindly favoring one branch. Preserve both changes and stop if meaning is unclear.

## Retries and reviews

The Python runner allows three attempts per Task and three Checkpoint
rounds. A failed Contract Lint blocks the run. Correct, validate and
commit the contracts, then use `run.py restart --plan <plan-folder>` so
the new receipt and readiness check refer to the revised plan and PRD.

Milestone reviews can overlap later Tasks. After the Checkpoint checks
pass, the flow and Domain reviewers work in parallel. The runner records
Adversarial review as Skipped and gives the reason in the receipt.
After documentation edits, the documentation recheck, Plan alignment and
PRD acceptance reviewers read the same commit in parallel. If the change
has no code, the runner skips the documentation work.

The runner retries a missing or invalid required report once. If the
retry fails, keep the other reviewers' Findings and block the run. Only
an explicitly optional review can be skipped. A missing Triage Judge
verdict leaves the Finding for the Lead Engineer.

The Fixer gets one attempt per eligible Defect. The runner checks the
proof and reruns the plan's checks after repairs. Only ordinary
documentation and Python changes with matching syntax trees qualify for
test reuse. Keep the original verification commit with each reused check.

## Failure and delivery

Report completed and blocked runs, including any exhausted attempts. Preserve the
working tree, branch and last successful commit; never reset/clean/force-push or
delete user work to recover. Include a concrete next action and continue context.
Creating a PR follows the user's request and repository policy; merging or
deploying requires authorization for that action. Use available GitHub tools
after gh-readiness; retain complete artifacts when access is unavailable.
