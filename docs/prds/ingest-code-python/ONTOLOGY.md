# Ontology: ingest-code-python
mode: feature
extends: docs/prds/ingest-code-typescript/ONTOLOGY.md
scope: Close the deferred third Language for Python. Extend Source File, Index State, Symbol, Source Range, Chunk, Relationship, Semantic Analysis and Response Envelope.
uod: Representable: Python definitions, byte slices, imports, syntax candidates and input hashes alongside C# and TypeScript in one repository Snapshot. / Not representable this release: Python compiler bindings, runtime dispatch, package resolution, notebooks, binary modules, local Symbols or historical queries.
seeded-from-code: yes @ 7bceae1
thesis: A developer can trace a Python declaration back to the exact indexed bytes without installing a Python runtime.
status: settled 21 · deferred 1 · unknown 0 · mandatory core: complete

The count covers entity, fact, transition and temporality rows below. Unchanged keys and rules come from the [baseline](../ingest-code-typescript/ONTOLOGY.md). ADR numbers below use the 20261216 prefix.

## Entity Types

| Entity | Identity Key | Homonym resolution | Status | Source |
|---|---|---|---|---|
| Language | lowercase key `python` | Stubs and scripts share one Language | settled | ADR 0001 |
| Source File | slash-separated relative path within Snapshot | A stub is source. A config is only an entry in Index State.input_hashes | settled | ADR 0003 |
| Symbol | SHA-256(path, logical_id, decimal occurrence) | One declaration occurrence. A logical group can have several occurrences | settled | ADR 0002 |
| Relationship | path, Source Range, kind and target spelling for candidates | An implementation candidate records a base expression, without proof of inheritance | settled | model.rs |
| Semantic Analysis | Snapshot and Language | Status records availability even when no helper runs | settled | F13 |

## Fact Types

| # | Verbalized Relationship / Rule | Constraints | Modality | Status | Source |
|---|---|---|---|---|---|
| F3-P | Python accepts exact lowercase .py and .pyi | exclude exact setup.py at any depth and all other extensions including .pyc, .pyo, .pyd, .ipynb and .pyw | Hard Invariant | settled | ADR 0003 |
| F24-P | Index State hashes raw pyproject.toml, setup.cfg, setup.py and pyrightconfig.json bytes | unique relative path, input only, no Project or Symbol | Hard Invariant | settled | ADR 0003 |
| F20-P | Scan excludes Python source and config under __pycache__, venv, site-packages, *.egg-info, build and dist by default | include-generated restores visible eligible paths, hidden directories including .venv, .mypy_cache, .pytest_cache, .ruff_cache and .tox stay excluded | Business Rule | settled | ADR 0003 |
| F5-P | A direct module or indexed class suite definition contributes one Symbol | class including nested class, function or method including async, staticmethod, classmethod and property. No constants, assignments, type aliases, conditional suites or function-local definitions | Hard Invariant | settled | ADR 0002 |
| F6-P | logical_id = SHA-256("python", kind, normalized_scope_and_name) | UTF-8 components joined by one NUL, no trailing NUL for both hashes. Dot-join exact enclosing class identifiers and name, no parameters, arity, path, package or __init__.py exception. Count per file and logical_id from zero in source order | Hard Invariant | settled | ADR 0002 |
| F9-P | Both Symbol ranges cover first decorator @ or first class/async/def keyword through definition end | exclusive UTF-8 boundaries, BOM counted, CRLF preserved, 1-based lines and 0-based byte columns for every range | Hard Invariant | settled | FR-4 |
| F21-P | Each import statement contributes an import Chunk separate from declarations | one verbatim statement including aliases, comma lists and relative dots | Hard Invariant | settled | syntax_ts.rs pattern |
| F10-P | Python emits call, reference and implementation candidates | zero or one enclosing Symbol, no target id or project, resolved false | Hard Invariant | settled | model.rs |
| F25 | Queries widen each selected Python Symbol only within its Source File | equal path and logical_id required, reverse candidates require a unique same-file logical group by simple name | Hard Invariant | settled | ADR 0002 |
| F13-P | Python contributes an analysis exactly when source is present | disabled or unavailable only, zero compiler facts | Hard Invariant | settled | ADR 0001 |
| F26 | Response Envelope v2 labels Python entries in the four flat shared lists | mandatory language = python for those entries, protocol 1 unchanged | Hard Invariant | settled | 20261130-0001 |
| F17-P | Syntax navigation works offline in either status | zero network, LLM, embedding, credential or Python helper dependencies | Business Rule | settled | CLAUDE.md |

## Lifecycles

### Python Semantic Analysis — Total: yes

| From | Event | To | Guard | Status |
|---|---|---|---|---|
| any including absent | committed index | absent | no Python Source File | settled |
| any including absent | committed index | disabled | source present and semantic off including --no-semantic | settled |
| any including absent | committed index | unavailable | source present and --semantic | settled |

Reads and failed updates preserve the prior state. F19 still governs every commit.

## Temporality

| Fact / attribute | Instant or interval | Correction vs supersession distinguishable | Status |
|---|---|---|---|
| All Python facts including hashes, ranges, candidates and status | Snapshot at commit, served until replacement even when stale | No. Updates replace current facts atomically. No history required | settled |

## Deferred (with re-entry condition)

| Item | Category | Re-entry condition |
|---|---|---|
| Python compiler bindings | Relationships | A later milestone approves a Python Semantic Helper |

## Unknown

None.

## Extension Log

| Date | Change | Class | Result |
|---|---|---|---|
| 2026-12-16 | Admit Python as the deferred third Language and append its rules | addition | Existing language keys, constraints, history and enforcement stay intact |
