use ingest::code::{
    index::{freshness, update_index},
    model::{IndexSettings, IndexState, Language, PARSER_VERSION, SCHEMA_VERSION},
    store::CodeStore,
};
use std::fs;
use tempfile::tempdir;

#[tokio::test]
async fn incremental_updates_deletions_and_renames() {
    let root = tempdir().unwrap();
    let a = root.path().join("A.cs");
    fs::write(&a, "partial class C { void A() {} }").unwrap();
    fs::write(root.path().join("B.cs"), "partial class C { void B() {} }").unwrap();
    let settings = IndexSettings::default();
    let (state, first) = update_index(root.path(), settings.clone(), false)
        .await
        .unwrap();
    assert_eq!(first.parsed, 2);
    assert!(!freshness(root.path(), &state).stale);
    let (_, second) = update_index(root.path(), settings.clone(), false)
        .await
        .unwrap();
    assert_eq!((second.parsed, second.reused), (0, 2));
    let mtime = fs::metadata(&a).unwrap().modified().unwrap();
    fs::write(&a, "partial class C { void Changed() {} }").unwrap();
    fs::File::options()
        .write(true)
        .open(&a)
        .unwrap()
        .set_times(fs::FileTimes::new().set_modified(mtime))
        .unwrap();
    fs::remove_file(root.path().join("B.cs")).unwrap();
    assert!(freshness(root.path(), &state).stale);
    let (_, third) = update_index(root.path(), settings.clone(), false)
        .await
        .unwrap();
    assert_eq!((third.parsed, third.deleted), (1, 1));
    fs::rename(&a, root.path().join("Renamed.cs")).unwrap();
    let (_, fourth) = update_index(root.path(), settings, false).await.unwrap();
    assert_eq!((fourth.parsed, fourth.deleted), (1, 1));
    let files = CodeStore::read(root.path()).unwrap().files().unwrap();
    assert_eq!(files.len(), 1);
    assert!(files["Renamed.cs"]
        .symbols
        .iter()
        .any(|s| s.name == "Changed"));
    assert!(root.path().join(".ingest-code/index.sqlite").is_file());
}

#[tokio::test]
async fn excludes_generated_respects_ignore_and_tracks_projects() {
    let root = tempdir().unwrap();
    fs::create_dir(root.path().join(".git")).unwrap();
    fs::write(root.path().join(".gitignore"), "Ignored.cs\nobj/\n").unwrap();
    fs::write(root.path().join("Ignored.cs"), "class Ignored {}").unwrap();
    fs::write(root.path().join("Main.cs"), "class Main {}").unwrap();
    fs::write(root.path().join("Main.g.cs"), "class Generated {}").unwrap();
    fs::create_dir(root.path().join("obj")).unwrap();
    fs::write(root.path().join("obj/project.assets.json"), "{}").unwrap();
    fs::write(root.path().join("Main.csproj"), "<Project />").unwrap();
    let (state, stats) = update_index(root.path(), IndexSettings::default(), false)
        .await
        .unwrap();
    assert_eq!(stats.parsed, 1);
    assert!(state.input_hashes.contains_key("obj/project.assets.json"));
    fs::write(
        root.path().join("Main.csproj"),
        "<Project><PropertyGroup /></Project>",
    )
    .unwrap();
    assert!(freshness(root.path(), &state)
        .changed_inputs
        .contains(&"Main.csproj".into()));
    let settings = IndexSettings {
        include_generated: true,
        ..Default::default()
    };
    let (_, stats) = update_index(root.path(), settings, false).await.unwrap();
    assert_eq!(stats.parsed, 2);
}

#[tokio::test]
async fn settings_and_parser_versions_invalidate_syntax_cache() {
    let root = tempdir().unwrap();
    fs::write(root.path().join("A.cs"), "class C { void M() {} }").unwrap();
    let (mut state, _) = update_index(root.path(), IndexSettings::default(), false)
        .await
        .unwrap();
    state.parser_version = "old-parser".into();
    let mut store = CodeStore::open(root.path()).unwrap();
    store.update(&state, &[], &[], false).unwrap();
    assert!(freshness(root.path(), &state).stale);
    let (_, stats) = update_index(root.path(), IndexSettings::default(), false)
        .await
        .unwrap();
    assert!(stats.invalidated);
    assert_eq!(stats.parsed, 1);
    let mut old_schema = store.state().unwrap().unwrap();
    old_schema.schema_version = 99;
    store.update(&old_schema, &[], &[], false).unwrap();
    assert!(freshness(root.path(), &old_schema).stale);
    let (_, stats) = update_index(root.path(), IndexSettings::default(), false)
        .await
        .unwrap();
    assert!(stats.invalidated);
    assert_eq!(stats.parsed, 1);
    let (_, stats) = update_index(
        root.path(),
        IndexSettings {
            max_chunk_bytes: 16,
            ..Default::default()
        },
        false,
    )
    .await
    .unwrap();
    assert!(stats.invalidated);
    let file = &CodeStore::read(root.path()).unwrap().files().unwrap()["A.cs"];
    assert!(file.chunks.iter().all(|c| c.text.len() <= 16));
}

#[tokio::test]
async fn failed_update_preserves_previous_snapshot_and_source_bytes() {
    let root = tempdir().unwrap();
    let source = "class C { string Name => \"a_b *literal* #tag\"; }\r\n";
    fs::write(root.path().join("A.cs"), source).unwrap();
    let (state, _) = update_index(root.path(), IndexSettings::default(), false)
        .await
        .unwrap();
    let db = ingest::code::store::index_path(root.path());
    let conn = rusqlite::Connection::open(db).unwrap();
    conn.execute_batch("CREATE TRIGGER reject_file BEFORE INSERT ON files BEGIN SELECT RAISE(ABORT, 'test failure'); END;").unwrap();
    fs::write(root.path().join("A.cs"), "class Changed {}").unwrap();
    assert!(update_index(root.path(), IndexSettings::default(), false)
        .await
        .is_err());
    let store = CodeStore::read(root.path()).unwrap();
    assert_eq!(
        store.state().unwrap().unwrap().content_hash,
        state.content_hash
    );
    assert_eq!(store.files().unwrap()["A.cs"].source, source);
    assert_eq!(
        fs::read_to_string(root.path().join("A.cs")).unwrap(),
        "class Changed {}"
    );
}

#[tokio::test]
async fn hidden_build_configuration_changes_are_tracked() {
    let root = tempdir().unwrap();
    fs::write(root.path().join("A.cs"), "class C {}").unwrap();
    fs::write(root.path().join(".editorconfig"), "root = true\n").unwrap();
    let (state, _) = update_index(root.path(), IndexSettings::default(), false)
        .await
        .unwrap();
    assert!(state.input_hashes.contains_key(".editorconfig"));
    fs::write(root.path().join(".editorconfig"), "root = false\n").unwrap();
    assert!(freshness(root.path(), &state).stale);
}

#[tokio::test]
async fn rebuild_recovers_corrupted_metadata() {
    let root = tempdir().unwrap();
    fs::write(root.path().join("A.cs"), "class C {}").unwrap();
    update_index(root.path(), IndexSettings::default(), false)
        .await
        .unwrap();
    let conn = rusqlite::Connection::open(ingest::code::store::index_path(root.path())).unwrap();
    conn.execute("UPDATE state SET json='broken'", []).unwrap();
    let (_, stats) = update_index(root.path(), IndexSettings::default(), true)
        .await
        .unwrap();
    assert_eq!(stats.parsed, 1);
}

#[test]
fn concurrent_writers_leave_files_consistent_with_settings() {
    let root = tempdir().unwrap();
    fs::write(
        root.path().join("A.cs"),
        format!(
            "class C {{ void M() {{ {} }} }}",
            "System.Console.WriteLine(1);".repeat(300)
        ),
    )
    .unwrap();
    let barrier = std::sync::Arc::new(std::sync::Barrier::new(2));
    let writers: Vec<_> = [32, 128]
        .into_iter()
        .map(|max_chunk_bytes| {
            let path = root.path().to_path_buf();
            let barrier = barrier.clone();
            std::thread::spawn(move || {
                barrier.wait();
                tokio::runtime::Runtime::new()
                    .unwrap()
                    .block_on(update_index(
                        &path,
                        IndexSettings {
                            max_chunk_bytes,
                            ..Default::default()
                        },
                        false,
                    ))
                    .unwrap();
            })
        })
        .collect();
    for writer in writers {
        writer.join().unwrap();
    }
    let snapshot = ingest::code::query::Snapshot::load(root.path()).unwrap();
    assert!(snapshot.files["A.cs"]
        .chunks
        .iter()
        .all(|c| c.text.len() <= snapshot.state.settings.max_chunk_bytes));
    assert!(!snapshot.freshness.stale);
}

/// Indexes `root` with default or generated-inclusive settings and returns
/// the stored file paths.
async fn indexed_paths(root: &std::path::Path, include_generated: bool) -> Vec<String> {
    let settings = IndexSettings {
        include_generated,
        ..Default::default()
    };
    update_index(root, settings, false).await.unwrap();
    CodeStore::read(root)
        .unwrap()
        .files()
        .unwrap()
        .into_keys()
        .collect()
}

/// Checks that `.cs` files index as `csharp` and `.ts`, `.tsx`, `.mts` and
/// `.cts` files as `typescript`, that a `.js` file is neither indexed nor
/// tracked as an input, and that no stored record names the `tsx` grammar.
#[tokio::test]
async fn languages_are_assigned_by_extension() {
    let root = tempdir().unwrap();
    fs::write(root.path().join("A.cs"), "class A {}").unwrap();
    for name in ["b.ts", "c.tsx", "d.mts", "e.cts", "f.js"] {
        fs::write(root.path().join(name), "export function f() {}\n").unwrap();
    }
    let (state, _) = update_index(root.path(), IndexSettings::default(), false)
        .await
        .unwrap();
    let files = CodeStore::read(root.path()).unwrap().files().unwrap();
    assert!(!files.contains_key("f.js"));
    assert!(!state.input_hashes.contains_key("f.js"));
    let expected = [
        ("A.cs", "csharp"),
        ("b.ts", "typescript"),
        ("c.tsx", "typescript"),
        ("d.mts", "typescript"),
        ("e.cts", "typescript"),
    ];
    assert_eq!(files.len(), expected.len());
    for (path, language) in expected {
        let symbols = &files[path].symbols;
        assert!(!symbols.is_empty(), "{path} has no Symbols");
        assert!(symbols.iter().all(|s| s.language == language), "{path}");
    }
    assert!(!serde_json::to_string(&state).unwrap().contains("\"tsx\""));
    for file in files.values() {
        assert!(!serde_json::to_string(file).unwrap().contains("\"tsx\""));
    }
}

/// Checks that a C# file and a TSX file are stored in the one `index.sqlite`,
/// in the same `files` table.
#[tokio::test]
async fn mixed_repository_shares_one_code_index() {
    let root = tempdir().unwrap();
    fs::write(root.path().join("A.cs"), "class A {}").unwrap();
    fs::write(
        root.path().join("view.tsx"),
        "export const V = () => <div />;\n",
    )
    .unwrap();
    update_index(root.path(), IndexSettings::default(), false)
        .await
        .unwrap();
    let entries: Vec<_> = fs::read_dir(root.path().join(".ingest-code"))
        .unwrap()
        .map(|e| e.unwrap().file_name().to_string_lossy().into_owned())
        .filter(|n| n.ends_with(".sqlite"))
        .collect();
    assert_eq!(entries, ["index.sqlite"]);
    let conn = rusqlite::Connection::open(ingest::code::store::index_path(root.path())).unwrap();
    let paths: Vec<String> = conn
        .prepare("SELECT path FROM files ORDER BY path")
        .unwrap()
        .query_map([], |r| r.get(0))
        .unwrap()
        .map(Result::unwrap)
        .collect();
    assert_eq!(paths, ["A.cs", "view.tsx"]);
    let languages: Vec<_> = paths
        .iter()
        .map(|p| Language::from_path(p).unwrap())
        .collect();
    assert_eq!(languages, [Language::Csharp, Language::Typescript]);
}

/// Checks that renaming `a.ts` to `a.tsx` deletes the old row and parses the
/// new path instead of reusing the stored file.
#[tokio::test]
async fn renaming_ts_to_tsx_reparses() {
    let root = tempdir().unwrap();
    let source = "export function a() { return 1; }\n";
    fs::write(root.path().join("a.ts"), source).unwrap();
    update_index(root.path(), IndexSettings::default(), false)
        .await
        .unwrap();
    fs::rename(root.path().join("a.ts"), root.path().join("a.tsx")).unwrap();
    let (_, stats) = update_index(root.path(), IndexSettings::default(), false)
        .await
        .unwrap();
    assert_eq!((stats.deleted, stats.parsed, stats.reused), (1, 1, 0));
}

/// Checks that TypeScript under `node_modules`, `dist`, `build` and `coverage`
/// and `*.d.ts` files are skipped by default and indexed with
/// `include_generated`, while files in hidden directories and `.js` files are
/// absent in both modes.
#[tokio::test]
async fn generated_and_vendor_typescript_is_skipped_by_default() {
    let root = tempdir().unwrap();
    let skipped = [
        "node_modules/m/index.ts",
        "dist/out.ts",
        "build/out.ts",
        "coverage/report.ts",
        "apps/web/dist/nested/out.tsx",
        "types.d.ts",
    ];
    let hidden = [".next/page.ts", ".turbo/cache.ts", "lib.min.js"];
    for path in skipped.iter().chain(&hidden).chain(&["main.ts"]) {
        let file = root.path().join(path);
        fs::create_dir_all(file.parent().unwrap()).unwrap();
        fs::write(file, "export const x = 1;\n").unwrap();
    }
    let default = indexed_paths(root.path(), false).await;
    assert_eq!(default, ["main.ts"]);
    let included = indexed_paths(root.path(), true).await;
    for path in skipped.iter().chain(&["main.ts"]) {
        assert!(included.contains(&path.to_string()), "{path}");
    }
    for path in hidden {
        assert!(!included.contains(&path.to_string()), "{path}");
    }
}

/// C# source and project inputs under `dist`, `build` and `coverage` stay in
/// the Snapshot by default, and only the TypeScript files there are left out.
/// See docs/decisions/ingest-code-typescript-m2/0003-scanner-directory-rules.md.
#[tokio::test]
async fn csharp_under_typescript_output_directories_stays_tracked() {
    let root = tempdir().unwrap();
    let write = |path: &str, text: &str| {
        let file = root.path().join(path);
        fs::create_dir_all(file.parent().unwrap()).unwrap();
        fs::write(file, text).unwrap();
    };
    write("build/Build.cs", "class Build {}");
    write("build/_build.csproj", "<Project />");
    write("build/Common.props", "<Project />");
    write("build/Common.targets", "<Project />");
    write("dist/Tool.cs", "class Tool {}");
    write("coverage/Report.cs", "class Report {}");
    write("build/out.ts", "export const x = 1;\n");
    write("build/package.json", "{}");
    write("dist/tsconfig.json", "{}");
    let (state, _) = update_index(root.path(), IndexSettings::default(), false)
        .await
        .unwrap();
    let files = CodeStore::read(root.path()).unwrap().files().unwrap();
    let indexed: Vec<_> = files.keys().map(String::as_str).collect();
    assert_eq!(
        indexed,
        ["build/Build.cs", "coverage/Report.cs", "dist/Tool.cs"]
    );
    for path in [
        "build/_build.csproj",
        "build/Common.props",
        "build/Common.targets",
    ] {
        assert!(state.input_hashes.contains_key(path), "{path}");
    }
    for path in ["build/out.ts", "build/package.json", "dist/tsconfig.json"] {
        assert!(!state.input_hashes.contains_key(path), "{path}");
    }
    write("build/Common.props", "<Project><PropertyGroup /></Project>");
    assert!(freshness(root.path(), &state).stale);
}

/// Checks that a Source File under a directory named `packages` is indexed
/// with the default settings.
#[tokio::test]
async fn packages_directory_is_indexed_by_default() {
    let root = tempdir().unwrap();
    fs::create_dir_all(root.path().join("packages/app/src")).unwrap();
    fs::write(
        root.path().join("packages/app/src/a.ts"),
        "export const a = 1;\n",
    )
    .unwrap();
    assert_eq!(
        indexed_paths(root.path(), false).await,
        ["packages/app/src/a.ts"]
    );
}

/// Checks that `tsconfig.json`, `tsconfig.build.json`, `package.json`,
/// `pnpm-lock.yaml` and `package-lock.json` are tracked inputs, and that a
/// change to any one of them marks the Snapshot stale and names that input.
#[tokio::test]
async fn typescript_inputs_mark_snapshot_stale() {
    let root = tempdir().unwrap();
    fs::write(root.path().join("a.ts"), "export const a = 1;\n").unwrap();
    let inputs = [
        "tsconfig.json",
        "tsconfig.build.json",
        "package.json",
        "pnpm-lock.yaml",
        "package-lock.json",
    ];
    for input in inputs {
        fs::write(root.path().join(input), "{}").unwrap();
    }
    for input in inputs {
        let (state, _) = update_index(root.path(), IndexSettings::default(), false)
            .await
            .unwrap();
        assert!(state.input_hashes.contains_key(input), "{input}");
        assert!(!freshness(root.path(), &state).stale);
        fs::write(root.path().join(input), "{\"changed\": true}").unwrap();
        let fresh = freshness(root.path(), &state);
        assert!(fresh.stale, "{input}");
        assert_eq!(fresh.changed_inputs, [input.to_string()]);
    }
}

/// Checks that reindexing an edited TypeScript file leaves one `files` row for
/// its path, holding the new content hash.
#[tokio::test]
async fn changed_file_replaces_its_row() {
    let root = tempdir().unwrap();
    let path = root.path().join("a.ts");
    fs::write(&path, "export const a = 1;\n").unwrap();
    update_index(root.path(), IndexSettings::default(), false)
        .await
        .unwrap();
    fs::write(&path, "export const a = 2;\n").unwrap();
    let (state, _) = update_index(root.path(), IndexSettings::default(), false)
        .await
        .unwrap();
    let conn = rusqlite::Connection::open(ingest::code::store::index_path(root.path())).unwrap();
    let rows: Vec<String> = conn
        .prepare("SELECT content_hash FROM files WHERE path='a.ts'")
        .unwrap()
        .query_map([], |r| r.get(0))
        .unwrap()
        .map(Result::unwrap)
        .collect();
    assert_eq!(rows, [state.input_hashes["a.ts"].clone()]);
}

/// Checks that a stored index stamped with schema version 1, or with the
/// parser version from before TypeScript, reads as stale and is fully rebuilt
/// by the next update.
#[tokio::test]
async fn old_schema_or_parser_version_invalidates() {
    let root = tempdir().unwrap();
    fs::write(root.path().join("A.cs"), "class C {}").unwrap();
    fs::write(root.path().join("b.ts"), "export const b = 1;\n").unwrap();
    let old_parser = "ingest-code-csharp-v1/tree-sitter-0.25.10/c-sharp-0.23.5";
    assert_ne!(PARSER_VERSION, old_parser);
    let make_stale: [fn(&mut IndexState); 2] = [
        |s| s.schema_version = 1,
        |s| s.parser_version = "ingest-code-csharp-v1/tree-sitter-0.25.10/c-sharp-0.23.5".into(),
    ];
    for stale in make_stale {
        let (mut state, _) = update_index(root.path(), IndexSettings::default(), false)
            .await
            .unwrap();
        stale(&mut state);
        CodeStore::open(root.path())
            .unwrap()
            .update(&state, &[], &[], false)
            .unwrap();
        assert!(freshness(root.path(), &state).stale);
        let (rebuilt, stats) = update_index(root.path(), IndexSettings::default(), false)
            .await
            .unwrap();
        assert!(stats.invalidated);
        assert_eq!((stats.parsed, stats.reused), (2, 0));
        assert_eq!(rebuilt.schema_version, SCHEMA_VERSION);
        assert_eq!(rebuilt.parser_version, PARSER_VERSION);
    }
}

/// Checks that an empty repository, a C#-only one and a TypeScript-only one
/// each index and load as a fresh Snapshot.
#[tokio::test]
async fn empty_and_single_language_repositories_index() {
    for files in [
        &[][..],
        &[("A.cs", "class A {}")][..],
        &[("a.ts", "export const a = 1;\n")][..],
    ] {
        let root = tempdir().unwrap();
        for (path, source) in files {
            fs::write(root.path().join(path), source).unwrap();
        }
        update_index(root.path(), IndexSettings::default(), false)
            .await
            .unwrap();
        let snapshot = ingest::code::query::Snapshot::load(root.path()).unwrap();
        assert_eq!(snapshot.files.len(), files.len());
        assert!(!snapshot.freshness.stale);
    }
}

const PYTHON_CONFIGS: [&str; 4] = [
    "pyproject.toml",
    "setup.cfg",
    "setup.py",
    "pyrightconfig.json",
];

fn mixed_python_root() -> tempfile::TempDir {
    let root = tempdir().unwrap();
    for (name, source) in [
        ("A.cs", "class A {}"),
        ("b.ts", "export function b() {}"),
        ("c.py", "def c(): pass\n"),
        ("d.pyi", "def d() -> int: ...\n"),
    ] {
        fs::write(root.path().join(name), source).unwrap();
    }
    root
}

fn check_counts(
    stats: &ingest::code::model::UpdateStats,
    parsed: usize,
    reused: usize,
    deleted: usize,
    invalidated: bool,
) {
    assert_eq!(stats.parsed, parsed);
    assert_eq!(stats.reused, reused);
    assert_eq!(stats.deleted, deleted);
    assert_eq!(stats.invalidated, invalidated);
}

#[tokio::test]
async fn test_tc_11_mixed_index_replaces_renamed_and_deleted_python_rows() {
    let dir = mixed_python_root();
    let root = dir.path();
    let (_, first) = update_index(root, IndexSettings::default(), false)
        .await
        .unwrap();
    check_counts(&first, 4, 0, 0, true);
    let files = CodeStore::read(root).unwrap().files().unwrap();
    assert!(files
        .keys()
        .map(String::as_str)
        .eq(["A.cs", "b.ts", "c.py", "d.pyi"]));
    for (path, symbol) in [("c.py", "c"), ("d.pyi", "d")] {
        assert!(files[path]
            .symbols
            .iter()
            .any(|s| s.name == symbol && s.language == "python"));
    }
    fs::rename(root.join("c.py"), root.join("new.py")).unwrap();
    fs::remove_file(root.join("d.pyi")).unwrap();
    let (_, next) = update_index(root, IndexSettings::default(), false)
        .await
        .unwrap();
    check_counts(&next, 1, 2, 2, false);
    let after = CodeStore::read(root).unwrap().files().unwrap();
    assert!(after
        .keys()
        .map(String::as_str)
        .eq(["A.cs", "b.ts", "new.py"]));
}

#[test]
fn test_tc_12_python_scan_filters_by_parent_and_exact_basename() {
    use std::collections::BTreeSet;
    let dir = tempdir().unwrap();
    let root = dir.path();
    fs::write(root.join(".ignore"), "ignored/\n").unwrap();
    let sources = [
        "__init__.py",
        "api.pyi",
        "Setup.py",
        "build/A.cs",
        "venv/b.ts",
        "coverage/c.py",
        "venv.py",
        "Mixed.Cs",
        "src/building/test.py",
    ];
    let configs = [
        "setup.py",
        "nested/setup.py",
        "coverage/setup.cfg",
        "pyrightconfig.json",
        "pyproject.toml",
    ];
    let generated = [
        "__pycache__",
        "venv",
        "site-packages",
        "a.egg-info",
        "build",
        "dist",
        "bin",
        "obj",
        "vendor",
        "node_modules",
        "Generated",
        "generated",
    ];
    let hidden = [
        ".venv",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        "ignored",
    ];
    let excluded = [
        "x.pyc",
        "x.pyo",
        "x.pyd",
        "x.ipynb",
        "x.pyw",
        "x.PY",
        "x.PYI",
        "x.TS",
        "SETUP.CFG",
        "coverage/x.ts",
        ".private.py",
    ];
    for path in sources.into_iter().chain(excluded) {
        let file = root.join(path);
        fs::create_dir_all(file.parent().unwrap()).unwrap();
        fs::write(file, "").unwrap();
    }
    for path in configs {
        let file = root.join(path);
        fs::create_dir_all(file.parent().unwrap()).unwrap();
        fs::write(file, [0xff]).unwrap();
    }
    for parent in generated.into_iter().chain(hidden) {
        let folder = root.join(parent).join("nested");
        fs::create_dir_all(&folder).unwrap();
        fs::write(folder.join("a.py"), "").unwrap();
        fs::write(folder.join("setup.py"), [0xff]).unwrap();
    }
    #[cfg(unix)]
    std::os::unix::fs::symlink(root.join("api.pyi"), root.join("link.py")).unwrap();
    for include_generated in [false, true] {
        let settings = IndexSettings {
            include_generated,
            ..Default::default()
        };
        let scan = ingest::code::scan::scan(root, &settings).unwrap();
        let mut expected = BTreeSet::from(sources.map(String::from));
        let mut inputs = BTreeSet::from(configs.map(String::from));
        inputs.insert(".ignore".into());
        if include_generated {
            expected.extend([".private.py", "coverage/x.ts"].map(String::from));
            for parent in generated {
                expected.insert(format!("{parent}/nested/a.py"));
                inputs.insert(format!("{parent}/nested/setup.py"));
            }
        }
        inputs.extend(expected.iter().cloned());
        assert_eq!(scan.sources.into_keys().collect::<BTreeSet<_>>(), expected);
        assert_eq!(scan.inputs.into_keys().collect::<BTreeSet<_>>(), inputs);
    }
}

#[tokio::test]
async fn test_tc_12_config_only_tree_has_no_language() {
    let dir = tempdir().unwrap();
    for path in PYTHON_CONFIGS {
        assert_eq!(Language::from_path(path), None);
        fs::write(dir.path().join(path), [0xff]).unwrap();
    }
    let (state, stats) = update_index(dir.path(), IndexSettings::default(), false)
        .await
        .unwrap();
    assert_eq!(stats.parsed, 0);
    assert_eq!(state.input_hashes.len(), 4);
    assert!(state.semantic_analyses.is_empty());
}

fn set_state_field(root: &std::path::Path, field: &str, value: &str) {
    let db = rusqlite::Connection::open(ingest::code::store::index_path(root)).unwrap();
    assert_eq!(
        db.execute(
            "UPDATE state SET json=json_set(json, ?1, ?2) WHERE id=1",
            [field, value]
        )
        .unwrap(),
        1
    );
}

#[tokio::test]
async fn test_tc_13_config_edits_reuse_all_mixed_source_rows() {
    for config in PYTHON_CONFIGS {
        let dir = mixed_python_root();
        let root = dir.path();
        fs::write(root.join(config), [0xff]).unwrap();
        let (before, _) = update_index(root, IndexSettings::default(), false)
            .await
            .unwrap();
        fs::write(root.join(config), [0xfe]).unwrap();
        assert_eq!(freshness(root, &before).changed_inputs, [config]);
        let (after, stats) = update_index(root, IndexSettings::default(), false)
            .await
            .unwrap();
        check_counts(&stats, 0, 4, 0, false);
        assert_ne!(after.content_hash, before.content_hash);
    }
}

#[tokio::test]
async fn test_tc_13_config_bytes_refresh_complete_analysis_without_reparsing() {
    for config in PYTHON_CONFIGS {
        let dir = tempdir().unwrap();
        let root = dir.path();
        fs::write(root.join("A.cs"), "class A {}").unwrap();
        fs::write(root.join(config), [0xff]).unwrap();
        let settings = IndexSettings {
            semantic: true,
            ..Default::default()
        };
        update_index(root, settings.clone(), false).await.unwrap();
        // Unavailable analyses retry even without edits, which would mask a missed config change.
        set_state_field(root, "$.semantic_analyses.csharp.status", "complete");
        let (before, unchanged) = update_index(root, settings.clone(), false).await.unwrap();
        assert!(!unchanged.semantic_refreshed);
        assert_eq!(
            before.semantic_analyses[&Language::Csharp].status,
            "complete"
        );
        fs::write(root.join(config), [0xfe]).unwrap();
        let change = freshness(root, &before);
        assert!(change.stale, "{config}");
        assert_eq!(change.changed_inputs, [config]);
        let (after, stats) = update_index(root, settings, false).await.unwrap();
        check_counts(&stats, 0, 1, 0, false);
        assert!(stats.semantic_refreshed);
        assert_eq!(
            after.semantic_analyses[&Language::Csharp].status,
            "unavailable"
        );
        assert!(!freshness(root, &after).stale);
    }
}

#[tokio::test]
async fn test_tc_14_pre_python_stamp_invalidates_once() {
    let dir = mixed_python_root();
    let root = dir.path();
    let old = "ingest-code-csharp-v1+ingest-code-typescript-v1/tree-sitter-0.25.10/c-sharp-0.23.5/typescript-0.23.2";
    update_index(root, IndexSettings::default(), false)
        .await
        .unwrap();
    set_state_field(root, "$.parser_version", old);
    let previous = CodeStore::read(root).unwrap().state().unwrap().unwrap();
    assert_eq!(previous.schema_version, 2);
    assert!(freshness(root, &previous).stale);
    let (current, rebuilt) = update_index(root, IndexSettings::default(), false)
        .await
        .unwrap();
    check_counts(&rebuilt, 4, 0, 0, true);
    assert_eq!(
        current.parser_version,
        format!("{old}+ingest-code-python-v1/python-0.25.0+ingest-code-rust-v1/rust-0.24.2")
    );
    assert!(!freshness(root, &current).stale);
    let (_, next) = update_index(root, IndexSettings::default(), false)
        .await
        .unwrap();
    check_counts(&next, 0, 4, 0, false);
}

#[tokio::test]
async fn test_tc_36_pre_rust_stamp_invalidates_once() {
    let dir = mixed_python_root();
    let root = dir.path();
    let old = "ingest-code-csharp-v1+ingest-code-typescript-v1/tree-sitter-0.25.10/c-sharp-0.23.5/typescript-0.23.2+ingest-code-python-v1/python-0.25.0";
    update_index(root, IndexSettings::default(), false)
        .await
        .unwrap();
    set_state_field(root, "$.parser_version", old);
    let previous = CodeStore::read(root).unwrap().state().unwrap().unwrap();
    assert_eq!(previous.schema_version, 2);
    assert!(freshness(root, &previous).stale);
    let (current, rebuilt) = update_index(root, IndexSettings::default(), false)
        .await
        .unwrap();
    check_counts(&rebuilt, 4, 0, 0, true);
    assert_eq!(
        current.parser_version,
        format!("{old}+ingest-code-rust-v1/rust-0.24.2")
    );
    assert!(!freshness(root, &current).stale);
    let (unchanged, next) = update_index(root, IndexSettings::default(), false)
        .await
        .unwrap();
    assert!(!freshness(root, &unchanged).stale);
    check_counts(&next, 0, 4, 0, false);
}

#[tokio::test]
async fn test_tc_15_invalid_python_preserves_persisted_snapshot() {
    let dir = mixed_python_root();
    let root = dir.path();
    update_index(root, IndexSettings::default(), false)
        .await
        .unwrap();
    let snapshot =
        || serde_json::to_value(CodeStore::read(root).unwrap().snapshot().unwrap()).unwrap();
    let before = snapshot();
    fs::write(root.join("c.py"), [0xff]).unwrap();
    let error = update_index(root, IndexSettings::default(), false)
        .await
        .unwrap_err()
        .to_string();
    assert!(
        error.contains("Python") && error.contains("UTF-8") && error.contains("c.py"),
        "{error}"
    );
    assert_eq!(snapshot(), before);
}

const RUST_CONFIGS: [&str; 4] = [
    "Cargo.toml",
    "Cargo.lock",
    "rust-toolchain.toml",
    "rust-toolchain",
];

fn raw_digest(bytes: &[u8]) -> String {
    use sha2::{Digest, Sha256};
    format!("{:x}", Sha256::digest(bytes))
}

#[tokio::test]
async fn test_tc_37_mixed_crate_preserves_source_and_replaces_rows() {
    use ingest::code::model::SourceRange;
    let dir = mixed_python_root();
    let root = dir.path();
    fs::create_dir_all(root.join("src/code")).unwrap();
    let sources = [
        ("src/lib.rs", "pub mod code;\r\n"),
        ("src/code/mod.rs", "pub mod model;\r\n"),
        ("src/code/model.rs", "\u{feff}#[derive(Clone)]\r\npub struct Café;\r\nimpl Café { fn run(&self) { use std::fmt::Debug; self.clone(); } }\r\n"),
    ];
    for (path, source) in sources {
        fs::write(root.join(path), source).unwrap();
    }
    for config in RUST_CONFIGS {
        fs::write(root.join(config), [0xff, 0]).unwrap();
    }
    let settings = IndexSettings {
        max_chunk_bytes: 16,
        ..Default::default()
    };
    let (_, first) = update_index(root, settings.clone(), false).await.unwrap();
    check_counts(&first, 7, 0, 0, true);
    let (state, files) = CodeStore::read(root).unwrap().snapshot().unwrap();
    let state = state.unwrap();
    assert_eq!(state.semantic_analyses.len(), 4);
    for config in RUST_CONFIGS {
        assert_eq!(state.input_hashes[config], raw_digest(&[0xff, 0]));
    }
    for (path, source) in sources {
        let file = &files[path];
        assert_eq!(file.source.as_bytes(), source.as_bytes());
        assert_eq!(file.content_hash, raw_digest(source.as_bytes()));
        assert_eq!(state.input_hashes[path], file.content_hash);
        assert!(file.diagnostics.is_empty());
        assert!(!file.chunks.is_empty());
        for chunk in file.chunks.iter().chain(&file.imports) {
            let r = &chunk.range;
            assert_eq!(*r, SourceRange::new(source, r.start_byte, r.end_byte));
            assert_eq!(chunk.text, source[r.start_byte..r.end_byte]);
        }
    }
    let model = &files["src/code/model.rs"];
    let slice = |r: &SourceRange| &model.source[r.start_byte..r.end_byte];
    assert_eq!(model.symbols[0].language, "rust");
    assert_eq!(
        slice(&model.symbols[0].source_range),
        "#[derive(Clone)]\r\npub struct Café;"
    );
    assert_eq!(model.imports.len(), 1);
    assert_eq!(model.imports[0].text, "use std::fmt::Debug;");
    assert!(model.imports[0].symbol_id.is_none());
    assert!(model
        .relationships
        .iter()
        .any(|e| e.kind == "call" && slice(&e.range) == "self.clone()"));
    let (_, reused) = update_index(root, settings.clone(), false).await.unwrap();
    check_counts(&reused, 0, 7, 0, false);
    fs::rename(
        root.join("src/code/model.rs"),
        root.join("src/code/types.rs"),
    )
    .unwrap();
    fs::remove_file(root.join("src/code/mod.rs")).unwrap();
    let (_, changed) = update_index(root, settings, false).await.unwrap();
    check_counts(&changed, 1, 5, 2, false);
    let after = CodeStore::read(root).unwrap().files().unwrap();
    assert!(after.keys().map(String::as_str).eq([
        "A.cs",
        "b.ts",
        "c.py",
        "d.pyi",
        "src/code/types.rs",
        "src/lib.rs"
    ]));
    assert_eq!(after["src/code/types.rs"].source, model.source);
}

#[test]
fn test_tc_38_rust_scan_tracks_exact_raw_inputs_in_both_modes() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let sources = [
        "src/lib.rs",
        "target/A.cs",
        "target/b.ts",
        "target/c.py",
        "Target/e.rs",
        "retarget/f.rs",
        "build/g.rs",
    ];
    let generated = [
        "target/d.rs",
        "nested/target/src/d.rs",
        ".private.rs",
        "vendor/d.rs",
    ];
    let excluded = [
        "a.RS",
        "a.rlib",
        "a.rmeta",
        "a.rs.in",
        ".hidden/a.rs",
        "ignored/a.rs",
    ];
    let configs = [
        "nested/Cargo.toml",
        "nested/Cargo.lock",
        "nested/rust-toolchain.toml",
        "nested/rust-toolchain",
        "Target/Cargo.toml",
        "setup.py",
    ];
    let generated_configs = [
        "nested/target/x/Cargo.toml",
        "target/Cargo.lock",
        "vendor/rust-toolchain",
    ];
    let ignored_configs = [
        ".hidden/Cargo.toml",
        "ignored/Cargo.lock",
        "cargo.toml",
        "Rust-toolchain",
        "Cargo.lock.bak",
    ];
    let write = |path: &str, bytes: &[u8]| {
        let file = root.join(path);
        fs::create_dir_all(file.parent().unwrap()).unwrap();
        fs::write(file, bytes).unwrap();
    };
    write(".ignore", b"ignored/\n");
    for path in sources.into_iter().chain(generated).chain(excluded) {
        write(path, path.as_bytes());
    }
    for path in configs
        .into_iter()
        .chain(generated_configs)
        .chain(ignored_configs)
    {
        write(path, &[0xff]);
    }
    #[cfg(unix)]
    std::os::unix::fs::symlink(root.join("src/lib.rs"), root.join("link.rs")).unwrap();
    for include_generated in [false, true] {
        let settings = IndexSettings {
            include_generated,
            ..Default::default()
        };
        let scan = ingest::code::scan::scan(root, &settings).unwrap();
        let expected = sources
            .into_iter()
            .chain(generated.into_iter().filter(|_| include_generated));
        let expected_configs = configs
            .into_iter()
            .chain(generated_configs.into_iter().filter(|_| include_generated));
        assert_eq!(
            scan.sources,
            expected
                .clone()
                .map(|p| (p.to_owned(), p.to_owned()))
                .collect()
        );
        assert_eq!(
            scan.inputs,
            expected
                .map(|p| (p.to_owned(), raw_digest(p.as_bytes())))
                .chain(expected_configs.map(|p| (p.to_owned(), raw_digest(&[0xff]))))
                .chain([(".ignore".into(), raw_digest(b"ignored/\n"))])
                .collect()
        );
    }
}

#[tokio::test]
async fn test_tc_38_rust_configs_alone_create_no_language() {
    let dir = tempdir().unwrap();
    for config in RUST_CONFIGS {
        fs::write(dir.path().join(config), [0xff]).unwrap();
    }
    let (state, stats) = update_index(dir.path(), IndexSettings::default(), false)
        .await
        .unwrap();
    assert_eq!(stats.parsed, 0);
    assert_eq!(state.input_hashes.len(), 4);
    assert!(state.semantic_analyses.is_empty());
}

#[tokio::test]
async fn test_tc_39_rust_config_edits_reuse_all_sources() {
    for config in RUST_CONFIGS {
        let dir = mixed_python_root();
        let root = dir.path();
        fs::write(root.join("lib.rs"), "fn f() {}").unwrap();
        fs::write(root.join(config), [0xff]).unwrap();
        let (before, _) = update_index(root, IndexSettings::default(), false)
            .await
            .unwrap();
        fs::write(root.join(config), [0xfe]).unwrap();
        assert_eq!(freshness(root, &before).changed_inputs, [config]);
        let (after, stats) = update_index(root, IndexSettings::default(), false)
            .await
            .unwrap();
        check_counts(&stats, 0, 5, 0, false);
        assert_eq!(after.input_hashes[config], raw_digest(&[0xfe]));
        assert_ne!(after.content_hash, before.content_hash);
    }
}

#[tokio::test]
async fn test_tc_39_rust_config_edits_refresh_complete_csharp_analysis() {
    for config in RUST_CONFIGS {
        let dir = tempdir().unwrap();
        let root = dir.path();
        fs::write(root.join("A.cs"), "class A {}").unwrap();
        fs::write(root.join(config), [0xff]).unwrap();
        let settings = IndexSettings {
            semantic: true,
            ..Default::default()
        };
        update_index(root, settings.clone(), false).await.unwrap();
        set_state_field(root, "$.semantic_analyses.csharp.status", "complete");
        let (before, unchanged) = update_index(root, settings.clone(), false).await.unwrap();
        assert!(!unchanged.semantic_refreshed);
        assert_eq!(
            before.semantic_analyses[&Language::Csharp].status,
            "complete"
        );
        fs::write(root.join(config), [0xfe]).unwrap();
        let change = freshness(root, &before);
        assert!(change.stale);
        assert_eq!(change.changed_inputs, [config]);
        let (after, stats) = update_index(root, settings, false).await.unwrap();
        check_counts(&stats, 0, 1, 0, false);
        assert!(stats.semantic_refreshed);
        assert_eq!(
            after.semantic_analyses[&Language::Csharp].status,
            "unavailable"
        );
        assert!(!freshness(root, &after).stale);
    }
}

#[tokio::test]
async fn test_tc_40_invalid_rust_preserves_files_and_state() {
    let dir = mixed_python_root();
    let root = dir.path();
    fs::create_dir(root.join("src")).unwrap();
    let path = root.join("src/lib.rs");
    fs::write(&path, "fn valid() {}").unwrap();
    update_index(root, IndexSettings::default(), false)
        .await
        .unwrap();
    let snapshot =
        || serde_json::to_vec(&CodeStore::read(root).unwrap().snapshot().unwrap()).unwrap();
    let before = snapshot();
    fs::write(&path, [0xff]).unwrap();
    let error = update_index(root, IndexSettings::default(), false)
        .await
        .unwrap_err();
    assert_eq!(error.to_string(), "Rust source must be UTF-8: src/lib.rs");
    assert_eq!(snapshot(), before);
}

#[tokio::test]
async fn rust_generic_reads_and_array_calls_survive_indexing() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    fs::write(
        root.join("lib.rs"),
        "fn transform<T>() {} fn consume<U>(_: U) {}
        const fn size() -> usize { 4 }
        fn f() { consume(transform::<u8>); let g = transform::<u32>; let _: [u8; size()]; }",
    )
    .unwrap();
    update_index(root, IndexSettings::default(), false)
        .await
        .unwrap();
    let snapshot = ingest::code::query::Snapshot::load(root).unwrap();
    for (selector, direction, expected) in [
        ("transform", "references", vec!["transform", "transform"]),
        ("size", "callers", vec!["size"]),
        ("f", "callees", vec!["consume", "size"]),
    ] {
        let edges = snapshot.related(selector, direction, 10, 0).unwrap();
        assert_eq!(
            edges
                .items
                .iter()
                .map(|e| e.target_name.as_str())
                .collect::<Vec<_>>(),
            expected
        );
    }
}
