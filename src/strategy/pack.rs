//! Pack strategy: put the whole corpus in one prompt.
//!
//! [inferred] Chosen when the corpus fits the context budget, because the
//! model then sees every file and retrieval cannot miss evidence. Serves
//! FR-1 (document-pipeline behaviour this work keeps unchanged) and FR-2.

use anyhow::Result;

use crate::config::Config;
use crate::provenance::{Answer, Citation, Confidence, CoverageSummary, IngestResult};
use crate::tokens;
use crate::walk::Document;

/// Pack all files into a single context and send to LLM with questions.
///
/// [inferred] One prompt for all questions keeps the call count at one and
/// lets the model cross-reference files, at the cost of needing the whole
/// corpus to fit the context window. Fails when no questions are given,
/// pointing to `ingest pack` for raw output instead.
pub async fn execute(
    corpus: &[Document],
    questions: &[String],
    cfg: &Config,
) -> Result<IngestResult> {
    let packed = pack_corpus(corpus);
    let total_tokens = tokens::approx_tokens(&packed);

    if questions.is_empty() {
        anyhow::bail!("Pack strategy requires questions. Use 'ingest pack' for raw corpus output.");
    }

    let (_, llm) = crate::llm::create_providers(cfg)?;

    let questions_block = questions
        .iter()
        .enumerate()
        .map(|(i, q)| format!("{}. {}", i + 1, q))
        .collect::<Vec<_>>()
        .join("\n");

    let prompt = format!(
        r#"You are an expert analyst. You have been given a corpus of documents and a set of questions.
Answer EVERY question using ONLY information found in the documents below.

For each answer:
- Quote the specific source file(s) that support your answer
- If the documents contain conflicting information, note the conflict
- If no information is available for a question, explicitly state "GAP: No information found"
- Do NOT infer or speculate beyond what the documents state

DOCUMENTS:
{packed}

QUESTIONS:
{questions_block}

Answer each question in this exact format:

## Q1: [question text]
**Answer:** [your answer]
**Confidence:** [HIGH|SUPPORTED|CONFLICTED|INFERRED|GAP]
**Sources:** [file1.md, file2.md]
**Excerpt:** [brief relevant quote from source]

Proceed with all {count} questions:"#,
        packed = packed,
        questions_block = questions_block,
        count = questions.len(),
    );

    eprintln!(
        "Sending pack query to LLM (~{} tokens)...",
        tokens::approx_tokens(&prompt)
    );
    let response = llm.generate(&prompt).await?;

    let answers = parse_llm_answers(&response, questions);

    let coverage_summary = CoverageSummary::from_answers(&answers);

    Ok(IngestResult {
        strategy_used: "pack".to_string(),
        total_files: corpus.len(),
        total_tokens,
        answers,
        coverage_summary,
    })
}

/// Pack corpus into a single string with file headers.
///
/// [inferred] Box-drawing delimiters are unlikely to appear in document
/// text, so the model can tell where one file ends and cite it by its
/// relative path.
pub fn pack_corpus(corpus: &[Document]) -> String {
    let mut output = String::new();

    for doc in corpus {
        output.push_str(&format!("\n│── file: {} ──│\n", doc.relative_path));
        output.push_str(&doc.content);
        output.push_str("\n│── end ──│\n");
    }

    output
}

/// Parse the LLM response into structured answers.
///
/// [inferred] Matches sections by their `## Q<n>:` number rather than
/// position, so a skipped or reordered answer does not shift the rest.
/// Every question gets an answer: a missing section becomes a GAP with no
/// citations, and a parse miss is warned about instead of failing the run.
fn parse_llm_answers(response: &str, questions: &[String]) -> Vec<Answer> {
    let mut answers = Vec::new();

    // Split response by ## Q markers
    let sections: Vec<&str> = response.split("## Q").collect();

    for (i, question) in questions.iter().enumerate() {
        let section = sections
            .iter()
            .find(|s| s.starts_with(&format!("{}:", i + 1)))
            .copied()
            .unwrap_or("");

        let answer_text = extract_field(section, "Answer:");
        let confidence_text = extract_field(section, "Confidence:");
        let sources_text = extract_field(section, "Sources:");
        let excerpt_text = extract_field(section, "Excerpt:");

        // Warn when structured parsing fails for this question
        if answer_text.is_empty() && !section.is_empty() {
            eprintln!(
                "WARNING: Failed to parse structured answer for Q{}. LLM may have deviated from format.",
                i + 1
            );
        }

        let confidence = match confidence_text.to_uppercase().as_str() {
            "HIGH" => Confidence::High,
            "SUPPORTED" => Confidence::Supported,
            "CONFLICTED" => Confidence::Conflicted,
            "INFERRED" => Confidence::Inferred,
            s if s.is_empty() && !section.is_empty() => {
                eprintln!(
                    "WARNING: No confidence level parsed for Q{}, defaulting to GAP.",
                    i + 1
                );
                Confidence::Gap
            }
            _ => Confidence::Gap,
        };

        let citations: Vec<Citation> = sources_text
            .split(',')
            .map(|s| s.trim().trim_matches('[').trim_matches(']').trim())
            .filter(|s| !s.is_empty())
            .map(|source| Citation::new(source, &excerpt_text))
            .collect();

        answers.push(Answer {
            question: question.clone(),
            answer: if answer_text.is_empty() {
                "No answer extracted".to_string()
            } else {
                answer_text
            },
            confidence,
            citations,
            verification_note: None,
        });
    }

    answers
}

/// Value after the first line starting with `field`, or empty.
///
/// [inferred] Bold markers are stripped before matching because models
/// often write `**Answer:**` even when asked for the plain label.
fn extract_field(section: &str, field: &str) -> String {
    for line in section.lines() {
        let trimmed = crate::markdown::strip_field_markers(line);
        if let Some(rest) = trimmed.strip_prefix(field) {
            return crate::markdown::strip_field_markers(rest);
        }
    }
    String::new()
}
