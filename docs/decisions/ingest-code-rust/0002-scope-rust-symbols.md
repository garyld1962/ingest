---
id: 20261216-0005
plan: ingest-code-rust
task: "1"
date: 2026-12-16
files:
  - src/code/syntax_rs.rs
  - src/code/query.rs
  - src/bin/ingest-code.rs
  - tests/code_rs_syntax.rs
  - tests/code_cli.rs
tags: [rust, identity, relationships]
supersedes: null
superseded_by: null
---

# Separate inherent methods from trait implementations

## Context

Two traits and an inherent impl can all define `run` on the same type. Separate files can repeat the entire declaration.

## Decision

Index direct root and inline module items of kinds module, struct, enum, trait and function, plus direct trait and impl methods. Exclude external module declarations, aliases, constants, statics, macros and locals. Join inline module names and the leaf with `::`. Before a method leaf insert the trait name, `impl<T>` or `impl<T as B>` for trait B on T. Use the token spelling rules in F6-R. Hash `rust`, kind and that name with single NUL separators. Widen only by path and logical id. Require a unique same-file group for bare reverse matches.

## Reasoning

The impl marker separates methods from names inside modules. Keeping the trait distinguishes otherwise identical method names without resolving paths.

## Rejected alternatives

- Using only the receiver merges competing traits.
- Inferring crate paths would require resolving external modules and build settings.

## Consequences

Equivalent type aliases may yield different groups. A reverse match remains a candidate. Every `use` stays unowned even inside a method.

## Revisit if

Compiler identities become available or users need navigation to local items.
