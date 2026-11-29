# Run Receipt: ingest-code-typescript-m1--20261129T173246Z

Terminal state: Exhausted

## Stages

| Stage | Result | Skip reason | Recorded |
|---|---|---|---|
| PRD validation | Passed |  | 2026-11-29T17:33:48Z |
| Planning | Passed |  | 2026-11-29T17:33:48Z |
| Implementation | Passed |  | 2026-11-29T17:51:44Z |
| Milestone review | Skipped | not applicable | 2026-11-29T17:51:44Z |
| Checkpoint | Passed |  | 2026-11-29T17:57:37Z |
| Domain review | Passed |  | 2026-11-29T18:15:04Z |
| Adversarial review | Passed |  | 2026-11-29T18:24:20Z |
| Documentation pass | Failed |  | 2026-11-29T19:09:18Z |
| Professional review | Not reached |  | 2026-11-29T19:09:18Z |
| Plan alignment | Not reached |  | 2026-11-29T19:09:18Z |
| PRD acceptance | Not reached |  | 2026-11-29T19:09:18Z |

## Tasks

| Task | Result | Attempts | Model | Commit |
|---|---|---|---|---|
| 1 | done | 1 | opus | 5321e60f29f6 |
| 2 | done | 1 | opus | fe47c7229655 |
| 3 | done | 1 | sonnet | f683f62 |
| 4 | done | 1 | opus | 48f634862688 |
| 5 | done | 1 | opus | 4b12ea4d7d96 |
| 6 | done | 1 | opus | 551a97f |
| 7 | done | 1 | opus | d8e1ec3c495f |
| 8 | done | 1 | opus | 54d60dc0f0d9 |
| 9 | done | 1 | opus | c789240d50f3 |
| 10 | done | 1 | opus | 49241e261026 |

## Findings

| ID | Severity | State | File | Rule | Summary |
|---|---|---|---|---|---|
| F-1 | major | Verified | src/code/model.rs | stale-doc-comment | The comments on Symbol.source_range and Symbol.declaration_range describe the wrong spans. declaration_range is documented as "Range of the declaration header", but the extractor stores the whole declaration node including its body. source_range is documented as "the whole declaration, including its body", but it also starts at the leading documentation comment. |
| F-2 | major | Verified | src/code/query.rs | stale-doc-comment | Response.protocol_version is documented as "Version of this envelope shape, separate from the Helper Protocol", but the code fills it with the Helper Protocol constant. The separate envelope version is FR-10 work that has not landed. |
| F-3 | major | Verified | src/code/scan.rs | stale-doc-comment | The module comment states the invariant "the scan never reads outside the selected root. Symbolic links are not followed". The walk does skip symlinks, but the restore-asset step reads `obj/project.assets.json` and `obj/project.nuget.cache` through `is_file()` and `fs::read`, both of which follow symlinks. |
| F-4 | minor | Verified | src/code/syntax.rs | stale-doc-comment | The comment says a `/** */` block counts only when it ends directly above the declaration, and that requiring the comment to touch the declaration keeps an unrelated comment from attaching after a blank line. That holds for `///` runs only; the block-comment path tolerates any number of blank lines. |
| F-5 | major | Verified | src/code/store.rs | stale-doc-comment | The module comment says a change to the stored serde form "is handled by bumping SCHEMA_VERSION, which makes the next index run rebuild from scratch". That is true for ParsedFile rows but not for an incompatible IndexState change: the stored state is deserialized before the version is compared, so the next run fails and asks for a manual rebuild. |
| F-6 | major | Verified | helpers/IngestCode.Roslyn/Program.cs | stale-doc-comment | The remarks say any exception becomes an `unavailable` response and the method always returns 0. MSBuild registration and response serialization sit outside the try block, so a machine with no .NET SDK/MSBuild instance gets an unhandled exception and a non-zero exit instead. |
| F-7 | minor | Verified | src/code/model.rs | stale-doc-comment | The comment on Chunk.strategy lists five values but the code emits four more. The line predates this change, but the documentation pass left it in place next to the new comments. |
| F-8 | major | Verified | src/bin/ingest-code.rs | missing-doc-comment | Cli, Commands, Lookup, Pagination and Related, and nearly all of their fields and variants, carry plain `//` comments instead of rustdoc. The Rust Documentation Standard requires a `///` comment on every struct, enum, field and variant. The file explains the choice (clap copies `///` into --help), so this is a deliberate trade against the standard that no decision record or standard exception covers. |
| F-9 | major | Verified | src/main.rs | missing-doc-comment | Cli, Strategy and OutputFormat and their fields and variants carry plain `//` comments instead of rustdoc, for the same clap --help reason as in ingest-code.rs. The Rust Documentation Standard requires `///` on each. |
| F-10 | minor | Verified | src/llm/mock.rs | reasoning-free-doc-comment | The type comments on EmbedCallLog, LlmCallLog, MockEmbedder and MockLlm give reasoning but name no Requirement. The Rust standard asks each type comment to name the FR it serves; only the module comment does. |
| F-11 | minor | Verified | src/merkle.rs | reasoning-free-doc-comment | The type comments on FileEntry and FileChange give reasoning but name no Requirement, unlike MerkleTree in the same file. |
| F-12 | minor | Verified | src/llm/mod.rs | reasoning-free-doc-comment | The five Ollama wire structs (OllamaGenerateRequest, OllamaGenerateOptions, OllamaGenerateResponse, OllamaEmbedRequest, OllamaEmbedResponse) have type comments with no Requirement, and the last three give no reasoning either. |
| F-13 | minor | Verified | src/strategy/mapreduce.rs | reasoning-free-doc-comment | The type comment on the map-phase Chunk struct gives reasoning but names no Requirement. |
| F-14 | minor | Verified | helpers/IngestCode.Roslyn/Program.cs | reasoning-free-doc-comment | Analyzer.IndexedDocument has a summary and params but no `<remarks>` reasoning and no Requirement. Analyzer.IndexedDeclaration (line 281) has remarks but also names no Requirement. The C# standard asks for both on every type. |
| F-15 | minor | Recorded | docs/prds/ingest-code-typescript/PRD.md | partial-delivery | This acceptance criterion is ticked, but as worded it is not met: most public functions and all public fields in the FR-2 file list have Documentation Comments that cite no Requirement. The plan verified the citation per file with a grep, and the Documentation Standard asks for it per module and type, so the tick rests on a narrower reading than the criterion states. |
| F-16 | major | Verified | src/code/syntax.rs | stale-doc-comment | The comment claims a stale Chunk id never points at different text, but the id does not hash the content. |
| F-17 | minor | Recorded | docs/prds/ingest-code-typescript/PRD.md | partial-delivery | The ticked FR-2 acceptance box says every public item cites `Serves FR-<n>`, but most item-level comments carry no citation and some carry no reasoning. |
| F-18 | major | Unresolved | src/extract/docx.rs | stale-doc-comment | The comment says a missing or unreadable styles.xml falls back to the built-in Heading1..Heading9 names, but that path returns an empty map. |
| F-19 | major | Verified | src/store/mod.rs | stale-doc-comment | The documented partial-failure outcome is reversed: vectors are deleted first, so a failure leaves chunk rows without vectors, not orphan vectors. |
| F-20 | major | Verified | src/code/model.rs | stale-doc-comment | `target_name` is documented as the name written at the site, but for resolved semantic edges it is a compiler display string. |
| F-21 | major | Verified | src/code/query.rs | stale-doc-comment | The module says queries use only the stored index, but loading a snapshot rescans the repository and runs `dotnet --list-sdks`. |
| F-22 | major | Verified | src/code/store.rs | stale-doc-comment | The module says a record-form change is handled by bumping SCHEMA_VERSION and rebuilding, but an incompatible state shape fails to deserialize before the version is compared. |
| F-23 | minor | Recorded | helpers/IngestCode.Roslyn/Program.cs | untraced-non-negotiable | The newly tracked CLAUDE.md promises raw-file byte coordinates for every SourceRange, while the new comment records that compiler diagnostic ranges are 3 bytes early in BOM-prefixed files. |
| F-24 | nit | Verified | helpers/IngestCode.Roslyn/Program.cs | stale-doc-comment | The comment says case-sensitive matching makes a misspelled field fail loudly, but System.Text.Json silently ignores unmapped properties. |
| F-25 | major | Verified | src/code/query.rs | stale-doc-comment | The documented global priority (all imports, then enclosing types) differs from the per-match ordering the code uses. |
| F-26 | major | Verified | src/code/semantic.rs | stale-doc-comment | A `None` fingerprint is reported as a helper problem only when it differs from the stored one, not whenever the helper is unavailable. |
| F-27 | major | Verified | src/code/query.rs | stale-doc-comment | The module comment says the Response envelope carries the envelope version, which the corrected field comment in the same file denies. |
| F-28 | major | Verified | src/main.rs | missing-doc-comment | The `Commands` enum has no rustdoc comment. Its description is written as ordinary `//` lines, so rustdoc does not see it, and it cites no requirement. |
| F-29 | major | Unresolved | src/strategy/query.rs | stale-doc-comment | The comment says the best evidence is always included in the prompt, but the loop stops before adding the first chunk when that chunk alone exceeds the 6000-token budget, so the prompt can carry no context at all. |
| F-30 | major | Unresolved | src/tokens.rs | stale-doc-comment | The comment says trailing whitespace-only lines are dropped, but they are kept at the end of the last section; only a text that is whitespace throughout yields nothing. |

## Evidence

| Checked at | Commit | Result | Checks | Failed or not run |
|---|---|---|---|---|
| Task 1 attempt 1 | 2707293 (uncommitted changes) | passed | 10 |  |
| Task 2 attempt 1 | 2707293 (uncommitted changes) | passed | 6 |  |
| Task 3 attempt 1 | 2707293 (uncommitted changes) | passed | 6 |  |
| Task 4 attempt 1 | 2707293 (uncommitted changes) | passed | 6 |  |
| Task 5 attempt 1 | 2707293 (uncommitted changes) | passed | 5 |  |
| Task 6 attempt 1 | 2707293 (uncommitted changes) | passed | 5 |  |
| Task 7 attempt 1 | 2707293 (uncommitted changes) | passed | 7 |  |
| Task 8 attempt 1 | 54d60dc (uncommitted changes) | passed | 7 |  |
| Task 9 attempt 1 | 54d60dc (uncommitted changes) | passed | 7 |  |
| Task 10 attempt 1 | 49241e2 (uncommitted changes) | passed | 18 |  |
| checkpoint:r1 | 49241e2 (uncommitted changes) | passed | 60 |  |
| checkpoint:domain-review:r2 | c6b2d8b (uncommitted changes) | passed | 60 |  |
| Documentation pass edits | c1f84f7 (uncommitted changes) | passed | 2 |  |
| checkpoint:documentation-pass:r2 | b9eeeed (uncommitted changes) | passed | 60 |  |
| checkpoint:documentation-pass:r3 | c17a263 (uncommitted changes) | passed | 60 |  |
