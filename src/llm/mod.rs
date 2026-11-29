pub mod github;
pub mod mock;

use anyhow::{Context, Result};
use async_trait::async_trait;
use serde::{Deserialize, Serialize};
use std::time::Duration;

use crate::config::Config;

const MAX_RETRIES: u32 = 3;
const INITIAL_BACKOFF_MS: u64 = 500;

// ---- Provider traits ----

#[async_trait]
pub trait EmbeddingProvider: Send + Sync {
    async fn embed(&self, texts: &[String]) -> Result<Vec<Vec<f32>>>;
    fn model_name(&self) -> &str;
}

#[async_trait]
pub trait LlmProvider: Send + Sync {
    async fn generate(&self, prompt: &str) -> Result<String>;
    fn model_name(&self) -> &str;
}

// ---- Factory ----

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

pub struct OllamaClient {
    http: reqwest::Client,
    llm_url: String,
    llm_model: String,
    embedding_url: String,
    embedding_model: String,
}

#[derive(Serialize, Clone)]
struct OllamaGenerateRequest {
    model: String,
    prompt: String,
    stream: bool,
    options: Option<OllamaGenerateOptions>,
}

#[derive(Serialize, Clone)]
struct OllamaGenerateOptions {
    temperature: f32,
    num_predict: i32,
}

#[derive(Deserialize)]
struct OllamaGenerateResponse {
    response: String,
}

#[derive(Serialize, Clone)]
struct OllamaEmbedRequest {
    model: String,
    input: Vec<String>,
}

#[derive(Deserialize)]
struct OllamaEmbedResponse {
    embeddings: Vec<Vec<f32>>,
}

impl OllamaClient {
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

    /// POST JSON with exponential backoff retry on transient failures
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

    fn model_name(&self) -> &str {
        &self.embedding_model
    }
}

#[async_trait]
impl LlmProvider for OllamaClient {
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

    fn model_name(&self) -> &str {
        &self.llm_model
    }
}
