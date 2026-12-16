# Run Receipt: ingest-code-python--20261216T122655Z

Terminal state: Success
Gates: passed
Candidate: 96d0032b438679d5ddadfce60f0ad503f2f8eef1
Pending Decisions: 5
Incomplete Tasks: none

## Stages

| Stage | Result | Skip reason | Recorded |
|---|---|---|---|
| PRD validation | Passed |  | 2026-12-16T12:27:43Z |
| Planning | Passed |  | 2026-12-16T12:27:43Z |
| Implementation | Passed |  | 2026-12-16T12:42:06Z |
| Milestone review | Skipped | no milestones | 2026-12-16T12:42:06Z |
| Checkpoint | Passed |  | 2026-12-16T12:43:53Z |
| Domain review | Passed |  | 2026-12-16T12:48:15Z |
| Adversarial review | Skipped | repo setting | 2026-12-16T12:48:16Z |
| Documentation pass | Passed |  | 2026-12-16T12:52:04Z |
| Plan alignment | Passed |  | 2026-12-16T12:52:12Z |
| PRD acceptance | Passed |  | 2026-12-16T12:53:07Z |

## Tasks

| Task | Result | Attempts | Model | Commit |
|---|---|---|---|---|
| 1 | done | 2 | gpt-6.3-astra | 38f015079a68 |
| 2 | done | 2 | gpt-6.3-astra | c519aeb41636 |
| 3 | done | 1 | gpt-6.3-astra | e40a3599f1c2 |

## Findings

| ID | Severity | State | File | Rule | Summary |
|---|---|---|---|---|---|
| F-1 | medium | Recorded | src/code/syntax_py.rs | unvalidated-input | A repository contributor can cause the local indexer to abort by supplying Python with a deeply nested syntax tree. |
| F-2 | medium | Recorded | src/code/syntax_py.rs | unvalidated-input | A repository contributor can exhaust indexer memory because nested Python calls repeatedly copy overlapping source text. |
| F-3 | high | Verified | src/code/syntax_py.rs | silent-wrong-answer | A match capture can appear as a reference to an unrelated definition. |
| F-4 | medium | Verified | src/code/query.rs | wrong-compound-condition | Module-level calls disappear from selected metadata when the same page contains a call inside a function. |
| F-5 | high | Recorded | src/code/syntax_py.rs | boundary-value | A deep expression can exhaust the process stack before indexing returns a result. |
| F-6 | medium | Recorded | src/code/syntax_py.rs | parallel-implementation | Python adds a fourth copy of the minimum chunk size rule. |
| F-7 | medium | Recorded | src/code/syntax_py.rs | parallel-implementation | Python repeats the language tag and declaration ID rules. |
| F-8 | medium | Recorded | src/code/syntax_py.rs | parallel-implementation | The Python extractor duplicates the stored chunk ID and source slicing rules. |
| F-9 | medium | Recorded | src/code/syntax_py.rs | parallel-implementation | Python implements the same split and fallback policy a third time. |
| F-10 | medium | Recorded | tests/code_index.rs | new-coupling | The Python index tests bypass CodeStore to change valid state. |
| F-11 | medium | Verified | tests/code_py_syntax.rs | listed-case-unproven | TC-3 cannot distinguish a file-wide counter from a counter per logical ID. |
| F-12 | medium | Verified | tests/code_py_syntax.rs | listed-case-unproven | TC-5 checks coordinates against the parser’s own offsets without proving what the ranges select. |
| F-13 | medium | Verified | tests/code_py_syntax.rs | listed-case-unproven | TC-10 accepts missing module and type requirement citations. |
| F-14 | medium | Recorded | tests/code_index.rs | nondeterministic-test | TC-12 depends on a case-sensitive filesystem. |
| F-15 | medium | Verified | tests/code_cli.rs | listed-case-unproven | TC-18 can pass when context drops the requested method. |
| F-16 | low | Verified | tests/code_cli.rs | unlisted-case-gap | The failure checks accept CLI errors with missing or empty messages. |
| F-17 | low | Recorded | tests/code_py_syntax.rs | unlisted-case-gap | The Python tests do not verify class chunk strategies or owners independently. |
| F-18 | medium | Recorded | tests/code_py_syntax.rs | listed-case-unproven | TC-6 allows a split to skip a statement ending exactly at the byte limit. |
| F-19 | high | Recorded | src/code/syntax_py.rs | hidden-quadratic-work | Computing line numbers for every Python relationship repeatedly scans the source from byte zero. |
| F-20 | high | Recorded | src/code/syntax_py.rs | performance-other | The Python tree walks can exhaust the process stack on deeply nested expressions. |
| F-21 | medium | Recorded | src/code/syntax_py.rs | hot-loop-allocation | Both full Python traversals allocate a new Tree-sitter cursor for each node, including leaves. |
| F-22 | medium | Recorded | src/code/query.rs | needless-materialization | Even a one-symbol lookup deep-copies every Python relationship to produce response metadata. |
| F-23 | high | Recorded | src/code/syntax_py.rs | resilience-other | A deeply nested Python expression can overflow the stack and abort indexing for every language. |
| F-24 | medium | Recorded | src/code/syntax_py.rs | resilience-other | Chained calls can exhaust memory by copying the same large expression into each target name. |
| F-25 | high | Verified | src/code/syntax_py.rs | partial-delivery | An unindexed local class can make its enclosing function appear to implement a base class. |
| F-26 | medium | Recorded | tests/code_cli.rs | mismatched-test-strategy | The CLI failure tests accept a missing or empty error message. |
| F-27 | medium | Recorded | src/bin/ingest-code.rs | plan-reference-in-comment | Comments on changed code include plan numbers. |
| F-28 | medium | Recorded | src/code/index.rs | plan-reference-in-comment | Comments on changed code include plan numbers. |
| F-29 | medium | Recorded | src/code/model.rs | plan-reference-in-comment | Comments on changed code include plan numbers. |
| F-30 | medium | Recorded | src/code/scan.rs | plan-reference-in-comment | Comments on changed code include plan numbers. |
| F-31 | medium | Recorded | src/code/semantic.rs | plan-reference-in-comment | Comments on changed code include plan numbers. |
| F-32 | medium | Recorded | src/code/syntax_py.rs | plan-reference-in-comment | Comments on changed code include plan numbers. |
| F-33 | medium | Recorded | src/code/query.rs | restating-doc-comment | The comment repeats which declarations the loop visits. |
| F-34 | medium | Recorded | src/code/model.rs | restating-doc-comment | The language conversion comments repeat the return values. |
| F-35 | medium | Recorded | src/code/index.rs | restating-doc-comment | The parser list repeats the language dispatch. |
| F-36 | medium | Recorded | src/code/semantic.rs | restating-doc-comment | The helper comments repeat their signatures. |
| F-37 | medium | Recorded | src/bin/ingest-code.rs | restating-doc-comment | The Index summary duplicates its explicit help text. |
| F-38 | high | Recorded | tests/code_cli.rs | stale-doc-comment | run_offline promises to remove every provider key and endpoint variable. |
| F-39 | medium | Recorded | src/code/index.rs | api-contract-other | A Python-only index reports a helper run even though Python has no helper. |
| F-40 | medium | Recorded | src/code/model.rs | breaking-interface-change | The new variant breaks exhaustive matches in Rust clients. |
| F-41 | high | Recorded | src/bin/ingest-code.rs | plan-reference-in-comment | Comments cite requirement IDs. |
| F-42 | high | Recorded | src/bin/ingest-code.rs | restating-doc-comment | Comments repeat behavior visible in the code. |
| F-43 | high | Recorded | src/code/index.rs | plan-reference-in-comment | Comments cite requirement IDs. |
| F-44 | high | Recorded | src/code/mod.rs | plan-reference-in-comment | Comments cite requirement IDs. |
| F-45 | high | Recorded | src/code/mod.rs | stale-doc-comment | The code module header describes C# navigation alone. |
| F-46 | high | Recorded | src/code/model.rs | plan-reference-in-comment | Comments cite requirement IDs. |
| F-47 | high | Recorded | src/code/model.rs | restating-doc-comment | Comments repeat behavior visible in the code. |
| F-48 | high | Recorded | src/code/scan.rs | plan-reference-in-comment | Comments cite requirement IDs. |
| F-49 | high | Recorded | src/code/semantic.rs | plan-reference-in-comment | Comments cite requirement IDs. |
| F-50 | high | Recorded | src/code/semantic.rs | stale-doc-comment | The analyze comment describes a Python adapter that does not exist. |
| F-51 | high | Recorded | src/code/syntax_py.rs | plan-reference-in-comment | Comments cite requirement IDs. |
| F-52 | high | Recorded | src/code/syntax_py.rs | restating-doc-comment | Comments repeat behavior visible in the code. |
| F-53 | high | Recorded | src/code/syntax_py.rs | task-not-implemented | The parser misses whole dotted attribute reads in Python match patterns. |
| F-54 | high | Recorded | docs/prds/ingest-code-python/AERS.md | unplanned-change | The reviewed range changes the acceptance matrix outside the task write scopes. |
| F-55 | high | Recorded | docs/prds/ingest-code-python/execution/tasks/01-parser.md | unplanned-change | The reviewed range changes the Task 1 specification outside the task write scopes. |
| F-56 | high | Recorded | src/code/syntax_py.rs | unmet-criterion | Pattern matching emits reference candidates for capture bindings and splits a dotted value read. |

## Evidence

| Checked at | Commit | Result | Checks | Failed or not run |
|---|---|---|---|---|
| checkpoint:r1 | 217333f | passed | 33 |  |
| Documentation pass edits | 9e2d0bc | passed | 4 | not_run: 217333f272b12b205236940efe796fc15ec87d2e..HEAD |
| final candidate | 96d0032 | passed | 33 |  |
