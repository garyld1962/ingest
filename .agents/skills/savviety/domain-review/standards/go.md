---
id: go
type: documentation-standard
title: Go Documentation Standard
language: Go
documentation_system: Go doc comments
extends: concept/maintainability
triggers:
  paths: ["**/*.go"]
---

# Go Documentation Standard

Documentation Comments in Go are Go doc comments: `//` lines placed
directly above the declaration with no blank line between, starting with
the name of the element they document. The package comment starts
`// Package <name>`.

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

- An alternative that was rejected, and why: "A ring buffer rather than a slice, so Push never allocates."
- A constraint or invariant the code does not show: "head is only moved under mu; Len reads it without the lock on purpose."
- Something elsewhere that breaks if this changes: "The exporter reads this metric name; change both together."
- Behaviour of a library or platform that would surprise: "time.After leaks its timer until it fires, so a Timer is stopped by hand."

A reason that belongs to the whole package goes in the package comment, written once for the package and not in every file.

## When to write none

- A summary of what a function, a type or a file does. The name and
  the code say it.
- An element whose name, signature and types say what it is, exported
  or not.
- A doc comment that only repeats the declaration, such as "Push pushes v". Go asks for a doc comment on an exported name only by convention; leave it out when it would add nothing.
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

- Code elements: doc links in square brackets, for example `[Queue.Push]`.
- Decision Records: the record's repo path in plain text, for example
  `See docs/decisions/<plan-slug>/0005-ring-buffer.md.`

## Reasoning needs a source

The agent that writes the code writes its reasoning, in the same task.
Anyone else adds reasoning only where a Decision Record, the plan or a
Requirement states it, in plain words and without its number. Without
a source, leave the reason unwritten. Do not write new `[inferred]`
text. An existing `[inferred]` passage stays until its comment is next
edited.

## Example that passes

```go
type Job struct {
	ID   string
	Body []byte
	// Timeout of 0 means no limit, not "time out at once".
	Timeout int
}

func (q *Queue) Len() int {
	return q.n
}

// Push drops the oldest job when the queue is full rather than
// blocking: a blocked producer holds a database transaction open, so a
// slow consumer would stall every writer.
func (q *Queue) Push(j Job) {
	q.mu.Lock()
	defer q.mu.Unlock()
	q.push(j)
}
```

`Job`, two of its fields and `Len` have no comment: they do the usual thing. `Timeout` has one because a reader would take 0 for at once, and `Push` has one because a reader would be tempted to make it block.

## Example that fails

```go
// Package queue holds the queue. Serves FR-2.
package queue

// Job is a job.
type Job struct {
	// ID is the job's id.
	ID string
}

// Push pushes the job j onto the queue q.
func (q *Queue) Push(j Job) {
```

Four faults: a header on a file that needs none; comments that say what the
code under them already says; a doc comment that repeats the function's name and parameters; and a
requirement number, which belongs in the plan and not in the code.
