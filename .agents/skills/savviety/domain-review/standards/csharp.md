---
id: csharp
type: documentation-standard
title: C# Documentation Standard
language: C#
documentation_system: XML documentation comments
extends: concept/maintainability
triggers:
  paths: ["**/*.cs"]
---

# C# Documentation Standard

Documentation Comments in C# are XML documentation comments: `///` lines
placed directly above the element, using `<summary>`, `<remarks>`,
`<param>`, `<returns>` and `<exception>`.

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

- An alternative that was rejected, and why: "A heap rather than a sorted list, because the book reads the best bid far more often than it inserts."
- A constraint or invariant the code does not show: "`_bids` is only touched under `_gate`; the matcher runs on another thread."
- Something elsewhere that breaks if this changes: "The settlement job reads this column name; change both together."
- Behaviour of a library or platform that would surprise: "`decimal` division rounds half to even here, which the fee table expects."

A `///` comment cannot sit on a file, so a reason that belongs to the whole file goes in the `<remarks>` of the file's main type.

## When to write none

- A summary of what a function, a type or a file does. The name and
  the code say it.
- An element whose name, signature and types say what it is, exported
  or not.
- A `<param>` or `<returns>` tag that repeats the parameter's name and type in words. Write a tag only when it adds a fact; keep `<exception>` when the caller must handle the error.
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

- Code elements: `<see cref="OrderBook.Match"/>`.
- Decision Records: the record's repo path in plain text, for example
  `See docs/decisions/<plan-slug>/0002-use-a-heap.md.`

## Reasoning needs a source

The agent that writes the code writes its reasoning, in the same task.
Anyone else adds reasoning only where a Decision Record, the plan or a
Requirement states it, in plain words and without its number. Without
a source, leave the reason unwritten. Do not write new `[inferred]`
text. An existing `[inferred]` passage stays until its comment is next
edited.

## Example that passes

```csharp
public sealed class Order
{
    public Guid Id { get; init; }
    public decimal Price { get; init; }
    /// <summary>Lots, not shares: one lot is 100 shares.</summary>
    public int Quantity { get; init; }
}

public sealed class OrderBook
{
    public int Count => _bids.Count;

    /// <remarks>
    /// Takes <c>_gate</c> before reading <c>_bids</c>. Reading first and
    /// locking only to write would let two matches fill the same bid.
    /// </remarks>
    public Fill[] Match(Order order)
    {
        lock (_gate) { return MatchLocked(order); }
    }
}
```

`Order`, two of its properties, `OrderBook` and `Count` have no comment: they do the usual thing. `Quantity` has one because a reader would assume shares, and `Match` has one because a reader would be tempted to narrow the lock. Neither comment says what the code does.

## Example that fails

```csharp
/// <summary>The order book.</summary>
/// <remarks>Holds orders and matches them. Serves FR-2.</remarks>
public sealed class OrderBook
{
    /// <summary>The count.</summary>
    public int Count => _bids.Count;

    /// <summary>Matches the order.</summary>
    /// <param name="order">The order to match.</param>
    /// <returns>The fills.</returns>
    public Fill[] Match(Order order)
```

Four faults: the type comment that only says what the type is; comments that say what the
code under them already says; a tag that repeats a parameter; and a
requirement number, which belongs in the plan and not in the code.
