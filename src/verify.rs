use anyhow::Result;

use crate::provenance::{Answer, PartialAnswer};

/// Verify that a merged answer faithfully represents all partial extractions.
/// Returns a verification note.
pub async fn verify_answer(
    llm: &dyn crate::llm::LlmProvider,
    answer: &Answer,
    partials: &[PartialAnswer],
) -> Result<String> {
    let partials_block = partials
        .iter()
        .enumerate()
        .map(|(i, p)| {
            format!(
                "Source {}: ({})\n  \"{}\"",
                i + 1,
                p.citation.source_file,
                p.content
            )
        })
        .collect::<Vec<_>>()
        .join("\n");

    let prompt = format!(
        r#"You are a verification auditor. Your job is to check whether a merged answer faithfully represents ALL source extractions.

QUESTION: {question}

MERGED ANSWER:
{answer}

ORIGINAL SOURCE EXTRACTIONS:
{partials}

Check for these specific failure modes:
1. DROPPED INFO: Is any information from the sources missing in the merged answer?
2. DISTORTION: Has any fact been changed or misrepresented during merging?
3. FABRICATION: Does the merged answer contain claims not found in any source?
4. CONFLICT HIDING: Were any disagreements between sources glossed over?

Respond with:
VERDICT: [FAITHFUL|DROPPED_INFO|DISTORTED|FABRICATED|CONFLICT_HIDDEN]
DETAIL: [specific finding, or "Merged answer faithfully represents all sources"]"#,
        question = answer.question,
        answer = answer.answer,
        partials = partials_block,
    );

    let response = llm.generate(&prompt).await?;

    let verdict = extract_line_value(&response, "VERDICT:");
    let detail = extract_line_value(&response, "DETAIL:");

    if verdict.is_empty() && detail.is_empty() {
        Ok(response) // fallback to raw response
    } else {
        Ok(format!("{}: {}", verdict, detail))
    }
}

fn extract_line_value(text: &str, prefix: &str) -> String {
    for line in text.lines() {
        let trimmed = crate::markdown::strip_field_markers(line);
        if let Some(rest) = trimmed.strip_prefix(prefix) {
            return crate::markdown::strip_field_markers(rest);
        }
    }
    String::new()
}
