# Ubiquitous Language

Derived from `ONTOLOGY.md` — regenerated, never hand-edited.

## Index and storage

| Term | Definition | Aliases to avoid |
|------|-----------|-----------------|
| **Code Index** | The persistent store of navigation data for one repository, identified by its canonical repository root and kept at `.ingest-code/index.sqlite`. | Source Snapshot, snapshot (for the store) |
| **Snapshot** | One committed, internally consistent state of a Code Index: its Index State plus all its Source Files. Identified by the Code Index it belongs to; there is exactly one at a time. | index, store, Source Snapshot |
| **Index State** | The metadata of a Snapshot: versions, repository root, git commit, indexed-at time, content hash, input hashes, settings and one helper fingerprint per Language. Identified by the Snapshot it describes. | Snapshot (for the metadata alone) |
| **Source File** | A file whose extension maps to a Language, held verbatim in a Snapshot and identified by its repository-relative path. | input (project and configuration files are inputs, not Source Files) |
| **Language** | The programming language of a Source File, identified by its key: `csharp` or `typescript`. `typescript` covers .ts, .tsx, .mts and .cts. | tsx (TSX is not a Language), grammar |

## Source structure

| Term | Definition | Aliases to avoid |
|------|-----------|-----------------|
| **Symbol** | One declaration occurrence in one Source File, identified by an `id` that is the SHA-256 of its path, logical identity and occurrence number within the file. | logical identity (that is an attribute grouping Symbols, not a Symbol) |
| **Chunk** | A verbatim byte slice of a Source File, identified by an `id` that is the SHA-256 of its path, owning Symbol id, start byte, end byte and strategy. | document chunk, Markdown chunk |
| **Source Range** | A span of a Source File given as six values (start and end byte, line and column). It has no identity of its own. | ByteRange |
| **Relationship** | A call, reference or implementation link that starts at a Source Range, found by syntax or resolved by a compiler. It has no id and is identified by its kind, path, Source Range and target. | Edge |
| **Non-Call Range** | A span of call-shaped syntax that the compiler proved has no runtime callee, identified by its path and Source Range. | |
| **Diagnostic** | A message from the syntax extractor or a Semantic Helper, with a severity, message and origin. It has no identity. | lint diagnostic, CI diagnostic |

## Semantic analysis

| Term | Definition | Aliases to avoid |
|------|-----------|-----------------|
| **Semantic Helper** | An out-of-process program that analyses one Language with that language's compiler, identified by the Language it analyses. | LanguageHelper, helper library |
| **Semantic Analysis** | One Semantic Helper's result for one Language in one Snapshot, with a status. Identified by the Snapshot and the Language. | repository-wide analysis, merged analysis |
| **Project** | A compiler's unit of analysis, identified by its repository-relative project file path: a .csproj for `csharp`, a tsconfig.json for `typescript`. | repository, Code Index |
| **Semantic Declaration** | The link from one Symbol to the compiler's own identifier for it within one Project, identified by the Symbol id and the Project. | semantic symbol |

## Contracts

| Term | Definition | Aliases to avoid |
|------|-----------|-----------------|
| **Helper Protocol** | The stdin/stdout JSON contract between `ingest-code` and a Semantic Helper, identified by its version number, which is 1. | protocol version (unqualified) |
| **Response Envelope** | The JSON object `ingest-code` prints to its caller, identified by its own version number, which is 2 from this release. | protocol version (unqualified), Helper Protocol |

## Deferred terms

| Term | Definition | Aliases to avoid |
|------|-----------|-----------------|
| **JavaScript Source File** | *(deferred — when support for `allowJs` projects is scheduled)* A .js or .jsx file. Not indexed this release. | |
| **Dependency declaration** | *(deferred — when a caller needs to navigate into a dependency's declarations rather than stop at "resolved external target")* A declaration inside `node_modules`, a .d.ts file or NuGet metadata, treated as a Symbol. | |
| **Third Language** | *(deferred — when any language other than C# and TypeScript is scheduled)* Any Language beyond `csharp` and `typescript`. | |

## Relationships

- F1: A **Code Index** belongs to one repository root and holds one **Snapshot** (unique: Code Index per repository root).
- F2: A **Snapshot** contains zero or more **Source Files** (unique: Source File.path within a Snapshot).
- F3: A **Source File** is written in exactly one **Language**, set by its file extension (mandatory: Source File→Language; value domain: .cs → csharp; .ts, .tsx, .mts, .cts → typescript).
- F4: A **Source File** has exactly one content hash, the SHA-256 of its raw bytes (mandatory: Source File.content_hash).
- F5: A **Source File** declares zero or more **Symbols** (unique: Symbol.id within a Snapshot; mandatory: Symbol→Source File).
- F6: A **Symbol** has exactly one logical identity, which several **Symbols** may share: C# partial declarations share one, TypeScript overload signatures share one with their implementation, and distinct C# overloads never share one (mandatory: Symbol.logical_id).
- F7: A **Chunk** covers exactly one **Source Range** of exactly one **Source File**, and its text equals the file's bytes over that range (mandatory: Chunk→Source File, Chunk.range; unique: Chunk.id).
- F8: A **Chunk** belongs to at most one **Symbol** ([unconstrained]).
- F9: A **Source Range** counts UTF-8 bytes of the raw file including any byte-order mark, with an exclusive end, lines from 1, columns from 0 and both ends on character boundaries (value domain: 0 ≤ start_byte ≤ end_byte ≤ file length in bytes).
- F10: A **Relationship** has exactly one kind (value domain: call, reference, implementation).
- F11: A **Relationship** starts at exactly one **Source Range** and targets at most one **Symbol**; it is resolved when the compiler bound a target, even one outside the **Snapshot** (mandatory: Relationship.range).
- F12: A **Semantic Helper** analyses exactly one **Language** (unique: one Semantic Helper per Language).
- F13: A **Snapshot** holds at most one **Semantic Analysis** per **Language**, each with one status (unique: Semantic Analysis per Snapshot and Language; value domain: disabled, unavailable, incomplete, complete).
- F14: A **Semantic Analysis** covers zero or more **Projects** (unique: Project.path within a Semantic Analysis).
- F15: A **Non-Call Range** comes only from a **Semantic Analysis** and suppresses syntax-candidate call **Relationships** inside it (mandatory: Non-Call Range.path, Non-Call Range.range).
- F16 (validation rule, deontic): A **Semantic Helper** response that fails **Helper Protocol** validation must be rejected whole, leaving that **Language**'s **Semantic Analysis** `unavailable` (value domain: protocol version 1; a valid status; known Symbol ids; in-bounds ranges on character boundaries; a valid relationship kind).
- F17 (validation rule, deontic): Syntax indexing and lookup must not use the network, an LLM, embeddings or API keys ([unconstrained]).
- F18 (validation rule, deontic): A missing or failing **Semantic Helper** must not reduce syntax lookup for any **Language** ([unconstrained]).
- F19 (validation rule, deontic): A writer must not commit a **Snapshot** if index inputs changed while it was being built (mandatory: input hashes read before and after analysis are equal).
- F20 (validation rule, deontic): Generated and vendor files must be left out of a **Snapshot** unless include-generated is set (value domain: the directory and file patterns listed in the ontology).
- F21: A **Source File** has zero or more import **Chunks**, kept apart from its declaration **Chunks** ([unconstrained]).
- F22: A **Diagnostic** has exactly one severity, one message and one origin, and at most one path and one **Source Range** (mandatory: Diagnostic.severity, Diagnostic.message, Diagnostic.origin).
- F23: A **Semantic Declaration** links exactly one **Symbol** to the compiler's identifier for it within exactly one **Project** (unique: Semantic Declaration per Symbol id and Project; mandatory: Semantic Declaration→Symbol).
- F24: An **Index State** describes exactly one **Snapshot** (mandatory: Index State→Snapshot; unique: Index State per Snapshot).
- *(deferred)* **JavaScript Source File**, **Dependency declaration** and **Third Language** have no fact types this release.
- *(deferred — when a query must compare two states of one Code Index)* Earlier **Snapshots**, and telling a correction from a supersession, are not represented.
- *(deferred — when a navigation command needs a kind the three cannot express)* **Relationship** kinds beyond call, reference and implementation.

## Example dialogue

> **Dev:** "If I rename `Button.ts` to `Button.tsx`, does the **Symbol** for the `Button` class change **Language**?"
> **Domain expert:** "No. Both extensions are the **Language** `typescript`. The path changed, so it is a new **Source File** and gets parsed again, and the **Symbol** id changes because the path is part of it. The logical identity stays the same."

> **Dev:** "We have a mixed repository. Roslyn finished, but the TypeScript **Semantic Helper** wasn't installed. Is the **Snapshot** broken?"
> **Domain expert:** "No. There is one **Semantic Analysis** per **Language**. C# reads `complete` and TypeScript reads `unavailable`. Syntax lookup works for both, because a missing helper must not reduce it."

> **Dev:** "The TypeScript analysis has calls into `react`. Those targets aren't in the **Code Index**. Does that make it `incomplete`?"
> **Domain expert:** "No. A **Relationship** is resolved when the compiler bound a target, even one outside the **Snapshot**. It just has no target **Symbol**. Only a **Relationship** the compiler could not bind counts as unresolved."

> **Dev:** "The helper returned a **Source Range** that ends in the middle of an emoji. Do we drop that one **Relationship**?"
> **Domain expert:** "We reject the whole response. That is a **Helper Protocol** validation failure, so the **Language** goes to `unavailable` and we keep the syntax results."

> **Dev:** "I bumped the version because the CLI output changed. Does the Roslyn helper need to answer version 2 now?"
> **Domain expert:** "No. You changed the **Response Envelope**, which is version 2. The **Helper Protocol** is a separate contract and stays at 1."

## Flagged ambiguities

- "Snapshot" meant both the on-disk store and one committed state of it — resolved: **Code Index** is the store; **Snapshot** is one committed state. "Source Snapshot" is not used.
- "Snapshot" could also mean only the metadata — resolved: the metadata is the **Index State**; a **Snapshot** is the Index State plus all Source Files.
- "tsx" was listed as a language beside `typescript` — resolved: there is one **Language**, `typescript`, covering .ts, .tsx, .mts and .cts. The choice between the two tree-sitter grammars is a parsing detail and appears nowhere else.
- "protocol version" named both the helper contract and the CLI output — resolved: **Helper Protocol** (version 1) and **Response Envelope** (version 2) are separate contracts with separate versions.
- "ByteRange" and "Source Range" named one thing — resolved: use **Source Range**.
- "Edge" and "Relationship" named one thing — resolved: use **Relationship**, for both syntax candidates and compiler-resolved links.
- "LanguageHelper" and "helper" named one thing — resolved: use **Semantic Helper**; it is an out-of-process program, not a library.
- "logical identity" could be read as a second kind of **Symbol** — resolved: it is an attribute that groups Symbols.
- "Chunk" is also used by the document pipeline for Markdown chunks — resolved: here a **Chunk** is a verbatim byte slice of a Source File.
- "Project" could mean the repository — resolved: a **Project** is a compiler's unit of analysis (a .csproj or a tsconfig.json).
- "Source File" could include project and configuration files — resolved: those are index inputs, not **Source Files**.
- "Semantic Analysis" could mean a repository-wide merge — resolved: it is one helper's result for one **Language**.
- "Semantic Declaration" could be read as a second kind of Symbol — resolved: it is the link from a **Symbol** to the compiler's identifier.
- "Diagnostic" could mean a lint or CI message — resolved: it is a message from the syntax extractor or a **Semantic Helper**.
