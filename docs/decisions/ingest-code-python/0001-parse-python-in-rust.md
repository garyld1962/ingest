---
id: 20261216-0001
plan: ingest-code-python
task: "1"
date: 2026-12-16
files:
  - Cargo.toml
  - Cargo.lock
  - src/code/mod.rs
  - src/code/syntax_py.rs
  - src/code/model.rs
  - src/code/index.rs
  - src/code/semantic.rs
  - src/bin/ingest-code.rs
tags: [python, syntax, offline]
supersedes: null
superseded_by: null
---

# Parse Python offline in a dedicated Rust module

## Context

Python navigation must work on a machine without Python, a compiler service or network access. The existing extractors share ParsedFile and use separate grammars (20261130-0002).

## Decision

Pin `tree-sitter-python = "=0.25.0"` alongside tree-sitter 0.25.10. Export `syntax_py` from `src/code/mod.rs`. Change the parser stamp when dispatch goes live. Keep schema 2, envelope 2 and helper protocol 1. Report Python analysis as `unavailable` when requested and `disabled` otherwise.

## Reasoning

The Rust parser reads the same bytes the index stores. A separate visitor keeps indentation and decorator rules local.

## Rejected alternatives

- A Python helper would add a runtime dependency and a second offset conversion.
- Reusing the TypeScript visitor would couple unrelated node shapes.

## Consequences

Existing snapshots need one full reparse. Python results carry syntax candidates only.

## Revisit if

A compiler can supply binding evidence offline through the helper protocol.
