# Adversarial Review

- **Date:** 2026-03-28 21:51
- **Scope:** Post-fix review of `Cargo.toml`, `src/**/*.rs`, and `tests/**/*.rs`
- **Lenses:** Skeptic, Architect, Minimalist

## Intent
Review the Rust ingest pipeline as a corpus-to-answer system for LLM use: ingest files, choose an execution strategy, answer questions against the corpus, and preserve meaningful provenance for the resulting answers.

## Verdict: CONTESTED
The recent fixes materially improved reliability, and the test suite now passes cleanly, but the largest-corpus path still does not fully deliver on the stated use case because the RAG flow is not actually bounded at retrieval time.

## Findings
- **[high]** The RAG path is still not scale-safe for the use case it is supposed to handle: auto-selection sends the largest corpora to RAG, but indexing is document-level and prompt assembly is unbounded, so a few large retrieved files can still overflow the model context (`src/strategy/mod.rs:18-26`, `src/store/mod.rs:125-145`, `src/strategy/rag.rs:31-32`, `src/strategy/rag.rs:54-83`).
  - Lens: Architect
  - Evidence: `auto_select` chooses `Rag` for corpora above `500_000` tokens. But `embed_corpus` stores each entire document as one row with `chunk_index` effectively fixed at `0`, and `rag::execute` concatenates the full content of the top 10 retrieved results into `context` before generating. There is no token-budget check on that assembled retrieval context. In practice, this means the strategy chosen for the biggest corpora can still build oversized prompts and fail for exactly the workloads it is meant to rescue.
  - Recommendation: Index chunked content for RAG, store real chunk boundaries, and apply a retrieval-time token budget before building the answer prompt.

- **[medium]** The RAG retrieval path can still panic if the embedding service returns non-finite values, because similarity ranking sorts with `partial_cmp(...).unwrap()` on floating-point results (`src/store/mod.rs:94-109`, `src/store/mod.rs:155-175`).
  - Lens: Skeptic
  - Evidence: `cosine_similarity` guards empty and zero-norm vectors, but it does not sanitize `NaN` or `inf` values coming from embeddings. If either query or stored embeddings contain a non-finite component, `similarity` can become `NaN`, and `partial_cmp` then returns `None`, causing the `unwrap()` in `find_similar` to panic and abort the run.
  - Recommendation: Reject or normalize non-finite embeddings before storage/use, and sort with a non-panicking fallback such as explicit `is_finite` handling or `total_cmp` on sanitized values.

- **[medium]** Strategy selection and chunk sizing still rely on a rough `chars / 4` heuristic even though the codebase declares `tiktoken-rs`, so the tool can make materially wrong decisions about when to pack, chunk, or warn (`Cargo.toml:28-29`, `src/tokens.rs:3-10`, `src/strategy/mod.rs:18-26`, `src/main.rs:106-123`, `src/main.rs:159-173`).
  - Lens: Skeptic
  - Evidence: `tiktoken-rs` is present in `Cargo.toml` but unused in the Rust code. The app’s key control flow depends on estimated token counts: strategy auto-selection, pack warnings, chunk sizing, and stats reporting. For code-heavy or mixed-format corpora, the heuristic can be far enough off to choose `pack` when the real context would overflow, or to understate chunk sizes and retrieval pressure.
  - Recommendation: Use a real tokenizer for the active model family when making strategy and chunking decisions, or clearly separate “rough estimate” from “enforced limit” and avoid basing hard behavior on the heuristic.

## What is missing or what should be here that isn't
- **Reusable retrieval workflow.** The CLI has an `embed` command that writes a SQLite database (`src/main.rs:58-67`, `src/main.rs:182-192`), but `run`/`rag` does not consume that database; it always builds a fresh in-memory index (`src/strategy/rag.rs:21-27`). For this use case, a durable “embed once, query many times” path is a major missing capability.
- **Source-location-grade provenance.** `Citation` carries `source_file`, `excerpt`, and a short hash, but no line range, byte span, or source document version (`src/provenance.rs:31-50`). For a tool that advertises provenance tracking, users should be able to jump back to exact evidence, not just a file plus free-text excerpt.
- **Partial-failure isolation.** A single failed LLM call still fails the whole run instead of preserving successful answers and marking only the failed question/chunk as unresolved (`src/strategy/pack.rs:57-60`, `src/strategy/mapreduce.rs:40-41`, `src/strategy/mapreduce.rs:67-77`, `src/strategy/rag.rs:84-123`). For long question sets and large corpora, this is a major operational gap because one transient model failure should not invalidate the rest of the analysis.

## Strengths
- The env/config race was fixed cleanly by introducing `Config::load_from` and `Config::from_map`, which removed the flaky test behavior without complicating production code (`src/config.rs:14-66`, `tests/unit_tests.rs:602-634`).
- The chunker now handles oversized lines explicitly instead of silently producing runaway chunks, which closes one of the most obvious context-budget bugs in the earlier review (`src/tokens.rs:36-60`).
- The `run` command now fails fast when questions are missing and pushes raw-corpus use to `ingest pack`, which makes the CLI behavior much less misleading (`src/main.rs:124-139`, `src/strategy/pack.rs:14-16`).
- The LLM client now has timeouts and retry/backoff behavior, which is much better aligned with long-running local inference calls than the previous single-shot requests (`src/llm/mod.rs:48-150`).

## Coverage Notes
Validated the updated Rust scope with `cargo test -q`, which passed: `6 + 0 + 51 + 0` tests. I manually re-checked the previously flagged hotspots (`config`, `tokens`, `pack`, `mapreduce`, `rag`, `store`, `llm`) and focused this pass on whether the current design now matches the intended corpus-ingest/provenance use case.

## Lead Judgment
- Reject the earlier test-flakiness finding: the env-var race is fixed and the suite now passes in the default run.
- Reject the earlier pack-without-questions finding: the CLI now errors clearly instead of succeeding with an empty result.
- Accept the RAG scale finding: this remains the biggest mismatch between the implementation and the stated purpose of the tool.
- Accept the non-finite similarity finding: it is a real remaining crash path in the retrieval stack and should be hardened.
- Accept the token-accounting finding as medium: it is not guaranteed to fail every run, but it still influences core strategy behavior in a way that can be materially wrong for real corpora.
