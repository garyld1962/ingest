//! `ingest` command-line entry point for the document pipeline.
//!
//! [inferred] The binary only parses arguments and wires the library
//! together: walking, strategy choice, embedding and output all live in the
//! `ingest` library so tests can call them directly. Serves FR-1
//! (document-pipeline behaviour this work keeps unchanged) and FR-2.

use anyhow::Result;
use clap::{Parser, Subcommand, ValueEnum};
use std::path::PathBuf;

use ingest::{config, llm, merkle, output, provenance, store, strategy, tokens, walk};

/// Top-level command line: one subcommand per workflow.
///
/// clap copies a `///` comment into `--help` output unless the item sets its
/// help text itself. `Cli`, [`Strategy`] and [`OutputFormat`] had no help
/// text before they were documented, so each pins its text with an explicit
/// `about`/`long_about` or `help` attribute. The comments can then explain
/// the design without changing what the CLI prints. Serves FR-1 and FR-2.
#[derive(Parser)]
#[command(
    name = "ingest",
    version,
    about = "Aggregate file corpus for LLM consumption with provenance tracking",
    long_about = None
)]
struct Cli {
    /// The chosen subcommand and its arguments.
    #[command(subcommand)]
    command: Commands,
}

/// The `ingest` subcommands.
///
/// [inferred] `init` and `embed` share [`run_embed`]; `init` only fixes the
/// database location by convention so `query` can find it. The `///` comments
/// on variants and fields are the CLI help text and stay unchanged. clap
/// applies this enum's doc comment to the parent command, so the explicit
/// `about`/`long_about` below repeats the text pinned on [`Cli`] and keeps
/// `ingest --help` as it was. Serves FR-1 and FR-2.
#[derive(Subcommand)]
#[command(
    about = "Aggregate file corpus for LLM consumption with provenance tracking",
    long_about = None
)]
enum Commands {
    /// Ingest files from a location and answer structured questions
    Run {
        /// Directory or file to ingest
        #[arg()]
        location: PathBuf,

        /// Path to questions file (markdown with numbered questions)
        #[arg(short, long)]
        questions: Option<PathBuf>,

        /// Strategy to use (auto selects based on corpus size)
        #[arg(short, long, default_value = "auto")]
        strategy: Strategy,

        /// Maximum tokens per chunk for map-reduce
        #[arg(long, default_value = "8000")]
        max_chunk_tokens: usize,

        /// Output format
        #[arg(short, long, default_value = "markdown")]
        format: OutputFormat,

        /// Output file (default: stdout)
        #[arg(short = 'O', long)]
        output: Option<PathBuf>,
    },

    /// Pack files into a single document (no LLM calls)
    Pack {
        /// Directory or file to pack
        #[arg()]
        location: PathBuf,

        /// Maximum tokens before warning
        #[arg(long, default_value = "100000")]
        max_tokens: usize,

        /// Output file (default: stdout)
        #[arg(short = 'O', long)]
        output: Option<PathBuf>,
    },

    /// Initialize the ingest index for a folder. DB is created at
    /// `<location>/.ingest/db.sqlite` by convention.
    Init {
        /// Directory or file to ingest
        #[arg()]
        location: PathBuf,

        /// Maximum tokens per chunk
        #[arg(long, default_value = "2000")]
        max_chunk_tokens: usize,

        /// Rebuild database from scratch (required when switching embedding models)
        #[arg(long)]
        rebuild: bool,
    },

    /// Embed files into the local SQLite store (explicit DB path).
    /// Prefer `init` unless you need a custom DB location.
    Embed {
        /// Directory or file to embed
        #[arg()]
        location: PathBuf,

        /// SQLite database path
        #[arg(short, long, default_value = "ingest.db")]
        db: PathBuf,

        /// Maximum tokens per chunk
        #[arg(long, default_value = "2000")]
        max_chunk_tokens: usize,

        /// Rebuild database from scratch (required when switching embedding models)
        #[arg(long)]
        rebuild: bool,
    },

    /// Show token count and file inventory for a location
    Stats {
        /// Directory or file to analyze
        #[arg()]
        location: PathBuf,
    },

    /// Answer questions against an existing embedded database.
    ///
    /// Accepts either a single positional question string or a questions
    /// file via `--questions`. If no `--db` is supplied, looks for
    /// `./.ingest/db.sqlite` in the current working directory.
    Query {
        /// Single question (positional). Mutually exclusive with --questions.
        #[arg()]
        query: Option<String>,

        /// Path to the SQLite database (default: ./.ingest/db.sqlite)
        #[arg(short, long)]
        db: Option<PathBuf>,

        /// Path to questions file (markdown with numbered questions)
        #[arg(short, long)]
        questions: Option<PathBuf>,

        /// Output format
        #[arg(short, long, default_value = "markdown")]
        format: OutputFormat,

        /// Return top-K retrieved chunks as JSON without calling the LLM.
        /// Requires `--format json`. Intended for agents that synthesize on their side.
        #[arg(long)]
        retrieve_only: bool,

        /// Output file (default: stdout)
        #[arg(short = 'O', long)]
        output: Option<PathBuf>,
    },
}

/// The `--strategy` values for `ingest run`.
///
/// [inferred] Kept separate from `strategy::StrategyKind` because `auto` is
/// a CLI choice that resolves to a real strategy before execution. Each
/// variant sets `help = None` so its comment stays out of `--help`. Serves
/// FR-1 and FR-2.
#[derive(Clone, ValueEnum)]
enum Strategy {
    /// Pick by corpus size with `strategy::auto_select`.
    #[value(help = None)]
    Auto,
    /// Send the whole corpus in one prompt.
    #[value(help = None)]
    Pack,
    /// Extract per chunk, then merge and verify.
    #[value(help = None)]
    MapReduce,
    /// Embed chunks and answer from retrieved ones.
    #[value(help = None)]
    Rag,
}

/// The `--format` values for reports.
///
/// [inferred] An enum rather than a free string so clap rejects an unknown
/// format before any file is read. Each variant sets `help = None` so its
/// comment stays out of `--help`. Serves FR-1 and FR-2.
#[derive(Clone, ValueEnum)]
enum OutputFormat {
    /// Human-readable report from `output::to_markdown`.
    #[value(help = None)]
    Markdown,
    /// Machine-readable report from `output::to_json`.
    #[value(help = None)]
    Json,
}

/// Embed new and changed files under `location` into the database at
/// `db_path`, shared by `ingest init` and `ingest embed`.
///
/// [inferred] Incremental by default: the saved Merkle tree decides which
/// files are new, modified or deleted, and an unchanged root hash skips
/// all work. Modified and deleted files lose their old chunks before new
/// ones are written. `--rebuild` clears the store first, which is the only
/// way to change embedding model, since [`store::Database::check_model_match`]
/// refuses a mismatch otherwise. The Merkle tree is saved only after
/// embedding succeeds, so a failed run is retried in full next time.
async fn run_embed(
    location: &std::path::Path,
    db_path: &std::path::Path,
    max_chunk_tokens: usize,
    rebuild: bool,
    cfg: &config::Config,
) -> Result<()> {
    let (embedder, _) = llm::create_providers(cfg)?;

    // Ensure the DB parent directory exists (required for `.ingest/db.sqlite` convention).
    if let Some(parent) = db_path.parent() {
        if !parent.as_os_str().is_empty() {
            std::fs::create_dir_all(parent)?;
        }
    }

    let db_handle = store::Database::open(db_path)?;
    if rebuild {
        db_handle.drop_legacy_schema()?;
    }
    db_handle.init()?;

    if rebuild {
        db_handle.clear_all_documents()?;
        eprintln!("Rebuilding database from scratch.");
    } else {
        db_handle.check_model_match(embedder.model_name(), &cfg.embedding_provider)?;
    }

    let previous_tree = merkle::MerkleTree::load(location)?;
    let current_tree = merkle::MerkleTree::build(location, previous_tree.as_ref())?;

    if !rebuild {
        if let Some(prev) = &previous_tree {
            if prev.root_hash == current_tree.root_hash {
                eprintln!(
                    "No changes detected in {}. Skipping embed.",
                    location.display()
                );
                return Ok(());
            }
        }
    }

    let changes = merkle::changes_for_run(previous_tree.as_ref(), &current_tree, rebuild);

    if changes.is_empty() {
        eprintln!(
            "No changes detected in {}. Skipping embed.",
            location.display()
        );
        return Ok(());
    }

    let mut new_paths: Vec<String> = Vec::new();
    let mut modified_paths: Vec<String> = Vec::new();
    let mut deleted_paths: Vec<String> = Vec::new();

    for change in &changes {
        match change {
            merkle::FileChange::New { path } => new_paths.push(path.clone()),
            merkle::FileChange::Modified { path } => modified_paths.push(path.clone()),
            merkle::FileChange::Deleted { path } => deleted_paths.push(path.clone()),
        }
    }

    let is_first_run = previous_tree.is_none() || rebuild;

    if is_first_run {
        eprintln!(
            "First embed of {}. Embedding all {} files.",
            location.display(),
            new_paths.len()
        );
    } else {
        eprintln!(
            "{} new files detected, {} modified, {} deleted. Running embed for {} files.",
            new_paths.len(),
            modified_paths.len(),
            deleted_paths.len(),
            new_paths.len() + modified_paths.len()
        );
    }

    for path in modified_paths.iter().chain(deleted_paths.iter()) {
        db_handle.delete_by_source_file(path)?;
    }

    let cache_root = location.join(".ingest").join("extracted");
    let all_corpus = walk::walk_directory_cached(location, Some(&cache_root))?;
    let changed_set: std::collections::HashSet<&str> = new_paths
        .iter()
        .chain(modified_paths.iter())
        .map(|s| s.as_str())
        .collect();

    let corpus_to_embed: Vec<_> = all_corpus
        .into_iter()
        .filter(|doc| changed_set.contains(doc.relative_path.as_str()))
        .collect();

    if !corpus_to_embed.is_empty() {
        store::embed_corpus(
            &db_handle,
            embedder.as_ref(),
            &corpus_to_embed,
            max_chunk_tokens,
        )
        .await?;
    }

    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs()
        .to_string();
    db_handle.set_metadata("embedding_model", embedder.model_name())?;
    db_handle.set_metadata("embedding_provider", &cfg.embedding_provider)?;
    db_handle.set_metadata("last_updated", &now)?;
    if is_first_run {
        db_handle.set_metadata("created_at", &now)?;
        db_handle.set_metadata("source_location", &location.display().to_string())?;
    }

    current_tree.save(location)?;
    eprintln!(
        "Updated Merkle tree saved to {}/.ingest/merkle.json",
        location.display()
    );

    Ok(())
}

/// Parse the CLI, load config from the environment and run one subcommand.
///
/// [inferred] Config loads before dispatch, so a `github` provider with no
/// token fails even for `pack` and `stats`, which make no model calls. The
/// `stats` strategy recommendation uses fixed 80,000 and 500,000 token
/// thresholds rather than `MAX_CONTEXT_TOKENS`.
#[tokio::main]
async fn main() -> Result<()> {
    let cli = Cli::parse();

    let cfg = config::Config::load()?;

    match cli.command {
        Commands::Run {
            location,
            questions,
            strategy,
            max_chunk_tokens,
            format,
            output,
        } => {
            let cache_root = location.join(".ingest").join("extracted");
            let corpus = walk::walk_directory_cached(&location, Some(&cache_root))?;
            let total_tokens = tokens::approx_corpus_tokens(&corpus);

            eprintln!("Ingested {} files, ~{} tokens", corpus.len(), total_tokens);

            let strategy = match strategy {
                Strategy::Auto => strategy::auto_select(total_tokens, &cfg),
                Strategy::Pack => strategy::StrategyKind::Pack,
                Strategy::MapReduce => strategy::StrategyKind::MapReduce,
                Strategy::Rag => strategy::StrategyKind::Rag,
            };

            eprintln!("Strategy: {:?}", strategy);

            let questions = match questions {
                Some(path) => {
                    let q = walk::parse_questions(&path)?;
                    if q.is_empty() {
                        anyhow::bail!(
                            "Questions file is empty or has no parseable questions. Use 'ingest pack' for raw corpus output."
                        );
                    }
                    q
                }
                None => {
                    anyhow::bail!(
                        "The 'run' command requires --questions <file>. Use 'ingest pack' for raw corpus output."
                    );
                }
            };

            let result =
                strategy::execute(strategy, &corpus, &questions, &cfg, max_chunk_tokens).await?;

            let formatted = match format {
                OutputFormat::Markdown => output::to_markdown(&result),
                OutputFormat::Json => output::to_json(&result)?,
            };

            match output {
                Some(path) => std::fs::write(&path, &formatted)?,
                None => print!("{}", formatted),
            }
        }
        Commands::Pack {
            location,
            max_tokens,
            output,
        } => {
            let cache_root = location.join(".ingest").join("extracted");
            let corpus = walk::walk_directory_cached(&location, Some(&cache_root))?;
            let total_tokens = tokens::approx_corpus_tokens(&corpus);

            eprintln!("Packing {} files, ~{} tokens", corpus.len(), total_tokens);

            if total_tokens > max_tokens {
                eprintln!(
                    "WARNING: corpus ({} tokens) exceeds max ({} tokens). Consider map-reduce.",
                    total_tokens, max_tokens
                );
            }

            let packed = strategy::pack::pack_corpus(&corpus);

            match output {
                Some(path) => std::fs::write(&path, &packed)?,
                None => print!("{}", packed),
            }
        }
        Commands::Init {
            location,
            max_chunk_tokens,
            rebuild,
        } => {
            let db_path = store::default_db_path(&location);
            run_embed(&location, &db_path, max_chunk_tokens, rebuild, &cfg).await?;
            eprintln!("Initialized ingest index at {}", db_path.display());
        }
        Commands::Embed {
            location,
            db,
            max_chunk_tokens,
            rebuild,
        } => {
            run_embed(&location, &db, max_chunk_tokens, rebuild, &cfg).await?;
        }
        Commands::Query {
            query,
            db,
            questions: questions_path,
            format,
            retrieve_only,
            output: output_path,
        } => {
            if retrieve_only && !matches!(format, OutputFormat::Json) {
                anyhow::bail!("--retrieve-only requires --format json");
            }
            let questions: Vec<String> = match (query, questions_path) {
                (Some(q), None) => vec![q],
                (None, Some(p)) => {
                    let qs = walk::parse_questions(&p)?;
                    if qs.is_empty() {
                        anyhow::bail!(
                            "Questions file {} is empty or has no parseable questions.",
                            p.display()
                        );
                    }
                    qs
                }
                (Some(_), Some(_)) => {
                    anyhow::bail!(
                        "Pass either a positional query OR --questions <file>, not both."
                    );
                }
                (None, None) => {
                    anyhow::bail!(
                        "Provide a question: `ingest query \"your question\"` or `ingest query --questions <file>`."
                    );
                }
            };

            let cwd = std::env::current_dir()?;
            let db_path = store::resolve_db_path(db.as_deref(), &cwd)?;

            let (embedder, llm) = llm::create_providers(&cfg)?;

            let db_handle = store::Database::open(&db_path)?;
            db_handle.init()?;
            db_handle.check_model_match(embedder.model_name(), &cfg.embedding_provider)?;

            let top_k = 20;

            if retrieve_only {
                eprintln!(
                    "Retrieving from {} for {} question(s) (no LLM call)...",
                    db_path.display(),
                    questions.len()
                );
                let results = strategy::query::retrieve_only(
                    &db_handle,
                    embedder.as_ref(),
                    &questions,
                    top_k,
                )
                .await?;
                let formatted = serde_json::to_string_pretty(&results)?;
                match output_path {
                    Some(path) => std::fs::write(&path, &formatted)?,
                    None => print!("{}", formatted),
                }
                return Ok(());
            }

            eprintln!(
                "Querying database {} with {} question(s)...",
                db_path.display(),
                questions.len()
            );

            let answers = strategy::query::answer_questions(
                &db_handle,
                embedder.as_ref(),
                llm.as_ref(),
                &questions,
                top_k,
            )
            .await?;

            let coverage_summary = provenance::CoverageSummary::from_answers(&answers);

            let result = provenance::IngestResult {
                strategy_used: "query".to_string(),
                total_files: 0,
                total_tokens: 0,
                answers,
                coverage_summary,
            };

            let formatted = match format {
                OutputFormat::Markdown => output::to_markdown(&result),
                OutputFormat::Json => output::to_json(&result)?,
            };

            match output_path {
                Some(path) => std::fs::write(&path, &formatted)?,
                None => print!("{}", formatted),
            }
        }
        Commands::Stats { location } => {
            let cache_root = location.join(".ingest").join("extracted");
            let corpus = walk::walk_directory_cached(&location, Some(&cache_root))?;
            let total_tokens = tokens::approx_corpus_tokens(&corpus);

            println!("Files:        {}", corpus.len());
            println!("Total tokens: ~{}", total_tokens);
            println!();
            println!("{:<60} {:>10} {:>10}", "File", "Lines", "~Tokens");
            println!("{}", "-".repeat(82));

            for doc in &corpus {
                let t = tokens::approx_tokens(&doc.content);
                let lines = doc.content.lines().count();
                println!("{:<60} {:>10} {:>10}", doc.relative_path, lines, t);
            }

            println!();
            let recommended = if total_tokens < 80_000 {
                "pack"
            } else if total_tokens < 500_000 {
                "map-reduce"
            } else {
                "rag"
            };
            println!("Recommended strategy: {}", recommended);
        }
    }

    Ok(())
}
