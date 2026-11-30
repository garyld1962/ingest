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
//! A declaration becomes a Symbol only where its name is reachable through
//! named scopes: at the top level, or as a member of a namespace, class,
//! abstract class or interface that is itself a Symbol. A declaration inside
//! a function, method or function-valued binding, or inside a type literal,
//! object literal or class expression, is local and gets no Symbol, the same
//! way the C# extractor passes over local functions. FR-4 states this rule
//! and Decision Record 20261130-0005 records it, so it narrows the list of
//! kinds above. When a Symbol encloses
//! it, its bytes stay in that Symbol's Chunks and its calls belong to that
//! Symbol. Without this rule an inner `helper` would take the qualified name
//! and `logical_id` of an unrelated top-level `helper`, and the two would
//! read as overloads.
//!
//! The `logical_id` hashes the literal `typescript`, the kind and the
//! normalized scope and name with generic arity, and has no parameter key
//! (ontology F6). Overload signatures and their implementation therefore share
//! one `logical_id`, while the `id` adds the path and an occurrence count so
//! each declaration keeps its own record. The `typescript` literal also keeps
//! a TypeScript class apart from a C# class with the same scope and name.
//!
//! Chunks follow the C# extractor's byte-exact contract: every Chunk's
//! `text` is the raw slice of the source over its own [`SourceRange`], with no
//! Markdown normalization, trimming or line-ending change. Classes, abstract
//! classes, interfaces, enums and namespaces get a `type_header` Chunk up to
//! their body and `type_context` Chunks for the body text between the
//! declarations inside it, while every other Symbol gets one `symbol` Chunk.
//! Oversized Chunks split at statement and member ends (`syntax_split`), then
//! at a UTF-8 character boundary (`text_split`). A file with syntax errors is
//! also covered whole by `syntax_error_fallback` Chunks, and a non-empty file
//! with no Chunks by `file` Chunks, the same labels the C# extractor uses.
//!
//! Each ESM `import` statement becomes an import Chunk in
//! [`ParsedFile::imports`], never a declaration Chunk (ontology F21). Each call
//! and `new` expression becomes an unresolved call Relationship owned by the
//! nearest enclosing Symbol, because syntax alone cannot bind a name to a
//! declaration.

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
/// effort, a warning Diagnostic is added, and the whole file is also
/// emitted as `syntax_error_fallback` Chunks so no source is lost. The
/// warning severity and the fallback labels match `parse_csharp`, as the plan
/// requires for the TypeScript fallbacks. A non-empty file that yields no
/// Chunks, such as one holding only a comment or only imports, is covered by
/// `file` Chunks instead.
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
    extractor.visit(tree.root_node(), "", &[], None, false);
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

/// Returns true for node kinds that are not Symbols themselves but whose
/// contents are local: object literals, type literals, class expressions and
/// function expressions.
///
/// [`Extractor::visit`] adds no Symbol for a declaration inside one of these.
/// A name declared there cannot be reached through a named scope, so giving
/// it one would file it under whatever scope happens to surround the
/// expression, such as a method `run` of `const a = { run() {} }` at the top
/// level.
fn is_local_scope(node_kind: &str) -> bool {
    matches!(
        node_kind,
        "object"
            | "object_type"
            | "class"
            | "arrow_function"
            | "function_expression"
            | "generator_function"
    )
}

/// Returns true for Symbol kinds that get a `type_header` Chunk and
/// `type_context` Chunks instead of one Chunk over their whole body.
///
/// These are the containers plus `enum`, whose body holds members that are
/// not Symbols. Chunking the body apart from the header means retrieving a
/// large class does not pull in every method body, as in the C# extractor.
fn has_header(k: &str) -> bool {
    is_container(k) || k == "enum"
}

/// The state of one walk over one file's syntax tree.
///
/// Serves FR-4.
struct Extractor<'a> {
    /// The file's full text; every range slices into it.
    source: &'a str,
    /// The repository-relative path, stored on records and hashed into ids.
    path: &'a str,
    /// The most bytes one Chunk may hold, at least 4.
    max_bytes: usize,
    /// The records gathered so far, returned by [`parse_typescript`].
    file: ParsedFile,
    /// How many declarations with each `logical_id` this file has seen so
    /// far. The count goes into the Symbol `id`, so overloads that share a
    /// logical identity each keep their own id.
    occurrences: BTreeMap<String, usize>,
}

impl Extractor<'_> {
    /// Visits `node` and its descendants, adding Symbols, Chunks, imports and
    /// call Relationships.
    ///
    /// `scope` is the dotted qualified name of the nearest enclosing
    /// namespace or container type, `enclosing` lists those containers from
    /// outermost to innermost, and `owner` is the id of the nearest enclosing
    /// Symbol, used as the source of call Relationships. Each call takes
    /// copies so a sibling never sees scope pushed by an earlier sibling.
    ///
    /// `local` is true when `node` sits inside a Symbol that is not a
    /// container, or inside one of the expressions [`is_local_scope`] names.
    /// A declaration found there adds no Symbol and no Chunks of its own, and
    /// its calls keep the enclosing `owner`. Once set, `local` stays set for
    /// every descendant, so a class declared inside a function contributes
    /// neither itself nor its methods. The alternative was to add the
    /// enclosing Symbol's name to the scope (`outer.helper`), which leaves
    /// declarations inside anonymous expressions with no name to add and
    /// repeats the outer Symbol's bytes in a second `symbol` Chunk.
    ///
    /// A type's `type_context` Chunks are added after its children are
    /// visited, because the gaps between members are taken from the Source
    /// Ranges of the Symbols those children added. That finds members wrapped
    /// in `export` or `declare` inside a namespace without matching each
    /// wrapper by hand.
    fn visit(
        &mut self,
        node: Node<'_>,
        scope: &str,
        enclosing: &[EnclosingContext],
        owner: Option<&str>,
        local: bool,
    ) {
        let mut local = local || is_local_scope(node.kind());
        let mut scope = scope.to_string();
        let mut enclosing = enclosing.to_vec();
        let mut owner = owner.map(str::to_string);
        if node.kind() == "import_statement" {
            let first = self.file.chunks.len();
            self.add_chunks(node.start_byte(), node.end_byte(), None, "import", &[]);
            self.file.imports.extend(self.file.chunks.drain(first..));
        }
        let mut context = None;
        if let Some(k) = kind(node, self.source).filter(|_| !local) {
            let added = self.add_symbol(node, k, &scope, &enclosing);
            if is_container(k) {
                scope = added.qualified_name;
                enclosing.push(EnclosingContext {
                    kind: k.into(),
                    qualified_name: scope.clone(),
                    signature: added.signature,
                    range: SourceRange::new(self.source, node.start_byte(), node.end_byte()),
                });
            } else {
                local = true;
            }
            if let Some(body_start) = added.body_start.filter(|_| has_header(k)) {
                context = Some((
                    added.id.clone(),
                    body_start,
                    added.end,
                    self.file.symbols.len(),
                    added.boundaries,
                ));
            }
            owner = Some(added.id);
        }
        if matches!(node.kind(), "call_expression" | "new_expression") {
            let target = node
                .child_by_field_name("function")
                .or_else(|| node.child_by_field_name("constructor"))
                .map_or("new", |n| text(n, self.source));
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
            self.visit(n, &scope, &enclosing, owner.as_deref(), local);
        }
        if let Some((id, body_start, end, first, boundaries)) = context {
            self.add_context(&id, body_start, end, first, &boundaries);
        }
    }

    /// Covers a type's body from `body_start` to `end` with `type_context`
    /// Chunks, skipping the ranges of the Symbols added from index `first`
    /// on, which are the declarations inside the body and have Chunks of
    /// their own.
    ///
    /// Symbols whose ranges overlap, such as two `const_function` bindings of
    /// one `const` statement, which each cover the whole statement, are
    /// skipped once by keeping `gap` at the furthest end seen.
    fn add_context(
        &mut self,
        id: &str,
        body_start: usize,
        end: usize,
        first: usize,
        boundaries: &[usize],
    ) {
        let members: Vec<(usize, usize)> = self.file.symbols[first..]
            .iter()
            .map(|s| (s.source_range.start_byte, s.source_range.end_byte))
            .collect();
        let mut gap = body_start;
        for (start, member_end) in members {
            let start = start.max(gap);
            self.add_chunks(gap, start, Some(id), "type_context", boundaries);
            gap = gap.max(member_end);
        }
        self.add_chunks(gap, end, Some(id), "type_context", boundaries);
    }

    /// Builds one Chunk over `source[start..end]` for an owning Symbol.
    ///
    /// The text is the exact source slice and is never trimmed or normalized.
    /// The id hashes the path, the owning Symbol id, the byte range and the
    /// strategy, separated by NUL bytes, the same formula as the C# extractor.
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
    /// Otherwise it splits at the furthest boundary in `boundaries` that
    /// fits, labelled `syntax_split`, or at the byte limit, labelled
    /// `text_split`, moved back to a UTF-8 character boundary. Every piece of
    /// `syntax_error_fallback` keeps that label. These are the C# extractor's
    /// rules; the C# method belongs to its own extractor state, so this copy
    /// keeps `src/code/syntax.rs` unchanged, as the plan's visibility-only
    /// rule for that file requires.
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

    /// Adds the Symbol of kind `k` declared by `node`, with its `symbol` or
    /// `type_header` Chunks, and returns what [`Extractor::visit`] needs to
    /// finish it.
    ///
    /// The qualified name spells generic parameters by name, as in
    /// `Box<T>.run`, while the identity name replaces them with a count, so
    /// renaming a type parameter keeps the `logical_id`. Constraints and
    /// defaults of type parameters are left out of both. The declaration
    /// range and signature start at any `export` or `declare` keyword, and a
    /// `const_function` Symbol's range covers the whole `const` statement.
    /// That matches the C# extractor, whose declaration range includes the
    /// modifiers.
    ///
    /// The declaration also starts at the first decorator of a class member,
    /// found by [`decorated_start`], so the signature, both ranges, the
    /// `symbol` Chunk and the documentation lookup all begin there. A JSDoc
    /// block sits above the decorators, not above the member's name, and
    /// FR-4 requires that block to attach.
    fn add_symbol(
        &mut self,
        node: Node<'_>,
        k: &str,
        scope: &str,
        enclosing: &[EnclosingContext],
    ) -> Added {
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
        let declaration_start = decorated_start(declaration);
        let signature = source[declaration_start..signature_end]
            .trim_end()
            .to_string();
        let (start, documentation) = documentation(source, declaration_start);
        let end = declaration.end_byte();
        let mut boundaries = vec![];
        collect_boundaries(declaration, &mut boundaries);
        let chunk_end = if has_header(k) && body.is_some() {
            signature_end
        } else {
            end
        };
        let strategy = if has_header(k) {
            "type_header"
        } else {
            "symbol"
        };
        self.add_chunks(start, chunk_end, Some(&id), strategy, &boundaries);
        self.file.symbols.push(Symbol {
            id: id.clone(),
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
            declaration_range: SourceRange::new(source, declaration_start, declaration.end_byte()),
            enclosing: enclosing.to_vec(),
        });
        Added {
            id,
            qualified_name,
            signature,
            body_start: body.map(|b| b.start_byte()),
            end,
            boundaries,
        }
    }
}

/// What [`Extractor::add_symbol`] hands back to [`Extractor::visit`] about the
/// Symbol it added.
struct Added {
    /// The new Symbol's id, the owner of calls and Chunks inside it.
    id: String,
    /// The qualified name, which becomes the scope of nested declarations.
    qualified_name: String,
    /// The declaration text up to its body, stored on enclosing contexts.
    signature: String,
    /// Where the body starts, or `None` for a declaration without one.
    body_start: Option<usize>,
    /// Where the declaration ends, including any `export` wrapper.
    end: usize,
    /// The split points found under the declaration, reused for its
    /// `type_context` Chunks.
    boundaries: Vec<usize>,
}

/// Collects the end offsets of every statement, declaration, class member,
/// block and switch case under `node`.
///
/// [`Extractor::add_chunks`] prefers these offsets as split points, so an
/// oversized function splits between statements before it falls back to a
/// byte split. The C# collector matches C# node names, which differ from the
/// TypeScript grammar's (`statement_block`, `lexical_declaration`,
/// `method_definition`), so this one is separate.
fn collect_boundaries(node: Node<'_>, out: &mut Vec<usize>) {
    let k = node.kind();
    if k.ends_with("statement")
        || k.ends_with("declaration")
        || k.ends_with("definition")
        || matches!(k, "statement_block" | "switch_case" | "switch_default")
    {
        out.push(node.end_byte());
    }
    let mut cursor = node.walk();
    for n in node.named_children(&mut cursor) {
        collect_boundaries(n, out);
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

/// Returns the byte where `declaration` starts once the decorators written
/// above it are counted.
///
/// The grammar keeps the decorators of a class, of an exported declaration
/// and of a field inside that node, so its start already covers them. The
/// decorators of a method, accessor or method signature in a class body are
/// separate sibling nodes placed before it, and this walks back over them.
/// The walk stops at the first sibling that is not a decorator, a comment
/// included, so only an unbroken run of decorators joins the declaration.
/// Checking the siblings of every declaration, instead of testing for a class
/// member first, needs no list of member node kinds; a declaration that is
/// not a class member never has a decorator sibling.
fn decorated_start(declaration: Node<'_>) -> usize {
    let mut first = declaration;
    while let Some(previous) = first.prev_sibling().filter(|p| p.kind() == "decorator") {
        first = previous;
    }
    first.start_byte()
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
