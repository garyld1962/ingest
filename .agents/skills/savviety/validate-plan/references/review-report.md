# Review Report

A Review Report is the JSON record of one round of one review Stage in a
pipeline run: what the reviewer inspected, what it did not verify, what it
considered and rejected, and which Findings it raised. Every round is kept.
`scripts/validate_review_report.py` checks a report against this format.

A run keeps its reports in `docs/runs/<run_id>/reports/<stage-slug>-r<round>.json`.
The Run Receipt (`run-receipt.md`) holds the Findings a report cites, and
`scripts/validate_receipt.py --run-dir <folder>` checks every report the
receipt cites.

## Fields

| Field | Required | Type and values |
|---|---|---|
| `schema_version` | yes | `5`. Historical reports without this field inherit v4 from their receipt. |
| `id` | yes | `<run_id>/<stage-slug>/r<round>` |
| `stage` | yes | one of the ten Stage names in `run-receipt.md` |
| `round` | yes | positive integer; round 1 is the first review, each re-check is the next round |
| `outcome` | yes | Block, Needs changes, Approve; derived from the cited Findings |
| `inspected` | yes | list of surfaces inspected |
| `not_verified` | yes | list of surfaces not inspected; may be empty |
| `considered_rejected` | yes | list of points considered and rejected; may be empty |
| `findings` | yes | list of Finding ids (`F-<n>`) held in the Run Receipt; may be empty |
| `components` | no | list of Component names the review was given |
| `absence_claims` | no | list of objects with `surface` and `claim` |
| `dropped_absence_claims` | no | list of objects with `surface` and `claim`: claims the reviewer made about a surface it also listed in `not_verified`. The run script leaves such a claim out of `absence_claims` and keeps it here, so the report still shows what was asserted without being inspected. Each `surface` must be in `not_verified` |

The stage slug is the Stage name in lower case with spaces replaced by
hyphens: `Domain review` becomes `domain-review`.

A surface is a file path, repo-relative with forward slashes, or another
named thing the reviewer looked at.

A Finding's `rule` is an id from the fixed rule list of its Domain or
Stage, and its `target` on a code file is a name from the file's symbol
list when the fault is in a listed symbol. `run-receipt.md` gives the
order the run script resolves a target in and the note it records for an
unlisted value.

## Outcome rule

A missing or invalid required report after retry puts the reviewer in
`incomplete_reviewers` and forces the outcome to `Block`. Keep Findings
from the reviewers who finished. List explicitly skipped optional reviews
in `skipped_optional_reviewers`.

For complete reviews, use the highest severity among the cited Findings.

- any critical Finding gives Block;
- else any high Finding gives Needs changes;
- else Approve.

A Finding counts at the severity it had when the report cited it: a severity
a later report raised (the Finding's `raised` list in the receipt) does not
change an earlier report's outcome.

## Absence claims

An absence claim says something is not present on a surface, such as "no
shell call takes user input" in `scripts/check.py`. A report must not make an
absence claim about a surface it lists in `not_verified`, and must not add
Findings to reach a count.

## Checks

`validate_review_report.py <report>` rejects a report that:

- lacks `id`, `stage`, `round`, `outcome`, `inspected`, `not_verified`,
  `considered_rejected` or `findings`;
- has an outcome outside the three values;
- has an `id` that does not match its `stage` and `round`;
- makes an absence claim about a surface in `not_verified`;
- carries `grades`.

With `--receipt <file>` it also rejects a report whose `id` does not start
with the receipt's `run_id`, whose outcome differs from the one the outcome
rule derives from the cited Findings' severities, or that cites a Finding id
the receipt does not hold.
