//! Retrieval-augmented strategy for corpora too large to fit in one
//! context window.
//!
//! [inferred] Chosen when the corpus exceeds the context budget and the
//! caller has specific questions: only the chunks most similar to each
//! question reach the model. Serves FR-1 (document-pipeline behaviour this
//! work keeps unchanged) and FR-2.

use anyhow::Result;

use crate::config::Config;
use crate::provenance::{CoverageSummary, IngestResult};
use crate::tokens;
use crate::walk::Document;

/// Chunk size for RAG embedding — smaller chunks = more precise retrieval.
///
/// [inferred] The approximate token count of each embedded chunk; 500 is
/// small enough for precise retrieval and large enough to keep a paragraph
/// of context.
const RAG_CHUNK_TOKENS: usize = 500;

/// RAG strategy: chunk corpus, embed chunks, retrieve relevant chunks per question, answer.
///
/// [inferred] Uses an in-memory database so a one-shot run leaves no files
/// behind, and retrieves 20 candidates per question so the answering step
/// can trim to budget. Fails when no questions are given, because retrieval
/// needs a query.
pub async fn execute(
    corpus: &[Document],
    questions: &[String],
    cfg: &Config,
) -> Result<IngestResult> {
    let total_tokens = tokens::approx_corpus_tokens(corpus);
    let (embedder, llm) = crate::llm::create_providers(cfg)?;

    if questions.is_empty() {
        anyhow::bail!("RAG strategy requires questions");
    }

    // Create in-memory database for this run
    let db = crate::store::Database::open(std::path::Path::new(":memory:"))?;
    db.init()?;

    // Embed the corpus with chunking
    eprintln!(
        "Embedding {} documents (chunk size: {} tokens)...",
        corpus.len(),
        RAG_CHUNK_TOKENS
    );
    crate::store::embed_corpus(&db, embedder.as_ref(), corpus, RAG_CHUNK_TOKENS).await?;

    // retrieve more candidates, then trim to budget
    let top_k = 20;

    let answers =
        super::query::answer_questions(&db, embedder.as_ref(), llm.as_ref(), questions, top_k)
            .await?;

    let coverage_summary = CoverageSummary::from_answers(&answers);

    Ok(IngestResult {
        strategy_used: "rag".to_string(),
        total_files: corpus.len(),
        total_tokens,
        answers,
        coverage_summary,
    })
}
