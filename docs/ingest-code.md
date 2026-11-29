# ingest-code: C# source navigation

`ingest-code` scans a C# repository and stores a source snapshot in
`.ingest-code/index.sqlite`. It finds declarations, searches literal source text,
and returns source context with exact ranges. Roslyn can add project-aware
references, calls, and implementations. Exact lookup needs no embeddings, LLM,
API key, or .NET runtime.

## Build and source lookup

Build both Rust commands, or install just the code command:

```sh
cargo build --locked --bins
cargo install --path . --locked --bin ingest-code
```

For example, with a repository containing `Acme.Worker.Run`:

```sh
ingest-code index /path/to/repository
ingest-code --root /path/to/repository find-symbol Acme.Worker
ingest-code --root /path/to/repository find-method Acme.Worker.Run
ingest-code --root /path/to/repository find-method Run --path src/Worker.cs \
  --signature 'public void Run(int count)'
ingest-code --root /path/to/repository outline --path src/Worker.cs
ingest-code --root /path/to/repository search 'WriteLine' --limit 20
ingest-code --root /path/to/repository context Acme.Worker.Run --budget 4000
ingest-code --root /path/to/repository status
```

Run `index` again after edits. Unchanged files reuse parsed symbols and chunks;
changed files are reparsed, and deleted files are removed. `--rebuild` clears the
saved records within the update transaction, including damaged metadata.
`--max-chunk-bytes` sets the source chunk size, with a minimum of four bytes and a
default of 8192. Changing index settings invalidates the syntax cache.

Scanning respects Git and ignore-file rules. By default it excludes hidden
source directories, build outputs, vendor directories, files named `*.g.cs`,
`*.generated.cs`, or `*.designer.cs`, and files with an auto-generated header.
`--include-generated` includes the recognized generated files/directories but
still respects ignore rules. Symbol extraction reads UTF-8 C# source. Invalid
UTF-8 or unreadable source aborts the update and preserves the previous index.

## Project-aware analysis

The optional helper requires the .NET 10 SDK/runtime and uses Roslyn 5.0 with
MSBuildWorkspace. Build it separately:

```sh
dotnet restore helpers/IngestCode.Roslyn/IngestCode.Roslyn.csproj --locked-mode
dotnet build helpers/IngestCode.Roslyn/IngestCode.Roslyn.csproj --no-restore
```

Restore the target repository's dependencies using its normal workflow before
analysis. The indexer does not restore or build that repository automatically.
Then explicitly request analysis:

```sh
ingest-code index /path/to/repository --semantic \
  --helper "$PWD/helpers/IngestCode.Roslyn/bin/Debug/net10.0/IngestCode.Roslyn.dll" \
  --project MyApp.sln --configuration Debug

ingest-code --root /path/to/repository references Acme.Worker.Run
ingest-code --root /path/to/repository callers Acme.Worker.Run
ingest-code --root /path/to/repository callees Acme.Worker.Run
ingest-code --root /path/to/repository implementations Acme.IWorker.Run
ingest-code --root /path/to/repository context Acme.Worker.Run --related --budget 4000
```

`--project` accepts a project or solution path relative to the indexed repository;
without it, the helper discovers C# projects. `--target-framework net10.0` selects
one framework in a multi-target project. Each result records the loaded projects,
configuration, framework, and conditional symbols. `--semantic-timeout-seconds`
defaults to 120. A timeout, missing helper, invalid response, compiler error, or
project-load failure keeps syntax lookup available and reports the reduced
semantic coverage.

Project analysis uses MSBuild design-time evaluation, which can run project
build hooks. Request it for repositories whose build configuration you trust.
Source-only `index` parses files without loading projects.

If any tracked source, project file, build configuration, restore assets, helper
identity, or available SDK inventory changes, the next semantic index run refreshes
all project relationships. It also retries incomplete or unavailable analysis.
Reusing an unchanged caller's syntax does not reuse its old call targets after a
callee changes. Running `index` without `--semantic` replaces semantic enrichment
with syntax-only coverage; pass the semantic options again to retain it.

## JSON contract and source fidelity

Commands return one JSON object on stdout. Errors use an `error` object and a
nonzero exit code; help/version output remains plain text. Results include:

- `protocol_version`, currently 1.
- `provenance`: repository path, indexed commit/time, source-input hash,
  parser/schema versions, and hashes for selected files.
- `freshness`: whether tracked inputs changed and the affected paths/reasons.
- `capabilities`: available syntax/lookup operations and semantic coverage.
- `projects` and `semantic_declarations`: analysis configuration and Roslyn
  identities for selected declarations.
- `diagnostics` and `unresolved_relationships`, each capped at 100 detailed entries.
  Lookup, search, context, and relationship queries select entries relevant to
  the returned symbols or files. Diagnostics without a source path and diagnostics
  for loaded project files remain visible because they can affect coverage.
- `diagnostics_total`, `diagnostics_by_severity`, and
  `unresolved_relationships_total`: counts for the whole repository, including
  entries outside the selected result.
- `diagnostics_selected_total` and `unresolved_relationships_selected_total`:
  counts for the selected metadata before the 100-entry limit.
- `metadata_scope`: `selection` for queries, or `repository` for `index` and
  `status`. Empty query results do not fall back to unrelated repository entries.
- `data`: command results. Lists include `total`, `offset`, `limit`, `items`, and
  `next_offset`. Use `--offset` to page; `--limit` is capped at 1000.

`status` returns analysis counts and helper identity in `data.analysis`; it does
not include the complete stored declaration and relationship lists. The requested
context budget covers `data.items`. Metadata and omission records remain outside
that budget, so the entire JSON response can be larger.

A symbol has an `id` for its declaration location and a `logical_id` grouping
syntax declarations with the same qualified scope, kind, generic arity, and
parameter types/modifiers. Overloads remain distinct. Partial classes and methods
retain all locations. Changing documentation, bodies, or parameter names leaves
logical identity unchanged. Syntax identities remain provisional: aliases,
qualified type spellings, tuple names, or conditional code can require Roslyn to
establish that declarations represent the same symbol. Roslyn documentation IDs
and semantic signatures appear separately; lookup also accepts these IDs.

Every symbol includes its source path, kind, language, qualified name, signature,
attached XML documentation, enclosing types/namespaces, declaration range, and
source range including documentation. Ranges use UTF-8 byte offsets, one-based
lines, zero-based UTF-8 byte columns, and exclusive ends. Code is stored unchanged,
including underscores, Markdown-like characters, Unicode, and line endings.

Methods, constructors, properties, indexers, and operators have separate chunks.
Types contribute header and context chunks, including fields and enum values,
so retrieving a large class does not require all its method bodies. Large members split at statements/blocks where possible;
`text_split` marks a UTF-8-safe split within an oversized statement. Parser errors
produce diagnostics and `syntax_error_fallback` chunks preserving the full source.

`context` first includes requested declarations, then imports and enclosing type
headers. `--related` adds resolved callers/callees and test candidates inferred
from file/member names. Test candidates are labeled as guesses, not measured
coverage. The budget is `ceil(serialized UTF-8 bytes of data.items / 4)`, including
source, signatures, docs, and enclosing metadata; an empty item list uses zero
tokens. It is an estimate, not an LLM
model's token count. The response envelope, match IDs, and omission records are
outside that budget. Returned text can be shortened to fit, with adjusted exact
ranges and explicit omission records. Metadata that cannot fit is omitted with
its chunk rather than silently exceeding the budget.

Queries read the indexed snapshot and compare current input bytes. A stale
response still describes the saved source; it must not be treated as evidence
about the current working tree. Run `index` to refresh it. Query reads and update
writes use SQLite transactions, and concurrent writers are serialized.

## Limits of this release

Only C# is supported. Go, Rust, embeddings, LLM synthesis, and MCP are deferred.
Primary constructors are represented in their type's signature; there is no
separate constructor declaration for them. Fields, events, local functions,
accessor methods, synthesized members, and generated symbols are not separate
syntax lookup entries. Namespace and type context is metadata; source imports
are supplied as separate chunks.

Semantic results describe one loaded build configuration. Reflection, dynamic
calls, runtime dispatch, inactive preprocessor branches, missing packages, and
unsupported project systems can leave relationships unresolved. Resolved calls
identify the static target; interface dispatch does not prove a runtime callee.
Resolved external or unindexed targets have a name and no indexed `target_id`.
Compiler/workspace diagnostics and capability notes remain part of the response;
an empty callers/references result does not prove complete coverage.

`implementations` follows indexed interface and override relationships through
successive inheritance levels. Each returned relationship retains its direct
contract, so an indirect override can name an intermediate method as its target.
Roslyn excludes compile-time [`nameof` expressions](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/operators/nameof) from runtime calls while
retaining references within them. A user-defined method named `nameof` remains
a call when Roslyn binds it as one. Syntax-only analysis can still report these
expressions as unresolved call candidates.

Freshness tracks inputs inside the selected repository. External project imports,
SDK installation contents, and dependencies outside that root are not fully
fingerprinted. Reindex with `--rebuild` after changing such inputs. Helper and SDK
inventory hashes detect version changes, but do not replace dependency integrity
checks. Indexing/retrieval load source records into memory; this release has no
large-repository performance guarantee. Whole-project semantic refresh favors
correctness over a smaller dependent-project rebuild.

## Local checks

```sh
dotnet restore helpers/IngestCode.Roslyn.Tests/IngestCode.Roslyn.Tests.csproj --locked-mode
dotnet build helpers/IngestCode.Roslyn/IngestCode.Roslyn.csproj --no-restore
dotnet test helpers/IngestCode.Roslyn.Tests/IngestCode.Roslyn.Tests.csproj --no-restore
INGEST_CODE_ROSLYN_HELPER="$PWD/helpers/IngestCode.Roslyn/bin/Debug/net10.0/IngestCode.Roslyn.dll" \
  cargo test --locked
cargo build --locked --bins
rustfmt --edition 2021 --check src/code/*.rs src/bin/ingest-code.rs tests/code_*.rs
```

The live Rust-to-Roslyn bridge check runs when `INGEST_CODE_ROSLYN_HELPER` is set.
Without it, ordinary Rust tests still test helper failure and protocol validation.
CI builds the helper and enables the live bridge check.

For a real repository check, clone Stateless into `stateless/`, build the Rust
binary and Roslyn helper, then restore its .NET 10 example and run:

```sh
dotnet restore stateless/example/OnOffExample/OnOffExample.csproj -p:TargetFrameworks=net10.0
python3 scripts/verify-stateless-navigation.py
```

The script checks calls and references between OnOffExample and Stateless,
overload identities, partial declarations, indirect overrides, exact source
ranges, and response metadata. It updates that checkout's semantic index.
The other projects retain syntax-only coverage, so the repository's semantic
status remains `incomplete` and semantic indexing retries on subsequent runs.
The recorded check used commit `588f1a1a08683b452eb7c05562d9f055693cba5d`;
its counts may differ on another revision.
