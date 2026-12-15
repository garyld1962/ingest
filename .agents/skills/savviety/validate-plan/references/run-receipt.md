# Run Receipt

A Run Receipt is the JSON record of one pipeline run: which stages ran, what
each one found, and how the run ended. `scripts/validate_receipt.py` checks a
receipt against this format.

A run keeps its receipt in `docs/runs/<run_id>/receipt.json`, beside
`receipt.md` and the Review Reports in `reports/` (see `review-report.md`).
`validate_receipt.py --run-dir <folder>` reads `receipt.json` from the folder
and checks every Review Report it cites with `validate_review_report.py`.
It then says whether the run is accepted (see Accepted).

A receipt is unfrozen while the run goes on and frozen once it reaches a
terminal state. A frozen receipt carries `frozen_at` and `terminal_state`.

## Run Receipt fields

| Field | Required | Type and values |
|---|---|---|
| `run_id` | yes | `<plan-slug>--<first-start-UTC>` |
| `base_sha` | yes | string |
| `plan_slug`, `plan_sha` | no | strings; a run of a plan carries both. A receipt without them, for a review with no plan, has `gates: failed` (see The three facts) |
| `prd_slug` | yes when a PRD exists | string |
| `started_at`, `frozen_at` | started yes; frozen once terminal | ISO 8601 UTC timestamps |
| `stages` | yes | frozen: exactly ten entries, in list order; unfrozen: the Stages recorded so far, distinct, in list order |
| `stages[].name` | yes | one of the ten names |
| `stages[].result` | yes | Passed, Failed, Skipped, Not reached |
| `stages[].skip_reason` | when Skipped | repo setting, reviewer unavailable, not supported, not applicable, no milestones, passed in an earlier run (see Skip reasons) |
| `stages[].recorded_at` | yes | ISO 8601 UTC timestamp |
| `stages[].reports` | review stages | list of Review Report ids, `<run_id>/<stage-slug>/r<round>`. The Implementation Stage may carry `reports` too, with the one report `<run id>/implementation/r1`, which cites the findings made from Implementers' reports. It has no reviewers |
| `stages[].domains` | no | list of `kind/id` strings, the Domains the Stage applied |
| `stages[].notes` | no | e.g. "same-model adversarial review", "fallback documentation standard used" |
| `domains` | yes | list of Domain ids, each `kind/id` with kind from `concept`, `dialect`, `platform`, `business` and a lower-case id; any other label a reviewer returns is not a Domain and is not recorded |
| `file_domains` | no | object mapping a reviewed file path to the Domain ids applied to it; a later round only adds to it. It shows that a Domain reviewed only the files of its Change Kind |
| `components` | when code changed | list of names with their files |
| `tasks` | no | list of task results, one per task id; each has an integer `id`, a `status` of `done`, `blocked` or `parked`, and a count of `attempts` of at least 1 (0 or more for a `parked` task). A `done` task names its `commit`: the commit `verify.py` checked the task at, read from git and never taken from an agent's reply. The tasks of a parallel group share one commit, that of their merged branch, which is checked once after the last merge. A task whose parallel group failed is `blocked`, even when its own lane had finished: the lane's code is on a branch the run did not check. A `blocked` task names its `failure`. A `parked` task was set aside because an Implementer had a question the spec does not answer. It has no `commit` and no `failure`, and exactly one of two things: `question`, a non-empty string, with `looked`, a non-empty list of the files and sections the Implementer read (the task that asked); or `waits_on`, a non-empty list of the ids of the parked tasks with a `question` that it depends on, directly or through another (a task that waits). A `parked` task that asked may also carry `report_kind` (`question` or `fault`), `judged` (an object: the facts a judge stated about the Implementer's report before the task was parked) and `finding` (the id of the finding of this receipt made from the report). `judged` here is the mid-run judge's and settles nothing: the finding's own `judged` is the end-of-run judging's. A task that waits carries none of the three. A `done` or `blocked` task has none of `question`, `looked`, `waits_on`, `report_kind`, `judged` and `finding` |
| `tasks[].ledger` | no | `true` when the done ledger skipped the task: the record is `done`, names the `commit` from the ledger line and has `attempts` 0. Without `ledger`, `attempts` is at least 1 |
| `evidence` | no | list of evidence entries, one per call of `verify.py` the run recorded, in order. An entry has `at` (where in the run the checks ran, such as `Task 3` or `checkpoint:r1`), `commit` (the commit checked), `dirty` (whether the tree had uncommitted changes), `passed` (true exactly when no check failed), `checks` and `duration_ms` (the whole milliseconds the call took, zero or more). A check record has `kind` (`acceptance`, `lint`, `build`, `test`, `test-cases` or `comments-only`), `command`, `status` (`passed`, `failed` or `not_run`), `task` for a task's check, `expected_exit` and `exit_code` for a command that ran, `note` and `duration_ms` (the whole milliseconds the check took; a record that did not run has none, except `comments-only`, whose proof always runs). `duration_ms` is optional in both places: a receipt written before phase 2 of the pipeline fix has no durations |
| `findings` | yes | list of Finding records |
| `settings` | yes | the repo settings read at start (see Settings) |
| `vendors` | no | list of vendor names: every vendor whose tool was started for the Adversarial review, so every vendor that was sent the diff (see Vendors) |
| `errors` | yes | list; empty when none |
| `terminal_state` | once frozen | Success, Clean no-op, Blocked, Approval required, Exhausted, No progress |
| `gates` | once frozen | `passed` or `failed`: whether every required check was met on the candidate commit (see The three facts) |
| `candidate` | once frozen, when the run recorded evidence | the commit of the last evidence entry, a 40-character commit id: the product commit the gates were judged on |
| `gate_failures` | once frozen | list, empty when gates passed; each entry is a required check that fell short, plus a `reason`: `failed`, `not_run`, `absent` or `earlier_commit` |
| `pending_decisions` | once frozen | integer: the number of Findings that are not auto-resolved, so wait for the engineer's decision |
| `incomplete_tasks` | once frozen | list of the ids of the tasks with status `blocked` or `parked`, in record order |
| `follows` | no | non-empty string: the id of the finished run this run was started to build the parked tasks of |
| `outside_commits` | no | non-empty list of `{commit, subject, files}`: the commits made on the branch while the run this one replaced was stopped |
| `required_checks` | when Success | list of the checks the run had to pass, as `verify.py --required` lists them from the plan folder and the launch commands. Each has a `kind` and a `command`, a `task` for a task's check, and an `expected_exit` for a command that is run. The checks of a task recorded `parked` are left out, and a receipt that holds one is refused |
| `plan` | once frozen, when the freeze named it | the path of the plan folder the required checks were read from |
| `target` | once frozen, when git resolves it | object with `branch`, the branch the work merges into (`launch.commands.defaultBranch`), and `revision`, its commit at the freeze |
| `limit_reached` | when Exhausted | object with `limit` (`per_finding` or `per_run`) and `value` (positive integer) |
| `change_kinds` | yes | object mapping each changed file path to `skill prose`, `code` or `other` |
| `doc_standards` | no | object mapping each changed code file path to the id of the Documentation Standard it must meet: `csharp`, `typescript`, `python`, `rust`, `go` or `general`, as `doc_standard.py` prints it. `general` shows the fallback standard was used. Once recorded, a file's entry cannot change |
| `applied` | no | object mapping each applied record's sequence number to its FNV-1a checksum; the writer keeps it in the receipt so that a record and the note that it was applied land in one write, and a repeated record is ignored |

## Finding fields

| Field | Required | Type and values |
|---|---|---|
| `id` | yes | `F-<n>`, unique in the run |
| `fingerprint` | yes | file path, source, rule, target; unique in the run |
| `severity` | yes | critical, high, medium, low |
| `summary`, `evidence` | yes | text; file and line citations |
| `reports` | yes | Review Report ids that reported it; never empty |
| `fix` | no | text; the fix the reviewer suggested, which the Issue Log copies into the Issue |
| `consequence` | no | text; one sentence on what goes wrong and for whom, set by the Triage Judge |
| `disposition` | no | `dismissed`, `duplicate`, `needs_decision` or `deferred`, with the text `disposition_reason`; a dismissed or duplicate Finding has the state Recorded. `deferred` is a real fault at medium or low that a step-script run filed without asking |
| `judged` | no | object set by the judging of a step-script run's findings: `outcome` (`fix candidate`, `ask the owner`, `record` or `drop`), `reason`, the judge's `severity` and `checked`, the `file:line` places the judge read |
| `duplicate_of` | for a duplicate | the `F-<n>` id of another Finding of the same receipt; set only with `disposition: duplicate` |
| `history` | yes | appended list of state, time and cause |
| `state` | yes | the last history entry: Open, Fix claimed, Verified, Accepted risk, Unresolved, Recorded |
| `acceptance_criterion`, `pattern`, `convention` | when relevant | the criterion, Pattern or Codebase Convention it concerns |
| `requirement_ids` | no | list of strings: the ids of the Requirements the Finding cites. A reviewer returns them as `requirements` |
| `line` | no | positive integer: the line of the fingerprint's file the Finding is about, at the commit that was reviewed. It is where to look, never part of the fingerprint: a fix moves it |
| `quote` | no | text: the words of the code or the requirement the reviewer quotes as the fault. A quote of code is on or near `line`; the report check refuses one that is not (see Where a Finding points) |
| `quote_source` | no | repo-relative path: the file a quoted requirement's words are in. Without it the `quote` is of the fingerprint's file |
| `location` | no | text: for a Finding about something missing, the enclosing function or the file where it belongs. Such a Finding has no `quote` |
| `failing_test` | no | text: a test that fails because of the fault |
| `raised` | when the severity was raised | appended list of `from` (the severity before the raise) and `report` (the id of the report that raised it) |

The `fingerprint` is an object with four string fields:

| Field | Value |
|---|---|
| `file` | repo-relative path with forward slashes |
| `source` | the Domain id or the stage reviewer name that reported it |
| `rule` | an id from the fixed rule list of the Domain or Stage: a Domain's ids are in its `rules` frontmatter, and a Stage with no Domain has its ids in the run script |
| `target` | the thing the finding concerns, written as it appears in the file: the name referred to, the contract cited, the symbol at fault. On a code file, when the fault is in a listed symbol, it is that symbol's name from the file's symbol list (`Type`, `Type.member`, `name`). Never a line number, which moves when the file is fixed |

The `target` keeps two faults of the same rule in one file apart.

When the run script registers a Finding, or matches a re-check verdict,
on a file that has a symbol list, it resolves the `target` in this order:

1. It rewrites `::` and `#` to `.` and removes a trailing `()`.
2. A target equal to a listed name is kept.
3. Otherwise, when exactly one listed name equals the target, ends with
   `.` plus the target, or is what the target ends with after a `.`,
   that listed name replaces the target.
4. Otherwise the target is kept as written.

A Finding whose target stays outside its file's symbol list, or whose
rule is in neither the Domain rule list nor its Stage's rule ids, is
still recorded with the values as written. Its first `history` entry's
cause says `target not in the symbol list` or `rule not in the rule
list`. A real fault is never dropped or merged for being unlisted. A
file with no symbol names adds no such note.

The fingerprint is provisional until a real fixture run shows it survives a fix.

## Where a Finding points

A step-script run checks each reviewer's report before any Finding is
registered (`run_review.py`, `quote_errors`). A Finding about code is one
of two kinds, and its fields say which:

- **A line that is there.** It gives `line` and `quote`. The quote must
  start within three lines of `line` in the file at the commit that was
  reviewed, read from git and not from the work tree, which a later task
  may have changed. Runs of whitespace are compared as one space.
- **Something missing.** It gives `location` and no `quote`.

A `quote` with a `quote_source` is a requirement's words and must be in
that file at the same commit. A report that breaks any of this is refused
whole and its reviewer is run again, as for a report of the wrong shape.

Plan alignment, PRD acceptance and the Checkpoint's exercise report
against a task or a criterion, so their Findings need neither a quote nor
a location. A receipt written before this check has Findings with none of
the four fields, and is still valid.

Each `history` entry is an object with `state`, `time` (ISO 8601 UTC
timestamp) and `cause`.

The Triage Judge records a Defect's severity separately from the
Reviewer's original Finding. Triage Policy determines which Defects
qualify for repair or deferral. With `auto_fix` enabled, a Fixer gets
one attempt per eligible Defect. The runner marks a fix Verified only
after it checks the proof. The Lead Engineer decides outstanding Findings.

The severity values stay `critical`, `high`, `medium` and `low` in
the receipt; the Issue Log and the Run Report show them as Critical, High,
Medium and Low.

A later report of the same fingerprint with a higher severity raises the
Finding's `severity` and adds an entry to `raised`; a severity is never
lowered. A Recorded Finding raised to critical or high becomes Open, or
Accepted risk when it matches an expected finding.

## Stages

A frozen receipt's `stages` holds exactly these ten names, in this order.
An unfrozen receipt holds only the Stage results recorded so far, each name
once, in this order:

1. PRD validation
2. Planning
3. Implementation
4. Milestone review
5. Checkpoint
6. Domain review
7. Adversarial review
8. Documentation pass
9. Plan alignment
10. PRD acceptance

The Orchestrator writes `schema_version: 5`. Readers translate v4 fields
and severities in memory. The original bytes remain the basis for every
digest and signature. Writers refuse to update v4 receipts.

A stage that never started is recorded as `Not reached` when the receipt
freezes. A stage that ran always has its own result: the stage that ends the
run is `Failed` and lists the reports of the rounds it ran, and an unexpected
error fails the stage it stopped. Implementation and Milestone review run
interleaved, so when one of them ends the run the other is recorded too. If
the Milestone review ends the run, Implementation is `Failed` when a task has
not run, with a note naming the tasks committed and not run, and `Passed` when
every task was committed. If Implementation ends the run, a Milestone review
that already passed is `Passed`. Only a `Skipped` stage carries a `skip_reason`.

### Skip reasons

| Reason | Stages it may appear on |
|---|---|
| `no milestones` | Milestone review |
| `repo setting` | Adversarial review |
| `reviewer unavailable` | Adversarial review |
| `not supported` | Adversarial review |
| `not applicable` | Milestone review, Adversarial review, Documentation pass |
| `passed in an earlier run` | Implementation, Milestone review, Domain review, Adversarial review, Documentation pass |

A run launched with an earlier frozen run of the same plan and base commit
does not repeat the Stages that run passed. Each is `Skipped` with reason
`passed in an earlier run`, and its `notes` name the earlier run, whose
receipt holds the review. `run_receipt.py prior_passes --run-dir <folder>` prints
what the new run takes from the earlier one.

### Terminal rule

- Success needs every Stage Passed or Skipped.
- A Failed Stage ends the run Blocked, or Exhausted when a fix-cycle limit
  caused it, or Approval required when a person must decide, or No progress
  when a fix round of that Stage ended with no fix commit.
- Not reached appears only beside a terminal state other than Success, so
  never in an unfrozen receipt.
- Success also needs an empty `errors` list and no check that did not pass.
  A check is a Finding with source `checkpoint` and rule `lint`, `build`,
  `tests`, `acceptance` or `test-cases`; it must be Verified or Accepted
  risk. A run may end Success with an Unresolved Finding of any severity, and
  with a Finding with `disposition: needs_decision`.
- `limit_reached` is required beside Exhausted.
- A receipt has no `verdict`; one that carries the field is refused.

### The three facts

A frozen receipt does not say PASS or WARN. It states three facts, and the
engineer reads them: whether the gates passed on the candidate commit
(`gates`, with `candidate` and `gate_failures`), how many Findings wait for a
decision (`pending_decisions`), and which Tasks are incomplete (`incomplete_tasks`).

`terminal_state` says how the Stages ended. It maps to `gates` like this:

| `terminal_state` | `gates` | `gate_failures` |
|---|---|---|
| Success | `passed` when the plan on disk still has the receipt's `plan_sha` and every required check is met; `failed` otherwise | empty when passed; otherwise each required check that fell short, or the one entry `{"command": "plan", "reason": "absent"}` |
| Clean no-op, Blocked, Approval required, Exhausted, No progress | `failed` | empty: the checks were not judged |

A Success run with `gates: failed` is a valid receipt.

A parked task does not fail the gates, because its checks are not required:
it has no code, so they could not pass. A blocked task's checks are
required, as they always were, so a run with a task that failed has
`gates: failed`. Both kinds are listed in `incomplete_tasks`.

### Parked tasks

A step-script run sets a task aside when its Implementer asks a question the
PRD, the spec and the plan do not answer. Three things in the receipt
record it:

- The task record has `status: parked`. A task that asked carries
  `question` and `looked`; a task that depends on one carries `waits_on`,
  the ids of the asking tasks. It has no `commit`.
- `incomplete_tasks` lists its id, with the ids of any `blocked` task.
- `required_checks` holds none of its checks, and the gates are judged
  without them.

A parked task is answered by a fix when its `finding`, or the finding that
one is a duplicate of, is `Verified` with the judged outcome `fix
candidate`. A follow-on run then starts with no edit to the PRD or the
plan.

`follows` is set on the receipt of a run that was started to build another
run's parked tasks, and holds that run's id. The first run's receipt is
frozen and is not changed.

`outside_commits` is set on the receipt of a run that `restart` started,
when commits were made on the branch between the stopped run first saying
`blocked` and the restart. A run commits nothing in that time, so each one
was made by the session or the engineer, with no Implementer's write scope and
no Fixer's proof. The new run's reviews read them, because the new run
keeps the stopped run's base commit, and the list of findings names each
one. A commit made while a run is stopped that the run then goes on from
without a restart is not recorded.

**Required checks.** The list is computed by `verify.required_checks` from
the plan folder and the launch commands, never from the evidence: one
`acceptance` check for each Acceptance bullet of each task, one `test-cases`
check for each Test Case a task owns, and one each for the `lint`, `build`
and `test` commands that are set. The same command in two tasks is two
required checks. Every bullet is a command and its expected exit code:
`validate_plan.py` refuses a plan with a bullet of any other form.

**Gates rule.** A required check is met by a record with the same kind,
command, task id and expected exit code and status `passed`, in an evidence
entry whose commit is the candidate and that is not `dirty`. When the
candidate has several records of one check, the last one decides. A
`comments-only` proof carries no pass forward. Each unmet check is listed
with its reason:

| Reason | Meaning |
|---|---|
| `failed` | the deciding record failed |
| `not_run` | the deciding record did not run |
| `earlier_commit` | no record at the candidate, and a `passed` record in an entry for another commit or in a dirty entry |
| `absent` | no record at the candidate and no `passed` record anywhere |

When the freeze names no plan, the plan does not parse, the receipt has no
`plan_sha`, or the plan's hash is no longer the receipt's `plan_sha`, the
run's obligations are unknown: gates are `failed` with the one failure
`{"command": "plan", "reason": "absent"}`.

One function, `verify.judge_gates`, makes the judgement. The writer calls it
at the freeze, and `validate_receipt.py` calls it again on the stored
`required_checks` and `evidence` and refuses a receipt whose `candidate`,
`gates` or `gate_failures` differ from the result. The validator stays
offline: it does not read the plan, so it cannot tell whether
`required_checks` is the plan's true list.

**Auto-resolved without a decision.** Two kinds of Finding are auto-resolved. The
first is a check in state Verified, on a run whose gates passed: the
candidate's own evidence proves that repair. The second is a Finding that
carries `judged` and is dismissed, a duplicate, deferred, or in state
Verified: the judging of a step-script run disposed of it, and a fix it
made was proved by the script (repo `CLAUDE.md`, Closed decision "The run
acts on its judged faults"). Every other Finding needs the engineer's
decision, including one in Accepted risk, a judged one marked
`needs_decision`, and one without `judged` that a reviewer reports
Verified or the Triage Judge marked dismissed or duplicate. `pending_decisions` is
the count of Findings that are not auto-resolved.

### Accepted

A frozen receipt is evidence, not approval. The engineer's decisions and
signature are in `decisions.json`, beside the receipt (see `decisions.md`).
`validate_receipt.py --run-dir <folder>`, after its format check, prints
one more line:

- `ACCEPTED` when the rule below holds;
- `NOT ACCEPTED: <reasons>` when it does not, and the command exits 1;
- `NOT ACCEPTED: the receipt does not validate` when the format check
  found an error. A receipt with a format error is never `ACCEPTED`;
- `NOT ACCEPTED: no decisions file` when the run folder has none. The exit
  code is then the format check's: a run nobody has signed is not an error.

A run with no findings is still `NOT ACCEPTED` until it is signed.
Keep raw command output in local run storage. Receipts and repair rounds
record the command and its result. A blocked Task points to the local step
that holds the diagnostic output.

Every decision needs an author and a reason. Each signature needs a
signer, a UTC timestamp, full candidate and target commit IDs, and the
target branch. Each command result must agree with its actual and expected
exit codes, including in repair rounds.

New v5 receipts include `graph_required: true` at freeze. Keep
`context_graph.jsonld` and `shacl_report.json` in the run folder.
Approval validates the graph again with pySHACL. The local SQLite index
can be rebuilt. Historical receipts without the marker remain readable.

A run is `ACCEPTED` only when all of these hold:

- the receipt's `terminal_state` is `Success`;
- the decisions file is of this receipt: its `run_id`, and round 1's
  candidate, target, target revision and evidence digest, are the
  receipt's;
- every later round names the round before it as `previous`, its evidence
  file has the digest the round records, and `verify.judge_gates` on that
  file and the receipt's `required_checks` gives the candidate and the
  `gates` the round records;
- for the latest round: its gates passed (the receipt's `gates` for round
  1); no id is open; a round after the first has `reviewed`; and it has a
  signature whose candidate, target and target revision are the round's
  and whose `incomplete_tasks` equals the receipt's.

This check is offline: it reads the run folder and nothing else. `--git`,
which needs `--run-dir`, adds checks against the repository that holds the
run folder:

- each round's candidate descends from the candidate of the round before;
- the latest candidate is an ancestor of `HEAD`;
- no later commit changes a path outside the run folder and `docs/issues/`,
  including changes introduced by a merge relative to its first parent;
- the target branch still has the signed revision.

Each of these that fails is a reason that says the signature is void.

### Vendors

The Python runner starts no vendor tools. For code changes, it records
Adversarial review as Skipped with reason `not supported` when the
repository requests it and `repo setting` when disabled. For other
changes the reason is `not applicable`.

The validator also reads historical vendor records. It checks that
`adversarial_review: on` has a nonempty `allowed_vendors` list, that
every recorded vendor appears on it and that a Passed review names
at least one vendor.

## Settings

`settings` holds the repo settings read at the start of the run:

| Field | Required | Type and values |
|---|---|---|
| `adversarial_review` | yes | `on` or `off`; a run launched without it gets `off` |
| `allowed_vendors` | when `adversarial_review` is `on` | non-empty list of vendor names, such as `openai` or `google`: the vendors the Adversarial review may send code to |
| `task_runner` | no | `steps`: the step script (`run.py`) made the run. That is the default, the run a repo gets when it does not set `task_runner`. A Workflow run, which a repo asks for with `task_runner: workflow`, writes no such field |
| `accepted_risks` | no | list of accepted risks |
| `models` | no | the models the run asked for: `task` maps each lane to a model alias, `review` maps each review role to one, `relay` lists the aliases the relay clerks run on, and `session` is the model id of the session that launched the run, present only when the launch gave it. A receipt written before the field existed has none. The aliases are what the run script passed; the receipt does not say which model version an alias meant on the day |

## Measurements

`measurements.json` sits beside a frozen receipt and holds what the run
cost: the tokens and the time of every agent call, the time of every
check, and the rows of the baseline table a later phase is compared
with. `measure.py --run-dir <run folder> --workflow <record>` writes it
after the freeze, from the receipt and the host's own records of the
run. It changes no other file, and it starts no agent and runs no check.

The receipt checker does not read `measurements.json`. `ACCEPTED` does
not depend on it, and a run folder without it is whole.

Every number the file sums is a measure:

```json
{"value": 18000, "counted": 3, "missing": 1}
```

`counted` is the number of parts the value was summed from and `missing`
the number that could not be read. A token value is an object of
`input`, `output`, `cache_read` and `cache_creation`. A sum over agents
takes an agent whole or not at all: an agent whose tokens are partly
missing is a missing part of the sum.

`"unavailable"` stands where a number could not be read: as a measure's
`value` when none of its parts could be read, and in place of a single
reading, beside a field that gives the reason. It never means 0, and no
unknown number is written as 0. A check record that ran with no
`duration_ms` is a missing part, so a receipt written before phase 2 of
the pipeline fix has every check duration `"unavailable"`. Without a
`--workflow` record every agent field is `"unavailable"`.

| Field | What it holds |
|---|---|
| `start_to_freeze_seconds` | the receipt's `frozen_at` less `started_at` |
| `agents`, `by_kind`, `totals` | each agent call, the calls by kind (the label up to its first colon), and the run's totals with the relay and verify calls counted apart |
| `host_agent_count`, `agents_read`, `agents_complete` | the number of agents the host says it started, the number of entries read, and whether the two are equal |
| `session_window` | the tokens of the host session's own messages while the Workflow ran. It can include talk that is not about the run, and it is in no total |
| `verify` | the number of evidence entries, and the time inside `verify.py`, summed from each entry's own `duration_ms` |
| `checks`, `evidence`, `checkpoints` | the check records, those that ran and their time; the same per evidence entry; and the number of records of each Checkpoint round |
| `commands` | for each kind and command, how often `verify.py` ran it, how often it failed and for how long, longest first |
| `no_command_checks` | the `test-cases` and `comments-only` records, which run no command |
| `findings` | `shown`, every Finding in the receipt; `auto_resolved`; `to_decide`, the receipt's `pending_decisions`; and `list_opened_at`, read from `decisions.json` |
| `gates`, `terminal_state` | copied from the receipt |

Suite launches are not in the file. `commands` counts runs of a command
by `verify.py`: one command can start several test suites and stop at
the first that fails, and an Implementer starts suites that no evidence
records. A count of suite launches comes from a log the run itself
keeps of each package script that starts.

## Normalization

File paths are repo-relative with forward slashes. Stage names, results,
states and reasons are matched exactly as written above. Timestamps are
ISO 8601 UTC timestamps, with the offset written `Z` or `+00:00`.

## Fixture expectations

A Fixture folder holds `expected-fingerprints.json`, shaped:

```json
{"fingerprints": [{"file": "...", "source": "...", "rule": "...", "target": "..."}]}
```

A receipt passes a Fixture check only when it is frozen and every declared
fingerprint is carried by some Finding in the receipt.
