//! Question answering over an embedded database.
//!
//! [inferred] Shared by the RAG strategy and `ingest query`, so both
//! retrieve and cite the same way. Retrieval can also run alone for agents
//! that do their own synthesis. Serves FR-1 (document-pipeline behaviour
//! this work keeps unchanged) and FR-2.

use crate::llm::{EmbeddingProvider, LlmProvider};
use crate::provenance::{Answer, Citation, Confidence};
use crate::store::{Database, SimilarDoc};
use crate::tokens;
use anyhow::Result;

/// Token budget for the retrieved chunks placed in one answer prompt.
///
/// [inferred] Small enough for modest local models, leaving room for the
/// question and the answer.
const MAX_RETRIEVAL_CONTEXT_TOKENS: usize = 6000;

/// Run retrieval for a batch of questions without invoking any LLM.
/// Returns one list of `SimilarDoc` per question, ordered by descending
/// similarity and truncated to `top_k`.
///
/// Intended for agent-driven workflows where the caller handles synthesis
/// on their own side.
///
/// [inferred] All questions are embedded in one batch call; an embedding
/// or lookup error fails the whole call, since there is no answer to fall
/// back to.
pub async fn retrieve_only(
    db: &Database,
    embedder: &dyn EmbeddingProvider,
    questions: &[String],
    top_k: usize,
) -> Result<Vec<Vec<SimilarDoc>>> {
    if questions.is_empty() {
        return Ok(Vec::new());
    }

    let embeddings = embedder.embed(questions).await?;

    let mut out = Vec::with_capacity(questions.len());
    for q_embedding in &embeddings {
        out.push(db.find_similar(q_embedding, top_k)?);
    }
    Ok(out)
}

/// Answer questions against an existing embedded database.
/// All questions are embedded in a single batched call up front;
/// per-question synthesis failures are isolated.
///
/// [inferred] A failure becomes a GAP answer carrying the error in
/// `verification_note`, so one bad question never hides the others and
/// the result always has one answer per question.
pub async fn answer_questions(
    db: &Database,
    embedder: &dyn EmbeddingProvider,
    llm: &dyn LlmProvider,
    questions: &[String],
    top_k: usize,
) -> Result<Vec<Answer>> {
    if questions.is_empty() {
        return Ok(Vec::new());
    }

    let mut answers = Vec::with_capacity(questions.len());

    // Batch-embed all questions in one call.
    let q_embeddings = match embedder.embed(questions).await {
        Ok(es) => es,
        Err(e) => {
            eprintln!("WARNING: batched question embedding failed: {e}");
            for q in questions {
                answers.push(Answer {
                    question: q.clone(),
                    answer: format!("Failed to embed question: {e}"),
                    confidence: Confidence::Gap,
                    citations: vec![],
                    verification_note: Some(format!("error: {e}")),
                });
            }
            return Ok(answers);
        }
    };

    for (i, (question, q_embedding)) in questions.iter().zip(q_embeddings.iter()).enumerate() {
        eprintln!("Answering question {}/{}...", i + 1, questions.len());
        match answer_one_question(db, llm, question, q_embedding, top_k).await {
            Ok(a) => answers.push(a),
            Err(e) => {
                eprintln!("  WARNING: question {} failed: {e}", i + 1);
                answers.push(Answer {
                    question: question.clone(),
                    answer: format!("Failed to answer: {e}"),
                    confidence: Confidence::Gap,
                    citations: vec![],
                    verification_note: Some(format!("error: {e}")),
                });
            }
        }
    }

    Ok(answers)
}

/// Retrieve chunks for one question, build a prompt within
/// [`MAX_RETRIEVAL_CONTEXT_TOKENS`] and parse the model's answer.
///
/// [inferred] Chunks are added in similarity order until the next one
/// would exceed the budget, so the best evidence comes first. If the top
/// chunk alone exceeds the budget, the prompt carries no context. The
/// quoted evidence, or the answer when there is none, is what citations
/// hash. If no `ANSWER:` line parses, the raw response is kept as the
/// answer so nothing the model said is lost.
async fn answer_one_question(
    db: &Database,
    llm: &dyn LlmProvider,
    question: &str,
    q_embedding: &[f32],
    top_k: usize,
) -> Result<Answer> {
    let similar = db.find_similar(q_embedding, top_k)?;

    if similar.is_empty() {
        return Ok(Answer {
            question: question.to_string(),
            answer: "No relevant documents found.".to_string(),
            confidence: Confidence::Gap,
            citations: vec![],
            verification_note: None,
        });
    }

    // Build context with token budget enforcement
    let mut context_parts = Vec::new();
    let mut budget_used = 0usize;
    let mut chunks_included = 0;

    for doc in &similar {
        let chunk_tokens = tokens::approx_tokens(&doc.content);
        if budget_used + chunk_tokens > MAX_RETRIEVAL_CONTEXT_TOKENS {
            break;
        }
        context_parts.push(format!(
            "│── file: {} [chunk {}] (similarity: {:.3}) ──│\n{}\n│── end ──│",
            doc.source_file, doc.chunk_index, doc.similarity, doc.content
        ));
        budget_used += chunk_tokens;
        chunks_included += 1;
    }

    eprintln!(
        "  Retrieved {} chunks (~{} tokens) from {} candidates",
        chunks_included,
        budget_used,
        similar.len()
    );

    let context = context_parts.join("\n\n");

    let prompt = format!(
        r#"Answer the following question using ONLY the provided context documents.
Quote specific sources. If the context doesn't contain enough information, say "GAP".

CONTEXT:
{context}

QUESTION: {question}

Respond in this format:
ANSWER: [your answer]
CONFIDENCE: [HIGH|SUPPORTED|CONFLICTED|INFERRED|GAP]
SOURCES: [source files]
EVIDENCE: [brief direct quote from the source documents that supports your answer]"#,
        context = context,
        question = question,
    );

    let response = llm.generate(&prompt).await?;

    let answer_text = extract_line_value(&response, "ANSWER:");
    let confidence_text = extract_line_value(&response, "CONFIDENCE:");
    let sources_text = extract_line_value(&response, "SOURCES:");
    let evidence_text = extract_line_value(&response, "EVIDENCE:");

    let confidence = match confidence_text.to_uppercase().as_str() {
        "HIGH" => Confidence::High,
        "SUPPORTED" => Confidence::Supported,
        "CONFLICTED" => Confidence::Conflicted,
        "INFERRED" => Confidence::Inferred,
        _ => Confidence::Gap,
    };

    let excerpt_for_hash = if evidence_text.is_empty() {
        &answer_text
    } else {
        &evidence_text
    };

    let citations = sources_text
        .split(',')
        .map(|s| s.trim().trim_matches('[').trim_matches(']').trim())
        .filter(|s| !s.is_empty())
        .map(|source| Citation::new(source, excerpt_for_hash))
        .collect();

    Ok(Answer {
        question: question.to_string(),
        answer: if answer_text.is_empty() {
            response
        } else {
            answer_text
        },
        confidence,
        citations,
        verification_note: None,
    })
}

/// Value after the first line starting with `prefix`, or empty.
///
/// [inferred] Strips bold markers first, as models often bold the labels.
fn extract_line_value(text: &str, prefix: &str) -> String {
    for line in text.lines() {
        let trimmed = crate::markdown::strip_field_markers(line);
        if let Some(rest) = trimmed.strip_prefix(prefix) {
            return crate::markdown::strip_field_markers(rest);
        }
    }
    String::new()
}
