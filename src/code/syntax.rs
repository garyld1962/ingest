//! Tree-sitter syntax extraction for C# source files.
//!
//! [`parse_csharp`] turns one file into a [`ParsedFile`]: Symbols for types
//! and members, exact-range Chunks, import Chunks for `using` directives,
//! syntax-candidate call Relationships, and Diagnostics for parse errors. It
//! needs no compiler, project file, network or model, so syntax lookup works
//! even when the Roslyn helper is missing or fails. Serves FR-9.
//!
//! Source is never normalized. Every Chunk's `text` is the slice
//! `source[start..end]` over its own [`SourceRange`], so a caller can map any
//! result straight back to the file's bytes, including Unicode, CRLF line
//! endings and Markdown-like characters. That is why this module works on the
//! raw string and never on the document pipeline's cleaned text. See
//! docs/decisions/ingest-code-typescript-m1/0001-separate-code-index.md. FR-4
//! holds the TypeScript extractor to this same byte-exact Chunk contract.
//!
//! Each declaration has two identities. The `logical_id` groups declarations
//! by kind, qualified scope, generic arity and parameter types and modifiers,
//! so overloads stay distinct while partial declarations share one identity,
//! and editing documentation, bodies or parameter names leaves it unchanged.
//! The `id` adds the path and an occurrence count, so every declaration
//! location keeps its own record. Syntax identities are provisional: aliases,
//! qualified type spellings, tuple names and conditional code can need Roslyn
//! to tell whether two declarations are the same symbol.
//!
//! Types contribute a header Chunk and context Chunks for fields, enum values
//! and surrounding syntax, while members get their own Chunks, so retrieving a
//! large class does not pull in every method body. Oversized Chunks split at
//! statement and block ends where possible, and at a UTF-8 character boundary
//! otherwise. A file with syntax errors is still fully covered by labelled
//! fallback Chunks. Serves FR-2.

use super::model::*;
use crate::extract::cache::hash_bytes;
use anyhow::{ensure, Context, Result};
use std::collections::BTreeMap;
use tree_sitter::{Node, Parser};

/// Returns the exact source bytes a node spans, borrowed from `source`.
///
/// [inferred] Borrowing keeps names and signatures byte-identical to the
/// file and avoids a copy for every lookup.
fn text<'a>(node: Node<'_>, source: &'a str) -> &'a str {
    &source[node.byte_range()]
}
/// Returns the first named child of `node` with the given Tree-sitter kind.
///
/// [inferred] Some grammar nodes, such as `type_parameter_list` and
/// `explicit_interface_specifier`, are reached by kind rather than by field
/// name. The result is bound before returning so the cursor's borrow ends
/// first.
fn child<'tree>(node: Node<'tree>, kind: &str) -> Option<Node<'tree>> {
    let mut cursor = node.walk();
    let found = node.named_children(&mut cursor).find(|n| n.kind() == kind);
    found
}
/// Maps a Tree-sitter declaration kind to the Symbol kind stored in the
/// index, or `None` when the node is not a declaration that becomes a Symbol.
///
/// [inferred] Both operator grammar kinds map to `operator` because callers
/// look operators up as one kind; the conversion keyword still reaches the
/// logical identity through the operator signature in
/// [`Extractor::visit`]. Fields and enum values are not Symbols; they are
/// kept in their type's context Chunks instead.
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
/// Returns true for Symbol kinds that are types and can enclose members.
///
/// Type Symbols get a header Chunk plus context Chunks instead of one Chunk
/// over their whole body, and they extend the scope of nested declarations.
fn is_type(k: &str) -> bool {
    matches!(
        k,
        "class" | "struct" | "interface" | "record" | "enum" | "delegate"
    )
}
/// Removes all whitespace from `s`.
///
/// Used only for names and keys, never for Chunk text, so `Foo< T >` and
/// `Foo<T>` give the same qualified name and identity while stored source
/// stays unchanged.
fn compact(s: &str) -> String {
    s.chars().filter(|c| !c.is_whitespace()).collect()
}

/// Parses one C# file into Symbols, Chunks, imports, call Relationships and
/// Diagnostics.
///
/// `path` is the repository-relative path stored on every record and mixed
/// into Symbol and Chunk ids. `max_bytes` caps each Chunk's length in bytes;
/// it must be at least 4 so a Chunk can always hold one whole UTF-8
/// character, which keeps the split loop in [`Extractor::add_chunks`] moving
/// forward.
///
/// A file-scoped namespace is not a parent of the declarations after it in
/// the syntax tree, so its name and context are computed here and passed in as
/// the starting scope. When the tree has errors, declarations are kept as
/// best effort, a warning Diagnostic is added, and the whole file is also
/// emitted as `syntax_error_fallback` Chunks so no source is lost. A
/// non-empty file that yields no Chunks, such as one holding only `using`
/// directives, is covered by `file` Chunks instead.
///
/// # Errors
///
/// Fails when `max_bytes` is below 4, when the grammar cannot be loaded, or
/// when the parser returns no tree.
///
/// Serves FR-9.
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

/// The state of one walk over one file's syntax tree.
///
/// [inferred] Grouping the source, path, budget and output lets the
/// recursive walk add records without threading them through every call.
/// Serves FR-9.
struct Extractor<'a> {
    /// The file's full text; every range and Chunk slices into it.
    source: &'a str,
    /// The repository-relative path, stored on records and hashed into ids.
    path: &'a str,
    /// The most bytes one Chunk may hold, at least 4.
    max_bytes: usize,
    /// The records gathered so far, returned by [`parse_csharp`].
    file: ParsedFile,
    /// How many declarations with each `logical_id` this file has seen so
    /// far. The count goes into the Symbol `id`, so partial declarations and
    /// other repeats in one file each keep their own id.
    occurrences: BTreeMap<String, usize>,
}
impl Extractor<'_> {
    /// Visits `node` and its descendants, adding Symbols, Chunks, imports and
    /// call Relationships.
    ///
    /// `scope` is the dotted qualified name of the nearest enclosing namespace
    /// or type, `enclosing` lists those containers from outermost to
    /// innermost, and `owner` is the id of the nearest enclosing Symbol, used
    /// as the source of call Relationships. Each call takes copies so a
    /// sibling never sees scope pushed by an earlier sibling.
    ///
    /// The logical identity hashes, separated by NUL bytes: the kind; the
    /// identity name (scope with generic arguments replaced by their count,
    /// explicit interface prefix, name and the declaration's own arity); the
    /// parameter key (each parameter's `ref`, `out` or `in` modifier and type);
    /// whether the constructor is static; and, for operators, the compacted
    /// text before the parameter list. Parameter names, defaults,
    /// documentation and bodies are left out so editing them keeps the
    /// identity. Overloads differ in their parameter key, so they stay
    /// distinct.
    ///
    /// [inferred] Generic parameter names in parameter types are replaced by
    /// position, `!!<i>` for the declaration's own and `!<depth>:<i>` for an
    /// enclosing type's, so renaming `T` to `TItem` does not change identity.
    /// The `id` hashes the path, the logical id and the occurrence count, so
    /// it is stable while declarations keep their order and differs for each
    /// location of a partial declaration. NUL separators keep one field from
    /// running into the next.
    ///
    /// Call, `new` and target-typed `new` expressions become unresolved call
    /// Relationships with the raw target text, because syntax alone cannot
    /// bind a name to a declaration; Roslyn resolves them when available.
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
    /// Finds the XML documentation comment directly above a declaration that
    /// starts at byte `start`.
    ///
    /// Returns the byte offset where the Symbol's source range should begin
    /// and the comment's exact text. Only a run of contiguous `///` lines
    /// directly above the declaration counts, or failing that one `/** */`
    /// block that is the last non-whitespace text before the declaration's
    /// line; blank lines may separate that block from the declaration. When
    /// code shares the declaration's line before `start`, or no comment is
    /// found, it returns `(start, "")`.
    ///
    /// [inferred] Requiring `///` lines to touch the declaration keeps an
    /// unrelated comment from being attached after a blank line. The text is
    /// returned unchanged, comment markers included, so the documentation is
    /// a verbatim slice of the file like every other stored string.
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
    /// Builds one Chunk over `source[start..end]` for an owning Symbol.
    ///
    /// The text is the exact source slice and is never trimmed or normalized,
    /// so it always equals the file's bytes over the Chunk's range. The id
    /// hashes the path, the owning Symbol id, the byte range and the strategy,
    /// separated by NUL bytes.
    ///
    /// [inferred] Hashing those fields makes the id stable when the same bytes
    /// are indexed again, distinct for every split of one Symbol, and new
    /// whenever the range moves. The id identifies a position (path, Symbol,
    /// range and strategy), not content: an edit that keeps those four the
    /// same keeps the id while the text changes. Callers detect changed text
    /// by comparing [`ParsedFile::content_hash`], not the Chunk id.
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
    /// Covers `source[start..end]` with Chunks of at most `max_bytes` bytes
    /// each, leaving no gaps and no overlaps.
    ///
    /// When the remaining range fits, the last Chunk takes `strategy`.
    /// Otherwise it splits at the furthest syntax boundary that fits, labelled
    /// `syntax_split`, or at the byte limit, labelled `text_split`, moved back
    /// to a UTF-8 character boundary so no character is cut in half.
    /// `syntax_error_fallback` keeps its label on every piece so callers can
    /// always tell fallback text apart.
    ///
    /// [inferred] A `max_bytes` of at least 4, checked in [`parse_csharp`],
    /// means moving back to a character boundary never reaches `start`, so
    /// each pass makes progress.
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
/// Appends `name` to a dotted `scope`, or returns `name` alone at the top
/// level.
fn join(scope: &str, name: &str) -> String {
    if scope.is_empty() {
        name.into()
    } else {
        format!("{scope}.{name}")
    }
}
/// Collects the end offsets of every statement, block and accessor under
/// `node`.
///
/// [`Extractor::add_chunks`] prefers these offsets as split points, so an
/// oversized member splits between statements before it falls back to a
/// byte split.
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

/// Collects the member declarations of a type body that get their own
/// Chunks.
///
/// It looks inside preprocessor blocks too, because members under `#if` are
/// still separately chunked and must not be repeated in the type's context
/// Chunks.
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

/// Replaces each generic argument list in a dotted scope with a backtick and
/// its argument count, so `Outer<TKey, TValue>.Inner` becomes
/// ``Outer`2.Inner``.
///
/// The logical identity depends on generic arity, not on the names chosen for
/// type parameters. [inferred] The backtick form matches .NET metadata names.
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
/// Builds the identity key for a parameter type: whitespace is dropped and
/// each identifier found in `generics` is replaced by its positional
/// placeholder.
///
/// [inferred] A type is split into words (letters, digits, `_` and the `@`
/// verbatim prefix) and punctuation, so `List<T>` and `List< T >` give the same
/// key and only whole identifiers are replaced. Type aliases and qualified
/// spellings are not resolved; that is why syntax identities are provisional.
fn normalize_type(ty: &str, generics: &BTreeMap<String, String>) -> String {
    let mut result = String::new();
    let mut word = String::new();
    /// Appends the pending identifier, or its generic placeholder, to the key
    /// and clears it.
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
