//! Tests for TypeScript and TSX syntax parsing.
//!
//! The two grammar tests call the `tree-sitter-typescript` crate directly,
//! without any `ingest::code` function, so a failure here points at the
//! grammar pin and its fit with the pinned `tree-sitter` runtime rather than
//! at extractor code. The remaining tests drive
//! `ingest::code::syntax_ts::parse_typescript` and compare it with
//! `parse_csharp` where the two Languages' identities must differ. Serves
//! FR-4.

use ingest::code::model::{ParsedFile, Symbol};
use ingest::code::syntax::parse_csharp;
use ingest::code::syntax_ts::parse_typescript;
use serde_json::Value;
use std::collections::HashSet;
use tree_sitter::{Language, Parser};

/// Parses `source` with `language` and returns whether the tree has an error.
fn parse_has_error(language: Language, source: &str) -> bool {
    let mut parser = Parser::new();
    parser.set_language(&language).expect("grammar loads");
    let tree = parser.parse(source, None).expect("parser returns a tree");
    tree.root_node().has_error()
}

/// The TypeScript grammar loads into the pinned runtime and parses a typed function.
#[test]
fn typescript_grammar_loads() {
    let has_error = parse_has_error(
        tree_sitter_typescript::LANGUAGE_TYPESCRIPT.into(),
        "export function f(a: number): number { return a; }",
    );
    assert!(!has_error);
}

/// The TSX grammar loads into the pinned runtime and parses a JSX element.
#[test]
fn tsx_grammar_loads() {
    let has_error = parse_has_error(
        tree_sitter_typescript::LANGUAGE_TSX.into(),
        "export const A = () => <div>hi</div>;",
    );
    assert!(!has_error);
}

/// Returns the Symbols named `name`, in source order.
fn named<'a>(file: &'a ParsedFile, name: &str) -> Vec<&'a Symbol> {
    file.symbols.iter().filter(|s| s.name == name).collect()
}

/// One source holding every TypeScript declaration kind yields a Symbol of
/// each kind, all tagged `typescript`.
#[test]
fn ts_extracts_every_symbol_kind() {
    let source = "\
export class Plain<T> {
  run(): void {}
  handler = (e: number) => e;
}
abstract class Base { abstract go(): void; }
interface Shape { area(): number; }
type Pair<A, B> = [A, B];
enum Color { Red, Green }
namespace Outer.Inner { export function inner() {} }
function plain() {}
function* counter() { yield 1; }
export const arrow = (x: number) => x;
const expr = function () {};
const notAFunction = 1;
";
    let file = parse_typescript("src/kinds.ts", source, 256).unwrap();
    let expected = [
        ("Plain", "class"),
        ("run", "method"),
        ("handler", "arrow_field"),
        ("Base", "abstract_class"),
        ("go", "method"),
        ("Shape", "interface"),
        ("area", "method"),
        ("Pair", "type_alias"),
        ("Color", "enum"),
        ("Outer.Inner", "namespace"),
        ("inner", "function"),
        ("plain", "function"),
        ("counter", "generator_function"),
        ("arrow", "const_function"),
        ("expr", "const_function"),
    ];
    for (name, kind) in expected {
        let found = named(&file, name);
        assert_eq!(found.len(), 1, "one Symbol named {name}");
        assert_eq!(found[0].kind, kind, "kind of {name}");
        assert_eq!(found[0].language, "typescript");
    }
    assert!(named(&file, "notAFunction").is_empty());
    assert_eq!(file.symbols.len(), expected.len());
    let inner = named(&file, "inner")[0];
    assert_eq!(inner.qualified_name, "Outer.Inner.inner");
    assert_eq!(named(&file, "run")[0].qualified_name, "Plain<T>.run");
}

/// Overload signatures share one logical identity with their implementation
/// while each keeps its own id and Source Range.
#[test]
fn ts_overloads_share_logical_identity() {
    let source = "\
export function pick(a: string): string;
export function pick(a: number): number;
export function pick(a: any): any { return a; }
";
    let file = parse_typescript("src/pick.ts", source, 256).unwrap();
    let found = named(&file, "pick");
    assert_eq!(found.len(), 3);
    assert!(found.iter().all(|s| s.logical_id == found[0].logical_id));
    let ids: HashSet<_> = found.iter().map(|s| s.id.as_str()).collect();
    assert_eq!(ids.len(), 3);
    let ranges: HashSet<_> = found
        .iter()
        .map(|s| (s.source_range.start_byte, s.source_range.end_byte))
        .collect();
    assert_eq!(ranges.len(), 3);
}

/// C# overloads keep the parameter key, so they stay distinct.
#[test]
fn csharp_overloads_keep_distinct_logical_identities() {
    let source = "class C { void Run(int a) {} void Run(string a) {} }";
    let file = parse_csharp("C.cs", source, 256).unwrap();
    let found = named(&file, "Run");
    assert_eq!(found.len(), 2);
    assert_ne!(found[0].logical_id, found[1].logical_id);
}

/// The `typescript` literal in the TypeScript identity separates it from a
/// C# class with the same scope and name.
#[test]
fn same_named_class_differs_by_language() {
    let cs = parse_csharp("Widget.cs", "class Widget {}", 256).unwrap();
    let ts = parse_typescript("Widget.ts", "class Widget {}", 256).unwrap();
    let cs = named(&cs, "Widget")[0];
    let ts = named(&ts, "Widget")[0];
    assert_eq!(cs.qualified_name, ts.qualified_name);
    assert_ne!(cs.logical_id, ts.logical_id);
}

/// A JSDoc block directly above a function becomes its documentation, and
/// ranges count UTF-8 bytes including a byte-order mark.
#[test]
fn ts_jsdoc_block_attaches_as_documentation() {
    let source = "\u{feff}/** Adds café numbers. */\nexport function add(a: number, b: number) { return a + b; }\n\nfunction bare() {}\n";
    let file = parse_typescript("src/add.ts", source, 256).unwrap();
    let add = named(&file, "add")[0];
    assert_eq!(add.documentation.trim_end(), "/** Adds café numbers. */");
    assert_eq!(add.source_range.start_byte, 3);
    let declaration = source.find("export").unwrap();
    assert_eq!(add.declaration_range.start_byte, declaration);
    assert_eq!(
        &source[add.declaration_range.start_byte..add.declaration_range.end_byte],
        "export function add(a: number, b: number) { return a + b; }"
    );
    assert_eq!(named(&file, "bare")[0].documentation, "");
}

/// A JSDoc block above a decorated method, and above a decorated arrow
/// field, becomes that member's documentation, and the member's ranges,
/// signature and `symbol` Chunk start at its first decorator. Serves FR-4.
#[test]
fn ts_jsdoc_attaches_above_decorated_members() {
    let source = "\
class Panel {
  /** Saves the panel. */
  @log
  @bound()
  save(): void {}

  /** Handles a click. */
  @bound
  onClick = (e: number) => e;

  @log
  bare(): void {}
}
";
    let file = parse_typescript("src/panel.ts", source, 256).unwrap();
    let cases = [
        (
            "save",
            "/** Saves the panel. */",
            "@log\n  @bound()\n  save(): void {}",
        ),
        (
            "onClick",
            "/** Handles a click. */",
            "@bound\n  onClick = (e: number) => e",
        ),
        ("bare", "", "@log\n  bare(): void {}"),
    ];
    for (name, doc, declaration) in cases {
        let symbol = named(&file, name)[0];
        assert_eq!(symbol.documentation.trim_end(), doc, "{name}");
        let range = &symbol.declaration_range;
        assert_eq!(
            &source[range.start_byte..range.end_byte],
            declaration,
            "{name}"
        );
        assert!(symbol.signature.starts_with('@'), "{name}");
        let expected_start = if doc.is_empty() {
            range.start_byte
        } else {
            source.find(doc).unwrap()
        };
        assert_eq!(symbol.source_range.start_byte, expected_start, "{name}");
        let chunks: Vec<_> = file
            .chunks
            .iter()
            .filter(|c| c.symbol_id.as_deref() == Some(&symbol.id))
            .collect();
        assert_eq!(chunks.len(), 1, "{name}");
        assert_eq!(chunks[0].strategy, "symbol", "{name}");
        assert_eq!(
            chunks[0].text,
            &source[symbol.source_range.start_byte..symbol.source_range.end_byte],
            "{name}"
        );
    }
    let mut ranges: Vec<_> = file
        .chunks
        .iter()
        .map(|c| (c.range.start_byte, c.range.end_byte))
        .collect();
    ranges.sort_unstable();
    let mut covered = 0;
    for (start, end) in ranges {
        assert_eq!(start, covered, "Chunks leave no gap or overlap");
        covered = end;
    }
    assert!(!file
        .chunks
        .iter()
        .any(|c| c.strategy == "type_context" && c.text.contains('@')));
}

/// Collects every string in `value` except those under `path`, `source` and
/// `text`, which hold the file name and raw source bytes.
fn strings_outside_source(value: &Value, out: &mut Vec<String>) {
    match value {
        Value::String(s) => out.push(s.clone()),
        Value::Array(items) => items.iter().for_each(|v| strings_outside_source(v, out)),
        Value::Object(map) => {
            for (key, v) in map {
                out.push(key.clone());
                if !matches!(key.as_str(), "path" | "source" | "text") {
                    strings_outside_source(v, out);
                }
            }
        }
        _ => {}
    }
}

/// A `.tsx` file parses JSX with the TSX grammar, and nothing returned names
/// that grammar.
#[test]
fn tsx_file_parses_jsx_and_reports_typescript() {
    let source = "export const App = () => <div className=\"x\">hi</div>;\n";
    let file = parse_typescript("src/App.tsx", source, 256).unwrap();
    assert!(file.diagnostics.is_empty());
    assert_eq!(named(&file, "App")[0].language, "typescript");
    let json = serde_json::to_value(&file).unwrap();
    let mut strings = vec![];
    strings_outside_source(&json, &mut strings);
    assert!(strings.iter().all(|s| !s.to_lowercase().contains("tsx")));
}

/// Named, default, namespace and type-only `import` statements each become an
/// import Chunk, and no declaration Chunk overlaps any of them (ontology F21).
#[test]
fn ts_imports_are_import_chunks() {
    let statements = [
        "import { a, b as c } from \"./a\";",
        "import d from \"./d\";",
        "import * as ns from \"./ns\";",
        "import type { T } from \"./t\";",
    ];
    let source = format!(
        "{}\nexport function use(): T {{ return a; }}\n",
        statements.join("\n")
    );
    let file = parse_typescript("src/use.ts", &source, 256).unwrap();
    let imports: Vec<_> = file.imports.iter().map(|c| c.text.as_str()).collect();
    assert_eq!(imports, statements);
    assert!(file.imports.iter().all(|c| c.strategy == "import"));
    assert!(!file.chunks.is_empty());
    for chunk in &file.chunks {
        assert_ne!(chunk.strategy, "import");
        for import in &file.imports {
            assert!(
                chunk.range.end_byte <= import.range.start_byte
                    || chunk.range.start_byte >= import.range.end_byte,
                "declaration Chunk {:?} overlaps import {:?}",
                chunk.text,
                import.text
            );
        }
    }
}

/// A call and a `new` expression each become an unresolved call
/// Relationship owned by the enclosing function.
#[test]
fn ts_calls_and_new_are_unresolved_candidates() {
    let source = "function run() { helper(1); const w = new Widget(); }\n";
    let file = parse_typescript("src/run.ts", source, 256).unwrap();
    let run = &named(&file, "run")[0].id;
    let targets: Vec<_> = file
        .relationships
        .iter()
        .map(|r| r.target_name.as_str())
        .collect();
    assert_eq!(targets, ["helper", "Widget"]);
    for r in &file.relationships {
        assert_eq!(r.kind, "call");
        assert!(!r.resolved);
        assert!(r.target_id.is_none());
        assert_eq!(r.source_id.as_ref(), Some(run));
    }
}

/// A function longer than `max_bytes` splits between statements, and its
/// Chunks joined in order are exactly the function's bytes.
#[test]
fn ts_oversized_function_splits_on_statements() {
    let body: String = (0..12).map(|i| format!("  let v{i} = {i};\n")).collect();
    let source = format!("export function long() {{\n{body}  return v0;\n}}\n");
    let file = parse_typescript("src/long.ts", &source, 40).unwrap();
    let long = named(&file, "long")[0];
    let chunks: Vec<_> = file
        .chunks
        .iter()
        .filter(|c| c.symbol_id.as_deref() == Some(long.id.as_str()))
        .collect();
    assert!(chunks.len() > 1);
    assert!(chunks.iter().any(|c| c.strategy == "syntax_split"));
    assert!(chunks.iter().all(|c| c.strategy != "text_split"));
    assert!(chunks.iter().all(|c| c.text.len() <= 40));
    let joined: String = chunks.iter().map(|c| c.text.as_str()).collect();
    let range = &long.source_range;
    assert_eq!(joined, &source[range.start_byte..range.end_byte]);
}

/// Every Chunk's text is the raw source over its range, for a byte-order
/// mark, CRLF line endings, emoji and JSX, at a roomy and a tight size limit.
#[test]
fn ts_chunk_text_equals_source_bytes() {
    let sources = [
        (
            "src/bom.ts",
            "\u{feff}import x from \"y\";\n/** Doc. */\nexport class A {\n  n = 1;\n  m() { return x; }\n}\n",
        ),
        (
            "src/crlf.ts",
            "import { f } from \"./f\";\r\nclass A {\r\n  m(): void {\r\n    f();\r\n  }\r\n}\r\nenum E {\r\n  One,\r\n}\r\n",
        ),
        (
            "src/emoji.ts",
            "// 🚀 rocket\nimport { 发射 } from \"./🚀\";\nexport function launch() {\n  return \"🎉 done ✨\"; // 🛰️\n}\nnamespace N { /* 🌍 */ export const go = () => \"🏁\"; }\n",
        ),
        (
            "src/App.tsx",
            "import React from \"react\";\nexport const App = () => <div className=\"x\">héllo 👋</div>;\nexport function Card() {\n  return <section>{\"ok\"}</section>;\n}\n",
        ),
    ];
    for (path, source) in sources {
        for max_bytes in [256, 7] {
            let file = parse_typescript(path, source, max_bytes).unwrap();
            assert!(!file.chunks.is_empty(), "{path} has Chunks");
            assert!(!file.imports.is_empty(), "{path} has imports");
            for chunk in file.chunks.iter().chain(&file.imports) {
                let (start, end) = (chunk.range.start_byte, chunk.range.end_byte);
                assert!(source.is_char_boundary(start), "{path} start {start}");
                assert!(source.is_char_boundary(end), "{path} end {end}");
                assert_eq!(chunk.text, &source[start..end], "{path}");
                assert!(chunk.text.len() <= max_bytes, "{path}");
            }
        }
    }
}

/// A syntax error still returns `Ok`, flags the error in a Diagnostic and
/// covers the whole file with `syntax_error_fallback` Chunks.
#[test]
fn ts_broken_syntax_uses_labelled_fallback() {
    let source = "export function ok() {}\nfunction broken( { 中\n";
    let file = parse_typescript("src/broken.ts", source, 16).unwrap();
    assert!(file
        .diagnostics
        .iter()
        .any(|d| d.origin == "tree-sitter" && d.message.starts_with("Syntax errors")));
    let fallback: String = file
        .chunks
        .iter()
        .filter(|c| c.strategy == "syntax_error_fallback")
        .map(|c| c.text.as_str())
        .collect();
    assert_eq!(fallback, source);
}

/// A file holding only a comment is valid: it returns `Ok`, has no Symbols
/// and no Diagnostics, and is still covered by Chunks.
#[test]
fn ts_file_without_declarations_is_valid() {
    let source = "// Nothing is declared here.\n";
    let file = parse_typescript("src/empty.ts", source, 256).unwrap();
    assert!(file.symbols.is_empty());
    assert!(file.diagnostics.is_empty());
    let joined: String = file.chunks.iter().map(|c| c.text.as_str()).collect();
    assert_eq!(joined, source);
}

/// Returns the `(qualified name, kind)` of every Symbol, in source order.
fn names(file: &ParsedFile) -> Vec<(&str, &str)> {
    file.symbols
        .iter()
        .map(|s| (s.qualified_name.as_str(), s.kind.as_str()))
        .collect()
}

/// A function or class declared inside a function, method, arrow field or
/// function-valued binding gets no Symbol, so it cannot share a logical
/// identity with a top-level declaration of the same name. Its calls belong
/// to the enclosing Symbol and its bytes stay in that Symbol's Chunk.
#[test]
fn ts_nested_function_is_not_a_symbol() {
    let source = "\
function helper() {}
function outer() {
  function helper() { inside(); }
  class Local { run() {} }
}
class Widget {
  render() { function handleClick() {} }
  onClick = () => { function handleClick() {} };
}
export const Component = () => { function handleClick() {} };
";
    let file = parse_typescript("src/nested.ts", source, 4096).unwrap();
    assert_eq!(
        names(&file),
        [
            ("helper", "function"),
            ("outer", "function"),
            ("Widget", "class"),
            ("Widget.render", "method"),
            ("Widget.onClick", "arrow_field"),
            ("Component", "const_function"),
        ]
    );
    let outer = named(&file, "outer")[0];
    let call = &file.relationships[0];
    assert_eq!(call.target_name, "inside");
    assert_eq!(call.source_id.as_deref(), Some(outer.id.as_str()));
    let chunks: Vec<_> = file
        .chunks
        .iter()
        .filter(|c| c.text.contains("inside()"))
        .collect();
    assert_eq!(chunks.len(), 1);
    assert_eq!(chunks[0].symbol_id.as_deref(), Some(outer.id.as_str()));
}

/// A method signature in a type literal gets no Symbol, wherever the literal
/// sits, so `run` of one type alias is never merged with `run` of another.
/// An interface's own members are still Symbols.
#[test]
fn ts_type_literal_method_is_not_a_symbol() {
    let source = "\
type A = { run(): void };
type B = { run(): void };
let loose: { run(): void };
interface Shape { area(): number; nested: { run(): void }; }
";
    let file = parse_typescript("src/literal.ts", source, 4096).unwrap();
    assert_eq!(
        names(&file),
        [
            ("A", "type_alias"),
            ("B", "type_alias"),
            ("Shape", "interface"),
            ("Shape.area", "method"),
        ]
    );
}

/// A method in an object literal or a class expression gets no Symbol, and
/// neither does a function declared inside a callback, so none of them lands
/// in the scope that happens to surround the expression.
#[test]
fn ts_object_literal_method_is_not_a_symbol() {
    let source = "\
const a = { run() {} };
const b = { run() {} };
const Anonymous = class { run() {} };
namespace App {
  export const handlers = { run() {} };
  export function start() {}
}
describe(() => { function helper() {} });
";
    let file = parse_typescript("src/object.ts", source, 4096).unwrap();
    assert_eq!(
        names(&file),
        [("App", "namespace"), ("App.start", "function")]
    );
}
