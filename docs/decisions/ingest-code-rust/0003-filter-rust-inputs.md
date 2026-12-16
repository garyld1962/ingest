---
id: 20261216-0006
plan: ingest-code-rust
task: "2"
date: 2026-12-16
files:
  - src/code/model.rs
  - src/code/scan.rs
  - src/code/index.rs
  - tests/code_index.rs
tags: [rust, scanner, freshness]
supersedes: null
superseded_by: null
---

# Filter Rust build output and track Cargo inputs

## Context

Cargo writes generated Rust under `target/`. An unchanged source tree can acquire different dependencies or toolchain settings.

## Decision

Accept exact lowercase `.rs`. Hash raw `Cargo.toml`, `Cargo.lock`, `rust-toolchain.toml` and `rust-toolchain` at any depth as inputs only. Skip Rust inputs under an exact `target` parent unless `--include-generated` applies. Keep ignore rules and hidden-directory exclusions in both modes.

## Reasoning

Checking relative parent components per Rust input preserves the existing languages under shared paths and follows 20261130-0003.

## Rejected alternatives

- Pruning the whole directory would silently drop other languages.
- Running Cargo metadata would execute an external tool and could require network access.

## Consequences

Input edits change freshness while unchanged sources remain reusable. The walker may visit excluded output directories.

## Revisit if

Custom Cargo target directories need configuration or project discovery enters scope.
