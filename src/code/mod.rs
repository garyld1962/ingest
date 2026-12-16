//! C# source navigation, independent of the document and embedding pipelines.
//!
//! This tree is the whole `ingest-code` engine. It shares only hashing and
//! token estimates with the document library, and never routes source bytes
//! through the document walker, the extractors or Markdown cleanup, because
//! those normalize text and would break exact byte ranges. See
//! docs/decisions/ingest-code-typescript-m1/0001-separate-code-index.md.
//!
//! Syntax indexing and lookup need no network, API key, embedding provider or
//! LLM. Compiler-backed analysis runs in an optional out-of-process helper, so
//! a missing or failing helper only lowers semantic coverage. See
//! docs/decisions/ingest-code-typescript-m1/0003-out-of-process-helper-protocol.md.
//!
//! `model`, `semantic` and `store` carry their own module comments; an outer
//! comment here would be merged into theirs and break their intra-doc links.
//!
//! Serves FR-2 and FR-9.

// Makes the strict Clippy run reject any undocumented public item in this
// tree, so FR-2 coverage cannot silently regress. Serves FR-2.
#![warn(missing_docs)]

/// Builds or incrementally updates the Code Index, and reports whether a
/// stored snapshot is still fresh. Serves FR-9.
pub mod index;
pub mod model;
/// Read-only lookup over one committed snapshot: symbols, context, search and
/// relationships. Serves FR-9.
pub mod query;
/// Finds source files and project inputs and hashes their raw bytes. Serves
/// FR-9.
pub mod scan;
pub mod semantic;
pub mod store;
/// Tree-sitter syntax extraction of symbols, chunks, imports and call
/// candidates. Serves FR-9.
pub mod syntax;
pub mod syntax_py;
pub mod syntax_rs;
/// Tree-sitter syntax extraction of TypeScript and TSX Symbols. Serves FR-4.
pub mod syntax_ts;
