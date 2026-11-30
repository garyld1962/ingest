# Run Receipt: ingest-code-typescript-m2--20261130T075532Z

Terminal state: Exhausted

## Stages

| Stage | Result | Skip reason | Recorded |
|---|---|---|---|
| PRD validation | Passed |  | 2026-11-30T07:57:52Z |
| Planning | Passed |  | 2026-11-30T07:57:52Z |
| Implementation | Skipped | passed in an earlier run | 2026-11-30T07:58:37Z |
| Milestone review | Skipped | not applicable | 2026-11-30T07:58:37Z |
| Checkpoint | Passed |  | 2026-11-30T08:05:01Z |
| Domain review | Passed |  | 2026-11-30T08:25:09Z |
| Adversarial review | Passed |  | 2026-11-30T09:06:15Z |
| Documentation pass | Passed |  | 2026-11-30T09:17:31Z |
| Professional review | Passed |  | 2026-11-30T09:20:41Z |
| Plan alignment | Failed |  | 2026-11-30T10:03:14Z |
| PRD acceptance | Not reached |  | 2026-11-30T10:03:14Z |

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
| F-1 | critical | Verified | src/code/syntax_ts.rs | silent-wrong-answer | A decorated class member loses its JSDoc and its decorator. The documentation lookup starts at the method node, but a member's decorator is a sibling above it, so the line above the declaration is the decorator, not the `*/`. The Symbol gets empty documentation and its ranges and Chunks leave the decorator out. FR-4 requires a leading `/** */` comment to attach. |
| F-2 | minor | Recorded | src/code/query.rs | silent-wrong-answer | Syntax-candidate calls are deduplicated by (path, start byte), so in a call chain only the outermost call survives. `fetchIt().then(...).catch(...)` yields three stored calls that all start at the same byte; queries return only the `.catch` one and drop `fetchIt` and `.then`. The logic predates this diff and also affects C# chains, but TypeScript has no helper in this milestone and promise and builder chains are common, so `callees` and `callers` silently miss the head of each chain. |
| F-3 | minor | Recorded | src/code/syntax_ts.rs | untested-input-assumption | A call Relationship's `target_name` is the full text of the callee expression. For a chained call that text includes every earlier call and its callback bodies, so `target_name` can run to many lines of source and is not a name. These entries are printed in `unresolved_relationships` (up to 100 per response). The tests only cover `helper(1)` and `new Widget()`. |
| F-4 | minor | Recorded | src/code/index.rs | silent-wrong-answer | `semantic_refreshed` is one flag for all Languages and is set whenever any Language is re-analysed. A Language with Source Files but no configured helper reads `unavailable`, and `unavailable` is always retried, so in a mixed repository indexed with `--semantic --csharp-helper` the flag is true on every run even when the C# analysis was reused and no helper process started. Each such run also stores a warning telling the user to pass `--ts-helper <helper.mjs>`. |
| F-5 | minor | Recorded | src/code/scan.rs | boundary-value | The declaration-file skip matches `*.d.ts` only. `.mts` and `.cts` are TypeScript Source Files, and their generated declaration files `*.d.mts` and `*.d.cts` are indexed by default as hand-written source. |
| F-6 | nit | Recorded | src/code/syntax_ts.rs | correctness-other | The EnclosingContext range of an exported or declared container starts at the inner declaration node, while the same Symbol's declaration_range starts at the `export`/`declare` keyword. A caller cannot match an enclosing entry to its Symbol by range. |
| F-7 | minor | Recorded | src/code/syntax_ts.rs | resilience-other | The extractor recurses once per syntax-tree level (`visit` and `collect_boundaries`). A deeply nested expression overflows the stack, the process aborts, and the whole index run fails with no JSON error object. The C# extractor has the same recursion; this diff adds a second copy and opens the indexer to TypeScript inputs. |
| F-8 | minor | Recorded | src/code/semantic.rs | vague-error-message | validate_response now checks TypeScript helper responses too, but its version error still says 'Unsupported Roslyn protocol version'. A TypeScript helper with the wrong version is reported under origin `typescript-adapter` with a message that names Roslyn. The other messages in invoke were made Language-specific in this diff. |
| F-9 | minor | Recorded | src/code/query.rs | needless-materialization | language_analyses clones each Language's whole SemanticAnalysis (every declaration, relationship and non-call range), and response_with_scope calls it for every command only to read `status`, `helper_version` and whether `projects` is empty. Every query now copies the full semantic result once. |
| F-10 | minor | Recorded | src/code/semantic.rs | needless-materialization | own_files deep-copies every ParsedFile of the Language (source text, Chunks, Symbols, Relationships) for each helper run, although the request and validate_response only borrow them. |
| F-11 | minor | Recorded | tests/code_semantic.rs | survives-mutation | Without INGEST_CODE_ROSLYN_HELPER the test returns after checking that two missing helpers both read `unavailable`. That does not show that one Language's failure leaves the other's analysis intact, so a change that makes any helper failure mark every Language unavailable still passes the default suite. |
| F-12 | minor | Recorded | tests/code_cli.rs | survives-mutation | The test checks the `language` tag on `diagnostics` and `unresolved_relationships` only. The tags on `projects` and `semantic_declarations`, which come from the helper run's Language rather than the path, are not asserted anywhere, so swapping or dropping them passes. |
| F-13 | minor | Recorded | tests/code_index.rs | missing-regression-test | The upgrade path this diff relies on is not tested. The test lowers `schema_version` or `parser_version` on a state written in the new shape. A real version-1 state has `helper`, `project`, `helper_hash` and `semantics` and lacks `helpers`, `projects`, `helper_hashes` and `semantic_analyses`; the `#[serde(default)]` attributes that make it parse are unguarded, so removing one would turn every existing index into an 'Invalid index metadata' error unnoticed. |
| F-14 | minor | Recorded | src/code/syntax_ts.rs | reasoning-free-doc-comment | The type comment on `Added` says what the struct is but names no Requirement and gives no reasoning, which the Rust Documentation Standard requires of every struct. |
| F-15 | minor | Verified | tests/code_cli.rs | missing-doc-comment | The nine test functions this diff adds to tests/code_cli.rs have no Documentation Comment, while the helper functions added beside them do. The Rust standard requires one on every function. |
| F-16 | minor | Verified | tests/code_index.rs | missing-doc-comment | The test functions this diff adds to tests/code_index.rs have no Documentation Comment. |
| F-17 | minor | Verified | tests/code_semantic.rs | missing-doc-comment | The test functions this diff adds to tests/code_semantic.rs have no Documentation Comment. |
| F-18 | minor | Recorded | src/code/syntax_ts.rs | silent-wrong-answer | New after the F-1 fix. A method's decorator now lies inside the method's declaration range and `symbol` Chunk, but the decorator's call Relationship is still owned by the enclosing class, because the decorator is a sibling node visited before the method becomes the owner. A decorator on an arrow field is a child of the field, so its call is owned by the field. `callees` of a decorated method omits its decorator call, and `callees` of the class lists it. |
| F-19 | minor | Recorded | src/code/syntax_ts.rs | silent-wrong-answer | Overload signatures of a generator function do not share the implementation's logical identity, contrary to FR-4's overload grouping. Reviewer severity medium (Skeptic). |
| F-20 | minor | Recorded | src/code/syntax_ts.rs | unchecked-caller-assumption | A function declared inside a top-level statement block (if/for/try/static block) becomes a top-level Symbol and shares the logical identity of a same-named module-level function. Reviewer severity medium (Skeptic). |
| F-21 | minor | Recorded | src/code/syntax_ts.rs | untested-input-assumption | Symbol names pass through compact(), which strips all whitespace, so distinct string-named members collapse to one name and one logical identity. Reviewer severity medium (Skeptic). |
| F-22 | minor | Recorded | scripts/check-doc-citations.py | silent-wrong-answer | A hunk that only deletes lines marks nothing, so deleting a required `Serves FR-<n>` citation passes the check. Reviewer severity low (Skeptic) and medium (Minimalist). |
| F-23 | minor | Recorded | scripts/check-doc-citations.py | silent-wrong-answer | A braced const-generic expression in an item's header ends the item early, so edits to the item's body are not checked for a citation. Reviewer severity medium (Skeptic, Minimalist); new in this round. |
| F-24 | minor | Recorded | src/code/syntax_ts.rs | unchecked-caller-assumption | New. A member of an exported (or `declare`d) class, interface or namespace loses its enclosing type in `context`. visit stores the EnclosingContext range from the inner node, which starts at `class`, while add_symbol stores the container's declaration_range from anchor(), which starts at `export`. Snapshot.context finds the parent only when the two ranges are equal, so it finds none. Most TypeScript containers are exported, so this is the common case. Reviewer severity medium (Skeptic, Architect, Minimalist). |
| F-25 | minor | Recorded | src/code/syntax_ts.rs | correctness-other | New. A static method and an instance method with the same name in one class share a logical_id, so they read as overloads and a relationship query by either exact Symbol id returns both methods' edges. Reviewer severity medium (Architect, Minimalist). |
| F-26 | minor | Recorded | src/code/syntax_ts.rs | unchecked-caller-assumption | New. Overload signatures share the implementation's logical_id only when they have the same number of type parameters. A generic signature over a non-generic implementation is a common TypeScript pattern, and FR-4 says overload signatures and their implementation share one logical identity. Reviewer severity medium (Architect). |
| F-27 | major | Verified | src/code/scan.rs | task-not-implemented | Task 7 says to add the directories dist, build and coverage to the scanner's default skips. The scanner does not skip those directories: it walks them and leaves out only TypeScript Source Files and TypeScript project files under them, so a .cs file or C# project input under dist/, build/ or coverage/ is still indexed by default. |
| F-28 | major | Unresolved | src/code/syntax_ts.rs | task-not-implemented | Task 5 says the extractor produces one Symbol for each class, interface, type alias, enum, function, generator function and method. The extractor produces no Symbol for any of these when it is declared inside a function, method, function-valued binding, type literal, object literal or class expression. |
| F-29 | major | Unresolved | src/code/query.rs | unplanned-change | Snapshot.related now widens a TypeScript Symbol by logical id only within that Symbol's own Source File. No task asks for a change to how relationship queries widen a selection; Tasks 8 and 9 only move this function to per-Language analyses. |
| F-30 | major | Unresolved | docs/prds/ingest-code-typescript/PRD.md | unplanned-change | The PRD's "TypeScript logical identity" table row was rewritten. Task 10 is the only task that may edit the PRD, and it allows only changing `- [ ]` to `- [x]` on acceptance lines. |
| F-31 | major | Verified | src/code/query.rs | stale-doc-comment | The module comment, which this run rewrote in part, still says Snapshot::load runs `dotnet --list-sdks` whenever a semantic helper is configured. After this run that holds only for a configured C# helper; a TypeScript helper is fingerprinted by hashing its entry file and starts no process. |

## Evidence

| Checked at | Commit | Result | Checks | Failed or not run |
|---|---|---|---|---|
| checkpoint:r1 | e0c8925 (uncommitted changes) | passed | 91 |  |
| checkpoint:domain-review:r2 | 90e70bd (uncommitted changes) | passed | 91 |  |
| checkpoint:adversarial-review:r2 | e19bffd (uncommitted changes) | passed | 91 |  |
| checkpoint:adversarial-review:r3 | e19bffd (uncommitted changes) | passed | 91 |  |
| Documentation pass edits | d7fb651 (uncommitted changes) | passed | 2 |  |
| checkpoint:documentation-pass:r1 | d7fb651 (uncommitted changes) | passed | 91 |  |
| checkpoint:plan-alignment:r2 | 551b9c1 (uncommitted changes) | passed | 91 |  |
| checkpoint:plan-alignment:r3 | 9af945f (uncommitted changes) | passed | 91 |  |
| checkpoint:plan-alignment:r4 | 9e8434b (uncommitted changes) | passed | 91 |  |
