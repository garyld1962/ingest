# Decisions file

A frozen Run Receipt (see `run-receipt.md`) says how many Findings wait for
the engineer's decision. The decisions file holds those decisions. It is
`decisions.json` in the run folder, beside `receipt.json`, and
`scripts/dispose.py` is its only writer. The receipt is the run's evidence
and is never changed; a decision is the engineer's, so it is kept apart.

`dispose.py` starts no model and no agent; it runs only `git` and
`verify.py`. It writes decisions for frozen v5 receipts. For v4 runs, `list` and
validation read the original records without writing. The CLI accepts
`--decision accept` as an alias and stores `waive` in v5. Once the file exists, it also refuses a receipt whose `run_id`
or bytes differ from the ones the file was opened against.

Every command holds an exclusive lock on the run from before it reads the
file until after it has written it, so two commands cannot lose each
other's change. The lock is on `receipt.json`, opened for reading; no lock
file is left in the run folder.

The receipt's `plan` path and the plan's `source_prd` are relative to the
repo root. Every command finds that root with `git rev-parse
--show-toplevel` run in the run folder, and uses the working directory
when git gives none, so a command may be run from any folder of the
checkout.

## Fields

```json
{
  "v": 5,
  "schema_version": 5,
  "run_id": "sample-plan--20261204T100000Z",
  "opened_at": "2026-12-04T11:05:00Z",
  "rounds": [
    {
      "round": 1,
      "candidate": "<40-character commit id>",
      "target": "main",
      "target_revision": "<40-character commit id>",
      "evidence_digest": "sha256:<64 hex digits>",
      "previous": null,
      "decisions": [
        {"ids": ["F-3", "F-9"], "decision": "waive", "reason": "known and harmless",
         "by": "Lead Engineer", "at": "2026-12-04T11:20:00Z"}
      ]
    }
  ]
}
```

| Field | Type and values |
|---|---|
| `v`, `schema_version` | `5` |
| `run_id` | the receipt's `run_id` |
| `opened_at` | ISO 8601 UTC timestamp of the first `list` or `decide`: when the engineer first saw the list |
| `rounds` | list of rounds, oldest first; never empty. The last one is the current round, and every command writes to it |

A round:

| Field | Type and values |
|---|---|
| `round` | positive integer; the first round is 1 |
| `candidate` | the commit the round's checks ran on. Round 1 takes the receipt's `candidate`, or `null` when the run recorded no evidence |
| `target`, `target_revision` | the branch the work merges into and its commit. Round 1 takes the receipt's `target.branch` and `target.revision`, or `null` when the receipt has no `target` |
| `evidence_digest` | `sha256:` and the SHA-256 of the bytes of the round's evidence. For round 1 that is `receipt.json` |
| `previous` | the number of the round before, or `null` for round 1 |
| `decisions` | appended list of decisions; may be empty |
| `signature` | absent until the round is signed: object with `by`, `at`, `candidate`, `target`, `target_revision` and `incomplete_tasks` (see Signature) |

A round after the first also has:

| Field | Type and values |
|---|---|
| `evidence_file` | the path of the round's evidence, relative to the run folder: `rounds/<n>-evidence.json`, as `verify.py --save` wrote it. `evidence_digest` is of this file |
| `carried` | list of the ids that were open when the round began |
| `review_again` | list of the files changed between the previous candidate and this one, without the run folder and `docs/issues/` |
| `gates`, `gate_failures` | `passed` or `failed`, and the required checks that fell short, judged when the round was made (see Rounds) |
| `reviewed` | absent until the engineer records the second review: object with `by` and `at` |
| `added` | appended list of findings the second review raised: objects with `id` (`R<round>-<n>`), `file`, `severity`, `summary`, `by` and `at` |
| `rechecks` | appended list of re-checks: objects with `id`, `result` (`fixed` or `still_present`), `evidence`, `by` and `at` |

A decision:

| Field | Type and values |
|---|---|
| `ids` | list of Finding ids the decision covers; never empty, each id once |
| `decision` | `waive`, `fix` or `dismiss` |
| `reason` | text; never empty |
| `by` | the name of the engineer who decided; never empty. It is not proof of identity |
| `at` | ISO 8601 UTC timestamp |

The file is written atomically, through a temporary file and a rename.

## The three decisions

| Decision | Meaning |
|---|---|
| `waive` | the engineer takes the Finding as it is |
| `fix` | the engineer asks for a repair |
| `dismiss` | the engineer says it is not a fault |

One decision may name several ids, and every id is kept. A later decision
on an id replaces the earlier one for that id only. Both stay in the file:
the decision that stands for an id is the last one in the file that names
it.

`dispose.py decide --run-dir <dir> --ids F-3,F-9 --decision
waive|fix|dismiss --reason <text> --by <name>` appends one decision. It
refuses, and writes nothing, when an id is not in the receipt, when an id
is of an auto-resolved Finding that no judge auto-resolved (see "Overruling a judge"),
and when the reason or the name is empty.

## Which Findings need a decision

Every Finding of the receipt that is not auto-resolved, and every finding a
round added. A Finding is auto-resolved
when it is a check (source `checkpoint` and rule `lint`, `build`,
`tests`, `acceptance` or `test-cases`), its state is Verified and the
receipt's `gates` is `passed`: the candidate's own evidence proves that
repair. It is also auto-resolved when it carries `judged` and is dismissed, a
duplicate, deferred or Verified: a step-script run's judging disposed of
it (`run-receipt.md`, "Auto-resolved without a decision"). A reviewer's Finding
in state Verified without `judged` is not auto-resolved, because
nothing says which commit it was verified on. The number that need a
decision in round 1 equals the receipt's `pending_decisions` plus the number
overruled. Auto-resolved is judged
with the receipt's `gates` in every round: a later round's gates do not
settle a Finding the receipt left for a decision.

### Overruling a judge

An auto-resolved Finding that carries `judged` needs no decision but takes one:
the engineer may overrule the judging that dismissed it, called it a
duplicate, deferred it or fixed it with a proof. Any of the three
decisions is taken. From its first decision the Finding is an overruled
one, and everything that reads the decisions treats it as a Finding that
needs a decision: the list, the open ids, a round's `carried`, `sign`,
`ACCEPTED` and the Run Report. With `fix` it is open until a later round
re-checks it as `fixed`, as any requested fix is. A later decision
replaces the earlier one, and the Finding does not go back to auto-resolved.

The receipt is not written, so its `pending_decisions` still says what the run
left for the engineer. A round is signed without a decision on a
judge-auto-resolved Finding the engineer did not overrule.

A check that is auto-resolved only because it is Verified and the gates passed
takes no decision: a command's exit code proves it, and no judge's
verdict stands behind it to overrule.

## Open ids

An id is open when:

- it needs a decision and has none; or
- its latest decision is `fix` and no round after that decision holds a
  re-check of it with the result `fixed`; or
- its latest re-check is `still_present` and no decision came after it.

A round cannot be signed, and a run is not accepted, while an id is open.

## Rounds

Round 1 is the run itself: its candidate, target and evidence are the
receipt's. A fix the engineer asked for is made on a later commit, and
`dispose.py round --run-dir <dir>` starts the next round on `HEAD`. A later
round keeps the first round's obligations: it is judged against the
receipt's stored `required_checks` and the same plan.

`round` refuses, and writes nothing, when:

- the receipt's `terminal_state` is not `Success`: a run that did not
  finish its Stages is run again, not repaired;
- the plan at the receipt's `plan` path no longer has the receipt's
  `plan_sha`;
- `HEAD` does not descend from the current round's candidate;
- `HEAD` is the current round's candidate and the target branch has not
  moved since that round began;
- files outside the run folder and `docs/issues/` have uncommitted
  changes. A file git does not track counts, unless git ignores it;
- `rounds/<n>-evidence.json` already exists.

It first reads the target branch's revision. It then runs `verify.py` for
every task of the plan with the launch's lint, build and test commands,
saves the result to `rounds/<n>-evidence.json` and judges it with
`verify.judge_gates` against the receipt's `required_checks`. When
`verify.py` cannot run the checks, the round is refused and no evidence
file is left. Earlier rounds and their evidence are never changed.

The checks of a task the receipt records `parked` are left out of every
round, as they were left out of the receipt's `required_checks`: the task
has no code. A task recorded `blocked` keeps its checks.

Uncommitted changes inside the run folder and `docs/issues/` neither stop
a round nor count against its evidence: `round` runs `verify.py` with
`--ignore-dirty` for both folders, so a decision recorded in a tracked
`decisions.json` does not make the evidence `dirty`.

The other commands of a round:

- `add --run-dir <dir> --file <path> --severity <s> --summary <text> --by
  <name>` adds a finding the second review raised. Round 1 refuses it.
- `reviewed --run-dir <dir> --by <name>` records that the `review_again`
  files were reviewed again. Round 1 refuses it.
- `recheck --run-dir <dir> --id <id> --result fixed|still_present
  --evidence <text> --by <name>` records a re-check. It refuses an id
  whose latest decision is not `fix`, and a re-check in the round that
  requested the fix: a repair is checked on a new candidate.

## Signature

`dispose.py sign --run-dir <dir> --by <name> [--incomplete-tasks 3,4]` signs the
current round. For a run with no findings and no decisions file it creates
the file first. The signature records the name, the time, the round's
candidate, target and target revision, and the receipt's Incomplete Task IDs.
It is not proof of identity.

`sign` refuses when:

- an id is open;
- `--incomplete-tasks` does not name exactly the receipt's `incomplete_tasks` ids;
- a round after the first has no `reviewed`;
- the round's gates did not pass (the receipt's `gates` for round 1);
- a round's evidence no longer gives what the round records;
- the round has no target revision;
- the target branch's revision now differs from the round's: the target
  moved after the checks ran, and a new round is needed.

A signed round is never changed. `decide`, `add`, `reviewed`, `recheck`
and `sign` refuse it, and `round` is the only way on from it.

`validate_receipt.py --run-dir <dir>` reports whether the run is
`ACCEPTED`; `run-receipt.md` gives the rule.

## The list

`dispose.py list --run-dir <dir> [--format md|json]` prints the Findings
and creates the decisions file when it is absent. Markdown is the default
and is written to be pasted into a pull request.

The header states the three facts:

- `gates` and the `candidate`, with each `gate_failures` entry when the
  gates failed;
- the number of Findings shown, auto-resolved, decided and still to decide;
- the Incomplete Task IDs.

When the receipt records a task `parked` or `blocked`, a section "Incomplete
Tasks" follows the header, before the first group of Findings. It has
one line for each such task: the question its Implementer asked and where the
Implementer looked, the tasks it waits on, or how it failed. A question is
shown first because it waits on the engineer whatever is decided about the
Findings.

The line of a task that asked gains up to three sentences, each there
only when the task's task record has what it says:

- "A judge read it: <why>", with "(<spec_ref>)" when the judge named a
  place in the spec: the task has `judged`, the facts of the judge who read
  the Implementer's report during the run.
- "It is finding <id> of this run.": the task has `finding`, the Finding
  the run made of the report.
- "The run fixed it and proved the fix, so the follow-on run builds this
  task with no answer.": that Finding, or the one it is a duplicate of, is
  `Verified` with the judged outcome `fix candidate`. Such a task needs no
  edit to the PRD or the plan before `run.py follow-on`.

It then shows what the PRD acceptance reviewer lists as inspected: the
`inspected` list of the `reports/prd-acceptance-r<n>.json` with the highest
`n`, or "none recorded". The entries are the reviewer's own and are not
only criteria: a reviewer may number the criteria itself and add commands
and paths. They are printed on a line of their own. Beside their number is
the number of
checkboxes (`- [ ]` or `- [x]`) under the "Acceptance Criteria" heading of
the PRD the plan names in `source_prd`, or "not found" when the plan, the
PRD or the heading cannot be read. A checkbox inside a fenced code block
is an example and is not counted. The plan is read at the receipt's `plan`
path; that path and `source_prd` are relative to the repo root, so run the
script from there. The two numbers are shown as they are, for example
"PRD lists 36 criteria; the reviewer lists 44 inspected entries". Nothing is gated
on them: the PRD gives its criteria no ids, so no script can match one
list to the other.

### Grouping order

The Findings that need a decision are in three groups, in this order:

1. Findings with a non-empty `requirement_ids`.
2. Findings with a `failing_test`.
3. The rest.

A Finding that fits the first two groups is in the first. Inside a group
the order is by severity (`critical`, `high`, `medium`, `low`), then by
the number in the id. A finding a round added is in the third group, and
inside a severity it comes after the receipt's `F-<n>` Findings, by round
and then by number. Auto-resolved Findings come last, under their own heading.

The header also gives the current round and whether it is signed, the open
ids, and for a round after the first the fixes a re-check confirmed and
the files to review again. The gates, candidate and gate failures shown
are the current round's.

Each Finding shows its id, severity, file, rule, summary and evidence, its
`requirement_ids`, `quote` and `failing_test` when present, and the
decision that stands for it when it has one.

### Suggestions

A mark a model left on a Finding is shown as a suggestion. It decides
nothing: the Finding still needs the engineer's decision.

| The receipt holds | The list shows |
|---|---|
| `disposition: dismissed` | "Suggested dismissal: <reason>" |
| `disposition: duplicate` | "Suggested duplicate of <id>: <reason>" |
| state Accepted risk | "Accepted in advance: <cause>" |
| a reviewer's Finding in state Verified | "Reported fixed: <cause>" |

`<cause>` is the cause of the Finding's last history entry. `<reason>` is
the Finding's `disposition_reason`, or that cause when the receipt holds no
reason. A Verified check on a run whose gates failed needs a decision and
has no suggestion: the verifier script marked it, not a model.

### What the judges decided

A Finding that carries `judged` shows no suggestion, auto-resolved or not: a
judge's verdict, and for a fix the script's own proof, stand behind its
mark, and it is not one model's word. It shows what the judging decided
instead, in the auto-resolved list and, once overruled, in its group beside the
decision that overrules it:

| The receipt holds `judged` and | The list shows |
|---|---|
| `disposition: dismissed` | "Judged dismissed: <reason>" |
| `disposition: duplicate` | "Judged duplicate of <id>: <reason>" |
| `disposition: deferred` | "Judged deferred: <reason>" |
| state Verified | "Judged fixed: <cause>" |
| `disposition: needs_decision` | "Judged to need a decision: <reason>" |
| none of these | "Judged <outcome>: <reason>" |

`<reason>` is the Finding's `disposition_reason`, or the `reason` of its
`judged` when the receipt holds none. `<cause>` is the cause of the last
history entry, which names the fix commit and the proof.

### JSON

`--format json` prints the same content as one object:

| Field | Type and values |
|---|---|
| `facts` | object with `run_id`, `terminal_state`, `gates`, `candidate` and `gate_failures` (the current round's), `pending_decisions`, `incomplete_tasks`, `incomplete_task_details` (one object for each task the receipt records `parked` or `blocked`, in record order: `task` and `status`, with `question` and `looked`, or `waits_on`, or `failure`; a task that asked also has `kept_ref`, the ref `run.py` pointed at what the branch held before it parked the task, which exists only in the clone that ran the run; it has `report_kind` (`question` or `fault`), `judged` (the facts of the judge who read the Implementer's report) and `finding` (the id of the Finding made of the report), each only when its task record has it, and `answered_by` with the value `fix` only when the run fixed that Finding, or the one it is a duplicate of, with a proof), `follows` (only for a run that built another run's parked tasks: that run's id, which the Markdown list names in a line "Follows"), `checked_criteria` (the reviewer's list of inspected entries, or `null` when none is recorded) and `prd_criteria_count` (the PRD's count, or `null` when not found) |
| `groups` | list of the three groups in order, each with `name` (`requirements`, `failing_test` or `other`), `title` and `findings` |
| `auto_resolved` | list of the auto-resolved Findings |
| `counts` | object of integers: `shown`, `auto_resolved`, `to_decide`, `decided`, `waived`, `fix_requested`, `dismissed`, `overruled`, `suggested_duplicates`, `suggested_dismissals`, `reported_fixed` |

A Finding in `groups` or `auto_resolved` has `id`, `severity`, `file`, `rule`,
`summary` and `evidence`; `requirement_ids`, `quote` and `failing_test`
when the receipt holds them; `suggestion`, an object with `kind`
(`dismissal`, `duplicate`, `accepted_in_advance` or `reported_fixed`) and
`text`, when it has one; `judged`, when the receipt's Finding carries
`judged`, an object with `as` (`dismissed`, `duplicate`, `deferred`,
`needs_decision` or `fixed`; absent when the run left no such mark),
`outcome` (the judge's own word), `reason`, and `duplicate_of` for a
duplicate; and `decision`, an object with `decision`,
`reason`, `by` and `at`, when it has one. A Finding that needs a decision
also has `open` (true or false); `recheck`, the latest re-check since its
decision, with `result`, `evidence`, `by` and `at`; `carried: true` when it
was open as the current round began; and, for an added finding, `added`
with `round`, `by` and `at`. An added finding's `rule` and `evidence` are
`null`.

The object also has `round` (the current round's number), `rounds` (each
round's fields without its decisions, re-checks and added findings, and
with the receipt's `gates` and `gate_failures` filled in for round 1),
`opened_at`, and `signed_at` (the time of the current round's signature,
or `null`).

`shown` is every Finding of the receipt, and equals `auto_resolved` plus
`decided` plus `to_decide`. `waived`, `fix_requested` and `dismissed`
count the decided Findings by the decision that stands. The three
suggestion counts cover the Findings that need a decision, decided or not,
and never one that carries `judged`. `overruled` is the number of
judge-auto-resolved Findings that hold a decision; they count in `decided` and
no longer in `auto_resolved`.
`counts` has two more: `fixed`, the ids whose latest decision is `fix` and
that a later round re-checked as `fixed` (they still count in
`fix_requested`), and `open`, the number of open ids.
