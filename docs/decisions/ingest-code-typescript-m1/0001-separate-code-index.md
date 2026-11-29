---
id: 20261129-0001
plan: ingest-code-typescript-m1
task: "1"
date: 2026-11-29
files:
  - src/code/store.rs
  - src/code/**
  - src/bin/ingest-code.rs
tags: [storage, source-fidelity, code-index]
supersedes: null
superseded_by: null
---

# Keep the Code Index separate from the document store

## Context

Task 1 of `docs/plans/ingest-code-typescript-m1.md` records the founding
decisions of `ingest-code` before later milestones add TypeScript support.
The C# release plan (`docs/plans/ingest-code-csharp.md`) found that the
document walker extracts PDFs and DOCX and that the vector store cleans
Markdown, and stated that "neither belongs in the code source path". The code
at `34caf0c` opens its store at `.ingest-code/index.sqlite`
(`src/code/store.rs`).

## Decision

Store code navigation data (source snapshots, symbols, exact-range chunks and
versioned metadata) in a dedicated Code Index at `.ingest-code/index.sqlite`,
and never route source bytes through the document store or its Markdown
cleanup.

## Reasoning

`ingest-code` promises exact source ranges: every range is a UTF-8 byte span
that must equal `source[start_byte..end_byte]` verbatim, and
`docs/ingest-code.md` states that code "is stored unchanged, including
underscores, Markdown-like characters, Unicode, and line endings". The
document pipeline normalizes text for reading and embedding, which would shift
offsets and alter characters. A separate store lets the code path keep bytes
unchanged while still reusing the shared library's hashing and token
estimates directly, which the C# plan notes needs no library extraction.

[inferred] The options considered were: a separate SQLite Code Index, reuse of the
document store with a raw-bytes flag, and an in-memory index rebuilt per
query. [inferred] A dedicated file also lets the index be deleted and rebuilt
without touching document ingestion state; the C# plan says only that "index
files are disposable and rebuildable".

## Rejected alternatives

- [inferred] Reuse the document store with a bypass flag: one missed code path through
  Markdown cleanup would silently corrupt ranges.
- [inferred] Rebuild an in-memory index on every query: it loses incremental
  reuse of unchanged files and the transactional snapshot that queries compare
  against.

## Consequences

- Source fidelity is enforced by construction, because no code path from
  `src/code/` reaches Markdown cleanup.
- Code navigation needs no embeddings, LLM or network access.
- Two stores now exist under a repository (`.ingest/` and `.ingest-code/`),
  and the scanner must exclude both from indexing (`src/code/scan.rs`).
- Shared concerns such as hashing must be reused from the library rather than
  through the document store's APIs.

## Revisit if

- A feature needs joint queries across documents and code that cannot be
  served by querying two stores.
- The document store gains a guaranteed byte-preserving mode with tests that
  cover every code-path input.
- The SQLite file format or `rusqlite` can no longer meet the Code Index's
  transaction requirements.
