# Ingest & Ingest-Code — Repository Delivery Contract

Provenance-preserving corpus aggregation (`ingest`) and exact, byte-accurate polyglot source navigation (`ingest-code`) in Rust, with optional out-of-process semantic compiler bridges (.NET 10 Roslyn for C#).

## Architectural Ground Rules

- **Source Byte Fidelity (`FR-4`):** Code indexed by `ingest-code` must never pass through Markdown normalization, whitespace stripping, or lossy chunking. Every `SourceRange` uses UTF-8 byte offsets, 1-based lines, 0-based UTF-8 byte columns, and exclusive ends matching `source[start_byte..end_byte]` verbatim.
- **Zero-LLM / Zero-Network Code Navigation (`FR-9`):** `ingest-code` syntax indexing and lookup require no LLM provider, no embeddings, no API keys, and no network calls. Missing or failing semantic helpers (such as `IngestCode.Roslyn`) must degrade gracefully to `"unavailable"` or `"incomplete"` while keeping syntax lookup 100% operational.
- **Polyglot Documentation Standard (`FR-2`):** Every Rust module (`//!`), public struct/field, enum/variant, trait, and function (`///`), and every C# type/member (`/// <summary>`) must explain design reasoning ("why", invariants, failure modes). Each module and type comment must cite `Serves FR-<n>`; members need not repeat it. Do not write guessed rationale for pre-existing logic that has no ADR: describe what the code does, and add no `[inferred]` marker in `src/` or `helpers/`.
- **Serialized Transaction Safety:** All `.ingest-code/index.sqlite` updates execute inside `BEGIN IMMEDIATE` transactions and verify pre/post input hashes before commit so concurrent edits never persist torn snapshots.

## Known Test Notes

- `tests/real_documents.rs::test_pdf_extraction_marks_page_boundaries` is tracked via `#[ignore]` because `pdf-extract 0.7` omits form-feed (`\x0C`) page separators.

## Commands
lint: cargo fmt --all -- --check && cargo clippy --locked --all-targets -- -D warnings && PATH="$HOME/.dotnet:$PATH" dotnet build helpers/IngestCode.Roslyn/IngestCode.Roslyn.csproj --no-restore -warnaserror
build: cargo build --locked --bins && PATH="$HOME/.dotnet:$PATH" dotnet build helpers/IngestCode.Roslyn/IngestCode.Roslyn.csproj --no-restore
test: INGEST_CODE_ROSLYN_HELPER="$PWD/helpers/IngestCode.Roslyn/bin/Debug/net10.0/IngestCode.Roslyn.dll" PATH="$HOME/.dotnet:$PATH" cargo test --locked && PATH="$HOME/.dotnet:$PATH" dotnet test helpers/IngestCode.Roslyn.Tests/IngestCode.Roslyn.Tests.csproj --no-restore
runtime_probes:
  - ./target/debug/ingest --version
  - ./target/debug/ingest-code --version
  - sh -c 'printf "{\"protocol_version\":99,\"root\":\".\",\"project\":null,\"configuration\":\"Debug\",\"target_framework\":null,\"files\":[]}" | PATH="$HOME/.dotnet:$PATH" dotnet helpers/IngestCode.Roslyn/bin/Debug/net10.0/IngestCode.Roslyn.dll | grep -q "\"unavailable\""'
default_branch: master
package_manager: cargo
adversarial_review: off
auto_fix_severity: high
adversarial_triggers:
  - src/code/**
  - helpers/IngestCode.Roslyn/**
