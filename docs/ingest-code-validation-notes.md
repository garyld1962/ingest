# Validation notes for the C# release

The feature tests, builds, and end-to-end checks passed. Two environment/repository
conditions required changes to the validation approach.

NuGet restore timed out on the service index even though curl could reach NuGet.
The exact cause was not established. Cached Roslyn packages plus a temporary
local package feed allowed restore and locked restore to finish. The project
keeps standard package references and lockfiles; it does not depend on that feed.
For another machine, start with the documented normal restore command and use
its actual error to choose a fallback if needed.

Repository-wide formatting and strict Clippy failures came from original code
outside the feature. Reformatting those files would violate the requested scope.
The final report preserves the failed checks and distinguishes them from passing
feature formatting/lint checks. Future work should record baseline checks before
implementation so inherited failures are visible earlier.

## Stateless navigation check, 2026-10-02

The real repository check loaded Stateless and OnOffExample on .NET 10 at commit
`588f1a1a08683b452eb7c05562d9f055693cba5d`. Both projects compiled without errors.
The check verified five `Fire` overloads, 31 partial class locations, four direct
and indirect overrides, and callers, callees, and references across the project
boundary. Roslyn produced 689 declaration records and 10,456 relationships with
no unresolved semantic relationships in the loaded projects.

The check exposed compile-time `nameof` expressions reported as failed calls and
implementation lookup stopping at direct overrides. Regression tests now cover
both fixes, including overloaded method names within `nameof`, user-defined
methods named `nameof`, and generic override chains. The 213 compile-time
`nameof` expressions in the loaded projects no longer appear as runtime calls.

Targeted queries now select relevant diagnostic and unresolved-relationship
details while keeping repository-wide counts. `status` returns analysis counts
instead of complete stored graph lists. The representative queued-method context
response is 29,056 bytes, including semantic metadata; the earlier source-only
response was 81,882 bytes. Its source items remain unchanged and use an estimated
2,857 tokens under the 3,000-token item budget. The response envelope and omission
records remain outside that budget.

Validation: 145 Rust tests passed with the live helper enabled, with one existing
PDF test ignored. Eight .NET helper tests passed. Both Rust binaries and the
Stateless example built successfully. Feature formatting and the diff whitespace
check passed. The standalone repository check also passed.
Clippy reported no diagnostics in the code-navigation files and ten existing
diagnostics elsewhere; the repository's strict lint check remains unresolved.

Repository coverage remains `incomplete`: 40 other source files are outside the
two selected projects and retain syntax-only coverage. The indexer reuses all 97
unchanged syntax files but retries semantic analysis while coverage is incomplete.
The repository check preserves that documented behavior.

Run [the verification script](../scripts/verify-stateless-navigation.py) to repeat
the check. Its [recorded results](ingest-code-stateless-validation.json) include
the project configuration, counts, response sizes, and coverage limit. No commit,
push, or publication was made.
