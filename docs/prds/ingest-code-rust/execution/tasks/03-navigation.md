---
task: 3
title: Navigate four languages offline through the CLI (v3)
depends_on: [2]
write_scope:
  - src/code/query.rs
  - src/bin/ingest-code.rs
  - tests/code_cli.rs
test_cases: [TC-43, TC-44, TC-45, TC-46, TC-47, TC-48]
lane: deep
lane_reason: Clause 1 applies because src/code/query.rs matches the src/code/** adversarial trigger.
milestone_end: true
---

Use the indexed Rust language and status from the preceding slice. Update explicit top-level and index help and semantic help. Keep existing --semantic and --no-semantic conflict handling in clap before run. Keep helper and project maps limited to C# and TypeScript. Use find-symbol for symbol lookup and the envelope for capabilities. Add no flags or commands.

Extend Snapshot::relationships' Python bypass to Rust so path/start suppression cannot drop nested edges. Preserve stable sorting and existing compiler suppression. Reuse logical_group's non-C# path key. In related generalize python_targets to include Rust. For callers, references and implementations require the requested kind and exact bare spelling of one selected logical group in that file, checking ambiguity against all Symbols even for id selectors. Keep resolved target matches, C# partials and semantic widening. Follow source_id for callees. Never promote candidates to resolved links or traverse them for inheritance or related context.

Use run_offline with provider variables removed. Inspect for network or model dependencies. Seed separate four-language fixtures and preserve existing language-set assertions. Assert all four language keys explicitly. Avoid the two-language language_of test helper, which labels every non-C# path as TypeScript. Include a realistic src/code module tree with BOM, CRLF, Unicode and an impl method containing a local import. Check status data.analysis.rust and capabilities.languages.rust agree, helper_version null, three compiler totals zero and resolved_references, call_graph and implementations false. Test default, explicit disable, rust-adapter warning under --semantic, deletion of last Rust source and both conflict orders (exit 2 INVALID_ARGUMENT before writes). Invalid UTF-8 exits 1 CODE_INDEX_ERROR. Assert protocol_version 2 on errors and success.

Check exact paths, byte slices, hashes, pages, large context with imports and small serialized budget with explicit omission or UTF-8-safe shortening. Check projects, diagnostics, unresolved_relationships and semantic_declarations stay flat with language on each entry, no fabricated Rust projects or semantic declarations. Use 101 calls outside a selected file and one selected call, plus a separate malformed file. Use empty arguments and no extra reads. With 102 calls total, assert a repository sample of 100 and a selected sample and selected total of one. Verify diagnostics separately.

Give two same-file cfg variants of run distinct callees and another run in b.rs a third callee. Compare each occurrence id with the name union. Exercise trait A: B, impl B for Foo, two traits defining the same method, ambiguous bare calls, other::run(), obj.run(), a foreign-only target, value reads and factory()(). Verify source and target fields, distinct end bytes and no transitive candidate matches.

### Required tests

- TC-43 (CLI) Offline four-language status, capabilities, outline, find-symbol, find-method, search and budgeted context expose exact source, hashes and imports.
- TC-44 (CLI) Both flag orders conflict before database creation, invalid source returns a v2 index error and requesting semantics leaves Rust navigation usable.
- TC-45 (CLI) Equal Rust logical ids in two files widen only within each selected path, while a name selector returns the union.
- TC-46 (CLI) Unique same-file callers, references and implementations return direct candidates and callees preserve both calls in factory()().
- TC-47 (CLI) Ambiguous, foreign, qualified and receiver targets yield no reverse match and unresolved edges never expand related context.
- TC-48 (CLI) Malformed Rust alongside more than 100 candidates exposes language-tagged flat lists with exact repository and selection totals before sampling.

**Acceptance:**
- `cargo test --locked --test code_cli` exits 0
- `cargo test --locked --test code_rs_syntax --test code_index --test code_semantic --test code_syntax --test code_ts_syntax --test code_py_syntax` exits 0
