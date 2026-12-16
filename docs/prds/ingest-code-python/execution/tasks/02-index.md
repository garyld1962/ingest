---
task: 2
title: Index Python files with freshness and semantic status (v2)
depends_on: [1]
write_scope:
  - src/code/model.rs
  - src/code/scan.rs
  - src/code/index.rs
  - src/code/semantic.rs
  - tests/code_index.rs
  - tests/code_semantic.rs
test_cases: [TC-11, TC-12, TC-13, TC-14, TC-15, TC-16, TC-17]
lane: deep
lane_reason: Clause 1 applies because src/code/model.rs matches the src/code/** adversarial trigger.
milestone_end: false
---

Consume Task 1's parse_python. Add Language::Python, lowercase serde and as_str, exact py/pyi extensions in from_path with an exact setup.py basename exception. Preserve mixed-case cs and exact TypeScript suffixes. In scan classify pyproject.toml, setup.cfg, setup.py and pyrightconfig.json before the early continue and UTF-8 branch, hashing raw bytes only. Label invalid Python source with path and language.

Filter Python inputs by parent components only. Skip __pycache__, venv, site-packages, *.egg-info, build and dist unless include_generated. Preserve common excludes, ignores, symlink rules and hidden descendants in both modes, including .venv, .mypy_cache, .pytest_cache, .ruff_cache and .tox. Test .pyc, .pyo, .pyd, .ipynb, .pyw, .PY and .PYI negatives and a coverage directory positive. Verify a config-only tree contributes no Language. Do not prune shared parents globally.

In model.rs append +ingest-code-python-v1/python-0.25.0 to PARSER_VERSION. Keep schema 2. In update_index replace the wildcard C# path with explicit language dispatch including Python, returning an error for unclassified source. Keep scan, open, begin_update, state comparison, reuse or parse, analyses, rescan and store.update in that order. CodeStore already clears on invalidation. Test the previous literal stamp ingest-code-csharp-v1+ingest-code-typescript-v1/tree-sitter-0.25.10/c-sharp-0.23.5/typescript-0.23.2 by rewriting only state JSON in an isolated database. Check parsed, reused, deleted and invalidated independently. Change config bytes without changing length and compare changed_inputs. Inspect persisted rows after failed indexing.

For TC-13 isolate config-driven refresh from the automatic retry of unavailable analyses. In a separate root with only A.cs and the config, seed the persisted C# status as complete in state JSON with semantic enabled and no helper. Verify an unchanged run retains it without refresh. Change only the config and assert refresh to unavailable with one reused source. Repeat independently for each config.

In semantic.rs return None for Python in language_fingerprint. Bail in invoke before helper lookup, runtime launch or request construction. Map that error in analyze to python-adapter warning, unavailable, protocol 1 and empty compiler facts. Preserve disabled handling in update_index and language isolation. Use a temporary executable marker fixture on Unix for TC-17 and check that the marker stays absent on repeated updates. Assert the Python-specific refusal message distinguishes the missing adapter from an attempted launch that failed. Check helper_request for C# and TypeScript excludes .py and .pyi in a mixed root. Preserve both other adapters and their existing tests.

### Required tests

- TC-11 (Index) A.cs, b.ts, c.py and d.pyi share four rows in one SQLite index and deleting or renaming Python files updates paths and counts.
- TC-12 (Index) In both modes compare exact source and input sets for all suffixes, excluded parents, hidden directories, ignored files, nested setup.py, build/A.cs and venv/b.ts.
- TC-13 (Index) Editing each config alone changes exactly its freshness path, triggers semantic refresh when enabled and reuses all unchanged source rows.
- TC-14 (Index) A schema-2 snapshot with the literal pre-Python parser stamp reads stale, reparses every file once and reuses all on the next identical update.
- TC-15 (Index) An invalid UTF-8 .py aborts indexing and the previous stored files and state remain readable and unchanged.
- TC-16 (Semantic) Python moves from disabled to unavailable to disabled to absent on removal with no helper hash or compiler facts and other language analyses intact.
- TC-17 (Semantic) A supplied Python helper path through Rust settings never runs or produces a fingerprint, even on an unavailable retry.

**Acceptance:**
- `cargo test --locked --test code_index --test code_semantic` exits 0
- `cargo test --locked --test code_py_syntax` exits 0
- `cargo build --locked --bin ingest-code` exits 0
