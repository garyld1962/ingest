# AERS: ingest-code paradigm alignment and TypeScript support

Date: 2026-11-29
Owner: Gary Davidson
Source: ./PRD.md (translated; content flows PRD → AERS, never back)
Siblings: ./PRD.md · ./ONTOLOGY.md · ./UBIQUITOUS_LANGUAGE.md

## Problem Summary

`ingest-code` gives exact, byte-accurate source navigation for C# only, and
its code hardcodes C# assumptions. The repository also fails its own format
and strict-lint checks and has no committed delivery contract or decision
records. This work first makes the repository pass every check in
`CLAUDE.md`, then makes the indexer language-keyed and adds TypeScript
(.ts, .tsx, .mts, .cts) with an optional compiler helper. Users are
developers and AI coding agents who need exact declarations, relationships
and budgeted context from C#, TypeScript or mixed repositories, with no
network, embeddings or LLM.

Success: the `CLAUDE.md` lint, build and test commands pass; all existing C#
behaviour tests pass with unchanged ids; a pinned public multi-package
TypeScript repository indexes `complete` with zero unresolved in-repository
relationships.

## Scope

In scope: FR-1 to FR-10 in ./PRD.md, in three milestones. Milestone 1 (FR-1,
FR-2) must be merged before Milestone 2 starts, because it reformats files
the later milestones edit.

Out of scope: JavaScript files; any change to Helper Protocol version 1 or to
`IngestCode.Roslyn`'s output; any change to existing C# Symbol id, logical
identity or Chunk id formulas; document-extraction behaviour; the ignored PDF
page-marker test; performance work; renaming the `master` branch.

Later: dependency-declaration navigation; a third language; index history;
per-language parser versions.

## Functional Requirements

The requirements are FR-1 to FR-10 in ./PRD.md § Functional Requirements, with
their acceptance checkboxes in § Acceptance Criteria. They are not restated
here. Milestone mapping:

| Milestone | Requirements | Exit condition |
|---|---|---|
| 1. Clean baseline | FR-1, FR-2 | `CLAUDE.md` lint command passes for Rust and C#; decision records exist |
| 2. Language-keyed indexer and TypeScript syntax | FR-3, FR-4, FR-10, and the FR-9 syntax half | Mixed repository indexes into one Code Index; C# ids unchanged; envelope version 2 |
| 3. TypeScript Semantic Helper and proof | FR-5, FR-6, FR-7, FR-8, and the FR-9 helper half | Helper passes protocol tests; real-repository script passes; CI green on three toolchains |

## Closed Decisions

Product decisions are in ./PRD.md § Closed Decisions and bind this document.
Engineering decisions:

| Area | Decision |
|---|---|
| Stack | Rust 2021 crate (existing). C# helper on .NET 10 with Roslyn 5.0 (existing). TypeScript helper on Node >= 22, ESM, built to `helpers/ingest-code-ts/dist/cli.mjs` |
| Syntax parsing | `tree-sitter = "=0.25.10"` (existing), `tree-sitter-c-sharp = "=0.23.5"` (existing), `tree-sitter-typescript = "=0.23.2"` (new). `LANGUAGE_TSX` for `.tsx`, `LANGUAGE_TYPESCRIPT` for `.ts`, `.mts`, `.cts`, chosen inside the TypeScript extractor only |
| TypeScript compiler | `"typescript": "npm:@typescript/typescript6@^6.0.2"` in `helpers/ingest-code-ts/package.json`. Never `latest`: `typescript@7` has no classic API. The helper always uses its own pinned compiler, whatever the analysed repository or the machine has installed |
| Package manager | pnpm 10, pinned through `packageManager`; `pnpm-lock.yaml` committed; installs use `--frozen-lockfile` |
| Persistence | The existing SQLite Code Index at `.ingest-code/index.sqlite`, tables `state` and `files`, JSON payloads. No new tables |
| Migration | None. `SCHEMA_VERSION` rises to 2 and `PARSER_VERSION` changes, so an existing index is invalidated and rebuilt on the next index update. An index is a cache; no data is migrated |
| Cache key | A parsed Source File is reused when the stored row for the same path has the same content hash. Grammar is not part of the key |
| Parser version | One composite string naming the tree-sitter version, both grammar crate versions and both extractor versions |
| Versions | Split `PROTOCOL_VERSION` into a Helper Protocol version (1) and a Response Envelope version (2) |
| Helper invocation | Unchanged mechanics: child process, JSON on stdin and stdout, configurable timeout, 64 MiB stdout cap, killed on drop. Each helper receives only Source Files of its own Language |
| Error handling | Helper failure of any kind becomes Semantic Analysis `unavailable` for that Language plus a warning Diagnostic; it never fails the index command. Invalid arguments and index errors keep the existing structured JSON error codes |
| Byte offsets | The TypeScript helper converts UTF-16 offsets to UTF-8 byte offsets of the raw file and adds 3 bytes when the file starts with a UTF-8 byte-order mark, matching the Roslyn helper |
| Formatting cleanup | One commit containing only `cargo fmt --all` output; Clippy fixes in separate commits |
| Documentation standard | `.claude/skills/domain-review/standards/rust.md`, `csharp.md` and `typescript.md` |
| Time determinism | `indexed_at` is the only wall-clock value stored; tests do not assert on it |
| Test data | Tests create their own temporary repositories, as the existing `tests/code_*.rs` do. No shared mutable fixtures |
| Dependencies in tests | The real Roslyn helper and the real TypeScript helper are used when their environment variables are set; SQLite is real; nothing is mocked |

## Open Decisions

| Decision | State | Notes |
|---|---|---|
| Public TypeScript repository and commit for FR-7 | unknown | Choose during planning. Must be public, multi-package, and should use tsconfig project references. Record the commit in the script and results file |
| How envelope lists that are not per-language (`projects`, `diagnostics`, `unresolved_relationships`, `semantic_declarations`) show which Language an entry came from | closed 2026-11-30 | The lists stay flat at the top level and every entry carries a `language` field, added in the Response Envelope only. Stored records and the Helper Protocol structures do not change |
| TypeScript extractor file location | closed 2026-11-30 | `src/code/syntax_ts.rs`; the C# extractor stays in `src/code/syntax.rs` |
| Generated and hidden directories under `--include-generated` | closed 2026-11-30 | The scanner keeps skipping every hidden directory, so `.next/` and `.turbo/` are absent in both modes, and `*.min.js` is never indexed because `.js` is out of scope. The flag restores `node_modules/` and `*.d.ts`, and TypeScript files under `dist/`, `build/` and `coverage/`. C# files under those three directories are indexed in both modes |
| The `packages` directory | closed 2026-11-30 | The scanner stops skipping directories named `packages` for both Languages, because TypeScript monorepos keep source there. `Generated` and `generated` stay skipped by default |
| Deferred ontology items | deferred | Six items with re-entry conditions in ./ONTOLOGY.md § Deferred |

## Public API or Public Interface

### CLI: `ingest-code`

Global: `--root <dir>` (default `.`). Commands and their existing arguments
are unchanged except `index`.

`index [location]`

| Flag | Status | Meaning |
|---|---|---|
| `--rebuild` | existing | Discard the Snapshot and rebuild |
| `--max-chunk-bytes <n>` | existing, default 8192 | Chunk split threshold |
| `--include-generated` | existing | Include generated and vendor files |
| `--semantic` | existing | Request semantic analysis for every Language that has a helper |
| `--csharp-helper <dll>` | new | Path to `IngestCode.Roslyn.dll` |
| `--helper <dll>` | existing, now an alias | Same as `--csharp-helper`; giving both is an argument error |
| `--ts-helper <mjs>` | new | Path to `helpers/ingest-code-ts/dist/cli.mjs` |
| `--project <path>` | existing | C# project or solution |
| `--ts-project <path>` | new | A tsconfig.json; without it the helper discovers tsconfig files from the repository root |
| `--configuration <name>` | existing, default `Debug` | C# only |
| `--target-framework <tfm>` | existing | C# only |
| `--semantic-timeout-seconds <n>` | existing, default 120 | Applies to each helper |

`status`, `outline`, `search`, `context` and the symbol lookup, references,
callers, callees and implementations commands keep their names and arguments
as documented in `docs/ingest-code.md`. They return results for both
Languages.

Environment variables used by tests: `INGEST_CODE_ROSLYN_HELPER` (existing),
`INGEST_CODE_TS_HELPER` (new).

### Response Envelope, version 2

Every command prints one JSON object. Changes from version 1:

- `protocol_version` is the Response Envelope version and is `2`.
- `capabilities.semantic_status`, `capabilities.resolved_references`,
  `capabilities.call_graph` and `capabilities.implementations` are removed.
- `capabilities.languages` is added: an object keyed by Language. A Language
  appears only if the Snapshot has Source Files in it. Each value has
  `semantic_status` (disabled, unavailable, incomplete, complete),
  `helper_version` (string or null), `resolved_references`, `call_graph` and
  `implementations` (booleans).
- `capabilities.syntax`, `exact_lookup`, `lexical_search` and
  `coverage_notes` are unchanged.
- Every entry of `projects`, `diagnostics`, `unresolved_relationships` and
  `semantic_declarations` carries a `language` field holding its Language.
  The lists stay flat at the top level.
- `status` reports one analysis block per Language instead of one.
- Error objects keep their shape and codes (`INVALID_ARGUMENT`,
  `CODE_INDEX_ERROR`) and carry version 2.

### Helper Protocol, version 1 (frozen)

Request on stdin: `protocol_version` (1), `root`, `project` (string or null),
`configuration`, `target_framework` (string or null), `files` (each with
`path`, `content_hash`, `symbols`). Response on stdout: a Semantic Analysis
with `protocol_version`, `status`, `helper_version`, `projects`,
`declarations`, `relationships`, `non_call_ranges`, `diagnostics`.

The TypeScript helper receives `--ts-project` as `project` and ignores
`configuration` and `target_framework`. A request with an unsupported
`protocol_version` gets a response with status `unavailable`. The
authoritative validator is `src/code/semantic.rs::validate_response`.

## Domain Ontology

See ./ONTOLOGY.md. It is the source for every bold term in the PRD and for
the Data Models below.

## Data Models

Source: ./ONTOLOGY.md. These are representations; the ontology says what they
mean. Field names not marked new exist today in `src/code/model.rs`. New
names are proposals the planner may rename, except where the Public Interface
above fixes them.

| Structure | Represents | Fields and rules |
|---|---|---|
| `SourceRange` | Source Range | `start_byte`, `end_byte`, `start_line`, `end_line`, `start_column`, `end_column`; all required; unchanged |
| `Symbol` | Symbol | Unchanged fields. `language` is required and is `csharp` or `typescript`. `logical_id` follows F6 |
| `Chunk` | Chunk | Unchanged. `strategy` is one of symbol, type_header, syntax_split, text_split, syntax_error_fallback |
| `Relationship` | Relationship | Unchanged. `kind` is call, reference or implementation; `target_id` optional; `resolved` required |
| `NonCallRange` | Non-Call Range | Unchanged: `path`, `range` |
| `Diagnostic` | Diagnostic | Unchanged: optional `path` and `range`; required `severity`, `message`, `origin`. The TypeScript helper's adapter uses its own `origin` value |
| `ProjectAnalysis` | Project | Unchanged. For TypeScript, `path` is the tsconfig.json; `target_framework` is null; `configuration` and `conditional_symbols` carry no meaning |
| `SemanticDeclaration` | Semantic Declaration | Unchanged: `symbol_id`, `semantic_id`, `project`, `signature` |
| `SemanticAnalysis` | Semantic Analysis | Unchanged shape; this is the Helper Protocol response. One instance per Language |
| `ParsedFile` | Source File | Unchanged: `path`, `content_hash`, `source`, `symbols`, `chunks`, `imports`, `relationships`, `diagnostics`. Its Language is derived from `path` |
| `IndexSettings` | settings in Index State | `helper: Option<String>` and `project: Option<String>` become per-Language maps (new, for example `helpers` and `projects`, keyed by Language). Other fields unchanged |
| `IndexState` | Index State | `helper_hash: Option<String>` becomes a per-Language map; `semantics: SemanticAnalysis` becomes a per-Language map (both new shapes). `schema_version` is 2. `parser_version` is the composite string |
| `Capabilities` | part of the Response Envelope | As specified under Public Interface |
| `files` table | Source File rows | `path TEXT PRIMARY KEY`, `content_hash TEXT NOT NULL`, `json TEXT NOT NULL`; unchanged |
| `state` table | Index State row | `id INTEGER PRIMARY KEY CHECK(id=1)`, `json TEXT NOT NULL`; unchanged |

Normalization rules: paths are repository-relative with forward slashes as
today; content hashes are lowercase hex SHA-256 of raw bytes; Language keys
are lowercase ASCII.

## Verification Matrix / Test Strategy

| Layer | Required | What Must Be Proven | Notes |
|---|---|---|---|
| Rust integration, syntax (`tests/code_syntax.rs`, new `tests/code_ts_syntax.rs`) | Yes | Symbol kinds, overload grouping, documentation attachment, import Chunks, byte-exact Chunks across BOM, CRLF, emoji and JSX; C# ids unchanged | Golden C# ids captured before Milestone 2 starts |
| Rust integration, index (`tests/code_index.rs`) | Yes | Language assignment, generated-file exclusion, TypeScript inputs marking stale, rename `.ts` to `.tsx` re-parses, mixed repository in one index, concurrent-edit refusal | Temporary repositories per test |
| Rust integration, semantic (`tests/code_semantic.rs`, new `tests/code_ts_semantic.rs`) | Yes | Protocol validation failures, each status reachable and each transition, per-language isolation when one helper fails, non-call suppression, external targets resolved | Live helper tests run when the helper environment variable is set; CI sets both |
| Rust integration, CLI (`tests/code_cli.rs`) | Yes | Envelope version 2 shape, `--helper` alias, conflicting helper flags rejected, budgeted context across TypeScript modules | |
| .NET tests (`helpers/IngestCode.Roslyn.Tests`) | Yes | Existing 8 tests still pass; no behaviour change | |
| Node tests (`helpers/ingest-code-ts`, `pnpm test`) | Yes | UTF-16 to UTF-8 conversion, BOM offset, `paths` aliases, overload targets, implementation edges, non-call ranges, unsupported protocol version returns `unavailable` | Runs against small in-repo fixtures |
| Document pipeline (`tests/unit_tests.rs`, `tests/real_documents.rs`) | Yes | Unchanged results after the formatting and lint commits | The proof that FR-1 changed no behaviour |
| Real repository, C# (`scripts/verify-stateless-navigation.py`) | Yes, on demand | Still passes with `--helper` | Needs a local Stateless clone |
| Real repository, TypeScript (new script) | Yes, on demand | `complete`, zero unresolved in-repository Relationships, context within budget | Needs a local clone at the recorded commit; not run in CI |
| No-network check | Yes | Syntax index and lookup succeed with networking disabled | Run the syntax tests under a network-denied sandbox, or assert no socket-opening dependency is reachable from `src/code/` |
| Lint | Yes | `cargo fmt --all -- --check`, strict Clippy, `dotnet build -warnaserror`, `pnpm check` | Added to CI in FR-8 |
| Browser or UI | No | There is no UI | |

Error paths are covered in the semantic and CLI layers. Empty states: an
empty repository, a repository with only one Language, and a TypeScript file
with no declarations each produce a valid Snapshot.

## Repo Starting State

Existing repository at `34caf0c` on `master`, clean apart from untracked
`CLAUDE.md`, `.claude/`, `csharp.diff`, `docs/prds/` and a one-line
`.gitignore` change.

- Rust crate `ingest`, edition 2021, library plus binaries `ingest` and
  `ingest-code`. Code navigation lives in `src/code/` (`index.rs`, `model.rs`,
  `query.rs`, `scan.rs`, `semantic.rs`, `store.rs`, `syntax.rs`) and
  `src/bin/ingest-code.rs`.
- C# helper at `helpers/IngestCode.Roslyn/` with tests at
  `helpers/IngestCode.Roslyn.Tests/`; both have `packages.lock.json`.
- `helpers/ingest-code-ts/` does not exist.
- Tests: 145 Rust tests pass with the live Roslyn helper, 1 PDF test ignored;
  8 .NET tests pass. CI passed on these at `8775c51`.
- `cargo fmt --check` fails in about 20 files. Strict Clippy fails in
  `src/markdown.rs`, `src/merkle.rs`, `src/output.rs`, `src/walk.rs`.
- C#-specific seams: `parse_csharp` (`src/code/syntax.rs:41`), `is_cs`
  (`src/code/scan.rs:69`), `helper: Option<String>` (`src/code/model.rs:110`),
  single `PARSER_VERSION` (`src/code/model.rs:6`), one shared
  `PROTOCOL_VERSION` (`src/code/model.rs:7`), and `analyze` sending all files
  to one helper (`src/code/semantic.rs:83-99`).
- No `docs/decisions/`. `CLAUDE.md` says `default_branch: main`; the branch is
  `master`.
- CI (`.github/workflows/ci.yml`) builds and tests Rust and .NET 10 only and
  runs no format or lint step.

## Tooling Assumptions

| Tool | Version on the authoring machine | Use |
|---|---|---|
| rustc / cargo | 1.100.0 | Build, test, fmt, clippy |
| .NET SDK | 10.0.201 | Roslyn helper build and tests |
| Node | 22.22.2 | TypeScript helper runtime |
| pnpm | 10.31.0 | TypeScript helper install, build, check, test |
| GitHub Actions | `ubuntu-latest` | CI |

Commands are those in `CLAUDE.md` (`lint`, `build`, `test`,
`runtime_probes`). The `pnpm` parts and the fourth runtime probe fail until
Milestone 3 creates `helpers/ingest-code-ts/`; until then run the Rust and
.NET parts of each command.

Known environment issue: on the authoring machine, NuGet restore has timed
out and needed a temporary local feed. It worked normally in CI.

## Execution Preflight

- Runtime targets: Rust stable, .NET 10, Node >= 22.
- Repository state: existing, not scaffolded. Work on branches from `master`
  with pull requests; never commit feature work directly to `master`.
- Workspace format: single Cargo crate; two .NET projects without a solution
  file; the TypeScript helper is a standalone pnpm package, not a workspace.
- Scaffolding: `helpers/ingest-code-ts/` is scaffolded at the start of
  Milestone 3, not before.
- Order: Milestone 1 merges first. Capture golden C# Symbol, logical and
  Chunk ids from the existing fixtures before any Milestone 2 edit.
- First check in Milestone 2: add `tree-sitter-typescript = "=0.23.2"` and
  confirm it builds against `tree-sitter` 0.25.10. If it does not, stop and
  raise it; do not change the `tree-sitter` pin without a decision.
- Integration test gating: live helper tests run only when
  `INGEST_CODE_ROSLYN_HELPER` or `INGEST_CODE_TS_HELPER` is set; CI sets both.
  The real-repository scripts are on demand and need local clones.
- Boundaries: `src/code/` and the two helper directories are adversarial
  review triggers per `CLAUDE.md`.
- Accepted risk carried in: `AR-PDF-PAGE-MARKERS` (ignored PDF test).

## Definition of Done

- Every acceptance checkbox in ./PRD.md is ticked with evidence.
- The `CLAUDE.md` `lint`, `build` and `test` commands and all four
  `runtime_probes` pass locally and in CI.
- Existing C# tests pass, and golden C# ids are unchanged.
- `scripts/verify-stateless-navigation.py` and the new TypeScript
  real-repository script pass, with results files committed.
- `README.md` and `docs/ingest-code.md` describe both languages, Response
  Envelope version 2, and each language's limits.
- The three open engineering decisions above are closed and recorded.
- No change to `IngestCode.Roslyn` output, the Helper Protocol, or
  document-extraction behaviour.

## Readiness Assessment

```
Readiness: Ready
Ontology: Ready

Structural score: 0
Ontology contribution: 0
Composite: 0

Blocking gaps:
- None.

Recommended follow-ups:
- Choose the public TypeScript repository and commit for FR-7 during planning.
- Decide how non-per-language envelope lists show their Language.
- Verify tree-sitter-typescript 0.23.2 builds against tree-sitter 0.25.10 before other Milestone 2 work.
```

Scoring notes: all thirteen tallied sections are present and specific to
this work, and none of the nine high-risk ambiguity categories is unresolved.
The ontology has all eight categories present, 45 settled rows, 6 deferred
rows each with a re-entry condition, no unknown rows, a complete mandatory
core, and no ambiguity category firing. The three open engineering decisions
do not change the domain or the public flags, so they are noted as
follow-ups rather than scored as gaps. This score was produced by the same
session that wrote the artifact; `/spec-review-adversarial` gives an
independent read.
