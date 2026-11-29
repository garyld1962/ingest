use anyhow::Result;
use clap::{Args, Parser, Subcommand};
use ingest::code::{index::update_index, model::IndexSettings, query::Snapshot};
use serde::Serialize;
use std::path::PathBuf;

#[derive(Parser)]
#[command(
    name = "ingest-code",
    version,
    about = "C# source navigation with exact source provenance"
)]
struct Cli {
    #[arg(long, global = true, default_value = ".")]
    root: PathBuf,
    #[command(subcommand)]
    command: Commands,
}
#[derive(Subcommand)]
enum Commands {
    /// Scan C# files and transactionally update .ingest-code/index.sqlite.
    Index {
        location: Option<PathBuf>,
        #[arg(long)]
        rebuild: bool,
        #[arg(long, default_value_t = 8192)]
        max_chunk_bytes: usize,
        #[arg(long)]
        include_generated: bool,
        /// Explicitly load projects through Roslyn/MSBuild design-time evaluation.
        #[arg(long)]
        semantic: bool,
        #[arg(long)]
        helper: Option<PathBuf>,
        #[arg(long)]
        project: Option<String>,
        #[arg(long, default_value = "Debug")]
        configuration: String,
        #[arg(long)]
        target_framework: Option<String>,
        #[arg(long, default_value_t = 120)]
        semantic_timeout_seconds: u64,
    },
    Status,
    FindSymbol(Lookup),
    FindMethod(Lookup),
    Outline {
        #[arg(long)]
        path: Option<String>,
        #[command(flatten)]
        page: Pagination,
    },
    Search {
        query: String,
        #[arg(long)]
        path: Option<String>,
        #[command(flatten)]
        page: Pagination,
    },
    Context {
        symbol: String,
        #[arg(long)]
        path: Option<String>,
        #[arg(long)]
        signature: Option<String>,
        #[arg(long, default_value_t = 4000)]
        budget: usize,
        #[arg(long)]
        related: bool,
    },
    References(Related),
    Callers(Related),
    Callees(Related),
    Implementations(Related),
}
#[derive(Args)]
struct Lookup {
    symbol: String,
    #[arg(long)]
    path: Option<String>,
    #[arg(long)]
    signature: Option<String>,
    #[command(flatten)]
    page: Pagination,
}
#[derive(Args)]
struct Pagination {
    #[arg(long, default_value_t = 50)]
    limit: usize,
    #[arg(long, default_value_t = 0)]
    offset: usize,
}
#[derive(Args)]
struct Related {
    symbol: String,
    #[command(flatten)]
    page: Pagination,
}
fn print<T: Serialize>(value: &T) -> Result<()> {
    println!("{}", serde_json::to_string_pretty(value)?);
    Ok(())
}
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
