# Ontology: Savviety PRD-to-Code Pipeline

```text
mode: refresh
extends: none
scope: Specification → Planning → Build & Verify → Release Sign-off
uod: Representable: requirements, scoped work, run evidence, issue history and release decisions / Not representable this release: standalone personal skills, platform CLI internals or deployment status.
seeded-from-code: yes @ 7a886fea43fade1f23c941b29f025dd490916073
thesis: A Lead Engineer can trace a signed candidate back to its requirements, executed Checks and explicitly carried risks.
status: settled 110 · deferred 0 · unknown 0 · mandatory core: complete
```

## Domain Boundary (UoD) and architecture

Savviety v1 supports Claude, Codex, AGY and Copilot. A **phase** groups work by its delivery purpose. A **Stage** is a named entry in a run's evidence. The four phases cover human choices before and after the Orchestrator's run. Installing a tool or deploying a signed candidate lies outside this boundary.

```mermaid
flowchart TB
    subgraph H["Human judgment"]
        PO["Product Owner"]
        LE["Lead Engineer"]
    end
    subgraph Delivery["Four phases"]
        S["Specification · Spec Package"] --> P["Planning · Execution Plan"]
        P --> B["Build & Verify · Pipeline Run"]
        B --> R["Release Sign-off · signed candidate"]
    end
    PO --> S
    LE --> P
    LE --> R
    B --> O["Deterministic code · run.py and Verifier"]
    O -->|next assignment| Host["Host Session"]
    Host -->|bounded assignment| Agents["Stateless agents · Implementer, Reviewer, Triage Judge, Fixer"]
    Agents -->|patch, report or question| Host
    Host -->|step ID and result| O
    Host -->|escalation| LE
    O -->|frozen Run Receipt| R
```

## Entity Types

### Actors and roles

A role identifies a responsibility. Its Identity Key (reference scheme) is the human's authority for a change, the run ID for the engine, the active checkout session, or the bounded assignment for a subagent. One person may hold both human roles. Reviewers and judges may write their assigned evidence files. Only the Lead Engineer signs.

| Role | Identity and remit | Reads, writes and authority | Status |
| --- | --- | --- | --- |
| Product Owner | Human responsible for the Spec Package of a named product change. | Reads requirements and escalated questions. Owns the PRD and closes product choices in the specification. | settled |
| Lead Engineer | Human accountable for delivery of a named plan and for the round signed under their name. | Reads the plan, evidence and open Findings. Sets the quality bar, runs the pipeline, records decisions and signs the release candidate. | settled |
| Orchestrator | Deterministic Python process driving the current run ID for a plan. | Reads plan, ledger, Git and returned work. Selects steps, calls the Verifier, records completions, proves fixes and freezes the receipt. Makes no model calls. | settled |
| Host Session | Interactive AI session serving the Lead Engineer in a checkout. | Runs preflight, launches the bounded assignments named by the Orchestrator, returns their IDs and brings unresolved questions to the Lead Engineer. | settled |
| Implementer | Stateless coding agent assigned one Task attempt. | Reads the Task, contracts and dependencies. Writes code and tests within `write_scope`, or reports a gap with evidence. Completion belongs to the ledger. | settled |
| Reviewer | Read-only specialist assigned a lens and review round. | Reads the diff, tests and spec. Writes its requested report with evidence and limits of inspection. Has no product-code or release authority. | settled |
| Triage Judge | Read-only fact-checker assigned a report, batch or second pass. | Reads claims against code and spec. Writes the requested verdict with references, duplicate links and facts for Triage Policy. Cannot authorize a patch or sign. | settled |
| Fixer | Stateless patching agent assigned one failing Check or eligible Defect. | Reads the failure and permitted scope. Submits a minimal patch and the requested test or proof materials. The Orchestrator runs the independent verification. | settled |

### Canonical work units and artifacts

The last column maps each entity directly to its current representation. Run-local filenames below are relative to `docs/runs/<run-id>/`. A Spec Package's ontology describes its product domain. This repository's root ontology describes the delivery system.

| Entity | Identity Key | Meaning | Current file, field or script | Status |
| --- | --- | --- | --- | --- |
| Spec Package | Repository and package slug | Owned set of requirements and engineering decisions for one change. | `docs/prds/<slug>/` | settled |
| PRD | Spec Package and `PRD.md` | Product Requirements Document defining intended behavior and measurable acceptance criteria. | `PRD.md`, referenced by plan `source_prd` | settled |
| User Story | Its entry in the upstream requirements | Statement of user need that motivates one or more acceptance criteria. | PRD narrative or upstream requirement reference | settled |
| Domain Ontology | Domain and owning package or repository | Defines what exists, how to identify it and which rules hold. This root document governs the pipeline itself. | `ONTOLOGY.md` at root or beside a product PRD | settled |
| Technical Spec | Spec Package and `AERS.md` | Agent-Executable Requirements Spec recording engineering contracts, closed choices and Test Cases. | `AERS.md` beside the PRD | settled |
| Glossary | Owning Domain Ontology | Reader's view of that ontology's vocabulary. | `UBIQUITOUS_LANGUAGE.md` in a Spec Package, `docs/UBIQUITOUS_LANGUAGE.md` here | settled |
| Execution Plan | Repository and plan folder | Executable index of contract-bounded Tasks, dependencies and Checks for the work selected from a PRD. | `docs/plans/<slug>/plan.md` and sibling `tasks/` | settled |
| Task | Execution Plan and positive Task number | One self-testing vertical change with declared dependencies and a bounded set of writable paths. | `tasks/NN-*.md`, `task`, `depends_on`, `write_scope`, `test_cases`, `**Acceptance:**` | settled |
| Model Tier | Tier value within a run's configuration | Selects the model for an assignment. The canonical Task choices are `fast` and `deep`. | Task `lane` and `lane_reason`, run `task_models`, receipt task `lane` and `model` | settled |
| Completion Ledger | Execution Plan and its committed ledger path | Evidence of completed Tasks, with the Task hash and checked commit for each entry. | `ledger.jsonl` beside `plan.md`, read at `HEAD` by `ledger.py` | settled |
| Pipeline Run | Repository and `run_id` | One execution of an Execution Plan against a base commit. A successor has its own ID and evidence. | `docs/runs/<run-id>/`, active state in the common Git directory | settled |
| Stage Result | Pipeline Run and receipt Stage name | One recorded outcome of a named Stage in this run. | `stages[].name`, `result`, `skip_reason`, `recorded_at` | settled |
| Check | Kind, command, Task ID if scoped, expected exit if applicable | A mechanical obligation such as a Task command, required Test Case, or repository build. Evidence binds an observation to a commit. | `required_checks[]`, `evidence[].checks[]`, `verify.py` | settled |
| Review Report | Run ID, Stage and review round | Checked record of what reviewers inspected, what they could not verify, Findings and the review outcome. | `reports/<stage-slug>-r<round>.json` | settled |
| Finding | Run ID and `F-<n>` | Reported observation with evidence and a fingerprint. Several reports can cite the same Finding. | `receipt.json` → `findings[]`, `fingerprint`, `reports`, `history` | settled |
| Defect | Run and grouped Finding IDs, provisionally `X-<n>` in the second pass | One suspected underlying fault grouped for a single triage outcome. The judge can reject the claim. | `run_judging.py` second-pass `fault`, final `faults.json` → `faults[].ids` and, when judged, `lead` | settled |
| Tracked Issue | Repository and `I-<hex>` | Cross-run record keyed by file, rule and target. Its sightings connect related run-local Findings. | `docs/issues/I-<hex>.json`, first ten hex digits of SHA-256 over the three newline-separated values | settled |
| Issue Log | Repository and `docs/issues/` | Collection of Tracked Issues with a regenerable index. | `issue_log.py sync`, per-issue JSON and `docs/issues/INDEX.md` | settled |
| Run Receipt | Pipeline Run and its receipt | Machine-readable evidence and a Markdown rendering of the same run, frozen at termination. | `receipt.json` and `receipt.md` | settled |
| Run Report | Pipeline Run and report path | Human-readable account assembled from the receipt, issues, available decisions and narrative. | `report.html`, produced by `run_report.py` | settled |
| Sign-off Record | Run ID, receipt digest and numbered round | History of human decisions, repair evidence, rechecks and signatures over a candidate and target. | `decisions.json` → `rounds[]`, managed by `dispose.py` | settled |
| Release Approval | Run, latest round and validation context | Computed answer `ACCEPTED` or `NOT ACCEPTED` for the evidence and signature presented. | `validate_receipt.py --run-dir`, optionally `--git`, calls `dispose.acceptance` | settled |
| Release Attestation | Pipeline Run and signed round represented | Client-facing record of the signed candidate, signer and recorded provenance. | `certificate.md` built by `certificate.py` from a frozen receipt and signed round | settled |
| Decision Record | Plan slug and sequence number | Durable engineering choice with reasoning, consequences and a condition for revisiting it. | `docs/decisions/<plan-slug>/<NNNN>-<slug>.md`, `supersedes` and `superseded_by` | settled |
| Postmortem | Run ID and postmortem filename | Retrospective connecting delivery evidence to actionable lessons. | Run-local `postmortem.md` and `postmortem.json`, timestamped sibling pair on a subsequent manual analysis | settled |

## Homonym ban

Use the left column in requirements, interfaces and walkthroughs. The rubric's literal status marker `settled` means **Closed** for a specification item. The distinctions here also apply to historical records that use a single word for several decisions.

| Canonical term | Ambiguous wording | Resolution | Status |
| --- | --- | --- | --- |
| Closed | a settled spec | The Product Owner has decided the requirement. | settled |
| Auto-resolved | a settled Finding | Qualifying Check evidence or a supported judge disposition/proved repair removes the need for a decision at freeze. | settled |
| Pinned | a settled issue | A Tracked Issue marked Accepted or Dismissed keeps its state on automatic sync. | settled |
| Reconciled | a settled disagreement | The second-pass Triage Judge resolved conflicting facts across groups. | settled |
| Parked | parked after failed tests | A Task is suspended on a question or dependency. Its Task Checks are excluded. | settled |
| Blocked | parked after three failures | A Task exhausted three attempts. Its Checks remain required. | settled |
| Incomplete Tasks | parked as a summary | The receipt lists IDs of both Parked and Blocked Tasks. | settled |
| PRD Acceptance | acceptance (Stage) | Review delivered behavior against in-scope PRD criteria. | settled |
| Task Check | acceptance (Task) | Execute the Task's `**Acceptance:**` command against its expected exit. | settled |
| Waive | accept a Finding | A named engineer takes the risk and records why. | settled |
| Approve | accept the review | Outcome of a Review Report. | settled |
| ACCEPTED | accept the release informally | Release Approval computed from a signed round and its evidence. | settled |
| Continue / Restart / Follow-on Run | start it again | `run.py next` drives this run, `run.py restart` replaces a stopped run, `run.py follow-on` starts answered work after Success. | settled |
| Regression Test (Red-Green Proof) | the Fixer says it passed | Run the same test with the code fix removed and restored, requiring failure then success. | settled |
| Mutation Proof | break-it check | Temporarily introduce a behavior-breaking mutation. The repaired test must fail with it and pass after removal. | settled |
| Task / User Story | story for executable work | A Task has paths and Checks. A User Story states an upstream need. | settled |
| Finding / Defect / Tracked Issue | issue for every review comment | A claim has an F-ID, a triage group links claims, and an I-ID connects sightings across runs. | settled |

## Fact Types

A **Relationship / Rule** (fact type) states a checkable relationship. A **Hard Invariant** (alethic) is enforced by schema or code. A **Business Rule** (deontic, policy/validation) directs a person or agent and can require review or validation. The source label `interview` denotes the supplied product decisions. Code references identify the existing implementation in `shared/workflow-contracts/scripts/`. The status count covers roles, entities, homonyms, fact types, transition rows and temporality rows.

| # | Relationship / Rule | Constraints | Modality | Status | Source |
| --- | --- | --- | --- | --- | --- |
| F1 | The Product Owner closes product decisions in the Spec Package. | One package per change slug. A User Story supplies upstream intent. The PRD owns acceptance criteria, the Domain Ontology defines terms, the Technical Spec binds interfaces, and the Glossary derives from its ontology. | Business Rule | settled | interview |
| F2 | An Execution Plan assigns work to Tasks. | One or more numbered Tasks per runnable plan. Each Task owns a vertical change and its tests. Freeze shared interfaces before dependent Tasks use them. An Implementer reports an ambiguity to the Host Session for escalation. | Business Rule | settled | interview |
| F3 | A Task selects a Model Tier for its Implementer. | Zero or one explicit tier per Task, paired with a reason. A fast attempt that needs a retry uses the deep model. With no tier the current runner selects deep. | Hard Invariant | settled | `code:run.py:438` |
| F4 | The Orchestrator records Task completion in the Completion Ledger. | One current standing entry per Task at most. It needs passing Checks, clean tracked files, no uncommitted new file in scope, a matching Task hash and an ancestor commit. Dependencies must also stand at compatible commits. | Hard Invariant | settled | `code:ledger.py:232` |
| F5 | A Pipeline Run records a Stage Result for each receipt Stage at freeze. | Exactly one per name in receipt order. A skipped Stage needs an allowed reason for that Stage. Freeze fills gaps with Not reached. | Hard Invariant | settled | `code:run_receipt.py:358` |
| F6 | The Run Receipt states Gates on the candidate. | Exactly one passed/failed value at freeze. For Success, derive required Checks from the matching plan, excluding only Parked Tasks, plus configured repository commands. Each needs a last matching pass on clean evidence at the candidate. A missing or changed plan fails Gates. Other endings have failed Gates and an empty failure list. | Hard Invariant | settled | `code:run_receipt.py:358` |
| F7 | The Run Receipt counts Pending Decisions at freeze. | One count over Findings. Auto-resolve a Verified Check only with passed Gates, or a judged Finding with a dismissal, duplicate, deferral or Verified fix. Other Findings count once each. Later engineer decisions live in the Sign-off Record. | Hard Invariant | settled | `code:validate_receipt.py:210` |
| F8 | The Run Receipt lists Incomplete Tasks. | One list of recorded Parked and Blocked IDs in receipt order. Only Parked Tasks drop out of required Checks. A blocked Task still owes its Checks. | Hard Invariant | settled | `code:validate_receipt.py:225` |
| F9 | A Reviewer reports Findings through a named lens. | A Review Report cites zero or more run-local Finding IDs. The Reviewer states what was inspected and what remains unverified. Several lenses can identify the same fault. | Business Rule | settled | interview |
| F10 | The Triage Judge supplies facts for Triage Policy. | One usable group has one or more Findings. The policy selects one outcome per Defect, using reality, spec support, need for an owner, severity, proof and scope. A missing usable verdict leaves a decision open. | Hard Invariant | settled | `code:run_judging.py:611` |
| F11 | The Orchestrator proves the Fixer's proposed Defect repair. | One Defect per assignment. Keep a patch only after independent proof and applicable checks. A failed proof removes it. If the final whole-plan Checks fail with fixes in place, remove the fixes and recheck. | Hard Invariant | settled | `code:run.py:2596` |
| F12 | The Issue Log links a Tracked Issue to run sightings. | At most one sighting per issue per run. Exclude Check Findings. A duplicate credits the lead issue. A later sighting preserves a Pinned issue and a person-set severity. | Hard Invariant | settled | `code:issue_log.py:271` |
| F13 | A Follow-on Run refers to a successful predecessor. | One predecessor per follow-on. Require at least one genuinely Parked Task, a committed Success receipt, candidate ancestry, clean tracked files, a valid plan and a committed spec/plan answer or a proved fix linked to a parked question. | Hard Invariant | settled | `code:run.py:3131` |
| F14 | The Lead Engineer records release decisions in the Sign-off Record. | One or more decisions may cover a Finding over time. Waivers and dismissals require a reason and a named engineer. A fix request stays open for a later round's recheck. The Product Owner resolves product intent. | Business Rule | settled | interview |
| F15 | Release Approval depends on the latest signed round. | One derived answer per validation. Require a valid frozen Success receipt and cited reports, receipt-bound decisions, consistent round chain and evidence digests, passing current Gates, zero open IDs, required re-review, and a matching signature acknowledging exactly the Incomplete Tasks. | Hard Invariant | settled | `code:dispose.py:1152` |
| F16 | Git verification binds Release Approval to the checkout. | Each later round candidate descends from the previous one. The latest is in HEAD. Later commits may touch only this run's folder and the Issue Log. The target ref still resolves to the signed revision. | Hard Invariant | settled | `code:dispose.py:1121` |
| F17 | A Run Report renders a Pipeline Run. | One current HTML report per run folder. Signed rounds can also produce a Release Attestation. Both views take their facts from the underlying records. | Business Rule | settled | interview |
| F18 | A Decision Record preserves a choice for later work. | One choice per record. A superseding record links to the earlier decision. | Business Rule | settled | interview |
| F19 | A Postmortem examines run evidence. | Zero or more analyses per run. Each names the run and preserves its own findings on tool use or requirements fit. | Business Rule | settled | interview |

### Reading the Three Objective Facts

| Fact at freeze | Read it as | At sign-off |
| --- | --- | --- |
| **Gates** | Which required Checks passed on the candidate, with individual failures if applicable. A pass on an earlier commit cannot cover a missing pass here. | A repair round runs the original obligations again and records its own evidence. |
| **Pending Decisions** | How many Findings still need a human decision at freeze. A reviewer marking a claim verified is insufficient by itself. | Read the latest decisions, added Findings, overrides and rechecks to see what remains open now. |
| **Incomplete Tasks** | Which recorded Task IDs ended Parked or Blocked. A dependent may point to the Task it waits on. | The signature must acknowledge exactly this list. Acknowledgment cannot turn failed Gates green. |

Validate the run folder offline with `validate_receipt.py --run-dir <run-dir>`. Add `--git` in the intended checkout to verify the candidate chain and the current target ref. The offline validator uses the stored required Checks and evidence. The live verification also checks every intervening commit for product changes, even if a later commit reverted one. Read the printed approval line. A valid receipt lacking a decisions file prints `NOT ACCEPTED` and can exit zero.

## Lifecycles

Each Complete State Machine (lifecycle totality) has explicit exits or a terminal state. The tables describe valid events. An unmet guard cannot advance the state. Terminal means terminal for the stated run, round or automatic update. New runs and repair rounds retain earlier evidence.

### Pipeline Run — Total: yes

| From | Event | To | Guard or terminal meaning | Status |
| --- | --- | --- | --- | --- |
| Running | Continue | Running | Return the next assignment or the same open attempt. A session interruption spends no attempt. | settled |
| Running | Stop | Blocked | Unready PRD, exhausted attempts, failed checkpoint or invalid required work. Parking all remaining work with nothing built also stops the run. | settled |
| Running | Finish | Success | Record the final Stage results, freeze and commit the receipt. Release sign-off is a later decision. | settled |
| Blocked | Continue | Blocked | Return the stop reason. The working receipt remains unfrozen until Restart. | settled |
| Blocked | Restart | Running (new ID) | Valid plan on the same branch. Freeze the stopped receipt as Blocked, retain the original base and standing ledger entries, reset attempt counts. | settled |
| Success | Continue | Success | The original run is terminal. Its frozen receipt stays available. | settled |
| Success | Follow-on | Running (new ID) | Apply the follow-on guards in F13. Base the successor on HEAD. Keep predecessor evidence separate. | settled |

```mermaid
stateDiagram-v2
    [*] --> Running
    Running --> Running: Continue
    Running --> Blocked: Stop
    Running --> Success: Finish
    Blocked --> Blocked: Continue
    Blocked --> Running: Restart creates new ID
    Success --> Running: Follow-on creates new ID
```

### Task — Total: yes

| From | Event | To | Guard or terminal meaning | Status |
| --- | --- | --- | --- | --- |
| Pending | Dispatch, retry or wait | Pending | Dependencies must stand before dispatch. An open attempt can continue. A failed attempt below the limit can retry. | settled |
| Pending | Verify and record | Done | Passing Checks earn a committed ledger entry. A standing prior entry can satisfy this Task. | settled |
| Pending | Question remains or dependency parked | Parked | A question survives report judging, or the Task depends on suspended work. Independent Tasks can continue. | settled |
| Pending | Third failed attempt | Blocked | The run stops. The Task still owes its Checks. | settled |
| Done / Parked / Blocked | End of this run | Same (terminal) | A different run evaluates ledger standing and eligibility again. A proved answer permits a Follow-on Run. | settled |

```mermaid
stateDiagram-v2
    [*] --> Pending
    Pending --> Pending: Wait or retry
    Pending --> Done: Ledger entry stands
    Pending --> Parked: Question or dependency
    Pending --> Blocked: Three attempts spent
    Done --> [*]
    Parked --> [*]
    Blocked --> [*]
```

**Pending** is derived before an outcome exists. The receipt stores completed attempt outcomes as `done`, `parked` or `blocked`. Before parking, the judge can return a question once to the Implementer with an in-scope answer from the spec. A Follow-on Run starts with fresh parking state. It requires one answer for the run, so any Task whose question remains open can park again.

### Stage Result — Total: yes

| From | Event | To | Guard or terminal meaning | Status |
| --- | --- | --- | --- | --- |
| Unrecorded | Stage completes | Passed | Its required work met the Stage contract. Review Findings can still need decisions. | settled |
| Unrecorded | Stage fails | Failed | Record the failure of the Stage that ran. | settled |
| Unrecorded | Allowed skip | Skipped(reason) | Store a permitted reason for that Stage, e.g. no milestones for Milestone review. | settled |
| Unrecorded | Freeze reaches a missing entry | Not reached | The run ended before a result was recorded. | settled |
| Passed / Failed / Skipped(reason) / Not reached | Result recorded | Same (terminal) | One result per Stage per run. Later attempts at the plan have a different run ID. | settled |

```mermaid
stateDiagram-v2
    [*] --> Unrecorded
    Unrecorded --> Passed: Work met contract
    Unrecorded --> Failed: Work failed
    Unrecorded --> Skipped: Permitted reason
    Unrecorded --> NotReached: Missing at freeze
    Passed --> [*]
    Failed --> [*]
    Skipped --> [*]
    NotReached --> [*]
```

Schema v5 Stage order is PRD validation, Planning, Implementation, Milestone review, Checkpoint, Domain review, Adversarial review, Documentation pass, Plan alignment and PRD acceptance. The Python runner records the Adversarial review as skipped when unsupported. Allowed skip reasons and their Stage-specific guards live in `validate_receipt.py` (`SKIP_STAGES`).

### Finding and Defect triage — Total: yes

| From | Event | To | Guard or terminal meaning | Status |
| --- | --- | --- | --- | --- |
| Reported | Judge supplies checked facts | Judged | Group related Findings. Reconcile conflicts in a second pass where needed. | settled |
| Reported | Independent Check passes / no usable judgment | Auto-resolved / Pending Decision | A Verified Check with passed Gates is closed by evidence. An unjudged review claim still needs a decision. | settled |
| Judged | Policy admits a fix and independent proof holds | Auto-Fixed & Proved | Auto-fix enabled, proof succeeds, patch survives final Checks. | settled |
| Judged | Record a lower-severity Defect | Deferred | Automatic deferral enabled, severity medium or low, and the Defect did not stop a Task. | settled |
| Judged | Drop or group a claim | Dismissed / Duplicate | All judges reject the claim, or another Finding represents the same Defect. Retain the duplicate link. | settled |
| Judged | Escalate | Pending Decision | Owner needed, serious Defect recorded, auto-action disabled without other closure, missing proof for an eligible repair, or patch removed. | settled |
| Auto-resolved / Auto-Fixed & Proved / Deferred / Dismissed / Duplicate | Freeze or engineer override | Same (terminal at freeze) / Engineer Decided | A judge-backed resolution can be overruled in the Sign-off Record. A Check closed by Gates alone takes no decision. | settled |
| Pending Decision | Waive, dismiss or request a fix | Engineer Decided | Record actor, reason, IDs and round. With no decision, the Finding stays pending. | settled |
| Engineer Decided | Waive or dismiss | Engineer Decided (closed) | Decision stands unless superseded in an unsigned round. The original receipt stays frozen. | settled |
| Engineer Decided | Recheck requested fix | Rechecked | In a later round, record evidence and whether the fix held. | settled |
| Rechecked | Fixed / still present | Rechecked (closed) / Pending Decision | A fixed recheck closes the request. A still-present Finding stays open for another decision. | settled |

```mermaid
stateDiagram-v2
    [*] --> Reported
    Reported --> Judged
    Reported --> AutoResolved: Verified Check and passed Gates
    AutoResolved --> [*]
    Reported --> PendingDecision: No usable verdict
    Judged --> Proved: Patch proved and kept
    Judged --> Deferred
    Judged --> Dismissed
    Judged --> Duplicate
    Judged --> PendingDecision
    Proved --> [*]: At freeze
    Deferred --> [*]: At freeze
    Dismissed --> [*]: At freeze
    Duplicate --> [*]: At freeze
    Proved --> EngineerDecided: Override
    Deferred --> EngineerDecided: Override
    Dismissed --> EngineerDecided: Override
    Duplicate --> EngineerDecided: Override
    PendingDecision --> EngineerDecided
    EngineerDecided --> [*]: Waive or dismiss
    EngineerDecided --> Rechecked: Later repair round
    Rechecked --> [*]: Fixed
    Rechecked --> PendingDecision: Still present
```

**Triage Policy** is the ordered decision table in `run_judging.py`. Drop when no judge finds the fault real. Ask the Product Owner first for an unresolved spec choice. An auto-fix candidate needs a usable proof, sufficient impact or explicit spec support, and an estimate within three files. A Task-stopping fault counts as high impact for routing. A repair to a test can qualify when the spec states the rule and the test can be proved. Remaining real Defects are recorded. Only eligible lower-severity records may be automatically deferred. A mere suggested fix leaves the Finding open.

### Tracked Issue — Total: yes

| From | Event | To | Guard or terminal meaning | Status |
| --- | --- | --- | --- | --- |
| Unseen | First eligible sighting | Mapped state | Create one I-ID for the fingerprint. Map the Finding as described below. | settled |
| Open / Needs decision / Deferred | Later eligible sighting | Mapped state | Use the new run's representative state. Keep a person-set severity. | settled |
| Fixed | Later eligible sighting | Mapped state | Record that the issue came back. A fix proved in the same run can yield Fixed again. | settled |
| Accepted / Dismissed | Later eligible sighting | Same (Pinned) | Append only the new run ID. Both states are terminal for automatic state updates. | settled |
| Any existing state | No new eligible sighting | Same | Repeated sync of a run has no effect. A duplicate-only sighting can add a run ID without changing state. | settled |

```mermaid
stateDiagram-v2
    state "Map the new sighting" as Map
    [*] --> Map
    Map --> Open
    Map --> NeedsDecision
    Map --> Deferred
    Map --> Fixed
    Map --> Accepted
    Map --> Dismissed
    Open --> Map: Later sighting
    NeedsDecision --> Map: Later sighting
    Deferred --> Map: Later sighting
    Fixed --> Map: Later sighting
    Accepted --> Accepted: Sighting only
    Dismissed --> Dismissed: Sighting only
```

**Mapped state** uses the representative Finding. A dismissal, owner-decision disposition or deferral maps to Dismissed, Needs decision or Deferred. Otherwise Verified maps to Fixed, Accepted risk to Accepted, and other cases to Open. When several Findings share a key, choose the earliest applicable state in the sequence Open, Needs decision, Deferred, Fixed, Accepted, Dismissed. Take the description from the highest severity. Signing a waiver in `decisions.json` and syncing a frozen receipt are separate operations.

## Action vocabulary

| Action | Observable effect |
| --- | --- |
| Validate | Check a document, schema or recorded relationship against a contract, such as whether a receipt cites valid Review Reports. |
| Verify | Run a Check or compare recorded evidence with a required Check at the candidate commit. The Verifier is deterministic code in `verify.py`. |
| Review | Inspect a diff, tests and spec through a named lens. Report evidence, Findings and limits. |
| Triage | Group related claims and use the Triage Judge's facts to apply deterministic Triage Policy. |
| Prove | Reproduce failure and recovery of a proposed fix under the Orchestrator's control. |
| Waive | Record a named engineer's reason for carrying a known risk into this release. |
| Dismiss | Close a claim judged inapplicable or unsupported. Record whether the judge or the engineer supplied the reason. |
| Sign | Record the Lead Engineer's name, time, candidate, target revision and exact Incomplete Task IDs for a round. |
| Park | Suspend a Task and its dependents on an unresolved question so independent work can proceed. |
| Continue | Ask for the current run's next step. An outstanding attempt keeps its ID. |
| Restart | Freeze a stopped run as Blocked and begin a new run with fresh attempt counts on the same branch. |
| Follow-on | Start a new run from current HEAD for work a successful predecessor parked, once an answer exists. |
| Approve | Return the Review Report outcome allowed by its cited severities. Release Approval is evaluated separately. |

## Temporality

Audit History / Mutability (historisation) is in scope for committed inputs, evidence and decisions. A later fact can supersede an earlier fact. Git and the explicit histories below preserve the distinction where the writer records it. Transient session conversation has no durable identity requirement.

| Fact or attribute | Instant or interval | Audit history and mutability | Status |
| --- | --- | --- | --- |
| Role authority, User Story, PRD, Technical Spec, Domain Ontology, Execution Plan and Task contract | Interval, until the underlying decision or Git revision changes | Versioned in the repository where authored. Assignment authority lasts for the named attempt, review or round. The Model Tier is selected per attempt. | settled |
| Dependency standing and Completion Ledger | A check or completion is an instant. Standing is an interval while hashes and ancestry qualify. | Append-only committed JSON lines. New evidence can supersede the effective entry. Old entries remain readable. | settled |
| Pipeline Run and Stage Result | Run spans start to finish. A Stage Result records an instant. | Ephemeral coordination lives in the common Git directory's `savviety/run.db` and working receipts. Committed evidence survives loss of this local state. | settled |
| Check, Review Report, Finding, Defect and Run Receipt | Check observations, reviews, judgment and freeze are instants. A Finding state holds until the next recorded event. | Receipt builds during the run. Finding history records state, time and cause. A frozen receipt and its reports are evidence for that run. Defect groups and repair outcomes are retained when recorded. | settled |
| Tracked Issue and Issue Log | Issue state holds between sightings. Each sighting belongs to one run. | Mutable per-issue JSON with unique run sightings and notes. Sync regenerates the index. Git retains the file history. | settled |
| Sign-off Record and Release Approval | Decisions, rechecks and signatures are instants. Approval holds while the signed conditions hold. | Logically append decisions and rounds. Keep signed rounds and their evidence. Compute approval again to detect a changed target or later product change. | settled |
| Glossary, Run Report and Release Attestation | Snapshot at derivation time | Regenerated views of the ontology, run evidence or signed round respectively. Historical source files and Git revisions identify what a view represented. | settled |
| Decision Record and Postmortem | Decision holds until superseded. A retrospective is an observation at an instant. | Link superseding decisions in both directions. Preserve repeated postmortems under distinct names. | settled |

## Transitional code and schema mapping

The Orchestrator writes schema v5. Auditing a v4 run leaves the receipt,
Review Reports and signed rounds intact. Readers translate field names in
memory and compute the evidence digest from the original bytes.

| Canonical vocabulary | Native v5 representation and legacy reads |
| --- | --- |
| Product Owner / Lead Engineer | `faults[].owner_question` goes to the Product Owner. The Lead Engineer appears in `rounds[].decisions[].by` and `signature.by`. |
| Orchestrator / Host Session | `run.py next --plan <folder>` assigns work to the Host Session. `status` shows Task attempts. |
| Implementer / Reviewer / Triage Judge / Fixer | `done --step`, `review-done --review`, `report-judged` or `run_judging.py`, and `fix-done --fix` return results. |
| Task / Model Tier | `tasks/NN-*.md` uses `task`. If `tasks/` is absent, read `stories/` with its original paths and hashes. The Completion Ledger appends `kind: task` and `task`, and reads earlier `story` entries. The receipt records `tasks[].id`, `lane` and `model`. |
| Running / Blocked / Success | `run.py next` reads active state. A frozen receipt records `terminal_state`. |
| Severity | `critical / high / medium / low` throughout. On v4 input, `major` maps to `high`, `minor` to `medium` and `nit` to `low`, including prior severities in `raised`. Review Reports cite Finding IDs. Unversioned historical reports inherit v4 from their receipt. |
| Gates / Pending Decisions / Incomplete Tasks | `gates`, `gate_failures` and `candidate`, plus `pending_decisions` and `incomplete_tasks` (v4 `undisposed` and `parked`). Only `tasks[].status: parked` excludes Checks. Sign with `--incomplete-tasks`. |
| Closed / Pinned / Reconciled | Closed Decisions in the spec or plan, `issue_log.PINNED` for Accepted and Dismissed, and `reconciled[]` with checked evidence in the second pass. |
| Reported / Judged / Auto-resolved | `findings[]`, optional `judged` and `disposition`. `validate_receipt.auto_resolved` determines whether a decision is due. |
| Defect triage / Auto-Fixed & Proved | `faults[].outcome` is `fix candidate`, `ask the owner`, `record` or `drop`. `fixes.json` records whether a patch was proved or removed. Qualifying retained fixes are `Verified`. |
| Deferred / Dismissed / Duplicate / Pending Decision | `deferred`, `dismissed`, `duplicate` (with `duplicate_of`), `needs_decision`. An unjudged Finding can still need a decision. |
| Engineer Decided / Rechecked | `dispose.py decide --decision waive\|fix\|dismiss`. The CLI alias and v4 value `accept` map to `waive`. A later `recheck --result fixed\|still_present` records evidence. |
| PRD Acceptance / Task Check / Approve | Stage `PRD acceptance`, Task `**Acceptance:**` with Check kind `acceptance`, and Review Report `outcome: Approve` (also `Needs changes` and `Block`). |
| Regression Test (Red-Green Proof) / Mutation Proof | `run_fix.prove` uses `regression_test` or `mutation_proof`. Readers recognize `fail-first test` and `break-it check` respectively. |
| Continue / Restart / Follow-on Run | `run.py next`, `run.py restart` and `run.py follow-on`. A Follow-on Run records `follows`. |
| Validate / Verify / Review / Triage / Sign | `validate_receipt.py` or `validate_plan.py`, `verify.py`, review scripts and reports, `run_judging.outcome` and `dispose.py sign`. |

## Deferred (with re-entry condition)

No items deferred in this scope.

## Unknown

No open vocabulary or mandatory-core items in this scope.

## Extension Log

| Date | Change | Class | Result |
| --- | --- | --- | --- |
| 2026-12-11 | Establish the repository-wide pipeline vocabulary and map it to schema v4. | addition | Published as the baseline for future extensions. |
| 2026-12-12 | Adopt Task paths and fields, one severity scale, explicit proof labels and Waive in schema v5. | revision | V4 evidence remains readable. Original hashes and signed rounds stay intact. |
| 2026-12-12 | Add GitHub Copilot as the fourth v1 platform. | addition | All four Host Sessions use the same procedure graph, Orchestrator and schema v5 evidence. |

## Appendix — Deprecated legacy mechanisms

Historical records may mention `run-plan.mjs` (workflow runner), `Arbitrator` (former judging role), `Fix Line` (`fix_line` threshold), `Relay Clerk` (command relay), `Professional Review` (craft grading), and `resume` / `reuse` (overloaded continuation terminology).
