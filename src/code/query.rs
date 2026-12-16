//! Read-side query layer for `ingest-code`: exact lookup, outline, lexical
//! search, relationship traversal and token-budgeted context.
//!
//! Every query runs against one [`Snapshot`] loaded under a single SQLite read
//! transaction, so a result never mixes rows from two index runs. Query results
//! come only from the stored index: no network, no API key, no embeddings and
//! no LLM. Loading the snapshot does touch the working tree, though, to report
//! freshness: [`Snapshot::load`] reads and hashes the current repository
//! inputs and fingerprints each configured semantic helper. That runs
//! `dotnet --list-sdks` only when a C# helper is configured; a TypeScript
//! helper is fingerprinted by reading and hashing its entry file, which starts
//! no process.
//! When semantic analysis is `unavailable` or `incomplete`, syntax lookup still
//! works and the envelope reports the degraded status. See
//! docs/decisions/ingest-code-typescript-m1/0001-separate-code-index.md.
//!
//! Every command answer is wrapped in a [`Response`] envelope that carries the
//! Response Envelope version ([`RESPONSE_ENVELOPE_VERSION`]), provenance,
//! freshness, per-Language capabilities and diagnostics next to the command's
//! own `data`. Entries of the shared lists are tagged with their [`Language`]
//! by [`LanguageEntry`], in the envelope only, so the stored and helper-facing
//! records keep their shape. Metadata is scoped to the selection: only the
//! paths, Symbol ids and relationship sites in `data` pull in their file hashes,
//! diagnostics, semantic declarations and unresolved relationships. Repository-wide
//! commands opt out with [`Snapshot::repository_response`].
//!
//! Selection rules: a selector matches a Symbol by exact name, qualified name,
//! Symbol id, logical id or semantic id; there is no fuzzy matching. List
//! results go through [`paginate`], which caps a page at 1000 items and
//! reports `next_offset` only when more items remain.
//!
//! Context budget: [`Snapshot::context`] adds candidate chunks in priority
//! order and measures the serialized JSON of the items with
//! [`approx_tokens`]. A chunk that does not fit has its source text cut at a
//! UTF-8 boundary found by binary search, with its [`SourceRange`] shortened
//! to match, so returned text always equals `source[start_byte..end_byte]`.
//! Anything cut or dropped is listed in [`ContextResult::omitted`].
//!
//! Serves FR-2, FR-9 and FR-10.
use super::{index::freshness, model::*, store::CodeStore};
use crate::tokens::approx_tokens;
use anyhow::{ensure, Context, Result};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;

/// The Response Envelope that wraps every `ingest-code` query answer.
///
/// The command result sits in `data`; every other field describes where that
/// result came from and how far it can be trusted, so an agent can judge a
/// stale or partly analysed answer without a second call. Diagnostics and
/// unresolved relationships are capped at 100 entries each, with separate
/// totals so a caller can tell the lists were cut; the caps and totals count
/// entries of every Language together. Serves FR-9 and FR-10.
#[derive(Debug, Serialize)]
pub struct Response<T: Serialize> {
    /// The Response Envelope version, [`RESPONSE_ENVELOPE_VERSION`]. It is
    /// separate from the Helper Protocol version, so a caller can tell an
    /// envelope shape change by this field alone.
    pub protocol_version: u32,
    /// Index identity: repository, commit, content hash, parser and schema
    /// versions, and the content hashes of the selected files only.
    pub provenance: Provenance,
    /// Whether the indexed inputs still match the files on disk.
    pub freshness: Freshness,
    /// What this index can answer: syntax lookup, and per Language the
    /// semantic status and which semantic edge kinds are available, plus
    /// fixed coverage notes.
    pub capabilities: Capabilities,
    /// Every project a semantic helper analysed, with its framework,
    /// configuration and the Language of that helper run.
    pub projects: Vec<LanguageEntry<ProjectAnalysis>>,
    /// Semantic declarations for Symbol ids that appear in `data`, each with
    /// the Language of the helper run that produced it.
    pub semantic_declarations: Vec<LanguageEntry<SemanticDeclaration>>,
    /// Up to 100 diagnostics in scope (selected files, project files and
    /// diagnostics with no path, or all of them for repository scope). A
    /// file diagnostic carries the Language of its path, a helper diagnostic
    /// the Language of its run.
    pub diagnostics: Vec<LanguageEntry<Diagnostic>>,
    /// Count of all syntax and semantic diagnostics in the index.
    pub diagnostics_total: usize,
    /// Count of diagnostics in scope before the 100-entry cap.
    pub diagnostics_selected_total: usize,
    /// Count of all indexed diagnostics, grouped by severity.
    pub diagnostics_by_severity: BTreeMap<String, usize>,
    /// Up to 100 unresolved relationships that touch the selection, each with
    /// the Language of its path.
    pub unresolved_relationships: Vec<LanguageEntry<Relationship>>,
    /// Count of all unresolved relationships in the index.
    pub unresolved_relationships_total: usize,
    /// Count of unresolved relationships in scope before the 100-entry cap.
    pub unresolved_relationships_selected_total: usize,
    /// `"selection"` when metadata is filtered to `data`, `"repository"`
    /// when it covers the whole index.
    pub metadata_scope: &'static str,
    /// The command's own result.
    pub data: T,
}
/// One entry of a shared envelope list, tagged with its [`Language`].
///
/// The tag is added by this wrapper, whose fields serialize flat beside
/// `language`, rather than as a field on [`Diagnostic`], [`Relationship`],
/// [`ProjectAnalysis`] or [`SemanticDeclaration`], because those records are
/// stored and exchanged with helpers and keep their shape (plan Task 9).
/// Serves FR-10.
#[derive(Debug, Serialize)]
pub struct LanguageEntry<T: Serialize> {
    /// Language of the entry's path, or of the helper run that produced it.
    pub language: Language,
    /// The entry itself.
    #[serde(flatten)]
    pub entry: T,
}
/// A coherent snapshot is loaded under a SQLite read transaction.
///
/// Holds the index state and every parsed file in memory, so a command's
/// lookups all see the same index run even if another process re-indexes
/// meanwhile. Freshness is computed once at load time against the working
/// tree by content hash. Serves FR-9 and FR-10.
pub struct Snapshot {
    /// Index-wide metadata, including semantic analysis results.
    pub state: IndexState,
    /// Every parsed source file, keyed by repository-relative path.
    pub files: BTreeMap<String, ParsedFile>,
    /// Freshness of the snapshot against the current working tree.
    pub freshness: Freshness,
}
impl Snapshot {
    /// Opens the index under `root` and loads one coherent snapshot.
    ///
    /// Fails when the index file is missing or holds no state, with a message
    /// telling the caller to run `ingest-code index`.
    ///
    /// Loading is not a pure index read. To report freshness it calls
    /// [`freshness`], which rescans the repository under `root`, reads and
    /// hashes the current inputs, and fingerprints each semantic helper the
    /// index was built with. That runs `dotnet --list-sdks` only for a C#
    /// helper; a TypeScript helper is fingerprinted by reading and hashing its
    /// entry file, which starts no process. The scan result only fills
    /// [`Snapshot::freshness`]; query results still come from the stored index
    /// alone. Serves FR-3 and FR-9.
    pub fn load(root: &Path) -> Result<Self> {
        let store = CodeStore::read(root)?;
        let (state, files) = store.snapshot()?;
        let state = state.context("Index is empty; run ingest-code index <repository>")?;
        let fresh = freshness(root, &state);
        Ok(Self {
            state,
            files,
            freshness: fresh,
        })
    }
    /// Wraps `data` in an envelope whose metadata is limited to the paths and
    /// Symbol ids that `data` mentions.
    pub fn response<T: Serialize>(&self, data: T) -> Response<T> {
        self.response_with_scope(data, false)
    }
    /// Wraps `data` in an envelope whose diagnostics and unresolved
    /// relationships cover the whole repository, for commands such as `status`
    /// that describe the index rather than a selection.
    pub fn repository_response<T: Serialize>(&self, data: T) -> Response<T> {
        self.response_with_scope(data, true)
    }
    /// Builds the envelope for both scopes.
    ///
    /// Projects, semantic declarations and diagnostics come from every
    /// Language's Semantic Analysis and are tagged with that Language; file
    /// diagnostics and unresolved relationships are tagged with the Language
    /// of their path. A helper's relationships are tagged by path too, which
    /// equals the run's Language because [`super::semantic::validate_response`]
    /// rejects an edge outside the files sent to that helper. Capabilities
    /// are reported per Language from [`Snapshot::language_analyses`].
    ///
    /// The selection is found by walking the serialized `data` for paths, ids
    /// and relationship sites (see [`collect_selected`]). Declaration paths of
    /// selected ids are added as well, because a tight context budget can omit
    /// every chunk and leave no path in `data`. Relationship pages scope
    /// unresolved metadata to their sites. Other selections match by source or
    /// target id, or by path when no id is selected. A Language's semantic
    /// edges are reported as available only when its analysis is `complete`
    /// or `incomplete` and found at least one project.
    fn response_with_scope<T: Serialize>(&self, data: T, repository: bool) -> Response<T> {
        let languages = self
            .language_analyses()
            .into_iter()
            .map(|(language, semantic)| {
                let available = matches!(semantic.status.as_str(), "complete" | "incomplete")
                    && !semantic.projects.is_empty();
                (
                    language,
                    LanguageCapabilities {
                        semantic_status: semantic.status,
                        helper_version: semantic.helper_version,
                        resolved_references: available,
                        call_graph: available,
                        implementations: available,
                    },
                )
            })
            .collect();
        let projects: Vec<_> = self
            .tagged_analyses()
            .flat_map(|(l, a)| a.projects.iter().cloned().map(tagged(l)))
            .collect();
        let mut diagnostics: Vec<_> = self
            .files
            .values()
            .flat_map(|f| {
                f.diagnostics
                    .iter()
                    .cloned()
                    .map(tagged(path_language(&f.path)))
            })
            .collect();
        diagnostics.extend(
            self.tagged_analyses()
                .flat_map(|(l, a)| a.diagnostics.iter().cloned().map(tagged(l))),
        );
        let diagnostics_total = diagnostics.len();
        let mut diagnostics_by_severity = BTreeMap::new();
        for diagnostic in &diagnostics {
            *diagnostics_by_severity
                .entry(diagnostic.entry.severity.clone())
                .or_insert(0) += 1;
        }
        // Return provenance and semantic identities for the selected data only.
        // Whole-repository maps would swamp a small context request.
        let mut selected_paths = BTreeSet::new();
        let mut selected_ids = BTreeSet::new();
        let mut selected_sites = BTreeSet::new();
        let serialized = serde_json::to_value(&data);
        if let Ok(value) = &serialized {
            collect_selected(
                value,
                &mut selected_paths,
                &mut selected_ids,
                &mut selected_sites,
            );
        }
        // Even a tiny context budget can omit every source chunk. Preserve the
        // requested declarations as the metadata selection in that case.
        for symbol in self
            .symbols()
            .into_iter()
            .filter(|s| selected_ids.contains(&s.id))
        {
            selected_paths.insert(symbol.path.clone());
        }
        diagnostics.retain(|d| {
            repository
                || d.entry.path.as_ref().is_none_or(|path| {
                    selected_paths.contains(path) || projects.iter().any(|p| p.entry.path == *path)
                })
        });
        let diagnostics_selected_total = diagnostics.len();
        let unresolved: Vec<_> = self
            .relationships()
            .into_iter()
            .filter(|r| !r.resolved)
            .collect();
        let total = unresolved.len();
        let unresolved: Vec<_> = unresolved
            .into_iter()
            .filter(|r| {
                repository
                    || if !selected_sites.is_empty() {
                        selected_sites.contains(&RelationshipSite::from(r))
                    } else if selected_ids.is_empty() {
                        selected_paths.contains(&r.path)
                    } else {
                        r.source_id
                            .as_ref()
                            .is_some_and(|id| selected_ids.contains(id))
                            || r.target_id
                                .as_ref()
                                .is_some_and(|id| selected_ids.contains(id))
                    }
            })
            .map(|r| LanguageEntry {
                language: path_language(&r.path),
                entry: r,
            })
            .collect();
        let unresolved_relationships_selected_total = unresolved.len();
        Response { protocol_version: RESPONSE_ENVELOPE_VERSION,
            provenance: Provenance { repository: self.state.root.clone(), indexed_commit: self.state.indexed_commit.clone(),
                indexed_at: self.state.indexed_at, indexed_content_hash: self.state.content_hash.clone(),
                parser_version: self.state.parser_version.clone(), schema_version: self.state.schema_version,
                file_hashes: self.files.iter().filter(|(p, _)| selected_paths.contains(*p))
                    .map(|(p, f)| (p.clone(), f.content_hash.clone())).collect() },
            freshness: self.freshness.clone(), capabilities: Capabilities { syntax: true, exact_lookup: true, lexical_search: true,
                languages,
                coverage_notes: vec!["Syntax identities are provisional; partial locations share logical_id".into(),
                    "Semantic edges describe the loaded framework/configuration; reflection, dynamic dispatch and inactive branches may be unresolved".into(),
                    "Stale results describe the indexed source snapshot, not current files".into(),
                    "Freshness covers tracked repository inputs; external imports/dependencies and SDK contents may require a rebuild".into()] },
            semantic_declarations: self.tagged_analyses().flat_map(|(l, a)| a.declarations.iter()
                .filter(|d| selected_ids.contains(&d.symbol_id)).cloned().map(tagged(l))).collect(), projects,
            diagnostics: diagnostics.into_iter().take(100).collect(), diagnostics_total,
            diagnostics_selected_total, diagnostics_by_severity,
            unresolved_relationships: unresolved.into_iter().take(100).collect(),
            unresolved_relationships_total: total, unresolved_relationships_selected_total,
            metadata_scope: if repository { "repository" } else { "selection" }, data }
    }
    /// Every stored Semantic Analysis, in [`Language`] order.
    fn analyses(&self) -> impl Iterator<Item = &SemanticAnalysis> {
        self.state.semantic_analyses.values()
    }
    /// Every stored Semantic Analysis with the Language its helper run
    /// analysed, in [`Language`] order.
    fn tagged_analyses(&self) -> impl Iterator<Item = (Language, &SemanticAnalysis)> {
        self.state.semantic_analyses.iter().map(|(l, a)| (*l, a))
    }
    /// The Semantic Analysis of each Language that has Source Files in the
    /// snapshot, in [`Language`] order.
    ///
    /// The Languages come from the snapshot's file paths, so a Language with
    /// no Source Files never appears, as `capabilities.languages` and the
    /// `status` command's `analysis` require. A Language with files but no
    /// stored analysis reads as `disabled`. Serves FR-10.
    pub fn language_analyses(&self) -> BTreeMap<Language, SemanticAnalysis> {
        self.files
            .keys()
            .map(|path| path_language(path))
            .collect::<BTreeSet<_>>()
            .into_iter()
            .map(|language| {
                let analysis = self
                    .state
                    .semantic_analyses
                    .get(&language)
                    .cloned()
                    .unwrap_or_else(|| SemanticAnalysis {
                        protocol_version: HELPER_PROTOCOL_VERSION,
                        status: "disabled".into(),
                        ..Default::default()
                    });
                (language, analysis)
            })
            .collect()
    }
    /// Every Symbol in the snapshot, in path order then file order.
    pub fn symbols(&self) -> Vec<&Symbol> {
        self.files.values().flat_map(|f| &f.symbols).collect()
    }
    /// Every Symbol the selector names exactly, after the optional filters.
    ///
    /// The selector is compared with the name, qualified name, Symbol id,
    /// logical id and semantic id; exact matching keeps lookups deterministic and
    /// avoids returning a near miss as if it were the requested declaration.
    /// `methods_only` keeps methods, constructors and operators. `path` and
    /// `signature` narrow overloads and partial declarations; `signature` matches
    /// either the syntax or the semantic signature. Semantic ids and signatures
    /// are looked up in every Language's analysis. Serves FR-3 and FR-9.
    pub fn matches(
        &self,
        selector: &str,
        methods_only: bool,
        path: Option<&str>,
        signature: Option<&str>,
    ) -> Vec<&Symbol> {
        self.symbols()
            .into_iter()
            .filter(|s| {
                let semantic = self
                    .analyses()
                    .flat_map(|a| &a.declarations)
                    .find(|d| d.symbol_id == s.id);
                (selector == s.name
                    || selector == s.qualified_name
                    || selector == s.id
                    || selector == s.logical_id
                    || semantic.is_some_and(|d| d.semantic_id == selector))
                    && (!methods_only
                        || matches!(s.kind.as_str(), "method" | "constructor" | "operator"))
                    && path.is_none_or(|p| p == s.path)
                    && signature.is_none_or(|sig| {
                        sig == s.signature || semantic.is_some_and(|d| d.signature == sig)
                    })
            })
            .collect()
    }
    /// Paginated [`Snapshot::matches`].
    pub fn find(
        &self,
        selector: &str,
        methods_only: bool,
        path: Option<&str>,
        signature: Option<&str>,
        limit: usize,
        offset: usize,
    ) -> Page<Symbol> {
        paginate(
            self.matches(selector, methods_only, path, signature)
                .into_iter()
                .cloned()
                .collect(),
            limit,
            offset,
        )
    }
    /// Paginated Symbols, optionally limited to one file, in file order.
    pub fn outline(&self, path: Option<&str>, limit: usize, offset: usize) -> Page<Symbol> {
        paginate(
            self.symbols()
                .into_iter()
                .filter(|s| path.is_none_or(|p| s.path == p))
                .cloned()
                .collect(),
            limit,
            offset,
        )
    }
    /// Paginated exact substring matches over the stored source bytes.
    ///
    /// Matching is literal and case-sensitive: no tokenizing, no index and no
    /// ranking, so results are reproducible and need nothing beyond the
    /// snapshot. Each hit returns the exact match range, an excerpt of the
    /// matching line limited to 128 bytes either side and moved inward to UTF-8
    /// boundaries, and the smallest Symbol that encloses the match. An empty
    /// query is an error, because it would match every byte offset.
    pub fn search(
        &self,
        query: &str,
        path: Option<&str>,
        limit: usize,
        offset: usize,
    ) -> Result<Page<SearchHit>> {
        ensure!(!query.is_empty(), "Search query cannot be empty");
        let mut hits = vec![];
        for f in self
            .files
            .values()
            .filter(|f| path.is_none_or(|p| f.path == p))
        {
            for (start, _) in f.source.match_indices(query) {
                let end = start + query.len();
                let line_start = f.source[..start].rfind('\n').map_or(0, |p| p + 1);
                let line_end = f.source[end..]
                    .find('\n')
                    .map_or(f.source.len(), |p| p + end);
                let mut excerpt_start = line_start.max(start.saturating_sub(128));
                let mut excerpt_end = line_end.min(end.saturating_add(128));
                while !f.source.is_char_boundary(excerpt_start) {
                    excerpt_start += 1;
                }
                while !f.source.is_char_boundary(excerpt_end) {
                    excerpt_end -= 1;
                }
                let symbol = f
                    .symbols
                    .iter()
                    .filter(|s| {
                        s.source_range.start_byte <= start && s.source_range.end_byte >= end
                    })
                    .min_by_key(|s| s.source_range.end_byte - s.source_range.start_byte)
                    .cloned();
                hits.push(SearchHit {
                    path: f.path.clone(),
                    content_hash: f.content_hash.clone(),
                    match_range: SourceRange::new(&f.source, start, end),
                    range: SourceRange::new(&f.source, excerpt_start, excerpt_end),
                    text: f.source[excerpt_start..excerpt_end].into(),
                    symbol,
                });
            }
        }
        Ok(paginate(hits, limit, offset))
    }
    /// Helper results take precedence over syntax calls at the same start byte.
    /// Python and Rust have no helper. Suppressing calls by start byte would
    /// drop the inner call in `factory()()`, so keep both in visitor order.
    pub fn relationships(&self) -> Vec<Relationship> {
        let mut edges: Vec<_> = self
            .analyses()
            .flat_map(|a| a.relationships.clone())
            .collect();
        let non_calls: BTreeSet<_> = self
            .analyses()
            .flat_map(|a| &a.non_call_ranges)
            .map(|r| (r.path.as_str(), r.range.start_byte))
            .collect();
        let mut analyzed_calls: BTreeSet<_> = edges
            .iter()
            .filter(|e| e.kind == "call")
            .map(|e| (e.path.clone(), e.range.start_byte))
            .collect();
        for file in self.files.values() {
            if syntax_only(path_language(&file.path).as_str()) {
                edges.extend_from_slice(&file.relationships);
                continue;
            }
            for edge in &file.relationships {
                if !non_calls.contains(&(edge.path.as_str(), edge.range.start_byte))
                    && analyzed_calls.insert((edge.path.clone(), edge.range.start_byte))
                {
                    edges.push(edge.clone());
                }
            }
        }
        edges.sort_by(|a, b| {
            (&a.path, a.range.start_byte, &a.kind, &a.target_id).cmp(&(
                &b.path,
                b.range.start_byte,
                &b.kind,
                &b.target_id,
            ))
        });
        edges
    }
    /// C# partial declarations can span files. Python, Rust and TypeScript logical
    /// ids omit the path, so widening across files would mix unrelated modules.
    /// Compiler identities are scoped to a project.
    ///
    /// Only resolved implementations can extend the inheritance chain. A
    /// unique bare name in Python or Rust gives direct evidence in that file
    /// alone. The target stays unbound even when the selector is an exact ID.
    ///
    /// # Errors
    ///
    /// Returns an error for an unknown relationship direction.
    pub fn related(
        &self,
        selector: &str,
        direction: &str,
        limit: usize,
        offset: usize,
    ) -> Result<Page<Relationship>> {
        let matching = self.matches(selector, false, None, None);
        let selected: BTreeSet<_> = matching.iter().map(|s| logical_group(s)).collect();
        let symbols = self.symbols();
        let mut syntax_targets: BTreeMap<_, _> = matching
            .iter()
            .filter(|s| direction != "callees" && syntax_only(&s.language))
            .map(|s| ((s.path.as_str(), s.name.as_str()), &s.logical_id))
            .collect();
        // A second declaration group in the same file can make the name ambiguous even for an exact ID.
        for symbol in &symbols {
            if syntax_targets.is_empty() {
                break;
            }
            let key = (symbol.path.as_str(), symbol.name.as_str());
            if syntax_targets
                .get(&key)
                .is_some_and(|id| *id != &symbol.logical_id)
            {
                syntax_targets.remove(&key);
            }
        }
        let mut ids: BTreeSet<_> = symbols
            .into_iter()
            .filter(|s| selected.contains(&logical_group(s)))
            .map(|s| s.id.as_str())
            .collect();
        let semantic_ids: BTreeSet<_> = self
            .analyses()
            .flat_map(|a| &a.declarations)
            .filter(|d| ids.contains(d.symbol_id.as_str()))
            .map(|d| (&d.project, &d.semantic_id))
            .collect();
        ids.extend(
            self.analyses()
                .flat_map(|a| &a.declarations)
                .filter(|d| semantic_ids.contains(&(&d.project, &d.semantic_id)))
                .map(|d| d.symbol_id.as_str()),
        );
        ensure!(
            matches!(
                direction,
                "references" | "callers" | "callees" | "implementations"
            ),
            "Unknown relationship direction"
        );
        let relationships = self.relationships();
        // Include overrides of overrides, retaining each edge's actual direct
        // contract so callers can reconstruct the inheritance chain.
        if direction == "implementations" {
            loop {
                let mut changed = false;
                for edge in &relationships {
                    if edge.kind == "implementation"
                        && edge.resolved
                        && edge.target_id.as_deref().is_some_and(|id| ids.contains(id))
                    {
                        if let Some(source) = edge.source_id.as_deref() {
                            changed |= ids.insert(source);
                        }
                    }
                }
                if !changed {
                    break;
                }
            }
        }
        let targets_selection = |edge: &Relationship| {
            edge.target_id.as_deref().is_some_and(|id| ids.contains(id))
                || (!edge.resolved
                    && syntax_targets
                        .contains_key(&(edge.path.as_str(), edge.target_name.as_str())))
        };
        let edges = relationships
            .iter()
            .filter(|e| match direction {
                "references" => e.kind == "reference" && targets_selection(e),
                "callers" => e.kind == "call" && targets_selection(e),
                "callees" => {
                    e.kind == "call" && e.source_id.as_deref().is_some_and(|id| ids.contains(id))
                }
                "implementations" => e.kind == "implementation" && targets_selection(e),
                _ => false,
            })
            .cloned()
            .collect();
        Ok(paginate(edges, limit, offset))
    }
    /// Builds a token-budgeted set of source chunks around a declaration.
    ///
    /// Candidates are added in this order: all requested declarations first;
    /// then, for each match in order, the imports of its file followed by its
    /// enclosing types; then, with `include_related`, the resolved callers and
    /// callees and the test candidates guessed from path and name. Imports and
    /// enclosing types are therefore interleaved per match, not grouped across
    /// all matches. Each chunk appears once.
    ///
    /// The budget is checked against the serialized JSON of all accepted items,
    /// not the source text alone, because metadata costs tokens too. A chunk that
    /// would exceed it is cut by binary search to the longest prefix, at a UTF-8
    /// boundary, that still fits; the cut chunk keeps its metadata, gets a
    /// shortened exact [`SourceRange`] and the `context_budget_split` strategy,
    /// and the dropped tail is recorded in `omitted`. A chunk where not even one
    /// byte fits is omitted whole. A budget of zero is an error.
    pub fn context(
        &self,
        selector: &str,
        path: Option<&str>,
        signature: Option<&str>,
        budget: usize,
        include_related: bool,
    ) -> Result<ContextResult> {
        ensure!(budget > 0, "Context token budget must be positive");
        let matches = self.matches(selector, false, path, signature);
        let mut candidates = vec![];
        let mut seen = BTreeSet::new();
        for symbol in &matches {
            self.context_for(symbol, "requested declaration", &mut seen, &mut candidates);
        }
        for symbol in &matches {
            let file = &self.files[&symbol.path];
            for chunk in &file.imports {
                if seen.insert(chunk.id.clone()) {
                    candidates.push(ContextItem {
                        chunk: chunk.clone(),
                        symbol: None,
                        content_hash: file.content_hash.clone(),
                        reason: "imports in declaration file".into(),
                    });
                }
            }
            for enclosing in &symbol.enclosing {
                if let Some(parent) = file.symbols.iter().find(|s| {
                    s.qualified_name == enclosing.qualified_name
                        && s.declaration_range == enclosing.range
                }) {
                    self.context_for(parent, "enclosing type", &mut seen, &mut candidates);
                }
            }
        }
        if include_related {
            let requested: BTreeSet<_> = matches.iter().map(|s| s.id.as_str()).collect();
            let edges = self.relationships();
            let related: BTreeSet<_> = edges
                .iter()
                .filter(|e| e.resolved && e.kind == "call")
                .filter_map(|e| {
                    if e.source_id
                        .as_deref()
                        .is_some_and(|id| requested.contains(id))
                    {
                        e.target_id.as_deref()
                    } else if e
                        .target_id
                        .as_deref()
                        .is_some_and(|id| requested.contains(id))
                    {
                        e.source_id.as_deref()
                    } else {
                        None
                    }
                })
                .collect();
            for s in self
                .symbols()
                .into_iter()
                .filter(|s| related.contains(s.id.as_str()))
            {
                self.context_for(s, "resolved caller or callee", &mut seen, &mut candidates);
            }
            for s in self.symbols().into_iter().filter(|s| {
                let lower = s.path.to_lowercase();
                (lower.contains("test") || lower.contains("spec"))
                    && matches.iter().any(|m| s.name.contains(&m.name))
            }) {
                self.context_for(
                    s,
                    "test candidate inferred from path/name; no coverage evidence",
                    &mut seen,
                    &mut candidates,
                );
            }
        }
        let mut items = vec![];
        let mut omitted = vec![];
        for mut item in candidates {
            items.push(item.clone());
            let cost = approx_tokens(&serde_json::to_string(&items)?);
            if cost <= budget {
                continue;
            }
            items.pop();
            // Trim only source text; keep metadata and adjust its exact source range.
            let original_end = item.chunk.range.end_byte;
            let mut lo = 0;
            let mut hi = item.chunk.text.len();
            let mut best = None;
            while lo <= hi {
                let mut mid = lo + (hi - lo) / 2;
                while !item.chunk.text.is_char_boundary(mid) {
                    mid -= 1;
                }
                let mut trial = item.clone();
                trial.chunk.text.truncate(mid);
                let source = &self.files[&trial.chunk.path].source;
                trial.chunk.range = SourceRange::new(
                    source,
                    trial.chunk.range.start_byte,
                    trial.chunk.range.start_byte + mid,
                );
                trial.chunk.strategy = "context_budget_split".into();
                items.push(trial.clone());
                let fits = approx_tokens(&serde_json::to_string(&items)?) <= budget;
                items.pop();
                if fits {
                    if mid > 0 {
                        best = Some(trial);
                    }
                    lo = mid + 1;
                    while lo <= hi && !item.chunk.text.is_char_boundary(lo) {
                        lo += 1;
                    }
                } else {
                    if mid == 0 {
                        break;
                    }
                    hi = mid - 1;
                }
            }
            if let Some(truncated) = best {
                omitted.push(Omitted {
                    chunk_id: item.chunk.id.clone(),
                    reason: format!(
                        "Source tail omitted: bytes {}..{original_end}",
                        truncated.chunk.range.end_byte
                    ),
                });
                item = truncated;
                items.push(item);
            } else {
                omitted.push(Omitted {
                    chunk_id: item.chunk.id,
                    reason: "Source and metadata do not fit remaining token budget".into(),
                });
            }
        }
        let tokens_used = if items.is_empty() {
            0
        } else {
            approx_tokens(&serde_json::to_string(&items)?)
        };
        Ok(ContextResult { matches: matches.iter().map(|s| s.id.clone()).collect(), budget_tokens: budget,
            tokens_used, budget_basis: "ceil(serialized UTF-8 bytes of items / 4), including signatures, docs and enclosing metadata".into(),
            items, omitted })
    }
    /// Appends each not-yet-seen chunk owned by `symbol` to `out`, tagged with
    /// `reason` so the caller can see why it was included.
    fn context_for(
        &self,
        symbol: &Symbol,
        reason: &str,
        seen: &mut BTreeSet<String>,
        out: &mut Vec<ContextItem>,
    ) {
        let file = &self.files[&symbol.path];
        for chunk in file
            .chunks
            .iter()
            .filter(|c| c.symbol_id.as_deref() == Some(&symbol.id))
        {
            if seen.insert(chunk.id.clone()) {
                out.push(ContextItem {
                    chunk: chunk.clone(),
                    symbol: Some(symbol.clone()),
                    content_hash: file.content_hash.clone(),
                    reason: reason.into(),
                });
            }
        }
    }
}

fn syntax_only(language: &str) -> bool {
    language == Language::Python.as_str() || language == Language::Rust.as_str()
}

fn logical_group(symbol: &Symbol) -> (Option<&str>, &str) {
    let file_local = symbol.language != Language::Csharp.as_str();
    (
        file_local.then_some(symbol.path.as_str()),
        &symbol.logical_id,
    )
}

/// One page of a list result.
///
/// Offset pagination is used because a snapshot is immutable while it is
/// queried, so offsets stay stable across page requests against the same
/// index run. Serves FR-10.
#[derive(Debug, Serialize)]
pub struct Page<T> {
    /// Number of items before pagination.
    pub total: usize,
    /// Index of the first returned item.
    pub offset: usize,
    /// Page size actually applied, after the 1000-item cap.
    pub limit: usize,
    /// The returned items.
    pub items: Vec<T>,
    /// Offset of the next page, or `None` when this is the last page or
    /// `limit` is zero.
    pub next_offset: Option<usize>,
}
/// Slices `items` into one [`Page`], capping `limit` at 1000 so one call
/// cannot return an unbounded result.
fn paginate<T>(items: Vec<T>, limit: usize, offset: usize) -> Page<T> {
    let total = items.len();
    let limit = limit.min(1000);
    let next_offset =
        (limit > 0 && offset.saturating_add(limit) < total).then_some(offset.saturating_add(limit));
    Page {
        total,
        offset,
        limit,
        items: items.into_iter().skip(offset).take(limit).collect(),
        next_offset,
    }
}
/// One lexical search match with an exact range and a short excerpt.
///
/// Carries the file content hash so a caller can tell whether the hit still
/// matches the file on disk. Serves FR-9 and FR-10.
#[derive(Debug, Serialize)]
pub struct SearchHit {
    /// Repository-relative path of the matching file.
    pub path: String,
    /// Content hash of the indexed file.
    pub content_hash: String,
    /// Exact byte range of the matched text.
    pub match_range: SourceRange,
    /// Byte range of `text` within the file.
    pub range: SourceRange,
    /// Excerpt of the matching line around the match, verbatim from source.
    pub text: String,
    /// Smallest Symbol whose source range encloses the match, if any.
    pub symbol: Option<Symbol>,
}
/// One source chunk returned by a context query, with the reason it was
/// chosen. Serves FR-10.
#[derive(Debug, Clone, Serialize)]
pub struct ContextItem {
    /// The chunk; its text equals the source slice its range names.
    pub chunk: Chunk,
    /// The Symbol that owns the chunk; `None` for import chunks.
    pub symbol: Option<Symbol>,
    /// Content hash of the file the chunk comes from.
    pub content_hash: String,
    /// Why the chunk was included, for example `requested declaration`.
    pub reason: String,
}
/// A chunk that a context query cut or dropped to stay within the budget.
///
/// Reported explicitly so a caller never mistakes a partial answer for a
/// complete one. Serves FR-10.
#[derive(Debug, Serialize)]
pub struct Omitted {
    /// Id of the chunk that was cut or dropped.
    pub chunk_id: String,
    /// What was left out, with the omitted byte range when the chunk was cut.
    pub reason: String,
}
/// The result of a context query: the chunks that fit the budget and an
/// account of what did not. Serves FR-10.
#[derive(Debug, Serialize)]
pub struct ContextResult {
    /// Symbol ids the selector matched.
    pub matches: Vec<String>,
    /// The requested token budget.
    pub budget_tokens: usize,
    /// Estimated tokens of the returned `items`; never more than the budget.
    pub tokens_used: usize,
    /// How `tokens_used` is estimated.
    pub budget_basis: String,
    /// Returned chunks in priority order.
    pub items: Vec<ContextItem>,
    /// Chunks that were cut or dropped for the budget.
    pub omitted: Vec<Omitted>,
}

/// Returns a function that wraps one entry in a [`LanguageEntry`] for
/// `language`, for use in `map` over a list of one Language's entries.
fn tagged<T: Serialize>(language: Language) -> impl Fn(T) -> LanguageEntry<T> {
    move |entry| LanguageEntry { language, entry }
}

/// The Language of an indexed path.
///
/// A path with no Source File extension reads as C#, matching the index
/// update, which parses such a path with the C# extractor.
fn path_language(path: &str) -> Language {
    Language::from_path(path).unwrap_or(Language::Csharp)
}

#[derive(Deserialize, PartialEq, Eq, PartialOrd, Ord)]
struct RelationshipByteRange {
    start_byte: usize,
    end_byte: usize,
}

#[derive(Deserialize, PartialEq, Eq, PartialOrd, Ord)]
struct RelationshipSite<'a> {
    path: &'a str,
    range: RelationshipByteRange,
    kind: &'a str,
    target_name: &'a str,
    resolved: bool,
    source_id: Option<&'a str>,
    target_id: Option<&'a str>,
    project: Option<&'a str>,
}

impl<'a> From<&'a Relationship> for RelationshipSite<'a> {
    fn from(edge: &'a Relationship) -> Self {
        Self {
            path: &edge.path,
            range: RelationshipByteRange {
                start_byte: edge.range.start_byte,
                end_byte: edge.range.end_byte,
            },
            kind: &edge.kind,
            target_name: &edge.target_name,
            resolved: edge.resolved,
            source_id: edge.source_id.as_deref(),
            target_id: edge.target_id.as_deref(),
            project: edge.project.as_deref(),
        }
    }
}

/// Collects every `path` value and every `id`, `symbol_id`, `source_id` and
/// `target_id` string, every relationship site and the strings in any
/// `matches` array from a serialized response payload.
fn collect_selected<'a>(
    value: &'a serde_json::Value,
    paths: &mut BTreeSet<String>,
    ids: &mut BTreeSet<String>,
    sites: &mut BTreeSet<RelationshipSite<'a>>,
) {
    match value {
        serde_json::Value::Object(map) => {
            if let Some(site) = map
                .get("target_name")
                .and_then(|_| RelationshipSite::deserialize(value).ok())
            {
                sites.insert(site);
            }
            for (key, value) in map {
                if let Some(s) = value.as_str() {
                    if key == "path" {
                        paths.insert(s.into());
                    }
                    if matches!(key.as_str(), "id" | "symbol_id" | "source_id" | "target_id") {
                        ids.insert(s.into());
                    }
                }
                if key == "matches" {
                    if let Some(matches) = value.as_array() {
                        ids.extend(matches.iter().filter_map(|v| v.as_str()).map(String::from));
                    }
                }
                collect_selected(value, paths, ids, sites);
            }
        }
        serde_json::Value::Array(values) => {
            for value in values {
                collect_selected(value, paths, ids, sites);
            }
        }
        _ => {}
    }
}
