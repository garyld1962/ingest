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
    extractor.declarations(root, &[], None);
    extractor.visit(root, None, false);
    if root.has_error() {
        extractor.file.diagnostics.push(Diagnostic {
            path: Some(path.into()),
            range: Some(SourceRange::new(source, 0, source.len())),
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

fn collect_ends(node: Node<'_>, ends: &mut Vec<usize>) {
    let mut cursor = node.walk();
    for child in node.named_children(&mut cursor) {
        collect_ends(child, ends);
        if matches!(node.kind(), "block" | "module") && !child.is_extra() {
            ends.push(child.end_byte());
        }
    }
}

/// Occurrences restart for each file so parsing another file cannot change
/// an existing overload's id. Serves FR-3.
struct Extractor<'a> {
    path: &'a str,
    source: &'a str,
    max_bytes: usize,
    occurrences: HashMap<String, usize>,
    ends: Vec<usize>,
    owners: HashMap<usize, usize>,
    file: ParsedFile,
}

impl Extractor<'_> {
    fn declarations(
        &mut self,
        suite: Node<'_>,
        enclosing: &[EnclosingContext],
        context: Option<(usize, &str)>,
    ) {
        let mut gap = context.map_or(0, |(start, _)| start);
        let mut cursor = suite.walk();
        for item in suite.named_children(&mut cursor) {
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
            if let Some((_, owner)) = context {
                self.chunks(gap, start, Some(owner), "type_context");
                gap = end;
            }
            let name = text(name_node, self.source);
            let qualified_name = join(enclosing.last().map_or("", |e| &e.qualified_name), name);
            let logical_id = hash_bytes(format!("{LANGUAGE}\0{kind}\0{qualified_name}").as_bytes());
            let occurrence = self.occurrences.entry(logical_id.clone()).or_default();
            let id = hash_bytes(format!("{}\0{logical_id}\0{occurrence}", self.path).as_bytes());
            *occurrence += 1;
            let range = SourceRange::new(self.source, start, end);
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
                let mut nested = enclosing.to_vec();
                nested.push(EnclosingContext {
                    kind: kind.into(),
                    qualified_name,
                    signature: signature.into(),
                    range,
                });
                self.declarations(body, &nested, Some((colon.end_byte(), &id)));
            } else {
                self.chunks(start, end, Some(&id), "symbol");
            }
        }
        if let Some((_, owner)) = context {
            self.chunks(gap, suite.end_byte(), Some(owner), "type_context");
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
            range: SourceRange::new(self.source, start, end),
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
            range: SourceRange::new(self.source, site.start_byte(), site.end_byte()),
            resolved: false,
            target_id: None,
            project: None,
            reason: Some("syntax candidate".into()),
        });
    }

    fn visit(&mut self, node: Node<'_>, parent_owner: Option<usize>, suppress_read: bool) {
        let owner = self.owners.get(&node.id()).copied().or(parent_owner);
        match node.kind() {
            "import_statement" | "import_from_statement" | "future_import_statement" => {
                self.file.imports.push(self.chunk(
                    node.start_byte(),
                    node.end_byte(),
                    None,
                    "import",
                ));
                return;
            }
            "call" => {
                if let Some(callee) = node.child_by_field_name("function") {
                    self.candidate("call", node, callee, owner);
                }
            }
            "dotted_name" => {
                let class_head = node.parent().is_some_and(|p| p.kind() == "class_pattern");
                let mut cursor = node.walk();
                let qualified = node
                    .named_children(&mut cursor)
                    .filter(|child| child.kind() == "identifier")
                    .nth(1)
                    .is_some();
                if class_head || qualified {
                    self.candidate("reference", node, node, owner);
                }
                return;
            }
            "identifier" | "attribute" if !suppress_read => {
                self.candidate("reference", node, node, owner)
            }
            _ => {}
        }
        let derived_class = node
            .parent()
            .filter(|parent| node.kind() == "argument_list" && parent.kind() == "class_definition");
        let derived_symbol = derived_class.and_then(|class| self.owners.get(&class.id()).copied());
        let mut cursor = node.walk();
        for (index, child) in (0_u32..).zip(node.children(&mut cursor)) {
            if !child.is_named() || child.is_extra() {
                continue;
            }
            let field = node.field_name_for_child(index);
            let base = derived_class.is_some()
                && !matches!(child.kind(), "keyword_argument" | "dictionary_splat");
            if let Some(symbol) = derived_symbol.filter(|_| base) {
                self.candidate("implementation", child, child, Some(symbol));
            }
            let skip = match (node.kind(), field) {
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
                    if child.kind() == "identifier"
                        && node.parent().is_some_and(|p| p.kind() == "case_pattern") =>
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
            };
            self.visit(child, owner, base || skip);
        }
    }
}
