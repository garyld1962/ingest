# Run Receipt: ingest-code-rust--20261216T165207Z

Terminal state: Success
Gates: passed
Candidate: aa1b191f8396e65480900f018c6079b605ee837a
Pending Decisions: 14
Incomplete Tasks: none

## Stages

| Stage | Result | Skip reason | Recorded |
|---|---|---|---|
| PRD validation | Passed |  | 2026-12-16T16:52:54Z |
| Planning | Passed |  | 2026-12-16T16:52:54Z |
| Implementation | Passed |  | 2026-12-16T17:05:14Z |
| Milestone review | Skipped | no milestones | 2026-12-16T17:05:14Z |
| Checkpoint | Passed |  | 2026-12-16T17:08:07Z |
| Domain review | Passed |  | 2026-12-16T17:11:46Z |
| Adversarial review | Skipped | repo setting | 2026-12-16T17:11:46Z |
| Documentation pass | Passed |  | 2026-12-16T17:15:25Z |
| Plan alignment | Passed |  | 2026-12-16T17:15:33Z |
| PRD acceptance | Passed |  | 2026-12-16T17:16:49Z |

## Tasks

| Task | Result | Attempts | Model | Commit |
|---|---|---|---|---|
| 1 | done | 1 | gpt-6.3-astra | 65c4e15577ab |
| 2 | done | 1 | gpt-6.3-astra | 9c5f11a2498c |
| 3 | done | 1 | gpt-6.3-astra | 37b23170b546 |

## Findings

| ID | Severity | State | File | Rule | Summary |
|---|---|---|---|---|---|
| F-1 | high | Recorded | src/code/syntax_rs.rs | unvalidated-input | A repository contributor can exhaust the indexer’s memory with deeply nested Rust declarations. |
| F-2 | medium | Recorded | src/code/syntax_rs.rs | wrong-compound-condition | Generic functions passed as values lose their reference edges. |
| F-3 | medium | Recorded | src/code/syntax_rs.rs | silent-wrong-answer | Tuple struct destructuring assignments add a false call and false reads. |
| F-4 | medium | Recorded | src/code/syntax_rs.rs | untested-input-assumption | Comments inside negative patterns can change method identities. |
| F-5 | medium | Recorded | src/code/syntax_rs.rs | parallel-implementation | The Rust parser repeats the minimum chunk size rule. |
| F-6 | medium | Recorded | src/code/syntax_rs.rs | parallel-implementation | The Rust extractor copies the Python line index and coordinate calculation. |
| F-7 | medium | Recorded | src/code/syntax_rs.rs | parallel-implementation | A fourth extractor implements the same chunk identity and source slicing rules. |
| F-8 | medium | Recorded | src/code/syntax_rs.rs | parallel-implementation | Rust copies the Python chunk splitting policy. |
| F-9 | medium | Recorded | src/code/syntax_rs.rs | parallel-implementation | Two parsers construct unresolved syntax candidates independently. |
| F-10 | medium | Recorded | src/code/syntax_rs.rs | parallel-implementation | Rust reimplements the Python symbol ID and occurrence rules. |
| F-11 | medium | Recorded | src/code/query.rs | parallel-implementation | Query and semantic code maintain separate lists of languages without adapters. |
| F-12 | medium | Recorded | tests/code_index.rs | shotgun-surgery | The Rust change rewrites an earlier Python test to expect the new parser stamp. |
| F-13 | medium | Recorded | tests/code_rs_syntax.rs | listed-case-unproven | TC-27 accepts an enclosing scope truncated to its header. |
| F-14 | medium | Recorded | tests/code_rs_syntax.rs | listed-case-unproven | Three copies of the first import would pass TC-30. |
| F-15 | medium | Recorded | tests/code_rs_syntax.rs | listed-case-unproven | TC-32 checks exact coordinates but cannot detect quadratic prefix scans. |
| F-16 | medium | Recorded | tests/code_rs_syntax.rs | listed-case-unproven | TC-35 ignores block comments and trailing line comments. |
| F-17 | medium | Recorded | tests/code_index.rs | nondeterministic-test | TC-38 depends on a case-sensitive filesystem. |
| F-18 | medium | Recorded | tests/code_semantic.rs | listed-case-unproven | TC-42 checks a separate request builder and disables compiler invocation in the fixture. |
| F-19 | low | Recorded | tests/code_rs_syntax.rs | unlisted-case-gap | Ordinary split tests do not distinguish the last fitting statement from an earlier one. |
| F-20 | low | Recorded | tests/code_rs_syntax.rs | unlisted-case-gap | The nested module test allows incorrect chunk ownership and missing type_header or type_context labels. |
| F-21 | low | Recorded | tests/code_rs_syntax.rs | unlisted-case-gap | The positive impl owner fixture only exercises a root struct. |
| F-22 | high | Recorded | src/code/syntax_rs.rs | hidden-quadratic-work | Chained calls copy every growing callee prefix into the index. |
| F-23 | high | Recorded | src/code/syntax_rs.rs | hidden-quadratic-work | Nested modules duplicate all qualified ancestor names for every descendant. |
| F-24 | medium | Recorded | src/code/syntax_rs.rs | hidden-quadratic-work | Every declaration searches from the root to find its preceding attributes. |
| F-25 | medium | Recorded | src/code/syntax_rs.rs | hot-loop-allocation | The traversal allocates and frees a Tree-sitter cursor for each visited node. |
| F-26 | high | Recorded | src/code/syntax_rs.rs | resilience-other | Nested modules can exhaust memory before the indexer reports an error. |
| F-27 | high | Recorded | src/code/syntax_rs.rs | resilience-other | Chained calls can exhaust memory by repeatedly copying the same source prefix. |
| F-28 | high | Recorded | src/code/syntax_rs.rs | partial-delivery | Rust references omit generic functions passed as values. |
| F-29 | high | Recorded | src/code/syntax_rs.rs | partial-delivery | Rust call queries miss calls in array length expressions. |
| F-30 | medium | Recorded | src/code/index.rs | plan-reference-in-comment | The revised module documentation still lists requirement numbers. |
| F-31 | medium | Recorded | src/code/scan.rs | plan-reference-in-comment | The revised module documentation still lists requirement numbers. |
| F-32 | medium | Recorded | src/code/model.rs | breaking-interface-change | Adding Rust breaks exhaustive matches in downstream Rust crates. |
| F-33 | high | Recorded | src/bin/ingest-code.rs | restating-doc-comment | The Commands comment repeats command dispatch behavior. |
| F-34 | high | Recorded | src/code/semantic.rs | stale-doc-comment | The analyze comment describes an adapter for Rust and Python. |
| F-35 | high | Recorded | src/code/syntax_rs.rs | restating-doc-comment | The parse_rust comment repeats the unresolved status of relationships. |
| F-36 | high | Recorded | src/code/syntax_rs.rs | task-not-implemented | The Rust visitor drops generic function-item reads and gives local trait bounds the wrong source. |
| F-37 | high | Recorded | src/code/syntax_rs.rs | unmet-criterion | Rust navigation misses direct candidates required by the linked verification cases. |
| F-38 | high | Recorded | src/code/syntax_rs.rs | unmet-criterion | Rust syntax extraction misses a generic function argument read and an array length call. |
| F-39 | high | Recorded | src/code/syntax_rs.rs | unmet-criterion | Direct same-file Rust lookups omit valid caller, callee and reference results. |
| F-40 | high | Recorded | src/code/syntax_rs.rs | unmet-criterion | The Rust Relationship rule requires a call and a value read the extractor omits. |

## Evidence

| Checked at | Commit | Result | Checks | Failed or not run |
|---|---|---|---|---|
| checkpoint:r1 | 46d3f28 | passed | 37 |  |
| Documentation pass edits | aa1b191 | passed | 4 | not_run: 46d3f28a2eb9738c5634fbd9bbbe5ae38d0ffbb9..HEAD |
| final candidate | aa1b191 | passed | 37 |  |
