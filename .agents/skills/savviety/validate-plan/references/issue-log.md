# Issue Log

The Issue Log keeps what pipeline runs found from one run to the next. A
Run Receipt (see `run-receipt.md`) belongs to one run; the log belongs to
the repo. `scripts/issue_log.py` is its only writer.

## Layout

```
docs/issues/
  I-<10 hex>.json   one file per Issue
  INDEX.md          generated; do not edit
```

A person may edit an Issue file. `INDEX.md` is rewritten on every sync.

## Issue id

The id is `I-` followed by the first 10 hex digits of the SHA-256 of
`<file>\n<rule>\n<target>`, taken from the Finding's fingerprint. These are
the three values the run script's `faultKey` joins on. The source is left
out, so two reviewers that report the same fault share one Issue.

## Issue fields

| Field | Type and values |
|---|---|
| `id` | the Issue id |
| `fingerprint` | the fingerprint of the Finding that first reported it: `file`, `source`, `rule`, `target` |
| `level` | `critical`, `high`, `medium` or `low` |
| `level_set_by` | `run`, or `person` when a person edited `level`; the script never overwrites a `person` level |
| `state` | `Open`, `Needs decision`, `Deferred`, `Fixed`, `Accepted` or `Dismissed` |
| `summary`, `evidence` | text from the latest Finding that reported it |
| `consequence` | the Triage Judge's sentence on what goes wrong, or `null` |
| `fix` | the suggested fix, or `null` |
| `first_seen` | the run id of the first run that saw it |
| `sightings` | the run ids that saw it, in sync order, each once |
| `fixed_by` | the commit of the fix that closed it, or `null` |
| `duplicate_of` | an Issue id a person marked it a duplicate of, or `null`; the script keeps a value a person sets |
| `notes` | list of text the script appends, such as when the Issue came back |

The receipt severities give the Level: `critical` is Critical, `high` is
High, `medium` is Medium and `low` is Low.

## From a Finding to an Issue

A Finding of source `checkpoint` and rule `lint`, `build`, `tests`,
`acceptance` or `test-cases` is a check and is never written to the log. Every other
Finding is levelled.

| Finding | Issue state |
|---|---|
| `disposition: dismissed` | Dismissed |
| `disposition: needs_decision` | Needs decision |
| `disposition: deferred` | Deferred |
| `disposition: duplicate` | no Issue of its own; adds a sighting to the Issue of the Finding `duplicate_of` leads to |
| state `Verified` | Fixed |
| state `Accepted risk` | Accepted |
| any other state | Open |

`disposition`, `consequence`, `fix` and `duplicate_of` are optional. A receipt
without them maps by state alone. `fixed_by` is read from the last history
cause of the form `fix committed <sha>`.

When several Findings of one run share an Issue, the Issue takes the most
open of their states, in the order Open, Needs decision, Fixed, Accepted,
Dismissed, and the text of the one with the highest severity.

## Update rules

`issue_log.py sync` applies one frozen receipt. It refuses an unfrozen one
and a `duplicate_of` that does not lead to a levelled Finding of the same
receipt, and exits 1.

- **New Issue.** Written with the run as `first_seen` and its only sighting.
- **Same run again.** An Issue whose `sightings` already holds the run is
  left alone, so a second sync of a run changes nothing.
- **Accepted or Dismissed.** A sighting adds the run to `sightings` and
  changes nothing else.
- **Deferred.** A sighting sets the state the later run gives it, as for
  an Open Issue: a run that grades it higher or fixes it replaces the
  deferral.
- **Fixed, came back.** A sighting adds a note that it came back and sets
  the state the run gives it: Open, unless that same run fixed it again,
  when it stays Fixed with the new `fixed_by`. `INDEX.md` shows how many
  times an Issue came back.
- **Open or Needs decision.** A sighting takes the run's state, level and
  text.
- **Edited level.** An Issue with `level_set_by: person` keeps its `level`.

Files are written atomically and only when their text changes. A receipt
with no levelled Finding and no existing log creates nothing, so the run
makes no log commit. `sync` prints the paths it wrote as a JSON list.

## INDEX.md

Issues are grouped by Level, Critical first, then by state in the order
above, then by id. Each is one line: the consequence first (or the summary
when there is none), then the id, the state and the file.

## Listing

`issue_log.py list [--issues-dir docs/issues] [--level <level>] [--state <state>] [--run <run id>]`
prints the Issues as a JSON list, highest Level first. `--level` selects
that Level and every Level above it, and `--run` selects the Issues that
run sighted. A missing issues folder prints `[]`.

Every Issue file is checked as it is read. `sync`, `list` and
`run_report.py` exit 1 with a message that names the file when it is not
valid JSON, when its `level` is not one of `critical`, `high`, `medium` or
`low` in lower case, when its `state` is not one of the five states, or
when it has no `sightings` list.
