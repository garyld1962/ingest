# Adversarial Review

- **Date:** 2026-03-28 21:33
- **Scope:** `Cargo.toml`, `src/**/*.rs`, and `tests/**/*.rs`
- **Lenses:** Skeptic, Architect, Minimalist

## Intent
Review the Rust ingest pipeline that walks a corpus, chooses a processing strategy (`pack`, `map-reduce`, or `rag`), calls local LLM/embedding services, and emits answers with provenance.

## Verdict: CONTESTED
The core structure is solid, but the current Rust scope has one high-severity test reliability defect and several medium-severity correctness gaps in chunking and provenance handling.

## Findings
- **[high]** The test suite is nondeterministic because the config tests mutate process-global environment variables without any serialization, and `cargo test -q` already fails in the default parallel run (`tests/unit_tests.rs:587-614`).
  - Lens: Skeptic
  - Evidence: `test_config_defaults` removes `LLM_*` variables while `test_config_env_override` sets them, both via `std::env::{set_var, remove_var}` in the same test binary. A normal `cargo test -q` run failed with `left: "qwen3:14b" right: "llama3"` at `tests/unit_tests.rs:609`, while rerunning the unit tests with `--test-threads=1` passed. That means the suite can fail or pass depending on scheduling rather than code changes.
  - Recommendation: Serialize env-mutating tests with a shared lock or `serial_test`, or refactor `Config::load` behind a helper that accepts an injected environment map so tests do not mutate global state.

- **[medium]** `chunk_text` can emit chunks larger than the requested limit when a single line exceeds `max_chars`, which defeats the chunking contract and can push downstream prompts over the intended context budget (`src/tokens.rs:37-49`).
  - Lens: Skeptic
  - Evidence: In the oversized-paragraph branch, the code flushes `current` when adding a line would overflow, but it then unconditionally appends the full line to an empty buffer. If a single line is itself longer than `max_chars`, the resulting chunk is still oversized. That flows directly into `mapreduce::build_chunks`, which assumes `chunk_text` respects the provided limit.
  - Recommendation: Split oversized lines further on character or token boundaries, or explicitly reject them with a surfaced error instead of emitting an over-budget chunk.

- **[medium]** The pack strategy’s no-question path returns an empty answer set even though the code comment says it should return the packed corpus, so `run --strategy pack` without `--questions` succeeds with a mostly empty report instead of useful output or a clear error (`src/strategy/pack.rs:14-29`, `src/main.rs:124-135`).
  - Lens: Architect
  - Evidence: `main.rs` passes `vec![]` when no questions file is provided, and `pack::execute` treats that as success by returning `answers: vec![]`. The comment at `src/strategy/pack.rs:15` says “return the packed corpus as a single answer,” but no answer is actually produced. This leaves the user with a successful command and no substantive result.
  - Recommendation: Either fail fast when `run` has no questions, or actually return the packed corpus in the result so the no-question path matches its documented behavior.

- **[medium]** The provenance layer is weakened in the retrieval paths because citations are built from model-generated answer text instead of actual source excerpts, which means the reported hashes and excerpts do not reliably point back to source material (`src/strategy/rag.rs:97-102`, `src/strategy/mapreduce.rs:174-176`, `src/strategy/mapreduce.rs:188-203`, `src/provenance.rs:40-49`, `src/output.rs:52-58`).
  - Lens: Architect
  - Evidence: In `rag.rs`, citations are created with `Citation::new(source, &answer_text)`, so the hash is of the generated answer, not quoted evidence. In `mapreduce.rs`, the prompt explicitly asks for `SOURCE_EXCERPT`, but the parser ignores that field and hashes the extracted answer content instead. The output renderer then presents these values under `Sources` as if they were source-backed excerpts.
  - Recommendation: Parse and store real source excerpts in the retrieval paths, and only hash/render actual quoted evidence rather than generated summaries.

## Strengths
- The codebase is cleanly decomposed into walking, token estimation, strategies, storage, output, and verification modules, which keeps responsibilities understandable (`src/lib.rs:1-10`, `src/strategy/mod.rs:1-44`).
- Error handling is generally strong and contextualized with `anyhow::Context`, especially around filesystem and HTTP boundaries (`src/walk.rs:14-20`, `src/store/mod.rs:13-22`, `src/llm/mod.rs:69-87`, `src/llm/mod.rs:100-119`).
- The map-reduce path includes an explicit verification phase, which is a thoughtful safeguard against merge-time distortion in LLM-generated answers (`src/strategy/mapreduce.rs:71-79`, `src/verify.rs:8-62`).

## Coverage Notes
Reviewed all Rust source under `src/`, the Rust tests under `tests/`, and `Cargo.toml`. I validated baseline behavior with `cargo test -q`, which failed once in the default parallel run due to the env-related test issue, and then passed when the unit test binary was rerun serially with `--test-threads=1`. I did not review the Copilot prompt/skill assets in this pass.

## Lead Judgment
- Accept finding 1: this is a real blocker for reliable validation because the default test run is flaky today.
- Accept finding 2: the chunker does not consistently enforce its advertised size bound, which can break strategy assumptions downstream.
- Accept finding 3: the pack no-question path is behaviorally inconsistent and currently succeeds without returning useful data.
- Accept finding 4: provenance is materially weaker than advertised in the retrieval paths because citations are not tied to actual evidence excerpts.
