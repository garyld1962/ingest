---
name: repo-delivery
description: "Declarative schema every repo must satisfy so execute-plan, checkpoint, and review-adversarial don't have to guess. Not user-invokable."
user-invocable: false
internal: true
kind: reference
---

# Repo Delivery

Claude, Codex, AGY and Copilot read pipeline settings from `CLAUDE.md`. Keep any commands in `AGENTS.md` consistent with this section.

```
## Commands
lint: <cmd>
build: <cmd>
test: <cmd>
test_fast: <cmd>                      # optional; bounded in-process unit tests for quick feedback
dual_spec_review: auto                # auto selects by risk, always forces two spec Reviewers
contract_lint: on                     # off skips frontier review of frozen Tasks
default_branch: <name>
package_manager: <npm|pnpm|yarn|bun|pip|poetry|cargo|go|dotnet|...>
adversarial_triggers:                 # optional; default in execute-plan
  - src/auth/**
  - migrations/**
adversarial_review: off               # optional; default off (on|off)
allowed_vendors: [openai]             # required when adversarial_review is on: the vendors that may be sent code
review_models:                        # optional; defaults to the active CLI's own model family
  contract_lint: opus                 # frontier Reviewer (defaults: claude=opus, codex=gpt-6.3-astra, agy=pro, copilot=gpt-5.4)
  first_round: opus                   # deep tier (defaults: claude=opus, codex=gpt-6.3-astra, agy=pro, copilot=gpt-5.4)
  tests: sonnet                       # fast tier; inherits an explicit first_round unless overridden
  recheck: sonnet                     # fast tier (defaults: claude=sonnet, codex=gpt-6.2-sol, agy=flash, copilot=gpt-5.4)
  fix: sonnet                         # fast tier
  report: sonnet                      # fast tier
  judge: sonnet                       # fast tier; the step script's fact-checking judges
task_models:                          # optional; defaults to the active CLI's own model family
  fast: sonnet                        # fast tier (defaults: claude=sonnet, codex=gpt-6.2-sol, agy=flash, copilot=gpt-5.4)
  deep: opus                          # deep tier; a task with no lane runs here
milestone_every: 5                    # optional; default 5; a plan with more tasks needs a milestone or a waiver
code_rules: on                        # optional; default on; Implementers follow the naming, typing and one-home rules (on|off)
copy_plumbing: on                     # optional; default off; Implementers copy plumbing where it is used (on trial)
task_runner: steps                   # optional; default steps; the only supported runner
accepted_risks:                       # optional; default none
  - file: src/legacy/parser.ts
    target: parseLegacy
    reason: kept for the v1 import path until it is retired
    critical: true                    # optional; without it the entry does not accept a critical Finding
# retired: `fix_cycle_limit` and `on_fix_limit` are ignored
triage_issues: on                     # optional; default off; file a GitHub issue for each Finding left for a person
auto_fix: off                         # optional; default on; step-script runs only: fix each judged fault that has a proof
auto_fix_severity: high               # optional; default all (all|high); high auto-fixes critical, high, and task-stopping faults and defers medium/low fix candidates
auto_defer: off               # optional; default on; step-script runs only: defer real faults at medium or low
auto_accept_deviations:               # optional; default [lockfile, dep-patch-bump, formatter, auto-generated-files]
  - lockfile
  - dep-patch-bump
  - formatter
  - auto-generated-files              # no-op unless auto_generated_paths is also declared
auto_generated_paths:                 # required for the auto-generated-files category to fire
  - "**/generated/**"
runtime_probes:                       # optional; commands that prove native/runtime deps load
  - node -e "require('better-sqlite3')"
  - node -e "require('sharp')"
skill_prose_paths:                    # optional; default none (no file is skill prose)
  - claude/**/*.md
```

A new setting is also added to `KNOWN` in `shared/workflow-contracts/scripts/commands_check.py`, which `execute-plan` runs at preflight: it refuses a name it does not know, so a misspelt setting cannot silently leave a run on its default, and it names a retired one.

Consumers: `execute-plan` reads commands and settings, and `domain-review` reads `skill_prose_paths`. Missing section → consuming skill halts with `Repo missing required ## Commands section in CLAUDE.md. See _internal/repo-delivery for the schema.` No heuristic detection, no manifest fallback. The missing-section halt does not apply to `domain-review`'s use of `skill_prose_paths`: when the instruction file or the section is missing, `domain-review` continues and treats no file as `skill prose`.

`runtime_probes` close the typecheck-vs-runtime gap: a build that passes `tsc --noEmit` can still fail at startup when a native binding (`better-sqlite3`, `sharp`, `canvas`), generated client, or driver cannot load against the current Node ABI. Each probe is a one-liner that exits 0 when the dependency loads. Failures are treated as build failures by `checkpoint` and `execute-plan`.

`adversarial_review` is `off` unless the repo sets it: the Adversarial review is then Skipped with reason `repo setting`, and no code leaves for another vendor. `adversarial_review: on` needs `allowed_vendors`, a non-empty list of vendor names such as `openai` (Codex) or `google` (Gemini); without it the run refuses to start. With the review on it records the setting and `allowed_vendors` and no code leaves; when the run changed a code file the Stage is Skipped with reason `not supported`, and the Run Report says at its top that the review did not run. `review_models` names the model for each kind of review agent. `task_models` names the model for each plan lane, `fast` and `deep`; a key that is not a lane is ignored. `milestone_every` is the number of tasks above which plan validation refuses a plan with no `milestone_end: true` task and no `milestone_waiver`. `milestone_every` and `accepted_risks` are ignored by the step script. A step-script run names each of the two the repo sets at its first step, holds the plan to the default of 5, and records no Finding as an accepted risk. In a step-script run, which is the default, the findings are judged before the receipt is frozen, and the run acts on the outcome. With `auto_fix` on, which is the default, it sends a Fixer for each fault the judges call a fix candidate: real, high or stated by the spec, provable by a test, and at most three files. The script proves each fix itself and removes one that is not proved. With `auto_fix: off` those faults wait for the engineer's decision. With `auto_defer` on, which is the default, a real fault at medium or low that is no fix candidate is marked `deferred` and does not count as waiting for a decision; with `auto_defer: off` it waits. A question for the Product Owner, and a high or critical fault with no proof or a larger fix, always wait for the engineer. `fix_cycle_limit`, `on_fix_limit` and `minimum_grade` are retired and ignored. `triage_issues: on` lets `execute-plan` file a GitHub issue, through `gh`, for each Finding a run left for a person; without it no issue is created.

`skill_prose_paths` sets each changed file's Change Kind: a file is `skill prose` when it matches one of these globs, otherwise `code` when its extension is in the classifier's fixed list of source-code extensions, otherwise `other`, and `shared/workflow-contracts/scripts/change_kind.py` applies this rule. A glob that starts with `!` excludes the files it matches from `skill prose`; they are then `code` or `other` by the extension rule.

## Guardrails

`test_fast` is optional and does not replace `test`: Task attempts run targeted
acceptance checks and `test_fast` when configured. Checkpoint and final
acceptance retain the full command. After a Documentation
pass, lint and build run again. The final check uses a clean, complete
Checkpoint's test and acceptance results only when a script proves that
everything since it changed comments or ordinary documentation alone.
The earlier records name their original commit and charge no new test
runtime. Instruction files, skill prose, plans, PRDs, unknown file types
and any code change require full checks.

- Read commands / branch / package-manager from the schema — never assume.
- No auto-ship of unrelated changes; no hotfix-turned-refactor.
- No "success" without the configured verification passing.
