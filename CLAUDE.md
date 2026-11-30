# Ingest & Ingest-Code — Repository Delivery Contract

Provenance-preserving corpus aggregation (`ingest`) and exact, byte-accurate polyglot source navigation (`ingest-code`) in Rust, with optional out-of-process semantic compiler bridges (.NET 10 Roslyn for C# and Node/TypeScript Compiler API for TypeScript/TSX).

## Architectural Ground Rules

- **Source Byte Fidelity (`FR-4`):** Code indexed by `ingest-code` must never pass through Markdown normalization, whitespace stripping, or lossy chunking. Every `SourceRange` uses UTF-8 byte offsets, 1-based lines, 0-based UTF-8 byte columns, and exclusive ends matching `source[start_byte..end_byte]` verbatim.
- **Zero-LLM / Zero-Network Code Navigation (`FR-9`):** `ingest-code` syntax indexing and lookup require no LLM provider, no embeddings, no API keys, and no network calls. Missing or failing semantic helpers (`IngestCode.Roslyn` or `ingest-code-ts`) must degrade gracefully to `"unavailable"` or `"incomplete"` while keeping syntax lookup 100% operational.
- **Polyglot Documentation Standard (`FR-2`):** Every Rust module (`//!`), public struct/field, enum/variant, trait, and function (`///`), every C# type/member (`/// <summary>`), and every TypeScript helper module/export (`/** ... */`) must explain design reasoning ("why", invariants, failure modes). Each module and type comment must cite `Serves FR-<n>`; members need not repeat it. Do not write guessed rationale for pre-existing logic that has no ADR: describe what the code does, and add no `[inferred]` marker in `src/` or `helpers/`.
- **Serialized Transaction Safety:** All `.ingest-code/index.sqlite` updates execute inside `BEGIN IMMEDIATE` transactions and verify pre/post input hashes before commit so concurrent edits never persist torn snapshots.

## Commands
lint: cargo fmt --all -- --check && cargo clippy --locked --all-targets -- -D warnings && dotnet build helpers/IngestCode.Roslyn/IngestCode.Roslyn.csproj --no-restore -warnaserror && pnpm --dir helpers/ingest-code-ts check
build: cargo build --locked --bins && dotnet build helpers/IngestCode.Roslyn/IngestCode.Roslyn.csproj --no-restore && pnpm --dir helpers/ingest-code-ts build
test: INGEST_CODE_ROSLYN_HELPER="$PWD/helpers/IngestCode.Roslyn/bin/Debug/net10.0/IngestCode.Roslyn.dll" INGEST_CODE_TS_HELPER="$PWD/helpers/ingest-code-ts/dist/cli.mjs" cargo test --locked && dotnet test helpers/IngestCode.Roslyn.Tests/IngestCode.Roslyn.Tests.csproj --no-restore && pnpm --dir helpers/ingest-code-ts test
runtime_probes:
  - ./target/debug/ingest --version
  - ./target/debug/ingest-code --version
  - sh -c 'printf "{\"protocol_version\":99,\"root\":\".\",\"project\":null,\"configuration\":\"Debug\",\"target_framework\":null,\"files\":[]}" | dotnet helpers/IngestCode.Roslyn/bin/Debug/net10.0/IngestCode.Roslyn.dll | grep -q "\"unavailable\""'
  - sh -c 'printf "{\"protocol_version\":99,\"root\":\".\",\"project\":null,\"configuration\":\"default\",\"target_framework\":null,\"files\":[]}" | node helpers/ingest-code-ts/dist/cli.mjs | grep -q "\"unavailable\""'
default_branch: master
package_manager: cargo
minimum_grade: senior
adversarial_review: on
adversarial_triggers:
  - src/code/**
  - helpers/IngestCode.Roslyn/**
  - helpers/ingest-code-ts/**
fix_cycle_limit:
  per_finding: 3
  per_run: 20
accepted_risks:
  - id: AR-PDF-PAGE-MARKERS
    scope: tests/real_documents.rs::test_pdf_extraction_marks_page_boundaries
    reason: pdf-extract 0.7 omits form-feed (\x0C) page separators; tracked via #[ignore] acceptance test until PDF backend replacement.