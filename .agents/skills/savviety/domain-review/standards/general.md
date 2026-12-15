---
id: general
type: documentation-standard
title: General Documentation Standard
language: any language without its own standard
documentation_system: the comment form the language itself uses for documentation, placed directly above the element
extends: concept/maintainability
triggers:
  paths: []
---

# General Documentation Standard

This is the fallback. Domain review attaches it to every code file that
no other standard's `triggers.paths` match, so its own `paths` list is
empty.

Documentation Comments use the comment form the language itself uses
for documentation (for example YARD `#` comments in Ruby, KDoc in
Kotlin, Javadoc in Java), placed directly above the element. When the
language has no documentation form of its own, use its ordinary comment
syntax, placed directly above the element.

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

- An alternative that was rejected, and why: "Streams one row at a time rather than building the file, so a large export fits in memory."
- A constraint or invariant the code does not show: "The owner comes from the row, never from the session, so the rule holds for a background job too."
- Something elsewhere that breaks if this changes: "The report query depends on this column order."
- Behaviour of a library, platform or database that would surprise: "Taking a share lock first and upgrading it would let two such writes deadlock."

A reason that belongs to the whole file goes in one comment at the top of the file, in the language's ordinary comment form: `--` in SQL, `#` in Ruby or shell.

## When to write none

- A summary of what a function, a type or a file does. The name and
  the code say it.
- An element whose name, signature and types say what it is, exported
  or not.
- A parameter or return tag (`@param` in YARD, KDoc or Javadoc) that repeats the parameter's name and type in words. Write a tag only when it adds a fact.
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

- Code elements: the language's own link form when it has one (for
  example `{ClassName#method}` in YARD); otherwise the element's name in
  backticks.
- Decision Records: the record's repo path in plain text, for example
  `See docs/decisions/<plan-slug>/0006-csv-export.md.`

## Reasoning needs a source

The agent that writes the code writes its reasoning, in the same task.
Anyone else adds reasoning only where a Decision Record, the plan or a
Requirement states it, in plain words and without its number. Without
a source, leave the reason unwritten. Do not write new `[inferred]`
text. An existing `[inferred]` passage stays until its comment is next
edited.

## Example that passes

```sql
create table public.reminders (
  id uuid primary key,
  task_id uuid not null references public.tasks (id),
  -- 0 sends at the due time; it does not switch the reminder off.
  lead_minutes integer not null,
  sent_at timestamptz
);

create function public.reminder_count(p_task uuid) returns bigint
language sql stable as $$
  select count(*) from public.reminders where task_id = p_task;
$$;

-- Locks the task row before counting, so two inserts at once cannot
-- both see four reminders and both add a fifth. Counting without the
-- lock passes every test that runs one insert at a time.
create function public.reminders_check_limit() returns trigger
language plpgsql as $$
begin
  perform 1 from public.tasks where id = new.task_id for update;
  if (select count(*) from public.reminders where task_id = new.task_id) >= 5 then
    raise exception 'limit_reached';
  end if;
  return new;
end;
$$;
```

The table, three of its columns and `reminder_count` have no comment: they do the usual thing. `lead_minutes` has one because a reader would take 0 for off, and the trigger function has one because a reader would ask why the lock is there.

## Example that fails

```sql
-- Reminders migration. Creates the reminders table and its functions.
-- Serves FR-2.

-- The reminders table.
create table public.reminders (
  -- The reminder's id.
  id uuid primary key
);

-- Counts the reminders of a task.
-- @param p_task The task.
create function public.reminder_count(p_task uuid) returns bigint
```

Four faults: a header on a file that needs none; comments that say what the
code under them already says; a tag that repeats a parameter; and a
requirement number, which belongs in the plan and not in the code.
