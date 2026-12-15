---
id: typescript
type: documentation-standard
title: TypeScript and JavaScript Documentation Standard
language: TypeScript and JavaScript
documentation_system: TSDoc
extends: concept/maintainability
triggers:
  paths: ["**/*.ts", "**/*.tsx", "**/*.js", "**/*.mjs", "**/*.cjs", "**/*.jsx"]
---

# TypeScript and JavaScript Documentation Standard

Documentation Comments in TypeScript and JavaScript are TSDoc comments:
`/** ... */` blocks placed directly above the element, using `@remarks`,
`@param`, `@returns`, `@throws` and `@see`. JavaScript files (`.js`,
`.mjs`, `.cjs`, `.jsx`) use this standard too.

A comment is for one reader: the person, or the model, who opens the
file six months later to fix a bug or add a feature. Comment the
outliers and nothing else. Before writing a comment, ask: "Would a
competent developer reading this stop and ask why it is done this
way?" If not, write nothing. Code that does the usual thing in the
usual way needs no comment, however important it is.

When the answer is yes, say what forced the unusual way: something
else in the code, a rule of the product, or how a library, the platform
or the database behaves.

A file that needs many such comments has a different problem. Make the
code plainer before explaining it, and where it cannot be made plainer,
say so in what you report.

## Scope

The standard applies to the elements a run adds or whose logic it
changes. An element the run leaves unchanged is outside it, even in a
changed file, and a change of whitespace or layout alone changes no
element. A plan task that asks for existing code to be documented puts
that task's files in scope.

The standard covers every comment on an element in scope, ordinary
comments as well as documentation blocks. It leaves tool directives
(a linter or type-checker switch, a pragma), licence headers and
generated files alone.

## When to write a comment

The default is no comment. Write one where the code departs from the
usual way and the reason is not in front of the reader. The reason is
one of four kinds:

- An alternative that was rejected, and why: "A token bucket rather than a fixed window, so an idle client can burst."
- A constraint or invariant the code does not show: "`rows` is already sorted by the query; sorting here would hide a broken index."
- Something elsewhere that breaks if this changes: "The mobile client parses this message text; change both together."
- Behaviour of a library or platform that would surprise: "`getSession()` trusts whatever the cookie holds; `getClaims()` verifies it."

A reason that belongs to the whole file goes in one comment at the top of the file.

## When to write none

- A summary of what a function, a type or a file does. The name and
  the code say it.
- An element whose name, signature and types say what it is, exported
  or not.
- A `@param` or `@returns` tag that repeats the parameter's name and type in words. Write a tag only when it adds a fact; keep `@throws` when the caller must handle the error.
- A header on a file. A file gets a comment only when the file itself
  is the outlier.
- Code that implements a feature. That the product asks for it is not
  a reason to comment it.

A fact about a value is commented only when a reader would otherwise
get it wrong: a zero that does not mean "off", a number in an
unexpected unit, an order the caller relies on. Where a better name
can carry the fact, change the name and write no comment.

## What a comment says

- What forced the unusual way, in plain words and the present tense,
  and what would go wrong if the code were changed to the usual one.
- No account of how the code came to be written, and nothing about the
  task that produced it.
- No paraphrase of a requirement, and no pointer to a document or one
  of its sections in place of the reason ("see the spec, Triggers").
  When a product rule is what forced the unusual way, state the rule.
- No requirement, decision, test case, task number of the
  plan or the requirements. Those live in the plan and the run's
  record. A test's case number goes in the test's name, never in a
  comment.

## Cross-reference syntax

- Code elements: `{@link RateLimiter.take}`.
- Decision Records: `@see docs/decisions/<plan-slug>/0001-token-bucket.md`.

## Reasoning needs a source

The agent that writes the code writes its reasoning, in the same task.
Anyone else adds reasoning only where a Decision Record, the plan or a
Requirement states it, in plain words and without its number. Without
a source, leave the reason unwritten. Do not write new `[inferred]`
text. An existing `[inferred]` passage stays until its comment is next
edited.

## Example that passes

```ts
export interface Reminder {
  id: string;
  taskId: string;
  /** 0 sends at the due time; it does not switch the reminder off. */
  leadMinutes: number;
  sentAt: string | null;
}

export function isDue(reminder: Reminder, now: Date, dueAt: Date): boolean {
  return reminder.sentAt === null && now.getTime() >= dueAt.getTime() - reminder.leadMinutes * 60_000;
}

/**
 * `SKIP LOCKED` lets two workers run at once without sending a reminder
 * twice. A plain `FOR UPDATE` would make the second worker wait and then
 * send the rows the first one had already claimed.
 */
export async function claimDue(db: Db, limit: number): Promise<Reminder[]> {
  return db.query(CLAIM_DUE_SQL, [limit]);
}
```

`Reminder`, three of its fields and `isDue` have no comment: they do the usual thing. `leadMinutes` has one because a reader would take 0 for off, and `claimDue` has one because a reader would ask why the lock is written that way. Neither comment says what the code does.

## Example that fails

```ts
/**
 * Reminder module.
 *
 * @remarks
 * Holds the reminder type and its functions. Serves FR-2.
 */

/** A reminder. */
export interface Reminder {
  /** The reminder's id. */
  id: string;
}

/**
 * Checks whether the reminder is due.
 *
 * @param reminder - The reminder to check.
 * @returns Whether it is due.
 */
export function isDue(reminder: Reminder): boolean {
```

Four faults: a header on a file that needs none; comments that say what the
code under them already says; a tag that repeats a parameter; and a
requirement number, which belongs in the plan and not in the code.
