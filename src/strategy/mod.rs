pub mod mapreduce;
pub mod pack;
pub mod query;
pub mod rag;

use anyhow::Result;

use crate::config::Config;
use crate::provenance::IngestResult;
use crate::walk::Document;

#[derive(Debug, Clone)]
pub enum StrategyKind {
    Pack,
    MapReduce,
    Rag,
}

/// Auto-select strategy based on corpus token count
pub fn auto_select(total_tokens: usize, cfg: &Config) -> StrategyKind {
    if total_tokens <= cfg.max_context_tokens {
        StrategyKind::Pack
    } else if total_tokens <= 500_000 {
        StrategyKind::MapReduce
    } else {
        StrategyKind::Rag
    }
}

/// Execute the chosen strategy
pub async fn execute(
    kind: StrategyKind,
    corpus: &[Document],
    questions: &[String],
    cfg: &Config,
    max_chunk_tokens: usize,
) -> Result<IngestResult> {
    match kind {
        StrategyKind::Pack => pack::execute(corpus, questions, cfg).await,
        StrategyKind::MapReduce => {
            mapreduce::execute(corpus, questions, cfg, max_chunk_tokens).await
        }
        StrategyKind::Rag => rag::execute(corpus, questions, cfg).await,
    }
}
