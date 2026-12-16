---
task: 2
title: Index a Rust crate and report semantic availability (v2)
depends_on: [1]
write_scope:
  - src/code/model.rs
  - src/code/scan.rs
  - src/code/index.rs
  - src/code/semantic.rs
  - tests/code_index.rs
  - tests/code_semantic.rs
test_cases: [TC-37, TC-38, TC-39, TC-40, TC-41, TC-42]
lane: deep
lane_reason: Clause 1 applies because src/code/model.rs matches the src/code/** adversarial trigger.
milestone_end: false
---

Consume parse_rust and the stamped model. Add Language::Rust with lowercase serde and as_str, exact rs in from_path and the Rust UTF-8 error label. Keep other suffixes and setup.py unchanged. Match exact Cargo.toml, Cargo.lock, rust-toolchain.toml and rust-toolchain before scan's early continue. Hash raw config bytes without decoding. Apply the exact target parent test to Rust source and config only alongside the Python parent filter. Preserve common exclusions, hidden directory and dotfile rules, ignores and non-following walk.

Compare exact source and input maps with and without include_generated. Include .RS, .rlib, .rmeta, .rs.in, nested configs with invalid UTF-8, target/A.cs, target/b.ts, target/c.py, target/d.rs, Target/e.rs, retarget/f.rs, .hidden, .ignore and a Unix symlink. Confirm configs alone yield no language. Use src/lib.rs, src/code/mod.rs and src/code/model.rs with a BOM, CRLF, Unicode identifiers, attributes, a local use and method calls. Verify persisted hashes, ranges, import ownership and original slices. Check reuse, rename and deletion counts across four languages. Verify the raw Cargo hashes independently and check that an unchanged update reuses every row.

Add explicit Rust dispatch to update_index and retain the unknown-language error. Keep scan before open, begin_update before state comparison, reuse or parse before analysis and input equality on rescan before store.update. Read stored files and state after failure. For each config change same-length bytes and check changed_inputs and source reuse. Separately seed a complete C# analysis in an isolated C# plus config root with semantics enabled and no helper. Prove no refresh on unchanged input then refresh to unavailable on config edit, avoiding the automatic retry false positive.

In semantic.rs return None for Rust in language_fingerprint. In invoke bail with "Rust has no semantic adapter" before helper lookup, request construction or launch. Map analyze failure to rust-adapter warning, unavailable, protocol 1 and empty compiler facts. Keep disabled handling in index.rs. Verify helper_hashes absence, zero facts and no helper version. Supply a marker executable via settings on Unix, check exact refusal and no marker on repeated updates. Verify C# and TypeScript helper_request filters and unchanged Python behavior.

### Required tests

- TC-37 (Index) A crate under src/code alongside C#, TypeScript and Python shares one database, preserves exact Rust bytes and replaces renamed or deleted rows.
- TC-38 (Index) Both generated modes yield exact source and hash sets across suffixes, hidden and ignored paths, symlinks, target parents, sibling languages and config-only trees.
- TC-39 (Index) Each of the four config edits alone changes exactly one freshness path and refreshes enabled analysis without reparsing unchanged sources.
- TC-40 (Index) An invalid UTF-8 Rust file reports its language and path and leaves the committed files and state unchanged.
- TC-41 (Semantic) Rust moves from disabled to unavailable to disabled to absent while unrelated languages retain their own analyses.
- TC-42 (Semantic) A supplied Rust helper never runs or produces a fingerprint even on retry, and other helper requests exclude Rust.

**Acceptance:**
- `cargo test --locked --test code_index --test code_semantic` exits 0
- `cargo test --locked --test code_rs_syntax` exits 0
- `cargo build --locked --bin ingest-code` exits 0
