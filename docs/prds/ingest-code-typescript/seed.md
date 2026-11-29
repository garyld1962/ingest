# Seed Specification: Ingest & Ingest-Code — Savviety Paradigm Alignment & Polyglot TypeScript/TSX Support

**Target Repository:** `garyld1962/ingest` (post-merge of `feat/ingest-code-csharp`)
**Workflow Entry Point:** `/prd-create --seed docs/prds/ingest-code-typescript/seed.md` (followed by `/prd-validate` -> `/execute-prd` -> `/execute-plan`)
**Date:** 2026-11-29
**Owner:** Gary Davidson

## 1. Thesis & Strategic Intent

**`ingest-code`** is for developers and governed AI coding agents who need exact, provenance-backed source navigation without burning context windows on raw file dumps or trusting lossy vector embeddings — unlike RAG code chunkers that mangle syntax with Markdown cleaners, `ingest-code` combines deterministic `tree-sitter` syntax indexing with optional out-of-process compiler bridges so agents retrieve exact declarations, overload-disambiguated call graphs, and token-budgeted slices backed by cryptographic file hashes.

Together with **`savviety-instinct`**, this repository forms the second pillar of the *Architect in the Room* open-source showcase:

- **`savviety-instinct`** diagnoses **Zombie Code** and structural comprehension rot.
- **`ingest` / `ingest-code`** demonstrates how an architected Rust + polyglot compiler tool gives AI agents exact, bounded, byte-verified context across **C#** and **TypeScript/TSX** repositories.

This work executes in two sequential phases:

1. **Savviety Skills Paradigm Alignment (Turn `WARN` into `PASS`):** Clear the 10 pre-existing Clippy/rustfmt blockers left untouched during the C# PR, add root `CLAUDE.md` + `docs/decisions/` ADRs, and bring Rust (`src/`), C# (`helpers/IngestCode.Roslyn/`), and documentation into full compliance with `domain-review/standards/{rust,csharp,typescript}.md` (`Serves FR-<n>` + `[inferred]` honesty markers).
2. **Polyglot Generalization + TypeScript/TSX Support:** Refactor C#-specific seams in `src/code/` into a clean multi-language architecture, add `tree-sitter-typescript` (`.ts`, `.tsx`, `.mts`, `.cts`) syntax indexing, and ship an optional TypeScript semantic helper (`helpers/ingest-code-ts/`) speaking the exact same `protocol_version: 1` stdin/stdout JSON contract as `IngestCode.Roslyn`.

## 2. Current Codebase Baseline (Post-C# PR Ground Truth)

Agents seeding the PRD should verify these grounded facts directly in the repository:

- **Workspace & Binaries:** Rust 2021 crate exporting `ingest` lib plus two binaries: `ingest` (document corpus: Markdown, plain text, PDF, DOCX) and `ingest-code` (`src/bin/ingest-code.rs` + `src/code/`).
- **Pinned Tree-Sitter Stack:** `tree-sitter = "=0.25.10"`, `tree-sitter-language = "0.1.8"`, `tree-sitter-c-sharp = "=0.23.5"`.
- **Existing C# Semantic Bridge:** `helpers/IngestCode.Roslyn/` (.NET 10, `Microsoft.CodeAnalysis.*` 5.0.0) invoked over stdin/stdout JSON (`protocol_version = 1`, 64 MiB stdout cap, `kill_on_drop` timeout, SHA-256 content-hash verification, UTF-8 BOM byte-offset compensation, `nameof` `non_call_ranges` filtering, and transitive interface/override resolution).
- **Known Baseline Issues Recorded in `docs/ingest-code-execution.md`:**
  1. Repo-wide `cargo fmt --check` and `cargo clippy --locked --all-targets -- -D warnings` currently fail with 10 legacy diagnostics in `src/markdown.rs`, `src/merkle.rs`, `src/output.rs`, and `src/walk.rs`.
  2. `src/code/{index,scan,syntax,semantic,model}.rs` hardcode C#-specific assumptions (`parse_csharp`, `is_cs`, single `helper: Option<String>` in `IndexSettings`, single `PARSER_VERSION` string).
  3. Rust and C# files lack Savviety-compliant reasoning docstrings (`//!`, `///`) and `FR-<n>` / ADR citations.
  4. `tests/real_documents.rs::test_pdf_extraction_marks_page_boundaries` is `#[ignore]`d due to `pdf-extract` 0.7 lacking `\x0C` page markers.

## 3. Core Domain Vocabulary (Seed for `ONTOLOGY.md` & `UBIQUITOUS_LANGUAGE.md`)

- **Source Snapshot (`.ingest-code/index.sqlite`):** A transactional SQLite store holding verbatim UTF-8 source files, extracted `Symbol`s, byte-sliced `Chunk`s, `input_hashes`, and per-language `SemanticAnalysis` records.
- **Provisional Syntax Identity (`logical_id`):** Deterministic hash of `(language, kind, normalized_scope, arity, normalized_parameter_key)` grouping partial declarations or overloaded TypeScript signatures with their implementation while keeping distinct C# overloads separate.
- **Semantic Helper (`LanguageHelper`):** An out-of-process compiler adapter (`IngestCode.Roslyn` for C#, `ingest-code-ts` for TypeScript/TSX) accepting a `protocol_version: 1` JSON request on `stdin` and emitting resolved `SemanticDeclaration`s, `Edge`s (`call`, `reference`, `implementation`), `NonCallRange`s, and `Diagnostic`s on `stdout`.
- **ByteRange:** A 6-tuple `(start_byte, end_byte, start_line, end_line, start_column, end_column)` measured strictly in raw file UTF-8 bytes (including any leading UTF-8 BOM), never UTF-16 code units.
- **Non-Call Range:** Call-shaped syntax (`nameof(X)` in C#; `typeof fn(...)` or type-only `import("pkg")` expressions in TypeScript) proven by the semantic compiler to have zero runtime callee so syntax-candidate edges are suppressed.

## 4. Functional Requirements Seed (`FR-1` to `FR-9`)

### Milestone 1: Savviety Paradigm Alignment & Green Repo Baseline

- **FR-1 (Zero-Warning Workspace & Delivery Contract):** Resolve all 10 pre-existing Clippy warnings and `rustfmt` diffs across `src/markdown.rs`, `src/merkle.rs`, `src/output.rs`, `src/walk.rs`, and `tests/` without altering document-extraction behavior (verified by `tests/real_documents.rs` checksums). Install root `CLAUDE.md` and extract core architectural decisions (separate code SQLite store, byte-hash freshness over mtime, out-of-process compiler protocol) into `docs/decisions/` with `docs/decisions/INDEX.md`.
- **FR-2 (Savviety Documentation Standard & `[inferred]` Honesty Backfill):** Add reasoning-first documentation across `src/code/*.rs`, `src/bin/ingest-code.rs`, `helpers/IngestCode.Roslyn/Program.cs`, and touched `src/*.rs` files per `rust.md` and `csharp.md`:
  - Explain invariants, failure modes, and tradeoffs rather than restating identifiers.
  - Cite `Serves FR-<n>` and relevant ADRs.
  - Prefix retrofitted rationale on pre-existing document-pipeline modules with `[inferred]`.

### Milestone 2: Polyglot Refactor & TypeScript/TSX Syntax Indexing

- **FR-3 (Multi-Language Scanner, Settings & Cache Identity):** Generalize `src/code/{model,scan,index,semantic}.rs` from C#-only to language-keyed dispatch (`csharp`, `typescript`, `tsx`):
  - Track TypeScript project configuration inputs (`tsconfig.json`, `tsconfig.*.json`, `package.json`, `pnpm-lock.yaml`, `package-lock.json`) in `Scan.inputs` alongside `.csproj`/`.sln`.
  - Exclude generated/vendor TypeScript artifacts by default (`node_modules/`, `.next/`, `dist/`, `build/`, `coverage/`, `.turbo/`, `*.d.ts`, `*.min.js`) unless `--include-generated` is set.
  - Support per-language helper paths (`--helper` / `--csharp-helper` and `--ts-helper`, or language-keyed `BTreeMap<String, String>` in `IndexSettings` with backwards-compatible CLI flags) and composite `PARSER_VERSION` covering both grammars so mixed C# + TypeScript repositories coexist in a single `.ingest-code/index.sqlite` index.
- **FR-4 (Source Byte Fidelity & TypeScript/TSX Tree-Sitter Syntax Extractor):** Add `tree-sitter-typescript = "=0.23.2"` to `Cargo.toml` (`LANGUAGE_TYPESCRIPT` for `.ts`, `.mts`, `.cts`; `LANGUAGE_TSX` for `.tsx`) and implement `src/code/syntax_ts.rs` (or `src/code/syntax/typescript.rs`):
  - Extract `class_declaration`, `abstract_class_declaration`, `interface_declaration`, `type_alias_declaration`, `enum_declaration`, `namespace`/`internal_module`, `function_declaration`, `generator_function_declaration`, `method_definition`, `public_field_definition` arrow methods, and top-level/exported `lexical_declaration` arrow/function values (e.g., `export const Handler = async (...) => {}`).
  - Group TypeScript overload `function_signature` declarations with their implementation under a shared `logical_id` while preserving each signature range.
  - Attach leading JSDoc/TSDoc `/** ... */` comments (`documentation` + `source_range`), extract ESM `import_statement` chunks into `ParsedFile.imports`, record provisional call/new `Relationship` candidates (`call_expression`, `new_expression`), and split oversized functions on statement boundaries while preserving byte-exact slices (`chunk.text == &source[range.start_byte..range.end_byte]`) with zero Markdown normalization.

### Milestone 3: Optional TypeScript Semantic Bridge & Real-Repo Verification

- **FR-5 (`helpers/ingest-code-ts/` Semantic Helper on Protocol v1):** Implement a deterministic, zero-network TypeScript semantic helper under `helpers/ingest-code-ts/` speaking the **exact** `protocol_version: 1` stdin/stdout JSON schema validated by `src/code/semantic.rs::validate_response`:
  - **2026 TypeScript 7 Compatibility Note:** Because `typescript@7.0.x` on npm ships the native Go `tsc` binary without the legacy Node JavaScript programmatic API (while TypeScript 7.1's new `typescript/sync` client is still in beta), pin `@typescript/typescript6` (`^6.0.2`, or `typescript@^5.9`) inside `helpers/ingest-code-ts/package.json` so `ts.createProgram` and `ts.TypeChecker` run deterministically on Node without crashing under global TS7 installs.
  - Convert TypeScript UTF-16 `TextSpan` offsets (and strip/compensate any 3-byte `\uFEFF` UTF-8 BOM) into exact UTF-8 `ByteRange` coordinates so `validate_response` passes byte-boundary assertions on Unicode/emoji/JSX files.
  - Resolve cross-file ESM imports, `tsconfig.json` `paths` aliases, overloaded call targets, `class ... implements Interface` and `extends` method overrides (`implementation` edges), and record type-only `typeof fn` / `import type` expressions in `non_call_ranges`.
- **FR-6 (Polyglot & Mixed-Repo Integration Suite):** Add `tests/code_ts_syntax.rs`, `tests/code_ts_semantic.rs`, and a mixed `.cs` + `.tsx` repository integration test verifying:
  - Exact UTF-8 byte ranges across multi-byte Unicode, CRLF, BOM, and JSX elements.
  - Context token budgeting (`ingest-code context <Symbol> --related --budget <N>`) across TypeScript modules.
- **FR-7 (Real-World Validation Script — Dogfood on Commonplace or TypeScript Fixture):** Mirror `scripts/verify-stateless-navigation.py` with a repeatable verification check against a real multi-package TypeScript workspace (`packages/model` style `tsconfig` project references) proving zero unresolved internal edges on clean code and sub-budget `context` responses.
- **FR-8 (Updated CLI & Architecture Docs):** Update `README.md` and `docs/ingest-code.md` with polyglot C# + TypeScript usage, helper setup, and honest capability boundaries, updating GitHub Actions `.github/workflows/ci.yml` to build and test Rust + .NET 10 + Node (`pnpm`) in locked mode.
- **FR-9 (Zero-LLM / Zero-Network Code Navigation & Graceful Helper Fallback):** Syntax indexing and lookup across C# and TypeScript must require zero network access, zero API keys, and zero embedding providers; missing, crashing, or timing-out semantic helpers (`IngestCode.Roslyn` or `ingest-code-ts`) must degrade cleanly to `"unavailable"` or `"incomplete"` while preserving full syntax lookup and provenance integrity.

## 5. Crucial 2026 Pitfall Caught Up Front (For `/prd-validate`)

- **Do NOT use bare `"typescript": "latest"` in `helpers/ingest-code-ts`:** On npm as of late 2026, `typescript` (`7.0.2`) is the Go native compiler binary ("Corsa") and removed the classic JS `import ts from "typescript"; ts.createProgram(...)` library API (with `typescript/sync` arriving in 7.1 beta). Pinning `"typescript": "npm:@typescript/typescript6@^6.0.2"` (or `"5.9.x"`) inside `helpers/ingest-code-ts/package.json` avoids an immediate agent rabbit-hole during implementation.

## 6. Open Decisions to Confirm in `/prd-validate`

1. **CLI Helper Flag Ergonomics (`FR-3`):** Prefer explicit per-language flags (`--csharp-helper <dll>` and `--ts-helper <mjs>`, keeping `--helper` as a backwards-compatible alias for `--csharp-helper`), or a repeatable `--helper csharp=<path> --helper typescript=<path>` flag? *(Recommended: keep `--helper` as alias for `--csharp-helper` so `scripts/verify-stateless-navigation.py` and existing tests keep working untouched, and add `--ts-helper`.)*
2. **JavaScript (`.js` / `.jsx`) Files in TypeScript Repos:** Keep `ingest-code` strictly typed-source first (`.cs`, `.ts`, `.tsx`, `.mts`, `.cts`) for this release, or opt in `.js`/`.jsx` when `allowJs` is enabled? *(Recommended: strictly `.cs` + `.ts`/`.tsx`/`.mts`/`.cts` first, matching `savviety-instinct`.)*