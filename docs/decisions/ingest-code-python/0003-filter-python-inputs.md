---
id: 20261216-0003
plan: ingest-code-python
task: "2"
date: 2026-12-16
files:
  - src/code/scan.rs
  - src/code/model.rs
  - src/code/index.rs
  - tests/code_index.rs
tags: [python, scanner, freshness]
supersedes: null
superseded_by: null
---

# Filter Python paths per file and hash project inputs

## Context

`setup.py` looks like source and `build` may contain hand-written C#. The scanner already distinguishes hidden directories from optional generated content (20261130-0003).

## Decision

Classify exact basenames `pyproject.toml`, `setup.cfg`, `setup.py` and `pyrightconfig.json` as hash-only inputs before source selection. For Python inputs alone skip `__pycache__`, `venv`, `site-packages`, `*.egg-info`, `build` and `dist` directory components by default. Restore these with `--include-generated` subject to ignore rules. Always skip hidden descendant directories.

## Reasoning

Filtering relative components after the walk admits other languages under the same parent. Config hashes expose changes without parsing or running setup code.

## Rejected alternatives

- Pruning shared directories would lose C# inputs.
- Treating setup.py as both roles would introduce setup Symbols.

## Consequences

Config-only edits make a snapshot stale while unchanged source rows remain reusable. The walker may still visit environment directories.

## Revisit if

The repository needs a separate environment policy or a Python project loader.
