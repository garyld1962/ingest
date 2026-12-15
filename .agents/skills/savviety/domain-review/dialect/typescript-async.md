---
id: dialect/typescript-async
type: dialect
title: TypeScript Async Smells
extends: concept/concurrency
triggers:
  paths: ["**/*.ts", "**/*.tsx", "**/*.mts", "**/*.cts"]
  imports: []
  always: false
severity_owner: false
rules:
  typescript-async-unhandled-rejection: A promise is neither awaited nor given a catch handler, so its rejection is unhandled.
  typescript-async-await-in-array-callback: An async callback in forEach, map or filter is not awaited the way the author expects.
  typescript-async-sequential-remote-awaits: A for...of loop awaits remote calls one by one where Promise.all fits.
  typescript-async-all-instead-of-all-settled: Promise.all lets one failure reject the batch where Promise.allSettled was needed.
  typescript-async-unbounded-promise-all: Promise.all fans out over unbounded input with no concurrency limit.
  typescript-async-mixed-then-await: Mixing then chains with await in one function loses a promise at the boundary.
  typescript-async-floating-handler-promise: The framework does not await an async handler or middleware, so its errors bypass error middleware.
  typescript-async-abort-signal-not-passed: An AbortSignal is created but not passed through, so cancellation does nothing.
  typescript-async-timer-not-cleared: A timer in async code is never cleared and outlives its component, handler or request.
  typescript-async-return-without-await: A function returns a promise without await inside try, so the catch never fires.
  typescript-async-race-without-cleanup: Promise.race leaves the losing promise running and holding resources.
  typescript-async-top-level-await: A module uses top-level await that changes init timing for the code importing it.
  typescript-async-order-assumed: Code assumes the results of concurrent async work arrive in order.
  typescript-async-context-lost: AsyncLocalStorage or zone context is lost across awaits, dropping request IDs or transactions.
  typescript-async-react-effect: A React useEffect callback is async itself or fetches without an abort or cleanup path.
  typescript-async-dynamic-import-not-awaited: A dynamic import whose side effects the caller needs is not awaited.
  typescript-async-async-promise-executor: A Promise constructor gets an async executor whose thrown errors are swallowed.
  typescript-async-other: A TypeScript async fault in this Domain's scope that no other rule names.
---

# TypeScript Async Overlay

In addition to the concept-level async review above, also hunt for these TypeScript/JavaScript-specific smells. These extend — they do not replace — the concept-level hunt list. Inherit output format, severity scale, and the anti-confirmatory instruction from `concept/async`.

Actively hunt for:

- **Unhandled promise rejections.** A promise created but never awaited and never given a `.catch()`. In Node this is increasingly fatal; in browsers it's silent data loss.
- **`await` inside `.forEach()` / `.map()` / `.filter()`.** `forEach` does not await; the loop finishes before any of the async work does. `map` with an async callback produces `Promise<T>[]` that the author usually forgets to `Promise.all`.
- **`for...of` over remote calls where `Promise.all` is correct.** Sequential waterfall where parallel would be 10x faster.
- **`Promise.all` where one failure should not cancel siblings.** Should be `Promise.allSettled`.
- **`Promise.all` on unbounded input.** Fanning out one promise per row of a database result. Needs a concurrency-limited pool (`p-limit`, `p-map` with concurrency, or a hand-rolled semaphore).
- **Mixing `.then()` chains with `await`** in the same function. Almost always produces a bug at the boundary: a `.then` that returns a promise the outer `await` doesn't see.
- **Floating promises in event handlers, route handlers, and middleware.** Express/Koa/Fastify handlers that are `async` but whose framework version doesn't await them, so errors bypass error middleware.
- **Missing `AbortSignal` propagation.** Modern `fetch`, most HTTP clients, and Node's `timers/promises` all accept `AbortSignal`. Code that creates a controller and never plumbs the signal through is cancellation theatre.
- **`setTimeout` / `setInterval` in async code without cleanup.** Timers outlive their component, handler, or request.
- **`async` function that `return`s a value that is then `await`ed by the caller, inside a `try/catch` that was meant to catch errors** — but the function `return`s instead of `return await`s, so the catch doesn't fire. (The "return vs return await" trap.)
- **`Promise.race` without cleanup.** The losing promise keeps running and holding resources. Particularly bad with timeouts — the "timed out" request is still in flight.
- **Top-level `await` in modules** that will be imported by code with different expectations about module init timing.
- **`async` Array methods assumed to preserve order under concurrency.** They do when chained correctly but very often don't when the author parallelized.
- **Zone/AsyncLocalStorage context lost across awaits** — typically manifests as trace IDs, request IDs, or DB transactions silently vanishing mid-handler.
- **React-specific: `useEffect` callbacks that are `async` directly** (the return value becomes a promise, not a cleanup function) or `useEffect`s that kick off fetches without an abort/cleanup path, causing "set state on unmounted component" and racing responses.
- **Not awaiting dynamic imports** when the imported module has side effects the caller depends on.
- **`Promise` constructor misuse**: `new Promise(async (resolve, reject) => { ... })` — errors thrown in the async executor are swallowed.

For each finding, state the specific runtime consequence (silent failure, lost error, wrong order, memory leak, rejection handler bypassed) and the fix.
