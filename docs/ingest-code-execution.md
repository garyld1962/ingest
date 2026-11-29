# C# first release: local execution report

The implementation is complete and locally tested. `ingest-code` is a separate
Rust binary using ingest's library. C# source lookup works without .NET,
embeddings, or an LLM. An explicit Roslyn helper adds semantic relationships and
reports incomplete project analysis while retaining source navigation.

Plan: [C# implementation plan](plans/ingest-code-csharp.md). The plan passed
`validate_plan.py` before implementation. Execution was sequential with no
subagents. Branch: `feat/ingest-code-csharp`. Base and final commit remain
`e4488ba0fc683c1f84f7c38f4f73070422d184cf`; no commits or remote actions were made.

## Delivered work

| Task | Delivered files | Evidence |
| --- | --- | --- |
| Syntax and chunks | `src/code/model.rs`, `src/code/syntax.rs` | Seven syntax tests cover scopes, documentation, overloads, generic partial identities, UTF-8/CRLF ranges, large methods, broken syntax, fields, and enum context. |
| Incremental storage | `src/code/scan.rs`, `src/code/store.rs`, `src/code/index.rs` | Seven index tests cover reuse, timestamp-independent edits, deletion/rename, generated/ignore rules, project/config hashes, parser/schema/settings invalidation, rollback, corrupted metadata, and concurrent writers. |
| JSON navigation | `src/code/query.rs`, `src/bin/ingest-code.rs` | Three CLI tests cover ambiguous lookup, filters, pagination, outline, literal source search, context budgets, structured errors, and stale provenance. |
| Roslyn adapter | `src/code/semantic.rs`, `helpers/IngestCode.Roslyn/` | Three Rust bridge/protocol tests and seven .NET tests cover calls/references, overloads, extension methods, interfaces/inherited implementations, project references across assemblies, incomplete projects, helper failure, timeout, and range validation. |
| Documentation and checks | `docs/ingest-code.md`, README link, CI configuration | Both binaries build. Full Rust tests and .NET checks pass. The public JSON commands pass an end-to-end smoke check. |

## Validation

- `cargo test --locked` with `INGEST_CODE_ROSLYN_HELPER` pointing to the built
  helper: 142 passed, zero failed, one ignored. The ignored PDF page-marker test
  was already present in the user's untracked document tests. The live .NET bridge
  ran and passed; it was not skipped.
- `cargo build --locked --bins`: passed for `ingest` and `ingest-code`.
- `dotnet build helpers/IngestCode.Roslyn/IngestCode.Roslyn.csproj --no-restore`:
  passed with zero warnings/errors.
- `dotnet test helpers/IngestCode.Roslyn.Tests/IngestCode.Roslyn.Tests.csproj
  --no-restore`: seven passed, zero failed/skipped.
- Locked .NET restore using a temporary local package feed: passed. The feed was
  a validation workaround, not a repository setting.
- `rustfmt --edition 2021 --check src/code/*.rs src/bin/ingest-code.rs
  tests/code_*.rs`: passed.
- Clippy diagnostics filtered to the feature's files: zero warnings/errors.
  Clippy itself exits successfully without treating existing warnings as errors.
- `git diff --check`: passed.
- The checkpoint skill's detected Rust test command passed with the live helper.
- A temporary C# project exercised the built Rust binary's JSON commands:
  exact/overloaded lookup, partial locations, references, callers, callees,
  implementations, lexical source preservation, context budget, stale detection,
  and incomplete-project fallback all passed.

The repository-wide `cargo fmt --check` failed on existing formatting in the
original document modules and tests. `cargo clippy --locked --all-targets -- -D
warnings` failed on existing warnings in `src/markdown.rs`, `src/merkle.rs`,
`src/output.rs`, and `src/walk.rs`. Those files remain untouched by this feature.
The full non-strict Clippy run reports ten existing diagnostics and none in the
new files. These repository-wide checks are recorded as failures, not passes.

The schema-invalidation assertion was added after the final full Rust run; its
entire index test file was then rerun successfully. No implementation changed
between that full run and the final index check.

## Review

The local code review covered correctness, persistence, concurrency, security,
API contracts, requirements, tests, architecture, performance, resilience, and
operability. No remaining blocking feature findings were identified.

Corrections made during review include generic parameter normalization for partial
identities; block XML documentation; hidden configuration and restore-asset hashes;
helper/dependency/SDK inventory fingerprints; atomic read snapshots and serialized
writers; bounded context metadata; selected-file provenance; validation of semantic
IDs and byte coordinates; type fields/enum context; and inherited interface
implementations. Source bytes remain separate from presentation metadata.

Boundary checks included empty/tiny budgets, Unicode split points, multiple
same-named overloads, partial declarations across files, unknown helper versions,
failed writes, damaged metadata, and concurrent settings changes. Removing the
content-hash comparison would fail the unchanged-timestamp edit test. Reusing
semantic edges after deleting an overload would fail the live bridge test.
Suppressing the transaction rollback would fail the saved-snapshot test.

The existing document store was considered for reuse. Its Markdown-cleaning and
vector retrieval behavior would change code text and couple exact navigation to
embedding storage. The separate code store instead reuses the existing SQLite
and ignore dependencies, byte hashing, and token estimation in the same library.

## Deviations and limits

Roslyn was pinned to 5.0 rather than the initial 4.14 package selection, matching
available packages and .NET 10. Native NuGet requests timed out in this environment;
validation restored from cached packages and a temporary feed containing the
missing locator package fetched from NuGet. No credentials, local feed paths, or
machine-specific package sources were saved in the repository.

The plan's repository-wide formatting/strict-lint gate could not pass without
editing unrelated code. To honor the user's preservation requirement, those
checks remain failed and the feature's own files were checked separately. The
implementation and required behavior tests passed.

C# is the only language. Semantic analysis covers one loaded framework and
configuration; dynamic dispatch, reflection, inactive branches, unavailable
packages, and unsupported project systems can reduce coverage. Primary
constructors appear in type signatures; synthesized members and separate
field/event/local-function lookup are deferred. Freshness covers tracked inputs
inside the selected repository; external imports/dependencies and SDK file content
are not fully fingerprinted. Source snapshots and lookup records are loaded into
memory, so there is no large-repository performance guarantee. Context budgets
are byte-based token estimates for returned items, not an LLM tokenizer or a cap
on the entire response envelope.

The original DOCX modification, document fixtures/tests, and proposal were
preserved. CI changes were written locally and were not run on GitHub. No push,
publish, or deployment occurred. Overall verdict: **WARN** for the existing
repository-wide formatting/lint failures; the requested local implementation is
delivered and tested.

Examples and the JSON contract are in [ingest-code documentation](ingest-code.md).
