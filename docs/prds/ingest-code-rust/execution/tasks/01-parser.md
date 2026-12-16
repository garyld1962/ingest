---
task: 1
title: Parse Rust buffers and invalidate older snapshots (v1)
depends_on: []
write_scope:
  - Cargo.toml
  - Cargo.lock
  - src/code/mod.rs
  - src/code/syntax_rs.rs
  - src/code/model.rs
  - src/code/index.rs
  - tests/code_rs_syntax.rs
  - tests/code_index.rs
test_cases: [TC-23, TC-24, TC-25, TC-26, TC-27, TC-28, TC-29, TC-30, TC-31, TC-32, TC-33, TC-34, TC-35, TC-36]
lane: deep
lane_reason: Clause 1 applies because src/code/mod.rs matches the src/code/** adversarial trigger.
milestone_end: false
---

Pin tree-sitter-rust = "=0.24.2" without changing tree-sitter 0.25.10 or existing grammar pins. Resolve Cargo.lock with cargo build --offline before locked checks and review the dependency diff. Export syntax_rs from mod.rs. Use tree_sitter_rust::LANGUAGE and pub fn parse_rust(path: &str, source: &str, max_bytes: usize) -> anyhow::Result<ParsedFile>. Set language via the string "rust" until dispatch lands.

Append +ingest-code-rust-v1/rust-0.24.2 to PARSER_VERSION in model.rs. Keep index.rs freshness, invalidation and state writes on this single constant and document the one-time reparse there. Keep schema 2. Extend the exact expected suffix in test_tc_14_pre_python_stamp_invalidates_once without changing its old fixture. Independently seed only $.parser_version with the literal ingest-code-csharp-v1+ingest-code-typescript-v1/tree-sitter-0.25.10/c-sharp-0.23.5/typescript-0.23.2+ingest-code-python-v1/python-0.25.0 on a mixed existing-language snapshot. Check stale, invalidated, parsed, reused and deleted counts then a fresh unchanged run.

Mirror syntax_py.rs line_starts once per file in O(N), starting at zero and adding offsets after LF. Use partition_point for both endpoints in O(log L), never SourceRange::new or prefix scans in extraction. Preserve raw bytes, content hash, exclusive ends, one-based lines and zero-based byte columns. Use explicit heap Vec worklists for all AST passes including split ends, tokens, declarations and reads. Push children in reverse for source order. Verify the large fixture with precomputed line offsets and a multibyte prefix per call. Check the innermost byte slice without enlarging the stack. Review worklists and lookup complexity directly, without timing thresholds.

Visit only direct source_file and inline mod declaration lists for module, struct, enum, trait and function Symbols. Include modified free functions and direct trait and impl method items including function_signature_item and associated functions. Record enclosing module, trait and impl contexts outermost first, partial=false and documentation empty. Join module identifiers and leaf with ::. Insert the trait identifier, impl<Foo> or impl<Foo as Bar> before method leaves. Preserve full receiver and trait token spellings including generic arguments, remove trivia outside literals and retain the fixed spaces around as. Omit impl parameter declarations, where clauses, parameters and file paths. Hash rust, kind, qualified_name then separately path, logical hex, zero-based decimal occurrence per file and group. Use UTF-8 fields separated by single NUL bytes without a terminator and lowercase SHA-256 hex. Test with independent sha2 vectors including m::n::impl<Foo as Bar>::run.

Collect preceding outer attribute siblings across comments, stopping at another item or inner attribute. Both ranges begin at the first attached # or first item token including visibility and end at node end. Signature ends just after the opening body brace or terminating semicolon. Use symbol chunks for leaf items, type_header and type_context gaps for modules and traits. Use file coverage for nonempty declaration-free input. Split at fitting statement or item ends then character boundaries with syntax_split or text_split. Preserve recoverable results on errors with a tree-sitter warning and complete syntax_error_fallback pieces. Propagate grammar and missing-tree failures. Verify coordinates independently from raw prefixes on small fixtures. Assert each chunk equals its original slice and all split pieces together reproduce the covered bytes. Reject max_bytes below four. Use no chunks for empty input.

Store every use_declaration from visibility or use through semicolon as one separate import in imports, always symbol_id = None even inside blocks and above max_bytes. Hash path, owner id or empty string, decimal start, decimal end and strategy with the same NUL convention. Test use foo::bar;, use foo::{a, b as c};, use super::x;, use crate::code::model::*; and pub use foo::x; plus oversized locals. Check actual slices and hashes.

Keep resolved=false, target_id=None, project=None and reason "syntax candidate". Use the nearest indexed owner or null except for trait impl edges. An inherent impl contributes no implementation edge. The derived trait owns each direct supertrait edge. For those use the unique same-module struct or enum for a simple receiver in this file, else null. Emit implementation for the trait operand and direct supertrait targets excluding lifetimes. Use full call ranges and exact callee text. Traverse nested calls, receivers and arguments. Reference maximal value paths or bare reads only. Skip binding and assignment destinations, labels, plain callee names, types, attributes, imports and macro token trees. Check counts and negative sites, including qualified paths.

Use include_str! to check the new module and parser docs, including errors. Inspect comment lines for forbidden citations without embedding those citations in comments.

### Required tests

- TC-23 (Syntax) Nested inline modules expose structs, enums, traits, required and default methods, inherent and trait impl functions and async, unsafe and const free functions with exact kinds.
- TC-24 (Syntax) External modules, foreign blocks, fields, variants, aliases, constants, statics, macros, lets and local function or closure items produce no Symbols.
- TC-25 (Syntax) Independent NUL hash vectors distinguish inherent and two trait methods on Foo, group repeated declarations in source order and separate occurrence ids across paths.
- TC-26 (Syntax) Stacked derive and cfg attributes, comments, pub(crate), pub and an unadorned signature yield exact slices through the final brace or semicolon.
- TC-27 (Syntax) BOM, CRLF, café and a same-line emoji prefix give exact six-field coordinates and byte slices for Symbols, enclosing scopes, imports, chunks and edges.
- TC-28 (Syntax) Limit 3 fails, limit 4 splits safely, empty input yields no chunks and malformed input retains a valid declaration with a warning and complete fallback coverage.
- TC-29 (Syntax) Simple, grouped aliased, super, crate glob and public use declarations each yield one verbatim unowned import without reference edges.
- TC-30 (Syntax) Oversized uses in an inline module, free function and impl method each remain one unowned import with an independently verified empty-owner id.
- TC-31 (Syntax) A trait bound and trait impl emit implementation targets, calls preserve paths and receivers, and reads exclude bindings, imports, macros and callee duplicates.
- TC-32 (Syntax) A 2,048-line CRLF call body yields all call and read ranges at expected byte columns using one line table without prefix rescans.
- TC-33 (Syntax) An expression with 1,536 nested calls returns every call and the deepest reference on the ordinary test stack.
- TC-34 (Documentation) Module and public parser docs explain raw bytes, candidate limits and failure behavior.
- TC-35 (Documentation) A scan of new extractor comments rejects requirement citations, task numbers and inferred markers.
- TC-36 (Index) A schema-2 snapshot with the literal pre-Rust parser stamp reads stale, reparses every source once and reuses all on the next update.

**Acceptance:**
- `cargo tree --locked --offline -i tree-sitter-rust@0.24.2` exits 0
- `cargo test --locked --test code_rs_syntax --test code_index` exits 0
- `cargo test --locked --test code_syntax --test code_ts_syntax --test code_py_syntax` exits 0
