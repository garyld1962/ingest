use super::{index::freshness, model::*, store::CodeStore};
use crate::tokens::approx_tokens;
use anyhow::{ensure, Context, Result};
use serde::Serialize;
use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;

#[derive(Debug, Serialize)]
pub struct Response<T: Serialize> {
    pub protocol_version: u32,
    pub provenance: Provenance,
    pub freshness: Freshness,
    pub capabilities: Capabilities,
    pub projects: Vec<ProjectAnalysis>,
    pub semantic_declarations: Vec<SemanticDeclaration>,
    pub diagnostics: Vec<Diagnostic>,
    pub diagnostics_total: usize,
    pub diagnostics_selected_total: usize,
    pub diagnostics_by_severity: BTreeMap<String, usize>,
    pub unresolved_relationships: Vec<Relationship>,
    pub unresolved_relationships_total: usize,
    pub unresolved_relationships_selected_total: usize,
    pub metadata_scope: &'static str,
    pub data: T,
}
/// A coherent snapshot is loaded under a SQLite read transaction.
pub struct Snapshot {
    pub state: IndexState,
    pub files: BTreeMap<String, ParsedFile>,
    pub freshness: Freshness,
}
impl Snapshot {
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
    pub fn response<T: Serialize>(&self, data: T) -> Response<T> {
        self.response_with_scope(data, false)
    }
    pub fn repository_response<T: Serialize>(&self, data: T) -> Response<T> {
        self.response_with_scope(data, true)
    }
    fn response_with_scope<T: Serialize>(&self, data: T, repository: bool) -> Response<T> {
        let semantic = &self.state.semantics;
        let available = matches!(semantic.status.as_str(), "complete" | "incomplete")
            && !semantic.projects.is_empty();
        let mut diagnostics: Vec<_> = self
            .files
            .values()
            .flat_map(|f| f.diagnostics.clone())
            .collect();
        diagnostics.extend(semantic.diagnostics.clone());
        let diagnostics_total = diagnostics.len();
        let mut diagnostics_by_severity = BTreeMap::new();
        for diagnostic in &diagnostics {
            *diagnostics_by_severity
                .entry(diagnostic.severity.clone())
                .or_insert(0) += 1;
        }
        // Return provenance and semantic identities for the selected data only.
        // Whole-repository maps would swamp a small context request.
        let mut selected_paths = BTreeSet::new();
        let mut selected_ids = BTreeSet::new();
        if let Ok(value) = serde_json::to_value(&data) {
            collect_selected(&value, &mut selected_paths, &mut selected_ids);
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
                || d.path.as_ref().is_none_or(|path| {
                    selected_paths.contains(path)
                        || semantic.projects.iter().any(|p| p.path == *path)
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
                    || if selected_ids.is_empty() {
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
            .collect();
        let unresolved_relationships_selected_total = unresolved.len();
        Response { protocol_version: PROTOCOL_VERSION,
            provenance: Provenance { repository: self.state.root.clone(), indexed_commit: self.state.indexed_commit.clone(),
                indexed_at: self.state.indexed_at, indexed_content_hash: self.state.content_hash.clone(),
                parser_version: self.state.parser_version.clone(), schema_version: self.state.schema_version,
                file_hashes: self.files.iter().filter(|(p, _)| selected_paths.contains(*p))
                    .map(|(p, f)| (p.clone(), f.content_hash.clone())).collect() },
            freshness: self.freshness.clone(), capabilities: Capabilities { syntax: true, exact_lookup: true, lexical_search: true,
                semantic_status: semantic.status.clone(), resolved_references: available, call_graph: available, implementations: available,
                coverage_notes: vec!["Syntax identities are provisional; partial locations share logical_id".into(),
                    "Semantic edges describe the loaded framework/configuration; reflection, dynamic dispatch and inactive branches may be unresolved".into(),
                    "Stale results describe the indexed source snapshot, not current files".into(),
                    "Freshness covers tracked repository inputs; external imports/dependencies and SDK contents may require a rebuild".into()] },
            projects: semantic.projects.clone(), semantic_declarations: semantic.declarations.iter()
                .filter(|d| selected_ids.contains(&d.symbol_id)).cloned().collect(),
            diagnostics: diagnostics.into_iter().take(100).collect(), diagnostics_total,
            diagnostics_selected_total, diagnostics_by_severity,
            unresolved_relationships: unresolved.into_iter().take(100).collect(),
            unresolved_relationships_total: total, unresolved_relationships_selected_total,
            metadata_scope: if repository { "repository" } else { "selection" }, data }
    }
    pub fn symbols(&self) -> Vec<&Symbol> {
        self.files.values().flat_map(|f| &f.symbols).collect()
    }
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
                    .state
                    .semantics
                    .declarations
                    .iter()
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
    pub fn relationships(&self) -> Vec<Relationship> {
        let mut edges = self.state.semantics.relationships.clone();
        let non_calls: BTreeSet<_> = self
            .state
            .semantics
            .non_call_ranges
            .iter()
            .map(|r| (r.path.as_str(), r.range.start_byte))
            .collect();
        let mut analyzed_calls: BTreeSet<_> = edges
            .iter()
            .filter(|e| e.kind == "call")
            .map(|e| (e.path.clone(), e.range.start_byte))
            .collect();
        // Keep syntax candidates only where Roslyn did not analyze that source range.
        for file in self.files.values() {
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
    pub fn related(
        &self,
        selector: &str,
        direction: &str,
        limit: usize,
        offset: usize,
    ) -> Result<Page<Relationship>> {
        let matching = self.matches(selector, false, None, None);
        let logical_ids: BTreeSet<_> = matching.iter().map(|s| &s.logical_id).collect();
        let mut ids: BTreeSet<_> = self
            .symbols()
            .into_iter()
            .filter(|s| logical_ids.contains(&s.logical_id))
            .map(|s| s.id.as_str())
            .collect();
        let semantic_ids: BTreeSet<_> = self
            .state
            .semantics
            .declarations
            .iter()
            .filter(|d| ids.contains(d.symbol_id.as_str()))
            .map(|d| (&d.project, &d.semantic_id))
            .collect();
        ids.extend(
            self.state
                .semantics
                .declarations
                .iter()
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
        let edges = relationships
            .iter()
            .filter(|e| match direction {
                "references" => {
                    e.kind == "reference"
                        && e.target_id.as_deref().is_some_and(|id| ids.contains(id))
                }
                "callers" => {
                    e.kind == "call" && e.target_id.as_deref().is_some_and(|id| ids.contains(id))
                }
                "callees" => {
                    e.kind == "call" && e.source_id.as_deref().is_some_and(|id| ids.contains(id))
                }
                "implementations" => {
                    e.kind == "implementation"
                        && e.target_id.as_deref().is_some_and(|id| ids.contains(id))
                }
                _ => false,
            })
            .cloned()
            .collect();
        Ok(paginate(edges, limit, offset))
    }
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
#[derive(Debug, Serialize)]
pub struct Page<T> {
    pub total: usize,
    pub offset: usize,
    pub limit: usize,
    pub items: Vec<T>,
    pub next_offset: Option<usize>,
}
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
#[derive(Debug, Serialize)]
pub struct SearchHit {
    pub path: String,
    pub content_hash: String,
    pub match_range: SourceRange,
    pub range: SourceRange,
    pub text: String,
    pub symbol: Option<Symbol>,
}
#[derive(Debug, Clone, Serialize)]
pub struct ContextItem {
    pub chunk: Chunk,
    pub symbol: Option<Symbol>,
    pub content_hash: String,
    pub reason: String,
}
#[derive(Debug, Serialize)]
pub struct Omitted {
    pub chunk_id: String,
    pub reason: String,
}
#[derive(Debug, Serialize)]
pub struct ContextResult {
    pub matches: Vec<String>,
    pub budget_tokens: usize,
    pub tokens_used: usize,
    pub budget_basis: String,
    pub items: Vec<ContextItem>,
    pub omitted: Vec<Omitted>,
}

fn collect_selected(
    value: &serde_json::Value,
    paths: &mut BTreeSet<String>,
    ids: &mut BTreeSet<String>,
) {
    match value {
        serde_json::Value::Object(map) => {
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
                collect_selected(value, paths, ids);
            }
        }
        serde_json::Value::Array(values) => {
            for value in values {
                collect_selected(value, paths, ids);
            }
        }
        _ => {}
    }
}
