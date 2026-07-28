//! On-disk cache for extracted DOCX/PDF text keyed by content hash.
//!
//! The filename schema suffix (`.md.v1`) lets us invalidate the whole cache
//! with a bump when extractor output changes — bump the suffix and old
//! entries simply miss instead of being used as stale.

use anyhow::{Context, Result};
use sha2::{Digest, Sha256};
use std::path::{Path, PathBuf};

const CACHE_SCHEMA_SUFFIX: &str = ".md.v1";

/// SHA-256 hex digest of a byte slice (used as the cache key).
pub fn hash_bytes(bytes: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(bytes);
    format!("{:x}", hasher.finalize())
}

/// Path at which an entry for `content_hash` lives under `cache_root`.
pub fn cache_path(cache_root: &Path, content_hash: &str) -> PathBuf {
    cache_root.join(format!("{content_hash}{CACHE_SCHEMA_SUFFIX}"))
}

/// Read a cached extraction if it exists. Returns None on miss or read error
/// (cache is best-effort — misses retry the real extractor).
pub fn read(cache_root: &Path, content_hash: &str) -> Option<String> {
    std::fs::read_to_string(cache_path(cache_root, content_hash)).ok()
}

/// Write an extracted text to the cache. Creates `cache_root` if needed.
pub fn write(cache_root: &Path, content_hash: &str, text: &str) -> Result<()> {
    std::fs::create_dir_all(cache_root)
        .with_context(|| format!("Cannot create extract cache dir: {}", cache_root.display()))?;
    let path = cache_path(cache_root, content_hash);
    std::fs::write(&path, text)
        .with_context(|| format!("Cannot write extract cache: {}", path.display()))?;
    Ok(())
}
