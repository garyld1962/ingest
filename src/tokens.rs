//! Token estimation and chunking for the document pipeline.
//!
//! [inferred] Uses a 4-bytes-per-token estimate instead of a real tokenizer
//! so sizing needs no model files and works the same for every provider.
//! Serves FR-1 (document-pipeline behaviour this work keeps unchanged) and
//! FR-2.

use crate::walk::Document;

/// Approximate token count using a simple ~4-char/token heuristic.
///
/// This is a coarse approximation — actual tokens depend on the model's
/// tokenizer (BPE/sentencepiece), and can differ 2× for code-heavy or
/// CJK content. Use this for sizing heuristics (strategy auto-select,
/// pack warnings, progress reporting), not as an enforced hard limit.
pub fn approx_tokens(text: &str) -> usize {
    text.len().div_ceil(4)
}

/// Sum of `approx_tokens` across a corpus.
///
/// [inferred] Counts content only, not paths or headers, so the total
/// slightly underestimates a packed prompt.
pub fn approx_corpus_tokens(corpus: &[Document]) -> usize {
    corpus.iter().map(|doc| approx_tokens(&doc.content)).sum()
}

/// Split text into chunks of at most ~`max_tokens` tokens.
///
/// Prefers markdown heading boundaries (`# …` / `## …` up to six hashes)
/// as chunk breakpoints when present, so an embedded section stays
/// semantically coherent. If no headings are detected, falls back to
/// paragraph-based (blank-line) splitting, then to per-line splitting
/// within oversized paragraphs, then to hard-splitting at character
/// boundaries for any single line that still overflows.
///
/// [inferred] Small adjacent sections are merged greedily up to the budget
/// so retrieval does not return many tiny fragments. Text is split and
/// rejoined with newlines but never rewritten, so citations still quote
/// the source wording.
pub fn chunk_text(text: &str, max_tokens: usize) -> Vec<String> {
    let max_chars = max_tokens * 4;

    if text.len() <= max_chars {
        return vec![text.to_string()];
    }

    let sections = split_on_headings(text);

    // No heading boundaries — use paragraph-based chunking directly.
    if sections.len() <= 1 {
        return chunk_by_paragraphs(text, max_tokens);
    }

    // Greedy pack: merge adjacent sections up to the budget; split a
    // section internally if it exceeds the budget on its own.
    let mut chunks: Vec<String> = Vec::new();
    let mut current = String::new();

    for section in sections {
        if section.len() > max_chars {
            if !current.is_empty() {
                chunks.push(std::mem::take(&mut current));
            }
            chunks.extend(chunk_by_paragraphs(&section, max_tokens));
            continue;
        }

        if !current.is_empty() && current.len() + section.len() > max_chars {
            chunks.push(std::mem::take(&mut current));
        }
        current.push_str(&section);
    }

    if !current.is_empty() {
        chunks.push(current);
    }

    chunks
}

/// Segment `text` at markdown heading boundaries. Each returned section
/// starts with its heading (or with the pre-heading preamble for the
/// first section when the file doesn't start with a heading).
///
/// [inferred] Each line gets a trailing `\n`, so line endings are
/// normalised. A whitespace-only preamble joins the next section instead of
/// forming its own, and trailing whitespace-only lines stay at the end of
/// the last section. Only a text that is whitespace throughout yields none.
fn split_on_headings(text: &str) -> Vec<String> {
    let mut sections: Vec<String> = Vec::new();
    let mut current = String::new();

    for line in text.lines() {
        if is_markdown_heading(line) && !current.trim().is_empty() {
            sections.push(std::mem::take(&mut current));
        }
        current.push_str(line);
        current.push('\n');
    }
    if !current.trim().is_empty() {
        sections.push(current);
    }
    sections
}

/// `line` is a markdown ATX heading: 1..=6 `#` characters followed by whitespace.
///
/// [inferred] Requiring whitespace after the hashes keeps `#hashtag` and
/// `#include` lines from splitting a chunk.
fn is_markdown_heading(line: &str) -> bool {
    let trimmed = line.trim_start();
    if !trimmed.starts_with('#') {
        return false;
    }
    let hashes = trimmed.chars().take_while(|c| *c == '#').count();
    if !(1..=6).contains(&hashes) {
        return false;
    }
    trimmed
        .chars()
        .nth(hashes)
        .is_some_and(|c| c.is_whitespace())
}

/// Paragraph- and line-based chunking (the original `chunk_text` strategy).
/// Used as a fallback when no heading boundaries are available, or within a
/// single oversized section.
///
/// [inferred] Hard splits use `char_indices` so a chunk never ends inside a
/// multi-byte UTF-8 character.
fn chunk_by_paragraphs(text: &str, max_tokens: usize) -> Vec<String> {
    let max_chars = max_tokens * 4;

    if text.len() <= max_chars {
        return vec![text.to_string()];
    }

    let mut chunks = Vec::new();
    let mut current = String::new();

    for paragraph in text.split("\n\n") {
        if current.len() + paragraph.len() + 2 > max_chars {
            if !current.is_empty() {
                chunks.push(current.clone());
                current.clear();
            }
            // Oversized paragraph: fall to per-line handling.
            if paragraph.len() > max_chars {
                for line in paragraph.lines() {
                    if line.len() > max_chars {
                        let mut remaining = line;
                        while !remaining.is_empty() {
                            let split_at = remaining
                                .char_indices()
                                .take_while(|(idx, _)| *idx < max_chars)
                                .last()
                                .map(|(idx, c)| idx + c.len_utf8())
                                .unwrap_or(remaining.len());
                            let (piece, rest) = remaining.split_at(split_at);
                            if current.len() + piece.len() + 1 > max_chars && !current.is_empty() {
                                chunks.push(current.clone());
                                current.clear();
                            }
                            if !current.is_empty() {
                                current.push('\n');
                            }
                            current.push_str(piece);
                            remaining = rest;
                        }
                        continue;
                    }
                    if current.len() + line.len() + 1 > max_chars && !current.is_empty() {
                        chunks.push(current.clone());
                        current.clear();
                    }
                    if !current.is_empty() {
                        current.push('\n');
                    }
                    current.push_str(line);
                }
            } else {
                current.push_str(paragraph);
            }
        } else {
            if !current.is_empty() {
                current.push_str("\n\n");
            }
            current.push_str(paragraph);
        }
    }

    if !current.is_empty() {
        chunks.push(current);
    }

    chunks
}
