use super::model::*;
use anyhow::{bail, Context, Result};
use rusqlite::{params, Connection, OpenFlags, OptionalExtension};
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

pub fn index_path(root: &Path) -> PathBuf {
    root.join(".ingest-code/index.sqlite")
}

pub struct CodeStore {
    conn: Connection,
}
impl CodeStore {
    /// Serialize index writers before reading the previous state. Readers can still
    /// retrieve the committed snapshot while a writer analyzes sources.
    pub fn begin_update(&self) -> Result<()> {
        self.conn.execute_batch("BEGIN IMMEDIATE")?;
        Ok(())
    }
    pub fn open(root: &Path) -> Result<Self> {
        std::fs::create_dir_all(root.join(".ingest-code"))?;
        let conn = Connection::open(index_path(root))?;
        conn.busy_timeout(std::time::Duration::from_secs(10))?;
        conn.execute_batch("PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY CHECK(id=1), json TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, content_hash TEXT NOT NULL, json TEXT NOT NULL);")?;
        Ok(Self { conn })
    }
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
    pub fn state(&self) -> Result<Option<IndexState>> {
        let json: Option<String> = self
            .conn
            .query_row("SELECT json FROM state WHERE id=1", [], |r| r.get(0))
            .optional()?;
        json.map(|s| serde_json::from_str(&s).context("Invalid index metadata; rebuild index"))
            .transpose()
    }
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
    pub fn snapshot(&self) -> Result<(Option<IndexState>, BTreeMap<String, ParsedFile>)> {
        self.conn.execute_batch("BEGIN")?;
        let result = (|| Ok((self.state()?, self.files()?)))();
        self.conn.execute_batch("ROLLBACK")?;
        result
    }
    /// Replace affected files and metadata in the same transaction. Failed serialization or
    /// insertion rolls back and leaves the previous complete snapshot available.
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
