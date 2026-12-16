//! Python ranges address the original UTF-8 bytes. Removing a BOM or converting
//! CRLF would shift every subsequent lookup in the stored source. Serves FR-4.

use super::model::{
    Chunk, Diagnostic, EnclosingContext, ParsedFile, Relationship, SourceRange, Symbol,
};
use super::syntax::{join, text};
use crate::extract::cache::hash_bytes;
use anyhow::{ensure, Context, Result};
use std::collections::HashMap;
use tree_sitter::{Node, Parser};

const LANGUAGE: &str = "python";
const FALLBACK: &str = "syntax_error_fallback";

/// Parses raw UTF-8 for a repository-relative path. Ranges have exclusive byte
/// ends so callers can slice the original source, including its line endings.
/// Imports stay whole even above the byte limit. Syntax errors produce a warning
/// and full fallback coverage because recovered declarations may omit code.
/// Relationships remain candidates because syntax alone cannot bind names.
///
/// # Errors
///
/// Rejects limits below four bytes because a single UTF-8 character can take
/// four bytes. Also fails if the grammar cannot load or parsing returns no tree.
pub fn parse_python(path: &str, source: &str, max_bytes: usize) -> Result<ParsedFile> {
    ensure!(
        max_bytes >= 4,
        "Cannot parse {path} with max_chunk_bytes {max_bytes}: expected at least 4"
    );
    let mut parser = Parser::new();
    parser
        .set_language(&tree_sitter_python::LANGUAGE.into())
        .with_context(|| format!("Cannot load Python grammar for {path}"))?;
    let tree = parser
        .parse(source, None)
        .with_context(|| format!("Python parser returned no tree for {path}"))?;
    let root = tree.root_node();
    let mut extractor = Extractor {
        path,
        source,
        line_starts: std::iter::once(0)
            .chain(source.match_indices('\n').map(|(i, _)| i + 1))
            .collect(),
        max_bytes,
        occurrences: HashMap::new(),
        ends: Vec::new(),
        owners: HashMap::new(),
        file: ParsedFile {
            path: path.into(),
            source: source.into(),
            content_hash: hash_bytes(source.as_bytes()),
            symbols: vec![],
            chunks: vec![],
            imports: vec![],
            relationships: vec![],
            diagnostics: vec![],
        },
    };
    collect_ends(root, &mut extractor.ends);
    extractor.declarations(root);
    extractor.visit(root);
    if root.has_error() {
        extractor.file.diagnostics.push(Diagnostic {
            path: Some(path.into()),
            range: Some(extractor.range(0, source.len())),
            severity: "warning".into(),
            origin: "tree-sitter".into(),
            message: format!("Syntax errors in {path} may leave Python declarations incomplete"),
        });
        extractor.chunks(0, source.len(), None, FALLBACK);
    } else if extractor.file.symbols.is_empty() {
        extractor.chunks(0, source.len(), None, "file");
    }
    Ok(extractor.file)
}

// Keep a cursor per suite so resuming a class never searches from the root.
fn suite_items(node: Node<'_>) -> impl Iterator<Item = Node<'_>> {
    let mut cursor = node.walk();
    let mut more = cursor.goto_first_child();
    std::iter::from_fn(move || {
        while more {
            let item = cursor.node();
            more = cursor.goto_next_sibling();
            if item.is_named() {
                return Some(item);
            }
        }
        None
    })
}

fn collect_ends(node: Node<'_>, ends: &mut Vec<usize>) {
    // Record statement ends on exit so nested splits stay in byte order.
    let mut pending = vec![(node, false)];
    while let Some((node, record_end)) = pending.pop() {
        if record_end {
            ends.push(node.end_byte());
            continue;
        }
        let suite = matches!(node.kind(), "block" | "module");
        let first = pending.len();
        let mut cursor = node.walk();
        for child in node.named_children(&mut cursor) {
            pending.push((child, false));
            if suite && !child.is_extra() {
                pending.push((child, true));
            }
        }
        pending[first..].reverse();
    }
}

/// Occurrences restart for each file so parsing another file cannot change
/// an existing overload's id. Serves FR-3.
struct Extractor<'a> {
    path: &'a str,
    source: &'a str,
    line_starts: Vec<usize>,
    max_bytes: usize,
    occurrences: HashMap<String, usize>,
    ends: Vec<usize>,
    owners: HashMap<usize, usize>,
    file: ParsedFile,
}

impl Extractor<'_> {
    fn range(&self, start_byte: usize, end_byte: usize) -> SourceRange {
        let point = |offset| {
            let line = self.line_starts.partition_point(|&start| start <= offset);
            (line, offset - self.line_starts[line - 1])
        };
        let (start_line, start_column) = point(start_byte);
        let (end_line, end_column) = point(end_byte);
        SourceRange {
            start_byte,
            end_byte,
            start_line,
            start_column,
            end_line,
            end_column,
        }
    }

    fn declarations(&mut self, root: Node<'_>) {
        // Each open class keeps its next sibling and unchunked context gap.
        let mut enclosing: Vec<EnclosingContext> = Vec::new();
        let mut suites = vec![(suite_items(root), root.end_byte(), None::<String>, 0)];
        while let Some((items, suite_end, context, gap)) = suites.last_mut() {
            let Some(item) = items.next() else {
                if let Some(owner) = context {
                    self.chunks(*gap, *suite_end, Some(owner), "type_context");
                    enclosing.pop();
                }
                suites.pop();
                continue;
            };
            let definition = item.child_by_field_name("definition").unwrap_or(item);
            let kind = match definition.kind() {
                "class_definition" => "class",
                "function_definition" if enclosing.is_empty() => "function",
                "function_definition" => "method",
                _ => continue,
            };
            let (Some(name_node), Some(body)) = (
                definition.child_by_field_name("name"),
                definition.child_by_field_name("body"),
            ) else {
                continue;
            };
            let mut children = definition.walk();
            let Some(colon) = definition
                .children(&mut children)
                .find(|child| child.kind() == ":")
            else {
                continue;
            };
            let start = item.start_byte();
            let end = definition.end_byte();
            if let Some(owner) = context {
                self.chunks(*gap, start, Some(owner), "type_context");
                *gap = end;
            }
            let name = text(name_node, self.source);
            let qualified_name = join(enclosing.last().map_or("", |e| &e.qualified_name), name);
            let logical_id = hash_bytes(format!("{LANGUAGE}\0{kind}\0{qualified_name}").as_bytes());
            let occurrence = self.occurrences.entry(logical_id.clone()).or_default();
            let id = hash_bytes(format!("{}\0{logical_id}\0{occurrence}", self.path).as_bytes());
            *occurrence += 1;
            let range = self.range(start, end);
            let signature = &self.source[start..colon.end_byte()];
            let symbol_index = self.file.symbols.len();
            self.owners.insert(item.id(), symbol_index);
            if kind == "class" && item.id() != definition.id() {
                self.owners.insert(definition.id(), symbol_index);
            }
            self.file.symbols.push(Symbol {
                id: id.clone(),
                logical_id,
                name: name.into(),
                qualified_name: qualified_name.clone(),
                kind: kind.into(),
                signature: signature.into(),
                documentation: String::new(),
                path: self.path.into(),
                language: LANGUAGE.into(),
                partial: false,
                source_range: range.clone(),
                declaration_range: range.clone(),
                enclosing: enclosing.to_vec(),
            });
            if kind == "class" {
                self.chunks(start, colon.end_byte(), Some(&id), "type_header");
                enclosing.push(EnclosingContext {
                    kind: kind.into(),
                    qualified_name,
                    signature: signature.into(),
                    range,
                });
                suites.push((
                    suite_items(body),
                    body.end_byte(),
                    Some(id),
                    colon.end_byte(),
                ));
            } else {
                self.chunks(start, end, Some(&id), "symbol");
            }
        }
    }

    fn chunk(&self, start: usize, end: usize, owner: Option<&str>, strategy: &str) -> Chunk {
        Chunk {
            id: hash_bytes(
                format!(
                    "{}\0{}\0{start}\0{end}\0{strategy}",
                    self.path,
                    owner.unwrap_or_default()
                )
                .as_bytes(),
            ),
            symbol_id: owner.map(String::from),
            path: self.path.into(),
            range: self.range(start, end),
            text: self.source[start..end].into(),
            strategy: strategy.into(),
        }
    }

    fn chunks(&mut self, begin: usize, end: usize, owner: Option<&str>, strategy: &str) {
        let mut start = begin;
        while start < end {
            let limit = start.saturating_add(self.max_bytes);
            let (split, label) = if limit >= end {
                (end, strategy)
            } else {
                let fitting = self.ends.partition_point(|&offset| offset <= limit);
                match self.ends[..fitting].last() {
                    Some(&offset) if offset > start => (offset, "syntax_split"),
                    _ => (self.source.floor_char_boundary(limit), "text_split"),
                }
            };
            let strategy = if strategy == FALLBACK {
                FALLBACK
            } else {
                label
            };
            self.file
                .chunks
                .push(self.chunk(start, split, owner, strategy));
            start = split;
        }
    }

    fn candidate(&mut self, kind: &str, site: Node<'_>, target: Node<'_>, owner: Option<usize>) {
        self.file.relationships.push(Relationship {
            kind: kind.into(),
            target_name: text(target, self.source).into(),
            source_id: owner.map(|i| self.file.symbols[i].id.clone()),
            path: self.path.into(),
            range: self.range(site.start_byte(), site.end_byte()),
            resolved: false,
            target_id: None,
            project: None,
            reason: Some("syntax candidate".into()),
        });
    }

    fn visit(&mut self, root: Node<'_>) {
        let mut pending = vec![Visit {
            node: root,
            parent: None,
            owner: None,
            suppress_read: false,
            implementation: None,
        }];
        while let Some(Visit {
            node,
            parent,
            owner,
            suppress_read,
            implementation,
        }) = pending.pop()
        {
            let parent_kind = parent.map(|p| p.kind());
            if let Some(symbol) = implementation {
                self.candidate("implementation", node, node, Some(symbol));
            }
            let owner = self.owners.get(&node.id()).copied().or(owner);
            match node.kind() {
                "import_statement" | "import_from_statement" | "future_import_statement" => {
                    self.file.imports.push(self.chunk(
                        node.start_byte(),
                        node.end_byte(),
                        None,
                        "import",
                    ));
                    continue;
                }
                "call" => {
                    if let Some(callee) = node.child_by_field_name("function") {
                        self.candidate("call", node, callee, owner);
                    }
                }
                "dotted_name" => {
                    let class_head = parent_kind == Some("class_pattern");
                    let mut cursor = node.walk();
                    let qualified = node
                        .named_children(&mut cursor)
                        .filter(|child| child.kind() == "identifier")
                        .nth(1)
                        .is_some();
                    if class_head || qualified {
                        self.candidate("reference", node, node, owner);
                    }
                    continue;
                }
                "identifier" | "attribute" if !suppress_read => {
                    self.candidate("reference", node, node, owner)
                }
                _ => {}
            }
            let derived_class =
                parent.filter(|p| node.kind() == "argument_list" && p.kind() == "class_definition");
            let derived_symbol =
                derived_class.and_then(|class| self.owners.get(&class.id()).copied());
            let first = pending.len();
            let mut cursor = node.walk();
            if !cursor.goto_first_child() {
                continue;
            }
            loop {
                let child = cursor.node();
                if child.is_named() && !child.is_extra() {
                    let field = cursor.field_name();
                    let base = derived_class.is_some()
                        && !matches!(child.kind(), "keyword_argument" | "dictionary_splat");
                    pending.push(Visit {
                        node: child,
                        parent: Some(node),
                        owner,
                        suppress_read: base
                            || skip_read(node, parent_kind, child, field, suppress_read),
                        implementation: derived_symbol.filter(|_| base),
                    });
                }
                if !cursor.goto_next_sibling() {
                    break;
                }
            }
            // Visit siblings in source order, emitting each base just before its subtree.
            pending[first..].reverse();
        }
    }
}

/// Carry the binding and class context through a depth-first walk without
/// consuming a call frame per nested expression. Serves FR-4.
struct Visit<'tree> {
    node: Node<'tree>,
    parent: Option<Node<'tree>>,
    owner: Option<usize>,
    suppress_read: bool,
    implementation: Option<usize>,
}

fn skip_read(
    node: Node<'_>,
    parent_kind: Option<&str>,
    child: Node<'_>,
    field: Option<&str>,
    suppress_read: bool,
) -> bool {
    match (node.kind(), field) {
        ("function_definition" | "class_definition", Some("name" | "type_parameters"))
        | (
            "default_parameter"
            | "typed_default_parameter"
            | "keyword_argument"
            | "named_expression",
            Some("name"),
        )
        | (
            "assignment"
            | "augmented_assignment"
            | "for_statement"
            | "for_in_clause"
            | "type_alias_statement",
            Some("left"),
        )
        | ("as_pattern" | "except_clause", Some("alias"))
        | ("call", Some("function"))
        | (
            "attribute" | "delete_statement" | "parameters" | "lambda_parameters"
            | "global_statement" | "nonlocal_statement",
            _,
        ) => true,
        ("as_pattern", _)
            if child.kind() == "identifier" && parent_kind == Some("case_pattern") =>
        {
            true
        }
        ("typed_parameter", _) => field != Some("type"),
        (
            "parenthesized_expression"
            | "tuple"
            | "list"
            | "expression_list"
            | "type"
            | "pattern_list"
            | "type_parameter"
            | "as_pattern_target"
            | "generic_type"
            | "splat_type",
            _,
        ) => suppress_read,
        (kind, _) if kind.ends_with("_pattern") && kind != "as_pattern" => true,
        _ => false,
    }
}
