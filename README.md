# ingest

For C# source navigation, see [ingest-code](docs/ingest-code.md). The separate
command shares this library and adds exact symbol lookup and optional Roslyn analysis.

[![CI](https://github.com/garyld1962/ingest/actions/workflows/ci.yml/badge.svg)](https://github.com/garyld1962/ingest/actions/workflows/ci.yml)

Rust CLI that aggregates a file corpus (Markdown, plain text, PDF, DOCX) for
LLM consumption with provenance tracking. Point it at a directory, ask
questions, get sourced answers with citations — or retrieve raw chunks as JSON
for an agent to synthesize on its side.

Embeddings are stored in SQLite with [sqlite-vec](https://github.com/asg017/sqlite-vec)
for ANN search. Incremental re-embedding is driven by a Merkle tree over file
content hashes, so unchanged files are never re-embedded. Extracted PDF/DOCX
text is cached by content hash under `.ingest/extracted/`.

## Quick start

```bash
# Prereq: an Ollama instance with an embedding model (and an LLM for synthesis)
ollama pull mxbai-embed-large
ollama pull qwen3:14b

cargo build --release

# Index a corpus — DB lands at <corpus>/.ingest/db.sqlite
ingest init /path/to/corpus

# Ask a question (from inside the corpus, or pass --db)
cd /path/to/corpus
ingest query "what does this say about X?"
```

## Commands

| Command | What it does |
|---------|--------------|
| `init <location>` | Index a folder. Creates `<location>/.ingest/{db.sqlite, merkle.json, extracted/}`. Re-running only embeds changed files. `--rebuild` starts from scratch (required when switching embedding models, and migrates legacy v1 DBs). |
| `query [QUERY]` | Answer questions against an existing index. Single positional question or `--questions <file>` (markdown numbered/bulleted list). Auto-locates `./.ingest/db.sqlite`, or pass `--db`. `--format json` for structured output. |
| `query --retrieve-only --format json` | Return top-K retrieved chunks per question as JSON with no LLM call — the agent-facing path. Output is an array (per question) of arrays of `{id, source_file, chunk_index, content, token_count, similarity}`. |
| `run <location>` | One-shot: ingest and answer questions without a persistent index. `--strategy auto\|pack\|map-reduce\|rag`. |
| `pack <location>` | Concatenate the corpus into a single provenance-annotated document. No LLM calls. |
| `stats <location>` | Token count and file inventory. |
| `embed <location> --db <path>` | Like `init` but with an explicit DB path. Prefer `init`. |

## Configuration

All via environment variables:

| Variable | Default | Purpose |
|----------|---------|---------|
| `EMBEDDING_URL` | `http://localhost:11434` | Ollama-compatible embedding endpoint |
| `LLM_URL` | `http://localhost:11434` | Ollama-compatible generation endpoint |
| `EMBEDDING_MODEL` | `mxbai-embed-large` | Embedding model name |
| `LLM_MODEL` | `qwen3:14b` | Generation model name |
| `EMBEDDING_PROVIDER` / `LLM_PROVIDER` | `ollama` | Set to `github` for GitHub Models (needs `GITHUB_TOKEN`; defaults switch to `text-embedding-3-small` / `gpt-4o`) |
| `MAX_CONTEXT_TOKENS` | `80000` | Context budget for strategy selection |

## Output

Synthesized answers (markdown or JSON) carry per-question confidence
(`High` / `Supported` / `Conflicted` / `Inferred` / `Gap`), citations with
source-file provenance, and a coverage summary. Per-question and per-chunk
failures are isolated: a dead LLM mid-batch yields `Gap` answers with an error
in `verification_note`, partial results, and exit code 0.

## Development

```bash
cargo test          # 101 tests — unit + integration, mock providers, no network
cargo clippy
```

Adversarial review records for the Rust source live in [`docs/code-reviews/`](docs/code-reviews/).

## License

MIT
