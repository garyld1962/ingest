# Run Receipt: ingest-code-typescript-m2--20261130T064236Z

Terminal state: Exhausted

## Stages

| Stage | Result | Skip reason | Recorded |
|---|---|---|---|
| PRD validation | Passed |  | 2026-11-30T06:44:43Z |
| Planning | Passed |  | 2026-11-30T06:44:43Z |
| Implementation | Passed |  | 2026-11-30T07:03:11Z |
| Milestone review | Skipped | not applicable | 2026-11-30T07:03:11Z |
| Checkpoint | Passed |  | 2026-11-30T07:09:55Z |
| Domain review | Failed |  | 2026-11-30T07:54:17Z |
| Adversarial review | Not reached |  | 2026-11-30T07:54:17Z |
| Documentation pass | Not reached |  | 2026-11-30T07:54:17Z |
| Professional review | Not reached |  | 2026-11-30T07:54:17Z |
| Plan alignment | Not reached |  | 2026-11-30T07:54:17Z |
| PRD acceptance | Not reached |  | 2026-11-30T07:54:17Z |

## Tasks

| Task | Result | Attempts | Model | Commit |
|---|---|---|---|---|
| 1 | done | 1 | opus | 4d84e95404ca |
| 2 | done | 1 | opus | 5e853503d24a |
| 3 | done | 1 | sonnet | 5f1856f |
| 4 | done | 1 | opus | 32104cf |
| 5 | done | 1 | opus | 8a73c9dda1b9 |
| 6 | done | 1 | opus | fbeeb7a74484 |
| 7 | done | 1 | opus | 361bdda05df4 |
| 8 | done | 1 | opus | 8ec418e19fc6 |
| 9 | done | 1 | opus | 315079a2c694 |
| 10 | done | 1 | opus | 651060e6fe6b |

## Findings

| ID | Severity | State | File | Rule | Summary |
|---|---|---|---|---|---|
| F-1 | major | Verified | src/code/syntax_ts.rs | silent-wrong-answer | A declaration nested inside a function, method, type literal, object literal or anonymous class becomes a Symbol in the enclosing container's scope, because only class, abstract_class, interface and namespace extend the scope. An inner `function helper()` inside `outer()` gets qualified name `helper` and the same logical_id as a top-level `helper`, so the two unrelated functions read as overloads of one another. Snapshot.related (src/code/query.rs:522) widens a selector to every Symbol sharing its logical_id, so callers, callees and references of one are merged with the other. The same happens to `run()` in `type A = { run(): void }` and `type B = { run(): void }`, and to two React components that each declare an inner `handleClick`. The inner Symbol's `symbol` Chunk also repeats bytes already inside the outer function's `symbol` Chunk. |
| F-2 | major | Verified | src/code/scan.rs | silent-wrong-answer | The new default skip of directories named `dist`, `build` and `coverage` applies to every Language and to tracked inputs, not only to TypeScript output. A C# repository that keeps hand-written source or MSBuild files in `build/` (Nuke's `build/Build.cs` and `build/_build.csproj`, or shared `build/*.props` and `*.targets`) loses those Source Files from the Snapshot by default, and edits to those project inputs no longer mark the Snapshot stale. This changes existing C# behaviour, which the PRD's success signal says is kept, and decision record 0003 names only the `packages` consequence for C#. |
| F-3 | major | Unresolved | src/bin/ingest-code.rs | stale-doc-comment | The doc comment and the `about` text of the `index` subcommand still say it scans C# files, although this diff extended the same comment and the command now scans TypeScript files too. `ingest-code index --help` therefore tells a user the command is C# only. |
| F-4 | minor | Recorded | src/code/query.rs | silent-wrong-answer | `find-method` keeps only the kinds method, constructor and operator. The TypeScript extractor's callable kinds function, generator_function, arrow_field and const_function are none of these, so `find-method` returns an empty page for every TypeScript function and for arrow-function class fields, with no hint that find-symbol would find them. |
| F-5 | minor | Recorded | src/code/syntax_ts.rs | untested-input-assumption | A `const` statement with more than one function-valued declarator gives every declarator the whole statement as its range and a signature that runs from the statement start to that declarator's body. The second Symbol's signature therefore contains the first declarator's code, and both Symbols get a `symbol` Chunk over identical bytes. |
| F-6 | minor | Recorded | src/code/syntax_ts.rs | boundary-value | An enclosing context's range is built from the inner declaration node, while the same Symbol's declaration_range starts at its `export` or `declare` keyword. For `export class X` or `declare module "m"` the two ranges of one declaration disagree, so a caller that matches a child's enclosing range to the parent Symbol's range finds no match. In the C# extractor the node includes its modifiers, so the ranges agree. |
| F-7 | minor | Recorded | src/code/syntax_ts.rs | unchecked-caller-assumption | target_name is the full text of the callee expression. For an immediately invoked function, `(async () => { ... })()`, a common top-level TypeScript pattern, the callee is the whole function, so the complete function body is stored as a target name and printed again in unresolved_relationships. For a chained call such as `a.fetch().then(...)` the name of the outer call contains the inner call. [Read from the code; not run.] |
| F-8 | minor | Recorded | src/code/index.rs | shotgun-surgery | Extractor dispatch uses a wildcard arm, `_ => parse_csharp`, and query.rs path_language falls back to C# the same way. The per-Language facts (extractor, display label, runtime command, flag hint, adapter origin) are spread over index.rs, scan.rs, semantic.rs and query.rs as separate matches. A third Language variant would compile without touching index.rs and would be parsed by the C# extractor without any error. |
| F-9 | minor | Recorded | src/code/semantic.rs | vague-error-message | validate_response now also checks TypeScript helper responses, but its protocol error still reads "Unsupported Roslyn protocol version". A TypeScript helper with the wrong version produces a `typescript-adapter` diagnostic that blames Roslyn. |
| F-10 | minor | Recorded | src/code/query.rs | needless-materialization | language_analyses clones each Language's whole SemanticAnalysis (every declaration, relationship and non-call range) on every response, although the envelope reads only status, helper_version and whether projects is empty, and `status` reads three lengths. |
| F-11 | minor | Recorded | src/code/semantic.rs | needless-materialization | own_files deep-copies every ParsedFile of the Language, including full source text and all Chunks, only so that request and validate_response can borrow them. Each semantic run doubles the memory held for that Language's sources. |
| F-12 | minor | Recorded | tests/code_ts_syntax.rs | happy-path-only | The extractor tests cover one clean example of each kind and nothing that the kind rules exclude or handle specially. No test has a function-valued `const` inside a function body (so removing the `placed` check in is_const_function would pass), a declaration nested in a function, a multi-declarator `const`, a method in a type or object literal, or an ambient `declare module`. The faults reported in this file's extractor all sit in those untested inputs. |
| F-13 | minor | Recorded | tests/code_semantic.rs | swallowed-test-failure | Without INGEST_CODE_ROSLYN_HELPER the test returns after checking that two missing helpers both read `unavailable`. The part that proves what the name says, one Language succeeding while the other fails, runs only with a real .NET helper, so on a normal run the test passes without testing FR-9's "the other Language's Semantic Analysis shall be unaffected". |
| F-14 | minor | Recorded | tests/code_index.rs | missing-regression-test | The test makes an index look old by setting schema_version or parser_version on a state that already has the new shape. It never loads metadata in the real version 1 shape (`helper_hash`, `semantics`, `settings.helper`, `settings.project`), which is the case the serde defaults on IndexSettings and IndexState exist for. The doc comment's claim that an old index is rebuilt instead of failing with "Invalid index metadata" has no test. |
| F-15 | nit | Recorded | tests/code_index.rs | meaningless-assertion | The last assertion maps the two path strings through Language::from_path and compares the result with [Csharp, Typescript]. It checks a pure function of the literals above it, not anything stored in the index. |
| F-16 | minor | Recorded | scripts/check-doc-citations.py | happy-path-only | The self-test has six cases, all on plain functions and one struct. The parts of the script most likely to be wrong have no case: raw strings, character literals versus lifetimes and nested block comments in code_characters; `const`, `static` and `type` items that end at a semicolon in item_end; and multi-line attributes in doc_start. |
| F-17 | minor | Recorded | src/code/syntax_ts.rs | reasoning-free-doc-comment | The comment on the new struct `Added` says what it carries but gives no reason for its design and names no Requirement. The Rust standard asks every type comment for both. |
| F-18 | minor | Recorded | tests/code_index.rs | missing-doc-comment | Nine test functions added to this file have no documentation comment: languages_are_assigned_by_extension, mixed_repository_shares_one_code_index, renaming_ts_to_tsx_reparses, generated_and_vendor_typescript_is_skipped_by_default, packages_directory_is_indexed_by_default, typescript_inputs_mark_snapshot_stale, changed_file_replaces_its_row, old_schema_or_parser_version_invalidates and empty_and_single_language_repositories_index. The Rust standard requires one on every function. Reported once for the file. |
| F-19 | minor | Recorded | tests/code_cli.rs | missing-doc-comment | Nine test functions added to this file have no documentation comment: helper_and_csharp_helper_together_is_an_argument_error, helper_flag_is_an_alias_for_csharp_helper, ts_helper_and_ts_project_flags_are_stored, every_response_carries_envelope_version_2, capabilities_report_each_language_present, shared_lists_carry_language_on_every_entry, status_reports_one_analysis_block_per_language, lookup_commands_return_both_languages and mixed_syntax_navigation_needs_no_provider_or_key. Reported once for the file. |
| F-20 | minor | Recorded | tests/code_semantic.rs | missing-doc-comment | Five test functions added to this file have no documentation comment: typescript_helper_missing_reads_unavailable_and_syntax_lookup_works, one_language_failing_leaves_the_other_unchanged, language_without_source_files_has_no_analysis, helper_request_carries_only_its_language_and_protocol_one and out_of_bounds_and_split_character_ranges_are_rejected. Reported once for the file. |
| F-21 | minor | Recorded | scripts/check-doc-citations.py | missing-doc-comment | The nested function line_of has no docstring. The Python standard requires one on every function. |
| F-22 | minor | Recorded | scripts/check-doc-citations.py | missing-doc-comment | The nested function span has no docstring. The Python standard requires one on every function. |

## Evidence

| Checked at | Commit | Result | Checks | Failed or not run |
|---|---|---|---|---|
| Task 1 attempt 1 | e1be28d (uncommitted changes) | passed | 7 |  |
| Task 2 attempt 1 | e1be28d (uncommitted changes) | passed | 9 |  |
| Task 3 attempt 1 | e1be28d (uncommitted changes) | passed | 9 |  |
| Task 4 attempt 1 | e1be28d (uncommitted changes) | passed | 6 |  |
| Task 5 attempt 1 | e1be28d (uncommitted changes) | passed | 10 |  |
| Task 6 attempt 1 | e1be28d (uncommitted changes) | passed | 9 |  |
| Task 7 attempt 1 | e1be28d (uncommitted changes) | passed | 10 |  |
| Task 8 attempt 1 | e1be28d (uncommitted changes) | passed | 12 |  |
| Task 9 attempt 1 | e1be28d (uncommitted changes) | passed | 15 |  |
| Task 10 attempt 1 | e1be28d (uncommitted changes) | passed | 21 |  |
| checkpoint:r1 | e1be28d (uncommitted changes) | passed | 91 |  |
| checkpoint:domain-review:r2 | 1498798 (uncommitted changes) | passed | 91 |  |
| checkpoint:domain-review:r3 | 1498798 (uncommitted changes) | passed | 91 |  |
| checkpoint:domain-review:r4 | 1498798 (uncommitted changes) | passed | 91 |  |
