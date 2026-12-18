use ingest::code::{
    index::{freshness, update_index},
    model::{IndexSettings, Language},
    query::Snapshot,
};
use std::{collections::BTreeMap, fs, path::PathBuf, process::Command};
use tempfile::tempdir;

/// Checks that a missing C# helper and an invalid one each leave the C#
/// analysis `unavailable` while syntax lookup still answers, and that a change
/// to the helper file marks the Snapshot stale.
#[tokio::test]
async fn missing_and_invalid_helpers_leave_syntax_lookup_usable() {
    let root = tempdir().unwrap();
    fs::write(
        root.path().join("A.cs"),
        "class C { void M() { Missing(); } }",
    )
    .unwrap();
    let settings = IndexSettings {
        semantic: true,
        helpers: BTreeMap::from([(
            Language::Csharp,
            root.path().join("missing.dll").to_string_lossy().into(),
        )]),
        ..Default::default()
    };
    let (state, _) = update_index(root.path(), settings, false).await.unwrap();
    assert_eq!(
        state.semantic_analyses[&Language::Csharp].status,
        "unavailable"
    );
    assert!(!state.semantic_analyses[&Language::Csharp]
        .diagnostics
        .is_empty());
    let snap = Snapshot::load(root.path()).unwrap();
    assert_eq!(snap.find("M", true, None, None, 10, 0).total, 1);
    assert!(!snap.response(()).capabilities.languages[&Language::Csharp].call_graph);
    let helper = root.path().join("invalid.dll");
    fs::write(&helper, "not a .NET assembly").unwrap();
    let settings = IndexSettings {
        semantic: true,
        helpers: BTreeMap::from([(Language::Csharp, helper.to_string_lossy().into())]),
        ..Default::default()
    };
    let (state, _) = update_index(root.path(), settings, false).await.unwrap();
    assert_eq!(
        state.semantic_analyses[&Language::Csharp].status,
        "unavailable"
    );
    fs::write(&helper, "changed").unwrap();
    assert!(freshness(root.path(), &state).stale);
}

/// Runs the real Roslyn helper, when `INGEST_CODE_ROSLYN_HELPER` is set, and
/// checks that a cross-file call resolves, that an unchanged repository keeps
/// its analysis, that an edit or a deletion refreshes it, and that a timeout
/// reads as `unavailable` with syntax lookup intact.
#[tokio::test]
async fn real_helper_refreshes_cross_file_edges_and_survives_incomplete_projects() {
    let Some(helper) = std::env::var_os("INGEST_CODE_ROSLYN_HELPER") else {
        eprintln!("Set INGEST_CODE_ROSLYN_HELPER to run the optional real-.NET bridge check");
        return;
    };
    let helper = PathBuf::from(helper).canonicalize().unwrap();
    let root = tempdir().unwrap();
    fs::write(root.path().join("Sample.csproj"), "<Project Sdk=\"Microsoft.NET.Sdk\"><PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup></Project>").unwrap();
    fs::write(root.path().join("A.cs"), "namespace N; public class A { public static void M(int x) {} public static void M(string x) {} }").unwrap();
    fs::write(
        root.path().join("B.cs"),
        "namespace N; public class B { public void Caller() { A.M(1); } }",
    )
    .unwrap();
    let empty_source = tempdir().unwrap();
    let restore = Command::new("dotnet")
        .args(["restore", "Sample.csproj", "--source"])
        .arg(empty_source.path())
        .arg("-p:NuGetAudit=false")
        .current_dir(root.path())
        .output()
        .unwrap();
    assert!(
        restore.status.success(),
        "{}",
        String::from_utf8_lossy(&restore.stdout)
    );
    let settings = IndexSettings {
        semantic: true,
        helpers: BTreeMap::from([(Language::Csharp, helper.to_string_lossy().into())]),
        ..Default::default()
    };
    let (state, stats) = update_index(root.path(), settings.clone(), false)
        .await
        .unwrap();
    assert!(stats.semantic_refreshed);
    assert_eq!(
        state.semantic_analyses[&Language::Csharp].status,
        "complete",
        "{:?}",
        state.semantic_analyses[&Language::Csharp].diagnostics
    );
    let snap = Snapshot::load(root.path()).unwrap();
    let calls = snap.related("Caller", "callees", 50, 0).unwrap();
    assert_eq!(calls.total, 1);
    assert!(calls.items[0].resolved);
    let target = calls.items[0].target_id.as_ref().unwrap();
    assert!(snap
        .symbols()
        .iter()
        .any(|s| s.id == *target && s.signature.contains("int x")));
    assert_eq!(snap.related(target, "callers", 50, 0).unwrap().total, 1);
    assert!(snap.related(target, "references", 50, 0).unwrap().total > 0);
    let (_, stats) = update_index(root.path(), settings.clone(), false)
        .await
        .unwrap();
    assert_eq!(stats.reused, 2);
    assert!(!stats.semantic_refreshed);
    fs::write(
        root.path().join("A.cs"),
        "namespace N; public class A { public static void M(string x) {} }",
    )
    .unwrap();
    let (state, stats) = update_index(root.path(), settings.clone(), false)
        .await
        .unwrap();
    assert_eq!((stats.parsed, stats.reused), (1, 1));
    assert!(stats.semantic_refreshed);
    assert_eq!(
        state.semantic_analyses[&Language::Csharp].status,
        "incomplete"
    );
    let snap = Snapshot::load(root.path()).unwrap();
    let calls = snap.related("Caller", "callees", 50, 0).unwrap();
    assert_eq!(calls.total, 1);
    assert!(!calls.items[0].resolved);
    assert_eq!(snap.find("Caller", true, None, None, 50, 0).total, 1);
    fs::remove_file(root.path().join("A.cs")).unwrap();
    let (_, stats) = update_index(root.path(), settings.clone(), false)
        .await
        .unwrap();
    assert_eq!(stats.deleted, 1);
    assert!(stats.semantic_refreshed);
    let (state, _) = update_index(
        root.path(),
        IndexSettings {
            semantic_timeout_seconds: 0,
            ..settings
        },
        false,
    )
    .await
    .unwrap();
    assert_eq!(
        state.semantic_analyses[&Language::Csharp].status,
        "unavailable"
    );
    assert!(state.semantic_analyses[&Language::Csharp].diagnostics[0]
        .message
        .contains("timed out"));
    assert_eq!(
        Snapshot::load(root.path())
            .unwrap()
            .find("Caller", true, None, None, 50, 0)
            .total,
        1
    );
}

#[test]
fn semantic_protocol_rejects_unknown_versions_and_incorrect_ranges() {
    use ingest::code::{
        model::{NonCallRange, Relationship, SemanticAnalysis, SourceRange},
        semantic::validate_response,
        syntax::parse_csharp,
    };
    let file = parse_csharp("A.cs", "class C { void M() { Missing(); } }", 256).unwrap();
    let mut response = SemanticAnalysis {
        protocol_version: 99,
        status: "incomplete".into(),
        ..Default::default()
    };
    assert!(validate_response(&response, std::slice::from_ref(&file)).is_err());
    response.protocol_version = 1;
    response.relationships.push(Relationship {
        kind: "call".into(),
        source_id: Some(file.symbols[1].id.clone()),
        target_id: None,
        target_name: "Missing".into(),
        path: "A.cs".into(),
        range: SourceRange::new(&file.source, 20, 29),
        resolved: false,
        reason: Some("unresolved".into()),
        project: None,
    });
    assert!(validate_response(&response, std::slice::from_ref(&file)).is_ok());
    response.relationships[0].range.end_byte = 1000;
    assert!(validate_response(&response, std::slice::from_ref(&file)).is_err());
    response.relationships.clear();
    response.non_call_ranges.push(NonCallRange {
        path: "A.cs".into(),
        range: SourceRange::new(&file.source, 20, 29),
    });
    assert!(validate_response(&response, std::slice::from_ref(&file)).is_ok());
    response.non_call_ranges[0].range.end_byte = 1000;
    assert!(validate_response(&response, std::slice::from_ref(&file)).is_err());
    response.non_call_ranges[0].range = SourceRange::new(&file.source, 20, 29);
    response.non_call_ranges[0].path = "Outside.cs".into();
    assert!(validate_response(&response, std::slice::from_ref(&file)).is_err());
}

/// Runs the real Roslyn helper, when `INGEST_CODE_ROSLYN_HELPER` is set, and
/// checks that the built-in `nameof` is not reported as a call while a user
/// method named `nameof` is, and that `implementations` follows an override
/// chain.
#[tokio::test]
async fn real_helper_distinguishes_nameof_calls_and_follows_override_chains() {
    let Some(helper) = std::env::var_os("INGEST_CODE_ROSLYN_HELPER") else {
        eprintln!("Set INGEST_CODE_ROSLYN_HELPER to run the optional real-.NET bridge check");
        return;
    };
    let root = tempdir().unwrap();
    fs::write(root.path().join("Sample.csproj"), "<Project Sdk=\"Microsoft.NET.Sdk\"><PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup></Project>").unwrap();
    let source = "class Builtin { public string Label() => nameof(Label); } class User { public string nameof(int x) => \"user\"; public string Caller() => nameof(1); } abstract class Base<T> { public abstract void Run(T x); } class Middle<T> : Base<T> { public override void Run(T x) {} } class Leaf : Middle<int> { public override void Run(int x) {} }";
    fs::write(root.path().join("A.cs"), source).unwrap();
    let empty_source = tempdir().unwrap();
    let restore = Command::new("dotnet")
        .args(["restore", "Sample.csproj", "--source"])
        .arg(empty_source.path())
        .arg("-p:NuGetAudit=false")
        .current_dir(root.path())
        .output()
        .unwrap();
    assert!(
        restore.status.success(),
        "{}",
        String::from_utf8_lossy(&restore.stdout)
    );
    let (state, _) = update_index(
        root.path(),
        IndexSettings {
            semantic: true,
            helpers: BTreeMap::from([(
                Language::Csharp,
                PathBuf::from(helper)
                    .canonicalize()
                    .unwrap()
                    .to_string_lossy()
                    .into(),
            )]),
            ..Default::default()
        },
        false,
    )
    .await
    .unwrap();
    assert_eq!(
        state.semantic_analyses[&Language::Csharp].status,
        "complete",
        "{:?}",
        state.semantic_analyses[&Language::Csharp].diagnostics
    );
    let snap = Snapshot::load(root.path()).unwrap();
    assert_eq!(snap.related("Label", "callees", 50, 0).unwrap().total, 0);
    let genuine = snap.related("Caller", "callees", 50, 0).unwrap();
    assert_eq!(genuine.total, 1);
    assert!(genuine.items[0].resolved);
    let target = genuine.items[0].target_id.as_ref().unwrap();
    assert_eq!(
        snap.find(target, true, None, None, 10, 0).items[0].name,
        "nameof"
    );
    let contract = snap
        .symbols()
        .into_iter()
        .find(|s| s.signature.contains("abstract void Run"))
        .unwrap();
    let implementations = snap
        .related(&contract.id, "implementations", 50, 0)
        .unwrap();
    assert_eq!(implementations.total, 2);
    let names: Vec<_> = implementations
        .items
        .iter()
        .map(|e| {
            snap.find(e.source_id.as_ref().unwrap(), true, None, None, 10, 0)
                .items[0]
                .qualified_name
                .clone()
        })
        .collect();
    assert!(names.iter().any(|n| n.starts_with("Middle")));
    assert!(names.iter().any(|n| n.starts_with("Leaf")));
}

/// Writes a C# file and a TypeScript file into a new repository.
fn mixed_repository() -> tempfile::TempDir {
    let root = tempdir().unwrap();
    fs::write(root.path().join("A.cs"), "class C { void M() {} }").unwrap();
    fs::write(root.path().join("b.ts"), "export function run() {}\n").unwrap();
    root
}

/// Checks that semantic indexing with no TypeScript helper configured stores
/// the TypeScript analysis as `unavailable` with one warning, and that syntax
/// lookup answers for both Languages.
#[tokio::test]
async fn typescript_helper_missing_reads_unavailable_and_syntax_lookup_works() {
    let root = mixed_repository();
    let settings = IndexSettings {
        semantic: true,
        ..Default::default()
    };
    let (state, _) = update_index(root.path(), settings, false).await.unwrap();
    let typescript = &state.semantic_analyses[&Language::Typescript];
    assert_eq!(typescript.status, "unavailable");
    assert_eq!(typescript.diagnostics.len(), 1);
    assert_eq!(typescript.diagnostics[0].severity, "warning");
    let snap = Snapshot::load(root.path()).unwrap();
    assert_eq!(snap.find("M", true, None, None, 10, 0).total, 1);
    assert_eq!(snap.find("run", false, None, None, 10, 0).total, 1);
}

/// Checks that two missing helpers give each Language its own `unavailable`
/// analysis and diagnostic origin and, when `INGEST_CODE_ROSLYN_HELPER` is
/// set, that the C# analysis runs while the TypeScript helper is missing.
#[tokio::test]
async fn one_language_failing_leaves_the_other_unchanged() {
    let root = mixed_repository();
    let missing = |name: &str| root.path().join(name).to_string_lossy().to_string();
    let settings = IndexSettings {
        semantic: true,
        helpers: BTreeMap::from([
            (Language::Csharp, missing("missing.dll")),
            (Language::Typescript, missing("missing.mjs")),
        ]),
        ..Default::default()
    };
    let (state, _) = update_index(root.path(), settings, false).await.unwrap();
    let csharp = &state.semantic_analyses[&Language::Csharp];
    let typescript = &state.semantic_analyses[&Language::Typescript];
    assert_eq!(csharp.status, "unavailable");
    assert_eq!(typescript.status, "unavailable");
    assert_eq!(
        (csharp.diagnostics.len(), typescript.diagnostics.len()),
        (1, 1)
    );
    assert_ne!(
        csharp.diagnostics[0].origin,
        typescript.diagnostics[0].origin
    );
    let Some(helper) = std::env::var_os("INGEST_CODE_ROSLYN_HELPER") else {
        eprintln!("Set INGEST_CODE_ROSLYN_HELPER to run the optional real-.NET bridge check");
        return;
    };
    fs::write(root.path().join("Sample.csproj"), "<Project Sdk=\"Microsoft.NET.Sdk\"><PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup></Project>").unwrap();
    let empty_source = tempdir().unwrap();
    let restore = Command::new("dotnet")
        .args(["restore", "Sample.csproj", "--source"])
        .arg(empty_source.path())
        .arg("-p:NuGetAudit=false")
        .current_dir(root.path())
        .output()
        .unwrap();
    assert!(
        restore.status.success(),
        "{}",
        String::from_utf8_lossy(&restore.stdout)
    );
    let helper = PathBuf::from(helper).canonicalize().unwrap();
    let settings = IndexSettings {
        semantic: true,
        helpers: BTreeMap::from([
            (Language::Csharp, helper.to_string_lossy().into()),
            (Language::Typescript, missing("missing.mjs")),
        ]),
        ..Default::default()
    };
    let (state, _) = update_index(root.path(), settings, false).await.unwrap();
    let csharp = &state.semantic_analyses[&Language::Csharp];
    assert!(
        matches!(csharp.status.as_str(), "complete" | "incomplete"),
        "{:?}",
        csharp.diagnostics
    );
    assert_eq!(
        state.semantic_analyses[&Language::Typescript].status,
        "unavailable"
    );
}

/// Checks that a C#-only repository stores a C# analysis and no TypeScript
/// one, with and without `semantic`.
#[tokio::test]
async fn language_without_source_files_has_no_analysis() {
    let root = tempdir().unwrap();
    fs::write(root.path().join("A.cs"), "class C { void M() {} }").unwrap();
    for semantic in [false, true] {
        let settings = IndexSettings {
            semantic,
            ..Default::default()
        };
        let (state, _) = update_index(root.path(), settings, false).await.unwrap();
        assert!(state.semantic_analyses.contains_key(&Language::Csharp));
        assert!(!state.semantic_analyses.contains_key(&Language::Typescript));
    }
}

/// Checks that each Language's helper request carries protocol version 1, that
/// Language's project and only that Language's files.
#[test]
fn helper_request_carries_only_its_language_and_protocol_one() {
    use ingest::code::{
        semantic::helper_request, syntax::parse_csharp, syntax_ts::parse_typescript,
    };
    let files = [
        parse_csharp("A.cs", "class C { void M() {} }", 256).unwrap(),
        parse_typescript("b.ts", "export function run() {}\n", 256).unwrap(),
        parse_typescript("c.tsx", "export function View() {}\n", 256).unwrap(),
    ];
    let settings = IndexSettings {
        projects: BTreeMap::from([
            (Language::Csharp, "App.csproj".to_string()),
            (Language::Typescript, "tsconfig.json".to_string()),
        ]),
        ..Default::default()
    };
    let root = tempdir().unwrap();
    for (language, project, paths) in [
        (Language::Csharp, "App.csproj", vec!["A.cs"]),
        (Language::Typescript, "tsconfig.json", vec!["b.ts", "c.tsx"]),
    ] {
        let request = helper_request(root.path(), &settings, language, &files);
        assert_eq!(request["protocol_version"], 1);
        assert_eq!(request["project"], project);
        let listed: Vec<_> = request["files"]
            .as_array()
            .unwrap()
            .iter()
            .map(|f| f["path"].as_str().unwrap())
            .collect();
        assert_eq!(listed, paths);
    }
}

/// Checks that `validate_response` accepts a valid TypeScript range and
/// rejects one that ends past the file and one that ends inside a multi-byte
/// character.
#[test]
fn out_of_bounds_and_split_character_ranges_are_rejected() {
    use ingest::code::{
        model::{Relationship, SemanticAnalysis, SourceRange},
        semantic::validate_response,
        syntax_ts::parse_typescript,
    };
    let source = "const s = \"é\";\nfunction f() { g(); }\n";
    let file = parse_typescript("a.ts", source, 256).unwrap();
    let start = source.find("g()").unwrap();
    let edge = |range: SourceRange| Relationship {
        kind: "call".into(),
        source_id: None,
        target_id: None,
        target_name: "g".into(),
        path: "a.ts".into(),
        range,
        resolved: false,
        reason: None,
        project: None,
    };
    let response = |range: SourceRange| SemanticAnalysis {
        protocol_version: 1,
        status: "incomplete".into(),
        relationships: vec![edge(range)],
        ..Default::default()
    };
    let files = std::slice::from_ref(&file);
    let valid = SourceRange::new(source, start, start + 3);
    assert!(validate_response(&response(valid.clone()), files).is_ok());
    let beyond = SourceRange {
        end_byte: source.len() + 1,
        ..valid.clone()
    };
    assert!(validate_response(&response(beyond), files).is_err());
    let accent = source.find('é').unwrap();
    let split = SourceRange {
        start_byte: 0,
        end_byte: accent + 1,
        start_line: 1,
        end_line: 1,
        start_column: 0,
        end_column: accent + 1,
    };
    assert!(validate_response(&response(split), files).is_err());
}

fn check_python_analysis(state: &ingest::code::model::IndexState, expected: &str) {
    let analysis = &state.semantic_analyses[&Language::Python];
    assert_eq!(analysis.status, expected);
    assert_eq!(analysis.protocol_version, 1);
    assert!(analysis.helper_version.is_none());
    assert!(!state.helper_hashes.contains_key(&Language::Python));
    assert!(analysis.projects.is_empty());
    assert!(analysis.declarations.is_empty());
    assert!(analysis.relationships.is_empty());
    assert!(analysis.non_call_ranges.is_empty());
    if expected == "disabled" {
        assert!(analysis.diagnostics.is_empty());
    } else {
        assert_eq!(analysis.diagnostics.len(), 1);
        let warning = &analysis.diagnostics[0];
        assert_eq!(warning.origin, "python-adapter");
        assert_eq!(warning.severity, "warning");
        assert_eq!(
            warning.message,
            "Semantic analysis unavailable: Python has no semantic adapter"
        );
    }
}

#[tokio::test]
async fn test_tc_16_python_analysis_follows_settings_and_source_presence() {
    let dir = mixed_repository();
    let root = dir.path();
    fs::write(root.join("c.py"), "def c(): run()\n").unwrap();
    fs::write(root.join("d.pyi"), "def d(): ...\n").unwrap();
    assert_eq!(Language::Python.as_str(), "python");
    assert_eq!(serde_json::to_value(Language::Python).unwrap(), "python");
    for (semantic, expected) in [
        (false, "disabled"),
        (true, "unavailable"),
        (false, "disabled"),
    ] {
        let settings = IndexSettings {
            semantic,
            ..Default::default()
        };
        let (state, _) = update_index(root, settings, false).await.unwrap();
        check_python_analysis(&state, expected);
        let files: Vec<_> = ingest::code::store::CodeStore::read(root)
            .unwrap()
            .files()
            .unwrap()
            .into_values()
            .collect();
        for (language, path, origin) in [
            (Language::Csharp, "A.cs", "roslyn-adapter"),
            (Language::Typescript, "b.ts", "typescript-adapter"),
        ] {
            let other = &state.semantic_analyses[&language];
            assert_eq!(other.status, expected);
            if semantic {
                assert_eq!(other.diagnostics[0].origin, origin);
            }
            let request =
                ingest::code::semantic::helper_request(root, &state.settings, language, &files);
            assert_eq!(request["files"].as_array().unwrap().len(), 1);
            assert_eq!(request["files"][0]["path"], path);
        }
    }
    for path in ["c.py", "d.pyi"] {
        fs::remove_file(root.join(path)).unwrap();
    }
    let (state, _) = update_index(root, IndexSettings::default(), false)
        .await
        .unwrap();
    assert!(!state.semantic_analyses.contains_key(&Language::Python));
    assert_eq!(state.semantic_analyses.len(), 2);
    assert!(state
        .semantic_analyses
        .values()
        .all(|a| a.status == "disabled"));
}

#[cfg(unix)]
#[tokio::test]
async fn test_tc_17_python_helper_is_never_fingerprinted_or_launched() {
    use std::os::unix::fs::PermissionsExt;
    let dir = tempdir().unwrap();
    let root = dir.path();
    fs::write(root.join("c.py"), "def c(): pass\n").unwrap();
    let helper = root.join("helper");
    let marker = root.join("helper.launched");
    fs::write(&helper, "#!/bin/sh\ntouch \"$0.launched\"\n").unwrap();
    fs::set_permissions(&helper, fs::Permissions::from_mode(0o755)).unwrap();
    let path = helper.to_str().unwrap();
    assert_eq!(
        ingest::code::semantic::language_fingerprint(Language::Python, path),
        None
    );
    let settings = IndexSettings {
        semantic: true,
        helpers: BTreeMap::from([(Language::Python, path.into())]),
        ..Default::default()
    };
    for reused in [0, 1] {
        let (state, stats) = update_index(root, settings.clone(), false).await.unwrap();
        assert_eq!(stats.reused, reused);
        assert!(stats.semantic_refreshed);
        check_python_analysis(&state, "unavailable");
        assert!(!marker.exists());
        assert!(!freshness(root, &state).stale);
    }
}

fn check_rust_analysis(state: &ingest::code::model::IndexState, expected: &str) {
    let analysis = &state.semantic_analyses[&Language::Rust];
    assert_eq!(analysis.status, expected);
    assert_eq!(analysis.protocol_version, 1);
    assert!(analysis.helper_version.is_none());
    assert!(!state.helper_hashes.contains_key(&Language::Rust));
    assert!(analysis.projects.is_empty());
    assert!(analysis.declarations.is_empty());
    assert!(analysis.relationships.is_empty());
    assert!(analysis.non_call_ranges.is_empty());
    if expected == "disabled" {
        assert!(analysis.diagnostics.is_empty());
    } else {
        assert_eq!(analysis.diagnostics.len(), 1);
        let warning = &analysis.diagnostics[0];
        assert_eq!(warning.origin, "rust-adapter");
        assert_eq!(warning.severity, "warning");
        assert_eq!(
            warning.message,
            "Semantic analysis unavailable: Rust has no semantic adapter"
        );
    }
}

fn mixed_rust_repository() -> tempfile::TempDir {
    let dir = mixed_repository();
    fs::write(dir.path().join("c.py"), "def c(): pass\n").unwrap();
    fs::write(dir.path().join("lib.rs"), "fn run() { f(); }").unwrap();
    dir
}

#[tokio::test]
async fn test_tc_41_rust_analysis_follows_settings_and_source_presence() {
    let dir = mixed_rust_repository();
    let root = dir.path();
    assert_eq!(Language::Rust.as_str(), "rust");
    assert_eq!(serde_json::to_value(Language::Rust).unwrap(), "rust");
    for (semantic, expected) in [
        (false, "disabled"),
        (true, "unavailable"),
        (false, "disabled"),
    ] {
        let settings = IndexSettings {
            semantic,
            ..Default::default()
        };
        let (state, _) = update_index(root, settings, false).await.unwrap();
        assert_eq!(state.semantic_analyses.len(), 4);
        check_rust_analysis(&state, expected);
        check_python_analysis(&state, expected);
        for (language, origin) in [
            (Language::Csharp, "roslyn-adapter"),
            (Language::Typescript, "typescript-adapter"),
        ] {
            let other = &state.semantic_analyses[&language];
            assert_eq!(other.status, expected);
            if semantic {
                assert_eq!(other.diagnostics[0].origin, origin);
            }
        }
    }
    fs::remove_file(root.join("lib.rs")).unwrap();
    let (state, _) = update_index(root, IndexSettings::default(), false)
        .await
        .unwrap();
    assert!(!state.semantic_analyses.contains_key(&Language::Rust));
    assert_eq!(state.semantic_analyses.len(), 3);
    assert!(state
        .semantic_analyses
        .values()
        .all(|a| a.status == "disabled"));
}

#[tokio::test]
async fn test_tc_42_compiler_requests_exclude_rust() {
    let dir = mixed_rust_repository();
    let root = dir.path();
    let settings = IndexSettings::default();
    update_index(root, settings.clone(), false).await.unwrap();
    let files: Vec<_> = ingest::code::store::CodeStore::read(root)
        .unwrap()
        .files()
        .unwrap()
        .into_values()
        .collect();
    assert_eq!(files.len(), 4);
    for (language, path) in [(Language::Csharp, "A.cs"), (Language::Typescript, "b.ts")] {
        let request = ingest::code::semantic::helper_request(root, &settings, language, &files);
        assert_eq!(request["files"].as_array().unwrap().len(), 1);
        assert_eq!(request["files"][0]["path"], path);
    }
}

#[cfg(unix)]
#[tokio::test]
async fn test_tc_42_rust_helper_never_runs_or_produces_a_fingerprint() {
    use std::os::unix::fs::PermissionsExt;
    let dir = tempdir().unwrap();
    let root = dir.path();
    fs::write(root.join("lib.rs"), "fn run() {}").unwrap();
    let helper = root.join("helper");
    let marker = root.join("helper.launched");
    fs::write(&helper, "#!/bin/sh\n: > \"$0.launched\"\n").unwrap();
    fs::set_permissions(&helper, fs::Permissions::from_mode(0o755)).unwrap();
    let path = helper.to_str().unwrap();
    assert_eq!(
        ingest::code::semantic::language_fingerprint(Language::Rust, path),
        None
    );
    let settings = IndexSettings {
        semantic: true,
        helpers: BTreeMap::from([(Language::Rust, path.into())]),
        ..Default::default()
    };
    for reused in [0, 1] {
        let (state, stats) = update_index(root, settings.clone(), false).await.unwrap();
        assert_eq!(stats.reused, reused);
        assert!(stats.semantic_refreshed);
        check_rust_analysis(&state, "unavailable");
        assert!(!marker.exists());
        assert!(!freshness(root, &state).stale);
    }
}

#[cfg(unix)]
#[test]
fn test_tc_42_index_captures_actual_compiler_requests() {
    use std::os::unix::fs::PermissionsExt;
    let dir = mixed_rust_repository();
    let root = dir.path();
    let bin = tempdir().unwrap();
    for runtime in ["node", "dotnet"] {
        let path = bin.path().join(runtime);
        fs::write(
            &path,
            r#"#!/bin/sh
if [ "$1" = "--list-sdks" ]; then exit 0; fi
/bin/cat > "$0.json"
exit 1
"#,
        )
        .unwrap();
        fs::set_permissions(path, fs::Permissions::from_mode(0o755)).unwrap();
    }
    for (flag, expected) in [("--no-semantic", "disabled"), ("--semantic", "unavailable")] {
        let output = Command::new(env!("CARGO_BIN_EXE_ingest-code"))
            .current_dir(root)
            .env("PATH", bin.path())
            .args(["index", flag, "--csharp-helper"])
            .arg(bin.path().join("dotnet"))
            .arg("--ts-helper")
            .arg(bin.path().join("node"))
            .output()
            .unwrap();
        assert!(output.status.success(), "{output:?}");
        let state = ingest::code::store::CodeStore::read(root)
            .unwrap()
            .state()
            .unwrap()
            .unwrap();
        check_rust_analysis(&state, expected);
        for (runtime, file) in [("dotnet", "A.cs"), ("node", "b.ts")] {
            let capture = bin.path().join(format!("{runtime}.json"));
            if expected == "disabled" {
                assert!(!capture.exists());
            } else {
                let request: serde_json::Value =
                    serde_json::from_slice(&fs::read(capture).unwrap()).unwrap();
                assert_eq!(request["files"].as_array().unwrap().len(), 1);
                assert_eq!(request["files"][0]["path"], file);
            }
        }
    }
}
