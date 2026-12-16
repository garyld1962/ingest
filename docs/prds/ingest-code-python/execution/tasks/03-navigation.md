---
task: 3
title: Navigate mixed snapshots through the offline CLI (v3)
depends_on: [2]
write_scope:
  - src/code/query.rs
  - src/bin/ingest-code.rs
  - tests/code_cli.rs
test_cases: [TC-18, TC-19, TC-20, TC-21, TC-22]
lane: deep
lane_reason: Clause 1 applies because src/code/query.rs matches the src/code/** adversarial trigger.
milestone_end: true
---

Use Task 2's language and indexed snapshots. In Commands::Index add --no-semantic conflicting with --semantic at clap parsing, handle it in run and preserve default semantic=false. Update explicit help to name Python. Keep helper/project maps C# and TypeScript only. Never add a Python helper or a capabilities subcommand. Verify conflict before writes (exit 2, v2 INVALID_ARGUMENT) and invalid UTF-8 (exit 1, v2 CODE_INDEX_ERROR). Assert status.data.analysis.python and capabilities.languages.python agree, helper_version null, compiler totals zero, resolved_references/call_graph/implementations false. Check absence after deleting the last Python source.

In Snapshot::relationships keep each Python candidate once without the existing path/start-only suppression. Preserve the other languages' suppression and stable sorting. In related generalize TypeScript's file-local logical grouping to Python, preserving cross-file C# partial and semantic widening. Follow source_id for callees. For callers, references and implementations supplement target_id matches only for unresolved Python edges of the requested kind with exact bare target_name matching one logical group among same-file symbols by simple name, selected by this query. Do not mutate edges or follow candidates transitively. Leave related context resolved-only.

Use run_offline with a fresh root and provider variables removed. Inspect the syntax path for network or model calls. Keep existing two-language fixtures separate. Assert protocol_version 2 and flat projects, diagnostics, unresolved_relationships and semantic_declarations with language on every entry. Exercise nonempty Python diagnostics and candidates and check selected paths, hashes and totals before sampling. Use a generous context budget for imports and a smaller budget forcing omission or a UTF-8-safe split. Compare slices with original files.

For TC-20 use two same-name definitions calling distinct functions in a.py, another in b.py and a.pyi with an ellipsis body. Verify file-local outgoing calls by each id, zero from the stub and the union by name. For TC-21 include unique Base, Child(Base), read and call sites, two classes defining the same method, dotted calls, foreign-only names and factory()(). Assert candidate fields and exact paths in each direction.

### Required tests

- TC-18 (CLI) With provider variables removed, a mixed index returns v2 status, capabilities, outline, find-symbol, find-method, search and byte-exact budgeted context including imports.
- TC-19 (CLI) Default and --no-semantic agree, --semantic adds a tagged warning and false semantic flags, and conflicting switches in either order fail before DB creation.
- TC-20 (CLI) Exact ids group two same-file overloads but exclude a second module and stub, while a name selector includes all selected files.
- TC-21 (CLI) Reverse queries return direct unique same-file candidates only, rejecting ambiguous, dotted and foreign targets and retaining both nested calls in outgoing results.
- TC-22 (CLI) Malformed Python plus valid calls yields flat language-tagged diagnostics and unresolved entries, exact repository and selected counts and no fabricated Python projects or declarations.

**Acceptance:**
- `cargo test --locked --test code_cli` exits 0
- `cargo test --locked --test code_py_syntax --test code_index --test code_semantic --test code_syntax --test code_ts_syntax` exits 0
