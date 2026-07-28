use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

/// Confidence level for an answer
#[derive(Debug, Clone, Serialize, Deserialize)]
pub enum Confidence {
    /// Multiple corroborating sources
    High,
    /// Single source, clear statement
    Supported,
    /// Sources provide conflicting information
    Conflicted,
    /// Answer required inference beyond explicit source material
    Inferred,
    /// No source material found for this question
    Gap,
}

impl std::fmt::Display for Confidence {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::High => write!(f, "HIGH"),
            Self::Supported => write!(f, "SUPPORTED"),
            Self::Conflicted => write!(f, "CONFLICTED"),
            Self::Inferred => write!(f, "INFERRED"),
            Self::Gap => write!(f, "GAP"),
        }
    }
}

/// A citation linking an answer back to its source
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Citation {
    pub source_file: String,
    pub excerpt: String,
    pub content_hash: String,
}

impl Citation {
    pub fn new(source_file: &str, excerpt: &str) -> Self {
        let mut hasher = Sha256::new();
        hasher.update(excerpt.as_bytes());
        let hash = format!("{:x}", hasher.finalize());

        Self {
            source_file: source_file.to_string(),
            excerpt: excerpt.to_string(),
            content_hash: hash[..12].to_string(), // short hash for display
        }
    }
}

/// A partial answer extracted from a single chunk during the map phase
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PartialAnswer {
    pub question_index: usize,
    pub content: String,
    pub citation: Citation,
}

/// A complete answer with provenance
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Answer {
    pub question: String,
    pub answer: String,
    pub confidence: Confidence,
    pub citations: Vec<Citation>,
    pub verification_note: Option<String>,
}

/// The full result of an ingest run
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct IngestResult {
    pub strategy_used: String,
    pub total_files: usize,
    pub total_tokens: usize,
    pub answers: Vec<Answer>,
    pub coverage_summary: CoverageSummary,
}

/// Summary of how well the corpus covered the questions
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CoverageSummary {
    pub total_questions: usize,
    pub high: usize,
    pub supported: usize,
    pub conflicted: usize,
    pub inferred: usize,
    pub gaps: usize,
}

impl CoverageSummary {
    pub fn from_answers(answers: &[Answer]) -> Self {
        let mut summary = Self {
            total_questions: answers.len(),
            high: 0,
            supported: 0,
            conflicted: 0,
            inferred: 0,
            gaps: 0,
        };
        for a in answers {
            match a.confidence {
                Confidence::High => summary.high += 1,
                Confidence::Supported => summary.supported += 1,
                Confidence::Conflicted => summary.conflicted += 1,
                Confidence::Inferred => summary.inferred += 1,
                Confidence::Gap => summary.gaps += 1,
            }
        }
        summary
    }
}
