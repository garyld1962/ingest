//! Golden C# Symbol ids, logical identities and Chunk ids.
//!
//! The ids were captured from the C# extractor at base commit `e914400`,
//! before any Milestone 2 edit under `src/`, so that adding the TypeScript
//! extractor cannot silently change the identity of existing C# records. The
//! plan (docs/plans/ingest-code-typescript-m2.md, Task 2) forbids later tasks
//! from changing the golden file or this test. Serves FR-9.
//!
//! Set `INGEST_CODE_WRITE_GOLDEN=1` to rewrite the golden file instead of
//! comparing against it.

use std::fs;
use std::path::Path;

use ingest::code::syntax::parse_csharp;
use serde_json::{json, Value};

/// Directory of the C# fixture files, relative to the crate root.
const FIXTURE_DIR: &str = "tests/fixtures/code/csharp";

/// Golden file path, relative to the crate root.
const GOLDEN_PATH: &str = "tests/fixtures/code/csharp-golden-ids.json";

/// Chunk limits each fixture is parsed with: the default limit, and a small
/// one that forces the oversized method to split.
const CHUNK_LIMITS: [usize; 2] = [8192, 256];

/// Parses every fixture at every chunk limit and returns the golden-file
/// object, with files in fixture-path order and records in source order.
fn build_records(root: &Path) -> Value {
    let mut paths: Vec<String> = fs::read_dir(root.join(FIXTURE_DIR))
        .unwrap()
        .map(|e| e.unwrap().file_name().into_string().unwrap())
        .filter(|name| name.ends_with(".cs"))
        .map(|name| format!("{FIXTURE_DIR}/{name}"))
        .collect();
    paths.sort();
    let mut files = vec![];
    for path in &paths {
        let source = fs::read_to_string(root.join(path)).unwrap();
        for max in CHUNK_LIMITS {
            let parsed = parse_csharp(path, &source, max).unwrap();
            let symbols: Vec<Value> = parsed
                .symbols
                .iter()
                .map(|s| {
                    json!({
                        "id": s.id,
                        "logical_id": s.logical_id,
                        "qualified_name": s.qualified_name,
                        "kind": s.kind,
                    })
                })
                .collect();
            let chunks: Vec<Value> = parsed
                .chunks
                .iter()
                .map(|c| json!({ "id": c.id, "strategy": c.strategy }))
                .collect();
            files.push(json!({
                "path": path,
                "max_chunk_bytes": max,
                "symbols": symbols,
                "chunks": chunks,
            }));
        }
    }
    json!({ "files": files })
}

/// Returns the first difference between the golden and actual records as
/// the file path, the chunk limit and the differing id, so a failure points
/// at one record instead of printing both documents.
fn first_difference(expected: &Value, actual: &Value) -> Option<String> {
    let empty = vec![];
    let want = expected["files"].as_array().unwrap_or(&empty);
    let got = actual["files"].as_array().unwrap_or(&empty);
    for i in 0..want.len().max(got.len()) {
        let (Some(w), Some(g)) = (want.get(i), got.get(i)) else {
            return Some(format!(
                "file count differs: golden {} actual {}",
                want.len(),
                got.len()
            ));
        };
        let at = format!("{} (max_chunk_bytes {})", g["path"], g["max_chunk_bytes"]);
        if w["path"] != g["path"] || w["max_chunk_bytes"] != g["max_chunk_bytes"] {
            return Some(format!("file {i}: golden {} actual {at}", w["path"]));
        }
        for list in ["symbols", "chunks"] {
            let ws = w[list].as_array().unwrap_or(&empty);
            let gs = g[list].as_array().unwrap_or(&empty);
            for j in 0..ws.len().max(gs.len()) {
                if ws.get(j) != gs.get(j) {
                    let id =
                        |v: Option<&Value>| v.map_or("<missing>".into(), |v| v["id"].to_string());
                    return Some(format!(
                        "{at} {list}[{j}]: golden id {} actual id {} (golden {} actual {})",
                        id(ws.get(j)),
                        id(gs.get(j)),
                        ws.get(j).map_or("<missing>".into(), Value::to_string),
                        gs.get(j).map_or("<missing>".into(), Value::to_string),
                    ));
                }
            }
        }
    }
    (expected != actual).then(|| "golden file differs outside the files list".into())
}

/// Checks that the C# extractor still produces the golden ids, or rewrites
/// the golden file when `INGEST_CODE_WRITE_GOLDEN` is `1`.
#[test]
fn csharp_ids_match_golden() {
    let root = Path::new(env!("CARGO_MANIFEST_DIR"));
    let actual = build_records(root);
    let golden = root.join(GOLDEN_PATH);
    if std::env::var("INGEST_CODE_WRITE_GOLDEN").as_deref() == Ok("1") {
        let text = serde_json::to_string_pretty(&actual).unwrap() + "\n";
        fs::write(&golden, text).unwrap();
        return;
    }
    let expected: Value = serde_json::from_str(&fs::read_to_string(&golden).unwrap()).unwrap();
    if let Some(diff) = first_difference(&expected, &actual) {
        panic!("C# ids differ from {GOLDEN_PATH}: {diff}");
    }
}
