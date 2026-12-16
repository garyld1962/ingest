---
id: 20261216-0004
plan: ingest-code-rust
task: "1"
date: 2026-12-16
files:
  - Cargo.toml
  - Cargo.lock
  - src/code/mod.rs
  - src/code/syntax_rs.rs
  - src/code/model.rs
  - src/code/index.rs
  - src/code/semantic.rs
  - tests/code_rs_syntax.rs
  - tests/code_semantic.rs
tags: [rust, syntax, offline]
supersedes: null
superseded_by: null
---

# Parse Rust offline with bounded traversal stack use

## Context

Indexing this repository must work without a toolchain for the indexed crate. A long file can contain thousands of calls. Recounting lines from byte zero for each call makes that work quadratic.

## Decision

Pin `tree-sitter-rust = "=0.24.2"` with tree-sitter 0.25.10. Export `src/code/syntax_rs.rs`. Build one O(N) line-start table per file and use `partition_point` for both ends of every range. Traverse all syntax with heap-backed `Vec` worklists. Extend the parser stamp and retain schema 2. Keep syntax local with zero network, model or embedding calls. Report disabled or unavailable Rust analysis without invoking a helper.

## Reasoning

The Python extractor already demonstrates byte-accurate lookup in O(log L) for L lines. Explicit worklists keep source nesting off the Rust call stack.

## Rejected alternatives

- Recursive visitors can overflow on generated expressions.
- Requiring rust-analyzer would make syntax depend on project setup.

## Consequences

Each file needs O(L) offset storage. Existing snapshots reparse once. Calls remain provisional.

## Revisit if

A future milestone needs compiler bindings or profiling shows the line table dominates memory.
