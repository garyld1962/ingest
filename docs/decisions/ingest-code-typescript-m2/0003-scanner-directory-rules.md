---
id: 20261130-0003
plan: ingest-code-typescript-m2
task: "3"
date: 2026-11-30
files:
  - src/code/scan.rs
tags: [scanner, generated-files, include-generated]
supersedes: null
superseded_by: null
---

# Keep hidden directories skipped, stop skipping `packages`, and let `--include-generated` restore the generated list

## Context

Milestone 2 of TypeScript support (`docs/plans/ingest-code-typescript-m2.md`)
extends the scanner in `src/code/scan.rs` to TypeScript. The PRD once said
`.next/`, `.turbo/` and `*.min.js` are present with `--include-generated`, but
the scanner skips every hidden directory whatever that flag says, and `.js`
files are never indexed. The scanner also skipped every directory named
`packages`. The AERS listed both questions as Open Decisions, and Gary
Davidson closed them on 2026-11-30.

## Decision

Keep skipping every hidden directory in every mode, so `.next/` and `.turbo/`
are absent with and without `--include-generated`. Index no `.js` file in any
mode. Stop skipping directories named `packages`, for both Languages. Skip
`node_modules/`, `dist/`, `build/`, `coverage/` and `*.d.ts` by default, and
include them with `--include-generated`. Keep `Generated` and `generated`
skipped by default.

The `dist/`, `build/` and `coverage/` entries are directory skips, like
`node_modules/`: the scanner does not walk a directory with one of those
names, so the skip holds for both Languages. C# Source Files and C# project
inputs under them are left out of the Snapshot and are not tracked for
freshness by default.

## Reasoning

The AERS Open Decisions table records both closed answers. For hidden
directories: "The scanner keeps skipping every hidden directory, so `.next/`
and `.turbo/` are absent in both modes, and `*.min.js` is never indexed
because `.js` is out of scope. The flag restores `node_modules/`, `dist/`,
`build/`, `coverage/` and `*.d.ts`." For `packages`: "The scanner stops
skipping directories named `packages` for both Languages, because TypeScript
monorepos keep source there."

The PRD puts `.js` and `.jsx` outside the universe of discourse: "Typed
source first, matching `savviety-instinct`; can be added later without
revising anything." The existing walk in `src/code/scan.rs` never enters a
hidden directory, including `.git`, `.ingest` and `.ingest-code`.

## Rejected alternatives

- Let `--include-generated` enter hidden directories such as `.next/` and
  `.turbo/`: not chosen. The 2026-11-30 decision keeps every hidden directory
  skipped in both modes.
- Walk `dist`, `build` and `coverage` and leave out only the TypeScript files
  under them: not chosen. A domain review of this milestone raised it as
  finding F-2, because C# repositories keep hand-written source and MSBuild
  files in `build/` (for example `build/Build.cs`, `build/_build.csproj` and
  shared `build/*.props` and `*.targets`), and the scanner did that for a
  time. A plan-alignment review then raised finding F-27: Task 7 of the plan
  says to add the directories `dist`, `build` and `coverage` to the default
  skips, and the closed Generated list decision names them without limiting
  them to TypeScript. The plan decides, so the directories are skipped.
- Index `*.min.js` with `--include-generated`: not chosen, because `.js` is
  out of scope.
- Keep skipping `packages`: not chosen, because TypeScript monorepos keep
  source there.

## Consequences

- TypeScript source under `packages/` is indexed by default, and so is C#
  source under a directory named `packages`.
- `--include-generated` lifts the whole default skip list, including the new
  `dist`, `build`, `coverage` and `*.d.ts` entries.
- A C# Source File or C# project input under `dist/`, `build/` or `coverage/`
  is not indexed or tracked by default, so an edit to it does not mark the
  Snapshot stale. This changes C# behaviour from before this milestone, when
  those directories were walked. `--include-generated` brings the files back.
- Build output inside hidden directories never reaches a Snapshot, whatever
  the flags.

## Revisit if

- JavaScript files come into scope.
- A real repository keeps source that callers need inside a hidden directory.
- A C# repository uses a `packages` directory for vendored packages that
  should stay out of the Snapshot.
- A C# repository needs hand-written source or MSBuild files under `build/`,
  `dist/` or `coverage/` in the Snapshot without `--include-generated`.
