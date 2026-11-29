use super::model::*;
use crate::extract::cache::hash_bytes;
use anyhow::{ensure, Context, Result};
use std::collections::BTreeMap;
use tree_sitter::{Node, Parser};

fn text<'a>(node: Node<'_>, source: &'a str) -> &'a str {
    &source[node.byte_range()]
}
fn child<'tree>(node: Node<'tree>, kind: &str) -> Option<Node<'tree>> {
    let mut cursor = node.walk();
    let found = node.named_children(&mut cursor).find(|n| n.kind() == kind);
    found
}
fn kind(node: Node<'_>) -> Option<&'static str> {
    Some(match node.kind() {
        "class_declaration" => "class",
        "struct_declaration" => "struct",
        "interface_declaration" => "interface",
        "record_declaration" => "record",
        "enum_declaration" => "enum",
        "delegate_declaration" => "delegate",
        "method_declaration" => "method",
        "constructor_declaration" => "constructor",
        "property_declaration" => "property",
        "indexer_declaration" => "indexer",
        "operator_declaration" | "conversion_operator_declaration" => "operator",
        _ => return None,
    })
}
fn is_type(k: &str) -> bool {
    matches!(
        k,
        "class" | "struct" | "interface" | "record" | "enum" | "delegate"
    )
}
fn compact(s: &str) -> String {
    s.chars().filter(|c| !c.is_whitespace()).collect()
}

pub fn parse_csharp(path: &str, source: &str, max_bytes: usize) -> Result<ParsedFile> {
    ensure!(max_bytes >= 4, "max_chunk_bytes must be at least 4");
    let mut parser = Parser::new();
    parser.set_language(&tree_sitter_c_sharp::LANGUAGE.into())?;
    let tree = parser
        .parse(source, None)
        .context("C# parser returned no tree")?;
    let mut extractor = Extractor {
        source,
        path,
        max_bytes,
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
    // A file-scoped namespace is a sibling of subsequent declarations.
    let namespace_node = child(tree.root_node(), "file_scoped_namespace_declaration");
    let file_namespace = namespace_node
        .and_then(|n| n.child_by_field_name("name"))
        .map(|n| compact(text(n, source)))
        .unwrap_or_default();
    let namespace_context: Vec<_> = namespace_node
        .map(|n| EnclosingContext {
            kind: "namespace".into(),
            qualified_name: file_namespace.clone(),
            signature: text(n, source).into(),
            range: SourceRange::new(source, n.start_byte(), source.len()),
        })
        .into_iter()
        .collect();
    extractor.visit(tree.root_node(), &file_namespace, &namespace_context, None);
    if tree.root_node().has_error() {
        extractor.file.diagnostics.push(Diagnostic {
            path: Some(path.into()),
            range: Some(SourceRange::new(source, 0, source.len())),
            severity: "warning".into(),
            message: "Syntax errors: declarations are best-effort; fallback chunks preserve source"
                .into(),
            origin: "tree-sitter".into(),
        });
        extractor.add_chunks(0, source.len(), None, "syntax_error_fallback", &[]);
    } else if extractor.file.chunks.is_empty() && !source.is_empty() {
        extractor.add_chunks(0, source.len(), None, "file", &[]);
    }
    Ok(extractor.file)
}

struct Extractor<'a> {
    source: &'a str,
    path: &'a str,
    max_bytes: usize,
    file: ParsedFile,
    occurrences: BTreeMap<String, usize>,
}
impl Extractor<'_> {
    fn visit(
        &mut self,
        node: Node<'_>,
        scope: &str,
        enclosing: &[EnclosingContext],
        owner: Option<&str>,
    ) {
        let mut scope = scope.to_string();
        let mut enclosing = enclosing.to_vec();
        let mut owner = owner.map(str::to_string);
        if node.kind() == "namespace_declaration" {
            if let Some(name) = node.child_by_field_name("name") {
                let name = compact(text(name, self.source));
                scope = join(&scope, &name);
                enclosing.push(EnclosingContext {
                    kind: "namespace".into(),
                    qualified_name: scope.clone(),
                    signature: format!("namespace {name}"),
                    range: SourceRange::new(self.source, node.start_byte(), node.end_byte()),
                });
            }
        }
        if node.kind() == "using_directive" {
            let first = self.file.chunks.len();
            self.add_chunks(node.start_byte(), node.end_byte(), None, "import", &[]);
            self.file.imports.extend(self.file.chunks.drain(first..));
        }
        if let Some(k) = kind(node) {
            let name = node
                .child_by_field_name("name")
                .map(|n| text(n, self.source).to_string())
                .unwrap_or_else(|| {
                    if k == "indexer" {
                        "this".into()
                    } else {
                        "operator".into()
                    }
                });
            let generics = node
                .child_by_field_name("type_parameters")
                .or_else(|| child(node, "type_parameter_list"));
            let generic_suffix = generics
                .map(|n| compact(text(n, self.source)))
                .unwrap_or_default();
            let interface = child(node, "explicit_interface_specifier")
                .map(|n| compact(text(n, self.source)))
                .unwrap_or_default();
            let qualified_name = join(&scope, &format!("{interface}{name}{generic_suffix}"));
            // Parameter names, defaults and docs must not affect logical identity.
            let parameters = node.child_by_field_name("parameters");
            let mut generic_names = BTreeMap::new();
            for context in &enclosing {
                if let Some(last) = context.qualified_name.rsplit('.').next() {
                    if let Some(start) = last.find('<') {
                        for (i, name) in last[start + 1..last.len() - 1].split(',').enumerate() {
                            generic_names.insert(
                                name.to_string(),
                                format!("!{}:{i}", context.qualified_name.matches('.').count()),
                            );
                        }
                    }
                }
            }
            if let Some(generics) = generics {
                let mut c = generics.walk();
                for (i, parameter) in generics.named_children(&mut c).enumerate() {
                    let name = parameter
                        .child_by_field_name("name")
                        .map(|n| text(n, self.source))
                        .unwrap_or_else(|| text(parameter, self.source));
                    generic_names.insert(name.to_string(), format!("!!{i}"));
                }
            }
            let parameter_key = parameters
                .map(|p| {
                    let mut cursor = p.walk();
                    p.named_children(&mut cursor)
                        .filter(|n| n.kind() == "parameter")
                        .map(|p| {
                            let ty = p
                                .child_by_field_name("type")
                                .map(|n| normalize_type(text(n, self.source), &generic_names))
                                .unwrap_or_default();
                            let mut c = p.walk();
                            let modifiers = p
                                .named_children(&mut c)
                                .filter(|n| n.kind() == "modifier")
                                .map(|n| text(n, self.source))
                                .filter(|m| matches!(*m, "ref" | "out" | "in"))
                                .collect::<Vec<_>>()
                                .join(" ");
                            format!("{modifiers}:{ty}")
                        })
                        .collect::<Vec<_>>()
                        .join(",")
                })
                .unwrap_or_default();
            let arity = generics.map(|n| n.named_child_count()).unwrap_or(0);
            // Generic parameter spelling is irrelevant; normalize to arity for the local declaration.
            let identity_name = join(
                &normalize_scope(&scope),
                &format!("{interface}{name}`{arity}"),
            );
            let static_constructor =
                k == "constructor" && text(node, self.source).trim_start().starts_with("static ");
            let operator_identity = if k == "operator" {
                parameters
                    .map(|p| compact(&self.source[node.start_byte()..p.start_byte()]))
                    .unwrap_or_default()
            } else {
                String::new()
            };
            let logical_id = hash_bytes(format!("{k}\0{identity_name}\0{parameter_key}\0{static_constructor}\0{operator_identity}").as_bytes());
            let count = self.occurrences.entry(logical_id.clone()).or_default();
            let id = hash_bytes(format!("{}\0{logical_id}\0{count}", self.path).as_bytes());
            *count += 1;
            let body = node
                .child_by_field_name("body")
                .or_else(|| node.child_by_field_name("accessors"))
                .or_else(|| node.child_by_field_name("value"));
            let signature_end = body.map_or(node.end_byte(), |n| n.start_byte());
            let signature = self.source[node.start_byte()..signature_end]
                .trim_end()
                .to_string();
            let (start, documentation) = self.documentation(node.start_byte());
            let partial = {
                let mut c = node.walk();
                let found = node
                    .named_children(&mut c)
                    .any(|n| n.kind() == "modifier" && text(n, self.source) == "partial");
                found
            };
            let symbol = Symbol {
                id: id.clone(),
                logical_id,
                name,
                qualified_name: qualified_name.clone(),
                kind: k.into(),
                signature: signature.clone(),
                documentation,
                path: self.path.into(),
                language: "csharp".into(),
                partial,
                source_range: SourceRange::new(self.source, start, node.end_byte()),
                declaration_range: SourceRange::new(
                    self.source,
                    node.start_byte(),
                    node.end_byte(),
                ),
                enclosing: enclosing.clone(),
            };
            self.file.symbols.push(symbol);
            let chunk_end = if is_type(k) && body.is_some() {
                signature_end
            } else {
                node.end_byte()
            };
            let mut boundaries = vec![];
            collect_boundaries(node, &mut boundaries);
            self.add_chunks(
                start,
                chunk_end,
                Some(&id),
                if is_type(k) { "type_header" } else { "symbol" },
                &boundaries,
            );
            if is_type(k) {
                if let Some(body) = body {
                    // Preserve fields, enum values and surrounding syntax without
                    // duplicating bodies of separately chunked members.
                    let mut members = vec![];
                    collect_members(body, &mut members);
                    let mut gap = body.start_byte();
                    for member in members {
                        let member_start = self.documentation(member.start_byte()).0.max(gap);
                        self.add_chunks(gap, member_start, Some(&id), "type_context", &boundaries);
                        gap = member.end_byte();
                    }
                    self.add_chunks(gap, node.end_byte(), Some(&id), "type_context", &boundaries);
                }
            }
            owner = Some(id);
            if is_type(k) {
                scope = qualified_name;
                enclosing.push(EnclosingContext {
                    kind: k.into(),
                    qualified_name: scope.clone(),
                    signature,
                    range: SourceRange::new(self.source, node.start_byte(), node.end_byte()),
                });
            }
        }
        if matches!(
            node.kind(),
            "invocation_expression"
                | "object_creation_expression"
                | "implicit_object_creation_expression"
        ) {
            let target = node
                .child_by_field_name("function")
                .or_else(|| node.child_by_field_name("type"))
                .map(|n| text(n, self.source))
                .unwrap_or("new");
            self.file.relationships.push(Relationship {
                kind: "call".into(),
                source_id: owner.clone(),
                target_id: None,
                target_name: target.into(),
                path: self.path.into(),
                range: SourceRange::new(self.source, node.start_byte(), node.end_byte()),
                resolved: false,
                reason: Some("Syntax candidate; project analysis required".into()),
                project: None,
            });
        }
        let mut cursor = node.walk();
        for n in node.named_children(&mut cursor) {
            self.visit(n, &scope, &enclosing, owner.as_deref());
        }
    }
    fn documentation(&self, start: usize) -> (usize, String) {
        // Attach only contiguous XML doc lines immediately above the first attribute/modifier.
        let line_start = self.source[..start].rfind('\n').map_or(0, |p| p + 1);
        if !self.source[line_start..start].trim().is_empty() {
            return (start, String::new());
        }
        let mut doc_start = line_start;
        let mut found = false;
        for line in self.source[..line_start].split_inclusive('\n').rev() {
            if line.trim_start().starts_with("///") {
                doc_start -= line.len();
                found = true;
            } else {
                break;
            }
        }
        if found {
            return (doc_start, self.source[doc_start..line_start].to_string());
        }
        // C# also supports /** ... */ XML documentation comments.
        let prefix = self.source[..line_start].trim_end();
        if prefix.ends_with("*/") {
            if let Some(block) = prefix.rfind("/**") {
                if !prefix[block + 3..prefix.len() - 2].contains("*/") {
                    return (block, self.source[block..line_start].to_string());
                }
            }
        }
        (start, String::new())
    }
    fn chunk(&self, start: usize, end: usize, symbol_id: Option<&str>, strategy: &str) -> Chunk {
        Chunk {
            id: hash_bytes(
                format!(
                    "{}\0{}\0{start}\0{end}\0{strategy}",
                    self.path,
                    symbol_id.unwrap_or("")
                )
                .as_bytes(),
            ),
            symbol_id: symbol_id.map(str::to_string),
            path: self.path.into(),
            range: SourceRange::new(self.source, start, end),
            text: self.source[start..end].into(),
            strategy: strategy.into(),
        }
    }
    fn add_chunks(
        &mut self,
        mut start: usize,
        end: usize,
        owner: Option<&str>,
        strategy: &str,
        boundaries: &[usize],
    ) {
        while start < end {
            let limit = start.saturating_add(self.max_bytes).min(end);
            let (mut split, label) = if limit == end {
                (end, strategy)
            } else if let Some(b) = boundaries
                .iter()
                .copied()
                .filter(|b| *b > start && *b <= limit)
                .max()
            {
                (b, "syntax_split")
            } else {
                (limit, "text_split")
            };
            while !self.source.is_char_boundary(split) {
                split -= 1;
            }
            let label = if strategy == "syntax_error_fallback" {
                strategy
            } else {
                label
            };
            self.file
                .chunks
                .push(self.chunk(start, split, owner, label));
            start = split;
        }
    }
}
fn join(scope: &str, name: &str) -> String {
    if scope.is_empty() {
        name.into()
    } else {
        format!("{scope}.{name}")
    }
}
fn collect_boundaries(node: Node<'_>, out: &mut Vec<usize>) {
    if node.kind().ends_with("statement") || matches!(node.kind(), "block" | "accessor_declaration")
    {
        out.push(node.end_byte());
    }
    let mut cursor = node.walk();
    for n in node.named_children(&mut cursor) {
        collect_boundaries(n, out);
    }
}

fn collect_members<'tree>(node: Node<'tree>, out: &mut Vec<Node<'tree>>) {
    let mut cursor = node.walk();
    for child in node.named_children(&mut cursor) {
        if kind(child).is_some() {
            out.push(child);
        } else if child.kind().starts_with("preproc_") {
            collect_members(child, out);
        }
    }
}

fn normalize_scope(scope: &str) -> String {
    let mut result = String::new();
    let mut depth = 0usize;
    let mut arity = 0;
    for c in scope.chars() {
        match c {
            '<' => {
                depth += 1;
                if depth == 1 {
                    arity = 1;
                }
            }
            '>' => {
                depth = depth.saturating_sub(1);
                if depth == 0 {
                    result.push_str(&format!("`{arity}"));
                }
            }
            ',' if depth == 1 => arity += 1,
            _ if depth == 0 => result.push(c),
            _ => {}
        }
    }
    result
}
fn normalize_type(ty: &str, generics: &BTreeMap<String, String>) -> String {
    let mut result = String::new();
    let mut word = String::new();
    fn flush(result: &mut String, word: &mut String, generics: &BTreeMap<String, String>) {
        if !word.is_empty() {
            result.push_str(generics.get(word).unwrap_or(word));
            word.clear();
        }
    }
    for c in ty.chars() {
        if c.is_alphanumeric() || c == '_' || c == '@' {
            word.push(c);
        } else {
            flush(&mut result, &mut word, generics);
            if !c.is_whitespace() {
                result.push(c);
            }
        }
    }
    flush(&mut result, &mut word, generics);
    result
}
