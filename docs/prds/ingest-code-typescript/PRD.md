# PRD: ingest-code paradigm alignment and TypeScript support

Date: 2026-11-29
Status: draft
Owner: Gary Davidson
Mode: feature
Thesis: ingest-code gives developers and governed AI coding agents exact, provenance-backed source navigation across C# and TypeScript, using deterministic syntax indexing plus optional out-of-process compiler helpers, with no embeddings, LLM or network.
Siblings: ./AERS.md · ./ONTOLOGY.md · ./UBIQUITOUS_LANGUAGE.md
Seed: ./seed.md

## Summary

`ingest-code` indexes C# source and answers exact navigation queries as JSON.
This release does two things in order. First it brings the repository to a
clean baseline: formatting and lint checks pass, the architectural decisions
are written down, and code comments explain why the code is the way it is.
Then it makes the indexer language-keyed and adds TypeScript, including an
optional compiler helper that resolves calls, references and implementations.
A repository holding both C# and TypeScript is indexed into one store, and
each language reports its own analysis status.

## Problem and Outcome

- Current pain: `ingest-code` only understands C#. Its code hardcodes C#
  assumptions (`parse_csharp`, `is_cs`, one helper path, one parser version
  string), so a second language cannot be added without restructuring. The
  repository also fails its own format and strict-lint checks, has no
  `CLAUDE.md` delivery contract in git, and has no decision records.
- Affected users: developers and AI coding agents working in TypeScript or
  mixed C# and TypeScript repositories; contributors and agents working on
  this repository.
- Desired outcome: the same exact, byte-accurate navigation for TypeScript
  that C# has today, in the same index, with the repository passing every
  check its delivery contract names.
- Success signal: the lint, build and test commands in `CLAUDE.md` all pass;
  a pinned public multi-package TypeScript repository indexes with zero
  unresolved internal relationships and context responses within budget; all
  existing C# behaviour tests still pass.

## Thesis and UoD Boundary

Thesis: ingest-code gives developers and governed AI coding agents exact,
provenance-backed source navigation across C# and TypeScript, using
deterministic syntax indexing plus optional out-of-process compiler helpers,
with no embeddings, LLM or network.

Representable this release:
- C# (.cs) and TypeScript (.ts, .tsx, .mts, .cts) source files in one repository
- Their symbols, chunks and imports
- Syntax-candidate and compiler-resolved relationships
- Byte ranges and non-call ranges
- Semantic analysis status for each language
- Index freshness and provenance

Not representable this release:
- .js and .jsx files
- Any other language
- Declarations inside `node_modules` or other dependencies
- Runtime or dynamic dispatch
- Links across repositories
- Earlier states of an index
- Any new fact about the document corpus (Markdown, text, PDF, DOCX)

Scope bounds the work; the UoD bounds representable truth. See ./ONTOLOGY.md.

## Users and Actors

| Actor | Goal | Permissions boundary |
|---|---|---|
| Developer | Look up declarations, callers, callees, references and implementations from a terminal or script | Reads the repository; writes only `.ingest-code/` inside it |
| AI coding agent | Retrieve exact, budgeted source context as JSON without reading whole files | Same as Developer; consumes the Response Envelope |
| Semantic Helper | Analyse one Language for the indexer | Reads the repository; talks to the indexer only over stdin and stdout; no network |
| Contributor or delivery agent | Change this repository under its delivery contract | Follows `CLAUDE.md`; cannot merge with a failing lint, build or test command |

## Scope

In scope:
- Repository-wide formatting and strict-lint cleanup, with no behaviour change
- Root `CLAUDE.md` committed, with `default_branch` corrected to `master`
- Decision records under `docs/decisions/` with an index
- Reasoning-first documentation comments in Rust and C#
- Language-keyed scanning, settings, parsing and semantic analysis
- TypeScript syntax indexing with tree-sitter
- TypeScript Semantic Helper at `helpers/ingest-code-ts/`
- Response Envelope version 2
- TypeScript and mixed-repository tests, and a real-repository check
- Updated README, `docs/ingest-code.md` and CI

Out of scope:
- JavaScript files, including under `allowJs`
- Changing the Helper Protocol or `IngestCode.Roslyn`'s behaviour
- Changing any existing C# Symbol id, logical identity or Chunk id formula
- Fixing the ignored PDF page-marker test (accepted risk `AR-PDF-PAGE-MARKERS`)
- Any change to document-extraction behaviour

Later:
- Navigation into dependency declarations
- A third language
- Index history or diffing
- Per-language parser versions, so a grammar update re-parses one language only

## Current State → Target State

| Aspect | Current | Target | Change class |
|---|---|---|---|
| Format check | `cargo fmt --check` reports diffs in about 20 files, including `tests/unit_tests.rs` | Passes repository-wide | addition |
| Strict lint | `cargo clippy --locked --all-targets -- -D warnings` fails in `src/markdown.rs`, `src/merkle.rs`, `src/output.rs`, `src/walk.rs` | Passes repository-wide | addition |
| Delivery contract | `CLAUDE.md` is untracked and says `default_branch: main`; the branch is `master` | Committed, with `default_branch: master` | addition |
| Decision records | None; `docs/decisions/` does not exist | Records and `docs/decisions/INDEX.md` | addition |
| Languages | C# only; `Symbol.language` is always `csharp` (`src/code/syntax.rs`) | `csharp` and `typescript` | addition |
| File selection | `.cs` files plus C# project inputs (`src/code/scan.rs:69-70`) | Adds .ts, .tsx, .mts, .cts and TypeScript project inputs | addition |
| C# identities | Symbol id, logical identity and Chunk id formulas (`src/code/syntax.rs:216-218,354-362`) | Unchanged, byte for byte | none |
| TypeScript logical identity | Does not exist | SHA-256("typescript", kind, scope and name with generic arity); overload signatures grouped with their implementation | addition |
| Parsed-file cache | Reuse keyed on (path, content hash), guarded by one `PARSER_VERSION` (`src/code/index.rs:20-47`) | Same key; `PARSER_VERSION` becomes composite and names both grammar crates and both extractors | addition |
| Semantic state | One helper path, one helper fingerprint and one Semantic Analysis per index (`src/code/model.rs:110,175-176`) | One of each per Language | addition to the domain; the stored Index State changes shape, covered by a schema version change |
| Helper Protocol | Version 1 (`src/code/semantic.rs:37-49`) | Version 1, unchanged; a second helper implements it | none |
| Response Envelope | Shares the constant `PROTOCOL_VERSION = 1` with the Helper Protocol; carries one `capabilities.semantic_status` (`src/code/query.rs:9-10`, `src/code/model.rs:193-202`) | Its own version, 2; `capabilities.languages` map; single status and top-level capability flags removed | **breaking for existing callers of the CLI output** |
| Helper flags | `--helper`, `--project` | `--csharp-helper` (with `--helper` as alias), `--ts-helper`, `--project` (C#), `--ts-project` | addition |
| CI | Rust and .NET 10 | Rust, .NET 10 and Node 22 with pnpm, all in locked mode, plus format and strict-lint steps | addition |

No settled ontology row is revised: this is the first ontology for the
feature. The two shape changes above are still real for anyone holding an
existing index or parsing today's CLI output. An existing index is rebuilt
automatically on the first index update after upgrade, because the schema and
parser versions change.

## Functional Requirements

Numbering follows the seed so `Serves FR-<n>` citations stay stable. FR-10 is
new and comes from the interview.

### Milestone 1: clean baseline

- **FR-1** — The repository **shall** pass `cargo fmt --all -- --check` and
  `cargo clippy --locked --all-targets -- -D warnings` across the whole crate,
  with no change to document-extraction behaviour. Formatting lands as one
  commit produced only by `cargo fmt --all`; lint fixes land separately. The
  root `CLAUDE.md` is committed with `default_branch: master`. The decisions
  for a separate **Code Index**, content-hash freshness of **Source Files**,
  and the out-of-process **Helper Protocol** are recorded under
  `docs/decisions/` with `docs/decisions/INDEX.md`. *(deontic)*
- **FR-2** — Every Rust module, public item and C# type or member in
  `src/code/`, `src/bin/ingest-code.rs`, `helpers/IngestCode.Roslyn/Program.cs`
  and any other `src/` file this work touches **shall** carry a documentation
  comment that explains invariants, failure modes and tradeoffs. Each module
  and type comment **shall** cite `Serves FR-<n>` and any relevant decision
  record; a comment on a function, field, variant or member need not repeat
  the citation of its module or type. Comments in `src/` and `helpers/`
  **shall not** carry guessed rationale: where the reasoning behind
  document-pipeline code that predates a decision record is not known, the
  comment describes what the code does and stops there, so no `[inferred]`
  mark appears in those directories. The same standard applies to every
  exported item in `helpers/ingest-code-ts/`. *(deontic)*

### Milestone 2: language-keyed indexer and TypeScript syntax

- **FR-3** — The scanner **shall** assign each **Source File** one
  **Language** from its extension (F3) and dispatch parsing by **Language**.
  It **shall** track `tsconfig.json`, `tsconfig.*.json`, `package.json`,
  `pnpm-lock.yaml` and `package-lock.json` as index inputs alongside the C#
  project inputs. It **shall** leave generated and vendor files out of the
  **Snapshot** unless include-generated is set (F20). The **Index State**
  **shall** hold settings and a helper fingerprint for each **Language**, and
  a composite parser version naming each grammar crate and extractor. Reuse of
  a parsed **Source File** **shall** stay keyed on (path, content hash). A
  repository with both languages **shall** be held in one **Code Index**.
  *(alethic for F3 and the cache key; deontic for F20)*
- **FR-4** — The TypeScript syntax extractor **shall** produce **Symbols** for
  classes, abstract classes, interfaces, type aliases, enums, namespaces,
  functions, generator functions, methods, arrow-function class fields, and
  top-level or exported `const` bindings whose value is a function. A
  declaration gets a **Symbol** only where its name is reachable through
  named scopes: at the top level, or as a member of a namespace, class,
  abstract class or interface that is itself a **Symbol**. A declaration
  inside a function, method, function-valued binding, type literal, object
  literal or class expression is local and **shall not** get a **Symbol**;
  when a **Symbol** encloses it, its bytes stay in that **Symbol**'s
  **Chunks** and its calls belong to that **Symbol**. It
  **shall** give overload signatures and their implementation one logical
  identity while keeping each signature's own **Source Range** (F6). It
  **shall** attach a leading `/** */` comment as documentation, record ESM
  import statements as import **Chunks** (F21), record call and `new`
  expressions as syntax-candidate call **Relationships**, and split oversized
  functions on statement boundaries. Every **Chunk**'s text **shall** equal
  the **Source File**'s bytes over its **Source Range** (F7, F9), with no
  Markdown normalization. The extractor selects the TSX grammar for `.tsx`
  and the TypeScript grammar otherwise; that choice **shall not** appear in
  any stored record, setting, flag or output. A relationship query
  (`references`, `callers`, `callees`, `implementations`) **shall** widen a
  selected TypeScript **Symbol** by logical identity only to **Symbols** in
  the same **Source File**, because the identity carries no path and two
  modules can each declare the same top-level name; the C# widening across
  **Source Files** is unchanged. *(alethic)*

### Milestone 3: TypeScript Semantic Helper and proof

- **FR-5** — `helpers/ingest-code-ts/` **shall** be a **Semantic Helper** for
  `typescript` that implements **Helper Protocol** version 1 exactly as
  `validate_response` checks it (F16), runs deterministically, and makes no
  network calls. It **shall** convert the compiler's UTF-16 offsets to
  **Source Ranges** in raw UTF-8 bytes, counting any byte-order mark (F9). It
  **shall** resolve imports across files, `tsconfig.json` `paths` aliases and
  overloaded call targets; emit implementation **Relationships** for
  `implements` and for overriding methods under `extends`; and report
  `typeof fn(...)` and type-only import expressions as **Non-Call Ranges**
  (F15). It treats a tsconfig.json as a **Project** (F14). *(deontic for
  protocol conformance; alethic for byte ranges)*
- **FR-6** — The test suite **shall** include TypeScript syntax tests,
  TypeScript semantic tests, and a mixed C# and TSX repository test. They
  **shall** verify exact **Source Ranges** across multi-byte characters,
  CRLF line endings, a byte-order mark and JSX elements, and verify budgeted
  `context` responses across TypeScript modules. *(deontic)*
- **FR-7** — A repeatable script **shall** index a named public
  multi-package TypeScript repository at a recorded commit and write its
  counts to a results file, mirroring `scripts/verify-stateless-navigation.py`.
  It **shall** show a `complete` **Semantic Analysis** for `typescript`, zero
  unresolved **Relationships** whose target is inside the repository, and
  `context` responses within their budget. *(deontic)*
- **FR-8** — `README.md` and `docs/ingest-code.md` **shall** describe C# and
  TypeScript usage, helper setup, the **Response Envelope** version 2 shape,
  and the limits of each **Language**'s analysis. CI **shall** build and test
  Rust, .NET 10 and Node with pnpm in locked mode, and run the format and
  strict-lint checks. *(deontic)*
- **FR-9** — Syntax indexing and lookup for both **Languages** **shall not**
  require network access, an API key, an embedding provider or an LLM (F17).
  When a **Semantic Helper** is missing, crashes, times out or returns an
  invalid response, that **Language**'s **Semantic Analysis** **shall** be
  `unavailable` or `incomplete`, and syntax lookup for every **Language**
  **shall** keep working with correct provenance (F16, F18). The other
  **Language**'s **Semantic Analysis** **shall** be unaffected. *(deontic)*
- **FR-10** — The **Response Envelope** **shall** carry its own version,
  separate from the **Helper Protocol**, and that version **shall** be 2. Its
  capabilities **shall** report, for each **Language** that has **Source
  Files** in the **Snapshot**, that **Language**'s **Semantic Analysis**
  status, helper version, and whether resolved references, a call graph and
  implementations are available. The single `semantic_status` and the
  top-level capability flags are removed. The index command **shall** accept
  `--csharp-helper`, `--ts-helper` and `--ts-project`, and **shall** treat
  `--helper` as `--csharp-helper`. A writer **shall not** commit a
  **Snapshot** if inputs changed during indexing (F19). *(alethic for the
  envelope shape; deontic for F19)*

Every bold term resolves to a row in ./ONTOLOGY.md.

## Non-functional Requirements

- Performance: no target is set. An unchanged repository re-indexes by
  reusing every parsed **Source File**. Source and lookup records are loaded
  into memory, so there is no guarantee for very large repositories; this is
  unchanged from the C# release.
- Security and permissions: helpers run as child processes with a timeout and
  a 64 MiB output cap, and are killed if the indexer exits. No secrets, API
  keys or network access are used. The TypeScript helper's dependencies are
  installed from a committed lockfile in frozen mode.
- Operability: every failure surfaces as a structured JSON error or a
  **Diagnostic**; a helper failure never fails the index command.
- Determinism: the same repository bytes, settings and helper produce the
  same **Snapshot** content apart from the indexed-at time.

## Acceptance Criteria

Milestone 1
- [x] `cargo fmt --all -- --check` exits 0.
- [x] `cargo clippy --locked --all-targets -- -D warnings` exits 0.
- [x] The formatting commit contains only `cargo fmt --all` output, and all
      tests that passed before it pass after it.
- [x] `tests/real_documents.rs` passes unchanged, with its fixture hashes and
      extraction assertions untouched.
- [x] `CLAUDE.md` is tracked and reads `default_branch: master`.
- [x] `docs/decisions/INDEX.md` lists a record each for the separate Code
      Index, content-hash freshness, and the out-of-process Helper Protocol.
- [x] Every module and type in the FR-2 file list has a documentation
      comment citing `Serves FR-<n>`, and no `[inferred]` mark remains in
      `src/` or `helpers/`.

Milestone 2
- [x] A `.cs` file is indexed with Language `csharp`; `.ts`, `.tsx`, `.mts`
      and `.cts` files are indexed with Language `typescript`; no record,
      flag or output contains a `tsx` language value (F3).
- [x] A `.js` file in the repository is not indexed.
- [x] Every C# Symbol id, logical identity and Chunk id produced for the
      existing C# test fixtures is identical before and after this work (F6).
- [x] Two TypeScript overload signatures and their implementation share one
      logical identity and have three distinct Symbol ids and Source Ranges;
      two C# overloads still have different logical identities (F6).
- [x] A C# class and a TypeScript class with the same scope and name have
      different logical identities (F6).
- [x] Two Source Files cannot share a path in one Snapshot; re-indexing a
      changed file replaces its row (F2).
- [x] For every Chunk in the TypeScript fixtures, the Chunk text equals the
      file bytes over its Source Range, including in files with a byte-order
      mark, CRLF line endings, emoji and JSX (F7, F9).
- [x] A Source Range with an end beyond the file length, or an end that
      splits a multi-byte character, is rejected (F9).
- [x] Renaming `a.ts` to `a.tsx` with identical content causes one deletion
      and one fresh parse, never a reused parse.
- [x] `node_modules/`, `*.d.ts`, and TypeScript files under `dist/`,
      `build/` and `coverage/` are absent from the Snapshot by default and
      present with `--include-generated`. C# files under `dist/`, `build/`
      and `coverage/` stay indexed. `.next/`, `.turbo/` and `*.min.js` are absent in
      both modes, because the scanner never enters a hidden directory and
      never indexes a `.js` file (F20).
- [x] A TypeScript file under a directory named `packages/` is indexed by
      default.
- [x] Changing `tsconfig.json`, `package.json` or a lockfile marks the
      Snapshot stale.
- [x] One `.ingest-code/index.sqlite` holds both languages for a mixed
      repository (F1).
- [x] ESM import statements appear as import Chunks, not declaration Chunks
      (F21).

Milestone 3
- [ ] A helper response with protocol version 99, an unknown Symbol id, an
      out-of-bounds range, a range that splits a character, or a relationship
      kind outside call, reference and implementation is rejected whole and
      the Language reads `unavailable` (F10, F16).
- [ ] With the TypeScript helper missing, crashing, timing out, or returning
      invalid JSON, TypeScript reads `unavailable`, C# analysis in the same
      index is unchanged, and syntax lookup works for both languages (F13,
      F18).
- [ ] Each of the four statuses can be produced for `typescript`, and each
      can follow each other status on the next index update (lifecycle
      totality).
- [ ] An index holds at most one Semantic Analysis per Language; a
      repository with no TypeScript files has none for `typescript`, and
      `capabilities.languages` has no `typescript` key (F13).
- [x] Passing two helpers for one Language is impossible through the CLI;
      `--helper` and `--csharp-helper` together is an argument error (F12).
- [ ] A call into a package under `node_modules` is a resolved Relationship
      with no target Symbol and does not prevent `complete` (F11).
- [ ] `typeof fn(...)` and type-only imports produce Non-Call Ranges, and no
      call Relationship is reported inside them (F15).
- [ ] An implementation Relationship links a class method to the interface
      method it implements and to the base method it overrides.
- [ ] Syntax indexing and every lookup command succeed with networking
      disabled and no API key set (F17).
- [ ] Editing a source file while indexing is in progress makes the index
      command fail with a retry message and leaves the previous Snapshot in
      place (F19).
- [x] Every CLI response carries Response Envelope version 2; helper requests
      and responses carry Helper Protocol version 1 (FR-10).
- [ ] `scripts/verify-stateless-navigation.py` passes using `--helper`.
- [ ] The TypeScript real-repository script passes at its recorded commit:
      TypeScript status `complete`, zero unresolved in-repository
      Relationships, context responses within budget (FR-7).
- [ ] The helper runs correctly on a machine where the globally installed
      `typescript` is version 7.
- [ ] CI passes on Rust, .NET 10 and Node 22 with locked installs.

## Closed Decisions

Product-level only; engineering decisions live in ./AERS.md.

| Decision | Choice | Rationale |
|---|---|---|
| TSX | TypeScript is one Language with the single key `typescript`, covering .ts, .tsx, .mts and .cts. There is no `tsx` entity, language value or flag. The seed's FR-3 list of `csharp`, `typescript`, `tsx` is read as two languages | The two grammars exist only because `<T>x` is a type assertion in .ts and a JSX element in .tsx. Grammar choice is a parsing detail inside the syntax extractor |
| Mode and phases | One feature-mode PRD covers both phases; Milestone 1 gates Milestone 2 | The seed describes one sequenced body of work, and the delivery contract's lint command must pass before feature work is reviewed |
| JavaScript | .js and .jsx are outside the UoD | Typed source first, matching `savviety-instinct`; can be added later without revising anything |
| C# identities | Unchanged. TypeScript logical identities carry a `typescript` salt and no parameter key | Existing C# ids stay valid, the two languages cannot collide, and TypeScript overloads group as FR-4 requires |
| Local declarations | A TypeScript declaration inside a function, method, function-valued binding, type literal, object literal or class expression gets no Symbol | A local name has no named scope of its own. Filed under the surrounding scope, an inner `helper` shares a logical identity with an unrelated top-level `helper` and the two read as overloads. The C# extractor adds no Symbol for a local function either |
| Logical-identity widening | A relationship query widens a selected TypeScript Symbol by logical identity only inside that Symbol's own Source File. The C# widening still crosses Source Files | A TypeScript logical identity has no path and each module has its own top-level scope, so two modules that both declare `helper` share an identity without being one declaration. Overload signatures and their implementation sit in one Source File, so they still group. C# partial declarations span Source Files. Decision Record 20261130-0004 |
| Cache identity | (path, content hash); grammar is not in the key | The extension selects the grammar and the extension is part of the path, so a parse cannot be reused across grammars. The composite parser version guards changes to grammars or to the extension mapping |
| Semantic state | One Semantic Helper and at most one Semantic Analysis per Language | A mixed repository can have one language fully analysed and the other unavailable |
| Status | A value recomputed per Language on every index update, with the four existing meanings; no restricted transitions | It is what the code does for C#, and it makes the lifecycle total |
| "Snapshot" | Code Index is the store; Snapshot is one committed state of it | Matches the code and existing docs; nothing is renamed |
| Vocabulary | Relationship, Source Range and Semantic Helper are canonical | The code and JSON output already use them; the Helper Protocol stays untouched |
| Versions | Helper Protocol stays at 1; Response Envelope is versioned separately and becomes 2 | Per-language status changes CLI output but must not change the helper contract |
| Envelope shape | `capabilities.languages` map; single `semantic_status` and top-level flags removed | No field can misreport a mixed repository |
| Helper flags | `--csharp-helper`, `--ts-helper`, `--ts-project`; `--helper` is an alias for `--csharp-helper` | Existing scripts and tests keep working |
| History | One Snapshot per Code Index; no history | Staleness is reported against the working tree; history can be added later |
| FR-1 width | Whole repository; formatting as one mechanical commit, lint fixes separate | The format check fails in about 20 files, not four; a mechanical commit is easy to review and skip |
| Real-repository check | A public multi-package TypeScript repository at a pinned commit, cloned locally and not committed here | Repeatable by anyone, as the Stateless check is |
| Default branch | `master`; `CLAUDE.md` is corrected | The branch exists under that name; renaming it is an outward-facing change not needed here |

## Open Decisions

| Decision | State | Re-entry condition or why unknown |
|---|---|---|
| Which public TypeScript repository and commit FR-7 uses | unknown | Not chosen in the interview. It must be multi-package, should use tsconfig project references, and must index `complete`. Choose during planning and record the commit |
| JavaScript files under `allowJs` | deferred | When support for `allowJs` projects is scheduled |
| Dependency declarations as Symbols | deferred | When a caller needs to navigate into a dependency's declarations |
| A third Language | deferred | When any language other than C# and TypeScript is scheduled |
| Earlier Snapshots and correction vs supersession | deferred | When a query must compare two states of one Code Index |
| Relationship kinds beyond call, reference and implementation | deferred | When a navigation command needs a kind the three cannot express |

## Risks and Assumptions

- Risk: Response Envelope version 2 breaks any caller that reads
  `capabilities.semantic_status`. Known callers are this repository's tests
  and `scripts/verify-stateless-navigation.py`; both are updated here.
- Risk: `tree-sitter-typescript` 0.23.2 has not been built against the pinned
  `tree-sitter` 0.25.10 in this repository. Its C# sibling at 0.23.5 works
  with it. Check this first in Milestone 2.
- Risk: the Helper Protocol request carries `configuration` and
  `target_framework`, which mean nothing to TypeScript. The TypeScript helper
  must accept and ignore them, since the protocol is frozen.
- Risk: the indexer currently sends every parsed file to the one helper. With
  two helpers, each must receive only its own Language's Source Files, or
  `validate_response` and status rules will misfire.
- Risk: a single parser version means a TypeScript grammar update re-parses
  C# files too, and any settings change discards the whole cache. Accepted
  for this release.
- Risk: the repository-wide formatting commit touches about 20 files and
  conflicts with any open branch.
- Load-bearing assumption: `@typescript/typescript6` keeps the classic
  compiler API (`ts.createProgram`, `ts.TypeChecker`). Confirmed present on
  npm at 6.0.2 on 2026-11-29; `typescript@latest` is 7.0.2 and exposes no
  classic API.
- Load-bearing assumption: `tests/real_documents.rs` hashes its input
  fixtures, not extraction output. "No behaviour change" in FR-1 therefore
  rests on that file's extraction assertions and the other 145 tests, not on
  output checksums as the seed implies.
- Load-bearing assumption: the Roslyn helper's rule that a compiler-bound
  external target counts as resolved carries over to TypeScript, so calls
  into `node_modules` do not block `complete`.

## Non-goals

- Reformatting or restructuring document-pipeline code beyond what
  `cargo fmt` and the listed lint fixes require
- Renaming Relationship, Source Range or any JSON field to the seed's wording
- Any change to `IngestCode.Roslyn`'s output
- Performance work or a large-repository guarantee
- Renaming the `master` branch
- Replacing the PDF backend
