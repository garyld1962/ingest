//! Runtime configuration for the document pipeline, read from environment
//! variables.
//!
//! [inferred] Configuration comes only from the environment, with local
//! Ollama defaults, so `ingest` runs with no config file and no network
//! account. The one hard failure is a `github` provider without a token,
//! because that combination can only fail later with a less useful error.
//! Serves FR-1 (document-pipeline behaviour this work keeps unchanged) and
//! FR-2.

use anyhow::Result;
use std::collections::HashMap;

/// Provider, endpoint, model and budget settings for one `ingest` run.
///
/// [inferred] Every field is resolved once at load time so the strategies
/// never read the environment themselves, which keeps them testable through
/// [`Config::from_map`]. Serves FR-1 and FR-2.
#[derive(Debug)]
pub struct Config {
    /// Embedding backend name: `ollama` (default) or `github`.
    pub embedding_provider: String,
    /// Chat completion backend name: `ollama` (default) or `github`.
    pub llm_provider: String,
    /// Base URL of the Ollama server used for chat completions.
    pub llm_url: String,
    /// Base URL of the Ollama server used for embeddings.
    pub embedding_url: String,
    /// Chat model name; the default depends on [`Config::llm_provider`].
    pub llm_model: String,
    /// Embedding model name; the default depends on
    /// [`Config::embedding_provider`].
    pub embedding_model: String,
    /// GitHub token for GitHub Models; required when either provider is
    /// `github`.
    pub github_token: Option<String>,
    /// Base URL of the GitHub Models inference endpoint.
    pub github_models_url: String,
    /// Token budget that decides whether the corpus fits in one context
    /// window; defaults to 80,000.
    pub max_context_tokens: usize,
}

impl Config {
    /// Load config from real environment variables.
    ///
    /// [inferred] A thin wrapper over [`Config::load_from`] so the parsing
    /// rules live in one place.
    pub fn load() -> Result<Self> {
        Self::load_from(|key| std::env::var(key))
    }

    /// Load config from an arbitrary key→value lookup function.
    /// Enables testing without mutating process-global env vars.
    ///
    /// [inferred] An invalid `MAX_CONTEXT_TOKENS` warns and falls back to
    /// the default instead of failing, while a `github` provider without
    /// `GITHUB_TOKEN` fails at once, because a missing token can never
    /// succeed and a bad budget still leaves a usable run.
    pub fn load_from<F>(get: F) -> Result<Self>
    where
        F: Fn(&str) -> std::result::Result<String, std::env::VarError>,
    {
        let embedding_provider = get("EMBEDDING_PROVIDER").unwrap_or_else(|_| "ollama".to_string());
        let llm_provider = get("LLM_PROVIDER").unwrap_or_else(|_| "ollama".to_string());

        let github_token = get("GITHUB_TOKEN").ok();

        // Validate: if either provider is github, GITHUB_TOKEN is required
        if (embedding_provider == "github" || llm_provider == "github") && github_token.is_none() {
            anyhow::bail!(
                "Embedding provider is set to 'github' but GITHUB_TOKEN is not configured.\n\n\
                To fix this:\n\
                  1. Create a GitHub Personal Access Token with Copilot access\n\
                  2. Set GITHUB_TOKEN in your environment:\n\
                     export GITHUB_TOKEN=ghp_your_token_here"
            );
        }

        let llm_url = get("LLM_URL").unwrap_or_else(|_| "http://localhost:11434".to_string());
        let embedding_url =
            get("EMBEDDING_URL").unwrap_or_else(|_| "http://localhost:11434".to_string());

        // Provider-specific defaults for models
        let default_llm_model = if llm_provider == "github" {
            "gpt-4o".to_string()
        } else {
            "qwen3:14b".to_string()
        };
        let llm_model = get("LLM_MODEL").unwrap_or(default_llm_model);

        let default_embedding_model = if embedding_provider == "github" {
            "text-embedding-3-small".to_string()
        } else {
            "mxbai-embed-large".to_string()
        };
        // EMBEDDING_MODEL env var overrides provider default when explicitly set
        let embedding_model = get("EMBEDDING_MODEL").unwrap_or(default_embedding_model);

        let github_models_url = get("GITHUB_MODELS_URL")
            .unwrap_or_else(|_| "https://models.inference.ai.azure.com".to_string());

        let max_context_tokens = match get("MAX_CONTEXT_TOKENS") {
            Ok(val) => match val.parse::<usize>() {
                Ok(n) => n,
                Err(_) => {
                    eprintln!(
                        "WARNING: MAX_CONTEXT_TOKENS='{}' is not a valid number, using default 80000",
                        val
                    );
                    80_000
                }
            },
            Err(_) => 80_000,
        };

        Ok(Self {
            embedding_provider,
            llm_provider,
            llm_url,
            embedding_url,
            llm_model,
            embedding_model,
            github_token,
            github_models_url,
            max_context_tokens,
        })
    }

    /// Build a Config from a HashMap (convenience for tests).
    ///
    /// [inferred] A missing key maps to `VarError::NotPresent`, so a map
    /// behaves exactly like an environment without that variable.
    pub fn from_map(map: &HashMap<String, String>) -> Result<Self> {
        Self::load_from(|key| map.get(key).cloned().ok_or(std::env::VarError::NotPresent))
    }
}
