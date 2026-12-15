---
id: python
type: documentation-standard
title: Python Documentation Standard
language: Python
documentation_system: docstrings
extends: concept/maintainability
triggers:
  paths: ["**/*.py"]
---

# Python Documentation Standard

Documentation Comments in Python are docstrings: a string literal in
triple double quotes as the first statement of the module, class or
function. A class attribute or module constant takes a docstring on the
line directly after its assignment, or a `#:` comment directly above it.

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

- An alternative that was rejected, and why: "Decimal rather than float, so sums of cents are exact."
- A constraint or invariant the code does not show: "`entries` is append-only; the audit export relies on its order."
- Something elsewhere that breaks if this changes: "The nightly export reads this file name; change both together."
- Behaviour of a library or platform that would surprise: "`dict.update` here would keep stale keys, so the dict is rebuilt."

A reason that belongs to the whole module goes in the module docstring.

## When to write none

- A summary of what a function, a type or a file does. The name and
  the code say it.
- An element whose name, signature and types say what it is, exported
  or not.
- A `:param:` or `:returns:` field (or an `Args:` entry) that repeats the parameter's name and type in words. Write one only when it adds a fact; keep `:raises:` when the caller must handle the error.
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

- Code elements: Sphinx roles, for example ``:func:`larger` ``,
  ``:class:`Ledger` `` and ``:attr:`Ledger.limit` ``.
- Decision Records: the record's repo path in plain text, for example
  `See docs/decisions/<plan-slug>/0003-decimal-money.md.`

## Reasoning needs a source

The agent that writes the code writes its reasoning, in the same task.
Anyone else adds reasoning only where a Decision Record, the plan or a
Requirement states it, in plain words and without its number. Without
a source, leave the reason unwritten. Do not write new `[inferred]`
text. An existing `[inferred]` passage stays until its comment is next
edited.

## Example that passes

```python
@dataclass
class Entry:
    account: str
    amount: Decimal
    #: Seconds, not milliseconds: the bank's feed sends seconds.
    posted_at: int


def total(entries: list[Entry]) -> Decimal:
    return sum((e.amount for e in entries), Decimal(0))


def post(ledger: Ledger, entry: Entry) -> None:
    """The balance is recomputed from the entries rather than kept as a
    running total: two posts that both read the old total would each
    write it back and lose one amount.
    """
    with ledger.lock:
        ledger.entries.append(entry)
```

`Entry`, two of its attributes and `total` have no comment: they do the usual thing. `posted_at` has one because a reader would assume milliseconds, and `post` has one because a reader would be tempted to add a running total. Neither comment says what the code does.

## Example that fails

```python
"""Ledger module.

Holds the ledger entry and its functions. Serves FR-2.
"""


class Entry:
    """An entry."""

    #: The account.
    account: str


def total(entries):
    """Returns the total.

    :param entries: The entries to total.
    :returns: The total.
    """
```

Four faults: a header on a file that needs none; comments that say what the
code under them already says; a tag that repeats a parameter; and a
requirement number, which belongs in the plan and not in the code.
