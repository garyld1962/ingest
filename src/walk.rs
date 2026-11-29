//! Corpus discovery: walk a file or directory and load each text file.
//!
//! [inferred] Uses the `ignore` crate so `.gitignore` rules and hidden-file
//! skipping match what a developer expects, and skips `.ingest/` so the
//! tool's own state is never ingested. Unreadable or failed files are
//! warned about or skipped rather than aborting the walk. Results are
//! sorted by relative path so runs are deterministic. Serves FR-1
//! (document-pipeline behaviour this work keeps unchanged) and FR-2.

use anyhow::{Context, Result};
use ignore::WalkBuilder;
use std::path::Path;

/// One readable corpus file and its text.
///
/// [inferred] Both paths are kept: the relative path is what citations and
/// the store use, and the absolute path lets callers reopen the file.
/// Serves FR-1 and FR-2.
#[derive(Debug, Clone)]
pub struct Document {
    /// Canonical absolute path of the file.
    pub absolute_path: String,
    /// Path relative to the walked directory, or the file name when a
    /// single file was given.
    pub relative_path: String,
    /// Plain text, or extracted Markdown-like text for DOCX and PDF.
    pub content: String,
}

/// Walk a directory respecting .gitignore, return all text files.
/// No extraction cache — suitable for one-shot operations.
///
/// [inferred] Kept as a separate entry point so one-shot callers do not
/// write `.ingest/` state into the source directory.
pub fn walk_directory(location: &Path) -> Result<Vec<Document>> {
    walk_directory_cached(location, None)
}

/// Same as `walk_directory` but routes DOCX/PDF extraction through an
/// on-disk cache under `cache_root` so repeated walks avoid re-parsing
/// unchanged files. Pass `None` to disable caching.
///
/// [inferred] Directory entries are detected with `is_some_and`, which
/// treats a missing file type as "not a directory". Serves FR-1.
pub fn walk_directory_cached(location: &Path, cache_root: Option<&Path>) -> Result<Vec<Document>> {
    let location = location
        .canonicalize()
        .with_context(|| format!("Cannot resolve path: {}", location.display()))?;

    if location.is_file() {
        let relative = location
            .file_name()
            .map(|n| n.to_string_lossy().to_string())
            .unwrap_or_default();

        let content =
            if let Some(result) = crate::extract::extract_if_supported(&location, cache_root) {
                result.with_context(|| format!("Cannot extract: {}", location.display()))?
            } else {
                std::fs::read_to_string(&location)
                    .with_context(|| format!("Cannot read file: {}", location.display()))?
            };

        if content.trim().is_empty() {
            return Ok(vec![]);
        }

        return Ok(vec![Document {
            absolute_path: location.display().to_string(),
            relative_path: relative,
            content,
        }]);
    }

    let mut docs = Vec::new();

    let walker = WalkBuilder::new(&location)
        .hidden(true) // skip hidden files
        .git_ignore(true) // respect .gitignore
        .git_global(true)
        .filter_entry(|entry| {
            if entry.file_type().is_some_and(|ft| ft.is_dir()) {
                if let Some(name) = entry.path().file_name() {
                    if name == ".ingest" {
                        return false;
                    }
                }
            }
            true
        })
        .build();

    for entry in walker {
        let entry = entry?;
        let path = entry.path();

        if !path.is_file() {
            continue;
        }

        // Try format-specific extractors first (DOCX, PDF)
        if let Some(result) = crate::extract::extract_if_supported(path, cache_root) {
            match result {
                Ok(content) => {
                    if content.trim().is_empty() {
                        continue;
                    }
                    let relative = path
                        .strip_prefix(&location)
                        .unwrap_or(path)
                        .display()
                        .to_string();
                    eprintln!("  Extracted: {} ({})", relative, format_label(path));
                    docs.push(Document {
                        absolute_path: path.display().to_string(),
                        relative_path: relative,
                        content,
                    });
                }
                Err(e) => {
                    eprintln!("WARNING: Failed to extract {}: {}", path.display(), e);
                }
            }
            continue;
        }

        // Skip binary files by checking for null bytes in first 8KB
        if is_binary(path) {
            continue;
        }

        match std::fs::read_to_string(path) {
            Ok(content) => {
                if content.is_empty() {
                    continue;
                }
                let relative = path
                    .strip_prefix(&location)
                    .unwrap_or(path)
                    .display()
                    .to_string();

                docs.push(Document {
                    absolute_path: path.display().to_string(),
                    relative_path: relative,
                    content,
                });
            }
            Err(_) => continue, // skip unreadable files (binary, permissions)
        }
    }

    docs.sort_by(|a, b| a.relative_path.cmp(&b.relative_path));
    Ok(docs)
}

/// Parse a questions file — expects numbered lines or markdown list items.
///
/// [inferred] Lines that are not list items are ignored, so a questions
/// file can carry headings and notes. A line that merely starts with a
/// digit counts as an item, and its leading digits are removed.
pub fn parse_questions(path: &Path) -> Result<Vec<String>> {
    let content = std::fs::read_to_string(path)
        .with_context(|| format!("Cannot read questions file: {}", path.display()))?;

    let questions: Vec<String> = content
        .lines()
        .map(|line| line.trim())
        .filter(|line| !line.is_empty())
        .filter(|line| {
            // Match numbered items (1. or 1)) or markdown list items (- or *)
            line.starts_with(|c: char| c.is_ascii_digit())
                || line.starts_with("- ")
                || line.starts_with("* ")
        })
        .map(|line| {
            // Strip leading number/bullet
            let stripped = line
                .trim_start_matches(|c: char| c.is_ascii_digit())
                .trim_start_matches('.')
                .trim_start_matches(')')
                .trim_start_matches("- ")
                .trim_start_matches("* ")
                .trim();
            stripped.to_string()
        })
        .filter(|q| !q.is_empty())
        .collect();

    Ok(questions)
}

/// Display label for an extracted file's format, used in progress output.
///
/// [inferred] Matches the extension case-sensitively, so `.PDF` shows as
/// `unknown` even though it was extracted; the label is cosmetic.
fn format_label(path: &Path) -> &'static str {
    match path.extension().and_then(|e| e.to_str()) {
        Some("docx") => "DOCX",
        Some("pdf") => "PDF",
        _ => "unknown",
    }
}

/// True when the first 8 KiB contain a NUL byte, or the file is unreadable.
///
/// [inferred] Duplicates the check in `merkle.rs` so the two walkers agree
/// on which files count as text.
fn is_binary(path: &Path) -> bool {
    let Ok(bytes) = std::fs::read(path) else {
        return true;
    };
    let check_len = bytes.len().min(8192);
    bytes[..check_len].contains(&0)
}
