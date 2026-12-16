# Decision index

File globs mapped to the decision records that govern them. Schema:
`.claude/skills/_internal/decision-record/SKILL.md`. Machine-readable copy:
`docs/decisions/index.json`.

| Files | Decision | Subject |
|-------|----------|---------|
| `src/code/store.rs`, `src/code/**`, `src/bin/ingest-code.rs` | [20261129-0001](ingest-code-typescript-m1/0001-separate-code-index.md) | Separate Code Index at `.ingest-code/index.sqlite`, so source bytes never pass through Markdown cleanup |
| `src/code/scan.rs`, `src/code/index.rs`, `src/code/query.rs` | [20261129-0002](ingest-code-typescript-m1/0002-content-hash-freshness.md) | Content-hash freshness: SHA-256 of raw bytes, not modification times |
| `src/code/semantic.rs`, `helpers/IngestCode.Roslyn/**`, `helpers/ingest-code-ts/**` | [20261129-0003](ingest-code-typescript-m1/0003-out-of-process-helper-protocol.md) | Out-of-process Helper Protocol: versioned JSON over stdin and stdout |
| `src/code/query.rs`, `src/code/model.rs`, `scripts/verify-stateless-navigation.py` | [20261130-0001](ingest-code-typescript-m2/0001-envelope-entry-language.md) | Shared Response Envelope lists stay flat; every entry carries a `language` field in the envelope only |
| `src/code/syntax_ts.rs`, `src/code/syntax.rs`, `src/code/mod.rs` | [20261130-0002](ingest-code-typescript-m2/0002-typescript-extractor-location.md) | TypeScript extractor in `src/code/syntax_ts.rs`; the C# extractor stays in `src/code/syntax.rs` |
| `src/code/scan.rs` | [20261130-0003](ingest-code-typescript-m2/0003-scanner-directory-rules.md) | Hidden directories skipped in every mode, `packages` no longer skipped, `--include-generated` restores the generated list |
| `src/code/query.rs`, `src/code/syntax_ts.rs` | [20261130-0004](ingest-code-typescript-m2/0004-typescript-logical-id-widening.md) | Relationship queries widen a TypeScript Symbol by logical id only inside its own Source File; the C# widening crosses files |
| `src/code/syntax_ts.rs`, `tests/code_ts_syntax.rs`, `docs/prds/ingest-code-typescript/PRD.md` | [20261130-0005](ingest-code-typescript-m2/0005-typescript-local-declarations-get-no-symbol.md) | A local TypeScript declaration gets no Symbol; Task 5's list of Symbol kinds is narrowed to declarations reachable through named scopes |
| `Cargo.toml`, `Cargo.lock`, `src/code/mod.rs`, `src/code/syntax_py.rs`, `src/code/model.rs`, `src/code/index.rs`, `src/code/semantic.rs`, `src/bin/ingest-code.rs` | [20261216-0001](ingest-code-python/0001-parse-python-in-rust.md) | Parse Python offline in a dedicated Rust module |
| `src/code/syntax_py.rs`, `src/code/query.rs`, `tests/code_py_syntax.rs`, `tests/code_cli.rs` | [20261216-0002](ingest-code-python/0002-bound-python-identities.md) | Keep Python identities independent of paths and widen within one file |
| `src/code/scan.rs`, `src/code/model.rs`, `src/code/index.rs`, `tests/code_index.rs` | [20261216-0003](ingest-code-python/0003-filter-python-inputs.md) | Filter Python paths per file and hash project inputs |
| `Cargo.toml`, `Cargo.lock`, `src/code/mod.rs`, `src/code/syntax_rs.rs`, `src/code/model.rs`, `src/code/index.rs`, `src/code/semantic.rs`, `tests/code_rs_syntax.rs`, `tests/code_semantic.rs` | [20261216-0004](ingest-code-rust/0001-parse-rust-offline.md) | Parse Rust offline with bounded traversal stack use |
| `src/code/syntax_rs.rs`, `src/code/query.rs`, `src/bin/ingest-code.rs`, `tests/code_rs_syntax.rs`, `tests/code_cli.rs` | [20261216-0005](ingest-code-rust/0002-scope-rust-symbols.md) | Separate inherent methods from trait implementations |
| `src/code/model.rs`, `src/code/scan.rs`, `src/code/index.rs`, `tests/code_index.rs` | [20261216-0006](ingest-code-rust/0003-filter-rust-inputs.md) | Filter Rust build output and track Cargo inputs |
