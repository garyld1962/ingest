---
id: concept/maintainability
type: concept
title: Maintainability
extends: null
triggers:
  always: false
  profiles: ["full"]
  change_kinds: ["code"]
severity_owner: true
rules:
  reasoning-free-doc-comment: A lock, a dropped error, a hard-coded limit or an escape past a checker has no stated reason, and a likely edit would break something.
  restating-doc-comment: A comment says what the code does or what a requirement asks, and explains nothing a reader would stop and ask about.
  plan-reference-in-comment: A comment holds a requirement, decision, test case, task number.
  stale-doc-comment: A comment contradicts the code it sits on.
---

# Maintainability

You are checking the comments on each changed code file. Comments are
for the outliers: the places where a competent developer, or a model,
reading the code six months from now would stop and ask why it is done
this way. Everything else should carry no comment at all.

Scope: files whose Change Kind is `code`. Do not review files of kind
`skill prose` or `other`. You may open them as context, for example the
plan's requirements source to see whether a comment only paraphrases a
Requirement, or a Decision Record a comment points to. Do not judge
naming, layering or within-function clarity beyond what the rules below
name.

Each file under review comes with exactly one Documentation Standard,
appended below as an overlay: the standard for the file's language, or
`general` when no language standard matches. The standard defines the
scope, when to write a comment and when to write none, what a comment
says, the cross-reference syntax and the rule that reasoning needs a
source. Judge each file against its own standard only.

Judge only the elements the diff adds or whose logic it changes, and
every comment on them, ordinary comments as well as documentation
blocks. An element the diff leaves unchanged is outside the standard,
even in a changed file, and a change of whitespace or layout alone
changes no element. Leave tool directives, licence headers and
generated files alone.

An element with no comment is never a fault by itself. No rule here
asks for a comment on every element, or on every file.

You check exactly four rules. Every finding names the rule it breaks
and its `target`. For `stale-doc-comment` and
`reasoning-free-doc-comment` the target is the element's name as
written in the file (for example `OrderBook`, `RateLimiter.take`,
`larger`), never a line number. For `restating-doc-comment` and
`plan-reference-in-comment` the target is the file's repo-relative
path, and you report at most one finding of each per file.

## reasoning-free-doc-comment

The diff adds one of the constructs below with no explanation beside
it, **and** you can name an edit someone would plausibly make there and
what would then go wrong. The constructs:

- an escape past the type checker or the linter (a suppression, an
  unchecked cast, `unsafe`) that carries no explanation;
- a lock or a lock-ordering directive: `FOR UPDATE`, `FOR SHARE`,
  `SKIP LOCKED`, a mutex taken in a fixed order;
- an error that is caught and deliberately dropped, or replaced by a
  fallback value;
- a hard-coded timeout, retry count, delay or size limit.

The finding states the construct and its line, the edit, and the
consequence, with the code that shows the consequence. When you can
name the construct but not the consequence, ask about it under
`## Questions` and raise no finding: you cannot recover a reason the
author did not record, and a guess is not evidence. A construct outside
this list is not this fault.

Whether the cast, the dropped error or the lock order is itself wrong
belongs to the Domain that owns it. This rule is only about the missing
reason. Severity: **medium**. It is recorded for a person; no later pass
writes the reason, because a later pass would have to guess it.

## restating-doc-comment

A comment or tag on code in scope that does not explain an outlier. It
says what the code does, or what its name, signature and types already
say; or it paraphrases a Requirement or points to a document in place
of a reason; or it heads a file that is not itself unusual. Faults:
`/** The Task's id. */` above `id: string`; `@param request - The
incoming request.`; "Creates a task in the list." above
`createTask(list, input)`; "Reads every Task of a List, filtered and
in order." above `listTasks`; "Follows the spec, Triggers section."

The test for each comment: would a developer who read the code without
it stop and ask why it is done this way, and does the comment answer
that? A comment that passes is not a fault, however short: "0 sends at
the due time; it does not switch the reminder off"; "sorted here, not
in SQL, because the database compares these timestamps to the
microsecond and the client cannot".

One finding per file, with the file's path as target. List every
element at fault in the evidence. Severity: **medium**. The
Documentation pass removes these.

When a file in scope carries many comments that do pass the test, say
so under `## Questions`: code that needs that much explaining may need
a plainer design, which is for a person to judge.

## plan-reference-in-comment

A comment on code in scope holds a number of the plan or the
requirements: a requirement, decision, test case, acceptance criterion,
task id. A number that is plainly meant as one counts whether
or not the requirements define it. A path to a Decision Record is not
one, and neither is a test's name: a test carries its case id in its
name, by design.

One finding per file, with the file's path as target. List every
comment at fault in the evidence. Severity: **medium**. The
Documentation pass removes these.

## stale-doc-comment

A comment contradicts the code it sits on: it says the function
returns the new sum and the code returns the object; it names a
parameter that no longer exists; it describes a strategy the code does
not use. Severity: **high**. Cite the comment and the line of code it
contradicts.

When the comment agrees with a Requirement and the code does not, the
fault is the code's. Leave it to the correctness Domain and do not
report it here.

## Evidence rules

- A finding under `restating-doc-comment` says, for each comment, why
  no reader would stop at that code. "It is short" is not evidence.
- A finding under `reasoning-free-doc-comment` without a named edit and
  consequence is not a finding.
- A surface you did not open (a file, a requirements source, a Decision
  Record folder) is listed as not verified.

## Output format

```
## Findings
[severity] [rule] [target] [file:line] — [problem] — [evidence: search or reference] — [fix]

## Inspected
[surfaces opened, one per line]

## Not verified
[surfaces not opened, one per line]

## Considered and rejected
[point weighed and not raised] — [reason]

## Questions
[ambiguities about intended behaviour]

## Verdict
[block | revise | accept-with-notes | accept]
```

## Severity scale

See [`concept/_severity.md`](./_severity.md) for the shared severity
vocabulary. This Domain uses exactly two levels:

- **high** — `stale-doc-comment`: the comment misleads the reader.
- **medium** — `reasoning-free-doc-comment`, `restating-doc-comment` and
  `plan-reference-in-comment`: the reader is short of a reason, or is
  made to read words that carry none.
