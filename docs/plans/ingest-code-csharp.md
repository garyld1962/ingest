# C# first release of ingest-code

## Goal and requirements

Implement the user's September 30, 2026 request and the selected direction in
`.lavish/ingest-code-proposal.html`: a separate Rust executable sharing the
existing ingest library, Tree-sitter syntax analysis, and an optional .NET Roslyn
helper. Planning, implementation, and local validation are authorized. Keep all
changes local; do not commit, push, publish, or deploy.

## Current state

The package already exports a library. `src/extract/cache.rs` provides SHA-256
hashing, `src/tokens.rs` provides approximate token sizing, and `ignore` and
`rusqlite` are existing dependencies. The document walker extracts PDFs and DOCX
and the vector store cleans Markdown; neither belongs in the code source path.
The Merkle implementation caches by modification time, so code freshness will
instead compare actual bytes. No code parser or semantic adapter exists.

Preserve the existing modification to `src/extract/docx.rs`, the untracked
document fixtures and `tests/real_documents.rs`, and the proposal itself.

## Design and boundaries

Add `src/code/` to the library and `src/bin/ingest-code.rs`. Store source snapshots,
symbols, exact-range chunks, and versioned metadata in `.ingest-code/index.sqlite`.
Reuse existing hashing and token estimates directly; no library extraction is
needed. Keep code bytes unchanged. Ranges use UTF-8 byte offsets, one-based lines,
zero-based byte columns, and exclusive ends.

Each declaration has a location identity and a logical identity based on kind,
qualified scope, generic arity, and parameter types/modifiers. Overloads remain
distinct; partial declarations share a logical identity while retaining every
location. Syntax identities are provisional; Roslyn documentation IDs provide
semantic identities where available.

Large members split at syntax boundaries, then UTF-8 boundaries when a single
statement exceeds the budget. Each chunk retains its parent symbol, signature,
documentation, enclosing context, and exact source range. Broken syntax emits
diagnostics and explicitly labeled fallback chunks.

Provide JSON commands: `index`, `status`, `find-symbol`, `find-method`, `outline`,
`search`, `context`, `references`, `callers`, `callees`, and `implementations`.
Lookup supports path/signature filters and pagination. Context enforces an
approximate token budget including supplied signatures, documentation, and
enclosing context; it reports omissions. Every result includes repository and
content provenance, freshness, capabilities, diagnostics, and unresolved edges.

Source scanning respects ignore rules and excludes generated/vendor/output
directories by default. An explicit override includes generated source. Index
updates run in one SQLite transaction. Hash all source and project inputs,
including project assets, build configuration, and helper identity. Reparse only
changed syntax files; rerun opted-in semantic analysis across projects whenever
inputs change so dependent edges cannot survive an edit or deletion. Queries
check actual source/project bytes and label stale snapshots. Schema, parser,
grammar, helper, and settings changes invalidate caches.

The helper accepts one versioned JSON request on stdin and writes one JSON
response to stdout. Use MSBuildWorkspace for project loading and Roslyn semantic
models for references/calls and interface/override implementations. Record project,
target framework, configuration, conditional symbols, compiler/workspace errors,
unresolved calls, and external targets. Analysis failure must leave syntax lookup
usable. Invocation is explicit with `index --semantic --helper <dll>`; it has a
timeout and never invokes an LLM or embedding service. Multi-target projects use
one selected framework per run. Default reflection/dynamic and inactive branches
are not claimed as complete relationships.

## Non-goals

Go and Rust adapters, embeddings, an LLM, MCP, whole-program dataflow, runtime
reflection resolution, measured test coverage, remote delivery, and document
pipeline refactoring are deferred. Source-only indexing does not execute projects.
Roslyn project analysis performs MSBuild design-time evaluation when requested.

## Task 1: Add syntax extraction and bounded source chunks

Owner: primary agent. Scope: Cargo manifest/lock, library export, `src/code/model.rs`,
`src/code/syntax.rs`, and syntax integration tests.

Acceptance: `cargo test --test code_syntax` verifies namespaces, nested/generic
types, methods, constructors, properties, signatures, attached XML documentation,
overloads, partial declarations, exact UTF-8/CRLF ranges, oversized methods, and
broken syntax. Every chunk is an exact slice of its source and obeys its byte budget.

## Task 2: Add durable incremental indexing

Owner: primary agent. Scope: `src/code/scan.rs`, `src/code/store.rs`, indexing API,
and index integration tests.

Acceptance: `cargo test --test code_index` verifies unchanged-file reuse, changed
content even without a timestamp change, additions, deletions, renames, settings
and schema invalidation, generated exclusions, source preservation, transaction
rollback, and source/project freshness. Store lives under `.ingest-code/`.

## Task 3: Add JSON navigation and bounded context

Owner: primary agent. Scope: `src/code/query.rs`, binary, and CLI tests.

Acceptance: `cargo test --test code_cli` verifies exact/ambiguous lookup, overload
filters, partial locations, outline, literal lexical search, pagination, context
budgets, JSON error output, stale flags, provenance, and unavailable capabilities
without an LLM or embedding configuration.

## Task 4: Integrate project-aware Roslyn analysis

Owner: primary agent. Scope: `helpers/IngestCode.Roslyn/`, helper tests,
`src/code/semantic.rs`, and semantic bridge tests.

Acceptance: `dotnet build helpers/IngestCode.Roslyn/IngestCode.Roslyn.csproj` and
`dotnet test helpers/IngestCode.Roslyn.Tests/IngestCode.Roslyn.Tests.csproj`
verify resolved references, overload targets, cross-file callers/callees,
interface implementations, extension calls, UTF-8 ranges, project identity,
missing dependencies, malformed projects, and unresolved calls.
`cargo test --test code_semantic` verifies the protocol, helper failure/timeout,
semantic cache invalidation, and usable syntax fallback.

## Task 5: Complete local acceptance and documentation

Owner: primary agent. Scope: `docs/ingest-code.md`, CI configuration, execution
report, and focused review fixes.

Acceptance: `cargo test --locked`, `cargo build --locked --bins`, formatting and
Clippy checks, the .NET build/test commands above, and end-to-end CLI smoke checks
pass. Review the feature diff for source fidelity, identity ambiguity, stale
relationships, budget bypasses, and transaction consistency. Record actual
limitations and example commands in the documentation and final report.

## Execution and verification

Execute sequentially. No delegated agents. Task 1 is the syntax milestone; tasks
2–3 form the lookup milestone; tasks 4–5 form the integrated release milestone.
Run focused tests at each task and review accumulated changes at each milestone.
Use meaningful behavior tests rather than tests that mirror functions. Preserve
failure signatures and make a concrete fix before retrying a failed check.

Commands: `cargo fmt --check`, `cargo clippy --locked --all-targets -- -D warnings`,
`cargo build --locked --bins`, `cargo test --locked`, `dotnet build
helpers/IngestCode.Roslyn/IngestCode.Roslyn.csproj`, `dotnet test
helpers/IngestCode.Roslyn.Tests/IngestCode.Roslyn.Tests.csproj`.

## Risks and rollback

Tree-sitter gives provisional syntactic identities; aliases and conditional code
can differ from Roslyn's active compilation. Preserve both identities and report
the distinction. Missing SDKs, packages, or unsupported project systems can reduce
semantic coverage; retain diagnostics and source-only navigation. Token counts
are byte-based estimates, not model tokenizer counts. Large repositories use
whole-project semantic refresh for correctness; optimize affected projects later.

SQLite transactions preserve the previous index when updates fail. Index files
are disposable and rebuildable. Rollback removes only feature files and reverts
feature edits; never reset or clean the user's unrelated work.
