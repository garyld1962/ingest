---
id: 20261130-0002
plan: ingest-code-typescript-m2
task: "3"
date: 2026-11-30
files:
  - src/code/syntax_ts.rs
  - src/code/syntax.rs
  - src/code/mod.rs
tags: [syntax, tree-sitter, module-layout]
supersedes: null
superseded_by: null
---

# Put the TypeScript extractor in `src/code/syntax_ts.rs` and leave the C# extractor where it is

## Context

Milestone 2 of TypeScript support (`docs/plans/ingest-code-typescript-m2.md`)
adds a Tree-sitter extractor for TypeScript. The C# extractor already lives in
`src/code/syntax.rs`, and the plan's golden-id test calls
`ingest::code::syntax::parse_csharp(path, source, max_bytes)`. The AERS listed
the TypeScript extractor's file location as an Open Decision, and Gary
Davidson closed it on 2026-11-30.

## Decision

Put the TypeScript extractor in `src/code/syntax_ts.rs`, declared in
`src/code/mod.rs`, and keep the C# extractor in `src/code/syntax.rs` without
moving it.

## Reasoning

The AERS Open Decisions table records the closed answer: "`src/code/syntax_ts.rs`;
the C# extractor stays in `src/code/syntax.rs`". The plan's C# entry point
decision also requires that `ingest::code::syntax::parse_csharp` keep its
name, signature and output for the whole plan, because the golden test calls
it. Leaving `src/code/syntax.rs` in place keeps that path as it is.

The options considered were a sibling file `src/code/syntax_ts.rs`, a
`src/code/syntax/` directory holding both extractors, and a child module under
`syntax.rs`.

## Rejected alternatives

- A `src/code/syntax/` directory holding both extractors: not chosen. It
  moves the C# extractor, and the 2026-11-30 decision keeps it in
  `src/code/syntax.rs`. The sources give no further reason.
- A child module under `syntax.rs`: not chosen. The 2026-11-30 decision
  places the TypeScript extractor in `src/code/syntax_ts.rs`, and the sources
  give no further reason.

## Consequences

- The C# extractor file and its public path do not change in this plan.
- Grammar selection (TSX for `.tsx`, TypeScript for `.ts`, `.mts` and `.cts`)
  stays inside `src/code/syntax_ts.rs`, as the AERS requires.
- Shared helpers used by both extractors must be reachable from both
  `src/code/syntax.rs` and `src/code/syntax_ts.rs`.

## Revisit if

- A third Language extractor is added and the flat `syntax_*` layout no
  longer reads well.
- The golden-id test no longer depends on `ingest::code::syntax::parse_csharp`.
