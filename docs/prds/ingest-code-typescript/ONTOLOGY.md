# Ontology: ingest-code-typescript
mode: feature
extends: none
scope: Language, Source File, Symbol, Semantic Helper, Semantic Analysis, Project, Non-Call Range, Helper Protocol, Response Envelope (new or changed); Code Index, Snapshot, Index State, Chunk, Source Range, Relationship, Semantic Declaration, Diagnostic (confirmed unchanged)
uod: Representable: C# (.cs) and TypeScript (.ts, .tsx, .mts, .cts) source files in one repository; their symbols, chunks, imports, syntax-candidate and compiler-resolved relationships, byte ranges, non-call ranges, per-language semantic analysis status, and index freshness and provenance. / Not representable this release: .js and .jsx files; any other language; declarations inside node_modules or other dependencies; runtime or dynamic dispatch; links across repositories; earlier states of an index; any new fact about the document corpus (Markdown, text, PDF, DOCX).
seeded-from-code: yes @ 34caf0c
thesis: ingest-code gives developers and governed AI coding agents exact, provenance-backed source navigation across C# and TypeScript, using deterministic syntax indexing plus optional out-of-process compiler helpers, with no embeddings, LLM or network.
status: settled 45 · deferred 6 · unknown 0 · mandatory core: complete

Every row was seeded from the code at `34caf0c` and then confirmed in the
interview on 2026-11-29. The code location that seeded a row is given in the
notes under each table, because the `Source` column records who settled it.

## Entity Types
| Entity | Reference scheme | Homonym resolution | Status | Source |
|---|---|---|---|---|
| Code Index | The canonical repository root; one index per root, stored at `.ingest-code/index.sqlite` | The persistent store. The seed's "Source Snapshot" meant this; that name is not used | settled | interview |
| Snapshot | The Code Index it belongs to; exactly one per index at any time | One committed, internally consistent state of a Code Index (its Index State plus all Source Files). Not the store itself | settled | interview |
| Index State | The Snapshot it describes; exactly one per Snapshot | The Snapshot's metadata. Not the Snapshot's Source Files | settled | interview |
| Source File | Repository-relative `path`, unique within a Snapshot | A file whose extension maps to a Language. Project and configuration files are index inputs, not Source Files | settled | interview |
| Language | Its key: `csharp` or `typescript` | `typescript` covers .ts, .tsx, .mts and .cts. TSX is not a Language; the choice between the two tree-sitter grammars is a parsing detail inside the TypeScript syntax extractor and appears nowhere else | settled | interview |
| Symbol | `id` = SHA-256(path, logical identity, occurrence number within the file) | One declaration occurrence in one Source File. The "logical identity" is an attribute that groups occurrences (see F6), not a second entity | settled | interview |
| Chunk | `id` = SHA-256(path, owning Symbol id or empty, start byte, end byte, strategy) | A verbatim byte slice of a Source File. Unrelated to the document pipeline's Markdown chunks | settled | interview |
| Source Range | None; a value of six fields | Canonical name. The seed's "ByteRange" is an alias to avoid | settled | interview |
| Relationship | None; identified by (kind, path, Source Range, target) | Canonical name. The seed's "Edge" is an alias to avoid. Covers both syntax candidates and compiler-resolved relationships | settled | interview |
| Non-Call Range | None; identified by (path, Source Range) | Call-shaped syntax the compiler proved has no runtime callee | settled | interview |
| Semantic Helper | The Language it analyses; at most one helper per Language | Canonical name. The seed's "LanguageHelper" is an alias to avoid. An out-of-process program, not a library | settled | interview |
| Semantic Analysis | (Snapshot, Language); at most one per Language | One helper's result for one Language. Not a repository-wide merge | settled | interview |
| Project | Repository-relative project file path: a .csproj for `csharp`, a tsconfig.json for `typescript` | A compiler's unit of analysis. Not the repository and not a Code Index | settled | interview |
| Semantic Declaration | (Symbol id, Project) | The link from a Symbol to the compiler's own identifier for it. Not a second kind of Symbol | settled | interview |
| Diagnostic | None; a value | A message from the syntax extractor or a Semantic Helper. Not a lint or CI diagnostic | settled | interview |
| Helper Protocol | Its version number; version 1 | The stdin/stdout JSON contract between `ingest-code` and a Semantic Helper. Previously shared the name "protocol version" with the Response Envelope | settled | interview |
| Response Envelope | Its version number; version 2 from this release | The JSON `ingest-code` prints to its caller. Versioned separately from the Helper Protocol | settled | interview |

Seeded from: `src/code/store.rs:7,26-27`, `src/code/index.rs:25`,
`src/code/query.rs:9-10,27`, `src/code/syntax.rs:216-218,354-362`,
`src/code/model.rs:7,11,58,75,83,145,150,159,166`, `src/code/semantic.rs:37-49`.

## Fact Types
| # | Verbalized fact type | Constraints | Modality | Status | Source |
|---|---|---|---|---|---|
| F1 | A **Code Index** belongs to one repository root and holds one **Snapshot** | unique: Code Index per repository root | alethic | settled | interview |
| F2 | A **Snapshot** contains zero or more **Source Files** | unique: Source File.path within a Snapshot | alethic | settled | interview |
| F3 | A **Source File** is written in one **Language**, set by its file extension | mandatory: Source File→Language; value domain: .cs → csharp; .ts, .tsx, .mts, .cts → typescript | alethic | settled | interview |
| F4 | A **Source File** has one content hash, the SHA-256 of its raw bytes | mandatory: Source File.content_hash | alethic | settled | interview |
| F5 | A **Source File** declares zero or more **Symbols** | unique: Symbol.id within a Snapshot; mandatory: Symbol→Source File | alethic | settled | interview |
| F6 | A **Symbol** has one logical identity, which several **Symbols** may share. C# partial declarations share one; TypeScript overload signatures share one with their implementation; distinct C# overloads never share one. A C# logical identity is SHA-256(kind, normalized scope and name with generic arity, parameter key, static-constructor flag, operator text). A TypeScript logical identity is SHA-256("typescript", kind, normalized scope and name with generic arity), with no parameter key | mandatory: Symbol.logical_id | alethic | settled | interview |
| F7 | A **Chunk** covers one **Source Range** of one **Source File**, and its text equals the file's bytes over that range | mandatory: Chunk→Source File, Chunk.range; unique: Chunk.id | alethic | settled | interview |
| F8 | A **Chunk** belongs to at most one **Symbol** | [unconstrained] | alethic | settled | interview |
| F9 | A **Source Range** counts UTF-8 bytes of the raw file, including any byte-order mark. Its end is exclusive, lines count from 1, columns count from 0 in UTF-8 bytes, and both ends fall on character boundaries | value domain: 0 ≤ start_byte ≤ end_byte ≤ file length in bytes | alethic | settled | interview |
| F10 | A **Relationship** has one kind | value domain: call, reference, implementation | alethic | settled | interview |
| F11 | A **Relationship** starts at one **Source Range** and targets at most one **Symbol**. It is resolved when the compiler bound a target, including a target outside the **Snapshot**, in which case it has no target **Symbol** | mandatory: Relationship.range | alethic | settled | interview |
| F12 | A **Semantic Helper** analyses one **Language** | unique: one Semantic Helper per Language | alethic | settled | interview |
| F13 | A **Snapshot** holds at most one **Semantic Analysis** per **Language**, and each has one status | unique: Semantic Analysis per (Snapshot, Language); value domain: disabled, unavailable, incomplete, complete | alethic | settled | interview |
| F14 | A **Semantic Analysis** covers zero or more **Projects** | unique: Project.path within a Semantic Analysis | alethic | settled | interview |
| F15 | A **Non-Call Range** comes only from a **Semantic Analysis** and suppresses syntax-candidate call **Relationships** inside it | mandatory: Non-Call Range.path, Non-Call Range.range | alethic | settled | interview |
| F16 | A **Semantic Helper** response that fails **Helper Protocol** validation must be rejected whole, leaving that **Language**'s **Semantic Analysis** `unavailable` | value domain: protocol version 1; status in the F13 domain; every declaration id is a known Symbol id; every range in bounds and on character boundaries; every relationship kind in the F10 domain | deontic | settled | interview |
| F17 | Syntax indexing and lookup must not use the network, an LLM, embeddings or API keys | [unconstrained] | deontic | settled | interview |
| F18 | A missing or failing **Semantic Helper** must not reduce syntax lookup for any **Language** | [unconstrained] | deontic | settled | interview |
| F19 | A writer must not commit a **Snapshot** if index inputs changed while it was being built | mandatory: input hashes read before and after analysis are equal | deontic | settled | interview |
| F20 | Generated and vendor files must be left out of a **Snapshot** unless include-generated is set | value domain: directories bin, obj, vendor, node_modules, .next, dist, build, coverage, .turbo; files *.g.cs, *.generated.cs, *.designer.cs, C# files with an auto-generated header, *.d.ts, *.min.js | deontic | settled | interview |
| F21 | A **Source File** has zero or more import **Chunks**, kept apart from its declaration **Chunks**. C# using directives and TypeScript ESM import statements are import Chunks | [unconstrained] | alethic | settled | interview |
| F22 | A **Diagnostic** has one severity, one message and one origin, and at most one path and one **Source Range** | mandatory: Diagnostic.severity, Diagnostic.message, Diagnostic.origin | alethic | settled | interview |
| F23 | A **Semantic Declaration** links one **Symbol** to the compiler's identifier for it within one **Project** | unique: Semantic Declaration per (Symbol id, Project); mandatory: Semantic Declaration→Symbol | alethic | settled | interview |
| F24 | An **Index State** describes one **Snapshot** and records its schema version, parser version, repository root, optional git commit, indexed-at time, content hash, input hashes, settings and one helper fingerprint per **Language** | mandatory: Index State→Snapshot; unique: Index State per Snapshot | alethic | settled | interview |

Seeded from: `src/code/store.rs:26-27,69-98`, `src/code/scan.rs:13-100`,
`src/code/syntax.rs:203-218`, `src/code/model.rs:9-212`,
`src/code/semantic.rs:57-70,165-240`, `src/code/index.rs:20-26,58-85`,
`helpers/IngestCode.Roslyn/Program.cs:232-236,298-300`, and seed FR-3, FR-4,
FR-9.

## Lifecycles
### Semantic Analysis — Total: yes
Status is a value recomputed for each **Language** on every index update. It is
not a restricted state machine: any status may follow any other.

| From | Event | To | Guard | Status |
|---|---|---|---|---|
| any | Index update without semantic analysis requested | disabled | none | settled |
| any | Index update; the Language's helper was not given, was not found, crashed, timed out, or failed F16 validation | unavailable | semantic analysis requested | settled |
| any | Index update; the helper ran, and some Project did not load completely or some Relationship is unresolved | incomplete | semantic analysis requested | settled |
| any | Index update; the helper ran, at least one Project loaded, every Project is complete, and no Relationship is unresolved | complete | semantic analysis requested | settled |

Terminal: none. A previous `unavailable` or `incomplete` forces the analysis to
run again on the next index update. A **Language** with no **Source Files** in
the **Snapshot** has no **Semantic Analysis** at all.

## Temporality
| Fact / attribute | Instant or interval | Correction vs supersession distinguishable | Status |
|---|---|---|---|
| Every fact held in a Snapshot (F2–F15, F21–F24) | Instant: the Snapshot it belongs to, pinned by content hash and indexed-at time | No. Historisation is out of scope this release; a new Snapshot replaces the old one, which is discarded | settled |
| Semantic Analysis status | Instant: recomputed per index update | No | settled |
| Staleness of a Snapshot | Instant: computed at query time by comparing the Snapshot to the working tree; not stored | Not applicable | settled |

## Deferred (with re-entry condition)
| Item | Category | Re-entry condition |
|---|---|---|
| JavaScript Source Files (.js, .jsx) and their facts | Entity types | When support for `allowJs` projects is scheduled |
| Dependency declarations as Symbols (node_modules, .d.ts, NuGet metadata) | Entity types | When a caller needs to navigate into a dependency's declarations rather than stop at "resolved external target" |
| A third Language | Entity types | When any language other than C# and TypeScript is scheduled |
| Earlier Snapshots (history, diff, as-of-commit queries) | Temporality | When a query must compare two states of one Code Index |
| Correction vs supersession of a Snapshot | Temporality | When earlier Snapshots enter the UoD |
| Relationship kinds beyond call, reference and implementation (for example inheritance or import edges) | Constraints | When a navigation command needs a kind the three cannot express |

## Unknown
| Item | Category | Why unknown |
|---|---|---|

## Extension Log
| Date | Change | Class | Result |
|---|---|---|---|
| 2026-11-29 | First ontology for `ingest-code`: entities and fact types seeded from code at `34caf0c` and confirmed by interview | addition | appended |
| 2026-11-29 | Language entity with keys `csharp` and `typescript`; TypeScript logical identity added to F6 with the C# formula unchanged | addition | appended |
| 2026-11-29 | Semantic Helper and Semantic Analysis identified per Language (F12, F13). No settled ontology row existed to revise, but the stored Index State and the CLI output change shape; see PRD Current State → Target State | addition | appended |
| 2026-11-29 | "Protocol version" separated into Helper Protocol (stays 1) and Response Envelope (becomes 2). No settled ontology row existed to revise, but the code shares one constant today | addition | appended |
