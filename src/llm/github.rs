use anyhow::{Context, Result};
use async_trait::async_trait;
use serde::{Deserialize, Serialize};
use std::time::Duration;

use crate::config::Config;
use crate::llm::{EmbeddingProvider, LlmProvider};

const MAX_RETRIES: u32 = 3;
const INITIAL_BACKOFF_MS: u64 = 500;

pub struct GitHubClient {
    http: reqwest::Client,
    token: String,
    base_url: String,
    embedding_model: String,
    llm_model: String,
}

// ---- Request / Response types ----

#[derive(Serialize, Clone)]
struct EmbeddingRequest {
    model: String,
    input: Vec<String>,
}

#[derive(Deserialize)]
struct EmbeddingResponse {
    data: Vec<EmbeddingData>,
}

#[derive(Deserialize)]
struct EmbeddingData {
    embedding: Vec<f32>,
}

#[derive(Serialize, Clone)]
struct ChatCompletionRequest {
    model: String,
    messages: Vec<ChatMessage>,
    temperature: f32,
    max_tokens: u32,
}

#[derive(Serialize, Clone)]
struct ChatMessage {
    role: String,
    content: String,
}

#[derive(Deserialize)]
struct ChatCompletionResponse {
    choices: Vec<ChatChoice>,
}

#[derive(Deserialize)]
struct ChatChoice {
    message: ChatResponseMessage,
}

#[derive(Deserialize)]
struct ChatResponseMessage {
    content: String,
}

// ---- GitHubClient impl ----

impl GitHubClient {
    pub fn new(cfg: &Config) -> Result<Self> {
        let token = cfg.github_token.clone().ok_or_else(|| {
            anyhow::anyhow!(
                "GITHUB_TOKEN is required for the GitHub provider.\n\n\
                To fix this:\n\
                  1. Create a GitHub Personal Access Token with Copilot access\n\
                  2. Set GITHUB_TOKEN in your environment:\n\
                     export GITHUB_TOKEN=ghp_your_token_here"
            )
        })?;

        Ok(Self {
            http: reqwest::Client::builder()
                .timeout(Duration::from_secs(300))
                .build()
                .unwrap_or_default(),
            token,
            base_url: cfg.github_models_url.clone(),
            embedding_model: cfg.embedding_model.clone(),
            llm_model: cfg.llm_model.clone(),
        })
    }

    /// POST JSON with Bearer auth and exponential backoff retry on transient failures.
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

            match self
                .http
                .post(url)
                .bearer_auth(&self.token)
                .json(body)
                .send()
                .await
            {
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
impl EmbeddingProvider for GitHubClient {
    async fn embed(&self, texts: &[String]) -> Result<Vec<Vec<f32>>> {
        let url = format!("{}/v1/embeddings", self.base_url);

        let req = EmbeddingRequest {
            model: self.embedding_model.clone(),
            input: texts.to_vec(),
        };

        let body: EmbeddingResponse = self
            .request_with_retry(&url, &req)
            .await
            .context("Embedding request failed after retries")?;

        // Return embeddings in input order (the API preserves order)
        Ok(body.data.into_iter().map(|d| d.embedding).collect())
    }

    fn model_name(&self) -> &str {
        &self.embedding_model
    }
}

#[async_trait]
impl LlmProvider for GitHubClient {
    async fn generate(&self, prompt: &str) -> Result<String> {
        let url = format!("{}/v1/chat/completions", self.base_url);

        let req = ChatCompletionRequest {
            model: self.llm_model.clone(),
            messages: vec![ChatMessage {
                role: "user".to_string(),
                content: prompt.to_string(),
            }],
            temperature: 0.1,
            max_tokens: 4096,
        };

        let body: ChatCompletionResponse = self
            .request_with_retry(&url, &req)
            .await
            .context("LLM generate failed after retries")?;

        let content = body
            .choices
            .into_iter()
            .next()
            .ok_or_else(|| anyhow::anyhow!("No choices returned from GitHub Models API"))?
            .message
            .content;

        Ok(content.trim().to_string())
    }

    fn model_name(&self) -> &str {
        &self.llm_model
    }
}
