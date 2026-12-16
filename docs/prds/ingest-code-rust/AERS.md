# AERS: Rust source navigation

## Problem Summary

Developers and agents need to inspect this Rust indexer offline. They must be able to verify source bytes and distinguish possible calls from compiler-confirmed links.

## Scope

Implement the [Rust milestone](PRD.md) in the existing library and CLI with the invoking user's permissions. Index writes only the local cache. Read commands leave it untouched. Never build the indexed crate, expand macros or execute its contents. Preserve other languages, helper contracts and document processing. No UI or styling changes apply.

## Functional Requirements

| Requirement | Observable result |
|---|---|
| FR-1 | Exact source selection, raw input hashes and atomic freshness updates |
| FR-2 | Rust docs explain decisions and failures without planning references |
| FR-3 | Named declarations have stable scoped identities |
| FR-4 | Ranges reproduce source bytes even for long and deeply nested files |
| FR-5 | Whole unowned imports and unresolved evidence support file-local queries |
| FR-9 | Offline navigation works in both Rust semantic states |

## Closed Decisions

Apply ADRs 20261216-0004 through 0006. Use tree-sitter 0.25.10 and tree-sitter-rust 0.24.2. Use the PRD's byte, identity, lexical ownership and ambiguity rules. Keep stable edge order by path, start byte, kind and target id, retaining traversal order on ties. Build one line table per buffer and descend iteratively.

Bootstrap existing SQLite tables on index. Under BEGIN IMMEDIATE replace deleted paths and state atomically after input verification. Keep stale reads available. Fail updates on invalid UTF-8 or changed inputs. Recover syntax errors with warnings and bounded full coverage. Compare hashes without clock delays. Each test owns its data.

## Open Decisions

None for M1. Compiler resolution requires a separate helper decision.

## Public API or Public Interface

Add Language::Rust and `ingest::code::syntax_rs::parse_rust(&str, &str, usize) -> anyhow::Result<ParsedFile>`. Keep existing commands and flags. Follow the [offline CLI contract](PRD.md#fr-9-navigate-offline) for selectors, pagination, context and semantic switches. Require JSON stdout with protocol_version 2, exit 0 on success, exit 2 for INVALID_ARGUMENT and exit 1 for CODE_INDEX_ERROR with error.code and nonempty error.message.

## Domain Ontology

[Feature ontology](ONTOLOGY.md)

## Data Models

- SQLite state(id=1, json) holds IndexState with schema_version 2, parser_version string, input_hashes and semantic_analyses maps. files(path PRIMARY KEY, content_hash, json) holds one ParsedFile per source. Hashes use lowercase SHA-256 hex.
- ParsedFile retains raw UTF-8 source and arrays of symbols, chunks, imports, relationships and diagnostics. Each Rust Symbol has language rust, string id, logical_id, kind, name, qualified_name and signature. SourceRange holds nonnegative integer start_byte, end_byte, start_column and end_column plus positive start_line and end_line. Every import has null symbol_id.
- Relationship requires path, range, target_name, kind call, reference or implementation, nullable source_id, null target_id and project, resolved false and reason `syntax candidate`.
- status data.analysis.rust.status is disabled or unavailable. declarations_total, relationships_total and non_call_ranges_total are zero. capabilities.languages.rust has matching semantic_status and false resolved_references, call_graph and implementations. Both helper_version fields are null. Omit both Rust keys without Rust source. Tag shared entries only in the envelope.

## Verification Matrix / Test Strategy

| Layer | Required | What must be proven | Notes |
|---|---|---|---|
| Syntax | Yes | Parser API, independent bytes and identities, depth and scaling | tests/code_rs_syntax.rs |
| Documentation | Yes | Rationale and absence of planning citations | Extractor source assertions, diff review and Clippy |
| Index | Yes | Real scan, SQLite state, freshness and counters | tests/code_index.rs |
| Semantic | Yes | Status, retry and helper isolation | tests/code_semantic.rs |
| CLI | Yes | Binary JSON, selection, counts, budgets and errors | tests/code_cli.rs |
| Regression | Yes | Existing language, document and helper suites | Repository gates |
| Browser | No | No browser interface | CLI only |

### Test Cases

Covers: FR-1 to FR-5, FR-9

| Id | Requirement | Kind | Case | Layer |
|---|---|---|---|---|
| TC-23 | FR-3 | normal | Nested inline modules expose structs, enums, traits, required and default methods, inherent and trait impl functions and async, unsafe and const free functions with exact kinds. | Syntax |
| TC-24 | FR-3 | boundary | External modules, foreign blocks, fields, variants, aliases, constants, statics, macros, lets and local function or closure items produce no Symbols. | Syntax |
| TC-25 | FR-3 | normal | Independent NUL hash vectors distinguish inherent and two trait methods on Foo, group repeated declarations in source order and separate occurrence ids across paths. | Syntax |
| TC-26 | FR-4 | normal | Stacked derive and cfg attributes, comments, pub(crate), pub and an unadorned signature yield exact slices through the final brace or semicolon. | Syntax |
| TC-27 | FR-4 | boundary | BOM, CRLF, café and a same-line emoji prefix give exact six-field coordinates and byte slices for Symbols, enclosing scopes, imports, chunks and edges. | Syntax |
| TC-28 | FR-4 | failure | Limit 3 fails, limit 4 splits safely, empty input yields no chunks and malformed input retains a valid declaration with a warning and complete fallback coverage. | Syntax |
| TC-29 | FR-5 | normal | Simple, grouped aliased, super, crate glob and public use declarations each yield one verbatim unowned import without reference edges. | Syntax |
| TC-30 | FR-5 | boundary | Oversized uses in an inline module, free function and impl method each remain one unowned import with an independently verified empty-owner id. | Syntax |
| TC-31 | FR-5 | normal | A trait bound and trait impl emit implementation targets, calls preserve paths and receivers, and reads exclude bindings, imports, macros and callee duplicates. | Syntax |
| TC-32 | FR-4 | boundary | A 2,048-line CRLF call body yields all call and read ranges at expected byte columns using one line table without prefix rescans. | Syntax |
| TC-33 | FR-4 | boundary | An expression with 1,536 nested calls returns every call and the deepest reference on the ordinary test stack. | Syntax |
| TC-34 | FR-2 | normal | Module and public parser docs explain raw bytes, candidate limits and failure behavior. | Documentation |
| TC-35 | FR-2 | boundary | A scan of new extractor comments rejects requirement citations, task numbers and inferred markers. | Documentation |
| TC-36 | FR-1 | boundary | A schema-2 snapshot with the literal pre-Rust parser stamp reads stale, reparses every source once and reuses all on the next update. | Index |
| TC-37 | FR-1 | normal | A crate under src/code alongside C#, TypeScript and Python shares one database, preserves exact Rust bytes and replaces renamed or deleted rows. | Index |
| TC-38 | FR-1 | boundary | Both generated modes yield exact source and hash sets across suffixes, hidden and ignored paths, symlinks, target parents, sibling languages and config-only trees. | Index |
| TC-39 | FR-1 | normal | Each of the four config edits alone changes exactly one freshness path and refreshes enabled analysis without reparsing unchanged sources. | Index |
| TC-40 | FR-1 | failure | An invalid UTF-8 Rust file reports its language and path and leaves the committed files and state unchanged. | Index |
| TC-41 | FR-9 | normal | Rust moves from disabled to unavailable to disabled to absent while unrelated languages retain their own analyses. | Semantic |
| TC-42 | FR-9 | failure | A supplied Rust helper never runs or produces a fingerprint even on retry, and other helper requests exclude Rust. | Semantic |
| TC-43 | FR-9 | normal | Offline four-language status, capabilities, outline, find-symbol, find-method, search and budgeted context expose exact source, hashes and imports. | CLI |
| TC-44 | FR-9 | failure | Both flag orders conflict before database creation, invalid source returns a v2 index error and requesting semantics leaves Rust navigation usable. | CLI |
| TC-45 | FR-5 | boundary | Equal Rust logical ids in two files widen only within each selected path, while a name selector returns the union. | CLI |
| TC-46 | FR-5 | normal | Unique same-file callers and references return direct candidates. With `trait C: A` in the same file, `implementations B` returns only `A` and `Foo`, and `implementations A` returns only `C`. Callees preserve both calls in `factory()()`. | CLI |
| TC-47 | FR-5 | boundary | Ambiguous, foreign, qualified and receiver targets yield no reverse match and unresolved edges never expand related context. | CLI |
| TC-48 | FR-9 | boundary | With 101 calls in `a.rs`, one in `z.rs` and malformed Rust in a third file, the language-tagged flat lists report 102 calls overall. The repository sample of 100 excludes the `z.rs` call. Selecting `z.rs` returns that exact call and a total of one. | CLI |

## Repo Starting State

The Rust 2021 package at ec3cb61 already has SQLite, clap, three grammars, two optional compiler adapters and --no-semantic. Language::from_path omits Rust. Python has its own syntax merge and reverse lookup branches. No scaffolding or migration is needed.

## Tooling Assumptions

Use stable Rust, Cargo.lock, rustfmt, Clippy, .NET SDK 10 and Python 3 for plan tooling. The pinned grammar is cached on Sherlock. Ensure build dependencies are available in fresh worktrees.

## Execution Preflight

Start on the clean feature branch. Restore with `PATH="$HOME/.dotnet:$PATH" dotnet restore helpers/IngestCode.Roslyn.Tests/IngestCode.Roslyn.Tests.csproj --locked-mode` before no-restore gates. Build Roslyn before setting INGEST_CODE_ROSLYN_HELPER per CLAUDE.md. Run Rust tests unconditionally, including under CI. Use fresh tempdirs, child-only environment changes and no shared database or fixed ports.

## Definition of Done

Pass all cases and CLAUDE.md lint, build, test and runtime probes. Review new comments, iterative traversal, coordinate lookup and offline paths. Verify unchanged helper protocols, existing languages and deterministic repeated updates.

## Readiness Assessment

Readiness: Ready
Ontology: Ready

Structural score: 0
Ontology contribution: 0
Composite: 0

Blocking gaps: None.

Recommended follow-ups: Execute the three dependent tasks in order.
