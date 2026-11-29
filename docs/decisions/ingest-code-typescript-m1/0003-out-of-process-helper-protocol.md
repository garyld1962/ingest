---
id: 20261129-0003
plan: ingest-code-typescript-m1
task: "1"
date: 2026-11-29
files:
  - src/code/semantic.rs
  - helpers/IngestCode.Roslyn/**
  - helpers/ingest-code-ts/**
tags: [semantic-analysis, helper-protocol, degradation]
supersedes: null
superseded_by: null
---

# Run semantic analysis in an out-of-process helper over a versioned JSON protocol

## Context

Task 1 of `docs/plans/ingest-code-typescript-m1.md` records the founding
decisions of `ingest-code`; later milestones add a TypeScript helper that must
follow the same Helper Protocol. The C# release plan
(`docs/plans/ingest-code-csharp.md`) chose "an optional .NET Roslyn helper"
that "accepts one versioned JSON request on stdin and writes one JSON
response to stdout", and required that "analysis failure must leave syntax
lookup usable". At `34caf0c`, `src/code/semantic.rs` spawns the helper with
piped stdin, enforces `semantic_timeout_seconds`, and rejects responses whose
`protocol_version` differs from `PROTOCOL_VERSION`.

## Decision

Run semantic analysis in a separate helper process that receives one versioned
JSON request on stdin and returns one JSON response on stdout, and keep
Tree-sitter syntax indexing independent of any compiler toolchain.

## Reasoning

Roslyn needs the .NET SDK and MSBuildWorkspace, and a TypeScript analyzer
needs Node and the TypeScript Compiler API. Linking either into the Rust
binary would make every user install those toolchains, even for syntax-only
lookup, which `docs/ingest-code.md` states needs "no embeddings, LLM, API key,
or .NET runtime". A process boundary lets the Rust side treat a missing
helper, timeout, invalid response or compiler failure as reduced semantic
coverage (`unavailable` or `incomplete`) while syntax lookup keeps working.
The version field lets either side detect a mismatched helper instead of
misreading its output.

[inferred] The options considered were: an out-of-process helper with versioned JSON over
stdio, in-process linking of the compiler, and a long-running language server.

## Rejected alternatives

- [inferred] Link the compiler into the Rust binary: it makes a compiler toolchain a hard
  dependency of syntax indexing.
- [inferred] Use a long-running language server: it adds lifecycle, port or
  socket management and shared state for a batch task that runs once per index
  update.
- [inferred] Use an unversioned protocol: a helper built from a different
  revision could be silently misread.

## Consequences

- Syntax indexing and lookup work on machines without .NET or Node.
- Each language helper can be written in its compiler's native language and
  tested on its own.
- Every protocol change needs a version bump and matching changes in each
  helper; the helper's identity is hashed so a new helper invalidates cached
  semantic results.
- Each index run pays process start-up and project-loading cost, bounded by a
  timeout.

## Revisit if

- Process start-up or project loading dominates index time and a persistent
  helper becomes necessary.
- A compiler gains a stable embeddable API that needs no external toolchain.
- The single request and response pair cannot carry large repositories within
  memory limits, which would require a streaming protocol.
