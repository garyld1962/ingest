//! Ranges refer to the original UTF-8 bytes. Stripping a BOM or normalizing
//! CRLF would shift the offsets used to retrieve source from the index.
//! Syntax alone cannot resolve a name, so even exact matches stay candidates.

use super::model::{
    Chunk, Diagnostic, EnclosingContext, ParsedFile, Relationship, SourceRange, Symbol,
};
use super::syntax::text;
use crate::extract::cache::hash_bytes;
use anyhow::{ensure, Context, Result};
use std::collections::HashMap;
use tree_sitter::{Node, Parser};

const LANGUAGE: &str = "rust";
const FALLBACK: &str = "syntax_error_fallback";

/// Ranges have exclusive byte ends so callers can slice the raw source.
/// Imports stay whole above the chunk limit so groups retain all aliases.
/// Relationships are unresolved candidates. When syntax recovery can omit
/// items, a warning and full fallback coverage preserve access to their text.
///
/// # Errors
///
/// Rejects `max_bytes` below four because one UTF-8 character can take four
/// bytes. Also fails if the grammar cannot load or parsing yields no tree.
pub fn parse_rust(path: &str, source: &str, max_bytes: usize) -> Result<ParsedFile> {
    ensure!(
        max_bytes >= 4,
        "Cannot parse {path} with max_chunk_bytes {max_bytes}: expected at least 4"
    );
    let mut parser = Parser::new();
    parser
        .set_language(&tree_sitter_rust::LANGUAGE.into())
        .with_context(|| format!("Cannot load Rust grammar for {path}"))?;
    let tree = parser
        .parse(source, None)
        .with_context(|| format!("Rust parser returned no tree for {path}"))?;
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
        types: HashMap::new(),
        impl_modules: HashMap::new(),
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
    extractor.collect_ends_and_imports(root);
    extractor.declarations(root);
    extractor.visit(root);
    if root.has_error() {
        extractor.file.diagnostics.push(Diagnostic {
            path: Some(path.into()),
            range: Some(extractor.range(0, source.len())),
            severity: "warning".into(),
            origin: "tree-sitter".into(),
            message: format!("Syntax errors in {path} may leave Rust declarations incomplete"),
        });
        extractor.chunks(0, source.len(), None, FALLBACK);
    } else if extractor.file.symbols.is_empty() {
        extractor.chunks(0, source.len(), None, "file");
    }
    Ok(extractor.file)
}

struct Extractor<'a> {
    path: &'a str,
    source: &'a str,
    line_starts: Vec<usize>,
    max_bytes: usize,
    occurrences: HashMap<String, usize>,
    ends: Vec<usize>,
    owners: HashMap<usize, usize>,
    types: HashMap<(usize, String), Option<usize>>,
    impl_modules: HashMap<usize, usize>,
    file: ParsedFile,
}

impl Extractor<'_> {
    fn collect_ends_and_imports(&mut self, node: Node<'_>) {
        // Record statement ends on exit so nested splits stay in byte order.
        let mut pending = vec![(node, false)];
        while let Some((node, record_end)) = pending.pop() {
            if record_end {
                self.ends.push(node.end_byte());
                continue;
            }
            if node.kind() == "use_declaration" {
                self.file.imports.push(self.chunk(
                    node.start_byte(),
                    node.end_byte(),
                    None,
                    "import",
                ));
                continue;
            }
            let suite = matches!(node.kind(), "block" | "source_file" | "declaration_list");
            let first = pending.len();
            let mut cursor = node.walk();
            for child in node.named_children(&mut cursor) {
                pending.push((child, false));
                if suite
                    && !child.is_extra()
                    && !matches!(child.kind(), "attribute_item" | "inner_attribute_item")
                {
                    pending.push((child, true));
                }
            }
            pending[first..].reverse();
        }
    }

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
        self.edge(kind, site, text(target, self.source).into(), owner);
    }

    fn edge(&mut self, kind: &str, site: Node<'_>, target_name: String, owner: Option<usize>) {
        self.file.relationships.push(Relationship {
            kind: kind.into(),
            target_name,
            source_id: owner.map(|i| self.file.symbols[i].id.clone()),
            path: self.path.into(),
            range: self.range(site.start_byte(), site.end_byte()),
            resolved: false,
            target_id: None,
            project: None,
            reason: Some("syntax candidate".into()),
        });
    }

    fn declarations(&mut self, root: Node<'_>) {
        enum Step<'a> {
            Item(Node<'a>, usize),
            Exit,
        }
        // Each symbol owns a copy of every enclosing qualified name and header.
        // Bound their aggregate size, including the fixed cost of each context.
        let mut remaining = self.source.len().saturating_mul(32).max(8 << 20);
        let mut context_bytes = 0;
        let mut warned = false;
        let mut pending = Vec::new();
        let mut enclosing: Vec<EnclosingContext> = Vec::new();
        // An impl is a lexical scope but has no chunk of its own. Its methods
        // interrupt the surrounding module's context just like free functions.
        let mut gaps: Vec<(String, usize, usize)> = Vec::new();
        fn push_items<'a>(list: Node<'a>, pending: &mut Vec<Step<'a>>) {
            let first = pending.len();
            let mut cursor = list.walk();
            pending.extend(
                list.named_children(&mut cursor)
                    .map(|item| Step::Item(item, list.id())),
            );
            pending[first..].reverse();
        }
        push_items(root, &mut pending);
        while let Some(step) = pending.pop() {
            let Step::Item(item, module) = step else {
                let context = enclosing.pop().unwrap();
                context_bytes -= context_size(&context);
                if context.kind != "impl" {
                    let (owner, start, end) = gaps.pop().unwrap();
                    self.chunks(start, end, Some(&owner), "type_context");
                }
                continue;
            };
            let methods = enclosing
                .last()
                .is_some_and(|c| matches!(c.kind.as_str(), "impl" | "trait"));
            let body = item.child_by_field_name("body");
            let kind = match item.kind() {
                "function_item" | "function_signature_item" if methods => "method",
                _ if methods => continue,
                "function_item" if body.is_some() => "function",
                "mod_item" if body.is_some() => "module",
                "trait_item" if body.is_some() => "trait",
                "impl_item" if body.is_some() => "impl",
                "struct_item" => "struct",
                "enum_item" => "enum",
                _ => continue,
            };
            if context_bytes > remaining {
                // Leaving the parent gap open preserves the skipped subtree's source.
                if !warned {
                    self.warn(
                        item,
                        "Rust enclosing context limit reached. Some declarations were omitted.",
                    );
                    warned = true;
                }
                continue;
            }
            let name = if kind == "impl" {
                let Some(receiver) = item.child_by_field_name("type") else {
                    continue;
                };
                self.impl_modules.insert(item.id(), module);
                let ty = tokens(receiver, self.source);
                match item.child_by_field_name("trait") {
                    Some(t) => format!("impl<{ty} as {}>", tokens(t, self.source)),
                    None => format!("impl<{ty}>"),
                }
            } else {
                let Some(name) = item.child_by_field_name("name") else {
                    continue;
                };
                text(name, self.source).to_owned()
            };
            let qualified_name = match enclosing.last() {
                Some(c) => format!("{}::{name}", c.qualified_name),
                None => name.clone(),
            };
            let start = attribute_start(item);
            let end = item.end_byte();
            let header = body
                .and_then(|n| n.child(0))
                .filter(|n| n.kind() == "{")
                .map_or(end, |n| n.end_byte());
            let signature = &self.source[start..header];
            let range = self.range(start, end);
            if kind != "impl" {
                if let Some((owner, gap, _)) = gaps.last_mut() {
                    self.chunks(*gap, start, Some(owner), "type_context");
                    *gap = end;
                }
                remaining -= context_bytes;
                let symbol_index = self.file.symbols.len();
                self.owners.insert(item.id(), symbol_index);
                if matches!(kind, "struct" | "enum") {
                    self.types
                        .entry((module, name.clone()))
                        .and_modify(|id| *id = None)
                        .or_insert(Some(symbol_index));
                }
                let logical_id =
                    hash_bytes(format!("{LANGUAGE}\0{kind}\0{qualified_name}").as_bytes());
                let occurrence = self.occurrences.entry(logical_id.clone()).or_default();
                let id =
                    hash_bytes(format!("{}\0{logical_id}\0{occurrence}", self.path).as_bytes());
                *occurrence += 1;
                self.file.symbols.push(Symbol {
                    id: id.clone(),
                    logical_id,
                    name,
                    qualified_name: qualified_name.clone(),
                    kind: kind.into(),
                    signature: signature.into(),
                    documentation: String::new(),
                    path: self.path.into(),
                    language: LANGUAGE.into(),
                    partial: false,
                    source_range: range.clone(),
                    declaration_range: range.clone(),
                    enclosing: enclosing.clone(),
                });
                if !matches!(kind, "module" | "trait") {
                    self.chunks(start, end, Some(&id), "symbol");
                    continue;
                }
                self.chunks(start, header, Some(&id), "type_header");
                gaps.push((id, header, end));
            }
            enclosing.push(EnclosingContext {
                kind: kind.into(),
                qualified_name,
                signature: signature.into(),
                range,
            });
            context_bytes += context_size(enclosing.last().unwrap());
            pending.push(Step::Exit);
            push_items(body.unwrap(), &mut pending);
        }
    }

    fn warn(&mut self, node: Node<'_>, message: &str) {
        self.file.diagnostics.push(Diagnostic {
            path: Some(self.path.into()),
            range: Some(self.range(node.start_byte(), node.end_byte())),
            severity: "warning".into(),
            origin: "tree-sitter".into(),
            message: message.into(),
        });
    }

    fn visit(&mut self, root: Node<'_>) {
        let mut pending = vec![(root, None, Position::Value)];
        // Nested receivers overlap. Keep ordinary names exact and retain the
        // full call range even when a chain exceeds the file's copy budget.
        let mut remaining = self.source.len().saturating_mul(16).max(64 << 10);
        let mut callee_end = 0;
        let mut warned = false;
        while let Some((node, parent_owner, position)) = pending.pop() {
            let declared = self.owners.get(&node.id()).copied();
            let owner = declared.or(parent_owner);
            match node.kind() {
                "macro_invocation"
                | "macro_definition"
                | "token_tree"
                | "attribute_item"
                | "inner_attribute_item"
                | "visibility_modifier"
                | "label"
                | "lifetime"
                | "extern_crate_declaration"
                | "use_declaration" => continue,
                "trait_item" => self.bounds(node, "implementation", declared),
                "type_parameter" | "where_predicate" if position == Position::FunctionBounds => {
                    self.bounds(node, "reference", owner);
                }
                _ if matches!(position, Position::Type | Position::FunctionBounds) => {}
                "impl_item" => {
                    if let Some(target) = node.child_by_field_name("trait") {
                        let receiver = node
                            .child_by_field_name("type")
                            .filter(|t| t.kind() == "type_identifier");
                        let source = self.impl_modules.get(&node.id()).zip(receiver).and_then(
                            |(&module, t)| {
                                self.types
                                    .get(&(module, text(t, self.source).into()))
                                    .copied()
                                    .flatten()
                            },
                        );
                        self.candidate("implementation", target, target, source);
                    }
                }
                "call_expression" if position != Position::Destination => {
                    if let Some(target) = node.child_by_field_name("function") {
                        let name = text(target, self.source);
                        // In source order only nested callees overlap an earlier span.
                        let overlaps = target.start_byte() < callee_end;
                        callee_end = callee_end.max(target.end_byte());
                        if overlaps
                            && name.len() > 128
                            && name.len() > remaining
                            && target.kind() != "identifier"
                        {
                            if !warned {
                                self.warn(node, "Rust callee text limit reached. Long targets were abbreviated.");
                                warned = true;
                            }
                            let suffix = &name[name.ceil_char_boundary(name.len() - 128)..];
                            self.edge("call", node, format!("…{suffix}"), owner);
                        } else {
                            if overlaps {
                                remaining = remaining.saturating_sub(name.len());
                            }
                            self.candidate("call", node, target, owner);
                        }
                    }
                }
                "identifier" | "scoped_identifier" | "self" => {
                    if position == Position::Value {
                        self.candidate("reference", node, node, owner);
                    }
                    continue;
                }
                _ => {}
            }
            let first = pending.len();
            let mut cursor = node.walk();
            if cursor.goto_first_child() {
                loop {
                    let child = cursor.node();
                    let field = cursor.field_name();
                    if child.is_named() && !child.is_extra() {
                        let next = if declared.is_some()
                            && matches!(node.kind(), "function_item" | "function_signature_item")
                            && matches!(child.kind(), "type_parameters" | "where_clause")
                        {
                            Position::FunctionBounds
                        } else {
                            child_position(node, child, field, position)
                        };
                        pending.push((child, owner, next));
                    }
                    if !cursor.goto_next_sibling() {
                        break;
                    }
                }
            }
            pending[first..].reverse();
        }
    }

    fn bounds(&mut self, node: Node<'_>, kind: &str, owner: Option<usize>) {
        if let Some(bounds) = node.child_by_field_name("bounds") {
            let mut cursor = bounds.walk();
            for bound in bounds.named_children(&mut cursor) {
                if !bound.is_extra() && bound.kind() != "lifetime" {
                    self.candidate(kind, bound, bound, owner);
                }
            }
        }
    }
}

fn context_size(context: &EnclosingContext) -> usize {
    size_of::<EnclosingContext>()
        + context.qualified_name.len()
        + context.signature.len()
        + context.kind.len()
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Position {
    Value,
    Callee,
    Destination,
    FunctionBounds,
    Type,
}

fn child_position(
    parent: Node<'_>,
    child: Node<'_>,
    field: Option<&str>,
    position: Position,
) -> Position {
    use Position::{Callee, Destination, Type, Value};
    match parent.kind() {
        "array_type" if field == Some("length") => Value,
        "type_parameters" | "where_clause" if position == Position::FunctionBounds => position,
        _ if matches!(position, Type | Position::FunctionBounds) => Type,
        "match_pattern" if field == Some("condition") => Value,
        "match_pattern" => Type,
        "match_arm" => Value,
        "assignment_expression" | "compound_assignment_expr" if field == Some("left") => {
            Destination
        }
        "index_expression" if parent.named_child(0) != Some(child) => Value,
        "unary_expression" if position == Destination => Value,
        "call_expression" if position == Destination => Destination,
        "call_expression" if field == Some("function") => Callee,
        "generic_function" if field == Some("function") => position,
        _ if matches!(
            field,
            Some(
                "pattern"
                    | "name"
                    | "type"
                    | "return_type"
                    | "trait"
                    | "parameters"
                    | "type_parameters"
                    | "type_arguments"
                    | "bounds"
            )
        ) || matches!(
            child.kind(),
            "where_clause"
                | "closure_parameters"
                | "parameters"
                | "type_arguments"
                | "type_parameters"
                | "trait_bounds"
        ) =>
        {
            Type
        }
        _ if position == Destination => Destination,
        _ => Value,
    }
}

fn attribute_start(item: Node<'_>) -> usize {
    std::iter::successors(item.prev_named_sibling(), Node::prev_named_sibling)
        .take_while(|n| {
            matches!(
                n.kind(),
                "attribute_item" | "line_comment" | "block_comment"
            )
        })
        .filter(|n| n.kind() == "attribute_item")
        .last()
        .map_or(item.start_byte(), |n| n.start_byte())
}

fn tokens(node: Node<'_>, source: &str) -> String {
    let mut result = String::new();
    let mut pending = vec![node];
    while let Some(token) = pending.pop() {
        if token.is_extra() {
            continue;
        }
        if token.child_count() == 0
            || (token.kind().ends_with("_literal") && token.kind() != "negative_literal")
        {
            result.push_str(text(token, source));
            continue;
        }
        let first = pending.len();
        let mut cursor = token.walk();
        pending.extend(token.children(&mut cursor));
        pending[first..].reverse();
    }
    result
}
