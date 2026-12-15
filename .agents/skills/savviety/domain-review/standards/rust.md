---
id: rust
type: documentation-standard
title: Rust Documentation Standard
language: Rust
documentation_system: rustdoc
extends: concept/maintainability
triggers:
  paths: ["**/*.rs"]
---

# Rust Documentation Standard

Documentation Comments in Rust are rustdoc comments: `///` lines placed
directly above the item, and `//!` lines at the top of a module or crate
for the module itself.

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

- An alternative that was rejected, and why: "An LRU rather than a TTL cache, because entries never go stale but memory is capped."
- A constraint or invariant the code does not show: "`order` and `map` always hold the same keys; `evict` relies on it."
- Something elsewhere that breaks if this changes: "The wire format depends on this field order; change the decoder with it."
- Behaviour of a library or platform that would surprise: "`HashMap` iteration order changes between runs, so keys are sorted before hashing."

A reason that belongs to the whole module goes in a `//!` comment at the top of the module.

## When to write none

- A summary of what a function, a type or a file does. The name and
  the code say it.
- An element whose name, signature and types say what it is, exported
  or not.
- An `# Arguments` or `# Returns` section that repeats the parameters' names and types in words. Write one only when it adds a fact; keep `# Errors` and `# Panics` when the caller must handle them.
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

- Code elements: intra-doc links, for example ``[`Cache::get`]``.
- Decision Records: the record's repo path in plain text, for example
  `See docs/decisions/<plan-slug>/0004-lru.md.`

## Reasoning needs a source

The agent that writes the code writes its reasoning, in the same task.
Anyone else adds reasoning only where a Decision Record, the plan or a
Requirement states it, in plain words and without its number. Without
a source, leave the reason unwritten. Do not write new `[inferred]`
text. An existing `[inferred]` passage stays until its comment is next
edited.

## Example that passes

```rust
pub struct Entry {
    pub key: String,
    pub value: Vec<u8>,
    /// Milliseconds since the cache started, not wall-clock time.
    pub last_used: u64,
}

pub fn len(cache: &Cache) -> usize {
    cache.map.len()
}

/// Takes the write lock even on a hit. A read lock would be enough to
/// find the value, but `last_used` must change, and upgrading a read
/// lock here can deadlock against another reader doing the same.
pub fn get(cache: &Cache, key: &str) -> Option<Vec<u8>> {
    let mut inner = cache.inner.write();
    inner.touch(key)
}
```

`Entry`, two of its fields and `len` have no comment: they do the usual thing. `last_used` has one because a reader would assume wall-clock time, and `get` has one because a reader would be tempted to take a read lock. Neither comment says what the code does.

## Example that fails

```rust
//! The cache module.
//!
//! Holds the cache and its functions. Serves FR-2.

/// An entry.
pub struct Entry {
    /// The key.
    pub key: String,
}

/// Gets a value from the cache.
///
/// # Arguments
/// * `key` - The key to get.
pub fn get(cache: &Cache, key: &str) -> Option<Vec<u8>> {
```

Four faults: a header on a file that needs none; comments that say what the
code under them already says; a tag that repeats a parameter; and a
requirement number, which belongs in the plan and not in the code.
