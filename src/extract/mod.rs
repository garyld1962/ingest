//! Format-specific text extraction for binary document containers (DOCX,
//! PDF), with an optional content-addressed cache.
//!
//! [inferred] Binary formats are turned into Markdown-like text here so the
//! rest of the pipeline only ever sees text; plain-text files bypass this
//! module entirely. Serves FR-1 (document-extraction behaviour this work
//! keeps unchanged) and FR-2.

/// [inferred] Content-addressed cache of extracted text, keyed by the SHA-256
/// of the source bytes so an edited document always misses; `ingest-code`
/// reuses its `hash_bytes` so both binaries hash file content the same way.
/// Serves FR-1 and FR-2.
pub mod cache;
pub mod docx;
pub mod pdf;

use anyhow::Result;
use std::path::Path;

/// True if the file has a format-specific extractor (DOCX, PDF).
/// These are binary container formats — callers that skip binary files
/// must exempt them.
///
/// [inferred] The extension check is case-insensitive so `REPORT.PDF` is
/// treated like `report.pdf`.
pub fn is_extractable(path: &Path) -> bool {
    path.extension()
        .and_then(|e| e.to_str())
        .map(|e| matches!(e.to_lowercase().as_str(), "docx" | "pdf"))
        .unwrap_or(false)
}

/// Detect file format and extract structured text.
/// Returns None if the file is a plain text file (handled by normal read).
///
/// When `cache_root` is supplied, the file content is hashed and a cached
/// extraction is returned on hit. On miss, the extractor runs and the
/// result is written back to the cache (best-effort — cache write failures
/// are swallowed).
///
/// [inferred] The cache is keyed by a hash of the file bytes, not by path
/// or mtime, so a renamed or touched file still hits and an edited file
/// always misses. Only successful extractions are cached, so a transient
/// failure is retried on the next run.
pub fn extract_if_supported(path: &Path, cache_root: Option<&Path>) -> Option<Result<String>> {
    let ext = path.extension()?.to_str()?.to_lowercase();

    let is_supported = matches!(ext.as_str(), "docx" | "pdf");
    if !is_supported {
        return None;
    }

    // If a cache is configured, try it first.
    if let Some(root) = cache_root {
        let bytes = match std::fs::read(path) {
            Ok(b) => b,
            Err(e) => return Some(Err(e.into())),
        };
        let hash = cache::hash_bytes(&bytes);

        if let Some(cached) = cache::read(root, &hash) {
            return Some(Ok(cached));
        }

        let result = match ext.as_str() {
            "docx" => docx::extract(path),
            "pdf" => pdf::extract(path),
            _ => unreachable!(),
        };

        if let Ok(text) = &result {
            // Best-effort: a failed write just means the next call also misses.
            let _ = cache::write(root, &hash, text);
        }

        return Some(result);
    }

    match ext.as_str() {
        "docx" => Some(docx::extract(path)),
        "pdf" => Some(pdf::extract(path)),
        _ => unreachable!(),
    }
}
