//! Versioned source-navigation records. Source is never normalized for storage.
//!
//! These are the records the Code Index stores and the query layer returns.
//! Every range is a [`SourceRange`] over the raw UTF-8 bytes of a source file,
//! and every chunk's `text` equals `source[start_byte..end_byte]` verbatim, so
//! callers can map any result straight back to the file. That is why source
//! never passes through the document pipeline's Markdown cleanup. See
//! docs/decisions/ingest-code-typescript-m1/0001-separate-code-index.md.
//!
//! The records carry three version stamps ([`SCHEMA_VERSION`],
//! [`PARSER_VERSION`], [`HELPER_PROTOCOL_VERSION`]). A stored index whose
//! schema or parser stamp differs from the running binary is rebuilt rather
//! than misread, and a helper whose protocol version differs is rejected. The
//! Response Envelope printed by the CLI has its own
//! [`RESPONSE_ENVELOPE_VERSION`]. Freshness
//! of each file is tracked by content hash, never by modification time. See
//! docs/decisions/ingest-code-typescript-m1/0002-content-hash-freshness.md.
//!
//! Serves FR-2, FR-3, FR-9 and FR-10.
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

/// Version of the stored record layout. A stored index with a different
/// value is rebuilt from scratch on the next index run and reported as stale
/// until then. Version 2 marks the first index that can hold TypeScript
/// Source Files beside C# ones, so an index written before Languages existed
/// is rebuilt rather than read as complete. Serves FR-3.
pub const SCHEMA_VERSION: u32 = 2;
/// Names all extractors and the exact Tree-sitter and grammar versions in
/// one composite string.
///
/// One value covers all Languages rather than one per Language, so a change
/// to any extractor or grammar rebuilds the whole index; the plan keys reuse
/// on path and content hash only, and the grammar picked for a path is not
/// part of that key. Any grammar change can move ranges or symbols, so a
/// different value forces a full rebuild and marks the stored index stale.
/// Serves FR-3.
pub const PARSER_VERSION: &str =
    "ingest-code-csharp-v1+ingest-code-typescript-v1/tree-sitter-0.25.10/c-sharp-0.23.5/typescript-0.23.2+ingest-code-python-v1/python-0.25.0";
/// Version of the Helper Protocol between `ingest-code` and a semantic
/// helper. A response with another version is treated as an invalid helper,
/// so semantic analysis becomes `unavailable` while syntax lookup keeps
/// working. It is used only in helper requests and when validating helper
/// responses, never printed as the envelope version. See
/// docs/decisions/ingest-code-typescript-m1/0003-out-of-process-helper-protocol.md.
/// Serves FR-9 and FR-10.
pub const HELPER_PROTOCOL_VERSION: u32 = 1;
/// Version of the Response Envelope, printed as `protocol_version` in every
/// CLI response, errors included.
///
/// Kept apart from [`HELPER_PROTOCOL_VERSION`] so the envelope can change
/// shape without a helper change, and the reverse. Version 2 is the
/// per-Language shape: `capabilities.languages`, a `language` field on every
/// shared list entry, and a `status` analysis block per Language. Serves FR-10.
pub const RESPONSE_ENVELOPE_VERSION: u32 = 2;

/// The programming language of a Source File.
///
/// It is decided by file name alone, so the scanner, the index update and
/// the query layer agree on it without reading the file. TSX is not a separate
/// Language: `.tsx` files are `typescript`, and the extractor chooses the TSX
/// grammar from the path without storing that choice anywhere. Serialized as
/// the lowercase strings `csharp`, `typescript` and `python`, which is how a Language is
/// stored and printed everywhere. Serves FR-3.
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, PartialOrd, Ord, Hash)]
#[serde(rename_all = "lowercase")]
pub enum Language {
    /// C# Source Files: `.cs`.
    Csharp,
    /// TypeScript Source Files: `.ts`, `.tsx`, `.mts` and `.cts`.
    Typescript,
    /// Both `.py` and `.pyi` use the Python grammar. `setup.py` only affects freshness.
    Python,
}

/// The scanner and path classifier must agree on `setup.py` to avoid decoding it as source.
pub(super) fn is_python_config(name: &str) -> bool {
    matches!(
        name,
        "pyproject.toml" | "setup.cfg" | "setup.py" | "pyrightconfig.json"
    )
}

impl Language {
    /// Returns the Language of a Source File at `path`, or `None` when the
    /// file name does not identify a Source File.
    ///
    /// `.cs` matches in any letter case, as the scanner always matched it.
    /// Python and TypeScript extensions match exactly. `.js` and `.jsx` are not
    /// Source Files, so JavaScript is never indexed. Serves FR-3.
    pub fn from_path(path: &str) -> Option<Self> {
        let file = std::path::Path::new(path);
        if is_python_config(file.file_name()?.to_str()?) {
            return None;
        }
        match file.extension()?.to_str()? {
            ext if ext.eq_ignore_ascii_case("cs") => Some(Self::Csharp),
            "ts" | "tsx" | "mts" | "cts" => Some(Self::Typescript),
            "py" | "pyi" => Some(Self::Python),
            _ => None,
        }
    }
    /// Returns the lowercase name the Language is stored and printed under,
    /// for messages built outside serde. Serves FR-3.
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Csharp => "csharp",
            Self::Typescript => "typescript",
            Self::Python => "python",
        }
    }
}

/// End offsets are exclusive. Lines are one-based; columns count UTF-8 bytes.
///
/// A span of a source file that both machines and editors can use: byte
/// offsets slice the source exactly, and line and column locate it for a
/// person. Columns are bytes from the start of the line, not characters, so a
/// multi-byte character advances the column by its byte length, and in a CRLF
/// file the `\r` belongs to the line it ends. Serves FR-2 and FR-9.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct SourceRange {
    /// Byte offset of the first byte in the span.
    pub start_byte: usize,
    /// Byte offset one past the last byte in the span.
    pub end_byte: usize,
    /// One-based line of `start_byte`.
    pub start_line: usize,
    /// One-based line of `end_byte`.
    pub end_line: usize,
    /// Zero-based byte column of `start_byte` within its line.
    pub start_column: usize,
    /// Zero-based byte column of `end_byte` within its line.
    pub end_column: usize,
}
impl SourceRange {
    /// Builds the range for `source[start..end]`, computing lines and columns
    /// from the bytes before each offset.
    ///
    /// Panics if either offset is past the end of `source` or not on a UTF-8
    /// character boundary; callers pass offsets from the parser, which always
    /// fall on boundaries. Each call rescans the prefix, which is linear in
    /// the offset and is acceptable for per-symbol use.
    pub fn new(source: &str, start: usize, end: usize) -> Self {
        /// Returns the one-based line and zero-based byte column of `offset`.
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

/// One declaration that contains a symbol, such as its namespace or type.
///
/// Serves FR-2.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EnclosingContext {
    /// Declaration kind, for example `namespace` or `class`.
    pub kind: String,
    /// Fully qualified name of the enclosing declaration.
    pub qualified_name: String,
    /// Declaration text up to its body.
    pub signature: String,
    /// Range of the whole enclosing declaration.
    pub range: SourceRange,
}
/// A declaration found by syntax extraction.
///
/// Two identities are kept. `logical_id` hashes the kind, name and signature
/// key, so the parts of a partial type share one logical identity. `id` adds
/// the path and an occurrence count, so every location stays distinct. Both
/// come from syntax alone and are provisional until semantic analysis maps
/// them to compiler symbols. Serves FR-2 and FR-9.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Symbol {
    /// Unique id of this declaration location.
    pub id: String,
    /// Id shared by every location of the same logical declaration.
    pub logical_id: String,
    /// Simple name.
    pub name: String,
    /// Name including enclosing namespaces and types.
    pub qualified_name: String,
    /// Declaration kind, for example `class`, `method` or `property`.
    pub kind: String,
    /// Declaration text up to its body.
    pub signature: String,
    /// Leading documentation comment, exactly as written; empty when absent.
    pub documentation: String,
    /// Repository-relative path of the file.
    pub path: String,
    /// Language of the file, for example `csharp`.
    pub language: String,
    /// True when the declaration is one part of a partial type or member.
    pub partial: bool,
    /// Range of the declaration together with its leading documentation
    /// comment: it starts where `documentation` starts and ends at the end of
    /// the body. Equal to `declaration_range` when there is no documentation
    /// comment.
    pub source_range: SourceRange,
    /// Range of the whole declaration node, from its first attribute or
    /// modifier through the end of its body, without the leading
    /// documentation comment.
    pub declaration_range: SourceRange,
    /// Enclosing declarations, outermost first.
    pub enclosing: Vec<EnclosingContext>,
}
/// An exact slice of a source file returned as context.
///
/// `text` is the file's bytes over `range` with no normalization. Large
/// declarations are split into several chunks under the configured byte
/// budget instead of being truncated. Serves FR-2 and FR-9.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Chunk {
    /// Stable id of the chunk.
    pub id: String,
    /// The symbol this chunk belongs to, or `None` for chunks outside any
    /// symbol, such as imports or fallback text.
    pub symbol_id: Option<String>,
    /// Repository-relative path of the file.
    pub path: String,
    /// Range of the chunk in the file.
    pub range: SourceRange,
    /// Verbatim source text over `range`.
    pub text: String,
    /// How the chunk was cut: `symbol`, `type_header`, `type_context`,
    /// `import`, `file`, `syntax_split`, `text_split` or
    /// `syntax_error_fallback`. A context query may also return
    /// `context_budget_split` for a chunk it shortened to fit the budget.
    pub strategy: String,
}
/// A problem found while parsing or analyzing source.
///
/// Diagnostics are reported rather than raised, so one bad file or a failing
/// helper lowers coverage instead of failing the whole index. Serves FR-9.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Diagnostic {
    /// File the diagnostic is about, or `None` for a run-level problem such as
    /// a missing helper.
    pub path: Option<String>,
    /// Location in the file, when known.
    pub range: Option<SourceRange>,
    /// Severity, for example `warning` or `error`.
    pub severity: String,
    /// Human-readable description.
    pub message: String,
    /// What produced it, for example `tree-sitter` or `roslyn-adapter`.
    pub origin: String,
}
/// An edge between symbols: a call, reference or implementation.
///
/// Syntax extraction records call candidates with `resolved` false and no
/// target id; semantic analysis adds resolved edges.
/// Serves FR-9.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Relationship {
    /// Edge kind: `call`, `reference` or `implementation`.
    pub kind: String,
    /// Symbol the edge starts from, or `None` when it is outside any symbol.
    pub source_id: Option<String>,
    /// Symbol the edge points to, or `None` when it is unresolved or outside
    /// the index.
    pub target_id: Option<String>,
    /// Name of the target. Its form depends on who produced the edge, so do
    /// not compare it across the two forms: a syntax candidate or a site the
    /// compiler could not bind carries the source text at the site (`new`
    /// for a target-typed `new()`), and a resolved semantic edge carries the
    /// compiler's display name of the target, which is usually qualified and
    /// need not appear in the source.
    pub target_name: String,
    /// Repository-relative path of the site.
    pub path: String,
    /// Range of the site.
    pub range: SourceRange,
    /// True when semantic analysis confirmed the target.
    pub resolved: bool,
    /// Why the edge is unresolved or limited, when it is.
    pub reason: Option<String>,
    /// Project that resolved the edge, when semantic analysis did.
    pub project: Option<String>,
}
/// Everything syntax extraction produced for one source file.
///
/// Stored as one row keyed by path and reused on the next index run when
/// `content_hash` still matches the file's bytes. See
/// docs/decisions/ingest-code-typescript-m1/0002-content-hash-freshness.md.
/// Serves FR-2 and FR-9.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ParsedFile {
    /// Repository-relative path.
    pub path: String,
    /// SHA-256 hash of the raw file bytes.
    pub content_hash: String,
    /// The full source, unchanged, so ranges can be sliced from the snapshot.
    pub source: String,
    /// Declarations in the file.
    pub symbols: Vec<Symbol>,
    /// Context chunks for the declarations.
    pub chunks: Vec<Chunk>,
    /// Import or `using` directives, kept as chunks.
    pub imports: Vec<Chunk>,
    /// Syntax call candidates found in the file.
    pub relationships: Vec<Relationship>,
    /// Parse problems in the file.
    pub diagnostics: Vec<Diagnostic>,
}
/// Options that change what the index contains.
///
/// Stored in [`IndexState`]; any change between runs forces a full rebuild,
/// because reused file rows would otherwise reflect the old options. Helper
/// paths and projects are keyed by [`Language`], because each Language has its
/// own helper and project file; `configuration` and `target_framework` are
/// MSBuild options and apply to C# only. The two maps default to empty when
/// read, so the metadata of an index written before they existed still
/// parses, and its older [`SCHEMA_VERSION`] then forces a rebuild instead of
/// an "Invalid index metadata" error. Serves FR-2, FR-3 and FR-9.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct IndexSettings {
    /// Largest chunk in bytes before a declaration is split.
    pub max_chunk_bytes: usize,
    /// Whether generated files are indexed.
    pub include_generated: bool,
    /// Whether to run the semantic helpers.
    pub semantic: bool,
    /// Path of each Language's semantic helper; a Language without an entry
    /// has no helper configured.
    #[serde(default)]
    pub helpers: BTreeMap<Language, String>,
    /// Project the helper of each Language loads: a C# project or solution,
    /// or a TypeScript `tsconfig.json`. A Language without an entry lets its
    /// helper choose.
    #[serde(default)]
    pub projects: BTreeMap<Language, String>,
    /// Build configuration the C# helper analyzes, for example `Debug`.
    pub configuration: String,
    /// Target framework the C# helper analyzes, when one is chosen.
    pub target_framework: Option<String>,
    /// Seconds before a helper is stopped and its analysis reported
    /// `unavailable`.
    pub semantic_timeout_seconds: u64,
}
impl Default for IndexSettings {
    /// Syntax only, 8 KiB chunks, generated files excluded, no helpers,
    /// `Debug` configuration and a 120-second helper timeout.
    fn default() -> Self {
        Self {
            max_chunk_bytes: 8192,
            include_generated: false,
            semantic: false,
            helpers: BTreeMap::new(),
            projects: BTreeMap::new(),
            configuration: "Debug".into(),
            target_framework: None,
            semantic_timeout_seconds: 120,
        }
    }
}
/// The result of one semantic helper run.
///
/// The helper is an out-of-process program speaking the Helper Protocol over
/// stdin and stdout, so a missing, crashing, slow or invalid helper only
/// changes `status` and adds diagnostics; syntax lookup is unaffected. See
/// docs/decisions/ingest-code-typescript-m1/0003-out-of-process-helper-protocol.md.
/// Serves FR-9.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct SemanticAnalysis {
    /// Helper Protocol version of the response.
    pub protocol_version: u32,
    /// disabled, unavailable, incomplete, or complete (for loaded configuration).
    pub status: String,
    /// Version the helper reported, when it ran.
    pub helper_version: Option<String>,
    /// Projects the helper loaded.
    pub projects: Vec<ProjectAnalysis>,
    /// Compiler identities for syntax symbols.
    pub declarations: Vec<SemanticDeclaration>,
    /// Resolved calls, references and implementations.
    pub relationships: Vec<Relationship>,
    /// Call-shaped syntax that Roslyn identified as a compile-time expression.
    #[serde(default)]
    pub non_call_ranges: Vec<NonCallRange>,
    /// Problems the helper or its adapter reported.
    pub diagnostics: Vec<Diagnostic>,
}
/// A call-shaped site that is not a call, such as `nameof(x)`.
///
/// Lets queries drop syntax call candidates the compiler knows are not calls.
/// Serves FR-9.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct NonCallRange {
    /// Repository-relative path of the site.
    pub path: String,
    /// Range of the site.
    pub range: SourceRange,
}
/// One project the helper loaded.
///
/// Serves FR-9.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ProjectAnalysis {
    /// Repository-relative project path.
    pub path: String,
    /// Project name.
    pub name: String,
    /// Target framework analyzed, when known.
    pub target_framework: Option<String>,
    /// Build configuration analyzed.
    pub configuration: String,
    /// Preprocessor symbols defined for this analysis.
    pub conditional_symbols: Vec<String>,
    /// True when the helper reports the project as fully analyzed.
    pub complete: bool,
}
/// Links a syntax symbol to its compiler identity in one project.
///
/// Serves FR-9.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SemanticDeclaration {
    /// [`Symbol::id`] of the syntax declaration.
    pub symbol_id: String,
    /// Compiler identity of the declaration.
    pub semantic_id: String,
    /// Project the identity belongs to.
    pub project: String,
    /// Signature as the compiler displays it.
    pub signature: String,
}
/// The metadata row of the Code Index.
///
/// Describes exactly the file rows committed with it. The version stamps,
/// settings and root decide whether the next run can reuse rows; the input
/// hashes and helper fingerprints decide whether the snapshot is fresh. See
/// docs/decisions/ingest-code-typescript-m1/0002-content-hash-freshness.md.
/// Helper fingerprints and Semantic Analysis are keyed by [`Language`], so one
/// Language's helper can fail or change without touching the other's result.
/// Serves FR-2, FR-3 and FR-9.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct IndexState {
    /// [`SCHEMA_VERSION`] that wrote this index.
    pub schema_version: u32,
    /// [`PARSER_VERSION`] that wrote this index.
    pub parser_version: String,
    /// Canonical repository root at index time.
    pub root: String,
    /// Git `HEAD` at index time, or `None` outside a Git repository.
    pub indexed_commit: Option<String>,
    /// Index time in seconds since the Unix epoch.
    pub indexed_at: u64,
    /// Hash over all `input_hashes`, one value for the whole snapshot.
    pub content_hash: String,
    /// SHA-256 hash of each source file and project input, by path.
    pub input_hashes: BTreeMap<String, String>,
    /// Settings the index was built with.
    pub settings: IndexSettings,
    /// Fingerprint of each configured helper whose files could be read at
    /// index time; a configured helper without an entry was unreadable.
    #[serde(default)]
    pub helper_hashes: BTreeMap<Language, String>,
    /// Semantic Analysis stored with the snapshot, one entry for each
    /// Language that has Source Files in it.
    #[serde(default)]
    pub semantic_analyses: BTreeMap<Language, SemanticAnalysis>,
}
/// Counts from one index run, reported to the caller.
///
/// Serves FR-2.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct UpdateStats {
    /// Files parsed in this run.
    pub parsed: usize,
    /// Files reused because their content hash matched.
    pub reused: usize,
    /// Stored files removed because they no longer exist.
    pub deleted: usize,
    /// True when the stored index was discarded and rebuilt.
    pub invalidated: bool,
    /// True when the helper was run again in this run.
    pub semantic_refreshed: bool,
}
/// Whether a stored snapshot still matches the repository.
///
/// Every query computes it from current bytes, so a response never claims
/// freshness it has not checked. See
/// docs/decisions/ingest-code-typescript-m1/0002-content-hash-freshness.md.
/// Serves FR-9 and FR-10.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Freshness {
    /// True when any reason applies.
    pub stale: bool,
    /// Paths whose hash was added, removed or changed since indexing.
    pub changed_inputs: Vec<String>,
    /// Human-readable reasons the snapshot is stale.
    pub reasons: Vec<String>,
}
/// What the current snapshot can answer, reported with every query.
///
/// Syntax capabilities hold for every Language, so they stay single flags.
/// Semantic capabilities differ by Language, because each Language has its own
/// helper and its own Semantic Analysis, so they sit in `languages`.
/// Serves FR-9 and FR-10.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Capabilities {
    /// Syntax extraction is available. Always true.
    pub syntax: bool,
    /// Lookup by exact name or id is available. Always true.
    pub exact_lookup: bool,
    /// Text search over symbols and chunks is available. Always true.
    pub lexical_search: bool,
    /// Semantic capabilities of each Language that has Source Files in the
    /// snapshot; a Language without Source Files has no entry.
    pub languages: BTreeMap<Language, LanguageCapabilities>,
    /// Limits of the current answers, in plain text.
    pub coverage_notes: Vec<String>,
}
/// The semantic capabilities of one Language in the snapshot.
///
/// The three edge flags are true only when that Language's analysis is
/// `complete` or `incomplete` and found at least one project, the rule the
/// version 1 envelope applied to its single analysis. Serves FR-9 and FR-10.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct LanguageCapabilities {
    /// [`SemanticAnalysis::status`] of this Language: `disabled`,
    /// `unavailable`, `incomplete` or `complete`.
    pub semantic_status: String,
    /// Version the Language's helper reported, when it ran.
    pub helper_version: Option<String>,
    /// Resolved references are available for this Language.
    pub resolved_references: bool,
    /// A resolved call graph is available for this Language.
    pub call_graph: bool,
    /// Implementation edges are available for this Language.
    pub implementations: bool,
}
/// Where a query answer came from.
///
/// Serves FR-9 and FR-10.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Provenance {
    /// Canonical repository root.
    pub repository: String,
    /// Git commit the snapshot was built from, if any.
    pub indexed_commit: Option<String>,
    /// Index time in seconds since the Unix epoch.
    pub indexed_at: u64,
    /// [`IndexState::content_hash`] of the snapshot.
    pub indexed_content_hash: String,
    /// Parser version that built the snapshot.
    pub parser_version: String,
    /// Schema version of the snapshot.
    pub schema_version: u32,
    /// Content hash of each file used in the answer, by path.
    pub file_hashes: BTreeMap<String, String>,
}
