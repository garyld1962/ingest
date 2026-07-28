# Adversarial Review

- **Date:** 2026-03-28 21:15
- **Scope:** Imported Copilot asset set added at repo root: `README.md`, `copilot-instructions.md`, `platform-review.md`, `agents/`, `instructions/`, `prompts/`, and `skills/`
- **Lenses:** Skeptic, Architect, Minimalist

## Intent
Import the shared `copilot-native` prompt, skill, agent, and instruction set into this repository so the assets can be used here.

## Verdict: REJECT
The imported asset set is not operational in its current location because the assets consistently target `.github/...` paths, but they were copied into the repo root.

## Findings
- **[high]** The imported Copilot assets are wired to `.github/...` locations that do not exist in this repo, so prompts, skills, and agents will direct users and the model to missing files instead of the imported assets (`copilot-instructions.md:10-13`, `README.md:135-141`, `prompts/dev/adversarial-review.prompt.md:26-27`, `prompts/dev/skill-help.prompt.md:13`, `agents/prd-quality-gate.agent.md:9`).
  - Lens: Skeptic
  - Evidence: `copilot-instructions.md` declares the authoritative locations as `.github/prompts/`, `.github/agents/`, `.github/skills/`, and `.github/instructions/`, while the imported files actually live at `prompts/`, `agents/`, `skills/`, and `instructions/` in the repo root. Concrete workflows already hard-code the missing paths, e.g. `prompts/dev/adversarial-review.prompt.md` says to read `.github/copilot-instructions.md` and `.github/skills/adversarial-review/SKILL.md`, and `prompts/dev/skill-help.prompt.md` searches only `.github/prompts/**/*.prompt.md`. In this repo layout those lookups resolve to nothing.
  - Recommendation: Either move the imported assets into the `.github/` tree they expect, or rewrite all path conventions and cross-references to the repo-root layout before relying on the asset set.

- **[medium]** The imported `copilot-instructions.md` is still a template rather than repo-specific guidance, so any workflow that treats it as the single source of truth will get ambiguous or unusable execution instructions (`copilot-instructions.md:3-4`, `copilot-instructions.md:17-18`, `copilot-instructions.md:22-27`, `copilot-instructions.md:31-39`, `copilot-instructions.md:46-49`, `copilot-instructions.md:62-77`).
  - Lens: Architect
  - Evidence: The file says it is the “single source of truth for project conventions” but still contains placeholder text (`[language/framework]`, blank build/test/lint/format commands) and contradictory environment guidance (`primarily used from PowerShell`, `primarily used from WSL/Linux`, and `supports both` all remain selected). That makes downstream prompts and reviews depend on conventions that have not actually been defined.
  - Recommendation: Replace the placeholders with repo-specific stack, commands, environment model, and tooling assumptions before using these assets as operational guidance.

## Strengths
- The imported set has a clean separation between prompts, skills, agents, and instructions, which matches the playbook’s recommended asset split (`README.md:128-161`, `skills/copilot-platform-playbook/SKILL.md:16-27`).
- The adversarial review skill is well-specified, including lens selection, severity rules, deduplication guidance, and a durable report format (`skills/adversarial-review/SKILL.md:49-170`).
- The platform playbook correctly emphasizes built-in-first usage and warns against recreating generic Copilot workflows in custom assets (`skills/copilot-platform-playbook/SKILL.md:12-27`, `skills/copilot-platform-playbook/SKILL.md:45-70`).

## Coverage Notes
Reviewed the newly imported Copilot asset files and their internal cross-references. I did not perform a deep review of the untracked Rust source under `src/` and `tests/` because the immediate changed scope introduced by the prior step was the `copilot-native` asset import. I also could not independently verify whether a cross-model `/model` switch happened before this review.

## Lead Judgment
- Accept finding 1: this is a real ship blocker for the imported asset set because the referenced `.github/...` paths are absent in the current layout.
- Accept finding 2: the project instruction file is not ready to act as authoritative repo guidance and should be completed before these assets are relied on operationally.
