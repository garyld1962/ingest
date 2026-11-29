//! Scripted mock providers for tests. Deterministic, no network calls.
//!
//! Tests can:
//! - count how many times `embed` / `generate` was called
//! - script a specific call to fail (for partial-failure testing)
//! - rely on stable embeddings derived from input hashes
//!
//! [inferred] The mocks live in the library rather than under `tests/` so
//! integration tests can drive the real strategies through the provider
//! traits with no LLM, key or network. Serves FR-1 (document-pipeline
//! behaviour this work keeps unchanged) and FR-2.

use async_trait::async_trait;
use sha2::{Digest, Sha256};
use std::sync::{Arc, Mutex};

use crate::llm::{EmbeddingProvider, LlmProvider};

/// Records of a single `embed` call — kept in a shared `Arc<Mutex<_>>` so
/// the caller can inspect them after the mock has been consumed by a trait
/// object.
///
/// [inferred] Each entry holds the texts passed to one call, so tests can
/// check both the batching and the total work.
/// Serves FR-1 and FR-2.
#[derive(Default, Clone)]
pub struct EmbedCallLog(Arc<Mutex<Vec<Vec<String>>>>);

impl EmbedCallLog {
    /// Number of `embed` calls made so far.
    pub fn len(&self) -> usize {
        self.0.lock().expect("poisoned").len()
    }
    /// True when `embed` has not been called.
    pub fn is_empty(&self) -> bool {
        self.len() == 0
    }
    /// Number of texts embedded across all calls.
    pub fn total_texts(&self) -> usize {
        self.0
            .lock()
            .expect("poisoned")
            .iter()
            .map(|v| v.len())
            .sum()
    }
    /// A copy of every call's inputs, in call order.
    pub fn calls(&self) -> Vec<Vec<String>> {
        self.0.lock().expect("poisoned").clone()
    }
}

/// Records of each `generate` call's prompt, shared like [`EmbedCallLog`].
///
/// [inferred] Shared through `Arc<Mutex<_>>` so the test keeps a handle
/// after the mock moves into a `Box<dyn LlmProvider>`.
/// Serves FR-1 and FR-2.
#[derive(Default, Clone)]
pub struct LlmCallLog(Arc<Mutex<Vec<String>>>);

impl LlmCallLog {
    /// Number of `generate` calls made so far.
    pub fn len(&self) -> usize {
        self.0.lock().expect("poisoned").len()
    }
    /// True when `generate` has not been called.
    pub fn is_empty(&self) -> bool {
        self.len() == 0
    }
    /// A copy of every prompt, in call order.
    pub fn prompts(&self) -> Vec<String> {
        self.0.lock().expect("poisoned").clone()
    }
}

/// Mock embedding provider. Returns deterministic unit-normalised vectors
/// derived from a SHA-256 of each input.
///
/// [inferred] Equal texts get equal vectors, so similarity search over mock
/// embeddings is repeatable across runs.
/// Serves FR-1 and FR-2.
pub struct MockEmbedder {
    /// Model name reported by `model_name`.
    name: String,
    /// Length of every returned vector.
    dim: usize,
    /// Shared record of calls.
    log: EmbedCallLog,
    /// Zero-based call index that fails, if any.
    fail_on_call: Option<usize>,
}

impl MockEmbedder {
    /// A mock that never fails and returns `dim`-length vectors.
    pub fn new(name: &str, dim: usize) -> Self {
        Self {
            name: name.to_string(),
            dim,
            log: EmbedCallLog::default(),
            fail_on_call: None,
        }
    }

    /// Make the call at zero-based `call_index` fail; the call is still
    /// logged.
    pub fn with_failure_on_call(mut self, call_index: usize) -> Self {
        self.fail_on_call = Some(call_index);
        self
    }

    /// A handle to the call log that stays valid after the mock is moved.
    pub fn log(&self) -> EmbedCallLog {
        self.log.clone()
    }
}

#[async_trait]
impl EmbeddingProvider for MockEmbedder {
    /// Log the call, fail if scripted, else return one hash-derived vector
    /// per text.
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

    /// The name given to [`MockEmbedder::new`].
    fn model_name(&self) -> &str {
        &self.name
    }
}

/// Mock LLM provider. Returns a canned response; can be scripted to fail
/// on specific call indices for partial-failure testing.
///
/// [inferred] Returns the same text for every prompt, so a test controls the
/// parsed answer exactly and checks the prompts through the log.
/// Serves FR-1 and FR-2.
pub struct MockLlm {
    /// Model name reported by `model_name`.
    name: String,
    /// Text returned by every successful call.
    response: String,
    /// Shared record of prompts.
    log: LlmCallLog,
    /// Zero-based call indices that fail.
    fail_on_call_indices: Vec<usize>,
}

impl MockLlm {
    /// A mock that always answers `response`.
    pub fn new(name: &str, response: &str) -> Self {
        Self {
            name: name.to_string(),
            response: response.to_string(),
            log: LlmCallLog::default(),
            fail_on_call_indices: Vec::new(),
        }
    }

    /// Add zero-based call `idx` to the calls that fail; can be chained.
    pub fn with_failure_on_call(mut self, idx: usize) -> Self {
        self.fail_on_call_indices.push(idx);
        self
    }

    /// A handle to the prompt log that stays valid after the mock is moved.
    pub fn log(&self) -> LlmCallLog {
        self.log.clone()
    }
}

#[async_trait]
impl LlmProvider for MockLlm {
    /// Log the prompt, fail if scripted, else return the canned response.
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

    /// The name given to [`MockLlm::new`].
    fn model_name(&self) -> &str {
        &self.name
    }
}

/// A unit-length vector of length `dim` derived from the SHA-256 of `text`.
///
/// [inferred] Hash bytes repeat every 32 positions, which is fine for tests
/// that need stable, distinct vectors rather than meaningful ones.
fn deterministic_vector(text: &str, dim: usize) -> Vec<f32> {
    let mut hasher = Sha256::new();
    hasher.update(text.as_bytes());
    let hash = hasher.finalize();

    let mut v: Vec<f32> = (0..dim).map(|i| (hash[i % 32] as f32) / 255.0).collect();

    let norm: f32 = v.iter().map(|x| x * x).sum::<f32>().sqrt();
    if norm > 0.0 {
        for x in &mut v {
            *x /= norm;
        }
    }
    v
}
