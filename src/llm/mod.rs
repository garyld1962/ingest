//! LLM and embedding provider abstraction, with the Ollama client.
//!
//! [inferred] Strategies depend only on the two traits here, so the
//! backend (local Ollama or GitHub Models) is a configuration choice and
//! tests run against scripted mocks with no network. Serves FR-1
//! (document-pipeline behaviour this work keeps unchanged) and FR-2.

/// [inferred] GitHub Models backend for both provider traits, selected when
/// the configured provider is `"github"`; it needs a token, so it is kept
/// apart from the token-free Ollama client in this file. Serves FR-1 and FR-2.
pub mod github;
pub mod mock;

use anyhow::{Context, Result};
use async_trait::async_trait;
use serde::{Deserialize, Serialize};
use std::time::Duration;

use crate::config::Config;

/// Total attempts per Ollama request, including the first.
const MAX_RETRIES: u32 = 3;
/// Delay before the first retry; each later retry doubles it.
const INITIAL_BACKOFF_MS: u64 = 500;

// ---- Provider traits ----

/// A backend that turns text into embedding vectors.
///
/// [inferred] A trait object rather than a generic, so the provider is
/// chosen at runtime from [`Config`] and tests can swap in the mocks.
/// `Send + Sync` lets strategies share one provider across async tasks.
/// Serves FR-1 and FR-2.
#[async_trait]
pub trait EmbeddingProvider: Send + Sync {
    /// Embed each text, returning one vector per input in the same order.
    async fn embed(&self, texts: &[String]) -> Result<Vec<Vec<f32>>>;
    /// The embedding model name, recorded so stored vectors can be matched
    /// to the model that produced them.
    fn model_name(&self) -> &str;
}

/// A backend that completes a prompt with generated text.
///
/// [inferred] Takes a whole prompt and returns a whole answer, with no
/// streaming, because every strategy parses the full response. Serves
/// FR-1 and FR-2.
#[async_trait]
pub trait LlmProvider: Send + Sync {
    /// Generate a completion for `prompt`.
    async fn generate(&self, prompt: &str) -> Result<String>;
    /// The chat model name, for logs and reports.
    fn model_name(&self) -> &str;
}

// ---- Factory ----

/// Build the embedding and chat providers named in the config.
///
/// [inferred] Each role is chosen separately so embeddings and chat can
/// come from different backends. Any name other than `github` means Ollama,
/// so a typo silently selects the local default. Fails only when the
/// GitHub client cannot be built.
pub fn create_providers(
    cfg: &Config,
) -> Result<(Box<dyn EmbeddingProvider>, Box<dyn LlmProvider>)> {
    let embedder: Box<dyn EmbeddingProvider> = match cfg.embedding_provider.as_str() {
        "github" => Box::new(github::GitHubClient::new(cfg)?),
        _ => Box::new(OllamaClient::new(cfg)),
    };

    let llm: Box<dyn LlmProvider> = match cfg.llm_provider.as_str() {
        "github" => Box::new(github::GitHubClient::new(cfg)?),
        _ => Box::new(OllamaClient::new(cfg)),
    };

    Ok((embedder, llm))
}

// ---- OllamaClient ----

/// Client for a local or remote Ollama server, serving both provider
/// traits.
///
/// [inferred] One client implements both roles because Ollama serves chat
/// and embeddings from the same API, though the two may use different
/// URLs. Serves FR-1 and FR-2.
pub struct OllamaClient {
    /// Shared HTTP client with a long timeout for large prompts.
    http: reqwest::Client,
    /// Base URL for `/api/generate`.
    llm_url: String,
    /// Model used for generation.
    llm_model: String,
    /// Base URL for `/api/embed`.
    embedding_url: String,
    /// Model used for embeddings.
    embedding_model: String,
}

/// Request body for Ollama `/api/generate`.
///
/// [inferred] Mirrors the Ollama wire format; only the fields this crate
/// sets are modelled.
/// Serves FR-1 and FR-2.
#[derive(Serialize, Clone)]
struct OllamaGenerateRequest {
    /// Model name.
    model: String,
    /// The full prompt text.
    prompt: String,
    /// Always false: the caller needs the whole answer at once.
    stream: bool,
    /// Sampling options.
    options: Option<OllamaGenerateOptions>,
}

/// Sampling options for Ollama generation.
///
/// [inferred] Kept to the two settings that matter for factual extraction.
/// Serves FR-1 and FR-2.
#[derive(Serialize, Clone)]
struct OllamaGenerateOptions {
    /// Sampling temperature; low for repeatable answers.
    temperature: f32,
    /// Maximum tokens to generate.
    num_predict: i32,
}

/// Response body from Ollama `/api/generate` with streaming off.
///
/// [inferred] Only the generated text is modelled; serde ignores the other
/// fields Ollama returns. Serves FR-1 and FR-2.
#[derive(Deserialize)]
struct OllamaGenerateResponse {
    /// The generated text.
    response: String,
}

/// Request body for Ollama `/api/embed`.
///
/// [inferred] `input` is a list so one request embeds a whole batch. Serves
/// FR-1 and FR-2.
#[derive(Serialize, Clone)]
struct OllamaEmbedRequest {
    /// Embedding model name.
    model: String,
    /// Texts to embed in one batch.
    input: Vec<String>,
}

/// Response body from Ollama `/api/embed`.
///
/// [inferred] Only the vectors are modelled; serde ignores the other fields
/// Ollama returns. Serves FR-1 and FR-2.
#[derive(Deserialize)]
struct OllamaEmbedResponse {
    /// One vector per input text, in input order.
    embeddings: Vec<Vec<f32>>,
}

impl OllamaClient {
    /// Build a client from the config's Ollama URLs and model names.
    ///
    /// [inferred] Uses a 5-minute timeout because local models can take
    /// minutes on a large prompt. If the builder fails it falls back to a
    /// default client rather than returning an error.
    pub fn new(cfg: &Config) -> Self {
        Self {
            http: reqwest::Client::builder()
                .timeout(Duration::from_secs(300)) // 5 min timeout for large prompts
                .build()
                .unwrap_or_default(),
            llm_url: cfg.llm_url.clone(),
            llm_model: cfg.llm_model.clone(),
            embedding_url: cfg.embedding_url.clone(),
            embedding_model: cfg.embedding_model.clone(),
        }
    }

    /// POST JSON with exponential backoff retry on transient failures.
    ///
    /// [inferred] Retries network errors and 5xx responses, which are often
    /// a model still loading, but fails at once on 4xx because a bad
    /// request will not improve. The last error is returned after
    /// [`MAX_RETRIES`] attempts.
    async fn request_with_retry<Req, Resp>(&self, url: &str, body: &Req) -> Result<Resp>
    where
        Req: Serialize,
        Resp: for<'de> Deserialize<'de>,
    {
        let mut last_error = None;

        for attempt in 0..MAX_RETRIES {
            if attempt > 0 {
                let backoff = Duration::from_millis(INITIAL_BACKOFF_MS * 2u64.pow(attempt - 1));
                eprintln!(
                    "Retry {}/{} after {}ms...",
                    attempt,
                    MAX_RETRIES - 1,
                    backoff.as_millis()
                );
                tokio::time::sleep(backoff).await;
            }

            match self.http.post(url).json(body).send().await {
                Ok(resp) => {
                    let status = resp.status();
                    if status.is_success() {
                        return resp
                            .json::<Resp>()
                            .await
                            .context("Failed to parse response JSON");
                    }
                    // Don't retry 4xx client errors — they won't succeed on retry
                    if status.is_client_error() {
                        let err_body = resp.text().await.unwrap_or_default();
                        anyhow::bail!("{} returned {}: {}", url, status, err_body);
                    }
                    // 5xx server errors — retry
                    let err_body = resp.text().await.unwrap_or_default();
                    last_error = Some(format!("{} returned {}: {}", url, status, err_body));
                }
                Err(e) => {
                    // Network/timeout errors — retry
                    last_error = Some(format!("Connection to {} failed: {}", url, e));
                }
            }
        }

        anyhow::bail!(
            "{}",
            last_error.unwrap_or_else(|| "Request failed with no error details".to_string())
        )
    }
}

#[async_trait]
impl EmbeddingProvider for OllamaClient {
    /// Embed all texts in one `/api/embed` call.
    async fn embed(&self, texts: &[String]) -> Result<Vec<Vec<f32>>> {
        let url = format!("{}/api/embed", self.embedding_url);

        let req = OllamaEmbedRequest {
            model: self.embedding_model.clone(),
            input: texts.to_vec(),
        };

        let body: OllamaEmbedResponse = self
            .request_with_retry(&url, &req)
            .await
            .context("Embedding request failed after retries")?;

        Ok(body.embeddings)
    }

    /// The configured embedding model.
    fn model_name(&self) -> &str {
        &self.embedding_model
    }
}

#[async_trait]
impl LlmProvider for OllamaClient {
    /// Generate with temperature 0.1 and up to 4096 tokens, trimming
    /// surrounding whitespace from the answer.
    async fn generate(&self, prompt: &str) -> Result<String> {
        let url = format!("{}/api/generate", self.llm_url);

        let req = OllamaGenerateRequest {
            model: self.llm_model.clone(),
            prompt: prompt.to_string(),
            stream: false,
            options: Some(OllamaGenerateOptions {
                temperature: 0.1, // low temp for factual extraction
                num_predict: 4096,
            }),
        };

        let body: OllamaGenerateResponse = self
            .request_with_retry(&url, &req)
            .await
            .context("LLM generate failed after retries")?;

        Ok(body.response.trim().to_string())
    }

    /// The configured chat model.
    fn model_name(&self) -> &str {
        &self.llm_model
    }
}
