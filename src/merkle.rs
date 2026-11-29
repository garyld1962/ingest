//! Content-hash snapshots of a source directory for incremental embedding.
//!
//! [inferred] `ingest embed` compares the saved tree with a fresh one to
//! re-embed only new and changed files and to drop deleted ones. Content
//! hashes decide what changed; mtimes only let unchanged files skip
//! re-hashing. Serves FR-1 (document-pipeline behaviour this work keeps
//! unchanged) and FR-2.

use anyhow::{Context, Result};
use ignore::WalkBuilder;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};

/// A snapshot of a source directory: one content hash per file, plus
/// per-directory and root hashes.
///
/// [inferred] `BTreeMap` keeps paths sorted, so the root and directory
/// hashes and the saved JSON are deterministic for the same files. Serves
/// FR-1 and FR-2.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MerkleTree {
    /// SHA-256 over every `(path, content_hash)` pair in path order; equal
    /// roots mean identical file sets and contents.
    pub root_hash: String,
    /// Build time as Unix seconds, stored as a string.
    pub created_at: String,
    /// File entries keyed by path relative to the source directory.
    pub files: BTreeMap<String, FileEntry>,
    /// Hash of each directory's direct files, keyed by relative directory
    /// path (`.` for the root).
    pub directories: BTreeMap<String, String>,
}

/// The recorded state of one file.
///
/// [inferred] Stores mtime beside the hash so an unchanged mtime can skip
/// re-reading the file on the next build.
/// Serves FR-1 and FR-2.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FileEntry {
    /// Lowercase hex SHA-256 of the file bytes.
    pub content_hash: String,
    /// Modification time in nanoseconds since the Unix epoch, or 0 when
    /// unavailable.
    pub mtime: u64,
}

/// One difference between two trees, keyed by relative path.
///
/// [inferred] Change detection compares content hashes, not mtimes, so a
/// touched but unchanged file is not reported as modified.
/// Serves FR-1 and FR-2.
#[derive(Debug)]
pub enum FileChange {
    /// The path exists only in the new tree.
    New {
        /// Relative path of the added file.
        path: String,
    },
    /// The path exists in both trees with different content hashes.
    Modified {
        /// Relative path of the changed file.
        path: String,
    },
    /// The path exists only in the old tree.
    Deleted {
        /// Relative path of the removed file.
        path: String,
    },
}

impl MerkleTree {
    /// Build a Merkle tree from a directory.
    /// If `previous` is provided, reuse content hashes for files with unchanged mtime.
    ///
    /// [inferred] Directory entries are detected with `is_some_and`, which
    /// treats a missing file type as "not a directory". Serves FR-1.
    pub fn build(root: &Path, previous: Option<&MerkleTree>) -> Result<Self> {
        let root = root
            .canonicalize()
            .with_context(|| format!("Cannot resolve path: {}", root.display()))?;

        let mut files: BTreeMap<String, FileEntry> = BTreeMap::new();

        let walker = WalkBuilder::new(&root)
            .hidden(true)
            .git_ignore(true)
            .git_global(true)
            .filter_entry(|entry| {
                if entry.file_type().is_some_and(|ft| ft.is_dir()) {
                    if let Some(name) = entry.path().file_name() {
                        if name == ".ingest" {
                            return false;
                        }
                    }
                }
                true
            })
            .build();

        for entry in walker {
            let entry = entry?;
            let path = entry.path();

            if !path.is_file() {
                continue;
            }

            // Skip binary files (first 8KB null-byte check), except formats
            // with a dedicated extractor (DOCX/PDF are binary containers).
            if !crate::extract::is_extractable(path) && is_binary(path) {
                continue;
            }

            let relative = path
                .strip_prefix(&root)
                .unwrap_or(path)
                .display()
                .to_string();

            let mtime = get_mtime(path);

            // mtime fast path: reuse hash from previous tree if mtime is unchanged
            let content_hash = if let Some(prev) = previous {
                if let Some(prev_entry) = prev.files.get(&relative) {
                    if prev_entry.mtime == mtime {
                        prev_entry.content_hash.clone()
                    } else {
                        hash_file(path)?
                    }
                } else {
                    hash_file(path)?
                }
            } else {
                hash_file(path)?
            };

            files.insert(
                relative,
                FileEntry {
                    content_hash,
                    mtime,
                },
            );
        }

        // Build directory hashes from sorted child hashes
        let mut directories: BTreeMap<String, String> = BTreeMap::new();
        build_directory_hashes(&files, &mut directories);

        // Root hash: hash of all (path, hash) pairs sorted
        let root_hash = compute_root_hash(&files);

        let created_at = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_secs()
            .to_string();

        Ok(MerkleTree {
            root_hash,
            created_at,
            files,
            directories,
        })
    }

    /// Diff old tree (self) against new_tree, returning the set of changes.
    ///
    /// [inferred] New and modified paths come first in path order, then
    /// deleted ones, so the output is deterministic.
    pub fn diff(&self, new_tree: &MerkleTree) -> Vec<FileChange> {
        let mut changes = Vec::new();

        // Files in new tree: New or Modified
        for (path, new_entry) in &new_tree.files {
            match self.files.get(path) {
                None => changes.push(FileChange::New { path: path.clone() }),
                Some(old_entry) => {
                    if old_entry.content_hash != new_entry.content_hash {
                        changes.push(FileChange::Modified { path: path.clone() });
                    }
                }
            }
        }

        // Files in old tree not in new tree: Deleted
        for path in self.files.keys() {
            if !new_tree.files.contains_key(path) {
                changes.push(FileChange::Deleted { path: path.clone() });
            }
        }

        changes
    }

    /// Serialize as pretty-printed JSON for `.ingest/merkle.json`.
    pub fn to_json(&self) -> Result<String> {
        serde_json::to_string_pretty(self).context("Failed to serialize MerkleTree")
    }

    /// Parse a tree saved by [`MerkleTree::to_json`].
    pub fn from_json(json: &str) -> Result<Self> {
        serde_json::from_str(json).context("Failed to deserialize MerkleTree")
    }

    /// Load from `.ingest/merkle.json` relative to source_dir, or None if not present.
    ///
    /// [inferred] A missing file means a first run; a present but corrupt
    /// file is an error rather than a silent full rebuild.
    pub fn load(source_dir: &Path) -> Result<Option<Self>> {
        let path = source_dir.join(".ingest").join("merkle.json");
        if !path.exists() {
            return Ok(None);
        }
        let json = std::fs::read_to_string(&path)
            .with_context(|| format!("Cannot read merkle file: {}", path.display()))?;
        let tree = Self::from_json(&json)?;
        Ok(Some(tree))
    }

    /// Save to `.ingest/merkle.json` relative to source_dir.
    ///
    /// [inferred] The state lives beside the corpus under `.ingest/`, which
    /// both walkers skip so it is never indexed itself.
    pub fn save(&self, source_dir: &Path) -> Result<()> {
        let ingest_dir = source_dir.join(".ingest");
        std::fs::create_dir_all(&ingest_dir)
            .with_context(|| format!("Cannot create .ingest dir: {}", ingest_dir.display()))?;
        let path = ingest_dir.join("merkle.json");
        let json = self.to_json()?;
        std::fs::write(&path, json)
            .with_context(|| format!("Cannot write merkle file: {}", path.display()))?;
        Ok(())
    }
}

/// Compute the change set for an embed run.
/// With `rebuild` (or no previous tree) every file in `current` is New,
/// because the caller clears the database before re-embedding.
///
/// [inferred] Centralising this rule keeps `embed --rebuild` and a first
/// run on the same code path as an incremental run.
pub fn changes_for_run(
    previous: Option<&MerkleTree>,
    current: &MerkleTree,
    rebuild: bool,
) -> Vec<FileChange> {
    match previous {
        Some(prev) if !rebuild => prev.diff(current),
        _ => current
            .files
            .keys()
            .map(|p| FileChange::New { path: p.clone() })
            .collect(),
    }
}

/// Lowercase hex SHA-256 of the whole file.
///
/// [inferred] Reads the file into memory; corpus files are expected to be
/// documents, not multi-gigabyte blobs.
fn hash_file(path: &Path) -> Result<String> {
    let bytes = std::fs::read(path)
        .with_context(|| format!("Cannot read file for hashing: {}", path.display()))?;
    let mut hasher = Sha256::new();
    hasher.update(&bytes);
    let result = hasher.finalize();
    Ok(format!("{:x}", result))
}

/// Modification time in nanoseconds since the epoch, or 0 on any error.
///
/// [inferred] Returning 0 instead of failing means a file with no readable
/// mtime is simply re-hashed when its stored mtime differs.
fn get_mtime(path: &Path) -> u64 {
    path.metadata()
        .ok()
        .and_then(|m| m.modified().ok())
        .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
        .map(|d| d.as_nanos() as u64)
        .unwrap_or(0)
}

/// True when the first 8 KiB contain a NUL byte, or the file is unreadable.
///
/// [inferred] A NUL-byte heuristic similar to Git's; an unreadable file is
/// treated as binary so it is skipped instead of failing the build.
fn is_binary(path: &Path) -> bool {
    let Ok(bytes) = std::fs::read(path) else {
        return true;
    };
    let check_len = bytes.len().min(8192);
    bytes[..check_len].contains(&0)
}

/// Hash every `(path, content_hash)` pair in path order.
///
/// [inferred] NUL separators make the encoding unambiguous, so two
/// different file sets cannot hash the same by shifting bytes between path
/// and hash.
fn compute_root_hash(files: &BTreeMap<String, FileEntry>) -> String {
    let mut hasher = Sha256::new();
    for (path, entry) in files {
        hasher.update(path.as_bytes());
        hasher.update(b"\0");
        hasher.update(entry.content_hash.as_bytes());
        hasher.update(b"\0");
    }
    format!("{:x}", hasher.finalize())
}

/// Fill `directories` with one hash per directory over its direct files.
///
/// [inferred] Only direct children are hashed, not subdirectory hashes, so
/// these are per-directory fingerprints rather than a full Merkle chain;
/// the root hash covers the whole tree.
fn build_directory_hashes(
    files: &BTreeMap<String, FileEntry>,
    directories: &mut BTreeMap<String, String>,
) {
    // Collect all parent directories
    let mut dir_children: BTreeMap<String, Vec<(String, String)>> = BTreeMap::new();

    for (path, entry) in files {
        let p = std::path::Path::new(path);
        if let Some(parent) = p.parent() {
            let dir = parent.display().to_string();
            let dir = if dir.is_empty() { ".".to_string() } else { dir };
            dir_children
                .entry(dir)
                .or_default()
                .push((path.clone(), entry.content_hash.clone()));
        }
    }

    for (dir, mut children) in dir_children {
        children.sort_by(|a, b| a.0.cmp(&b.0));
        let mut hasher = Sha256::new();
        for (name, hash) in &children {
            hasher.update(name.as_bytes());
            hasher.update(b"\0");
            hasher.update(hash.as_bytes());
            hasher.update(b"\0");
        }
        directories.insert(dir, format!("{:x}", hasher.finalize()));
    }
}
