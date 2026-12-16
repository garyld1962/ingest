---
task: 1
title: Parse raw Python source through the Rust API (v1)
depends_on: []
write_scope:
  - Cargo.toml
  - Cargo.lock
  - src/code/mod.rs
  - src/code/syntax_py.rs
  - tests/code_py_syntax.rs
test_cases: [TC-1, TC-2, TC-3, TC-4, TC-5, TC-6, TC-7, TC-8, TC-9, TC-10]
lane: deep
lane_reason: Clause 1 applies because src/code/mod.rs matches the src/code/** adversarial trigger.
milestone_end: false
---

Pin tree-sitter-python exactly at 0.25.0. Keep the three existing grammar/runtime pins. Resolve Cargo.lock with a targeted Cargo build before locked checks and inspect for unrelated upgrades. Export syntax_py from mod.rs. Implement public parse_python(path: &str, source: &str, max_bytes: usize) -> anyhow::Result<ParsedFile> using the grammar LANGUAGE and existing model. Use the string "python" on Symbols so no enum change or dispatch is needed yet.

Walk class_definition and function_definition in direct module or indexed class bodies only. Unwrap decorated_definition once. Emit class, function and method including async and decorated forms. Skip local and conditional definitions, constants, aliases and fields. Preserve enclosing classes outermost first, partial=false, documentation empty. Dot-join exact class names and leaf without arity, path or parameter key. Hash UTF-8 python, kind, qualified_name with NUL separators and no terminator, then path, logical hex and decimal zero-based file-local occurrence the same way. Use sha2 independently in tests.

Build both Symbol ranges from first @ or class/async/def through definition end, signature through header colon. Preserve raw bytes, hash, docstrings and every six-field SourceRange via SourceRange::new. Use symbol, type_header and type_context chunks as in the PRD, hashing path, owner or empty, decimal bounds and strategy as in syntax_ts.rs. Split at fitting syntax ends then UTF-8 boundaries. Preserve all bytes with file coverage for nonempty declaration-free input or syntax_error_fallback pieces plus a tree-sitter warning on parse errors. Reject max_bytes below four and propagate grammar or missing-tree errors.

Emit separate whole import chunks for import a, import a as b, from pkg.mod import x, y as z, from . import x and from ..sub import y, including local forms. Set symbol_id = None for every import, including imports inside functions and methods. Keep each statement intact even when it exceeds max_bytes.

Only relationships use the nearest indexed enclosing Symbol as their source, or null at module level. Record full call sites with callee text, positional bases as implementation sites and load reads of bare names or dotted attributes as references. Skip binding names, import components, keyword labels and duplicate reads of bases or callees. Visit nested calls and arguments. Keep resolved=false, null target_id/project and reason "syntax candidate".

For TC-5 compute coordinates from raw prefixes independently, including a same-line multibyte prefix. For TC-10 check module and public parser doc presence using include_str! and review the rationale under FR-2.

### Required tests

- TC-1 (Syntax) A module with async def, nested classes, decorated async methods, staticmethod, classmethod and property yields exact qualified names, kinds, signatures and enclosing classes.
- TC-2 (Syntax) Constants, annotated fields, aliases, conditional definitions, local functions, local classes and locals contribute no Symbols.
- TC-3 (Syntax) Repeated overloads in a .pyi, a .py and pkg/__init__.py match independent NUL-delimited hash vectors, with equal logical ids and distinct occurrence ids.
- TC-4 (Syntax) Stacked decorators on class and method start both ranges at the first @ and end at the final body token.
- TC-5 (Syntax) BOM, CRLF, a café identifier, emoji docstring and Unicode comment preserve exact byte slices and independently computed line and byte columns for all ranges.
- TC-6 (Syntax) At limits 3 and 4 the parser respectively rejects and splits safely, while malformed syntax yields warning and complete fallback coverage and empty input yields no chunks.
- TC-7 (Syntax) The five PRD import forms produce five verbatim, unowned import chunks separate from declarations, preserving relative dots and aliases. In a separate fixture, put an import longer than max_bytes inside an indexed function and another inside a method. Assert each produces one complete import chunk with exact byte bounds, symbol_id = None and an ID independently computed as SHA-256 of the path, empty owner, decimal start, decimal end and "import" joined by NUL bytes without a trailing NUL.
- TC-8 (Syntax) Child(Base, metaclass=M) with a method returning use(value) yields a base implementation, call and value reference with correct owners, ranges and no resolved target.
- TC-9 (Syntax) A module call has null owner and factory()() retains both same-start calls with different ends.
- TC-10 (Documentation) The new module and parser explain byte preservation, public items document their contracts and modules and types cite their requirement.

**Acceptance:**
- `cargo test --locked --test code_py_syntax` exits 0
- `cargo tree --locked -i tree-sitter-python@0.25.0` exits 0
- `cargo test --locked --test code_syntax --test code_ts_syntax` exits 0
