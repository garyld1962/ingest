# AERS: Python syntax navigation

## Problem Summary

Developers and agents need to locate Python declarations and inspect calls from the same offline snapshot as C# and TypeScript. A caller must be able to distinguish syntax evidence from compiler confirmation.

## Scope

Implement [M1](PRD.md) inside the existing library and CLI. Read the selected checkout with the invoking user's permissions. Only index writes the local cache. Never execute project files. Exclude compiler integration for Python, notebooks, binary extensions, UI and document changes.

## Functional Requirements

| Requirement | Observable result |
|---|---|
| FR-1 | Exact .py and .pyi selection, config-only freshness, atomic replacement and parser invalidation |
| FR-2 | Rust API documentation explains invariants and failure modes |
| FR-3 | Named module and class definitions have stable, file-independent logical ids |
| FR-4 | Every reported range slices raw UTF-8 at character boundaries |
| FR-5 | Verbatim imports and three kinds of unresolved evidence with file-local grouping |
| FR-9 | Offline v2 navigation survives disabled or unavailable Python semantics |

## Closed Decisions

Use Rust with tree-sitter 0.25.10 and tree-sitter-python 0.25.0. Follow ADRs 20261216-0001 through 0003. Exact path spelling decides inclusion before decoding. setup.py always takes the input role. Hash unnormalized identifiers with NUL separators and count duplicates from zero in file order. Keep the existing path, start byte, kind and target id sort, preserving visitor order on ties. A spelling collision across logical groups yields no reverse match.

Bootstrap the existing SQLite schema on index. Replace deleted paths in the same transaction as state. Preserve the prior commit on scan or verification error. A recoverable parser error yields fallback chunks. Reads expose stale provenance without rewriting files. Tests create isolated roots and compare hashes, never clock delays. No styling or UI decisions apply.

## Open Decisions

None for this release. Compiler binding requires a future helper decision.

## Public API or Public Interface

Add Language::Python and `ingest::code::syntax_py::parse_python(&str, &str, usize) -> anyhow::Result<ParsedFile>`. Add only `index --no-semantic` as an explicit spelling of the default. The [PRD command contract](PRD.md#fr-9-navigate-offline-through-response-envelope-v2) governs paging, selection, commands and errors. Verify CLI stdout as JSON, including protocol_version 2 on error, error.code and a nonempty error.message. Conflict exits 2 (INVALID_ARGUMENT), unreadable input exits 1 (CODE_INDEX_ERROR).

## Domain Ontology

[Feature ontology](ONTOLOGY.md)

## Data Models

- SQLite state(id=1, json) stores IndexState with schema_version 2, parser_version string, input_hashes and semantic_analyses maps. files(path PRIMARY KEY, content_hash, json) stores one ParsedFile per source. Hash strings are lowercase SHA-256 hex.
- ParsedFile retains raw source, symbols, chunks, imports, relationships and diagnostics. Symbol.id and logical_id are required strings. SourceRange holds start_byte, end_byte, start_line, end_line, start_column and end_column as nonnegative integers with lines at least one.
- Relationship.kind is call, reference or implementation. Require path, range, target_name and resolved=false for Python. source_id is nullable. target_id and project are null. Keep reason as the string `syntax candidate`.
- In status, data.analysis.python has status disabled or unavailable, helper_version null and declarations_total, relationships_total and non_call_ranges_total zero. capabilities.languages.python has the same semantic_status, null helper_version and false resolved_references, call_graph and implementations. Absence of Python source omits both keys. Shared list entries carry their language only in the envelope.

## Verification Matrix / Test Strategy

| Layer | Required | What must be proven | Notes |
|---|---|---|---|
| Syntax | Yes | Direct parser and independent byte/hash expectations | tests/code_py_syntax.rs |
| Documentation | Yes | Public API coverage and reasons | Clippy and source review |
| Index | Yes | Real scan, freshness and SQLite reuse | tests/code_index.rs |
| Semantic | Yes | Status isolation and no invocation | tests/code_semantic.rs |
| CLI | Yes | Binary exit status, JSON and mixed navigation | tests/code_cli.rs |
| Regression | Yes | Existing C#, TypeScript, Roslyn and document suites | Repository gates |
| Browser | No | No web surface | CLI only |

### Test Cases

Covers: FR-1 to FR-5, FR-9

| Id | Requirement | Kind | Case | Layer |
|---|---|---|---|---|
| TC-1 | FR-3 | normal | A module with async def, nested classes, decorated async methods, staticmethod, classmethod and property yields exact qualified names, kinds, signatures and enclosing classes. | Syntax |
| TC-2 | FR-3 | boundary | Constants, annotated fields, aliases, conditional definitions, local functions, local classes and locals contribute no Symbols. | Syntax |
| TC-3 | FR-3 | boundary | Repeated overloads in a .pyi, a .py and pkg/__init__.py match independent NUL-delimited hash vectors, with equal logical ids and distinct occurrence ids. | Syntax |
| TC-4 | FR-4 | normal | Stacked decorators on class and method start both ranges at the first @ and end at the final body token. | Syntax |
| TC-5 | FR-4 | boundary | BOM, CRLF, a café identifier, emoji docstring and Unicode comment preserve exact byte slices and independently computed line and byte columns for all ranges. | Syntax |
| TC-6 | FR-4 | failure | At limits 3 and 4 the parser respectively rejects and splits safely, while malformed syntax yields warning and complete fallback coverage and empty input yields no chunks. | Syntax |
| TC-7 | FR-5 | normal | The five PRD import forms produce five verbatim, unowned import chunks separate from declarations, preserving relative dots and aliases. In a separate fixture, put an import longer than max_bytes inside an indexed function and another inside a method. Assert each produces one complete import chunk with exact byte bounds, symbol_id = None and an ID independently computed as SHA-256 of the path, empty owner, decimal start, decimal end and "import" joined by NUL bytes without a trailing NUL. | Syntax |
| TC-8 | FR-5 | normal | Child(Base, metaclass=M) with a method returning use(value) yields a base implementation, call and value reference with correct owners, ranges and no resolved target. | Syntax |
| TC-9 | FR-5 | boundary | A module call has null owner and factory()() retains both same-start calls with different ends. | Syntax |
| TC-10 | FR-2 | normal | The new module and parser explain byte preservation, public items document their contracts and modules and types cite their requirement. | Documentation |
| TC-11 | FR-1 | normal | A.cs, b.ts, c.py and d.pyi share four rows in one SQLite index and deleting or renaming Python files updates paths and counts. | Index |
| TC-12 | FR-1 | boundary | In both modes compare exact source and input sets for all suffixes, excluded parents, hidden directories, ignored files, nested setup.py, build/A.cs and venv/b.ts. | Index |
| TC-13 | FR-1 | normal | Editing each config alone changes exactly its freshness path, triggers semantic refresh when enabled and reuses all unchanged source rows. | Index |
| TC-14 | FR-1 | boundary | A schema-2 snapshot with the literal pre-Python parser stamp reads stale, reparses every file once and reuses all on the next identical update. | Index |
| TC-15 | FR-1 | failure | An invalid UTF-8 .py aborts indexing and the previous stored files and state remain readable and unchanged. | Index |
| TC-16 | FR-9 | normal | Python moves from disabled to unavailable to disabled to absent on removal with no helper hash or compiler facts and other language analyses intact. | Semantic |
| TC-17 | FR-9 | failure | A supplied Python helper path through Rust settings never runs or produces a fingerprint, even on an unavailable retry. | Semantic |
| TC-18 | FR-9 | normal | With provider variables removed, a mixed index returns v2 status, capabilities, outline, find-symbol, find-method, search and byte-exact budgeted context including imports. | CLI |
| TC-19 | FR-9 | failure | Default and --no-semantic agree, --semantic adds a tagged warning and false semantic flags, and conflicting switches in either order fail before DB creation. | CLI |
| TC-20 | FR-5 | normal | Exact ids group two same-file overloads but exclude a second module and stub, while a name selector includes all selected files. | CLI |
| TC-21 | FR-5 | boundary | Reverse queries return direct unique same-file candidates only, rejecting ambiguous, dotted and foreign targets and retaining both nested calls in outgoing results. | CLI |
| TC-22 | FR-9 | boundary | Malformed Python plus valid calls yields flat language-tagged diagnostics and unresolved entries, exact repository and selected counts and no fabricated Python projects or declarations. | CLI |

## Repo Starting State

Existing Rust 2021 Cargo package at 7bceae1, separate code modules, SQLite store, clap binary and .NET helper projects. No scaffolding or new package. The baseline exposes --semantic only. Its query merge deduplicates by start and reverse filters require target_id.

## Tooling Assumptions

Use stable Rust with fmt and Clippy, Cargo.lock, .NET SDK 10 and Python 3 for plan tooling. Cargo needs the pinned grammar and transitive dependencies available locally or from the registry at build time. Python navigation itself has no runtime downloads.

## Execution Preflight

Start on the clean feature branch. In each fresh checkout restore Roslyn with `PATH="$HOME/.dotnet:$PATH" dotnet restore helpers/IngestCode.Roslyn.Tests/IngestCode.Roslyn.Tests.csproj --locked-mode` before no-restore gates. Build the helper before setting INGEST_CODE_ROSLYN_HELPER as in CLAUDE.md. Run Python cases unconditionally, including in CI with the Roslyn variable set. Give each test a fresh tempdir and pass environment overrides only to child processes.

## Definition of Done

Pass every owned case, strict docs review, CLAUDE.md lint, build, test and runtime probes. Confirm no new provider or network path, no helper changes, unchanged C# and TypeScript results and deterministic repeated indexing. These are implementation gates.

## Readiness Assessment

Readiness: Ready
Ontology: Ready

Structural score: 0
Ontology contribution: 0
Composite: 0

Blocking gaps: None.

Recommended follow-ups: Run the three implementation tasks in dependency order.
