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
use ingest::code::{
    index::update_index,
    model::{IndexSettings, Language, RESPONSE_ENVELOPE_VERSION},
    query::Snapshot,
};
use serde::Serialize;
use std::path::PathBuf;

/// Top-level arguments of `ingest-code`.
///
/// `--root` is global so it can follow any subcommand. clap copies a `///`
/// comment into `--help` output unless the item sets its help text itself, so
/// every clap-derived item in this file pins that text with an explicit
/// `about`/`long_about` or `help`/`long_help` attribute. The comments can then
/// explain the design without changing what the CLI prints. Serves FR-9.
#[derive(Parser)]
#[command(
    name = "ingest-code",
    version,
    about = "C#, TypeScript and Python source navigation with exact source provenance",
    long_about = None
)]
struct Cli {
    /// Repository root to index or query; defaults to the current directory.
    #[arg(long, global = true, default_value = ".", help = None, long_help = None)]
    root: PathBuf,
    /// The subcommand to run.
    #[command(subcommand)]
    command: Commands,
}
/// The subcommands of `ingest-code`.
///
/// `Index` is the only one that writes; the rest read one snapshot and report
/// its freshness. Serves FR-9 and FR-10.
#[derive(Subcommand)]
enum Commands {
    /// Scans C#, TypeScript and Python Source Files and transactionally updates
    /// `.ingest-code/index.sqlite`.
    ///
    /// `--semantic` runs the helper of each Language that has one configured.
    /// Python has no helper. `--helper` is kept as the older
    /// spelling of `--csharp-helper`; giving both is an argument error rather
    /// than one silently winning. `--project`, `--configuration` and
    /// `--target-framework` stay C# options, and `--ts-project` names the
    /// TypeScript project. Serves FR-3 and FR-9.
    #[command(
        about = "Index C#, TypeScript and Python sources in .ingest-code/index.sqlite",
        long_about = None
    )]
    Index {
        /// Repository to index; overrides `--root` when given.
        #[arg(help = None, long_help = None)]
        location: Option<PathBuf>,
        /// Discard every cached record and reparse all files.
        #[arg(long, help = None, long_help = None)]
        rebuild: bool,
        /// Largest source chunk in bytes; at least four.
        #[arg(long, default_value_t = 8192, help = None, long_help = None)]
        max_chunk_bytes: usize,
        /// Index generated, vendor and build-output files that are skipped by default.
        #[arg(long, help = None, long_help = None)]
        include_generated: bool,
        /// Run semantic analysis by starting the helper of each Language that
        /// has one configured: the Roslyn helper for C# and the TypeScript
        /// helper for TypeScript. Off by default so that plain indexing never
        /// starts a helper process.
        #[arg(
            long,
            help = "Run configured C# and TypeScript helpers. Python remains syntax-only",
            long_help = None
        )]
        semantic: bool,
        #[arg(long, conflicts_with = "semantic", help = "Index syntax only (default)", long_help = None)]
        no_semantic: bool,
        /// Path to `IngestCode.Roslyn.dll`; the same as `--csharp-helper`.
        #[arg(long, conflicts_with = "csharp_helper", help = None, long_help = None)]
        helper: Option<PathBuf>,
        /// Path to `IngestCode.Roslyn.dll`, required for C# semantic analysis.
        #[arg(long, help = None, long_help = None)]
        csharp_helper: Option<PathBuf>,
        /// Path to the TypeScript helper entry file, run with `node`.
        #[arg(long, help = None, long_help = None)]
        ts_helper: Option<PathBuf>,
        /// C# project or solution path relative to the repository.
        #[arg(long, help = None, long_help = None)]
        project: Option<String>,
        /// TypeScript project (`tsconfig.json`) path relative to the repository.
        #[arg(long, help = None, long_help = None)]
        ts_project: Option<String>,
        /// MSBuild configuration passed to the helper.
        #[arg(long, default_value = "Debug", help = None, long_help = None)]
        configuration: String,
        /// One target framework to select in a multi-target project.
        #[arg(long, help = None, long_help = None)]
        target_framework: Option<String>,
        /// Seconds before the helper is killed and analysis reports `unavailable`.
        #[arg(long, default_value_t = 120, help = None, long_help = None)]
        semantic_timeout_seconds: u64,
    },
    /// Report index totals, settings and semantic analysis status.
    #[command(about = None, long_about = None)]
    Status,
    /// Find symbols by name or qualified name.
    #[command(about = None, long_about = None)]
    FindSymbol(Lookup),
    /// Like `FindSymbol`, restricted to methods.
    #[command(about = None, long_about = None)]
    FindMethod(Lookup),
    /// List the symbols of the index or of one file.
    #[command(about = None, long_about = None)]
    Outline {
        /// Restrict the outline to this repository-relative path.
        #[arg(long, help = None, long_help = None)]
        path: Option<String>,
        /// Page window.
        #[command(flatten)]
        page: Pagination,
    },
    /// Search symbol names and source text.
    #[command(about = None, long_about = None)]
    Search {
        /// Text to search for.
        #[arg(help = None, long_help = None)]
        query: String,
        /// Restrict the search to this repository-relative path.
        #[arg(long, help = None, long_help = None)]
        path: Option<String>,
        /// Page window.
        #[command(flatten)]
        page: Pagination,
    },
    /// Return a symbol's source and surrounding context within a token budget.
    #[command(about = None, long_about = None)]
    Context {
        /// Symbol selector.
        #[arg(help = None, long_help = None)]
        symbol: String,
        /// Disambiguate by repository-relative path.
        #[arg(long, help = None, long_help = None)]
        path: Option<String>,
        /// Disambiguate an overload by signature.
        #[arg(long, help = None, long_help = None)]
        signature: Option<String>,
        /// Approximate token budget for the returned context.
        #[arg(long, default_value_t = 4000, help = None, long_help = None)]
        budget: usize,
        /// Also include related declarations from semantic analysis.
        #[arg(long, help = None, long_help = None)]
        related: bool,
    },
    /// Semantic references to a symbol.
    #[command(about = None, long_about = None)]
    References(Related),
    /// Semantic callers of a symbol.
    #[command(about = None, long_about = None)]
    Callers(Related),
    /// Semantic callees of a symbol.
    #[command(about = None, long_about = None)]
    Callees(Related),
    /// Semantic implementations of an interface or overridable member.
    #[command(about = None, long_about = None)]
    Implementations(Related),
}
/// Arguments shared by `find-symbol` and `find-method`.
///
/// One struct serves both so the two commands cannot drift apart in the
/// filters they accept. Serves FR-9.
#[derive(Args)]
#[command(about = None, long_about = None)]
struct Lookup {
    /// Symbol name or qualified name.
    #[arg(help = None, long_help = None)]
    symbol: String,
    /// Restrict matches to this repository-relative path.
    #[arg(long, help = None, long_help = None)]
    path: Option<String>,
    /// Restrict matches to this signature.
    #[arg(long, help = None, long_help = None)]
    signature: Option<String>,
    /// Page window.
    #[command(flatten)]
    page: Pagination,
}
/// Offset and limit for paged results.
///
/// Every list command is paged so a large repository cannot produce an
/// unbounded response; the envelope reports totals so a caller can tell a
/// page was cut. Serves FR-10.
#[derive(Args)]
#[command(about = None, long_about = None)]
struct Pagination {
    /// Most items to return.
    #[arg(long, default_value_t = 50, help = None, long_help = None)]
    limit: usize,
    /// Items to skip before the page starts.
    #[arg(long, default_value_t = 0, help = None, long_help = None)]
    offset: usize,
}
/// Arguments shared by the relationship subcommands.
///
/// `references`, `callers`, `callees` and `implementations` differ only in
/// the direction they query, so they share one argument shape. Serves FR-9.
#[derive(Args)]
#[command(about = None, long_about = None)]
struct Related {
    /// Symbol selector.
    #[arg(help = None, long_help = None)]
    symbol: String,
    /// Page window.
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
/// from [`run`] prints a `CODE_INDEX_ERROR` object with exit code 1. Both
/// error objects carry [`RESPONSE_ENVELOPE_VERSION`] as `protocol_version`,
/// like every other response. Serves FR-10.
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
                &serde_json::json!({"protocol_version":RESPONSE_ENVELOPE_VERSION,"error":{"code":"INVALID_ARGUMENT","message":e.to_string()}}),
            );
            std::process::exit(2);
        }
    };
    if let Err(e) = run(cli).await {
        let _ = print(
            &serde_json::json!({"protocol_version":RESPONSE_ENVELOPE_VERSION,"error":{"code":"CODE_INDEX_ERROR","message":format!("{e:#}")}}),
        );
        std::process::exit(1);
    }
}
/// Dispatches one subcommand.
///
/// `index` is handled first because it is the only command that may run
/// without an existing index. After indexing it reloads the snapshot read-only
/// and prints that, so the response reflects exactly what was committed. Each
/// helper path is canonicalized here so the stored settings, and therefore the
/// cache key, do not depend on the working directory, and the helpers and
/// projects are stored keyed by Language. Every other command loads one
/// snapshot, whose freshness check runs before the query. `status` reports
/// one `analysis` block per Language that has Source Files, keyed by that
/// Language.
///
/// # Errors
///
/// Returns an error when indexing fails, no index exists, or a query fails.
/// Serves FR-3, FR-9 and FR-10.
async fn run(cli: Cli) -> Result<()> {
    if let Commands::Index {
        location,
        rebuild,
        max_chunk_bytes,
        include_generated,
        semantic,
        no_semantic,
        helper,
        csharp_helper,
        ts_helper,
        project,
        ts_project,
        configuration,
        target_framework,
        semantic_timeout_seconds,
    } = cli.command
    {
        let root = location.unwrap_or(cli.root);
        let canonical = |p: PathBuf| p.canonicalize().unwrap_or(p).to_string_lossy().to_string();
        let helpers = [
            (Language::Csharp, csharp_helper.or(helper)),
            (Language::Typescript, ts_helper),
        ]
        .into_iter()
        .filter_map(|(language, p)| Some((language, canonical(p?))))
        .collect();
        let projects = [
            (Language::Csharp, project),
            (Language::Typescript, ts_project),
        ]
        .into_iter()
        .filter_map(|(language, p)| Some((language, p?)))
        .collect();
        let settings = IndexSettings {
            max_chunk_bytes,
            include_generated,
            semantic: semantic && !no_semantic,
            helpers,
            projects,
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
        Commands::Status => {
            let analysis: serde_json::Map<_, _> = snapshot
                .language_analyses()
                .into_iter()
                .map(|(language, analysis)| {
                    (
                        language.as_str().to_string(),
                        serde_json::json!({
                        "status":analysis.status, "helper_version":analysis.helper_version,
                        "declarations_total":analysis.declarations.len(),
                        "relationships_total":analysis.relationships.len(),
                        "non_call_ranges_total":analysis.non_call_ranges.len() }),
                    )
                })
                .collect();
            print(&snapshot.repository_response(serde_json::json!({
                "files":snapshot.files.len(), "symbols":snapshot.symbols().len(), "settings":snapshot.state.settings,
                "analysis": analysis
            })))
        }
        Commands::FindSymbol(ref l) | Commands::FindMethod(ref l) => {
            print(&snapshot.response(snapshot.find(
                &l.symbol,
                matches!(cli.command, Commands::FindMethod(_)),
                l.path.as_deref(),
                l.signature.as_deref(),
                l.page.limit,
                l.page.offset,
            )))
        }
        Commands::Outline { path, page } => {
            print(&snapshot.response(snapshot.outline(path.as_deref(), page.limit, page.offset)))
        }
        Commands::Search { query, path, page } => print(&snapshot.response(snapshot.search(
            &query,
            path.as_deref(),
            page.limit,
            page.offset,
        )?)),
        Commands::Context {
            symbol,
            path,
            signature,
            budget,
            related,
        } => print(&snapshot.response(snapshot.context(
            &symbol,
            path.as_deref(),
            signature.as_deref(),
            budget,
            related,
        )?)),
        Commands::References(ref r)
        | Commands::Callers(ref r)
        | Commands::Callees(ref r)
        | Commands::Implementations(ref r) => {
            let direction = match cli.command {
                Commands::References(_) => "references",
                Commands::Callers(_) => "callers",
                Commands::Callees(_) => "callees",
                _ => "implementations",
            };
            print(&snapshot.response(snapshot.related(
                &r.symbol,
                direction,
                r.page.limit,
                r.page.offset,
            )?))
        }
        Commands::Index { .. } => unreachable!(),
    }
}
