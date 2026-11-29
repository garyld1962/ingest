//! SQLite vector store for embedded document chunks.
//!
//! [inferred] Uses SQLite with the sqlite-vec extension so the index is
//! one local file with no server, and nearest-neighbour search runs inside
//! SQLite. This store holds document-pipeline chunks only; the code index
//! is a separate database. Serves FR-1 (document-pipeline behaviour this
//! work keeps unchanged) and FR-2.

use anyhow::{bail, Context, Result};
use rusqlite::{ffi, params, Connection, Error as RusqliteError};
use serde::Serialize;
use std::path::{Path, PathBuf};
use std::sync::Once;

use crate::walk::Document;

/// Schema version stamped into `metadata`; 2 is the sqlite-vec layout,
/// 1 was the legacy layout with embeddings stored in `documents`.
const SCHEMA_VERSION: u32 = 2;

/// Register sqlite-vec's entrypoint as a SQLite auto-extension so every
/// `Connection::open` picks it up. Safe to call repeatedly.
static VEC_AUTO_EXT: Once = Once::new();

/// Register sqlite-vec once per process before any connection opens.
///
/// [inferred] Auto-extension registration is process-global, so a `Once`
/// guard is the simplest way to make [`Database::open`] safe to call any
/// number of times.
fn ensure_vec_extension_registered() {
    VEC_AUTO_EXT.call_once(|| {
        // SAFETY: sqlite3_vec_init has the C signature required by
        // sqlite3_auto_extension. Called exactly once per process.
        unsafe {
            ffi::sqlite3_auto_extension(Some(std::mem::transmute::<
                *const (),
                unsafe extern "C" fn(
                    *mut ffi::sqlite3,
                    *mut *mut std::os::raw::c_char,
                    *const ffi::sqlite3_api_routines,
                ) -> std::os::raw::c_int,
            >(
                sqlite_vec::sqlite3_vec_init as *const ()
            )));
        }
    });
}

/// Default path for the SQLite vector store, given a corpus root directory.
/// Convention: `<location>/.ingest/db.sqlite`. Used by `init` and by
/// auto-location in `query` when no explicit `--db` is supplied.
///
/// [inferred] Keeping the database beside the corpus means `query` can
/// find it from the corpus path alone.
pub fn default_db_path(location: &Path) -> PathBuf {
    location.join(".ingest").join("db.sqlite")
}

/// Resolve the database path for a `query` invocation.
/// If `explicit` is supplied, require it to exist. If not, probe
/// `<search_root>/.ingest/db.sqlite`. On miss, return a helpful error.
///
/// [inferred] Fails instead of creating a database, because opening a
/// missing path with SQLite would silently create an empty one and every
/// query would return no results.
pub fn resolve_db_path(explicit: Option<&Path>, search_root: &Path) -> Result<PathBuf> {
    if let Some(p) = explicit {
        if !p.exists() {
            bail!(
                "Database not found at {}.\n\nTo create one, run:\n  ingest init <directory>\n  or  ingest embed <directory> --db {}",
                p.display(),
                p.display()
            );
        }
        return Ok(p.to_path_buf());
    }
    let auto = default_db_path(search_root);
    if !auto.exists() {
        bail!(
            "No database found at {}.\n\nRun `ingest init <path>` first, or pass `--db <path>`.",
            auto.display()
        );
    }
    Ok(auto)
}

/// A SQLite store of document chunks and their sqlite-vec embeddings.
///
/// [inferred] Chunk text lives in `documents` and vectors in the
/// `vec_documents` virtual table keyed by the same row id, so the vector
/// table can be dropped and rebuilt at a new dimension without touching
/// the schema of the text table. Serves FR-1 and FR-2.
pub struct Database {
    /// The open SQLite connection with sqlite-vec loaded.
    conn: Connection,
}

impl Database {
    /// Open or create the database at `path` (`:memory:` for a temporary
    /// one).
    ///
    /// [inferred] WAL with `synchronous = NORMAL` favours write speed during
    /// bulk embedding over durability of the very last commit, which a
    /// re-run can rebuild.
    pub fn open(path: &Path) -> Result<Self> {
        ensure_vec_extension_registered();

        let conn = Connection::open(path)
            .with_context(|| format!("Failed to open database: {}", path.display()))?;

        conn.execute_batch(
            "PRAGMA journal_mode = WAL;
             PRAGMA synchronous = NORMAL;
             PRAGMA foreign_keys = ON;",
        )?;

        Ok(Self { conn })
    }

    /// True if the DB uses the legacy (v1) schema: `documents.embedding`
    /// BLOB column, dropped when we moved to sqlite-vec.
    ///
    /// [inferred] A failed probe reads as "not legacy", so a database with
    /// no `documents` table is treated as new.
    fn has_legacy_schema(&self) -> bool {
        self.conn
            .query_row(
                "SELECT COUNT(*) FROM pragma_table_info('documents') WHERE name = 'embedding'",
                [],
                |row| row.get::<_, i64>(0),
            )
            .unwrap_or(0)
            > 0
    }

    /// Drop the legacy (v1) tables so `init` can recreate the current
    /// schema. No-op on non-legacy databases. Only the rebuild path may
    /// call this — embeddings in the old layout are not recoverable.
    pub fn drop_legacy_schema(&self) -> Result<()> {
        if self.has_legacy_schema() {
            self.conn.execute_batch(
                "DROP TABLE documents;
                 DROP TABLE IF EXISTS metadata;",
            )?;
            eprintln!("Dropped legacy (v1) schema; rebuilding with the sqlite-vec backend.");
        }
        Ok(())
    }

    /// Create the current schema if missing and stamp
    /// [`SCHEMA_VERSION`].
    ///
    /// [inferred] Idempotent through `IF NOT EXISTS`, so every command can
    /// call it. The vector table is not created here because its dimension
    /// is unknown until the first embedding arrives.
    pub fn init(&self) -> Result<()> {
        // Force a rebuild instead of silently migrating because the
        // embedding layout is not recoverable from a legacy DB.
        if self.has_legacy_schema() {
            bail!(
                "Database is using the legacy (v1) schema with in-row embeddings.\n\
                 Run `ingest init <path> --rebuild` (or `ingest embed <path> --db <db> --rebuild`)\n\
                 to rebuild the index with the current sqlite-vec backend."
            );
        }

        self.conn.execute_batch(
            "CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_file TEXT NOT NULL,
                chunk_index INTEGER NOT NULL DEFAULT 0,
                content TEXT NOT NULL,
                token_count INTEGER NOT NULL,
                created_at TEXT DEFAULT (datetime('now'))
            );

            CREATE INDEX IF NOT EXISTS idx_documents_source ON documents(source_file);

            CREATE TABLE IF NOT EXISTS metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );",
        )?;

        self.set_metadata("schema_version", &SCHEMA_VERSION.to_string())?;
        Ok(())
    }

    /// Insert or replace one `metadata` value.
    pub fn set_metadata(&self, key: &str, value: &str) -> Result<()> {
        self.conn.execute(
            "INSERT INTO metadata (key, value) VALUES (?1, ?2)
             ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            params![key, value],
        )?;
        Ok(())
    }

    /// Read one `metadata` value; `None` when the key is absent.
    pub fn get_metadata(&self, key: &str) -> Result<Option<String>> {
        let result = self.conn.query_row(
            "SELECT value FROM metadata WHERE key = ?1",
            params![key],
            |row| row.get(0),
        );
        match result {
            Ok(value) => Ok(Some(value)),
            Err(RusqliteError::QueryReturnedNoRows) => Ok(None),
            Err(e) => Err(e.into()),
        }
    }

    /// Fail when the stored embedding model differs from the current one.
    ///
    /// [inferred] Vectors from different models are not comparable, so
    /// mixing them would return meaningless similarities. Only the model
    /// name is compared; the provider appears in the message only. A
    /// database with no stored model passes, as on a first embed.
    pub fn check_model_match(&self, current_model: &str, current_provider: &str) -> Result<()> {
        let stored_model = self.get_metadata("embedding_model")?;
        let stored_provider = self.get_metadata("embedding_provider")?;

        match (stored_model, stored_provider) {
            (None, _) | (_, None) => Ok(()), // first embed, no metadata yet
            (Some(stored_model), Some(stored_provider)) => {
                if stored_model != current_model {
                    bail!(
                        "Database was embedded with {} ({}).\nCurrent config uses {} ({}).\nRe-run 'ingest embed' to rebuild with the current model.",
                        stored_model,
                        stored_provider,
                        current_model,
                        current_provider
                    );
                }
                Ok(())
            }
        }
    }

    /// Delete every chunk of one source file and its vectors; returns the
    /// number of chunk rows removed.
    ///
    /// [inferred] Vectors are deleted by id first because the virtual table
    /// has no foreign key to cascade from. The deletes do not share a
    /// transaction, so a failure part-way can leave chunk rows without
    /// vectors, which similarity search then never returns.
    pub fn delete_by_source_file(&self, source_file: &str) -> Result<usize> {
        // vec_documents rows are keyed by documents.id, so fan out via id set.
        let ids: Vec<i64> = self
            .conn
            .prepare("SELECT id FROM documents WHERE source_file = ?1")?
            .query_map(params![source_file], |row| row.get::<_, i64>(0))?
            .collect::<Result<Vec<_>, _>>()?;

        if self.vec_table_exists()? {
            for id in &ids {
                self.conn
                    .execute("DELETE FROM vec_documents WHERE rowid = ?1", params![id])?;
            }
        }

        let count = self.conn.execute(
            "DELETE FROM documents WHERE source_file = ?1",
            params![source_file],
        )?;
        Ok(count)
    }

    /// Remove every chunk, vector and metadata value, keeping the schema.
    ///
    /// [inferred] Used by rebuilds; metadata is cleared too so the next
    /// embed records the new model and dimension.
    pub fn clear_all_documents(&self) -> Result<()> {
        // Drop the vec0 virtual table entirely; dim may change on rebuild
        // (e.g. switching embedding models). It will be recreated on first
        // insert after clearing.
        self.conn
            .execute("DROP TABLE IF EXISTS vec_documents", [])?;
        self.conn.execute_batch(
            "DELETE FROM documents;
             DELETE FROM metadata;",
        )?;
        // Re-stamp schema version so downstream reads see a coherent DB.
        self.set_metadata("schema_version", &SCHEMA_VERSION.to_string())?;
        Ok(())
    }

    /// True once the first embedding has created `vec_documents`.
    fn vec_table_exists(&self) -> Result<bool> {
        let n: i64 = self.conn.query_row(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='vec_documents'",
            [],
            |row| row.get(0),
        )?;
        Ok(n > 0)
    }

    /// Create the vec0 virtual table for the detected embedding dimension.
    /// Idempotent: no-op if the table already exists.
    ///
    /// [inferred] The dimension comes from the first vector inserted and is
    /// recorded as `embedding_dim`. A later vector of another length is
    /// rejected by sqlite-vec on insert rather than here.
    fn ensure_vec_table(&self, dim: usize) -> Result<()> {
        if self.vec_table_exists()? {
            return Ok(());
        }
        self.conn.execute_batch(&format!(
            "CREATE VIRTUAL TABLE vec_documents USING vec0(
                embedding float[{dim}] distance_metric=cosine
            );"
        ))?;
        self.set_metadata("embedding_dim", &dim.to_string())?;
        Ok(())
    }

    /// Insert one chunk, and its embedding when given; returns the row id.
    ///
    /// [inferred] Non-finite and zero-norm vectors are refused before any
    /// write, because cosine distance is undefined for them and they would
    /// corrupt rankings. The chunk and vector inserts are separate
    /// statements, so a failed vector insert leaves a chunk row with no
    /// vector.
    pub fn insert_document(
        &self,
        source_file: &str,
        chunk_index: i32,
        content: &str,
        token_count: usize,
        embedding: Option<&[f32]>,
    ) -> Result<i64> {
        if let Some(e) = embedding {
            if !e.iter().all(|v| v.is_finite()) {
                bail!(
                    "Refusing to insert non-finite embedding for {} (chunk {}).",
                    source_file,
                    chunk_index
                );
            }
            let norm_sq: f32 = e.iter().map(|v| v * v).sum();
            if norm_sq == 0.0 {
                bail!(
                    "Refusing to insert zero-norm embedding for {} (chunk {}); cosine distance is undefined.",
                    source_file,
                    chunk_index
                );
            }
            self.ensure_vec_table(e.len())?;
        }

        self.conn.execute(
            "INSERT INTO documents (source_file, chunk_index, content, token_count)
             VALUES (?1, ?2, ?3, ?4)",
            params![source_file, chunk_index, content, token_count as i64],
        )?;
        let doc_id = self.conn.last_insert_rowid();

        if let Some(e) = embedding {
            let bytes = f32_slice_to_bytes(e);
            self.conn.execute(
                "INSERT INTO vec_documents(rowid, embedding) VALUES (?1, ?2)",
                params![doc_id, &bytes[..]],
            )?;
        }

        Ok(doc_id)
    }

    /// Find top-k most similar documents to a query embedding using sqlite-vec's
    /// cosine-distance virtual table. Returns `similarity = 1 - distance`.
    ///
    /// [inferred] An empty store returns no results rather than an error, so
    /// callers can report a GAP. The query vector gets the same finite and
    /// non-zero checks as stored ones.
    pub fn find_similar(&self, query_embedding: &[f32], top_k: usize) -> Result<Vec<SimilarDoc>> {
        if !self.vec_table_exists()? {
            return Ok(Vec::new());
        }

        if !query_embedding.iter().all(|v| v.is_finite()) {
            bail!("Query embedding contains non-finite values");
        }
        let norm_sq: f32 = query_embedding.iter().map(|v| v * v).sum();
        if norm_sq == 0.0 {
            bail!("Query embedding has zero norm; cosine distance is undefined.");
        }

        let q_bytes = f32_slice_to_bytes(query_embedding);
        let mut stmt = self.conn.prepare(
            "SELECT d.id, d.source_file, d.chunk_index, d.content, d.token_count, v.distance
             FROM vec_documents v
             JOIN documents d ON d.id = v.rowid
             WHERE v.embedding MATCH ?1 AND k = ?2
             ORDER BY v.distance",
        )?;

        let results: Vec<SimilarDoc> = stmt
            .query_map(params![&q_bytes[..], top_k as i64], |row| {
                let id: i64 = row.get(0)?;
                let source_file: String = row.get(1)?;
                let chunk_index: i32 = row.get(2)?;
                let content: String = row.get(3)?;
                let token_count: i64 = row.get(4)?;
                let distance: f64 = row.get(5)?;
                Ok(SimilarDoc {
                    id,
                    source_file,
                    chunk_index,
                    content,
                    token_count: token_count as usize,
                    similarity: (1.0 - distance) as f32,
                })
            })?
            .collect::<Result<Vec<_>, _>>()?;

        Ok(results)
    }
}

/// One retrieval hit: a stored chunk and its similarity to the query.
///
/// [inferred] Serializable so `ingest query --retrieve-only` can
/// emit hits as JSON with their provenance intact. Serves FR-1 and FR-2.
#[derive(Debug, Serialize)]
pub struct SimilarDoc {
    /// Row id in `documents`.
    pub id: i64,
    /// Relative path of the file the chunk came from.
    pub source_file: String,
    /// Zero-based position of the chunk within its file.
    pub chunk_index: i32,
    /// The stored chunk text, with its original Markdown.
    pub content: String,
    /// Approximate token count of `content`.
    pub token_count: usize,
    /// Cosine similarity, `1 - distance`; higher is closer.
    pub similarity: f32,
}

/// Embed all documents in a corpus, chunking large documents before storage.
/// Each chunk gets its own embedding and row in the database.
///
/// [inferred] Markdown is stripped only from the text sent to the embedder;
/// the stored chunk keeps its original text so citations quote the source.
/// Texts go to the embedder in batches of 10, and the first failed batch
/// stops the run with earlier batches already stored.
pub async fn embed_corpus(
    db: &Database,
    embedder: &dyn crate::llm::EmbeddingProvider,
    corpus: &[Document],
    max_chunk_tokens: usize,
) -> Result<()> {
    let embed_batch_size = 10;

    let mut all_chunks: Vec<(String, i32, String)> = Vec::new();

    for doc in corpus {
        let doc_tokens = crate::tokens::approx_tokens(&doc.content);
        if doc_tokens > max_chunk_tokens {
            let text_chunks = crate::tokens::chunk_text(&doc.content, max_chunk_tokens);
            for (idx, chunk) in text_chunks.into_iter().enumerate() {
                all_chunks.push((doc.relative_path.clone(), idx as i32, chunk));
            }
        } else {
            all_chunks.push((doc.relative_path.clone(), 0, doc.content.clone()));
        }
    }

    eprintln!(
        "Chunked {} documents into {} pieces for embedding",
        corpus.len(),
        all_chunks.len()
    );

    for batch in all_chunks.chunks(embed_batch_size) {
        let texts: Vec<String> = batch
            .iter()
            .map(|(_, _, content)| crate::markdown::strip_markdown(content))
            .collect();
        let embeddings = embedder.embed(&texts).await?;

        for ((source_file, chunk_index, content), embedding) in batch.iter().zip(embeddings.iter())
        {
            let token_count = crate::tokens::approx_tokens(content);
            db.insert_document(
                source_file,
                *chunk_index,
                content,
                token_count,
                Some(embedding),
            )?;
        }
    }

    eprintln!("Embedded {} chunks.", all_chunks.len());
    Ok(())
}

/// Encode a vector as little-endian `f32` bytes, the blob format sqlite-vec
/// reads.
fn f32_slice_to_bytes(floats: &[f32]) -> Vec<u8> {
    floats.iter().flat_map(|f| f.to_le_bytes()).collect()
}
