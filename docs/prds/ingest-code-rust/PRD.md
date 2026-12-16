# Rust source navigation, milestone 1

## Problem and outcome

At `ec3cb61`, developers can use ingest-code on C#, TypeScript and Python but cannot navigate the indexer's own Rust files. A developer or coding agent should be able to locate a method, inspect the exact source and trace possible calls offline. Every link must show whether a compiler confirmed it.

## Scope

Extend the existing library and CLI under the [feature ontology](ONTOLOGY.md). Keep one SQLite snapshot per canonical repository. Preserve existing language behavior, the document pipeline, storage schema 2, Response Envelope v2 and Helper Protocol v1. Exclude rust-analyzer, Cargo execution, macro expansion, cfg evaluation, module resolution, type inference and UI work.

## Functional requirements

### FR-1. Select Rust inputs and refresh the index

Follow the [scanner decision](../../decisions/ingest-code-rust/0003-filter-rust-inputs.md). Match the exact lowercase extension `rs`. Reject .RS, .rlib, .rmeta and .rs.in. At every depth hash raw bytes of exact Cargo.toml, Cargo.lock, rust-toolchain.toml and rust-toolchain as inputs only. Skip Rust sources and inputs with a relative parent component equal to target by default. Keep other languages under that parent. Preserve common exclusions, ignore rules, symlink handling and the hidden-source policy. `--include-generated` restores eligible generated files including those under target, never hidden descendant directories or ignored paths.

Append `+ingest-code-rust-v1/rust-0.24.2` to model.rs PARSER_VERSION used by index.rs. A mismatch makes reads stale and the next update reparses all sources once. Under equal root, settings and versions reuse unchanged SHA-256 source hashes. Delete missing paths, handle renames as removal and insertion, and refresh enabled analyses on input changes even when all sources are reusable. Under the existing writer lock verify the second scan matches before committing files and state together. Invalid UTF-8 source fails with language and path. Failed updates preserve the previous snapshot.

### FR-2. Explain invariants in Rust documentation

Write `//!` module docs and `///` docs for public types, fields, variants, traits and functions. Explain the design, invariants and failure modes. Keep requirement IDs, plan numbers and inferred markers out of new or edited comments. Use explicit clap help.

### FR-3. Identify direct declarations

Follow the [parser](../../decisions/ingest-code-rust/0001-parse-rust-offline.md) and [identity](../../decisions/ingest-code-rust/0002-scope-rust-symbols.md) decisions. Export `ingest::code::syntax_rs::parse_rust(path: &str, source: &str, max_bytes: usize) -> anyhow::Result<ParsedFile>`. Pin `tree-sitter-rust = "=0.24.2"` alongside tree-sitter 0.25.10.

Emit one Symbol per direct file or inline module item listed in F5-R. Map inline mod to module, struct to struct, enum to enum, trait to trait and free fn to function. Include async, unsafe, const and extern functions with bodies. Map direct trait signatures and defaults and direct impl functions with or without self to method. Include attributed declarations regardless of cfg. Skip external mod declarations, foreign blocks, impl containers, type aliases, const and static items, fields, variants, macro definitions and invocations, bindings and declarations inside functions, blocks or closures.

Set language to rust, partial to false and documentation to the empty string. Store exact leaf spelling and outermost-first enclosing module, trait and impl contexts with signature and range. An impl context has kind impl and uses its F6-R segment without a method leaf. Only enclosing Symbols supply additional context chunks.

Use F6-R verbatim. For example, `m::n::Foo`, `m::n::Bar::run`, `m::n::impl<Foo>::run` and `m::n::impl<Foo as Bar>::run` are distinct qualified names. Hash UTF-8 with single NUL separators and no terminator, rendering digests as lowercase hex.

```text
logical_id = SHA-256("rust" + NUL + kind + NUL + qualified_name)
id = SHA-256(relative_slash_path + NUL + logical_id + NUL + decimal_occurrence)
```

Start each file's counter for each logical id at zero in source order. Spelling-based groups can differ for aliases and coincide across mutually exclusive cfg branches.

### FR-4. Preserve bytes and bound traversal costs

Parse original UTF-8. For every range use exclusive byte ends at character boundaries, one-based lines and zero-based byte columns. Count BOM bytes and retain CRLF. Build one O(N) table of zero and every byte after LF. Use partition_point for O(log L) lookup per endpoint across L lines. Never rescan prefixes per relationship. Use heap-backed iterative Vec worklists throughout, including nested scopes, token collection, split discovery and expression traversal.

For both source_range and declaration_range include the maximal preceding run of outer attribute siblings, skipping intervening comments and whitespace. Start at its first # or the item's first token including visibility or modifiers. Exclude preceding comments, indentation and inner attributes. End after the closing brace or terminating semicolon, excluding trailing trivia. Signature uses the same start through the opening body brace, or the entire declaration for semicolon forms.

Every chunk text equals `source[start_byte..end_byte]`. Use symbol chunks for functions, methods, structs and enums. For modules and traits emit type_header through the opening brace and type_context for remaining gaps around indexed children. Hash chunks per the ontology. Reject limits below four and propagate grammar or missing-tree errors. Split oversized ordinary chunks at the last fitting statement or item end (syntax_split), otherwise at the last fitting character boundary (text_split). Cover nonempty declaration-free files with file chunks. Empty input produces none. For syntax errors keep recoverable facts and imports, emit a tree-sitter warning and add complete bounded syntax_error_fallback coverage retaining that label.

### FR-5. Keep imports and unresolved evidence distinct

Store each use_declaration in ParsedFile.imports as one separate import chunk from visibility or use through semicolon, excluding attributes. Preserve grouping, aliases, relative paths, globs and internal whitespace. Always set `symbol_id = None`, even inside inline modules, functions, methods and nested blocks. Ignore max_bytes for these chunks. Overlap with ordinary source chunks is intentional.

Emit Relationships with `resolved = false`, `target_id = None`, `project = None` and `reason = "syntax candidate"`. Use the nearest indexed lexical owner or null. For an impl trait target use the same-file struct or enum in the same inline module when the receiver is a simple identifier with one declaration, otherwise null. Never infer the trait binding.

- A call covers the full call expression and names its exact callee expression, including path, receiver or generic arguments. Keep nested calls and argument reads. Skip macro invocations and token trees entirely.
- An implementation covers and names the trait operand of a trait impl or each direct trait supertrait bound, excluding lifetime bounds. The derived trait owns its bounds. Inherent impls emit no implementation edge.
- A reference covers a bare identifier or maximal scoped path in value position. Visit receiver expressions and arguments, excluding plain callee names, field labels, declarations, patterns, imports, types, attributes, assignment destinations and already counted trait targets. Emit no component duplicates.

Preserve each Rust edge even at equal start offsets. Widen each selected Symbol by path and logical id. Callees follow source_id. Callers, references and implementations admit direct unresolved matches only by exact bare target_name against a selected, unique same-file logical group of that simple name. Reject qualified, receiver, cross-file and ambiguous matches. A name selector can select multiple files independently. Never resolve or transitively follow candidates. Keep related context expansion limited to resolved edges and existing test heuristics. Shadowing can still produce false positives.

### FR-9. Navigate offline

Run `ingest-code --root DIR index` then status, outline, find-symbol, find-method, search, callees, callers, references, implementations or context. Use existing selector, path, signature and paging rules. Cap list pages at 1,000. Context prioritizes declarations, then imports and enclosing Symbols within the serialized token budget. Report omissions and shorten returned text only on UTF-8 boundaries. Stored imports remain whole.

Syntax needs no network, LLM, embeddings, credentials, project build or helper. Default index and --no-semantic disable analysis. With --semantic Rust reports unavailable and one rust-adapter warning, including on retry. Never launch or fingerprint a Rust helper. Keep C# and TypeScript adapters isolated. Remove Rust analysis and capabilities with the last Rust source.

Return protocol_version 2 and exit 0 on success. Expose capabilities in the envelope, symbol lookup via find-symbol. Tag every Rust entry in the flat projects, diagnostics, unresolved_relationships and semantic_declarations lists with `"language":"rust"`. Rust contributes no projects or semantic declarations. Preserve provenance, totals and 100-entry diagnostic and unresolved samples. Conflicting semantic flags fail before writes with exit 2 and INVALID_ARGUMENT. Index failures return exit 1 and CODE_INDEX_ERROR. Both use the v2 error object.

## Acceptance criteria

Pass all [verification cases](AERS.md#test-cases) and repository lint, build, test and runtime probes. Verify byte fidelity from a realistic Rust crate alongside the three existing languages in one .ingest-code/index.sqlite.
