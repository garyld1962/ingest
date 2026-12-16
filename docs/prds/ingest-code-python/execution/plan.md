---
slug: ingest-code-python
source_prd: docs/prds/ingest-code-python/PRD.md
intent: Add offline Python definition and relationship lookup to the shared ingest-code snapshot while preserving exact source bytes and existing language behavior.
type: feature
readiness:
  verdict: Ready
  prd_sha: 8df1d530bf0fe3ecabc1a1bbf4ceb6e2d8d080a90827169c65986c14beba3012
  structural: 0
  ontology: Ready
  composite: 0
  gaps: []
---
# Python syntax navigation

**Source:** [PRD](../PRD.md), [AERS](../AERS.md), [ontology](../ONTOLOGY.md)

## Delivery order

1. [Parse a supplied buffer](tasks/01-parser.md) through the public Rust API.
2. [Index a repository](tasks/02-index.md) using that parser and persist per-language status.
3. [Query the snapshot](tasks/03-navigation.md) through the binary and verify all three languages.

The slice numbers describe growing functionality. Response Envelope v2 and Helper Protocol v1 stay fixed.

## Closed Decisions

- Documentation: every agent that writes or fixes code in this plan writes Documentation Comments only where the Documentation Standard for the file's language calls for one, and those comments are planned work.
- Only Task 1 changes Cargo.toml and Cargo.lock.
- Task 2 introduces the enum variant and all exhaustive branches together.
- Task 3 consumes the persisted Python paths and candidates.
- Document new modules with `//!` and public types, fields, enums, variants, traits and functions with `///`.
- Explain invariants and failure modes, cite `Serves FR-<n>` on modules and types and leave no `[inferred]` markers.
- Keep clap help explicit and separate from internal rationale.
- Preserve raw UTF-8 offsets, exclusive ends and unresolved candidate status.
- Syntax requires no network, provider, embeddings or helper.
- Keep compiler helpers, schema, CI, document pipeline and frozen baseline unchanged.
- Use fresh temporary roots, child-only environment overrides and hash comparisons without clock sleeps.
- Put each case id in a Rust test name using the pattern `tc_1_description`.
- Each task writes only its listed files and closes with the CLAUDE.md lint, build, test and runtime probes.

## Execution environment

Use stable Rust and .NET 10. Restore fresh worktrees with `PATH="$HOME/.dotnet:$PATH" dotnet restore helpers/IngestCode.Roslyn.Tests/IngestCode.Roslyn.Tests.csproj --locked-mode` before no-restore builds. Make the pinned dependencies available to Cargo during build. Use the configured Roslyn path for full tests.

## Requirement trace

| Requirement | Task | Proof |
|---|---|---|
| FR-1 | 2 | TC-11 through TC-15 |
| FR-2 | 1, 2, 3 | TC-10 and documentation review on each change |
| FR-3 | 1 | TC-1 through TC-3 |
| FR-4 | 1, 3 | TC-4 through TC-6 and TC-18 |
| FR-5 | 1, 3 | TC-7 through TC-9, TC-20 and TC-21 |
| FR-9 | 2, 3 | TC-16 through TC-19 and TC-22 |

## Advisory review against 7bceae1

| Check | Evidence and disposition |
|---|---|
| Call order and errors | Task 3 rejects conflicting switches in Cli::try_parse before run opens a database. Task 2 keeps scan before open and begin_update before state reuse. It verifies inputs again before store.update. |
| File and flag ownership | The parser API precedes dispatch. Task 3 owns Commands::Index, run and query selection. No flag retirement or helper changes. store.rs persists JSON generically. |
| Language coverage | Task 2 covers Language::as_str, scan labels, index dispatch and all three semantic matches. Task 3 handles the TypeScript-specific widening in related. The CLI maps configured helpers only. |
| Lockfile and invalidation | Task 1 owns both Cargo files. Task 2 owns model.rs stamps. TC-14 changes the parser alone to distinguish parser invalidation from schema mismatch. |
| Shell and viewport | No GUI or CSS exists on the binary path. Task 3 preserves JSON stdout and explicit clap help. |
| Global listeners | The CLI has one clap entry point and no browser listeners or shared event handlers. No global environment mutation in tests. |
| CI and concurrency | .github/workflows/ci.yml uses stable Rust, locked Cargo and .NET 10 with Roslyn enabled. Tests seed separate roots and need no Python service. |
| Fixture discrimination | Compare UTF-8 bytes with independent prefixes, test opposite include-generated modes, same-name files and repeated local definitions, and keep both same-start calls through query merging. |

All eight checks pass for the plan. Phase 2 still has to implement and run the tests.
