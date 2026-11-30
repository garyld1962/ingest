---
slug: ingest-code-typescript-m2
source_prd: docs/prds/ingest-code-typescript/AERS.md
intent: Make the ingest-code indexer language-keyed and add TypeScript syntax indexing, so a mixed C# and TypeScript repository is held in one Code Index, every C# id stays the same, and every response carries Response Envelope version 2.
type: feature
readiness:
  verdict: Ready
  prd_sha: 767b08c3bc527fb831bd1d626269058bd0367abc42b8efc065c747f4de7d5a09
  structural: 0
  ontology: Ready
  composite: 0
  gaps: []
---

# ingest-code language-keyed indexer and TypeScript syntax (Milestone 2 of ingest-code TypeScript support)

**Source:** docs/prds/ingest-code-typescript/AERS.md and its sibling PRD.md. This plan covers FR-3, FR-4, FR-10 and the syntax half of FR-9 only (Milestone 2). FR-1 and FR-2 merged as PR #2. FR-5, FR-6, FR-7, FR-8 and the helper half of FR-9 belong to the Milestone 3 plan, drafted after this one merges.

## Closed Decisions

- Documentation: every agent that writes or fixes code in this plan writes its Documentation Comments with that code, to the Documentation Standard for the file's language, and those comments are planned work (Gary Davidson, 2026-11-30).
- Coverage: this plan delivers Milestone 2 only, and Milestone 3 gets its own plan after this one merges.
- Base commit: `e914400` is the base that the golden-id, source-diff and citation checks compare against.
- Commands: until `helpers/ingest-code-ts/` exists, runs use only the Rust and .NET parts of the `CLAUDE.md` lint, build and test commands and skip the fourth runtime probe.
- Execution order: tasks run one at a time in task-number order, because a fresh worktree lacks the restored .NET assets that the build command needs.
- Grammar pin: `tree-sitter-typescript = "=0.23.2"` is added against the existing `tree-sitter = "=0.25.10"`, and if it does not build the run stops without changing the `tree-sitter` pin.
- Golden ids: C# Symbol ids, logical identities and Chunk ids are captured in Task 2 before any `src/` edit, and no later task may change the golden file or the test that reads it.
- C# entry point: `ingest::code::syntax::parse_csharp(path, source, max_bytes)` keeps its name, signature and output for the whole plan, because the golden test calls it.
- Extractor location: the TypeScript extractor lives in `src/code/syntax_ts.rs`, and the C# extractor stays in `src/code/syntax.rs` (Gary Davidson, 2026-11-30).
- Grammar choice: the TypeScript extractor picks the TSX grammar for `.tsx` and the TypeScript grammar for `.ts`, `.mts` and `.cts` from the path, and no stored record, setting, flag or output names the grammar.
- Hidden directories: the scanner keeps skipping every hidden directory, so `.next/` and `.turbo/` are absent with and without `--include-generated` (Gary Davidson, 2026-11-30).
- JavaScript: no `.js` file is indexed in any mode, so `*.min.js` is never in a Snapshot.
- Generated list: `node_modules/` and `*.d.ts` are skipped by default, TypeScript files and TypeScript project inputs under `dist/`, `build/` and `coverage/` are skipped by default while C# files and C# project inputs there stay indexed, and `--include-generated` lifts these skips (adopted on review in run ingest-code-typescript-m2--20261130T064236Z, awaiting owner confirmation in the pull request).
- Local declarations: a TypeScript declaration inside a function, method, function-valued binding, type literal, object literal or class expression gets no Symbol, and its bytes stay in the enclosing Symbol's Chunks (adopted on review, awaiting owner confirmation in the pull request).
- Identity widening: a relationship query widens a selected TypeScript Symbol by logical identity only within that Symbol's own Source File, while C# widening still crosses Source Files (adopted on review, awaiting owner confirmation in the pull request).
- Packages directory: the scanner stops skipping directories named `packages` for both Languages, while `Generated` and `generated` stay skipped by default (Gary Davidson, 2026-11-30).
- Envelope language: `projects`, `diagnostics`, `unresolved_relationships` and `semantic_declarations` stay flat top-level lists, and every entry gains a `language` field in the Response Envelope only (Gary Davidson, 2026-11-30).
- Frozen records: the Helper Protocol stays at version 1, and the stored and helper-facing shapes of `ProjectAnalysis`, `Diagnostic`, `Relationship`, `SemanticDeclaration` and `SemanticAnalysis` do not change.
- Status shape: the `status` command's `data.analysis` becomes an object keyed by Language, and each value keeps the fields of today's single block.
- Language keys: the Language values are the lowercase strings `csharp` and `typescript` wherever a Language is stored or printed.
- Helper launch: this plan routes each Language's Source Files to that Language's helper and starts the TypeScript helper with `node <path>`, while the helper itself and its crash, timeout and invalid-response tests belong to Milestone 3.
- TypeScript fingerprint: the helper fingerprint for `typescript` hashes the helper entry file, and Milestone 3 may widen it.
- Concurrent edits: the rule that a Snapshot is not committed when inputs change during indexing keeps its current code, and its acceptance test stays in Milestone 3 where the PRD lists it.
- Stateless script: `scripts/verify-stateless-navigation.py` is updated to read Response Envelope version 2 here, and running it stays an on-demand check because it needs a local Stateless clone.
- Documentation scope: only files with a logic change in this plan enter documentation scope, and a file that changes only by formatting is left out.
- Citations: every new or changed `pub`, `pub(crate)` or `pub(super)` function, struct, enum, trait, type alias, constant and static under `src/` cites `Serves FR-<n>` in its own Documentation Comment, checked per item by `scripts/check-doc-citations.py`.
- No guessed rationale: a comment on code the agent did not write describes what the code does and adds no `[inferred]` mark.
- User documentation: `README.md` and `docs/ingest-code.md` are updated in Milestone 3 under FR-8, not here.
- Accepted risk: `AR-PDF-PAGE-MARKERS` stays as it is and the ignored PDF page-marker test is not touched.
- Out of scope: the `helpers/ingest-code-ts/` scaffold, CI changes, the real-repository TypeScript script, and any change to `IngestCode.Roslyn` output or document-extraction behaviour.

## Open Decisions

- None block this plan; the public TypeScript repository and commit for FR-7 are chosen when the Milestone 3 plan is drafted.

## Task 1: Add the TypeScript grammar and prove it builds against the pinned tree-sitter

```yaml
depends_on: []
write_scope:
  - Cargo.toml
  - Cargo.lock
  - tests/code_ts_syntax.rs
milestone_end: false
```

Add `tree-sitter-typescript = "=0.23.2"` to `Cargo.toml` next to `tree-sitter-c-sharp`, and let Cargo update `Cargo.lock`. Do not change the `tree-sitter` or `tree-sitter-c-sharp` lines.

Create `tests/code_ts_syntax.rs` with two tests that use the grammar crate directly, not any `src/code` function:

- `typescript_grammar_loads` sets `tree_sitter_typescript::LANGUAGE_TYPESCRIPT` on a `tree_sitter::Parser`, parses `export function f(a: number): number { return a; }`, and asserts the root node has no error.
- `tsx_grammar_loads` sets `tree_sitter_typescript::LANGUAGE_TSX`, parses `export const A = () => <div>hi</div>;`, and asserts the root node has no error.

If the crate does not compile, if either grammar fails to load, or if `Cargo.lock` ends up with a second `tree-sitter` version, stop and report it. Do not change the `tree-sitter` pin and do not try another grammar version.

**Acceptance:**
- `grep -q '^tree-sitter-typescript = "=0.23.2"$' Cargo.toml` exits 0
- `grep -q '^tree-sitter = "=0.25.10"$' Cargo.toml` exits 0
- `sh -c 'test "$(grep -c "^name = \"tree-sitter\"$" Cargo.lock)" -eq 1'` exits 0
- `cargo build --locked --bins` exits 0
- `sh -c 'cargo test --locked --test code_ts_syntax -- --exact typescript_grammar_loads tsx_grammar_loads 2>&1 | grep -q "2 passed"'` exits 0

## Task 2: Capture golden C# Symbol, logical and Chunk ids

```yaml
depends_on: [1]
write_scope:
  - tests/golden_csharp_ids.rs
  - tests/fixtures/code/**
milestone_end: false
```

This task runs before any `src/` edit, so the ids it records come from the code at `e914400`.

Create C# fixture files under `tests/fixtures/code/csharp/`. Take their content from the inline sources in `tests/code_syntax.rs`, so that together they cover: file-scoped and block namespaces, partial types, method overloads including `ref` overloads, generic types and methods, explicit interface members, operators, a static constructor, documentation comments in `///` and `/** */` form, one method larger than 256 bytes, and one file with a syntax error. Use at least four files.

Create `tests/golden_csharp_ids.rs` with one test, `csharp_ids_match_golden`. For each fixture file and for each of the two chunk limits 8192 and 256, it calls `ingest::code::syntax::parse_csharp` and builds a record. It compares the records to `tests/fixtures/code/csharp-golden-ids.json` and fails with the first differing path and id. When the environment variable `INGEST_CODE_WRITE_GOLDEN` is `1`, it writes the file and does not compare.

The golden file is one JSON object: `files` is an array of `{ "path", "max_chunk_bytes", "symbols": [{ "id", "logical_id", "qualified_name", "kind" }], "chunks": [{ "id", "strategy" }] }`, in fixture-path order and then source order.

Write the golden file once with `INGEST_CODE_WRITE_GOLDEN=1`, then run the test without the variable.

**Acceptance:**
- `sh -c 'test "$(ls tests/fixtures/code/csharp/*.cs | wc -l)" -ge 4'` exits 0
- `jq -e '[.files[].symbols[]] | length >= 30' tests/fixtures/code/csharp-golden-ids.json` exits 0
- `jq -e '[.files[].chunks[].strategy] | (index("syntax_split") != null) and (index("syntax_error_fallback") != null)' tests/fixtures/code/csharp-golden-ids.json` exits 0
- `jq -e '[.files[].max_chunk_bytes] | unique == [256, 8192]' tests/fixtures/code/csharp-golden-ids.json` exits 0
- `sh -c 'cargo test --locked --test golden_csharp_ids -- --exact csharp_ids_match_golden 2>&1 | grep -q "1 passed"'` exits 0
- `sh -c 'test -z "$(git log --format=%H e914400..$(git log --format=%H --diff-filter=A -1 -- tests/fixtures/code/csharp-golden-ids.json) -- src)"'` exits 0
- `cargo test --locked --test real_documents` exits 0

## Task 3: Record the Milestone 2 decisions

```yaml
depends_on: [2]
write_scope:
  - docs/decisions/**
milestone_end: false
```

Write three decision records under `docs/decisions/ingest-code-typescript-m2/`, each with the frontmatter and body sections that `.claude/skills/_internal/decision-record/SKILL.md` requires. Take the reasoning from this plan's Closed Decisions and from the Open Decisions table in docs/prds/ingest-code-typescript/AERS.md. State only reasoning those sources give, and add no `[inferred]` text.

- `0001-envelope-entry-language.md`: the four shared Response Envelope lists stay flat and every entry carries a `language` field in the envelope only. Rejected: moving the lists under `capabilities.languages`, and adding nothing and deriving the Language from the path.
- `0002-typescript-extractor-location.md`: the TypeScript extractor lives in `src/code/syntax_ts.rs` and the C# extractor is not moved. Rejected: a `src/code/syntax/` directory holding both, and a child module under `syntax.rs`.
- `0003-scanner-directory-rules.md`: hidden directories stay skipped in every mode, `packages` is no longer skipped, and `--include-generated` restores `node_modules/`, `dist/`, `build/`, `coverage/` and `*.d.ts`.

Add the three records to `docs/decisions/INDEX.md` and `docs/decisions/index.json`, keeping the existing entries and the existing schema.

**Acceptance:**
- `test -f docs/decisions/ingest-code-typescript-m2/0001-envelope-entry-language.md` exits 0
- `test -f docs/decisions/ingest-code-typescript-m2/0002-typescript-extractor-location.md` exits 0
- `test -f docs/decisions/ingest-code-typescript-m2/0003-scanner-directory-rules.md` exits 0
- `sh -c 'test "$(grep -c "ingest-code-typescript-m2/000[123]-" docs/decisions/INDEX.md)" -ge 3'` exits 0
- `jq empty docs/decisions/index.json` exits 0
- `sh -c 'test "$(grep -c "ingest-code-typescript-m1/000[123]-" docs/decisions/INDEX.md)" -ge 3'` exits 0
- `sh -c '! grep -rq "\[inferred\]" docs/decisions/ingest-code-typescript-m2'` exits 0

## Task 4: Add the per-item citation check

```yaml
depends_on: [3]
write_scope:
  - scripts/check-doc-citations.py
milestone_end: false
```

Create `scripts/check-doc-citations.py`, a Python 3 script that uses only the standard library and `git`. It is the per-item check for the Citations decision, so that a per-file grep cannot stand in for it.

`python3 scripts/check-doc-citations.py --base <commit> <path>...` looks at every `.rs` file under the given paths that differs from `<commit>`. In each file it finds every item declared `pub`, `pub(crate)` or `pub(super)` that is a function (including `async`, `const` and `unsafe` functions), struct, enum, trait, type alias, constant or static. An item counts as new or changed when any line from the first line of its Documentation Comment to the last line of the item is an added or changed line in `git diff -U0 <commit>`. Each new or changed item must have a `///` Documentation Comment that contains `Serves FR-` followed by a number. Fields, enum variants, private items and modules are not checked. The script prints one line per failing item as `<file>:<line>: <item name>` and exits 1 if any item fails, otherwise it exits 0.

`python3 scripts/check-doc-citations.py --self-test` runs the item finder and the rule on source text held inside the script and exits 0 only if all of these hold: a new public function with no citation fails; the same function with `Serves FR-3.` in its comment passes; an uncited public function whose body alone changed fails; an uncited public function that did not change passes; a private function is ignored; a public field is ignored.

**Acceptance:**
- `python3 -m py_compile scripts/check-doc-citations.py` exits 0
- `python3 scripts/check-doc-citations.py --self-test` exits 0
- `python3 scripts/check-doc-citations.py --base e914400 src` exits 0
- `sh -c '! grep -Eq "^(import|from) (yaml|requests|toml)" scripts/check-doc-citations.py'` exits 0

## Task 5: Extract TypeScript Symbols, logical identities and documentation

```yaml
depends_on: [4]
write_scope:
  - src/code/syntax_ts.rs
  - src/code/syntax.rs
  - src/code/mod.rs
  - tests/code_ts_syntax.rs
milestone_end: false
```

Create `src/code/syntax_ts.rs` and declare it in `src/code/mod.rs`. Its entry point is `pub fn parse_typescript(path: &str, source: &str, max_bytes: usize) -> Result<ParsedFile>`. It picks the TSX grammar when `path` ends in `.tsx` and the TypeScript grammar otherwise. Nothing it returns names the grammar.

In `src/code/syntax.rs`, the only allowed change is widening the visibility of an existing helper to `pub(super)` so the TypeScript extractor can call it. Do not change what `parse_csharp` returns.

A declaration inside a function, method, function-valued binding, type literal, object literal or class expression is local and gets no Symbol. Otherwise the extractor produces one Symbol for each class, abstract class, interface, type alias, enum, namespace, function, generator function, method, arrow-function class field, and top-level or exported `const` binding whose value is a function (FR-4). For every Symbol:

- `language` is `typescript`.
- `logical_id` is SHA-256 over the literal `typescript`, the kind, and the normalized scope and name with generic arity, with no parameter key (ontology F6). Overload signatures and their implementation therefore share one `logical_id`, and each keeps its own `id` and Source Range.
- `id` follows the existing formula: SHA-256 of the path, the logical identity and the occurrence number within the file.
- A `/** */` comment directly above the declaration is its `documentation`.
- Every Source Range counts UTF-8 bytes of the raw source, including a byte-order mark.

Add these tests to `tests/code_ts_syntax.rs`, keeping the two grammar tests from Task 1:

- `ts_extracts_every_symbol_kind`: one source holding each kind listed above yields a Symbol of each kind with `language` equal to `typescript`.
- `ts_overloads_share_logical_identity`: two overload signatures and their implementation have one `logical_id`, three distinct `id` values and three distinct Source Ranges.
- `csharp_overloads_keep_distinct_logical_identities`: two C# overloads parsed with `parse_csharp` have different `logical_id` values.
- `same_named_class_differs_by_language`: a C# class and a TypeScript class with the same scope and name have different `logical_id` values.
- `ts_jsdoc_block_attaches_as_documentation`: a `/** */` comment above a function is that Symbol's `documentation`.
- `tsx_file_parses_jsx_and_reports_typescript`: a `.tsx` source with a JSX element parses without an error Diagnostic, and the serialized `ParsedFile` JSON does not contain the string `tsx` outside the `path` and source text fields.

**Acceptance:**
- `test -f src/code/syntax_ts.rs` exits 0
- `grep -q 'pub fn parse_typescript' src/code/syntax_ts.rs` exits 0
- `sh -c 'cargo test --locked --test code_ts_syntax -- --exact ts_extracts_every_symbol_kind ts_overloads_share_logical_identity csharp_overloads_keep_distinct_logical_identities same_named_class_differs_by_language ts_jsdoc_block_attaches_as_documentation tsx_file_parses_jsx_and_reports_typescript 2>&1 | grep -q "6 passed"'` exits 0
- `sh -c 'cargo test --locked --test golden_csharp_ids -- --exact csharp_ids_match_golden 2>&1 | grep -q "1 passed"'` exits 0
- `cargo test --locked --test code_syntax` exits 0
- `python3 scripts/check-doc-citations.py --base e914400 src` exits 0
- `cargo fmt --all -- --check` exits 0
- `cargo clippy --locked --all-targets -- -D warnings` exits 0

## Task 6: Extract TypeScript import Chunks, call candidates and byte-exact Chunks

```yaml
depends_on: [5]
write_scope:
  - src/code/syntax_ts.rs
  - src/code/syntax.rs
  - tests/code_ts_syntax.rs
milestone_end: false
```

Finish `parse_typescript` (FR-4):

- Each ESM `import` statement becomes an import Chunk in `ParsedFile.imports`, never a declaration Chunk (ontology F21).
- Each call expression and each `new` expression becomes a call Relationship with `resolved` false and no `target_id`.
- A function larger than `max_bytes` is split on statement boundaries with the `syntax_split` strategy. A single statement larger than `max_bytes`, and a file with a syntax error, use the same labelled fallbacks as the C# extractor.
- Every Chunk's `text` equals the source bytes over its Source Range. There is no Markdown normalization, whitespace trimming or line-ending change.

The same visibility-only rule applies to `src/code/syntax.rs` as in Task 5.

Add these tests to `tests/code_ts_syntax.rs`:

- `ts_imports_are_import_chunks`: named, default, namespace and type-only `import` statements each appear in `imports`, and none appears among the declaration Chunks.
- `ts_calls_and_new_are_unresolved_candidates`: a call and a `new` expression each produce a call Relationship with `resolved` false and `target_id` absent.
- `ts_oversized_function_splits_on_statements`: with a small `max_bytes`, a long function yields `syntax_split` Chunks whose texts joined in order equal the function's bytes.
- `ts_chunk_text_equals_source_bytes`: for four sources (one starting with a UTF-8 byte-order mark, one with CRLF line endings, one with emoji in identifiers' comments and strings, and one `.tsx` source with JSX), every Chunk and every import Chunk satisfies `chunk.text == source[range.start_byte..range.end_byte]`, and every range end falls on a character boundary.
- `ts_broken_syntax_uses_labelled_fallback`: a source with a syntax error yields a `syntax_error_fallback` Chunk and an error Diagnostic, and the call returns `Ok`.
- `ts_file_without_declarations_is_valid`: a source holding only a comment returns `Ok` with no Symbols.

**Acceptance:**
- `sh -c 'cargo test --locked --test code_ts_syntax -- --exact ts_imports_are_import_chunks ts_calls_and_new_are_unresolved_candidates ts_oversized_function_splits_on_statements ts_chunk_text_equals_source_bytes ts_broken_syntax_uses_labelled_fallback ts_file_without_declarations_is_valid 2>&1 | grep -q "6 passed"'` exits 0
- `cargo test --locked --test code_ts_syntax` exits 0
- `sh -c 'cargo test --locked --test golden_csharp_ids -- --exact csharp_ids_match_golden 2>&1 | grep -q "1 passed"'` exits 0
- `cargo test --locked --test code_syntax` exits 0
- `python3 scripts/check-doc-citations.py --base e914400 src` exits 0
- `cargo fmt --all -- --check` exits 0
- `cargo clippy --locked --all-targets -- -D warnings` exits 0

## Task 7: Assign a Language to each Source File and index both Languages into one Code Index

```yaml
depends_on: [6]
write_scope:
  - src/code/**
  - src/bin/ingest-code.rs
  - tests/code_cli.rs
  - tests/code_index.rs
  - tests/code_semantic.rs
  - tests/code_syntax.rs
  - tests/code_ts_syntax.rs
milestone_end: false
```

Make the scanner and the index update language-keyed (FR-3). `tests/golden_csharp_ids.rs` and `tests/fixtures/code/**` are outside this task's write scope on purpose.

Scanner (`src/code/scan.rs`):

- A Source File's Language comes from its extension: `.cs` is `csharp`; `.ts`, `.tsx`, `.mts` and `.cts` are `typescript`. No other extension is a Source File, so `.js` and `.jsx` are never indexed.
- `tsconfig.json`, `tsconfig.*.json`, `package.json`, `pnpm-lock.yaml` and `package-lock.json` are tracked as index inputs alongside the C# project inputs.
- Default skips: skip TypeScript files and TypeScript project inputs under directories named `dist`, `build` and `coverage`, leave C# files and C# project inputs there indexed, and add the file pattern `*.d.ts`; remove `packages`; keep `bin`, `obj`, `vendor`, `node_modules`, `Generated`, `generated` and the C# generated-file rules. `--include-generated` lifts all of these.
- Hidden directories stay skipped in every mode. The existing rule for dot-named source files applies to TypeScript files as well.
- A TypeScript source that is not UTF-8 aborts the update with the same kind of error as a C# source.

Model and index (`src/code/model.rs`, `src/code/index.rs`):

- Add a Language type whose serialized values are `csharp` and `typescript`, with a function that maps a path to its Language.
- `update_index` dispatches each Source File to `parse_csharp` or `parse_typescript` by Language.
- A parsed Source File is reused only when the stored row for the same path has the same content hash. Grammar is not part of the key.
- `PARSER_VERSION` becomes one composite string naming the tree-sitter version, both grammar crate versions and both extractor versions. `SCHEMA_VERSION` becomes 2. An index written by the old versions is invalidated and rebuilt on the next update.

Semantic analysis in this task: the C# helper request holds only `csharp` Source Files. The stored shape of settings and semantic results does not change until Task 8.

Update any existing test that asserts the old `PARSER_VERSION` or `SCHEMA_VERSION` value. Add these tests to `tests/code_index.rs`:

- `languages_are_assigned_by_extension`: files `A.cs`, `b.ts`, `c.tsx`, `d.mts`, `e.cts` and `f.js` produce Symbols with `language` `csharp` for the first and `typescript` for the next four, `f.js` is not in the Snapshot, and the serialized Index State and file rows contain no Language value `tsx`.
- `mixed_repository_shares_one_code_index`: a repository with `.cs` and `.tsx` files has exactly one `.ingest-code/index.sqlite`, and its `files` table holds rows for both Languages.
- `renaming_ts_to_tsx_reparses`: after indexing `a.ts`, renaming it to `a.tsx` with identical content gives update stats `deleted == 1`, `parsed == 1` and `reused == 0`.
- `generated_and_vendor_typescript_is_skipped_by_default`: TypeScript files under `node_modules/`, `dist/`, `build/` and `coverage/`, and a `types.d.ts`, are absent by default and present with `include_generated`; files under `.next/` and `.turbo/` and a `lib.min.js` are absent in both modes.
- `packages_directory_is_indexed_by_default`: `packages/app/src/a.ts` is in the Snapshot with default settings.
- `typescript_inputs_mark_snapshot_stale`: changing `tsconfig.json`, then `tsconfig.build.json`, then `package.json`, then `pnpm-lock.yaml`, then `package-lock.json` each makes `freshness` report `stale` with that path in `changed_inputs`.
- `changed_file_replaces_its_row`: after a file's content changes and the index updates, the `files` table has exactly one row for that path with the new content hash.
- `old_schema_or_parser_version_invalidates`: a stored state with `schema_version` 1 or the old parser version string is rebuilt on the next update with `invalidated == true`.
- `empty_and_single_language_repositories_index`: an empty repository, a C#-only repository and a TypeScript-only repository each produce a valid Snapshot.

**Acceptance:**
- `sh -c 'cargo test --locked --test code_index -- --exact languages_are_assigned_by_extension mixed_repository_shares_one_code_index renaming_ts_to_tsx_reparses generated_and_vendor_typescript_is_skipped_by_default packages_directory_is_indexed_by_default typescript_inputs_mark_snapshot_stale changed_file_replaces_its_row old_schema_or_parser_version_invalidates empty_and_single_language_repositories_index 2>&1 | grep -q "9 passed"'` exits 0
- `grep -Eq 'pub const SCHEMA_VERSION: u32 = 2;' src/code/model.rs` exits 0
- `sh -c 'grep -A3 "pub const PARSER_VERSION" src/code/model.rs | grep -q "tree-sitter-0.25.10" && grep -A3 "pub const PARSER_VERSION" src/code/model.rs | grep -q "c-sharp-0.23.5" && grep -A3 "pub const PARSER_VERSION" src/code/model.rs | grep -q "typescript-0.23.2"'` exits 0
- `sh -c 'cargo test --locked --test golden_csharp_ids -- --exact csharp_ids_match_golden 2>&1 | grep -q "1 passed"'` exits 0
- `cargo test --locked` exits 0
- `python3 scripts/check-doc-citations.py --base e914400 src` exits 0
- `cargo fmt --all -- --check` exits 0
- `cargo clippy --locked --all-targets -- -D warnings` exits 0

## Task 8: Hold settings, helper fingerprints and Semantic Analysis per Language and add the helper flags

```yaml
depends_on: [7]
write_scope:
  - src/code/**
  - src/bin/ingest-code.rs
  - tests/code_cli.rs
  - tests/code_index.rs
  - tests/code_semantic.rs
  - tests/code_syntax.rs
  - tests/code_ts_syntax.rs
milestone_end: false
```

Make Index State and helper handling per Language (FR-3, FR-10 and the syntax half of FR-9).

Model:

- In `IndexSettings`, the single helper path and single project become maps keyed by Language. `configuration` and `target_framework` stay as they are and apply to C# only.
- In `IndexState`, the helper fingerprint and the Semantic Analysis become maps keyed by Language. A Language has a Semantic Analysis entry only when the Snapshot has Source Files in that Language.
- `SemanticAnalysis` and the other Helper Protocol structures keep their shape.

Helper routing (`src/code/semantic.rs`, `src/code/index.rs`):

- Each Language's analysis runs separately and receives only that Language's Source Files. The C# helper is started with `dotnet <dll>` as today. The TypeScript helper is started with `node <path>`, with the same timeout, 64 MiB output cap, kill-on-drop and response validation.
- The TypeScript request sends the TypeScript project path as `project`, and sends `configuration` and `target_framework` unchanged; the helper ignores them.
- A helper that is missing, cannot be started, or fails in any way makes that Language's Semantic Analysis `unavailable` with one warning Diagnostic. The index command still succeeds, the other Language's analysis is not changed, and syntax lookup keeps working for both Languages. The TypeScript adapter's Diagnostic uses its own `origin` value, different from `roslyn-adapter`.
- A Language's analysis is refreshed when its inputs, its helper fingerprint or its previous status call for it, by the rule the single analysis uses today, applied per Language.
- The C# helper fingerprint keeps its current formula. The TypeScript fingerprint hashes the helper entry file.
- `freshness` reports a changed or missing helper per Language.

CLI (`src/bin/ingest-code.rs`):

- `index` accepts `--csharp-helper <dll>`, `--ts-helper <mjs>` and `--ts-project <path>`. `--helper` means the same as `--csharp-helper`. Giving `--helper` and `--csharp-helper` together is an argument error: exit code 2 and an `INVALID_ARGUMENT` error object.
- `--project`, `--configuration` and `--target-framework` keep their meaning for C#.

The Response Envelope keeps its version 1 shape in this task. Until Task 9 replaces it, `capabilities.semantic_status` and the three capability flags report the `csharp` analysis, or `disabled` when the Snapshot has no C# files, and the `status` command's `analysis` block does the same.

Add these tests:

- `tests/code_semantic.rs` :: `typescript_helper_missing_reads_unavailable_and_syntax_lookup_works`: a mixed repository indexed with semantic analysis on and no TypeScript helper has `typescript` status `unavailable` with a warning Diagnostic, and exact lookup of a C# Symbol and a TypeScript Symbol both succeed.
- `tests/code_semantic.rs` :: `one_language_failing_leaves_the_other_unchanged`: with a TypeScript helper path that does not exist and a C# helper path that does not exist, each Language has its own `unavailable` analysis with its own `origin`; when `INGEST_CODE_ROSLYN_HELPER` is set, the C# analysis is `complete` or `incomplete` while `typescript` is `unavailable`.
- `tests/code_semantic.rs` :: `language_without_source_files_has_no_analysis`: a C#-only repository has no `typescript` entry in the stored Semantic Analysis map.
- `tests/code_semantic.rs` :: `helper_request_carries_only_its_language_and_protocol_one`: the request built for the C# helper lists only `.cs` paths and `protocol_version` 1, and the request built for the TypeScript helper lists only TypeScript paths and `protocol_version` 1.
- `tests/code_semantic.rs` :: `out_of_bounds_and_split_character_ranges_are_rejected`: `validate_response` rejects a response whose range for a TypeScript file ends beyond the file length, and one whose range end splits a multi-byte character.
- `tests/code_cli.rs` :: `helper_and_csharp_helper_together_is_an_argument_error`: the command exits with code 2 and prints an error object with code `INVALID_ARGUMENT`.
- `tests/code_cli.rs` :: `helper_flag_is_an_alias_for_csharp_helper`: `index --helper X` and `index --csharp-helper X` store the same settings.
- `tests/code_cli.rs` :: `ts_helper_and_ts_project_flags_are_stored`: `index --ts-helper X --ts-project tsconfig.json` succeeds on a TypeScript repository and `status` shows both values in the stored settings.

**Acceptance:**
- `sh -c 'cargo test --locked --test code_semantic -- --exact typescript_helper_missing_reads_unavailable_and_syntax_lookup_works one_language_failing_leaves_the_other_unchanged language_without_source_files_has_no_analysis helper_request_carries_only_its_language_and_protocol_one out_of_bounds_and_split_character_ranges_are_rejected 2>&1 | grep -q "5 passed"'` exits 0
- `sh -c 'cargo test --locked --test code_cli -- --exact helper_and_csharp_helper_together_is_an_argument_error helper_flag_is_an_alias_for_csharp_helper ts_helper_and_ts_project_flags_are_stored 2>&1 | grep -q "3 passed"'` exits 0
- `sh -c './target/debug/ingest-code index --help | grep -q -- "--csharp-helper" && ./target/debug/ingest-code index --help | grep -q -- "--ts-helper" && ./target/debug/ingest-code index --help | grep -q -- "--ts-project"'` exits 0
- `sh -c 'cargo test --locked --test golden_csharp_ids -- --exact csharp_ids_match_golden 2>&1 | grep -q "1 passed"'` exits 0
- `dotnet build helpers/IngestCode.Roslyn/IngestCode.Roslyn.csproj --no-restore` exits 0
- `sh -c 'INGEST_CODE_ROSLYN_HELPER="$PWD/helpers/IngestCode.Roslyn/bin/Debug/net10.0/IngestCode.Roslyn.dll" cargo test --locked'` exits 0
- `sh -c '! git diff --name-only e914400 -- helpers | grep -q .'` exits 0
- `python3 scripts/check-doc-citations.py --base e914400 src` exits 0
- `cargo fmt --all -- --check` exits 0
- `cargo clippy --locked --all-targets -- -D warnings` exits 0

## Task 9: Move every response to Response Envelope version 2

```yaml
depends_on: [8]
write_scope:
  - src/code/**
  - src/bin/ingest-code.rs
  - tests/code_cli.rs
  - tests/code_index.rs
  - tests/code_semantic.rs
  - tests/code_syntax.rs
  - tests/code_ts_syntax.rs
  - scripts/verify-stateless-navigation.py
milestone_end: false
```

Give the Response Envelope its own version and its per-Language shape (FR-10).

- Split `PROTOCOL_VERSION` in `src/code/model.rs` into two constants, `HELPER_PROTOCOL_VERSION` and `RESPONSE_ENVELOPE_VERSION`, and remove the old name: the Helper Protocol version, which stays 1 and is the only one used in helper requests and in `validate_response`, and the Response Envelope version, which is 2 and is the only one printed as `protocol_version` in CLI output.
- Every CLI response prints `protocol_version` 2, including the `INVALID_ARGUMENT` and `CODE_INDEX_ERROR` error objects.
- Remove `capabilities.semantic_status`, `capabilities.resolved_references`, `capabilities.call_graph` and `capabilities.implementations`.
- Add `capabilities.languages`, an object keyed by Language. A Language appears only when the Snapshot has Source Files in it. Each value has `semantic_status` (`disabled`, `unavailable`, `incomplete` or `complete`), `helper_version` (string or null), and the booleans `resolved_references`, `call_graph` and `implementations`, computed per Language by the rule the single flags use today.
- `capabilities.syntax`, `exact_lookup`, `lexical_search` and `coverage_notes` do not change.
- Every entry of `projects`, `diagnostics`, `unresolved_relationships` and `semantic_declarations` carries a `language` field. Add it in the envelope only, with envelope-side wrapper types; do not add a field to the stored or helper-facing structures. A file-level entry takes the Language of its path; an entry from a helper run takes the Language that run analysed.
- The existing totals and the 100-entry limits on those lists keep their meaning across both Languages.
- The `status` command's `data.analysis` is an object keyed by Language, each value holding the fields of today's block.
- Remove the transitional single-Language reporting that Task 8 left in place.

Update `scripts/verify-stateless-navigation.py` to read the version 2 shape: `capabilities.languages.csharp` in place of the removed fields, and `data.analysis.csharp` in place of the single block. Keep its `--helper` argument and its results-file format.

Update existing tests that read the removed fields. Add these tests to `tests/code_cli.rs`:

- `every_response_carries_envelope_version_2`: `index`, `status`, `outline`, `search`, `context`, one symbol lookup, an invalid command and a `status` call on an unindexed repository each print `protocol_version` 2.
- `capabilities_report_each_language_present`: a mixed repository's response has `capabilities.languages.csharp` and `capabilities.languages.typescript`, each with `semantic_status`, `helper_version`, `resolved_references`, `call_graph` and `implementations`; a C#-only repository's response has no `typescript` key; no response has `capabilities.semantic_status`, `capabilities.resolved_references`, `capabilities.call_graph` or `capabilities.implementations`.
- `shared_lists_carry_language_on_every_entry`: in a mixed repository with a syntax error in one file of each Language and unresolved calls in both, every entry of `diagnostics` and `unresolved_relationships` has `language` equal to the Language of its path.
- `status_reports_one_analysis_block_per_language`: `status` on a mixed repository has `data.analysis.csharp.status` and `data.analysis.typescript.status`.
- `lookup_commands_return_both_languages`: `search`, `outline` and a symbol lookup on a mixed repository each return results from a `.cs` file and from a `.ts` file.

**Acceptance:**
- `sh -c 'cargo test --locked --test code_cli -- --exact every_response_carries_envelope_version_2 capabilities_report_each_language_present shared_lists_carry_language_on_every_entry status_reports_one_analysis_block_per_language lookup_commands_return_both_languages 2>&1 | grep -q "5 passed"'` exits 0
- `sh -c '! grep -rn "PROTOCOL_VERSION" src | grep -v "HELPER_PROTOCOL_VERSION" | grep -v "RESPONSE_ENVELOPE_VERSION" | grep -q .'` exits 0
- `grep -Eq 'pub const HELPER_PROTOCOL_VERSION: u32 = 1;' src/code/model.rs` exits 0
- `grep -Eq 'pub const RESPONSE_ENVELOPE_VERSION: u32 = 2;' src/code/model.rs` exits 0
- `sh -c '! grep -q "\"protocol_version\":1" src/bin/ingest-code.rs'` exits 0
- `python3 -m py_compile scripts/verify-stateless-navigation.py` exits 0
- `sh -c '! grep -Eq "capabilities\"\]\[\"(semantic_status|call_graph|resolved_references|implementations)\"" scripts/verify-stateless-navigation.py'` exits 0
- `sh -c 'cargo test --locked --test golden_csharp_ids -- --exact csharp_ids_match_golden 2>&1 | grep -q "1 passed"'` exits 0
- `dotnet build helpers/IngestCode.Roslyn/IngestCode.Roslyn.csproj --no-restore` exits 0
- `sh -c 'INGEST_CODE_ROSLYN_HELPER="$PWD/helpers/IngestCode.Roslyn/bin/Debug/net10.0/IngestCode.Roslyn.dll" cargo test --locked'` exits 0
- `python3 scripts/check-doc-citations.py --base e914400 src` exits 0
- `cargo fmt --all -- --check` exits 0
- `cargo clippy --locked --all-targets -- -D warnings` exits 0

## Task 10: Prove syntax navigation needs no network and trace Milestone 2 acceptance

```yaml
depends_on: [9]
write_scope:
  - src/code/**
  - src/bin/ingest-code.rs
  - tests/code_cli.rs
  - tests/code_index.rs
  - tests/code_semantic.rs
  - tests/code_syntax.rs
  - tests/code_ts_syntax.rs
  - scripts/check-doc-citations.py
  - scripts/verify-stateless-navigation.py
  - docs/prds/ingest-code-typescript/PRD.md
milestone_end: true
```

This task enforces the plan's cross-file rules, so its write scope covers every file a rule can fail on. The golden file and its test stay outside it.

No-network proof (syntax half of FR-9): add `tests/code_cli.rs` :: `mixed_syntax_navigation_needs_no_provider_or_key`. It runs `index`, `status`, `outline`, `search`, `context` and one symbol lookup on a mixed C# and TypeScript repository with `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GITHUB_TOKEN` and `OLLAMA_HOST` removed from the child environment and no helper flag, and asserts every command succeeds and returns results for both Languages.

Run every gate below and fix whatever fails, within the write scope. Then, in `docs/prds/ingest-code-typescript/PRD.md`, tick each Milestone 2 acceptance box that the tests named in this plan prove, and the Milestone 3 boxes "Passing two helpers for one Language is impossible through the CLI" and "Every CLI response carries Response Envelope version 2". Change only `- [ ]` to `- [x]` on those lines. Leave unticked any box whose test does not pass, and report it.

**Acceptance:**
- `sh -c 'cargo test --locked --test code_cli -- --exact mixed_syntax_navigation_needs_no_provider_or_key 2>&1 | grep -q "1 passed"'` exits 0
- `sh -c '! grep -rEn "reqwest|crate::llm|std::net|tokio::net|hyper::" src/code src/bin/ingest-code.rs | grep -q .'` exits 0
- `sh -c 'cargo test --locked --test golden_csharp_ids -- --exact csharp_ids_match_golden 2>&1 | grep -q "1 passed"'` exits 0
- `sh -c 'test "$(git log --format=%H e914400..HEAD -- tests/fixtures/code tests/golden_csharp_ids.rs | wc -l)" -eq 1'` exits 0
- `sh -c '! git diff --name-only e914400 -- helpers tests/real_documents.rs tests/unit_tests.rs tests/fixtures/corpus src/extract src/strategy src/store src/llm | grep -q .'` exits 0
- `sh -c '! grep -rq "\[inferred\]" src helpers'` exits 0
- `python3 scripts/check-doc-citations.py --base e914400 src` exits 0
- `cargo fmt --all -- --check` exits 0
- `cargo clippy --locked --all-targets -- -D warnings` exits 0
- `dotnet build helpers/IngestCode.Roslyn/IngestCode.Roslyn.csproj --no-restore -warnaserror` exits 0
- `cargo build --locked --bins` exits 0
- `sh -c 'INGEST_CODE_ROSLYN_HELPER="$PWD/helpers/IngestCode.Roslyn/bin/Debug/net10.0/IngestCode.Roslyn.dll" cargo test --locked'` exits 0
- `dotnet test helpers/IngestCode.Roslyn.Tests/IngestCode.Roslyn.Tests.csproj --no-restore` exits 0
- `./target/debug/ingest --version` exits 0
- `./target/debug/ingest-code --version` exits 0
- `sh -c 'printf "{\"protocol_version\":99,\"root\":\".\",\"project\":null,\"configuration\":\"Debug\",\"target_framework\":null,\"files\":[]}" | dotnet helpers/IngestCode.Roslyn/bin/Debug/net10.0/IngestCode.Roslyn.dll | grep -q "\"unavailable\""'` exits 0
- `sh -c 'test "$(sed -n "/^Milestone 2$/,/^Milestone 3$/p" docs/prds/ingest-code-typescript/PRD.md | grep -c "^- \[ \]")" -eq 0'` exits 0
- `sh -c 'test "$(sed -n "/^Milestone 2$/,/^Milestone 3$/p" docs/prds/ingest-code-typescript/PRD.md | grep -c "^- \[x\]")" -eq 14'` exits 0
- `sh -c 'test "$(sed -n "/^Milestone 3$/,\$p" docs/prds/ingest-code-typescript/PRD.md | grep -c "^- \[x\]")" -eq 2'` exits 0
