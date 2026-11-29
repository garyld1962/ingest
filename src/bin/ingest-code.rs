//! The `ingest-code` command-line interface.
//!
//! A thin shell over [`ingest::code`]: `index` builds or updates
//! `.ingest-code/index.sqlite`, and every other subcommand loads one snapshot
//! read-only and prints one JSON Response Envelope on stdout. The index is a
//! separate store from document ingestion; see
//! docs/decisions/ingest-code-typescript-m1/0001-separate-code-index.md.
//!
//! Output contract: success and failure are both JSON, so an agent can parse
//! every result the same way. An argument error prints an `INVALID_ARGUMENT`
//! error object and exits 2; any other failure prints `CODE_INDEX_ERROR` and
//! exits 1. Only `--help` and `--version` print plain text.
//!
//! No subcommand calls an LLM, an embedding service or the network. Semantic
//! analysis runs only when `index --semantic` is passed, and its failure is
//! reported in the envelope rather than as an error; see
//! docs/decisions/ingest-code-typescript-m1/0003-out-of-process-helper-protocol.md.
//!
//! Serves FR-9 and FR-10.
use anyhow::Result;
use clap::{Args, Parser, Subcommand};
use ingest::code::{index::update_index, model::IndexSettings, query::Snapshot};
use serde::Serialize;
use std::path::PathBuf;

// Top-level arguments. `--root` is global so it can follow any subcommand.
// Serves FR-9. The clap-derived items in this file carry plain `//` comments
// rather than `///`, because clap copies `///` text into `--help` output and
// this change must not alter the CLI's behaviour.
#[derive(Parser)]
#[command(
    name = "ingest-code",
    version,
    about = "C# source navigation with exact source provenance"
)]
struct Cli {
    // Repository root to index or query; defaults to the current directory.
    #[arg(long, global = true, default_value = ".")]
    root: PathBuf,
    // The subcommand to run.
    #[command(subcommand)]
    command: Commands,
}
// The subcommands. `Index` is the only one that writes; the rest read one
// snapshot and report its freshness. Serves FR-9 and FR-10.
#[derive(Subcommand)]
enum Commands {
    /// Scan C# files and transactionally update .ingest-code/index.sqlite.
    Index {
        // Repository to index; overrides `--root` when given.
        location: Option<PathBuf>,
        // Discard every cached record and reparse all files.
        #[arg(long)]
        rebuild: bool,
        // Largest source chunk in bytes; at least four.
        #[arg(long, default_value_t = 8192)]
        max_chunk_bytes: usize,
        // Index generated, vendor and build-output files that are skipped by default.
        #[arg(long)]
        include_generated: bool,
        /// Explicitly load projects through Roslyn/MSBuild design-time evaluation.
        #[arg(long)]
        semantic: bool,
        // Path to `IngestCode.Roslyn.dll`, required for semantic analysis.
        #[arg(long)]
        helper: Option<PathBuf>,
        // Project or solution path relative to the repository.
        #[arg(long)]
        project: Option<String>,
        // MSBuild configuration passed to the helper.
        #[arg(long, default_value = "Debug")]
        configuration: String,
        // One target framework to select in a multi-target project.
        #[arg(long)]
        target_framework: Option<String>,
        // Seconds before the helper is killed and analysis reports `unavailable`.
        #[arg(long, default_value_t = 120)]
        semantic_timeout_seconds: u64,
    },
    // Report index totals, settings and semantic analysis status.
    Status,
    // Find symbols by name or qualified name.
    FindSymbol(Lookup),
    // Like `FindSymbol`, restricted to methods.
    FindMethod(Lookup),
    // List the symbols of the index or of one file.
    Outline {
        // Restrict the outline to this repository-relative path.
        #[arg(long)]
        path: Option<String>,
        // Page window.
        #[command(flatten)]
        page: Pagination,
    },
    // Search symbol names and source text.
    Search {
        // Text to search for.
        query: String,
        // Restrict the search to this repository-relative path.
        #[arg(long)]
        path: Option<String>,
        // Page window.
        #[command(flatten)]
        page: Pagination,
    },
    // Return a symbol's source and surrounding context within a token budget.
    Context {
        // Symbol selector.
        symbol: String,
        // Disambiguate by repository-relative path.
        #[arg(long)]
        path: Option<String>,
        // Disambiguate an overload by signature.
        #[arg(long)]
        signature: Option<String>,
        // Approximate token budget for the returned context.
        #[arg(long, default_value_t = 4000)]
        budget: usize,
        // Also include related declarations from semantic analysis.
        #[arg(long)]
        related: bool,
    },
    // Semantic references to a symbol.
    References(Related),
    // Semantic callers of a symbol.
    Callers(Related),
    // Semantic callees of a symbol.
    Callees(Related),
    // Semantic implementations of an interface or overridable member.
    Implementations(Related),
}
// Arguments shared by `find-symbol` and `find-method`. Serves FR-9.
#[derive(Args)]
struct Lookup {
    // Symbol name or qualified name.
    symbol: String,
    // Restrict matches to this repository-relative path.
    #[arg(long)]
    path: Option<String>,
    // Restrict matches to this signature.
    #[arg(long)]
    signature: Option<String>,
    // Page window.
    #[command(flatten)]
    page: Pagination,
}
// Offset and limit for paged results. Every list command is paged so a large
// repository cannot produce an unbounded response; the envelope reports
// totals so a caller can tell a page was cut. Serves FR-10.
#[derive(Args)]
struct Pagination {
    // Most items to return.
    #[arg(long, default_value_t = 50)]
    limit: usize,
    // Items to skip before the page starts.
    #[arg(long, default_value_t = 0)]
    offset: usize,
}
// Arguments shared by the relationship subcommands. Serves FR-9.
#[derive(Args)]
struct Related {
    // Symbol selector.
    symbol: String,
    // Page window.
    #[command(flatten)]
    page: Pagination,
}
/// Writes `value` to stdout as pretty-printed JSON.
///
/// Every result, success or error, goes through this one function so the
/// output is always a single JSON object. Serves FR-10.
fn print<T: Serialize>(value: &T) -> Result<()> {
    println!("{}", serde_json::to_string_pretty(value)?);
    Ok(())
}
/// Parses arguments, runs the subcommand and maps failures to JSON errors.
///
/// clap's own error text would be plain text on stderr, so argument errors are
/// caught and printed as an `INVALID_ARGUMENT` object with exit code 2.
/// `--help` and `--version` are the exceptions and print normally. Any error
/// from [`run`] prints a `CODE_INDEX_ERROR` object with exit code 1.
/// Serves FR-10.
#[tokio::main]
async fn main() {
    let cli = match Cli::try_parse() {
        Ok(cli) => cli,
        Err(e)
            if matches!(
                e.kind(),
                clap::error::ErrorKind::DisplayHelp | clap::error::ErrorKind::DisplayVersion
            ) =>
        {
            let _ = e.print();
            return;
        }
        Err(e) => {
            let _ = print(
                &serde_json::json!({"protocol_version":1,"error":{"code":"INVALID_ARGUMENT","message":e.to_string()}}),
            );
            std::process::exit(2);
        }
    };
    if let Err(e) = run(cli).await {
        let _ = print(
            &serde_json::json!({"protocol_version":1,"error":{"code":"CODE_INDEX_ERROR","message":format!("{e:#}")}}),
        );
        std::process::exit(1);
    }
}
/// Dispatches one subcommand.
///
/// `index` is handled first because it is the only command that may run
/// without an existing index. After indexing it reloads the snapshot read-only
/// and prints that, so the response reflects exactly what was committed. The
/// helper path is canonicalized here so the stored settings, and therefore the
/// cache key, do not depend on the working directory. Every other command
/// loads one snapshot, whose freshness check runs before the query.
///
/// # Errors
///
/// Returns an error when indexing fails, no index exists, or a query fails.
/// Serves FR-9 and FR-10.
async fn run(cli: Cli) -> Result<()> {
    if let Commands::Index {
        location,
        rebuild,
        max_chunk_bytes,
        include_generated,
        semantic,
        helper,
        project,
        configuration,
        target_framework,
        semantic_timeout_seconds,
    } = cli.command
    {
        let root = location.unwrap_or(cli.root);
        let helper = helper.map(|p| p.canonicalize().unwrap_or(p).to_string_lossy().to_string());
        let settings = IndexSettings {
            max_chunk_bytes,
            include_generated,
            semantic,
            helper,
            project,
            configuration,
            target_framework,
            semantic_timeout_seconds,
        };
        let (_, stats) = update_index(&root, settings, rebuild).await?;
        let snapshot = Snapshot::load(&root)?;
        return print(&snapshot.repository_response(stats));
    }
    let snapshot = Snapshot::load(&cli.root)?;
    match cli.command {
        Commands::Status => print(&snapshot.repository_response(serde_json::json!({
            "files":snapshot.files.len(), "symbols":snapshot.symbols().len(), "settings":snapshot.state.settings,
            "analysis": { "status":snapshot.state.semantics.status, "helper_version":snapshot.state.semantics.helper_version,
                "declarations_total":snapshot.state.semantics.declarations.len(),
                "relationships_total":snapshot.state.semantics.relationships.len(),
                "non_call_ranges_total":snapshot.state.semantics.non_call_ranges.len() }
        }))),
        Commands::FindSymbol(ref l) | Commands::FindMethod(ref l) => print(&snapshot.response(snapshot.find(&l.symbol, matches!(cli.command, Commands::FindMethod(_)), l.path.as_deref(), l.signature.as_deref(), l.page.limit, l.page.offset))),
        Commands::Outline { path, page } => print(&snapshot.response(snapshot.outline(path.as_deref(), page.limit, page.offset))),
        Commands::Search { query, path, page } => print(&snapshot.response(snapshot.search(&query, path.as_deref(), page.limit, page.offset)?)),
        Commands::Context { symbol, path, signature, budget, related } => print(&snapshot.response(snapshot.context(&symbol, path.as_deref(), signature.as_deref(), budget, related)?)),
        Commands::References(ref r) | Commands::Callers(ref r) | Commands::Callees(ref r) | Commands::Implementations(ref r) => {
            let direction = match cli.command { Commands::References(_) => "references", Commands::Callers(_) => "callers", Commands::Callees(_) => "callees", _ => "implementations" };
            print(&snapshot.response(snapshot.related(&r.symbol, direction, r.page.limit, r.page.offset)?))
        },
        Commands::Index { .. } => unreachable!(),
    }
}
