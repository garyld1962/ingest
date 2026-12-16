//! Index updates and freshness checks for the Code Index.
//!
//! An update scans the repository, reuses the parsed records of every file
//! whose content hash is unchanged, reparses the rest with the extractor for
//! its [`Language`](crate::code::model::Language), optionally runs
//! semantic analysis, and commits the result to
//! [`CodeStore`](crate::code::store::CodeStore) in one transaction. Freshness is decided by comparing the SHA-256 hash of each
//! input's bytes with the stored hash, never by modification time. See
//! docs/decisions/ingest-code-typescript-m1/0002-content-hash-freshness.md.
//!
//! Cache invalidation: a change to
//! [`SCHEMA_VERSION`](crate::code::model::SCHEMA_VERSION),
//! [`PARSER_VERSION`](crate::code::model::PARSER_VERSION), the
//! [`IndexSettings`](crate::code::model::IndexSettings) or the canonical
//! repository root discards every cached file, because any of them can change the records a parse produces. Each
//! Language's Semantic Analysis is refreshed across the whole repository
//! whenever any input or that Language's helper fingerprint changes, so a
//! relationship that points at an edited or deleted callee cannot survive in
//! an unchanged caller.
//!
//! Invariant: a committed snapshot matches one consistent set of inputs. The
//! repository is scanned again just before commit, and the update is refused
//! if any input hash changed while it was parsing or analysing.
//!
//! C#, Python and TypeScript Source Files share one Code Index and one transaction,
//! so a mixed repository has a single snapshot with one freshness answer.
//!
//! Failure modes: unreadable or non-UTF-8 source, a chunk size below four
//! bytes, or a repository edited during indexing aborts the update and leaves
//! the previous index in place. A failing semantic helper does not abort it;
//! see [`crate::code::semantic::analyze`].
//!
//! Serves FR-3, FR-9 and FR-10.
use super::{
    model::*, scan, store::CodeStore, syntax::parse_csharp, syntax_py::parse_python,
    syntax_ts::parse_typescript,
};
use anyhow::{ensure, Context, Result};
use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};

/// Brings the Code Index under `root` up to date and returns the committed
/// state with counts of reused, reparsed and deleted files.
///
/// The write lock is taken with [`CodeStore::begin_update`] before the
/// previous state is read, so two concurrent updates cannot both build on the
/// same old snapshot. A file is reused only when the stored row for the same
/// path has a `content_hash` equal to the hash from this scan
/// (docs/decisions/ingest-code-typescript-m1/0002-content-hash-freshness.md).
/// The grammar is not part of that key: renaming `a.ts` to `a.tsx` changes the
/// path, so the old row is deleted and the new path is parsed. Every other
/// file is parsed by [`parse_csharp`], [`parse_python`] or [`parse_typescript`] according to its
/// [`Language`].
/// `rebuild` forces full invalidation, which also clears damaged metadata
/// inside the same transaction.
///
/// Semantic Analysis is decided per [`Language`], and only for the Languages
/// that have Source Files in this snapshot, so a Language without files gets
/// no entry. A Language's analysis is rerun when the cache was invalidated,
/// when any input hash or that Language's helper fingerprint changed, when it
/// has no previous entry, or when its previous run was `unavailable` or
/// `incomplete`, so a transient helper failure is retried on the next update.
/// This is the rule the single analysis used before Languages, applied to each
/// Language. Any input change refreshes every Language rather than only the
/// Language it belongs to: an extra refresh costs time, while a missed one
/// would keep a stale relationship. Otherwise the
/// previous [`SemanticAnalysis`] of that Language is kept. Without
/// `settings.semantic` each analysis is recorded as `disabled`. Each helper is
/// sent only its own Language's Source Files (see
/// [`super::semantic::analyze`]), and one helper's failure leaves the other
/// Language's analysis as computed.
///
/// Before commit the repository is scanned a second time. If any input hash
/// differs from the first scan, the update fails with "Repository changed
/// during indexing; retry index" rather than commit symbols parsed from one
/// version of a file alongside relationships computed from another.
///
/// # Errors
///
/// Returns an error when `max_chunk_bytes` is below four, the root cannot be
/// resolved, a source cannot be read or parsed, the store cannot be opened or
/// written, or inputs changed during indexing. Serves FR-3, FR-9 and FR-10.
pub async fn update_index(
    root: &Path,
    settings: IndexSettings,
    rebuild: bool,
) -> Result<(IndexState, UpdateStats)> {
    ensure!(
        settings.max_chunk_bytes >= 4,
        "max_chunk_bytes must be at least 4"
    );
    let root = root.canonicalize().context("Cannot resolve repository")?;
    let current = scan::scan(&root, &settings)?;
    let mut store = CodeStore::open(&root)?;
    store.begin_update()?;
    let previous = if rebuild { None } else { store.state()? };
    let invalidated = rebuild
        || previous.as_ref().is_none_or(|p| {
            p.schema_version != SCHEMA_VERSION
                || p.parser_version != PARSER_VERSION
                || p.settings != settings
                || p.root != root.to_string_lossy()
        });
    let old_files = if invalidated {
        Default::default()
    } else {
        store.files()?
    };
    let deleted: Vec<_> = old_files
        .keys()
        .filter(|p| !current.sources.contains_key(*p))
        .cloned()
        .collect();
    let mut files = vec![];
    let mut changed = vec![];
    let mut stats = UpdateStats {
        invalidated,
        deleted: deleted.len(),
        ..Default::default()
    };
    for (path, source) in &current.sources {
        if let Some(old) = old_files
            .get(path)
            .filter(|f| current.inputs.get(path) == Some(&f.content_hash))
        {
            files.push(old.clone());
            stats.reused += 1;
        } else {
            let file = match Language::from_path(path) {
                Some(Language::Typescript) => {
                    parse_typescript(path, source, settings.max_chunk_bytes)?
                }
                Some(Language::Csharp) => parse_csharp(path, source, settings.max_chunk_bytes)?,
                Some(Language::Python) => parse_python(path, source, settings.max_chunk_bytes)?,
                None => anyhow::bail!("Cannot index source {path}: unrecognized language"),
            };
            changed.push(file.clone());
            files.push(file);
            stats.parsed += 1;
        }
    }
    let helper_hashes: std::collections::BTreeMap<_, _> = settings
        .helpers
        .iter()
        .filter_map(|(language, p)| {
            super::semantic::language_fingerprint(*language, p).map(|h| (*language, h))
        })
        .collect();
    let languages: std::collections::BTreeSet<_> = current
        .sources
        .keys()
        .filter_map(|p| Language::from_path(p))
        .collect();
    let mut semantic_analyses = std::collections::BTreeMap::new();
    for language in languages {
        let kept = previous.as_ref().and_then(|p| {
            let analysis = p.semantic_analyses.get(&language)?;
            let refresh = invalidated
                || p.input_hashes != current.inputs
                || p.helper_hashes.get(&language) != helper_hashes.get(&language)
                || matches!(analysis.status.as_str(), "unavailable" | "incomplete");
            (!refresh).then(|| analysis.clone())
        });
        let analysis = match kept {
            Some(analysis) if settings.semantic => analysis,
            _ if settings.semantic => {
                stats.semantic_refreshed = true;
                super::semantic::analyze(&root, &settings, language, &files).await
            }
            _ => SemanticAnalysis {
                protocol_version: HELPER_PROTOCOL_VERSION,
                status: "disabled".into(),
                ..Default::default()
            },
        };
        semantic_analyses.insert(language, analysis);
    }
    // Refuse to commit a mixed snapshot if a writer edited sources during analysis.
    let verified = scan::scan(&root, &settings)?;
    ensure!(
        verified.inputs == current.inputs,
        "Repository changed during indexing; retry index"
    );
    let state = IndexState {
        schema_version: SCHEMA_VERSION,
        parser_version: PARSER_VERSION.into(),
        root: root.to_string_lossy().into(),
        indexed_commit: scan::git_commit(&root),
        indexed_at: SystemTime::now().duration_since(UNIX_EPOCH)?.as_secs(),
        content_hash: scan::input_hash(&current.inputs),
        input_hashes: current.inputs,
        settings,
        helper_hashes,
        semantic_analyses,
    };
    store.update(&state, &changed, &deleted, invalidated)?;
    Ok((state, stats))
}

/// Reports whether a stored snapshot still matches the repository on disk,
/// and why not.
///
/// [`super::query::Snapshot::load`] calls this, so each query response says whether its ranges can be
/// trusted. The check rescans and hashes current inputs rather than reading
/// timestamps
/// (docs/decisions/ingest-code-typescript-m1/0002-content-hash-freshness.md),
/// and it also compares the schema and parser versions, the canonical root,
/// each configured Language's helper fingerprint and the Git commit. A changed
/// or missing helper is reported once per Language, naming it. It never
/// fails: a scan error becomes a stale reason, because a snapshot that cannot
/// be verified must not be labelled fresh. Serves FR-3, FR-9 and FR-10.
pub fn freshness(root: &Path, state: &IndexState) -> Freshness {
    let mut reasons = vec![];
    let mut changed_inputs = vec![];
    if state.schema_version != SCHEMA_VERSION {
        reasons.push("Index schema version changed".into());
    }
    if state.parser_version != PARSER_VERSION {
        reasons.push("Parser/grammar version changed".into());
    }
    if root
        .canonicalize()
        .ok()
        .as_ref()
        .map(|r| r.to_string_lossy().to_string())
        != Some(state.root.clone())
    {
        reasons.push("Repository location changed".into());
    }
    match scan::scan(root, &state.settings) {
        Ok(current) => {
            let mut paths: std::collections::BTreeSet<_> = state.input_hashes.keys().collect();
            paths.extend(current.inputs.keys());
            changed_inputs = paths
                .into_iter()
                .filter(|p| state.input_hashes.get(*p) != current.inputs.get(*p))
                .cloned()
                .collect();
            if !changed_inputs.is_empty() {
                reasons.push("Source or project inputs changed since indexing".into());
            }
        }
        Err(e) => reasons.push(format!("Cannot verify repository inputs: {e}")),
    }
    for (language, helper) in &state.settings.helpers {
        let hash = super::semantic::language_fingerprint(*language, helper);
        if hash.as_ref() != state.helper_hashes.get(language) {
            reasons.push(format!(
                "Semantic helper for {} changed or is unavailable",
                language.as_str()
            ));
        }
    }
    let commit = scan::git_commit(root);
    if commit != state.indexed_commit {
        reasons.push("Git commit changed since indexing".into());
    }
    Freshness {
        stale: !reasons.is_empty(),
        changed_inputs,
        reasons,
    }
}
