---
name: execute-plan
description: "Use when the user has a written implementation plan folder or file (typically produced by $execute-prd, in the plan-format contract) and wants it executed — phrases like 'execute the plan', 'run docs/plans/X.md', 'continue the plan'. Not for writing plans (use $execute-prd) or trivial single-file edits."
---

# $execute-plan — Plan Executor (judgment layer)

Use `shared/pipeline.graph.yaml` (installed as `validate-plan/pipeline.graph.yaml`)
as the procedure authority. Follow each live assignment returned by `run.py`.

This session drives the run with the step script, `run.py`. The script
names each step, runs every check itself, and keeps the run's state and
its Run Receipt. This session starts the agents, checks preflight, reports
the receipt and takes the engineer's decisions.

Resolve `<this-skill-dir>` from this `SKILL.md`. The sibling
`validate-plan/scripts/` directory is `<validate-plan-scripts>` and
the sibling `.rules/_internal/` directory holds the private rules. Read the
[writing guidance](../simplify/references/output.md)
before the first update. Explain each result in terms of the user's goal
and keep the exact diagnostics in the report.

The Host Session follows the Orchestrator (`run.py`). Continue with `next`.
To execute only through task `N` (deferring later tasks for a later `follow-on`
run while still completing Checkpoint, Domain Review, Judging, Auto-Fix, and a
frozen Run Receipt), start with `run.py next --plan <folder> --until N`.
Never abandon an active `run.py` run to implement tasks manually or call
`ledger.py record` under a synthetic `--run` id; when a task parks on a fault
outside its write scope, keep driving `run.py next` through Judging, Auto-Fix,
and freeze, then run `run.py follow-on --plan <folder>` (passing `--until N`
again on `next` if needed) to build the remaining tasks cleanly.
Restart a stopped run with `restart`. Use `follow-on` for a Follow-on Run
after Success when a Parked Task has an answer.

Read each Task in `tasks/NN-*.md`. A Task Check is a command under
`**Acceptance:**`. Parked Tasks wait on questions or dependencies and their
Checks are excluded. Blocked Tasks have failed three attempts and their Checks
remain required. The Incomplete Tasks list covers both.

A Reviewer may Approve a Review Report. PRD Acceptance checks the delivered
behavior against the PRD. The Product Owner closes product questions. The
Lead Engineer can Waive a risk and sign. Only the validator reports `ACCEPTED`.
The Triage Judge checks claims. For a Fixer's repair, the Orchestrator runs a
Regression Test (Red-Green Proof) or a Mutation Proof.

## Preflight (all gates must pass before the run starts)

1. **Repo-delivery contract.** Read `CLAUDE.md ## Commands` per
   `_internal/repo-delivery`. Missing → halt with:
   `Repo missing required CLAUDE.md ## Commands section.`
   Then run, from the repository root,
   `python3 <validate-plan-scripts>/commands_check.py --instructions CLAUDE.md`.
   Exit 1 → refuse to launch and show its lines: the section holds a
   setting name the pipeline does not know, or an on/off setting with
   another value. The run script would ignore either without a word, so
   a misspelt setting would leave the run on its default. `--force` does
   not override this. A retired name is printed as a note and passes;
   repeat the note in the final report. Exit 2 → halt with the script's
   message.
   When `task_models` or `review_models` are omitted in `CLAUDE.md`, `run.py`
   automatically defaults to the Codex model family (`gpt-6.3-astra` for deep
   / frontier roles and `gpt-6.2-sol` for fast / standard roles). If `CLAUDE.md`
   explicitly sets `task_models` or `review_models`, verify those model names
   are available to this Codex session before starting.
   Codex runs the step script. If the project explicitly requests another
   runner, surface that choice before launching this pipeline.
2. **Validate plan — refuse contract.** `<path>` is a plan folder: its
   `plan.md` index, one file per task under `tasks/` and, once a task
   is done, the done ledger `ledger.jsonl`. Refuse a single-file plan
   with: `Convert it first: python3 <validate-plan-scripts>/plan_split.py <plan.md>`.
   Run `$validate-plan <path>`. This gate and the run script must apply
   one milestone rule. The step script holds every plan to the default,
   a milestone or a waiver once the plan has more than 5 tasks, so for
   the default run `validate_plan.py` gets no `--milestone-every`,
   whatever the repo sets.
   When the AERS beside `source_prd` holds a Test Cases section, this gate
   also rejects a plan whose `test_cases` leave a case of a named
   Requirement unowned, give one case two owners, name a case the section
   does not hold, or give a case to a task with no test file in its
   `write_scope` (`$validate-plan` check #11).
   `FAIL` → refuse to execute; surface findings. Only an explicit
   human `--force` overrides, and its use goes in the final report.
3. **Workspace.** Refuse to run on `default_branch`. If needed,
   create `execute-plan/<slug>-<timestamp>` off `default_branch`.
   Record `baseSha` and `planSha`: the `plan_sha` that
   `python3 <validate-plan-scripts>/validate_plan.py <folder> --json` prints.
   For the default run the step script keeps the run's base itself and
   is given none, so `baseSha` is only what gate 6 checks against. It is
   `HEAD` when the plan has no run yet. When
   `python3 <validate-plan-scripts>/run.py status` lists a run whose
   `plan` is this folder, it is the `base` of the last such run.
   Because `ledger.py` records no task while tracked files have
   uncommitted changes, refuse when `git status --porcelain
   --untracked-files=no` prints anything for the repository, with:
   `Commit or discard the changes to <paths> before the run.` The plan folder must also be committed on the run's branch,
   because `ledger.py` records no task whose file is not committed: when
   `git status --porcelain -- <folder>` prints anything, refuse with:
   `Commit the plan folder <folder> before the run.` Check both again
   just before launch, so an edit gate 4 or 6 makes to the plan is
   committed too.
4. **Pre-execution clarification (codebase-aware).**

   **This is NOT a re-validation of the plan.** `$validate-plan`
   (gate 2) has already passed — the plan's structure, acceptance
   criteria, and closed decisions are fine. Gate 4 is a separate,
   codebase-aware gate that fires only when the plan, *read against
   the actual repo state*, has more than one reasonable execution. It
   cannot run until the repo is present, which is why it happens here
   and not inside `$validate-plan`.

   When gate 4 pauses, explain it with this framing so the operator
   does not read it as "the plan is bad":

   ```
   The plan is ready, but <named requirement> could apply to either
   <concrete option A> or <concrete option B> in this project.
   <Explain the practical difference and recommendation, if supported.>
   <Ask for the specific choice needed before starting that work.>
   ```

   Never phrase gate 4 output as "the plan tasks are not atomic" or
   "the plan has problems" — that contradicts the verdict that just
   passed and is the single biggest UX defect this flow has shipped.

   The executor must distinguish **ambiguity** (→ pause or abort) from
   **uncertainty** (→ try). An ambiguity is a point where the plan has
   more than one reasonable reading *given the repo* and picking silently
   would produce code that might not match the author's intent. The
   heuristic:

   > Would a human reading the plan and seeing what I'm about to do say
   > *"yes, that's obviously what I meant"*? If yes, proceed. If no, pause.

   **Three categories that count as ambiguity**

   1. **Referent ambiguity** — the plan names a thing and the repo has
      more than one candidate. *"Modify the user service"* when
      `src/services/user.ts`, `src/api/user/controller.ts`, and
      `src/models/user.ts` all plausibly fit.
   2. **Existing-state ambiguity** — the plan prescribes an addition and
      the repo already has something overlapping. *"Add a rate limiter"*
      when IP-level throttling is already present; add-on, replace, or
      stack are all defensible.
   3. **Scope-boundary ambiguity** — the plan prescribes a change and the
      change's natural boundary crosses something the plan didn't mention.
      *"Refactor the auth middleware into a service class"* when the
      middleware calls a helper in a sibling module and is hooked by a
      logger.

   **What is NOT ambiguity (proceed, do not pause)**

   - *"I don't know how to implement this."* That's an executor-skill
     issue; try.
   - *"There's a better way than the plan specifies."* That's scope
     discipline; follow the plan, log a `medium` finding.
   - General uncertainty about outcomes — not the same as the plan having
     multiple reasonable readings.

   Record every ambiguity — answered or aborted — as a `plan-ambiguity`
   finding in the final report.

   Interactive session → surface each ambiguity with the Codex question tool
   and record the answer as a closed decision appended to the plan
   (this changes planSha — recompute). Autonomous session → halt
   listing the ambiguities as open questions.

5. **Ontology revision.** When the plan's source PRD has a sibling
   `ONTOLOGY.md`, read its Extension Log and its `settled` rows. A task
   or closed decision in the plan that contradicts a `settled` row
   without a matching `revision` entry in that Extension Log → halt with
   an `ontology-revision` finding naming the row and the contradicting
   task.

   An `addition` entry in the `ONTOLOGY.md` Extension Log passes.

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

   This gate does not score readiness. `$execute-prd` owns
   the `Ontology:` verdict; gate 5 only refuses a plan that silently
   rewrites a closed domain fact.

6. **Write-scope check.** From the repository root, run
   `python3 <validate-plan-scripts>/scope_check.py --plan <path> --base <baseSha> --instructions CLAUDE.md`
   with the `baseSha` of gate 3. For a run that follows an earlier one
   on the branch, that is the earlier run's base, not `HEAD`. Run it
   last, so it reads the plan as gate 4 left it.

   Exit 1 → refuse to launch. The script names each code file changed
   since `baseSha` that no task's `write_scope` owns. Show the list and
   say what the operator can do: land work that is
   not the plan's on `default_branch` through its own pull request and
   start the run from there, or, when a file is the plan's work, add it to
   a task's `write_scope` (this changes `planSha` — recompute, and run
   gate 2 again). `--force` does not override this gate.

   Exit 2 → the check could not run (an unknown `baseSha`, an unreadable
   plan, a plan with no write scope). Halt with the script's message; do
   not treat it as a pass.
7. **Repo commands before the first task.** Run the `lint`, `build` and
   `test` commands of `CLAUDE.md ## Commands` once each, from the
   repository root, on the branch the run will launch from. Run all
   three even when one fails. When `## Commands` has an `install` command
   and the project's manifest exists, run `install` first, so a missing
   dependency is not mistaken for a new project. The Orchestrator runs all three again at Checkpoint. Resolve existing
   failures before attributing a failed check to a Task.

   Every command exits 0 → pass.

   A command fails → read its output and decide which of two cases it is:

   - **Nothing to run yet.** The project has no manifest or toolchain
     because the plan's first tasks create it: the output says the
     package manifest is missing, the tool is not installed, or there is
     no such script. Confirm in the plan that an early task creates
     the manifest or the toolchain; when none does, this is the second
     case. This is expected for a new project. Pass, and say in
     one line which commands could not run and why.
   - **A fault in what is already there.** The command ran against
     existing code or tests and failed. Refuse to launch. Show the
     command and the last lines of its output, and say that the fault is
     to be fixed on `default_branch` through its own pull request, or
     made a task of the plan, before the run. One command in this
     case refuses the run, whatever the other two did.

   When the output does not make the case clear, ask the engineer; do
   not guess. `--force` does not override a refusal here.

   This gate cannot see a fault that appears only once the plan's code
   exists, such as a test command that first fails when the first test
   file is written. The run script's check after each task finds those.

   If a command changed a tracked file, gate 3's clean-tree check, which
   is repeated just before launch, refuses the run and names the file.
8. **Pinned commits.** From the repository root, run
   `python3 <validate-plan-scripts>/pinned_check.py --plan <path>`. A
   task can hold an acceptance check such as
   `git diff --quiet f170cbe -- docs/prds`, which passes only while the
   files are what that commit holds. When the files changed after the
   plan was written, as when the spec took a fix, the check names a
   commit that is out of date and would fail only at the end of the
   run. The script runs each such comparison now.

   Exit 1 → refuse to launch. The script names each task, commit and
   file that differs. Show the list and say what the operator can do:
   name the right commit in the task's check (this changes `planSha` —
   recompute, and run gate 2 again), or restore the files to the commit
   the check names. `--force` does not override this gate.

   Exit 2 → the check could not run, or a check names a commit the
   repository does not have. Halt with the script's message; do not
   treat it as a pass.

## The run

Before the first Implementer, follow the `contract-lint` agent step once
for the frozen contracts unless `contract_lint: off`. The Reviewer writes
its report and `next` checks it. Resolve blocking issues in the plan.
Every Implementer and Fixer must stay inside the assigned `write_scope`.
The Orchestrator checks committed changes and non-ignored new files before
verification. Clean up named paths before retrying. Run targeted Task tests
or `test_fast` during attempts. Full tests run at Checkpoint and final acceptance.

After preflight, this session runs the whole run with the step script.

When the plan's current run is finished and its receipt lists parked
tasks, `$execute-plan` on that plan means the follow-on run: see
`finished` below.

The step script is the default because the Workflow needs a model to run each
check and copy back its output. A fork or a spend limit prevents that Workflow
from continuing. The step script runs the checks itself and saves its state on
disk, so any session opened in the repository can continue the run.

From the repository root on the run's branch:

1. Run `python3 <validate-plan-scripts>/run.py next --plan <path>`.
2. Do what the `do` of the object it prints says, then run `next` again.
   Every step says what to run when its agent stops. Repeat until `kind`
   is `finished` or `blocked`.

The step script reads the repo's settings from `CLAUDE.md ## Commands`
itself, so pass it none:

- `task_models` names the model for each plan lane, `fast` and `deep`
  as configured in the target repository. A task runs on its plan's
  `lane`, and a task with no `lane` runs in the deep lane. A fast task
  whose first attempt fails runs its later attempts in the deep lane.
- `review_models` names the models for `first_round`, `recheck`, `fix`,
  `judge` and `report`.
- `code_rules` (on unless the repo sets `off`) and `copy_plumbing` (off
  unless the repo sets `on`) add the generated-code rules to every
  Implementer and fix prompt. `code_rules` asks for one home for each product
  rule, each variable assigned once, plain constructs, names that occur
  once, types that make a wrong state fail to compile, errors that say
  what happened to what, no boundary changed to make code pass, and a
  rewrite on the second failed fix. `copy_plumbing` asks for plumbing
  copied where it is used and not shared, and a sequence of steps left
  as one function. The reviewers are told not to report what the rules
  in force ask for. A repo whose code is not generated by the pipeline,
  such as a library of scripts kept by hand, sets `code_rules: off`.
- `auto_fix` and `auto_defer` (both on unless the repo sets
  `off`) decide what the run does with its judged faults; see `faults`
  below.
- `adversarial_review` and `allowed_vendors` are recorded in the
  receipt. The review itself does not run; see the end of this section.

The step script does not use `milestone_every` or `accepted_risks`.
When the repo sets either, the first step of a run
carries `settings_not_read`, with one line for each. Tell the engineer
each line when you see it, and repeat it in the final report; the run
goes on. In place of `milestone_every` the step script holds the plan to
the default of 5. In place of `accepted_risks` it records no Finding as
an accepted risk: each one is judged, and the engineer decides it.

Start each worker in the target repository on the run's branch, with an
independent context. Give it exactly the one-sentence prompt printed by the
step and the specified model. For “the session's own”, inherit the session
model. With Codex CLI, `codex exec --sandbox workspace-write -C <repo> -m <model> '<prompt>'` can run
a separate session when the host cannot launch a worker in that directory.
Builders need permission to commit in that repository. Keep each Implementer's
`Task <n> from <plan>`, `Plan-SHA` and `Base-SHA` commit lines intact.
Use available background slots for reviews. If the host can run only one
worker at a time, finish the named reviewers in order before continuing.

The kinds of step:

- `agent`: start one agent, on the model named, whose whole prompt is the
  one sentence given. Do not do its work yourself, do not edit files and
  do not read the prompt file into this session. When the agent stops,
  whatever it says, run the command the step gives. `for` says which
  agent it is: none for a task's Implementer, `prd-validation` and `contract-lint` before the
  first task, `report of task <n>` for the judge of an Implementer's
  report, `documentation-pass`, `fix of <finding id>` and `run-report`
  near the end.
  An Implementer may stop with a report and no commit: a question, or a
  fault in a file outside its write scope. Run `done` as for any
  Implementer. It parks nothing: it prints `awaiting: judge`. Run `next`,
  which names one read-only judge. Start that agent on the model the
  step names, with no agent definition, as for the judges at the end of
  the run. When it stops, whatever it says, run the `report-judged`
  command the step gives. Do not judge the report yourself, do not
  answer it, do not start the Implementer again, and do not ask the engineer
  now.
  `report-judged` prints one of these:
  - `parked`: the task is set aside with those that depend on it, and
    the run goes on.
  - `given_again`: the judge found the answer in the spec, and `next`
    names the same Implementer's step again.
  - `ok: false` with `failed`: the judge found the reported fault not
    real, and the attempt failed.
  - `ok: false` with `refused`: the park could not be made. Run `next`,
    which says `blocked`.
  - `ok: false` with a `reason` and neither key: there is no such
    report, or its run is over. Nothing was done.
  - `ok: false` with `errors`: the judge's file failed its check. Start
    the judge once more with the same prompt and run the command again.
- `review`: start one agent for each reviewer named, all in the
  background, then run `next` again at once. A review must not hold up
  what follows. When its agents have stopped, run the `review-done`
  command the step gave. If it names reviewers under `run_again`, start
  those again and run it once more.
  The last `review` of a run is the judging of its findings (`tasks`
  is `judging`, then `judging-second-pass` when the findings needed more
  than one judge). Its agents are judges and not reviewers, and they are
  started and read the same way.
- `wait`: a review is still running. Wait for its agents, run its
  `review-done` command, then `next`.
- `checkpoint`: every task is built. Run the `checkpoint` command it
  gives, in the background, and wait for it. It runs the whole plan's
  checks and can take ten minutes. If what it prints has a `fix`, start
  that one agent, and run `checkpoint` again when it stops. Never fix a
  failed check yourself.
- `final-checks`: the Documentation pass or a fix committed something,
  or the run parked a task, and the last reviewers and Fixers have stopped. Run the
  command it gives, in the background, and wait for it. Send no fix
  agent whatever it prints: the result goes in the receipt as it is.

`blocked` → stop and report its `reason`. The usual ones are a task that
failed its check three times, a PRD that is not ready, a Checkpoint that
still fails after three rounds, and a Documentation pass whose commit
failed lint or the build. When the step names a run, `receipt.file` names the run's receipt, which
holds what the run did up to there. It is not frozen and is in no commit.

A parked task is one whose Implementer found a choice the PRD, the spec and
the plan do not make, and wrote a question to the file its prompt names.
A task is also parked when its Implementer reported a fault in a file
outside its write scope and the judge found it real. A judge reads the
report first, and the task is given to its Implementer again, once, when
the spec already answers it.
The run sets a parked task aside and builds the rest. Every task that
depends on it, directly or through another task, is parked with it and
is recorded as waiting on it. The script puts the branch back to where it
was before the task's first attempt, so the task's commits are gone.
The commits it takes off stay reachable at the ref `report-judged`
prints as `kept_ref`. It moves the untracked files the Implementer left out
of the work tree, into the folder `report-judged` prints as
`removed_to`, and deletes none. Files that
were untracked before the task began are kept. Parked tasks' checks
are not required, so the run can still end `Success` with its gates
passed. A task is not parked, and the run stops as `blocked` with
nothing reset or moved, when one of its commits lacks the `Base-SHA`
trailer, when a tracked file has a change that is not committed, when
its commits added a file the ignore rules hid, or when git will not move
the branch back without losing uncommitted work. The reason names the
commits or the files. A park that is refused prints `refused` at
`report-judged`, and the `next` after it says `blocked`. A plan in
which every task left is parked, with nothing built, is `blocked` too:
there is no change to review. `parked_tasks` on the step carries the
questions. The engineer answers them, and the run goes on through
`restart`. A report the judge gave to the Product Owner is put to
the engineer as a question and is never a finding, so the run makes no
fix for it.

To start again after `blocked`: a stopped run does not go on by itself.
Its attempts and rounds are spent, so `next` gives the same answer until
something changes. Stop and report the reason. Putting the cause right is
the engineer's: do not edit product code, the plan or the spec yourself,
and do not delete or skip a failing check. You may make one kind of edit
without asking, when all of these hold:

- it is to a test file, and a reviewer or an Implementer of this run has
  already named that test as faulty;
- it only narrows what the test reads, such as to the rows the test
  itself made;
- it removes no assertion and loosens none.

Make that edit as one commit of its own, say in its message what was
wrong, and tell the engineer what you changed and that the edit is yours
and not an Implementer's. For any other cause, ask the engineer and wait.
Once the cause is put right, run `next` once more. If it still says
`blocked`, run
`python3 <validate-plan-scripts>/run.py restart --plan <path>` on the
same branch, then `next` as before. Do not delete
`.git/savviety/run.db`: that loses the stopped run. `restart` does this:

- It freezes the stopped run's receipt as `Blocked`, with the Stage that
  stopped it `Failed` and a task that used its three attempts as a
  blocked task, and commits it in `docs/runs/<its id>/` with the run's
  other records. Its findings go to the Issue Log. Nothing of that run
  is changed afterwards.
- It starts a new run with a new id and the base commit of the first
  run, so the new run's reviews read the earlier commits too.
- The new run skips the tasks in the ledger and builds the others.
  Its attempts and its Checkpoint rounds are counted from nothing.
- The new run does every Stage again but one. The Milestone review is
  recorded `Skipped` with reason `passed in an earlier run` when the
  stopped run passed it and the new run builds no task. PRD validation,
  the Checkpoint, the Domain review, the Documentation pass, Plan
  alignment and PRD acceptance always run: they read the whole change,
  which is not what the stopped run read.

`restart` lists every commit made on the branch since the run first said
`blocked` as `outside_commits`, in what it prints and in the new run's
receipt. No Implementer or Fixer made those commits, so the new run's
reviews read them and the list of findings names each one. Report them.

`restart` refuses a run whose last `next` did not say `blocked`, and a
run that is over. Run twice, it starts one new run, not two. Report both
runs: the stopped one's receipt and the new one's.

`finished` → the run is over. `receipt`
holds the frozen receipt's file and its facts: `terminal_state`, `gates`
with `gate_failures`, `candidate`, `pending_decisions` and `incomplete_tasks`. Go on from
"Interpreting the result" with those, with `run_dir` as the run folder
and `report` as the Run Report when it is there. If `receipt` carries a
`not_recorded` list, report each line of it: those findings are in no
receipt. `timeline` names the file that says how long each agent, each
review and each run of checks took.

When `parked_tasks` is not empty, report it before anything else: each
task that asks, with its question in full and where its Implementer looked,
then the tasks that wait on it. The engineer answers by editing the
PRD, the spec or the plan, and commits the answer. `$execute-plan` on the
same plan then runs
`python3 <validate-plan-scripts>/run.py follow-on --plan <path>` and goes
on with `next` as before. `follow-on` starts a new run that builds the
parked tasks. That run has its own receipt, which names the first run
in `follows`, and its reviews read only what it builds. The first run's
receipt is not changed. A task may ask again and be parked again.

A parked task with `answered_by: fix` needs no answer. A fault outside
its write scope stopped it, and the run fixed the fault and proved the
fix. Report it as such, with its finding's id, and do not put a question
to the engineer for it. Say that `follow-on` builds it. Do not start
`follow-on` unasked.

`follow-on` refuses, and says why, when:

- the plan's run is not finished, did not end `Success`, or parked no
  task;
- the run stopped as `blocked`, which goes on through `restart`;
- the branch no longer holds the commit the first run checked;
- tracked files have uncommitted changes;
- nothing under the PRD's folder or the plan folder has changed since
  the first run's candidate, and no parked task's fault was fixed and
  proved by the first run. The question then has no answer on disk,
  and an Implementer given the same text would ask it again. No flag passes
  this check.

Run twice, it starts one run. `next` on a finished run prints `finished`
again and builds nothing, whatever has been edited since.

`faults` is there when the run had findings. Before the receipt is
frozen, judges read the code and state facts about each finding: whether
it is real, what the spec says, how a fix could be proved and how many
files it touches. Findings that one fix would close become one fault, and
a table in `run_judging.py` gives each fault one outcome from those
facts. The run then acts on the outcome, so the engineer reads only what
needs him:

- `fix candidate`: real, a fix could be held to a proof, the fault is
  high or the spec states the rule, and the fix touches at most three
  files. The run sends a Fixer for each, one at a time (a step with
  `for` set to `fix of <finding id>`). When the agent stops, run the
  `fix-done` command the step gives. The script proves the fix itself:
  it takes the fix out, expects the agent's test to fail, puts it back
  and expects a pass. A fix that is not proved is removed and its fault
  needs a decision. A repo with `auto_fix: off` gets no Fixer.
- `ask the owner`: the spec does not decide it. It needs a decision.
- `record`: real, and no fix candidate. At medium or low it is marked
  `deferred` and needs no decision, unless the repo sets
  `auto_defer: off`. At high or critical it needs a decision.
  A fault an Implementer reported, which stopped a task, is never
  `deferred`, whatever grade the judges gave it. It is a fix candidate
  when a fix has a proof and touches at most three files, and otherwise
  it needs a decision. A fault that no judge found real is dismissed, as
  any other.
- `drop`: no judge found it real. It is dismissed.

`faults.file` names the committed list and `faults.outcomes` counts it.
`fixes.proved` lists the faults the run fixed and `fixes.removed` the
fixes it took out again, each with why. If the last run of the checks
fails with fixes in place, the `final-checks` command removes every fix,
runs the checks again and lists them under `fixes_removed`. `fixes.file`
names `fixes.json` in the run folder, which says how each fix ended and
is written after those checks; a run that made no fix writes it with an
empty list. `numbers` gives three counts, which the Run Report shows too
and reads from the run folder's files: `fixes_proved`, `fixes_undone`,
and `auto_resolved_without_engineer`, the judged findings that need no
decision.

Report in this order: what needs a decision (the receipt's `pending_decisions`,
the questions first, each with its `disposition_reason`), what the run
fixed, then the counts of deferred and dismissed. Do not ask the
engineer to decide a deferred or dismissed finding, and do not fix one
yourself. `faults.not_judged` lists the findings whose judge gave no
usable verdict: they wait for a decision as before. The receipt keeps
every finding as its review reported it, with the judges' mark in
`judged`.

A session that starts while a run is unfinished continues it the same
way: `run.py next` gives the open step again. `run.py status` prints
every run, the stopped ones too, each with its attempts.

What the receipt holds: every task, every round of checks, and every
finding of the Milestone reviews, the Checkpoint's agent, the Domain
review, the Documentation pass's re-check, Plan alignment and PRD
acceptance. A fault two reviews name is one finding that cites both.
Each is recorded when the run learns it, so a Stage's `recorded_at` is
the time it finished. Until the run ends the receipt is kept in
`.git/savviety/receipts`, where no Implementer's `git add -A` can commit it
half written; then it is copied to the run folder and committed.

What a run does not do:

- Tasks run one at a time.
- The run fixes only what it can prove: a check that fails at the
  Checkpoint, and each `fix candidate` fault. No other finding gets a
  Fixer or a re-check round. A fix the engineer asks for after the
  run is made by hand: the engineer asks this session for it in the
  ordinary way, and "Decisions" step 5 records it. No command of the
  run starts a Fixer for it.
- It does not run the Adversarial review. A repo that sets
  `adversarial_review: on` still gets its run. The receipt records the
  setting and `allowed_vendors`. When the run changed a code file the
  Stage is `Skipped` with reason `not supported`, and the Run Report
  says at its top that the review did not run; with no code file the
  reason is `not applicable`, as it is with the review off. Tell the engineer so when you report the result. Only
  `on` with no `allowed_vendors` list is refused at the first `next`.

A parked task is the one case in which a run ends `Success` with part
of the plan not built.

## Interpreting the result

The run script writes the Run Receipt itself, through `run_receipt.py`.
The run folder `docs/runs/<run id>/` holds
`receipt.json` (the record), `receipt.md` (the same record for people)
and `reports/<stage-slug>-r<round>.json` (one Review Report per review
round). Never write or edit those files. A run passes through ten
Stages in this order: PRD validation, Planning, Implementation,
Milestone review, Checkpoint, Domain review, Adversarial review,
Documentation pass, Plan alignment and PRD acceptance. Each Stage is
recorded Passed, Failed or Skipped (with a
reason); a Stage the run never reached is recorded Not reached when the
receipt freezes.

The run does not take an agent's word that a task is done or that the
tests pass. `verify.py` runs Task acceptance checks, lint, build and optional fast tests.
At Checkpoint the receipt's `evidence` list records every command, its
exit code and the commit it ran against. The step script calls
`verify.py` itself, so no agent carries a check's output. A task whose
checks fail gets another attempt with the real failure. The whole plan's
checks run again after the Documentation pass or a fix commits anything,
so a pass never describes code that has since changed.

The Documentation pass is given the
plan's closed decisions and is told to leave a file alone where a comment
edit would break an acceptance check, such as a file the plan requires to
be an unchanged copy. An acceptance
bullet that is not of the form "`<command>` exits <n>" is recorded as not
run: it is neither a pass nor a failure.

A check that fails at the Checkpoint gets a Fixer, and the Checkpoint
then runs again, for up to three rounds. After the reviews the run fixes
each fault its judges call a fix candidate and holds the fix to its
proof, as "The run" says. No review Stage runs a re-check round after a
fix.

Stage 1, PRD validation, uses the readiness verdict the plan's
frontmatter records when the PRD is unchanged since it was scored (its
hash still matches `prd_sha`). It scores the PRD itself only when the plan
records no verdict or the PRD has changed, and the Stage notes say which.

Stage 4 runs one spec Reviewer and one tests Reviewer (`concept/tests`)
on each milestone diff while Tasks remain. Any deep Task, a high-risk
path or `dual_spec_review: always` adds an independent spec Reviewer.
Reviewers leave test execution to the Orchestrator. The Domain review
covers the last milestone. With only one milestone the Stage is Skipped
with reason `no milestones`.

Stage 6, the Domain review, reads the whole change. The step script
selects the Domains of the full profile that apply to the diff and names
one reviewer for each. `concept/architecture` therefore has a reviewer of
its own, because one reviewer that applies every Domain reports almost no
design fault.

Stage 8, the Documentation pass, runs on code changes. It is Skipped
with reason `not applicable` when no changed file has Change Kind
`code`. Otherwise one agent checks the code elements the run added or
changed in logic against each file's Documentation Standard, corrects
comments that no longer match the code, deletes comments that only
restate the code, removes plan and requirement ids from comments, and
commits. Comments are for the outliers, the places where a developer
would stop and ask why, so it also deletes summaries of what a function,
a type or a file does. It adds no comment to an element that has none,
and keeps text when it is unsure whether the text is a reason. It runs no build and no tests.
A script then runs lint and the build on that commit, and runs the tests
only when it cannot prove the commit changed comments alone. The
Checkpoint does not run again for the pass's own commit. The agent adds reasoning only where a Decision Record, the plan or a
Requirement states it, and writes no `[inferred]` text. An element the
run left unchanged is outside the standard, and so is a change of
whitespace or layout alone. A second agent that made no edits then
re-checks the same files and reports what is still wrong as high
Findings with source `documentation-pass`, under three rules:
`restating-doc-comment`, `plan-reference-in-comment` and
`stale-doc-comment`. They are recorded like every reviewer's Finding and
do not fail the run. The receipt's optional `doc_standards`
object maps each changed code file to its standard id, and the Stage
notes name any file that fell back to `general`.

Read the frozen receipt facts from the `finished` step.

- `terminal_state` is `Success` or, after restarting a blocked run, `Blocked`.
- The three facts, which replace a one-word result. Each is a script's
  count or comparison, and none is a judgement:
  - `gates` and `candidate` — `passed` only when the run ended
    `Success`, the plan on disk is the one the run was given, and every
    check the plan requires passed on the commit `candidate`; `failed`
    otherwise. A `Success` run can have failed gates. `gate_failures` in
    `receipt.json` lists each check that fell short, with its reason.
  - `pending_decisions` — the number of Findings that wait for the engineer's
    decision.
  - `parked` — the ids of the tasks the run did not build. There are
    two reasons, and each task record's `status` says which. `parked`:
    the task's Implementer asked a question, or the task waits on one that
    did; its checks are not required. A `parked` task that asked may
    carry `report_kind`, `judged` and `finding`; see
    `../validate-plan/references/run-receipt.md`. `blocked`: the task failed; its
    checks stay required, so the gates fail. The engineer acknowledges
    every id at `sign`.
- Read `run_id`, `frozen_at`, the plan, base and branch from `receipt.json`.
- `tasks` — each task's result; `routing` — one entry for each task
  attempt, with `task`, `attempt`, `lane` (`fast`, `deep` or `inherit`),
  `model` and `reason`. The `reason` is the plan's `lane_reason`; for a
  task with no lane it is "the plan gave no lane"; for an attempt moved up
  after a failure it is the plan's reason followed by "; moved to the deep
  lane after a failed attempt".
- `findings` — each Finding's `id`, `severity`, `state` and
  `fingerprint`. The full Findings and the Stage results are in
  `receipt.json`.

Run `python3 <validate-plan-scripts>/validate_receipt.py --run-dir
<run_dir>` on the result and report whether the receipt validates, then
commit whatever in the run folder is not yet committed. The step script
commits the receipt itself. Report the terminal state, the three
facts and the run folder: whether the gates passed and on which
candidate, how many Findings wait for a decision, and which tasks are
parked. Give no one-word result of your own, such as "passed", "clean"
or a grade, and do not add or change Finding states: the receipt is the
record. A run whose gates passed is not thereby accepted: only the
engineer's decisions and signature make it so (see "Decisions"). For any
terminal state other than `Success`, say which Stage
failed and what the operator must do next, using the Stage notes in
`receipt.md`. When the gates failed, name each `gate_failures` entry.

When a `Success` run holds an Unresolved Finding, name each one in the
report with its file, its Level and what is wrong: the run ended with a
known problem in the code, and the engineer must decide on it before the
work is merged.

### The Issue Log and the Run Report

After the receipt is frozen, whatever the terminal state, the run script
does two more things. Neither can change the terminal state; a failure of
either is logged.

- It writes the run's levelled Findings to the Issue Log, `docs/issues/`:
  one JSON file per Issue and a generated `INDEX.md`, listed by Level and
  then state. `issue_log.py sync` writes them, and the changed files are
  committed with the subject `chore(issues): record the issues of
  <run id>`. A run with no levelled Finding makes no such commit, and a
  check is never written to the log. An Issue found by several runs is
  one file with a sighting for each run.
- One agent then writes the Run Report, `report.html` in the run folder:
  the outcome, what needs a decision, what was built, what was fixed, and
  what was left, grouped by Level. Every count, Level, state, commit and
  path in it comes from the receipt and the log.

Open the report for the operator: when `lavish-axi` is on PATH, run
`lavish-axi <run_dir>/report.html`; otherwise print the report's path.
The report is read-only. When the run returned no report, say so and
report from `receipt.md`.

The report's outcome shows the three facts and, once `decisions.json`
exists, the engineer's decisions. It is written at the freeze, so it goes
stale with every decision; "Decisions" says when to write it again.

## Decisions

A frozen receipt records what the run found. It does not say the work is
accepted. The engineer decides on every Finding that needs a decision and
signs, and `dispose.py` (`<validate-plan-scripts>/dispose.py`) records it
in `decisions.json` in the run folder. The file's rules are in
`<validate-plan-scripts>/../references/decisions.md`. Run every command
below from the repository root.

1. **Show the list.** After the receipt validates, run `python3
   <validate-plan-scripts>/dispose.py list --run-dir <run_dir>` and show
   the engineer what it prints. The first `list` creates
   `decisions.json`, so write the report again after it (step 4).
2. **Take each decision from the engineer.** Ask with the host's question
   tool, one question for each Finding or for each
   group of related Findings, with the choices waive, fix and dismiss
   and the engineer's reason. Never decide for the engineer. A suggestion
   in the list ("suggested: dismiss", "suggested: duplicate of", "reported
   fixed", "suggested: accepted risk") is a model's mark, not a decision:
   show it, and never record it as a decision unless the engineer chooses
   it. In a session with no question tool, or an autonomous one, record
   no decision: write the report again (step 4), report the validator's
   line (step 7) and say that the decisions are the engineer's to make.
3. **Record it.** `python3 <validate-plan-scripts>/dispose.py decide
   --run-dir <run_dir> --ids <ids> --decision waive|fix|dismiss --reason
   "<the engineer's reason>" --by "<the engineer's name>"`. One command
   may carry several ids when the engineer gave one decision for them.
4. **Write the report again.** After every `dispose.py` command that
   changes `decisions.json` (the first `list`, `decide`, `round`, `add`,
   `reviewed`, `recheck`, `sign`), run `python3
   <validate-plan-scripts>/run_report.py --run-dir <run_dir> --issues-dir
   docs/issues --prose <run_dir>/report-prose.json`, with the prose file
   the run left in the run folder, so the page the engineer opens shows
   the decisions. Leave `--prose` out when the run left no prose file.
5. **When the engineer asks for a fix,** it is made by hand. They ask
   the session for it in the ordinary way, this session makes it, and it
   is committed. The run sends no Fixer for a fix asked for after it
   ended. Then:
   - `dispose.py round --run-dir <run_dir>` runs every check on the new
     commit, opens the next round and prints how many files changed since
     the last round. `dispose.py list` then names them, under "Review
     again".
   - Re-review those files and show the engineer what you found. Record
     each new fault with `dispose.py add --run-dir <run_dir> --file
     <path> --severity critical|high|medium|low --summary "<text>" --by
     "<name>"`; the engineer decides on it like any other.
   - `dispose.py reviewed --run-dir <run_dir> --by "<name>"` records that
     the re-review was done.
   - For each id whose fix was asked, `dispose.py recheck --run-dir
     <run_dir> --id <id> --result fixed|still_present --evidence "<what
     was checked>" --by "<name>"`.

   A `fixed` re-check closes an id, and `reviewed` is needed to sign, so
   both are the engineer's to give. Show the engineer the re-review and,
   for each re-check, the result and the evidence you propose, and
   record `reviewed` and each `recheck` under the engineer's name only
   after they confirm it. Never record `fixed` on your own judgement.
6. **Sign.** When no id is open, the engineer signs: `dispose.py sign
   --run-dir <run_dir> --by "<the engineer's name>"`, with `--incomplete-tasks
   <ids>` giving the receipt's Incomplete Task IDs when there are any. Sign
   only on the engineer's word, never on your own.
7. **Report the validator's line.** Run `python3
   <validate-plan-scripts>/validate_receipt.py --run-dir <run_dir> --git`
   and report its `ACCEPTED` or `NOT ACCEPTED` line word for word. Read
   the line, not the exit code: a run with no decisions file prints
   `NOT ACCEPTED: no decisions file` and exits 0. Only the validator says
   whether a run is accepted; do not say it yourself.
8. **Write the certificate.** After `sign`, run `python3
   <validate-plan-scripts>/certificate.py --run-dir <run_dir>`. It writes
   `certificate.md` in the run folder: the signed commit, the checksums of
   the plan, the requirements and the lockfile, the skills commit, the
   run's result and the signature. Run it without being asked, and give
   the engineer its path. Exit 2 means the run is not signed or not
   frozen; say so and write nothing by hand. The certificate reads the source stamp beside the installed Codex skills.

Commit the run folder, with the certificate, after `sign`, and whenever
the engineer stops part-way. `dispose.py round` ignores uncommitted changes inside the run
folder and `docs/issues/`, both in its own check and in the evidence
(`verify.py --ignore-dirty`), so an uncommitted `decisions.json` neither
blocks a round nor fails its gates. Any other uncommitted or untracked
file does block it. A commit after the signed candidate that changes a
file outside those two folders voids the signature.

### Filing issues for triage

A run leaves the Findings it did not fix for a person to triage. The
Documentation pass's re-check gives a verdict on each Recorded Finding
under one of its three rules, whatever the severity, and a `fixed`
verdict makes the Finding Verified. A missing-reason Finding
(`reasoning-free-doc-comment`) is never put to the re-check.
`python3 <validate-plan-scripts>/run_receipt.py issues --run-dir
<run_dir>` prints one issue for each: every Recorded Finding, and every
Unresolved Finding of a run that ended `Success`. Report how many there
are.

When the repo sets `triage_issues: on`, run the same command with
`--create` after the run folder is committed. It files each issue in the
repo's GitHub project through `gh`, with the labels `pipeline-finding`
and `severity:<severity>`, and skips a Finding whose fingerprint already
has an open issue, so a fault found by several runs is filed once. Report
the URLs it prints under `created` and `existing`. Without the setting,
do not create issues: filing them writes to a place other people read.

## Decision records

Write records per `_internal/decision-record/SKILL.md` for choices a
future run could plausibly reverse — ambiguity resolutions from
preflight gate 4 and accepted-risk deviations always qualify.
