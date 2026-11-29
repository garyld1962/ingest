//! Rendering of an `IngestResult` as a Markdown report or JSON.
//!
//! [inferred] Two formats serve two readers: Markdown for people, with
//! coverage warnings up front, and JSON for tools that consume citations
//! and confidence directly. Serves FR-1 (document-pipeline behaviour this
//! work keeps unchanged) and FR-2.

use anyhow::Result;

use crate::provenance::IngestResult;

/// Render the result as a markdown report.
///
/// [inferred] Fixed table header rows are pushed as string literals, since
/// they take no arguments and `format!` would only allocate. Serves FR-1.
pub fn to_markdown(result: &IngestResult) -> String {
    let mut out = String::new();

    out.push_str("# Ingest Report\n\n");
    out.push_str(&format!("**Strategy:** {}\n", result.strategy_used));
    out.push_str(&format!("**Files processed:** {}\n", result.total_files));
    out.push_str(&format!("**Total tokens:** ~{}\n\n", result.total_tokens));

    // Coverage summary
    let cs = &result.coverage_summary;
    out.push_str("## Coverage Summary\n\n");
    out.push_str("| Metric | Count |\n");
    out.push_str("|--------|-------|\n");
    out.push_str(&format!("| Total questions | {} |\n", cs.total_questions));
    out.push_str(&format!("| HIGH confidence | {} |\n", cs.high));
    out.push_str(&format!("| SUPPORTED | {} |\n", cs.supported));
    out.push_str(&format!("| CONFLICTED | {} |\n", cs.conflicted));
    out.push_str(&format!("| INFERRED | {} |\n", cs.inferred));
    out.push_str(&format!("| GAPS | {} |\n", cs.gaps));
    out.push('\n');

    if cs.gaps > 0 {
        out.push_str(&format!(
            "> **Warning:** {} question(s) had no supporting evidence in the corpus.\n\n",
            cs.gaps
        ));
    }

    if cs.conflicted > 0 {
        out.push_str(&format!(
            "> **Warning:** {} question(s) had conflicting source information.\n\n",
            cs.conflicted
        ));
    }

    // Answers
    out.push_str("## Answers\n\n");

    for (i, answer) in result.answers.iter().enumerate() {
        out.push_str(&format!("### Q{}: {}\n\n", i + 1, answer.question));
        out.push_str(&format!("**Answer:** {}\n\n", answer.answer));
        out.push_str(&format!("**Confidence:** {}\n\n", answer.confidence));

        if !answer.citations.is_empty() {
            out.push_str("**Sources:**\n");
            for cite in &answer.citations {
                out.push_str(&format!(
                    "- `{}` (hash: `{}`)\n",
                    cite.source_file, cite.content_hash
                ));
                if !cite.excerpt.is_empty() {
                    out.push_str(&format!("  > {}\n", cite.excerpt));
                }
            }
            out.push('\n');
        }

        if let Some(note) = &answer.verification_note {
            out.push_str(&format!("**Verification:** {}\n\n", note));
        }

        out.push_str("---\n\n");
    }

    out
}

/// Render the result as JSON.
///
/// [inferred] Pretty-printed so the output is readable and diffable; the
/// schema is the serde form of `IngestResult`.
pub fn to_json(result: &IngestResult) -> Result<String> {
    Ok(serde_json::to_string_pretty(result)?)
}
