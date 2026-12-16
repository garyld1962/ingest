---
slug: ingest-code-rust
source_prd: docs/prds/ingest-code-rust/PRD.md
intent: Navigate Rust alongside C#, TypeScript and Python offline in one snapshot with byte-exact source and clearly marked syntax candidates.
type: feature
readiness:
  verdict: Ready
  prd_sha: 2b7373b587894e38748212e6a6c7a0c67c40004a0487a6cd59ff2794cfe1d80a
  structural: 0
  ontology: Ready
  composite: 0
  gaps: []
---
# Rust syntax navigation

**Source:** [PRD](../PRD.md), [AERS](../AERS.md), [ontology](../ONTOLOGY.md)

## Delivery order

1. [Parse a Rust buffer](tasks/01-parser.md) and invalidate old parser snapshots.
2. [Index a crate](tasks/02-index.md) using the parser and persist per-language status.
3. [Navigate the shared snapshot](tasks/03-navigation.md) through the offline CLI.

Each slice consumes the preceding API. The final milestone reviews the complete four-language path. Slice numbers leave wire versions unchanged.

## Closed Decisions

- Documentation: every agent that writes or fixes code in this plan writes Documentation Comments only where the Documentation Standard for the file's language calls for one, and those comments are planned work.
- Write `//!` module and `///` public item docs explaining design choices, invariants and failure modes without requirement citations, task numbers or inferred markers.
- Keep clap help explicit and review all changed comments in each slice.
- Task 1 alone owns Cargo.toml, Cargo.lock and the parser version constant.
- Task 2 alone introduces Language::Rust and all exhaustive match arms.
- Task 3 owns CLI help and Rust query selection.
- Preserve schema 2, envelope 2, helper protocol 1 and existing language behavior.
- Build one O(N) line-start table per file, use partition_point and traverse syntax with iterative Vec worklists.
- Keep every use import intact and unowned, including oversized local statements.
- Keep all syntax paths independent of helpers, network, credentials, LLMs and embeddings.
- Name each Rust test with its case id in the form test_tc_23_description.
- Use isolated temporary roots, child-only environment changes and byte comparisons without sleeps.
- Restore locked Roslyn dependencies in each fresh worktree before no-restore gates.
- Run the CLAUDE.md lint, build, test and runtime probes for each slice.

## Execution environment

Use stable Rust and .NET 10. Run `PATH="$HOME/.dotnet:$PATH" dotnet restore helpers/IngestCode.Roslyn.Tests/IngestCode.Roslyn.Tests.csproj --locked-mode` and build the helper before the full suite with INGEST_CODE_ROSLYN_HELPER. Use the cached Rust grammar and keep existing pins. Each task writes only the files in its scope.

## Requirement trace

| Requirement | Task | Proof |
|---|---|---|
| FR-1 | 1, 2 | TC-36 through TC-40 |
| FR-2 | 1, 2, 3 | TC-34 and TC-35 plus per-slice review |
| FR-3 | 1 | TC-23 through TC-25 |
| FR-4 | 1, 2, 3 | TC-26 through TC-28, TC-32, TC-33, TC-37 and TC-43 |
| FR-5 | 1, 3 | TC-29 through TC-31 and TC-45 through TC-47 |
| FR-9 | 2, 3 | TC-41 through TC-44 and TC-48 |

## Advisory review against ec3cb61

| Check | Result | Evidence and disposition |
|---|---|---|
| Call chain and lifecycle | PASS | Task 2 preserves scan → CodeStore::open → begin_update → comparison → reuse or dispatch → analysis → rescan → update in src/code/index.rs. Store clear and replacement commit together in src/code/store.rs. Task 3 keeps clap refusal before writes. |
| File, flag and retirement ownership | PASS | Task 1 exports syntax_rs before Task 2 imports it. Ordered edits separate the stamp and its regression in model.rs, index.rs and tests/code_index.rs from later dispatch work. Task 3 owns src/bin/ingest-code.rs. No flag retirement or helper edits. |
| Language coverage | PASS | Task 2 covers from_path, as_str, serde, scan labels, parser dispatch and fingerprint, warning and invoke branches in semantic.rs. Task 3 extends both Python branches in query.rs. logical_group already scopes non-C# by path. |
| Lockfile and invalidation | PASS | Cargo.toml pins tree-sitter 0.25.10 and the local cache holds tree-sitter-rust 0.24.2. Task 1 owns Cargo.lock and updates the literal Python expectation in tests/code_index.rs alongside a parser-only stale test. |
| Shell and viewport | PASS | The binary has clap help and JSON stdout with no browser shell, CSS or viewport layout. Task 3 checks JSON and context budgets. |
| Global listeners | PASS | No window or document listeners occur on this CLI path. Task 3 uses offline_output in tests/code_cli.rs to change only child environments. |
| CI and parallel tests | PASS | .github/workflows/ci.yml runs stable Rust, locked Cargo and .NET 10 with Roslyn enabled. Each suite seeds independent roots and the marker test uses a private executable. |
| Discriminating fixtures | PASS | Task 1 checks independent byte and hash vectors, 2,048 lines, 1,536 calls and oversized unowned imports. Task 2 isolates config refresh from retries. Task 3 separates same-start calls, cross-file names and ambiguous traits and avoids the two-language test helper in tests/code_cli.rs. |

Eight checks passed with zero unresolved findings. This review covers the plan. Implementation tests run in Phase 2.
