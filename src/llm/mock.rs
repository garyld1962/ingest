//! Scripted mock providers for tests. Deterministic, no network calls.
//!
//! Tests can:
//! - count how many times `embed` / `generate` was called
//! - script a specific call to fail (for partial-failure testing)
//! - rely on stable embeddings derived from input hashes

use async_trait::async_trait;
use sha2::{Digest, Sha256};
use std::sync::{Arc, Mutex};

use crate::llm::{EmbeddingProvider, LlmProvider};

/// Records of a single `embed` call — kept in a shared `Arc<Mutex<_>>` so
/// the caller can inspect them after the mock has been consumed by a trait
/// object.
#[derive(Default, Clone)]
pub struct EmbedCallLog(Arc<Mutex<Vec<Vec<String>>>>);

impl EmbedCallLog {
    pub fn len(&self) -> usize {
        self.0.lock().expect("poisoned").len()
    }
    pub fn is_empty(&self) -> bool {
        self.len() == 0
    }
    pub fn total_texts(&self) -> usize {
        self.0
            .lock()
            .expect("poisoned")
            .iter()
            .map(|v| v.len())
            .sum()
    }
    pub fn calls(&self) -> Vec<Vec<String>> {
        self.0.lock().expect("poisoned").clone()
    }
}

#[derive(Default, Clone)]
pub struct LlmCallLog(Arc<Mutex<Vec<String>>>);

impl LlmCallLog {
    pub fn len(&self) -> usize {
        self.0.lock().expect("poisoned").len()
    }
    pub fn is_empty(&self) -> bool {
        self.len() == 0
    }
    pub fn prompts(&self) -> Vec<String> {
        self.0.lock().expect("poisoned").clone()
    }
}

/// Mock embedding provider. Returns deterministic unit-normalised vectors
/// derived from a SHA-256 of each input.
pub struct MockEmbedder {
    name: String,
    dim: usize,
    log: EmbedCallLog,
    fail_on_call: Option<usize>,
}

impl MockEmbedder {
    pub fn new(name: &str, dim: usize) -> Self {
        Self {
            name: name.to_string(),
            dim,
            log: EmbedCallLog::default(),
            fail_on_call: None,
        }
    }

    pub fn with_failure_on_call(mut self, call_index: usize) -> Self {
        self.fail_on_call = Some(call_index);
        self
    }

    pub fn log(&self) -> EmbedCallLog {
        self.log.clone()
    }
}

#[async_trait]
impl EmbeddingProvider for MockEmbedder {
    async fn embed(&self, texts: &[String]) -> anyhow::Result<Vec<Vec<f32>>> {
        let idx = {
            let mut log = self.log.0.lock().expect("poisoned");
            let idx = log.len();
            log.push(texts.to_vec());
            idx
        };

        if self.fail_on_call == Some(idx) {
            anyhow::bail!("MockEmbedder: scripted failure at call {idx}");
        }

        Ok(texts
            .iter()
            .map(|t| deterministic_vector(t, self.dim))
            .collect())
    }

    fn model_name(&self) -> &str {
        &self.name
    }
}

/// Mock LLM provider. Returns a canned response; can be scripted to fail
/// on specific call indices for partial-failure testing.
pub struct MockLlm {
    name: String,
    response: String,
    log: LlmCallLog,
    fail_on_call_indices: Vec<usize>,
}

impl MockLlm {
    pub fn new(name: &str, response: &str) -> Self {
        Self {
            name: name.to_string(),
            response: response.to_string(),
            log: LlmCallLog::default(),
            fail_on_call_indices: Vec::new(),
        }
    }

    pub fn with_failure_on_call(mut self, idx: usize) -> Self {
        self.fail_on_call_indices.push(idx);
        self
    }

    pub fn log(&self) -> LlmCallLog {
        self.log.clone()
    }
}

#[async_trait]
impl LlmProvider for MockLlm {
    async fn generate(&self, prompt: &str) -> anyhow::Result<String> {
        let idx = {
            let mut log = self.log.0.lock().expect("poisoned");
            let idx = log.len();
            log.push(prompt.to_string());
            idx
        };

        if self.fail_on_call_indices.contains(&idx) {
            anyhow::bail!("MockLlm: scripted failure at call {idx}");
        }

        Ok(self.response.clone())
    }

    fn model_name(&self) -> &str {
        &self.name
    }
}

fn deterministic_vector(text: &str, dim: usize) -> Vec<f32> {
    let mut hasher = Sha256::new();
    hasher.update(text.as_bytes());
    let hash = hasher.finalize();

    let mut v: Vec<f32> = (0..dim)
        .map(|i| (hash[i % 32] as f32) / 255.0)
        .collect();

    let norm: f32 = v.iter().map(|x| x * x).sum::<f32>().sqrt();
    if norm > 0.0 {
        for x in &mut v {
            *x /= norm;
        }
    }
    v
}
