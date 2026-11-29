//! Versioned source-navigation records. Source is never normalized for storage.
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

pub const SCHEMA_VERSION: u32 = 1;
pub const PARSER_VERSION: &str = "ingest-code-csharp-v1/tree-sitter-0.25.10/c-sharp-0.23.5";
pub const PROTOCOL_VERSION: u32 = 1;

/// End offsets are exclusive. Lines are one-based; columns count UTF-8 bytes.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct SourceRange {
    pub start_byte: usize,
    pub end_byte: usize,
    pub start_line: usize,
    pub end_line: usize,
    pub start_column: usize,
    pub end_column: usize,
}
impl SourceRange {
    pub fn new(source: &str, start: usize, end: usize) -> Self {
        fn point(s: &str, offset: usize) -> (usize, usize) {
            let prefix = &s[..offset];
            (
                prefix.bytes().filter(|b| *b == b'\n').count() + 1,
                prefix.rfind('\n').map_or(offset, |p| offset - p - 1),
            )
        }
        let (start_line, start_column) = point(source, start);
        let (end_line, end_column) = point(source, end);
        Self {
            start_byte: start,
            end_byte: end,
            start_line,
            end_line,
            start_column,
            end_column,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EnclosingContext {
    pub kind: String,
    pub qualified_name: String,
    pub signature: String,
    pub range: SourceRange,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Symbol {
    pub id: String,
    pub logical_id: String,
    pub name: String,
    pub qualified_name: String,
    pub kind: String,
    pub signature: String,
    pub documentation: String,
    pub path: String,
    pub language: String,
    pub partial: bool,
    pub source_range: SourceRange,
    pub declaration_range: SourceRange,
    pub enclosing: Vec<EnclosingContext>,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Chunk {
    pub id: String,
    pub symbol_id: Option<String>,
    pub path: String,
    pub range: SourceRange,
    pub text: String,
    /// symbol, type_header, syntax_split, text_split, or syntax_error_fallback.
    pub strategy: String,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Diagnostic {
    pub path: Option<String>,
    pub range: Option<SourceRange>,
    pub severity: String,
    pub message: String,
    pub origin: String,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Relationship {
    pub kind: String,
    pub source_id: Option<String>,
    pub target_id: Option<String>,
    pub target_name: String,
    pub path: String,
    pub range: SourceRange,
    pub resolved: bool,
    pub reason: Option<String>,
    pub project: Option<String>,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ParsedFile {
    pub path: String,
    pub content_hash: String,
    pub source: String,
    pub symbols: Vec<Symbol>,
    pub chunks: Vec<Chunk>,
    pub imports: Vec<Chunk>,
    pub relationships: Vec<Relationship>,
    pub diagnostics: Vec<Diagnostic>,
}
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct IndexSettings {
    pub max_chunk_bytes: usize,
    pub include_generated: bool,
    pub semantic: bool,
    pub helper: Option<String>,
    pub project: Option<String>,
    pub configuration: String,
    pub target_framework: Option<String>,
    pub semantic_timeout_seconds: u64,
}
impl Default for IndexSettings {
    fn default() -> Self {
        Self {
            max_chunk_bytes: 8192,
            include_generated: false,
            semantic: false,
            helper: None,
            project: None,
            configuration: "Debug".into(),
            target_framework: None,
            semantic_timeout_seconds: 120,
        }
    }
}
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct SemanticAnalysis {
    pub protocol_version: u32,
    /// disabled, unavailable, incomplete, or complete (for loaded configuration).
    pub status: String,
    pub helper_version: Option<String>,
    pub projects: Vec<ProjectAnalysis>,
    pub declarations: Vec<SemanticDeclaration>,
    pub relationships: Vec<Relationship>,
    /// Call-shaped syntax that Roslyn identified as a compile-time expression.
    #[serde(default)]
    pub non_call_ranges: Vec<NonCallRange>,
    pub diagnostics: Vec<Diagnostic>,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct NonCallRange {
    pub path: String,
    pub range: SourceRange,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ProjectAnalysis {
    pub path: String,
    pub name: String,
    pub target_framework: Option<String>,
    pub configuration: String,
    pub conditional_symbols: Vec<String>,
    pub complete: bool,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SemanticDeclaration {
    pub symbol_id: String,
    pub semantic_id: String,
    pub project: String,
    pub signature: String,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct IndexState {
    pub schema_version: u32,
    pub parser_version: String,
    pub root: String,
    pub indexed_commit: Option<String>,
    pub indexed_at: u64,
    pub content_hash: String,
    pub input_hashes: BTreeMap<String, String>,
    pub settings: IndexSettings,
    pub helper_hash: Option<String>,
    pub semantics: SemanticAnalysis,
}
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct UpdateStats {
    pub parsed: usize,
    pub reused: usize,
    pub deleted: usize,
    pub invalidated: bool,
    pub semantic_refreshed: bool,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Freshness {
    pub stale: bool,
    pub changed_inputs: Vec<String>,
    pub reasons: Vec<String>,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Capabilities {
    pub syntax: bool,
    pub exact_lookup: bool,
    pub lexical_search: bool,
    pub semantic_status: String,
    pub resolved_references: bool,
    pub call_graph: bool,
    pub implementations: bool,
    pub coverage_notes: Vec<String>,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Provenance {
    pub repository: String,
    pub indexed_commit: Option<String>,
    pub indexed_at: u64,
    pub indexed_content_hash: String,
    pub parser_version: String,
    pub schema_version: u32,
    pub file_hashes: BTreeMap<String, String>,
}
