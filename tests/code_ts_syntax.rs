//! Tests for TypeScript and TSX syntax parsing.
//!
//! The two grammar tests call the `tree-sitter-typescript` crate directly,
//! without any `ingest::code` function, so a failure here points at the
//! grammar pin and its fit with the pinned `tree-sitter` runtime rather than
//! at extractor code. Serves FR-4.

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
