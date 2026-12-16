# Ontology: ingest-code-rust
mode: feature
extends: docs/prds/ingest-code-python/ONTOLOGY.md
scope: Add Rust to the shared Source File, Symbol, Chunk, Relationship, Index State, Semantic Analysis and Response Envelope rules.
uod: Representable: Rust declarations, raw byte ranges, use statements, syntax candidates and input hashes in one repository Snapshot. / Not representable this release: compiler bindings, macro expansion, build configuration evaluation, local Symbols and history.
seeded-from-code: yes @ ec3cb61
thesis: A developer can navigate the indexer's own Rust source offline and verify every result against its bytes.
status: settled 23 · deferred 1 · unknown 0 · mandatory core: complete

Counts cover the entity, fact, transition and temporality rows. The [Python baseline](../ingest-code-python/ONTOLOGY.md) supplies unchanged rules and keys. Decision numbers use the 20261216 prefix.

## Entity Types

| Entity | Identity Key | Homonym resolution | Status | Source |
|---|---|---|---|---|
| Language | lowercase rust | One key across editions | settled | ADR 0004 |
| Source File | relative slash path in Snapshot | Cargo inputs only have hash entries | settled | ADR 0006 |
| Symbol | SHA-256(path, logical_id, decimal occurrence) | Each declaration has its own id even in a repeated group | settled | ADR 0005 |
| Chunk | SHA-256(path, owner or empty, decimal start and end bytes as separate fields, strategy) | A use inside a declaration has a separate import identity | settled | FR-5 |
| Relationship | path, range, kind and target spelling | Equal starts can have different ends | settled | FR-5 |
| Semantic Analysis | Snapshot and Language | Availability alone implies no compiler evidence | settled | F13 |

## Fact Types

| # | Verbalized Relationship / Rule | Constraints | Modality | Status | Source |
|---|---|---|---|---|---|
| F3-R | Rust accepts exact extension rs | Exclude .RS, .rs.in, .rlib and .rmeta | Hard Invariant | settled | ADR 0006 |
| F20-R | Rust skips target parents by default | include-generated restores visible eligible paths subject to ignores, hidden directories stay excluded | Business Rule | settled | ADR 0006 |
| F24-R | Index State hashes raw Cargo.toml, Cargo.lock, rust-toolchain.toml and rust-toolchain | One entry per admitted path, no Source File or Project | Hard Invariant | settled | ADR 0006 |
| F5-R | Each direct root or inline module mod with body, struct, enum, trait or fn creates one Symbol, as does each direct trait or impl fn | Kinds module, struct, enum, trait, function and method respectively. Exclude impl containers, locals, aliases, constants, statics, fields, variants and macros | Hard Invariant | settled | ADR 0005 |
| F6-R | logical_id = SHA-256("rust", kind, normalized_scope_and_name) | Use the qualified name defined below. Count occurrences per file and logical id from zero in byte order | Hard Invariant | settled | ADR 0005 |
| F9-R | Both Symbol ranges begin at the first attached outer attribute or first item token including visibility and end at the item node end | Raw UTF-8, exclusive end, BOM and CRLF counted, lines from one and byte columns from zero | Hard Invariant | settled | FR-4 |
| F21-R | Every use declaration yields one complete import Chunk | No owner even in a block or over the byte limit | Hard Invariant | settled | FR-5 |
| F10-R | Calls, value reads and trait targets yield unresolved call, reference and implementation edges | At most one source, no target id or project, reason syntax candidate | Hard Invariant | settled | FR-5 |
| F25-R | Each selected group widens only by path and logical id | Reverse candidates require one same-file group by bare name | Hard Invariant | settled | ADR 0005 |
| F13-R | Each represented Rust Language has one analysis | disabled or unavailable, no compiler facts or fingerprint | Hard Invariant | settled | ADR 0004 |
| F26-R | Response Envelope v2 labels Rust entries in all four flat lists | language = rust on the wire, helper protocol stays 1 | Hard Invariant | settled | 20261130-0001 |
| F17-R | Syntax lookup works offline in either status | No helper, credential, network, embedding or LLM required | Business Rule | settled | ADR 0004 |
| F27-R | Extraction builds one O(N) line index and uses iterative heap worklists | O(log L) per endpoint, no recursive AST descent | Hard Invariant | settled | ADR 0004 |

For F6-R join outermost through innermost inline module identifiers and the leaf with `::`. Insert one segment immediately before a method name. Use the trait identifier for a trait declaration, `impl<T>` for an inherent impl on T and `impl<T as B>` for an impl of B on T. Substitute the full receiver and trait token sequences, including paths and generic arguments. Concatenate token spellings without comments or intervening whitespace, preserving literal contents and the fixed spaces around `as`. Preserve raw identifiers, Unicode and case. Omit file, crate inference, impl parameter declarations, where clauses and function signatures. All identity hashes use UTF-8 fields joined by one NUL with no trailing NUL and lowercase hexadecimal output.

## Lifecycles

### Rust Semantic Analysis — Total: yes

| From | Event | To | Guard | Status |
|---|---|---|---|---|
| any including absent | commit | absent | no Rust source | settled |
| any including absent | commit | disabled | Rust present, default or --no-semantic | settled |
| any including absent | commit | unavailable | Rust present, --semantic | settled |

Reads and failed updates preserve the previous state. F19 requires equal input maps before commit.

## Temporality

| Fact / attribute | Instant or interval | Correction vs supersession distinguishable | Status |
|---|---|---|---|
| All Rust facts, hashes and status | Snapshot at commit, served until atomic replacement even when stale | No. Retain only the current snapshot | settled |

## Deferred (with re-entry condition)

| Item | Category | Re-entry condition |
|---|---|---|
| Compiler-confirmed Rust relationships | Relationships | A later milestone approves a Rust Semantic Helper |

## Unknown

None.

## Extension Log

| Date | Change | Class | Result |
|---|---|---|---|
| 2026-12-16 | Admit a fourth Language and its syntax rules | addition | Preserve all three existing languages, keys, constraints and history policy |
