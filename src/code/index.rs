use super::{model::*, scan, store::CodeStore, syntax::parse_csharp};
use anyhow::{ensure, Context, Result};
use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};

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
            let file = parse_csharp(path, source, settings.max_chunk_bytes)?;
            changed.push(file.clone());
            files.push(file);
            stats.parsed += 1;
        }
    }
    let helper_hash = settings
        .helper
        .as_ref()
        .and_then(|p| super::semantic::helper_fingerprint(p));
    let semantic_changed = invalidated
        || previous.as_ref().is_none_or(|p| {
            p.input_hashes != current.inputs
                || p.helper_hash != helper_hash
                || matches!(p.semantics.status.as_str(), "unavailable" | "incomplete")
        });
    let semantics = if settings.semantic && semantic_changed {
        stats.semantic_refreshed = true;
        super::semantic::analyze(&root, &settings, &files).await
    } else if settings.semantic {
        previous.as_ref().unwrap().semantics.clone()
    } else {
        SemanticAnalysis {
            protocol_version: PROTOCOL_VERSION,
            status: "disabled".into(),
            ..Default::default()
        }
    };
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
        helper_hash,
        semantics,
    };
    store.update(&state, &changed, &deleted, invalidated)?;
    Ok((state, stats))
}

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
    if let Some(helper) = &state.settings.helper {
        let hash = super::semantic::helper_fingerprint(helper);
        if hash != state.helper_hash {
            reasons.push("Semantic helper changed or is unavailable".into());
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
