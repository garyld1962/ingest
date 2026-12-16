# Python source navigation, milestone 1

## Problem and outcome

Developers and coding agents can navigate C# and TypeScript in one checkout. At `7bceae1`, Python files disappear at `Language::from_path`. A user tracing a call in a Python service should be able to find its definition, inspect the original bytes and judge how much evidence supports each link, even offline.

## Scope and starting state

Extend the existing Rust library and `ingest-code` binary. Keep the document pipeline, both compiler adapters, C# partial grouping, TypeScript overload grouping and their identifiers unchanged. The [ontology](ONTOLOGY.md) extends the TypeScript baseline. Requirement numbers below belong to this feature and retain the repository meanings of FR-2, FR-4 and FR-9.

## Functional requirements

### FR-1. Select inputs and keep the snapshot fresh

Use the existing ignore-aware, non-following walk. Keep the common exclusions and hidden-file policy. Check the exact basename first at every depth. Hash `pyproject.toml`, `setup.cfg`, `setup.py` and `pyrightconfig.json` as inputs only. Never decode setup.py as source or execute it. Accept only exact lowercase `.py` and `.pyi` for Python, including `__init__.py`. Exclude .pyc, .pyo, .pyd, .ipynb, .pyw and uppercase variants in both modes.

Apply the Python directory rule to Python sources and configs by relative parent component. Skip `__pycache__`, `venv`, `site-packages`, `*.egg-info`, `build` and `dist` unless `--include-generated`. Never restore hidden descendants such as .venv, .mypy_cache, .pytest_cache, .ruff_cache and .tox. Preserve TypeScript's coverage rule and C# under build. An invalid UTF-8 source fails the update with its language and path.

Keep one `.ingest-code/index.sqlite` per canonical root. Append `+ingest-code-python-v1/python-0.25.0` to the current model.rs PARSER_VERSION. Keep SCHEMA_VERSION 2. A read reports a mismatched stamp as stale. The next index clears cached rows and reparses all languages. Otherwise reuse unchanged raw SHA-256 source hashes under unchanged root, settings and versions. Config changes affect freshness and semantic refresh even when no source needs parsing. Remove deleted rows, treat renames as delete plus insert and preserve the old snapshot on failure. Retain the second input scan and equality check before committing under BEGIN IMMEDIATE.

### FR-2. Explain the new public contract

Use `//!` on new Rust modules and `///` on public types, fields, enums, variants, traits and functions. Explain the invariant or failure each choice addresses. Modules and types cite `Serves FR-<n>`. Leave no `[inferred]` markers. Keep help explicit where clap derives it from comments.

### FR-3. Identify declarations

Pin `tree-sitter-python = "=0.25.0"` with tree-sitter 0.25.10. Export `src/code/syntax_py.rs` with `pub fn parse_python(path: &str, source: &str, max_bytes: usize) -> anyhow::Result<ParsedFile>`.

Walk direct module and indexed class suite members, unwrapping decorators once. Emit `class` for classes including nested classes, `function` for module def and async def, and `method` for either form in classes including __init__, staticmethod, classmethod and property accessors. Skip definitions inside conditionals and functions, lambdas, all variables, constants, fields, import bindings and type aliases. Set language to `python`, partial to false and documentation to the empty string. Keep docstrings in source. Record enclosing classes outermost first.

For F6, normalized_scope_and_name equals qualified_name. Join exact class identifiers and the leaf with dots, preserving Unicode spelling and case. Omit parameter lists, type parameters, decorators, packages, directories and filenames, including __init__.py. Hash UTF-8 as lowercase hex SHA-256 with single NUL separators and no trailing separator.

```text
logical_id = SHA-256("python" + NUL + kind + NUL + normalized_scope_and_name)
id = SHA-256(relative_slash_path + NUL + logical_id + NUL + decimal_occurrence)
```

Count occurrences per logical_id in file order from zero. A .pyi overload and its .py definition may share logical_id. Their ids and relationship groups stay separate.

### FR-4. Preserve bytes

Use SourceRange::new on unmodified UTF-8 for every range. Count the BOM, preserve CRLF, number lines from one and byte columns from zero, and use exclusive ends on character boundaries. Both source_range and declaration_range start at the first decorator @ or the first class, async or def token and end at the definition node's end byte. Exclude preceding indentation, comments and the following line break. Signature runs from the same start through the header colon. Every Chunk.text equals `source[start_byte..end_byte]`.

Use symbol chunks for functions and methods, type_header through the class colon and type_context for remaining class gaps between member declarations. Use the existing path, owner id or empty string, decimal start, decimal end and strategy hash with NUL separators. Reject limits below four bytes. Split oversized declaration and file chunks at the last fitting statement/member end, then at the largest fitting character boundary (syntax_split or text_split). A nonempty file without declarations gets file coverage. On syntax errors keep recoverable facts, add a tree-sitter warning and cover all bytes with syntax_error_fallback pieces retaining that label. Empty source has no chunks.

### FR-5. Show syntax evidence

Keep one separate, unowned import Chunk per import statement, including local imports. Preserve the entire node even for long imports. Cover `import a`, `import a as b`, `from pkg.mod import x, y as z`, `from . import x` and `from ..sub import y`. Never resolve imports.

Emit unresolved Relationships with the nearest indexed enclosing Symbol id or null at module level, null target_id and project, and reason `syntax candidate`. For calls use the full call range and callee expression text. For each positional class base use its expression range and spelling with kind implementation and the derived class as source. Skip metaclass keywords. For references use bare identifiers in load expressions and whole dotted attribute reads, excluding binding sites, declaration names, import syntax, keyword labels, callees and bases themselves. Visit call arguments for reads. Preserve distinct nested calls even at equal start offsets. Keep existing C# and TypeScript semantic suppression.

In Snapshot::related, widen each Python selection by (path, logical_id). Name and logical selectors may select multiple files initially. Callees follow source_id. Callers, references and implementations also accept Python candidates whose exact bare target_name identifies just one logical group by simple name in that file and that group is selected. Return direct candidates only, still resolved=false. Omit ambiguous, dotted and external targets from reverse results. Keep them in unresolved metadata and outgoing calls where applicable. Preserve resolved-only transitive traversal and related context.

### FR-9. Navigate offline through Response Envelope v2

Use `ingest-code --root DIR index` then `status`, `outline`, `find-symbol NAME`, `find-method NAME`, `search TEXT`, `context NAME --budget N` or `callers`, `callees`, `references`, `implementations` with a selector. Symbol lookup uses find-symbol. Capabilities are envelope fields. Keep existing filters, paging, provenance, selection counts, 100-entry metadata samples and serialized context budget. Syntax needs no keys, LLM, embeddings, Python runtime or network.

Plain index and explicit `index --no-semantic` disable analysis globally. Reject both semantic switches together before opening the index. With `--semantic`, Python reports unavailable with a python-adapter warning and never launches a helper. Other adapters keep their flags and behavior. No Python project, fingerprint, semantic declaration, resolved edge or non-call range. Only languages with indexed files appear.

Success exits 0 with protocol_version 2. For Python, `capabilities.languages.python.semantic_status` matches `status` data.analysis.python.status. Both helper_version fields are null. All three semantic capability flags are false and all three analysis totals zero. Keep projects, diagnostics, unresolved_relationships and semantic_declarations flat with language on each entry, including `"language":"python"` on Python entries. Keep stored records and Helper Protocol v1 shapes. Argument errors exit 2 with INVALID_ARGUMENT and runtime failures exit 1 with CODE_INDEX_ERROR in the v2 error object.

## Closed decisions and risks

[Parser](../../decisions/ingest-code-python/0001-parse-python-in-rust.md), [identity](../../decisions/ingest-code-python/0002-bound-python-identities.md) and [scanner](../../decisions/ingest-code-python/0003-filter-python-inputs.md) decisions govern this release. Local shadowing can fool a spelling match. The unresolved flag tells callers to inspect the site. Large environments can slow opt-in scans.

## Open decisions and non-goals

None for M1. Revisit compiler binding when a Python helper enters scope. Exclude runtime dispatch, notebooks, package inference, cross-repository links, UI and document ingestion changes.

## Acceptance criteria

All cases in the [AERS verification matrix](AERS.md#test-cases) must pass with isolated fixtures. Require the existing repository lint, build, test and runtime probes after integration. No changes to compiler helpers or wire versions.
