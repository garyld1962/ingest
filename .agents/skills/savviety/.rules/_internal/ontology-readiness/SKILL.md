---
name: ontology-readiness
description: "Reusable rubric defining ontology readiness for a requirements artifact — elicitation categories, item states, completeness and extension rules, the ONTOLOGY.md format, and a deterministic ontology score. Composed into _internal/aers-readiness; remedied interactively by /prd-create; consumed by /prd-validate, /ubiquitous-language --from-ontology, /prd-acceptance, /test-plan, and /spec-review-adversarial. Not user-invokable."
user-invocable: false
internal: true
kind: reference
---

# Ontology Readiness Rubric

Use this skill to evaluate or shape the **semantic** half of a requirements
artifact: what exists in the world the system is about, how it is identified,
what may be said about it, and what may not.

**Artifact:** `docs/prds/<slug>/ONTOLOGY.md`, beside the PRD it describes.

**Notation:** verbalized natural-language Relationships / Rules in Markdown. No OWL, no
RDF, no ORM diagram syntax. "A **Customer** places zero or more **Orders**" —
readable by a stakeholder, checkable by an agent.

## When to Use

- Scoring the semantic readiness of a PRD or an `ONTOLOGY.md`
- Composing the `Ontology:` verdict line into `_internal/aers-readiness`
- You need the authoritative definition of settled / deferred / unknown
- You need the authoritative `ONTOLOGY.md` format

## When NOT to Use

- You want an interactive interview to build or extend an ontology — use `/prd-create`
- You want to score the artifact's *structure* — use `_internal/aers-readiness`
- You want a glossary — use `/ubiquitous-language --from-ontology`, which derives one
- The domain is trivial by the test in **Automated ontology check** — do not manufacture modelling work

## Relationship to Other Skills

- Composes into `_internal/aers-readiness`: this rubric produces the `Ontology:` line and a capped composite contribution; aers-readiness owns the structural score.
- `/prd-create` is the interactive remedy — it runs this rubric's elicitation categories as an interview and writes the `ONTOLOGY.md`. It is an interview: never auto-invoke it.
- `/prd-validate` runs the closure pass (every noun and verb in Functional Requirements resolves to an ontology term; every Relationship / Rule constrained or explicitly marked; every state has an exit; no surviving homonym; every "shall" classified).
- `/ubiquitous-language --from-ontology` derives `UBIQUITOUS_LANGUAGE.md` as a view. When `ONTOLOGY.md` exists it wins; the glossary is regenerated, never hand-edited.
- `/prd-acceptance` and `/test-plan` consume the constraints: a uniqueness constraint is a duplicate-insert test, a mandatory role is a null-rejection test, a total lifecycle is an exhaustive transition test.
- `/spec-review-adversarial` uses the ambiguity categories below as a semantic lens.
- `/kickoff` and `/execute-prd` gate on the verdict, reached through aers-readiness.

## Interaction Rules

Applied by `/prd-create`, not by this rubric (a rubric asks nothing):

- Ask one question at a time.
- Prefer multiple-choice with a recommended default; explain why the question matters.
- Challenge ambiguity instead of smoothing over it. "Both, probably" is a homonym, not an answer.
- If the user says "you choose", propose a default and ask for confirmation.
- If the Identity Key, rule enforcement or history requirements are unclear, record `unknown`.

## Elicitation Categories

| Category | What to decide |
|---|---|
| Domain Boundary (UoD) | Which facts this system can represent at all. Distinct from Scope: Scope bounds the *work*, the Domain Boundary bounds *representable truth*. |
| Entity types and Identity Key (reference scheme) | What counts as one X, and how an X is identified. Catches the classic `user` = auth identity vs billing party collision. |
| Relationship / Rule (fact type) | State one relationship or rule per sentence. |
| Constraints | Mandatory/optional roles, uniqueness, frequency, subset/exclusion, ring, value domain. |
| Complete State Machine (lifecycle totality) | Legal states, legal transitions, and whether the transition table is **total** — every state has a defined exit or is explicitly terminal. |
| Audit History / Mutability (historisation) | Does a fact hold at an instant or over an interval? Is a correction distinguishable from a supersession? |
| Rule enforcement | A Hard Invariant (alethic) rules out invalid states in code or the schema. A Business Rule (deontic) requires validation, review or an alert. |
| Homonyms/synonyms | One term, two meanings; two terms, one meaning. |

**Ontology is not Data Models.** The ontology describes the world; `Data Models`
describes the representation. The ontology *feeds* `Data Models` and
`Closed Decisions`. Keep them separate or they collapse into each other within
a release, and the world becomes whatever the current schema happens to be.

### Item states

Every elicited item carries exactly one of three states. This is the single
definition of these words in this repo; other skills cite it rather than
redefining it.

| State | Meaning | Renders as | Score |
|---|---|---|---|
| `settled` | Decided. Maps to the AERS **Closed Decisions** section. | A row with an answer. | 0 |
| `deferred` | Out of the Domain Boundary this release, **plus the re-entry condition** that would bring it in. Maps to AERS **Open Decisions**. | A row in `## Deferred` with its condition. | 0 |
| `unknown` | Nobody has decided, or nobody knows. Also maps to **Open Decisions**. | A row in `## Unknown` with why. | 2 |

Deferred and unknown otherwise render identically as absence, and six months
later nobody can tell which they are looking at. As in the AERS rubric, do not
hide open decisions in narrative prose — they go in the table.

A `deferred` item **without** a re-entry condition is not deferred. Score it as
`unknown`. If a review shows most deferrals carry no condition, the marker has
degraded into a synonym for `unknown` and the scoring incentive has inverted.

**Deferral is free; silence is not.**

## Completeness and Extension

A greenfield PRD is not expected to produce a complete ontology. It produces a
*sufficient* one, extended feature by feature. These four rules make that safe;
without them the second feature's extension is a migration rather than an append.

**Rule 1 — breadth is discretionary, depth is not.** Which entities and fact
types appear at all is scoped to this release; adding entities later is purely
additive. But for every entity that *does* appear in the PRD, depth is governed
by Rule 2.

**Rule 2 — the mandatory core.** Four categories must be answered for every
in-scope entity, because deferring them produces revisionary rather than
monotonic growth:

| Must be Closed | Why it cannot wait |
|---|---|
| Identity Key | Changing how an X is identified breaks keys, foreign keys, integrations, and every cached identity assumption simultaneously. |
| Homonym resolution | Cheap now. If "account" ships as one table and later splits into billing entity and auth identity, it is a data migration. |
| Rule enforcement | Classify each rule as a Hard Invariant or a Business Rule before choosing a schema constraint, a validation check or an alert. |
| Audit History / Mutability | Decide whether each fact holds at an instant or over an interval. State whether this release must keep history. Missing historical data can be impossible to reconstruct. |

For example, “Price is point-in-time. This release keeps no price history”
closes both questions. The team can defer the distinction between correcting
a mistake and replacing a previously valid value.

Everything else is deferrable: frequency and subset/exclusion constraints, ring
constraints, Complete State Machine for unreachable states, open value domains,
correction-vs-supersession distinguishability, and any Relationship / Rule touching an
out-of-scope entity.

**Hard failure.** A mandatory-core item marked `deferred` or `unknown` scores
**2** regardless of how it is marked, and **caps the verdict at `Partial`** no
matter how low the total. These four are the entire load-bearing content of the
deferral scheme. The first time an Identity Key is deferred "just for the
spike", the extension path stops being additive. This is a failure, not a
warning.

**Rule 3 — three states per item, not two.** See **Item states** above. The Domain Boundary is what licenses a deferral: it is the positive, checkable claim that
these facts are not representable in this release. A deferral against a stub or absent Domain Boundary is not licensed: score it as `unknown` (**2**), the same as a deferral
with no re-entry condition.

**Rule 4 — additions append, revisions halt.** `/prd-create --extend` loads the
existing `ONTOLOGY.md` and interrogates only the delta declared by `scope:` and
`extends:`: new entities, plus any `deferred` item the new feature now touches.
That short delta interview is what makes the front-loaded greenfield cost worth
paying. Every change is classified into exactly one of two classes, and the
class is recorded in the Extension Log:

- **`addition`** — new entity, new Relationship / Rule, new optional role, a state appended to a lifecycle whose existing transitions were explicit, a loosened constraint. Appends freely.
- **`revision`** — one of exactly five kinds: changed Identity Key, homonym split, tightened constraint, changed rule enforcement, added history to existing data. Every downstream artifact (data models, tests, code) is now stale. Halt and surface.

## ONTOLOGY.md format

Location: `docs/prds/<slug>/ONTOLOGY.md`. Header field names are exact —
`/prd-create --extend` and `/prd-validate` read them.

```
# Ontology: <slug>
mode: greenfield | feature | refresh | rewrite
extends: docs/prds/<prev-slug>/ONTOLOGY.md | none
scope: <entities in this release>
uod: Representable: … / Not representable this release: …
seeded-from-code: yes @ <git sha> | no (--no-scan) | n/a (greenfield)
thesis: <one sentence>
status: settled N · deferred N · unknown N · mandatory core: complete | INCOMPLETE

## Entity Types
| Entity | Identity Key | Homonym resolution | Status | Source |

## Fact Types
| # | Verbalized Relationship / Rule | Constraints | Modality | Status | Source |
| F1 | A **Customer** places zero or more **Orders** | mandatory: Order→Customer; unique: Order.number | Hard Invariant | settled | interview |

## Lifecycles
### <Entity> — Total: yes | no (missing exits: …)
| From | Event | To | Guard | Status |
Terminal: …

## Temporality
| Fact / attribute | Instant or interval | Correction vs supersession distinguishable | Status |

## Deferred (with re-entry condition)
| Item | Category | Re-entry condition |

## Unknown
| Item | Category | Why unknown |

## Extension Log
| Date | Change | Class | Result |
```

Rules the format encodes:

- Every row carries `settled`, `deferred`, or `unknown`.
- Mandatory-core rows — Identity Key, homonym resolution, rule enforcement, Audit History / Mutability — can only be `settled`.
- The Constraints column may read `[unconstrained]`. It may never be blank: blank is an omission, `[unconstrained]` is a decision.
- `Source` is `interview`, `code:<file:line>`, or a path to a prior ontology. Items seeded from a code scan enter as `unknown` with a `code:` source until a human settles them — a scan reports what the code does, which is not evidence of what the domain requires.
- The Extension Log is append-only. `Class` is `addition` (appended) or `revision` (halted, then confirmed or rejected).

## Automated ontology check

Deterministic. Do not invent a variant.

**Per-category score**, over the eight **Elicitation Categories**, mirroring
`_internal/aers-readiness` so the two scores compose without a second scheme:

- **Present and substantive** — at least one concrete row or sentence specific to this work → **0 points**.
- **Present but stub** — heading or column exists, body is "TBD" / empty / generic boilerplate → **1 point**.
- **Missing entirely** → **2 points**.

Then, per **Item states**: an item marked `deferred` with a re-entry condition
scores **0**; `unknown` scores **2**; a mandatory-core item that is not `settled`
scores **2** and caps the verdict at `Partial`.

**High-risk semantic ambiguity categories**, each unresolved one adds **2 points**:

- entity with no Identity Key
- term used in a functional requirement but absent from the ontology
- non-total state machine
- Relationship / Rule with no constraint and no explicit `[unconstrained]` marker
- Hard Invariant/Business Rule conflation on a load-bearing rule
- missing time or history requirements on a fact that visibly changes over time
- surviving homonym

**Score each defect once.** The per-category score and the ambiguity list never
both fire for the same defect. A mandatory-core failure and its matching
ambiguity category — entity with no Identity Key, surviving homonym,
unclassified rules, missing time or history requirements — score **2** in total, not 4,
plus the cap at `Partial`. The ambiguity categories charge only defects the
per-category score did not already charge.

**Constraints boundary.** Generic constraint text — "standard validation",
"usual rules" — is a **Constraints** category stub, **+1**, charged once for the
section however many rows read that way. The `Relationship / Rule with no constraint`
ambiguity category fires only when a constraint cell is **blank or absent**;
`[unconstrained]` and generic-but-present text do not fire it.

**Mode-aware scoring.** In `greenfield` and `refresh`, score the whole ontology.
In `feature` and `rewrite`, score per category over the **delta rows only**. The
delta is the new entities plus any `deferred` item the feature now touches —
which is exactly what `scope:` and `extends:` declare (Rule 4). Pre-existing
closed rows are not re-scored, and a category with no delta rows scores **0**.
Any `revision` entry in the Extension Log is flagged in the verdict, and the
rule covers all four modes: in `feature` mode it is a halt condition for callers
(`/kickoff` and `/execute-prd` route it through their reopened-decision halt);
`refresh` mode follows the `feature` rule, so any `revision` entry halts the same
way; in `greenfield` mode a `revision` entry is itself a defect — nothing existed
to revise — and halts the same way; in `rewrite` mode it must be matched by a
confirmed closed decision in the PRD, and is a halt if it is not.

**Trivial domain.** Count the entity types the artifact itself **defines or
changes** — introduces, adds fields to, or specifies states for — across its
Functional Requirements and any Data-Models-equivalent section (persistence
model, schema, entity list). Entity types the artifact merely references from
existing code, or edits around without redefining, do not count. This count is
**mode-independent**: the rule only fires when `ONTOLOGY.md` is missing, so
there is no `mode:` field to read and none may be guessed. If the count is fewer
than three **and** the artifact declares no state or status field of its own,
the domain is trivial: a missing `ONTOLOGY.md` reports
`Ontology: Absent (trivial domain)`, contributes **0** to the composite, and
never halts a caller. Modelling theatre is a real cost; proportionality comes
from auditable deferral, not from ceremony over a two-noun domain.

### Verdict

```
Ontology: Ready / Partial / Absent
```

| Total points | Verdict | Caller behavior |
|---|---|---|
| `0–2` | **Ready** | Proceed. |
| `3–6` | **Partial** | Suggest `/prd-validate` to the operator — its closure pass settles `unknown` rows and incomplete mandatory core on entities the ontology already carries; suggest `/prd-create --extend` only when the delta is new entities. Do not auto-invoke either. In autonomous mode, log the gap list as a known risk and proceed. |
| `7+`, or `ONTOLOGY.md` missing on a non-trivial domain | **Absent** | Log a known risk. Combined with a structural verdict of `Partially ready` or worse, halt. Callers halt only on a **bare** `Absent`; `Absent (trivial domain)` never halts and contributes 0. |

```
Composite contribution: Ready → 0, Partial → +2, Absent → +4 (cap 4)
```

**Composite** means `_internal/aers-readiness`'s structural points **plus** the
contribution above, compared against its bands — `0–2` Ready, `3–6` Partially
ready, `7+` Not ready — which this rubric leaves unchanged. This rubric's own
point total feeds only the `Ontology:` line and never enters the structural
count directly.

The cap is load-bearing. Uncapped, the per-category and ambiguity charges above
would let ontology gaps alone flip an artifact from one structural band to the
next — jamming `/kickoff` and `/execute-prd` on every artifact written before
this rubric existed. Ontology gaps get their own verdict line; they do not
dominate the structural score.

**Suggest, don't auto-invoke.** `/prd-create` is an interview, not a gate; the
interaction boundary and its rationale are defined once, in
`_internal/aers-readiness` § *Why "suggest, don't auto-invoke"*, and apply here
unchanged.

## Worked example

`docs/prds/2026-09-02-order-capture/ONTOLOGY.md`, deliberately partial. Header:

```
mode: greenfield
extends: none
scope: Customer, Order, OrderLine, Product
uod: Representable: orders placed by one customer against catalogue products, and their fulfilment state. Not representable this release: partial shipments, returns, multi-currency pricing, customer merges.
seeded-from-code: n/a (greenfield)
thesis: Capture a customer's order against catalogue products and track it to fulfilment.
status: settled 14 · deferred 6 · unknown 0 · mandatory core: complete
```

The mandatory core is `settled`.

- The CRM issues `Customer.customer_number`. The other Identity Keys are
  `Order.order_number`, `(Order, line_no)` for `OrderLine`, and `Product.sku`.
- “Account” meant both `Customer` and `LoginIdentity`. Only `Customer` falls
  within the Domain Boundary.
- Four rules are Hard Invariants. The fifth is a Business Rule that prevents
  an Order from shipping before payment clears.
- `Product.price` holds at an instant. This release keeps no price history.

Six deferred items, each with a re-entry condition:

| Item | Category | Re-entry condition |
|---|---|---|
| `Shipment` lifecycle | Complete State Machine | When partial shipments enter scope |
| Subset constraint: OrderLine.discount ⊆ Product.eligible_discounts | Constraints | When promotional pricing ships |
| Ring constraint on Customer.referred_by | Constraints | When referrals ship |
| Currency value domain | Constraints | When a non-GBP market opens |
| Correction vs supersession on Order.total | Audit History / Mutability | When finance requires a restatement audit trail |
| `Return` entity and its Relationships / Rules | Entity types | When returns enter scope |

Score, line by line:

| Category | Finding | Points |
|---|---|---|
| Domain Boundary | Both halves stated, names the excluded facts | 0 |
| Entity types + Identity Keys | Four entities, each with an Identity Key | 0 |
| Relationships / Rules | Five verbalized, one predicate each | 0 |
| Constraints | Present, but three of five rows read "standard validation" rather than a named constraint kind — generic boilerplate, so a category stub per **Constraints boundary**. No cell is blank, so the Relationship / Rule ambiguity category does not fire | 1 |
| Complete State Machine | `Order` table marked `Total: yes`, terminal states `Cancelled`, `Delivered`; `Shipment` deferred with condition | 0 |
| Audit History / Mutability | Instant-vs-interval declared for `Product.price` and `Order.placed_at`, Audit History / Mutability scope stated; the `Order.total` correction-vs-supersession row is deferrable, not core, and carries a condition | 0 |
| Rule enforcement | All five rules labelled Hard Invariant or Business Rule | 0 |
| Homonyms/synonyms | "account" resolved; no survivor | 0 |
| Deferred items (6) | All carry a re-entry condition | 0 |
| Mandatory core | Complete — no cap applied | 0 |
| Ambiguity categories (7) | None fire | 0 |
| **Total** | | **1** |

```
Ontology: Ready
```

Total `1` is inside `0–2`. The margin is thin on purpose: one more stub, or any
single ambiguity category firing, moves this to `Partial`. Had any one of the
six deferrals lost its re-entry condition it would score `unknown` (2), and the
artifact would land at `3` — `Partial`. Had the `Customer` Identity Key been
among the deferrals, the mandatory-core cap would force `Partial` at any total.

## Contract

- **Inputs:** a requirements artifact (PRD, AERS, spec), and optionally `docs/prds/<slug>/ONTOLOGY.md`. For `feature` and `rewrite` modes, also the prior ontology named by `extends:`.
- **Preconditions:** the artifact is text and readable. This is a reference rubric, not an interview — `/prd-create` is the interactive remedy and requires a supervising human.
- **Outputs:** an `Ontology: Ready / Partial / Absent` verdict line; a capped composite contribution per **Automated ontology check**; a gap list keyed to the eight elicitation categories, the ambiguity categories, and any `revision` entry in the Extension Log.
- **Postconditions:** callers act per the verdict thresholds; existing closed rows are preserved; the Extension Log stays append-only; no `deferred` item is silently converted to `settled`.
- **Failure modes:** artifact unreadable → `Ontology: Absent` with the file-access error in the gap list. `ONTOLOGY.md` missing on a non-trivial domain → report `Absent`, never fabricate an ontology to close the gap. Mandatory-core item not `settled` → `Partial` at best, regardless of total. `revision` entry in `feature`, `refresh`, or `greenfield` mode → halt and surface, do not score past it. Code-seeded rows presented as `settled` without human confirmation → treat as `unknown`.
