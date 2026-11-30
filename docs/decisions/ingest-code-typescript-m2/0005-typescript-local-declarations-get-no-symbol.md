---
id: 20261130-0005
plan: ingest-code-typescript-m2
task: "review-fix F-28"
date: 2026-11-30
files:
  - src/code/syntax_ts.rs
  - tests/code_ts_syntax.rs
  - docs/prds/ingest-code-typescript/PRD.md
tags: [syntax, symbols, logical-identity, typescript]
supersedes: null
superseded_by: null
---

# Give a local TypeScript declaration no Symbol

## Context

Task 5 of the Milestone 2 plan (`docs/plans/ingest-code-typescript-m2.md`)
says the TypeScript extractor produces one Symbol for each class, abstract
class, interface, type alias, enum, namespace, function, generator function,
method, arrow-function class field, and top-level or exported `const` binding
whose value is a function. It does not say where a declaration must sit to
count.

The PRD's identity table defines the TypeScript logical identity as SHA-256
of `typescript`, the kind, and the scope and name with generic arity. A
declaration inside a function, method, function-valued binding, type literal,
object literal or class expression has no named scope of its own. The first
extractor filed it under the surrounding container's scope, so an inner
`helper` took the qualified name and logical id of an unrelated top-level
`helper`.

A domain review of this milestone reported the result under the fingerprint
F-1: the two declarations read as overloads, and their callers, callees and
references were merged. Commit `8db0875` fixed it by adding no Symbol for a
local declaration. A plan-alignment review then raised finding F-28, because
Task 5 does not state that exception. Commit `d6f9c3b` wrote the rule into
the PRD's FR-4 and its decision table. This record is the disposition of
F-28 against Task 5: the behaviour stays, and it is recorded here because
the plan file is fixed for this run.

## Decision

A TypeScript declaration becomes a Symbol only where its name is reachable
through named scopes: at the top level, or as a member of a namespace, class,
abstract class or interface that is itself a Symbol. A declaration inside a
function, method, function-valued binding, type literal, object literal or
class expression is local and gets no Symbol and no Chunks of its own. When a
Symbol encloses it, its bytes stay in that Symbol's Chunks and its calls
belong to that Symbol.

Read Task 5's "one Symbol for each" list as narrowed by this rule. FR-4 in
`docs/prds/ingest-code-typescript/PRD.md` states the same rule.

## Reasoning

A Symbol for a local declaration needs a logical identity, and the identity
formula has only kind, scope and name to tell declarations apart. Filed under
the surrounding scope, a local declaration collides with any reachable
declaration of the same kind and name in that scope, and relationship queries
then return edges for both.

The C# extractor adds no Symbol for a local function either, so the two
Languages treat local declarations the same way.

When a Symbol encloses a local declaration, its source text is still
indexed, because it stays inside that Symbol's Chunks.

## Rejected alternatives

- Restore Symbols for local declarations and give each a scope that names
  its enclosing function, as F-28 also allows: not chosen. FR-4 now says a
  local declaration shall not get a Symbol, and the Task 5 syntax tests
  `ts_nested_function_is_not_a_symbol`,
  `ts_type_literal_method_is_not_a_symbol` and
  `ts_object_literal_method_is_not_a_symbol` pin that. Object literals, type
  literals and class expressions also have no name to build such a scope
  from.
- Keep Symbols for local declarations under the surrounding scope, as the
  first extractor did: not chosen. It is the defect the domain review
  reported.
- Amend Task 5 in the plan file: not possible in this run. The plan file is
  outside every task's write scope and each commit records its hash.

## Consequences

- `outline`, `search` by Symbol and Symbol lookups do not list a local
  TypeScript declaration by name. When a Symbol encloses it, a text search
  still finds it inside that Symbol's Chunk.
- A call made inside a local declaration is recorded against the enclosing
  Symbol.
- A function-valued `const` inside a function is local. Only a top-level or
  exported one is a Symbol, as Task 5 already says.
- Members of a class declared with a class expression get no Symbols, even
  when the expression is assigned to a top-level `const`.

## Revisit if

- The TypeScript logical identity gains a component that tells a local
  declaration from a top-level one, such as an enclosing-function scope or a
  Source Range.
- Semantic Analysis for TypeScript (Milestone 3) supplies semantic ids for
  local declarations.
- Callers need to navigate to local declarations or to the members of class
  expressions by name.
