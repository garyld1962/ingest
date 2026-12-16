---
id: 20261216-0002
plan: ingest-code-python
task: "1"
date: 2026-12-16
files:
  - src/code/syntax_py.rs
  - src/code/query.rs
  - tests/code_py_syntax.rs
  - tests/code_cli.rs
tags: [python, identity, relationships]
supersedes: null
superseded_by: null
---

# Keep Python identities independent of paths and widen within one file

## Context

Two modules can both declare `load`. A stub can repeat that name several times. The existing C# grouping spans files.

## Decision

Emit only module and class suite definitions of classes and functions, including async and decorated forms. Use `method` inside classes. Exclude assignments, aliases and function-local declarations. Hash `python`, kind and dot-joined class names plus leaf with NUL separators. Omit parameters and package paths. Group selected occurrences by path and logical id, including in `__init__.py`.

## Reasoning

The named scopes in 20261130-0005 give a stable name. The file boundary in 20261130-0004 keeps equal names in different modules independent.

## Rejected alternatives

- Package inference depends on import roots the scanner cannot know.
- Grouping across files would mix calls from unrelated modules.

## Consequences

Each occurrence still has a distinct id. A stub and implementation in separate files remain separate. Reverse lookup can show same-file candidates but cannot confirm bindings.

## Revisit if

A Python resolver supplies project-specific identities or callers require variable navigation.
