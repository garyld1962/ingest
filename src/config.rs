use anyhow::Result;
use std::collections::HashMap;

#[derive(Debug)]
pub struct Config {
    pub embedding_provider: String,
    pub llm_provider: String,
    pub llm_url: String,
    pub embedding_url: String,
    pub llm_model: String,
    pub embedding_model: String,
    pub github_token: Option<String>,
    pub github_models_url: String,
    pub max_context_tokens: usize,
}

impl Config {
    /// Load config from real environment variables
    pub fn load() -> Result<Self> {
        Self::load_from(|key| std::env::var(key))
    }

    /// Load config from an arbitrary key→value lookup function.
    /// Enables testing without mutating process-global env vars.
    pub fn load_from<F>(get: F) -> Result<Self>
    where
        F: Fn(&str) -> std::result::Result<String, std::env::VarError>,
    {
        let embedding_provider = get("EMBEDDING_PROVIDER")
            .unwrap_or_else(|_| "ollama".to_string());
        let llm_provider = get("LLM_PROVIDER")
            .unwrap_or_else(|_| "ollama".to_string());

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

        let llm_url = get("LLM_URL")
            .unwrap_or_else(|_| "http://localhost:11434".to_string());
        let embedding_url = get("EMBEDDING_URL")
            .unwrap_or_else(|_| "http://localhost:11434".to_string());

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

    /// Build a Config from a HashMap (convenience for tests)
    pub fn from_map(map: &HashMap<String, String>) -> Result<Self> {
        Self::load_from(|key| {
            map.get(key)
                .cloned()
                .ok_or(std::env::VarError::NotPresent)
        })
    }
}
