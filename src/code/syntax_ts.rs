//! Tree-sitter syntax extraction for TypeScript and TSX source files.
//!
//! [`parse_typescript`] turns one `.ts`, `.mts`, `.cts` or `.tsx` file into a
//! [`ParsedFile`] holding one Symbol per declaration. Like the C# extractor in
//! [`super::syntax`], it works on the raw source string and needs no
//! compiler, project file, network or model. Serves FR-4.
//!
//! The grammar is picked from the path: TSX for `.tsx`, TypeScript for every
//! other extension. Nothing returned names the grammar, so TSX and plain
//! TypeScript files are both reported as the `typescript` Language, as the
//! plan's Grammar choice decision requires.
//!
//! The Symbol kinds are `class`, `abstract_class`, `interface`, `type_alias`,
//! `enum`, `namespace`, `function`, `generator_function`, `method`,
//! `arrow_field` (a class field whose value is an arrow function) and
//! `const_function` (a top-level or exported `const` binding whose value is a
//! function). The last two get kinds of their own so a caller can tell a
//! binding from a declaration with the same name.
//!
//! The `logical_id` hashes the literal `typescript`, the kind and the
//! normalized scope and name with generic arity, and has no parameter key
//! (ontology F6). Overload signatures and their implementation therefore share
//! one `logical_id`, while the `id` adds the path and an occurrence count so
//! each declaration keeps its own record. The `typescript` literal also keeps
//! a TypeScript class apart from a C# class with the same scope and name.
//!
//! Chunks, imports and call candidates are not produced yet; Task 6 of
//! docs/plans/ingest-code-typescript-m2.md adds them.

use super::model::*;
use super::syntax::{compact, join, normalize_scope, text};
use crate::extract::cache::hash_bytes;
use anyhow::{ensure, Context, Result};
use std::collections::BTreeMap;
use tree_sitter::{Node, Parser};

/// Parses one TypeScript or TSX file into Symbols and Diagnostics.
///
/// `path` is the repository-relative path stored on every record and mixed
/// into Symbol ids; a path ending in `.tsx` selects the TSX grammar and any
/// other path the TypeScript grammar. `max_bytes` caps each Chunk's length
/// and must be at least 4, the same rule as
/// [`parse_csharp`](super::syntax::parse_csharp), so both extractors accept
/// the same settings. When the tree has errors, declarations are kept as best
/// effort and a warning Diagnostic is added.
///
/// # Errors
///
/// Fails when `max_bytes` is below 4, when the grammar cannot be loaded, or
/// when the parser returns no tree.
///
/// Serves FR-4.
pub fn parse_typescript(path: &str, source: &str, max_bytes: usize) -> Result<ParsedFile> {
    ensure!(max_bytes >= 4, "max_chunk_bytes must be at least 4");
    let language = if path.ends_with(".tsx") {
        tree_sitter_typescript::LANGUAGE_TSX
    } else {
        tree_sitter_typescript::LANGUAGE_TYPESCRIPT
    };
    let mut parser = Parser::new();
    parser.set_language(&language.into())?;
    let tree = parser
        .parse(source, None)
        .context("TypeScript parser returned no tree")?;
    let mut extractor = Extractor {
        source,
        path,
        file: ParsedFile {
            path: path.into(),
            content_hash: hash_bytes(source.as_bytes()),
            source: source.into(),
            symbols: vec![],
            chunks: vec![],
            imports: vec![],
            relationships: vec![],
            diagnostics: vec![],
        },
        occurrences: BTreeMap::new(),
    };
    extractor.visit(tree.root_node(), "", &[]);
    if tree.root_node().has_error() {
        extractor.file.diagnostics.push(Diagnostic {
            path: Some(path.into()),
            range: Some(SourceRange::new(source, 0, source.len())),
            severity: "warning".into(),
            message: "Syntax errors: declarations are best-effort".into(),
            origin: "tree-sitter".into(),
        });
    }
    Ok(extractor.file)
}

/// Maps a Tree-sitter node to the Symbol kind it declares, or `None` when it
/// declares no Symbol.
///
/// Overload signatures (`function_signature`, `method_signature`,
/// `abstract_method_signature`) map to the same kind as their implementation
/// so they share its logical identity. A class field counts only when its
/// value is an arrow function, and a variable declarator only when it is a
/// function-valued binding of a `const` that is top-level or exported.
fn kind(node: Node<'_>, source: &str) -> Option<&'static str> {
    Some(match node.kind() {
        "class_declaration" => "class",
        "abstract_class_declaration" => "abstract_class",
        "interface_declaration" => "interface",
        "type_alias_declaration" => "type_alias",
        "enum_declaration" => "enum",
        "internal_module" | "module" => "namespace",
        "function_declaration" | "function_signature" => "function",
        "generator_function_declaration" => "generator_function",
        "method_definition" | "method_signature" | "abstract_method_signature" => "method",
        "public_field_definition"
            if node
                .child_by_field_name("value")
                .is_some_and(|v| v.kind() == "arrow_function") =>
        {
            "arrow_field"
        }
        "variable_declarator" if is_const_function(node, source) => "const_function",
        _ => return None,
    })
}

/// Returns true when `node` is a declarator whose value is a function, inside
/// a `const` declaration at the top level or directly under `export`.
fn is_const_function(node: Node<'_>, source: &str) -> bool {
    let function_value = node.child_by_field_name("value").is_some_and(|v| {
        matches!(
            v.kind(),
            "arrow_function" | "function_expression" | "function" | "generator_function"
        )
    });
    let Some(declaration) = node.parent() else {
        return false;
    };
    let is_const = declaration.kind() == "lexical_declaration"
        && declaration
            .child(0)
            .is_some_and(|k| text(k, source) == "const");
    let placed = declaration
        .parent()
        .is_some_and(|p| matches!(p.kind(), "program" | "export_statement"));
    function_value && is_const && placed
}

/// Returns true for Symbol kinds that enclose other declarations and so
/// extend the scope of the declarations inside them.
fn is_container(k: &str) -> bool {
    matches!(k, "class" | "abstract_class" | "interface" | "namespace")
}

/// The state of one walk over one file's syntax tree.
///
/// Serves FR-4.
struct Extractor<'a> {
    /// The file's full text; every range slices into it.
    source: &'a str,
    /// The repository-relative path, stored on records and hashed into ids.
    path: &'a str,
    /// The records gathered so far, returned by [`parse_typescript`].
    file: ParsedFile,
    /// How many declarations with each `logical_id` this file has seen so
    /// far. The count goes into the Symbol `id`, so overloads that share a
    /// logical identity each keep their own id.
    occurrences: BTreeMap<String, usize>,
}

impl Extractor<'_> {
    /// Visits `node` and its descendants, adding a Symbol for each
    /// declaration.
    ///
    /// `scope` is the dotted qualified name of the nearest enclosing
    /// namespace or container type, and `enclosing` lists those containers
    /// from outermost to innermost. Each call takes copies so a sibling never
    /// sees scope pushed by an earlier sibling.
    fn visit(&mut self, node: Node<'_>, scope: &str, enclosing: &[EnclosingContext]) {
        let mut scope = scope.to_string();
        let mut enclosing = enclosing.to_vec();
        if let Some(k) = kind(node, self.source) {
            let (qualified_name, signature) = self.add_symbol(node, k, &scope, &enclosing);
            if is_container(k) {
                scope = qualified_name;
                enclosing.push(EnclosingContext {
                    kind: k.into(),
                    qualified_name: scope.clone(),
                    signature,
                    range: SourceRange::new(self.source, node.start_byte(), node.end_byte()),
                });
            }
        }
        let mut cursor = node.walk();
        for n in node.named_children(&mut cursor) {
            self.visit(n, &scope, &enclosing);
        }
    }

    /// Adds the Symbol of kind `k` declared by `node` and returns its
    /// qualified name and signature.
    ///
    /// The qualified name spells generic parameters by name, as in
    /// `Box<T>.run`, while the identity name replaces them with a count, so
    /// renaming a type parameter keeps the `logical_id`. Constraints and
    /// defaults of type parameters are left out of both. The declaration
    /// range and signature start at any `export` or `declare` keyword, and a
    /// `const_function` Symbol's range covers the whole `const` statement.
    /// That matches the C# extractor, whose declaration range includes the
    /// modifiers.
    fn add_symbol(
        &mut self,
        node: Node<'_>,
        k: &str,
        scope: &str,
        enclosing: &[EnclosingContext],
    ) -> (String, String) {
        let source = self.source;
        let name = node
            .child_by_field_name("name")
            .map(|n| compact(text(n, source)))
            .unwrap_or_default();
        let value = node.child_by_field_name("value");
        let generics = node
            .child_by_field_name("type_parameters")
            .or_else(|| value.and_then(|v| v.child_by_field_name("type_parameters")));
        let generic_names: Vec<String> = generics
            .map(|g| {
                let mut c = g.walk();
                let names = g
                    .named_children(&mut c)
                    .filter(|p| p.kind() == "type_parameter")
                    .map(|p| {
                        p.child_by_field_name("name")
                            .map_or_else(|| compact(text(p, source)), |n| text(n, source).into())
                    })
                    .collect();
                names
            })
            .unwrap_or_default();
        let generic_suffix = if generic_names.is_empty() {
            String::new()
        } else {
            format!("<{}>", generic_names.join(","))
        };
        let qualified_name = join(scope, &format!("{name}{generic_suffix}"));
        let identity_name = join(
            &normalize_scope(scope),
            &format!("{name}`{}", generic_names.len()),
        );
        let logical_id = hash_bytes(format!("typescript\0{k}\0{identity_name}").as_bytes());
        let count = self.occurrences.entry(logical_id.clone()).or_default();
        let id = hash_bytes(format!("{}\0{logical_id}\0{count}", self.path).as_bytes());
        *count += 1;
        let declaration = anchor(if k == "const_function" {
            node.parent().unwrap_or(node)
        } else {
            node
        });
        let body = match k {
            "arrow_field" | "const_function" => value.and_then(|v| v.child_by_field_name("body")),
            "type_alias" => value,
            _ => node.child_by_field_name("body"),
        };
        let signature_end = body.map_or(declaration.end_byte(), |n| n.start_byte());
        let signature = source[declaration.start_byte()..signature_end]
            .trim_end()
            .to_string();
        let (start, documentation) = documentation(source, declaration.start_byte());
        self.file.symbols.push(Symbol {
            id,
            logical_id,
            name,
            qualified_name: qualified_name.clone(),
            kind: k.into(),
            signature: signature.clone(),
            documentation,
            path: self.path.into(),
            language: "typescript".into(),
            partial: false,
            source_range: SourceRange::new(source, start, declaration.end_byte()),
            declaration_range: SourceRange::new(
                source,
                declaration.start_byte(),
                declaration.end_byte(),
            ),
            enclosing: enclosing.to_vec(),
        });
        (qualified_name, signature)
    }
}

/// Returns the outermost statement that starts a declaration, climbing out of
/// `export` and `declare` wrappers.
///
/// A JSDoc block sits above `export` or `declare`, not above the inner
/// declaration that follows the keyword on the same line, so documentation is
/// looked up from this node's start, and the declaration range begins there.
fn anchor(node: Node<'_>) -> Node<'_> {
    let mut node = node;
    while let Some(parent) = node.parent() {
        if matches!(parent.kind(), "export_statement" | "ambient_declaration") {
            node = parent;
        } else {
            break;
        }
    }
    node
}

/// Finds the `/** */` block directly above a declaration that starts at byte
/// `start`.
///
/// Returns the byte offset where the Symbol's source range should begin and
/// the comment's exact text, from `/**` up to the start of the declaration's
/// line. The block must end on the line just above the declaration's line and
/// begin a line of its own, and only whitespace may come before the
/// declaration on its line. Otherwise it returns `(start, "")`. Plain `/* */`
/// and `//` comments are never documentation.
fn documentation(source: &str, start: usize) -> (usize, String) {
    let line_start = source[..start].rfind('\n').map_or(0, |p| p + 1);
    if !source[line_start..start].trim().is_empty() || line_start == 0 {
        return (start, String::new());
    }
    let above = &source[..line_start - 1];
    let above = above.strip_suffix('\r').unwrap_or(above);
    let above = above.trim_end_matches([' ', '\t']);
    let Some(block) = above.strip_suffix("*/").and_then(|a| a.rfind("/**")) else {
        return (start, String::new());
    };
    let inner = &above[block + 3..above.len() - 2];
    let block_line = above[..block].rfind('\n').map_or(0, |p| p + 1);
    let own_line = above[block_line..block]
        .trim_start_matches('\u{feff}')
        .trim()
        .is_empty();
    if inner.contains("*/") || !own_line {
        return (start, String::new());
    }
    (block, source[block..line_start].to_string())
}
