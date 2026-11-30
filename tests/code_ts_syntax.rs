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
