//! Markdown stripping for text sent to models and embedders.
//!
//! [inferred] Formatting tokens cost context and can skew embeddings, so
//! the pipeline removes them while keeping the words. This applies only to
//! document-pipeline text; `ingest-code` source never passes through here.
//! Serves FR-1 (document-pipeline behaviour this work keeps unchanged) and
//! FR-2.

/// Strip markdown formatting for cleaner LLM/embedding input.
/// Removes syntax tokens while preserving semantic content.
///
/// [inferred] The block-level pass runs first and the inline pass result is
/// returned directly, with no intermediate binding. Serves FR-1.
pub fn strip_markdown(text: &str) -> String {
    let mut result = String::with_capacity(text.len());

    for line in text.lines() {
        let stripped = line
            // Headers: ## Title -> Title
            .trim_start_matches('#')
            // Blockquotes: > text -> text
            .trim_start_matches('>')
            .trim_start();

        // Skip horizontal rules
        if stripped
            .chars()
            .all(|c| c == '-' || c == '*' || c == '_' || c == ' ')
            && stripped.len() >= 3
        {
            let count = stripped
                .chars()
                .filter(|c| *c == '-' || *c == '*' || *c == '_')
                .count();
            if count >= 3 {
                continue;
            }
        }

        result.push_str(stripped);
        result.push('\n');
    }

    // Inline formatting passes
    strip_inline_markers(&result)
}

/// Strip inline markdown: bold, italic, code, links, images.
///
/// [inferred] A single character scan instead of regexes, so no regex
/// dependency is needed and each marker is handled in one pass. Link and
/// image URLs are dropped and only their text is kept, because URLs add
/// tokens but little meaning for embeddings. An unclosed `[` keeps the rest
/// of the text as written rather than failing.
fn strip_inline_markers(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    let chars: Vec<char> = text.chars().collect();
    let len = chars.len();
    let mut i = 0;

    while i < len {
        // Bold/italic: ** or __ or * or _
        if i + 1 < len
            && ((chars[i] == '*' && chars[i + 1] == '*')
                || (chars[i] == '_' && chars[i + 1] == '_'))
        {
            i += 2; // skip opening **
            continue;
        }
        if (chars[i] == '*' || chars[i] == '_') && i + 1 < len && chars[i + 1] != ' ' {
            // single * or _ used for emphasis — skip
            i += 1;
            continue;
        }

        // Inline code: `code` -> code
        if chars[i] == '`' {
            i += 1;
            continue;
        }

        // Images: ![alt](url) -> alt
        if chars[i] == '!' && i + 1 < len && chars[i + 1] == '[' {
            i += 2; // skip ![
                    // emit alt text
            while i < len && chars[i] != ']' {
                out.push(chars[i]);
                i += 1;
            }
            // skip ](url)
            if i < len {
                i += 1;
            } // ]
            if i < len && chars[i] == '(' {
                i += 1;
                while i < len && chars[i] != ')' {
                    i += 1;
                }
                if i < len {
                    i += 1;
                } // )
            }
            continue;
        }

        // Links: [text](url) -> text
        if chars[i] == '[' {
            i += 1;
            // emit link text
            while i < len && chars[i] != ']' {
                out.push(chars[i]);
                i += 1;
            }
            // skip ](url)
            if i < len {
                i += 1;
            } // ]
            if i < len && chars[i] == '(' {
                i += 1;
                while i < len && chars[i] != ')' {
                    i += 1;
                }
                if i < len {
                    i += 1;
                } // )
            }
            continue;
        }

        out.push(chars[i]);
        i += 1;
    }

    out
}

/// Strip markdown from LLM field extraction (handles ** wrapping from model output).
///
/// [inferred] Only outer `*` and `_` are removed, so a field such as
/// `**HIGH**` parses as `HIGH` while markers inside the value stay.
pub fn strip_field_markers(text: &str) -> String {
    text.trim()
        .trim_start_matches('*')
        .trim_end_matches('*')
        .trim_start_matches('_')
        .trim_end_matches('_')
        .trim()
        .to_string()
}

/// Unit tests for the strip functions.
///
/// [inferred] Kept in this file so the cases sit beside the functions they
/// pin. Serves FR-1 and FR-2.
#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    /// ATX heading markers are removed and the title is kept.
    fn test_strip_headers() {
        assert_eq!(strip_markdown("## Hello World").trim(), "Hello World");
        assert_eq!(strip_markdown("### Sub heading").trim(), "Sub heading");
    }

    #[test]
    /// Both `**` and `__` bold markers are removed.
    fn test_strip_bold_italic() {
        assert_eq!(
            strip_markdown("This is **bold** text").trim(),
            "This is bold text"
        );
        assert_eq!(
            strip_markdown("This is __bold__ text").trim(),
            "This is bold text"
        );
    }

    #[test]
    /// A link keeps its text and drops its URL.
    fn test_strip_links() {
        assert_eq!(
            strip_markdown("See [the docs](https://example.com) here").trim(),
            "See the docs here"
        );
    }

    #[test]
    /// Backticks are removed and the code text is kept.
    fn test_strip_inline_code() {
        assert_eq!(
            strip_markdown("Use `cargo build` here").trim(),
            "Use cargo build here"
        );
    }

    #[test]
    /// A `---` rule line is dropped while the lines around it stay.
    fn test_strip_horizontal_rule() {
        let input = "Above\n---\nBelow";
        let result = strip_markdown(input);
        assert!(!result.contains("---"));
        assert!(result.contains("Above"));
        assert!(result.contains("Below"));
    }

    #[test]
    /// Outer bold markers and spaces are removed from a model field.
    fn test_strip_field_markers() {
        assert_eq!(strip_field_markers("** some answer **"), "some answer");
        assert_eq!(strip_field_markers("**HIGH**"), "HIGH");
    }
}
