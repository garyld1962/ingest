---
slug: ingest-code-typescript-m1
source_prd: docs/prds/ingest-code-typescript/AERS.md
intent: Bring the repository to a clean baseline by passing the format and strict-lint checks, tracking the delivery contract, recording the three founding decisions, and documenting the code-navigation sources, with no behaviour change.
type: refactor
readiness:
  verdict: Ready
  prd_sha: 3abd16dfc9510e978025b10149d58b5f7485025986fcfad0aace258a05266963
  structural: 0
  ontology: Ready
  composite: 0
  gaps: []
---

# ingest-code clean baseline (Milestone 1 of ingest-code TypeScript support)

**Source:** docs/prds/ingest-code-typescript/AERS.md and its sibling PRD.md. This plan covers FR-1 and FR-2 only (Milestone 1). FR-3 to FR-10 belong to later plans, drafted after this one merges.

## Closed Decisions

- Documentation: every agent that writes or fixes code in this plan writes its Documentation Comments with that code, to the Documentation Standard for the file's language, and those comments are planned work (Gary Davidson, 2026-11-29).
- Coverage: this plan delivers Milestone 1 only, because the AERS requires Milestone 1 to merge before Milestone 2 starts.
- Commands: until `helpers/ingest-code-ts/` exists, runs use the Rust and .NET parts of the `CLAUDE.md` lint, build and test commands, as the AERS Tooling Assumptions state.
- Default branch: `master` is the default branch and `CLAUDE.md` is corrected to say so.
- Behaviour: no task changes document-extraction behaviour, `IngestCode.Roslyn` output, the Helper Protocol, or any C# Symbol id, logical identity or Chunk id.
- Characterization: the existing Rust tests (`tests/unit_tests.rs`, `tests/real_documents.rs`, `tests/code_*.rs`) and the 8 .NET tests are the characterization suite and must pass after every task.
- Formatting: formatting lands as one commit that contains only `cargo fmt --all` output, and lint fixes land in a separate commit.
- Lint scope: strict Clippy currently reports five warnings, at `src/markdown.rs:29`, `src/merkle.rs:45`, `src/output.rs:17`, `src/output.rs:18` and `src/walk.rs:62`, and only those are fixed.
- Inferred mark: reasoning added to code the documenting agent did not write starts with the literal `[inferred]`.
- Citations: Documentation Comments cite requirements as `Serves FR-<n>` using the FR numbers in docs/prds/ingest-code-typescript/PRD.md, and cite a decision record by its repository path where one applies.
- Decision records: the three records follow `_internal/decision-record` and live under `docs/decisions/ingest-code-typescript-m1/`, with `docs/decisions/INDEX.md` and `docs/decisions/index.json`.
- Decision record sources: the records take their reasoning from `docs/plans/ingest-code-csharp.md`, `docs/ingest-code.md` and the code at `34caf0c`, and mark any reasoning not stated there as `[inferred]`.
- Execution order: tasks run one at a time, because a fresh worktree lacks the restored .NET assets that the build command needs.
- Accepted risk: `AR-PDF-PAGE-MARKERS` stays as it is and the ignored PDF page-marker test is not touched.
- Module declarations: a `pub mod` line in a touched file whose module file was left untouched gets an `[inferred]` Documentation Comment on the declaration itself, which resolves the Task 10 question about `pub mod github;` in `src/llm/mod.rs` raised by run ingest-code-typescript-m1--20261129T165259Z.
- Out of scope: CI changes, golden C# id capture, TypeScript code and the `helpers/ingest-code-ts/` scaffold belong to later plans.

## Open Decisions

- None block this plan; the three open engineering decisions in the AERS (the FR-7 repository, language attribution of shared envelope lists, and the TypeScript extractor location) are settled when the Milestone 2 and Milestone 3 plans are drafted.

## Task 1: Track the delivery contract and record the three founding decisions

```yaml
depends_on: []
write_scope:
  - CLAUDE.md
  - docs/decisions/**
milestone_end: false
```

`CLAUDE.md` exists at the repository root but is untracked. Change its `default_branch: main` line to `default_branch: master`, change nothing else in it, and add it to git.

Write three decision records under `docs/decisions/ingest-code-typescript-m1/`, each with the frontmatter and the six body sections that `.claude/skills/_internal/decision-record/SKILL.md` requires:

- `0001-separate-code-index.md` — code navigation uses its own Code Index at `.ingest-code/index.sqlite`, separate from the document store, so source bytes never pass through Markdown cleanup.
- `0002-content-hash-freshness.md` — Source File freshness compares SHA-256 hashes of raw bytes, not modification times.
- `0003-out-of-process-helper-protocol.md` — semantic analysis runs in a separate helper process that exchanges versioned JSON over stdin and stdout, so syntax indexing never depends on a compiler toolchain.

Create `docs/decisions/INDEX.md` (file globs to decision ids, one line per record naming its subject) and `docs/decisions/index.json` (the machine-readable list in the same schema).

**Acceptance:**
- `git ls-files --error-unmatch CLAUDE.md` exits 0
- `grep -qx 'default_branch: master' CLAUDE.md` exits 0
- `test -f docs/decisions/ingest-code-typescript-m1/0001-separate-code-index.md` exits 0
- `test -f docs/decisions/ingest-code-typescript-m1/0002-content-hash-freshness.md` exits 0
- `test -f docs/decisions/ingest-code-typescript-m1/0003-out-of-process-helper-protocol.md` exits 0
- `sh -c 'for f in docs/decisions/ingest-code-typescript-m1/*.md; do for s in Context Decision Reasoning "Rejected alternatives" Consequences "Revisit if"; do grep -q "$s" "$f" || exit 1; done; done'` exits 0
- `sh -c 'grep -qi "code index" docs/decisions/INDEX.md && grep -qi "content-hash" docs/decisions/INDEX.md && grep -qi "helper protocol" docs/decisions/INDEX.md'` exits 0
- `python3 -c 'import json; d = json.load(open("docs/decisions/index.json")); assert len(d) == 3'` exits 0

## Task 2: Format the whole crate with cargo fmt in one mechanical commit

```yaml
depends_on: [1]
write_scope:
  - src/**
  - tests/**
milestone_end: false
```

Run `cargo fmt --all` and commit exactly what it produces, with no hand edits and no other files in the commit. The format check currently reports differences in 16 files under `src/` and in `tests/unit_tests.rs`. Documentation Comments for these files are written in Task 8, not here, so this commit stays mechanical.

**Acceptance:**
- `cargo fmt --all -- --check` exits 0
- `sh -c 'c=$(git log --format=%H -F --grep="Task 2 from docs/plans/ingest-code-typescript-m1.md" | tail -1); test -n "$c" || exit 1; d=$(mktemp -d); git worktree add -q --detach "$d" "$c^" || exit 1; (cd "$d" && cargo fmt --all && git add -A && test "$(git write-tree)" = "$(git rev-parse "$c^{tree}")"); r=$?; git worktree remove --force "$d"; exit $r'` exits 0
- `git diff --quiet 34caf0c -- tests/real_documents.rs tests/fixtures` exits 0
- `cargo test --locked --test unit_tests --test real_documents` exits 0

## Task 3: Fix the five strict Clippy warnings

```yaml
depends_on: [2]
write_scope:
  - src/markdown.rs
  - src/merkle.rs
  - src/output.rs
  - src/walk.rs
milestone_end: false
```

Fix the warnings named in the Lint scope decision with the smallest change that keeps behaviour identical: return the expression directly in `src/markdown.rs`, use the simpler form Clippy suggests for the two `map_or` calls, and replace the two needless `format!` calls in `src/output.rs`. Write Documentation Comments for the items you edit, marked `[inferred]`.

**Acceptance:**
- `cargo clippy --locked --all-targets -- -D warnings` exits 0
- `cargo fmt --all -- --check` exits 0
- `git diff --quiet 34caf0c -- tests/real_documents.rs tests/fixtures` exits 0
- `cargo test --locked --test unit_tests --test real_documents` exits 0

## Task 4: Document the code-navigation records and store

```yaml
depends_on: [3]
write_scope:
  - src/code/mod.rs
  - src/code/model.rs
  - src/code/store.rs
milestone_end: false
```

Add Documentation Comments to `src/code/mod.rs`, `src/code/model.rs` and `src/code/store.rs` to the Rust Documentation Standard (`.claude/skills/domain-review/standards/rust.md`): a `//!` comment on each module, and a `///` comment on every struct, field, enum, variant, constant, function and method. Each module and type comment gives the design reasoning, invariants and failure modes, and cites `Serves FR-<n>` and the decision record it rests on. Change comments only; no code token changes.

**Acceptance:**
- `sh -c 'for f in src/code/mod.rs src/code/model.rs src/code/store.rs; do head -1 "$f" | grep -q "^//!" || exit 1; grep -Eq "Serves FR-[0-9]+" "$f" || exit 1; done'` exits 0
- `grep -q 'docs/decisions/ingest-code-typescript-m1/' src/code/store.rs` exits 0
- `cargo fmt --all -- --check` exits 0
- `cargo test --locked --test code_syntax --test code_index --test code_cli` exits 0

## Task 5: Document the C# syntax extractor

```yaml
depends_on: [4]
write_scope:
  - src/code/syntax.rs
milestone_end: false
```

Add Documentation Comments to `src/code/syntax.rs` to the Rust Documentation Standard, covering the module, every function and every nested item. Explain why Symbol ids, logical identities and Chunk ids are built the way they are and why Chunk text is never normalized. Change comments only; no code token changes.

**Acceptance:**
- `sh -c 'head -1 src/code/syntax.rs | grep -q "^//!" && grep -Eq "Serves FR-[0-9]+" src/code/syntax.rs'` exits 0
- `cargo fmt --all -- --check` exits 0
- `cargo test --locked --test code_syntax --test code_index` exits 0

## Task 6: Document the query layer

```yaml
depends_on: [5]
write_scope:
  - src/code/query.rs
milestone_end: false
```

Add Documentation Comments to `src/code/query.rs` to the Rust Documentation Standard, covering the module, every type, field, function and method. Explain the response envelope, the selection and pagination rules, and how the context budget is enforced. Change comments only; no code token changes.

**Acceptance:**
- `sh -c 'head -1 src/code/query.rs | grep -q "^//!" && grep -Eq "Serves FR-[0-9]+" src/code/query.rs'` exits 0
- `cargo fmt --all -- --check` exits 0
- `cargo test --locked --test code_cli --test code_index` exits 0

## Task 7: Document indexing, scanning, the helper adapter and the CLI

```yaml
depends_on: [6]
write_scope:
  - src/code/index.rs
  - src/code/scan.rs
  - src/code/semantic.rs
  - src/bin/ingest-code.rs
milestone_end: false
```

Add Documentation Comments to `src/code/index.rs`, `src/code/scan.rs`, `src/code/semantic.rs` and `src/bin/ingest-code.rs` to the Rust Documentation Standard. Explain cache reuse and invalidation, the refusal to commit when inputs change during indexing, generated-file exclusion, the helper's timeout and output cap, and why a helper failure becomes `unavailable` instead of an error. Cite the three decision records where they apply. Change comments only; no code token changes.

**Acceptance:**
- `sh -c 'for f in src/code/index.rs src/code/scan.rs src/code/semantic.rs src/bin/ingest-code.rs; do head -1 "$f" | grep -q "^//!" || exit 1; grep -Eq "Serves FR-[0-9]+" "$f" || exit 1; done'` exits 0
- `grep -q 'docs/decisions/ingest-code-typescript-m1/0002-content-hash-freshness.md' src/code/scan.rs` exits 0
- `grep -q 'docs/decisions/ingest-code-typescript-m1/0003-out-of-process-helper-protocol.md' src/code/semantic.rs` exits 0
- `cargo fmt --all -- --check` exits 0
- `cargo test --locked --test code_semantic --test code_index --test code_cli` exits 0

## Task 8: Document the document-pipeline files this work touched

```yaml
depends_on: [7]
write_scope:
  - src/config.rs
  - src/main.rs
  - src/markdown.rs
  - src/merkle.rs
  - src/output.rs
  - src/tokens.rs
  - src/walk.rs
  - src/extract/**
  - src/llm/**
  - src/store/**
  - src/strategy/**
milestone_end: false
```

FR-2 extends to every `src/` file this work touches. For each file under `src/` that differs from `34caf0c` and is outside `src/code/` and `src/bin/ingest-code.rs`, add Documentation Comments to the Rust Documentation Standard. This code predates any decision record, so every piece of reasoning starts with `[inferred]`. Do not edit a file that Tasks 2 and 3 left unchanged. Change comments only; no code token changes.

**Acceptance:**
- `sh -c 'for f in $(git diff --name-only 34caf0c -- src ":(exclude)src/code" ":(exclude)src/bin/ingest-code.rs"); do grep -q "\[inferred\]" "$f" || exit 1; head -1 "$f" | grep -q "^//!" || exit 1; done'` exits 0
- `cargo fmt --all -- --check` exits 0
- `cargo clippy --locked --all-targets -- -D warnings` exits 0
- `git diff --quiet 34caf0c -- tests/real_documents.rs tests/fixtures` exits 0
- `cargo test --locked --test unit_tests --test real_documents` exits 0

## Task 9: Document the Roslyn helper

```yaml
depends_on: [8]
write_scope:
  - helpers/IngestCode.Roslyn/Program.cs
milestone_end: false
```

Add `/// <summary>` Documentation Comments to every type and member in `helpers/IngestCode.Roslyn/Program.cs`, to the C# Documentation Standard (`.claude/skills/domain-review/standards/csharp.md`). Explain the byte-offset conversion and byte-order-mark handling, why an externally bound target counts as resolved, and what makes a Project incomplete. Cite `Serves FR-<n>` and the helper-protocol decision record. Change comments only: the helper's JSON output and `HelperVersion` string stay identical.

**Acceptance:**
- `grep -Eq 'Serves FR-[0-9]+' helpers/IngestCode.Roslyn/Program.cs` exits 0
- `grep -q 'docs/decisions/ingest-code-typescript-m1/0003-out-of-process-helper-protocol.md' helpers/IngestCode.Roslyn/Program.cs` exits 0
- `grep -q 'roslyn-helper-v2/5.0.0' helpers/IngestCode.Roslyn/Program.cs` exits 0
- `dotnet build helpers/IngestCode.Roslyn/IngestCode.Roslyn.csproj --no-restore -warnaserror` exits 0
- `dotnet test helpers/IngestCode.Roslyn.Tests/IngestCode.Roslyn.Tests.csproj --no-restore` exits 0

## Task 10: Enforce documentation in src/code and trace Milestone 1 acceptance

```yaml
depends_on: [9]
write_scope:
  - src/code/mod.rs
  - src/llm/mod.rs
  - docs/prds/ingest-code-typescript/PRD.md
milestone_end: true
```

Add a `///` Documentation Comment that starts with `[inferred]` directly above `pub mod github;` in `src/llm/mod.rs`, saying what the module provides and citing `Serves FR-<n>`; change nothing else in that file.

Add `#![warn(missing_docs)]` to `src/code/mod.rs` so the strict lint command rejects an undocumented public item in the code-navigation module from now on. Then run every check below, and tick the seven Milestone 1 checkboxes in `docs/prds/ingest-code-typescript/PRD.md` § Acceptance Criteria, changing `- [ ]` to `- [x]` only for a criterion whose check passed. Leave the Milestone 2 and Milestone 3 checkboxes unticked.

**Acceptance:**
- `grep -q 'warn(missing_docs)' src/code/mod.rs` exits 0
- `sh -c 'grep -B1 "^pub mod github;" src/llm/mod.rs | head -1 | grep -q "^///"'` exits 0
- `cargo fmt --all -- --check` exits 0
- `cargo clippy --locked --all-targets -- -D warnings` exits 0
- `dotnet build helpers/IngestCode.Roslyn/IngestCode.Roslyn.csproj --no-restore -warnaserror` exits 0
- `cargo build --locked --bins` exits 0
- `sh -c 'INGEST_CODE_ROSLYN_HELPER="$PWD/helpers/IngestCode.Roslyn/bin/Debug/net10.0/IngestCode.Roslyn.dll" cargo test --locked'` exits 0
- `dotnet test helpers/IngestCode.Roslyn.Tests/IngestCode.Roslyn.Tests.csproj --no-restore` exits 0
- `./target/debug/ingest --version` exits 0
- `./target/debug/ingest-code --version` exits 0
- `git diff --quiet 34caf0c -- tests/real_documents.rs tests/fixtures helpers/IngestCode.Roslyn/IngestCode.Roslyn.csproj helpers/IngestCode.Roslyn.Tests` exits 0
- `git ls-files --error-unmatch CLAUDE.md docs/decisions/INDEX.md` exits 0
- `grep -qx 'default_branch: master' CLAUDE.md` exits 0
- `sh -c 'for f in src/code/*.rs src/bin/ingest-code.rs helpers/IngestCode.Roslyn/Program.cs; do grep -Eq "Serves FR-[0-9]+" "$f" || exit 1; done'` exits 0
- `sh -c 'test "$(sed -n "/^Milestone 1$/,/^Milestone 2$/p" docs/prds/ingest-code-typescript/PRD.md | grep -c "^- \[x\]")" = 7'` exits 0
- `sh -c 'test "$(sed -n "/^Milestone 2$/,\$p" docs/prds/ingest-code-typescript/PRD.md | grep -c "^- \[x\]")" = 0'` exits 0
