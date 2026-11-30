---
id: 20261130-0004
plan: ingest-code-typescript-m2
task: "review-fix F-29"
date: 2026-11-30
files:
  - src/code/query.rs
  - src/code/syntax_ts.rs
tags: [relationships, logical-identity, typescript]
supersedes: null
superseded_by: null
---

# Widen a TypeScript Symbol by logical id only inside its own Source File

## Context

Milestone 2 of TypeScript support (`docs/plans/ingest-code-typescript-m2.md`)
adds TypeScript Symbols to the Snapshot. `Snapshot::related` in
`src/code/query.rs` answers `references`, `callers`, `callees` and
`implementations` queries. Before it looks up edges, it widens the selected
Symbols to every Symbol with the same logical id, so a query on one part of a
C# partial type finds edges recorded against another part.

The plan's Tasks 8 and 9 move `related` to per-Language analyses and say
nothing about how it widens a selection. No task and no Closed Decision covers
the widening for TypeScript.

The PRD's FR-4 gives TypeScript overload signatures and their implementation
one logical identity, and the PRD's identity table defines that identity as
SHA-256 of `typescript`, the kind, and the scope and name with generic arity.
The identity has no path. Two modules that each declare a top-level `helper`
therefore share a logical id.

An adversarial review of this milestone found the result (commit `e19bffd`,
reported under the fingerprint F-1): a `callees` query by one module's exact
Symbol id widened to the other module's `helper` and returned that module's
edges as well. The fix limited the widening for TypeScript. A plan-alignment
review then raised finding F-29, because the plan does not ask for that
change. This record is the disposition of F-29: the behaviour stays, and it is
recorded here because the plan file is fixed for this run.

## Decision

Widen a TypeScript Symbol by logical id only to Symbols in the same Source
File. Keep the C# widening as it was: every Symbol with the same logical id,
in any Source File. Leave the TypeScript logical identity formula unchanged.

## Reasoning

Without the limit, a relationship query by exact Symbol id returns edges that
belong to an unrelated declaration in another module. The Milestone 2
TypeScript Symbols make that reachable for the first time, so the defect
ships with this milestone unless the widening is limited here.

Each TypeScript module has its own top-level scope, so the same scope and name
in two files are two declarations. Overload signatures and their
implementation sit in one Source File, so widening inside the file still
groups them as FR-4 requires.

C# partial declarations legitimately span Source Files, so the C# widening
must keep crossing files.

## Rejected alternatives

- Remove the limit and move it to a follow-up change, as F-29 also allows:
  not chosen. It restores the cross-module edges the adversarial review
  reported, in the same milestone that introduces the Symbols that trigger
  them.
- Add the Source File path to the TypeScript logical identity: not chosen.
  The PRD identity table defines the identity without a path, and the plan's
  syntax tests pin the formula.
- Limit the widening to one Source File for both Languages: not chosen. A C#
  partial type has parts in several Source Files, and a query on one part
  must find edges recorded against another.

## Consequences

- A relationship query by a TypeScript Symbol id returns edges for that
  Symbol and the Symbols that share its logical id in the same Source File.
  `ts_callees_by_symbol_id_stay_in_their_own_module` in `tests/code_cli.rs`
  covers this.
- `Snapshot::related` branches on Language. A third Language needs its own
  choice between the two rules.
- A query whose selector is a logical id still selects every Symbol with that
  logical id, in every Source File, because the selector match is not
  limited. Only the widening step is.
- Two TypeScript declarations in different Source Files that should be read
  as one, such as an interface merged across files through a global or module
  augmentation, are not widened into each other by logical id.

## Revisit if

- The TypeScript logical identity gains a path or module component.
- Semantic Analysis for TypeScript (Milestone 3) gives declarations semantic
  ids that make the logical-id widening unnecessary for TypeScript.
- Callers need cross-file grouping for merged TypeScript declarations.
