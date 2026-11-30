//! PDF text extraction.
//!
//! Serves FR-1 (document-extraction behaviour this work keeps unchanged) and FR-2.

use anyhow::{Context, Result};
use std::path::Path;

/// Extract text from a PDF file with page boundary markers.
///
/// Uses pdf-extract for text extraction. Inserts page markers
/// as markdown headings so the downstream chunker can split on them.
pub fn extract(path: &Path) -> Result<String> {
    let bytes =
        std::fs::read(path).with_context(|| format!("Cannot read PDF: {}", path.display()))?;

    let text = pdf_extract::extract_text_from_mem(&bytes)
        .with_context(|| format!("Cannot extract text from PDF: {}", path.display()))?;

    // pdf-extract returns all text as one blob with form-feed (\x0C) between pages
    let pages: Vec<&str> = text.split('\x0C').collect();

    if pages.len() <= 1 {
        // Single page or no page breaks detected — return as-is
        return Ok(clean_text(&text));
    }

    let mut output = String::new();

    for (i, page) in pages.iter().enumerate() {
        let cleaned = clean_text(page);
        if cleaned.is_empty() {
            continue;
        }

        // Insert page marker as a heading for structure-aware chunking
        output.push_str(&format!("\n## Page {}\n\n", i + 1));
        output.push_str(&cleaned);
        output.push_str("\n\n");
    }

    Ok(output)
}

/// Clean extracted PDF text: normalize whitespace, remove control chars.
fn clean_text(text: &str) -> String {
    text.lines()
        .map(|line| {
            // Remove control characters except newline/tab
            let cleaned: String = line
                .chars()
                .filter(|c| !c.is_control() || *c == '\t')
                .collect();
            cleaned.trim_end().to_string()
        })
        .collect::<Vec<_>>()
        .join("\n")
        .trim()
        .to_string()
}
