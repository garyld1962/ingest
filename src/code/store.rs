//! SQLite persistence for the Code Index at `.ingest-code/index.sqlite`.
//!
//! The index lives in its own file, apart from the document store, so source
//! bytes never pass through Markdown cleanup and the index can be deleted and
//! rebuilt without touching document ingestion state. See
//! docs/decisions/ingest-code-typescript-m1/0001-separate-code-index.md.
//!
//! The schema is two tables. `state` holds exactly one row (`id=1`) with the
//! serialized [`IndexState`]. `files` holds one row per source path with its
//! content hash and the serialized [`ParsedFile`]. [inferred] Records are stored as JSON
//! rather than normalized columns, so the stored form is the same serde form
//! the query layer returns. A change to that form is handled by bumping
//! [`SCHEMA_VERSION`], which makes the next index run rebuild every file row
//! from scratch, provided the stored [`IndexState`] still parses. The stored
//! state is deserialized before its version is compared, so an incompatible
//! change to the [`IndexState`] shape makes the next run fail with a rebuild
//! hint instead, and the caller must run `ingest-code index --rebuild`.
//!
//! Invariant: a reader always sees one complete snapshot. Writers take the
//! SQLite write lock with `BEGIN IMMEDIATE` before they read the previous
//! state, and replace files and metadata in one transaction, so a failed or
//! concurrent update never leaves a torn mix of old and new rows. Freshness
//! of the stored rows is decided by content hash, never by modification time.
//! See docs/decisions/ingest-code-typescript-m1/0002-content-hash-freshness.md.
//!
//! Failure modes: a missing index file is an error that tells the caller to
//! run `ingest-code index`; corrupt metadata JSON is an error that tells the
//! caller to rebuild; a locked database is retried for up to 10 seconds
//! before the SQLite busy error is returned.
//!
//! Serves FR-2, FR-9 and FR-10.
use super::model::*;
use anyhow::{bail, Context, Result};
use rusqlite::{params, Connection, OpenFlags, OptionalExtension};
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

/// Returns the Code Index path under a repository root.
///
/// [inferred] The index lives inside the repository it describes, so moving or deleting
/// the repository takes its index along. A moved repository is still detected
/// as stale, because [`IndexState::root`] records the canonical root.
pub fn index_path(root: &Path) -> PathBuf {
    root.join(".ingest-code/index.sqlite")
}

/// A connection to one repository's Code Index.
///
/// Opened read-write with [`CodeStore::open`] for indexing, or read-only with
/// [`CodeStore::read`] for queries, so a query can never create or change an
/// index. Serves FR-2 and FR-9.
pub struct CodeStore {
    /// The SQLite connection. Its autocommit flag tells [`CodeStore::update`]
    /// whether the caller already holds the write transaction.
    conn: Connection,
}
impl CodeStore {
    /// Serialize index writers before reading the previous state. Readers can still
    /// retrieve the committed snapshot while a writer analyzes sources.
    ///
    /// `BEGIN IMMEDIATE` takes the write lock at once, rather than on the first
    /// write as a plain `BEGIN` would. Two writers therefore cannot both read the
    /// same previous state and then race to commit diverging snapshots. The
    /// transaction stays open until [`CodeStore::update`] commits or rolls back.
    pub fn begin_update(&self) -> Result<()> {
        self.conn.execute_batch("BEGIN IMMEDIATE")?;
        Ok(())
    }
    /// Opens the Code Index for writing, creating the directory, the file and
    /// both tables when they do not exist.
    ///
    /// Waits up to 10 seconds for a lock held by another writer instead of
    /// failing at once. Fails when the directory or database cannot be created.
    pub fn open(root: &Path) -> Result<Self> {
        std::fs::create_dir_all(root.join(".ingest-code"))?;
        let conn = Connection::open(index_path(root))?;
        conn.busy_timeout(std::time::Duration::from_secs(10))?;
        conn.execute_batch("PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY CHECK(id=1), json TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, content_hash TEXT NOT NULL, json TEXT NOT NULL);")?;
        Ok(Self { conn })
    }
    /// Opens an existing Code Index read-only for queries.
    ///
    /// Checks for the file first, so a repository that was never indexed gets
    /// an error naming the command to run, rather than an empty database being
    /// created as a side effect of a query.
    pub fn read(root: &Path) -> Result<Self> {
        let path = index_path(root);
        if !path.is_file() {
            bail!(
                "No code index at {}. Run ingest-code index <repository>",
                path.display()
            );
        }
        let conn = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
        conn.busy_timeout(std::time::Duration::from_secs(10))?;
        Ok(Self { conn })
    }
    /// Reads the stored [`IndexState`], or `None` when nothing has been
    /// committed yet.
    ///
    /// Fails with a rebuild hint when the stored JSON does not match the
    /// current record shape.
    pub fn state(&self) -> Result<Option<IndexState>> {
        let json: Option<String> = self
            .conn
            .query_row("SELECT json FROM state WHERE id=1", [], |r| r.get(0))
            .optional()?;
        json.map(|s| serde_json::from_str(&s).context("Invalid index metadata; rebuild index"))
            .transpose()
    }
    /// Reads every stored [`ParsedFile`], keyed and ordered by repository
    /// path so callers get a deterministic order.
    ///
    /// Fails on the first row whose JSON does not parse.
    pub fn files(&self) -> Result<BTreeMap<String, ParsedFile>> {
        let mut stmt = self
            .conn
            .prepare("SELECT path,json FROM files ORDER BY path")?;
        let rows = stmt.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)))?;
        rows.map(|r| {
            let (p, json) = r?;
            Ok((p, serde_json::from_str(&json)?))
        })
        .collect()
    }
    /// Reads the state and all files inside one read transaction, so both come
    /// from the same committed snapshot even if a writer commits in between.
    ///
    /// The transaction is rolled back because it never writes. Reading
    /// [`CodeStore::state`] and [`CodeStore::files`] separately could pair new
    /// metadata with old file rows.
    pub fn snapshot(&self) -> Result<(Option<IndexState>, BTreeMap<String, ParsedFile>)> {
        self.conn.execute_batch("BEGIN")?;
        let result = (|| Ok((self.state()?, self.files()?)))();
        self.conn.execute_batch("ROLLBACK")?;
        result
    }
    /// Replace affected files and metadata in the same transaction. Failed serialization or
    /// insertion rolls back and leaves the previous complete snapshot available.
    ///
    /// Joins the write transaction from [`CodeStore::begin_update`] when the
    /// caller opened one, and opens its own otherwise. `clear` deletes every
    /// file row first, for a full rebuild after the schema, parser, settings or
    /// root changed; `deleted` removes paths that no longer exist; `changed` is
    /// upserted by path. The state row is written last, so the stored
    /// [`IndexState`] always describes exactly the file rows committed with it.
    pub fn update(
        &mut self,
        state: &IndexState,
        changed: &[ParsedFile],
        deleted: &[String],
        clear: bool,
    ) -> Result<()> {
        if self.conn.is_autocommit() {
            self.begin_update()?;
        }
        let result = (|| -> Result<()> {
            if clear {
                self.conn.execute("DELETE FROM files", [])?;
            }
            for path in deleted {
                self.conn
                    .execute("DELETE FROM files WHERE path=?1", [path])?;
            }
            for file in changed {
                self.conn.execute("INSERT INTO files(path,content_hash,json) VALUES(?1,?2,?3)
                ON CONFLICT(path) DO UPDATE SET content_hash=excluded.content_hash,json=excluded.json",
                params![file.path, file.content_hash, serde_json::to_string(file)?])?;
            }
            self.conn.execute("INSERT INTO state(id,json) VALUES(1,?1) ON CONFLICT(id) DO UPDATE SET json=excluded.json", [serde_json::to_string(state)?])?;
            Ok(())
        })();
        match result {
            Ok(()) => {
                self.conn.execute_batch("COMMIT")?;
                Ok(())
            }
            Err(error) => {
                self.conn.execute_batch("ROLLBACK")?;
                Err(error)
            }
        }
    }
}
