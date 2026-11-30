---
id: 20261130-0001
plan: ingest-code-typescript-m2
task: "3"
date: 2026-11-30
files:
  - src/code/query.rs
  - src/code/model.rs
  - scripts/verify-stateless-navigation.py
tags: [response-envelope, language, api-contract]
supersedes: null
superseded_by: null
---

# Keep the shared envelope lists flat and tag each entry with its Language

## Context

Milestone 2 of TypeScript support (`docs/plans/ingest-code-typescript-m2.md`)
makes the indexer language-keyed and raises the Response Envelope to version
2. Four envelope lists are not per-language: `projects`, `diagnostics`,
`unresolved_relationships` and `semantic_declarations`. In a mixed C# and
TypeScript repository a caller needs to know which Language each entry came
from. The AERS listed this as an Open Decision, and Gary Davidson closed it on
2026-11-30.

## Decision

Keep `projects`, `diagnostics`, `unresolved_relationships` and
`semantic_declarations` as flat top-level lists, and give every entry a
`language` field holding its Language (`csharp` or `typescript`). Add the
field in the Response Envelope only, and do not change the stored or
helper-facing shapes of `ProjectAnalysis`, `Diagnostic`, `Relationship`,
`SemanticDeclaration` or `SemanticAnalysis`.

## Reasoning

The AERS Open Decisions table records the closed answer: "The lists stay flat
at the top level and every entry carries a `language` field, added in the
Response Envelope only. Stored records and the Helper Protocol structures do
not change." The plan's Frozen records decision keeps the Helper Protocol at
version 1 and keeps the stored and helper-facing shapes of those five records
unchanged. The PRD gives the reason for versioning the two contracts
separately: "Per-language status changes CLI output but must not change the
helper contract." A field added on the envelope side only meets both rules.

The options considered were a `language` field on each entry of the flat
lists, moving the lists under `capabilities.languages`, and adding nothing so
that callers derive the Language from the path.

## Rejected alternatives

- Move the lists under `capabilities.languages`: not chosen. The 2026-11-30
  decision keeps the lists flat at the top level, and the sources give no
  further reason.
- Add nothing and derive the Language from the path: not chosen. The
  2026-11-30 decision gives every entry an explicit `language` field, and the
  sources give no further reason.

## Consequences

- Callers read the Language of an entry from the entry itself, in any
  repository.
- Callers of Response Envelope version 1 must handle the new field, as part of
  the version 2 change.
- The envelope needs its own wrapper types for these entries, because the
  stored and helper-facing structures stay as they are. The plan states that
  a file-level entry takes the Language of its path and an entry from a helper
  run takes the Language that run analysed.
- The Helper Protocol and the stored Code Index records do not change for this
  field.

## Revisit if

- The Helper Protocol moves past version 1, so the helper-facing structures
  may change.
- A further Language is added and callers need the lists grouped by Language
  rather than tagged.
