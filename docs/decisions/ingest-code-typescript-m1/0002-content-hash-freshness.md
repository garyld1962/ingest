---
id: 20261129-0002
plan: ingest-code-typescript-m1
task: "1"
date: 2026-11-29
files:
  - src/code/scan.rs
  - src/code/index.rs
  - src/code/query.rs
tags: [freshness, caching, hashing]
supersedes: null
superseded_by: null
---

# Decide Source File freshness by content hash, not modification time

## Context

Task 1 of `docs/plans/ingest-code-typescript-m1.md` records the founding
decisions of `ingest-code`. The C# release plan
(`docs/plans/ingest-code-csharp.md`) observed that "the Merkle implementation
caches by modification time, so code freshness will instead compare actual
bytes", and required the index tests to verify "changed content even without
a timestamp change". At `34caf0c`, `src/code/scan.rs` hashes every source and
project input with `hash_bytes` from `src/extract/cache.rs`, and
`src/code/index.rs` reuses a file only when its stored `content_hash` matches.

## Decision

Determine whether a Source File or project input is fresh by comparing the
SHA-256 hash of its raw bytes with the stored hash, and never use modification
times to decide freshness.

## Reasoning

[inferred] Modification times can stay the same while content changes (coarse timestamp
resolution, `touch -r`, archive extraction, or checkout tools that preserve
times), and they can change while content stays the same. A stale result that
looks fresh is the worst failure for code navigation, because callers act on
exact ranges. Hashing raw bytes detects every content change, and the existing
SHA-256 helper made it cheap to adopt. Queries also compare current input
bytes and label stale snapshots, so a response never claims freshness it has
not checked.

[inferred] The options considered were: SHA-256 of raw bytes, modification time only (as
`src/merkle.rs` does for documents), and modification time as a fast path with
a hash fallback.

## Rejected alternatives

- Modification time only: it misses content changes that keep the timestamp,
  which the C# plan names as a required test case.
- [inferred] Modification time as a fast path before hashing: it reintroduces
  the same blind spot whenever the timestamp is unchanged, and saves little
  because source files are small compared with documents.

## Consequences

- Freshness is correct regardless of how files were edited, copied or checked
  out.
- Every index run and freshness check reads and hashes every tracked input,
  so cost grows with repository size; `docs/ingest-code.md` states this
  release has no large-repository performance guarantee.
- The code path and the document Merkle tree use different freshness rules,
  so changes to one must not be copied into the other without review.

## Revisit if

- Measured index or query time on large repositories becomes unacceptable and
  a safe fast path (for example, a file-system change journal) is available.
- A non-SHA-256 hash is adopted across the library for other reasons.
