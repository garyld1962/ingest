use ingest::code::{
    index::{freshness, update_index},
    model::IndexSettings,
    query::Snapshot,
};
use std::{fs, path::PathBuf, process::Command};
use tempfile::tempdir;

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
        helper: Some(root.path().join("missing.dll").to_string_lossy().into()),
        ..Default::default()
    };
    let (state, _) = update_index(root.path(), settings, false).await.unwrap();
    assert_eq!(state.semantics.status, "unavailable");
    assert!(!state.semantics.diagnostics.is_empty());
    let snap = Snapshot::load(root.path()).unwrap();
    assert_eq!(snap.find("M", true, None, None, 10, 0).total, 1);
    assert!(!snap.response(()).capabilities.call_graph);
    let helper = root.path().join("invalid.dll");
    fs::write(&helper, "not a .NET assembly").unwrap();
    let settings = IndexSettings {
        semantic: true,
        helper: Some(helper.to_string_lossy().into()),
        ..Default::default()
    };
    let (state, _) = update_index(root.path(), settings, false).await.unwrap();
    assert_eq!(state.semantics.status, "unavailable");
    fs::write(&helper, "changed").unwrap();
    assert!(freshness(root.path(), &state).stale);
}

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
        helper: Some(helper.to_string_lossy().into()),
        ..Default::default()
    };
    let (state, stats) = update_index(root.path(), settings.clone(), false)
        .await
        .unwrap();
    assert!(stats.semantic_refreshed);
    assert_eq!(
        state.semantics.status, "complete",
        "{:?}",
        state.semantics.diagnostics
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
    assert_eq!(state.semantics.status, "incomplete");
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
    assert_eq!(state.semantics.status, "unavailable");
    assert!(state.semantics.diagnostics[0].message.contains("timed out"));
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
            helper: Some(
                PathBuf::from(helper)
                    .canonicalize()
                    .unwrap()
                    .to_string_lossy()
                    .into(),
            ),
            ..Default::default()
        },
        false,
    )
    .await
    .unwrap();
    assert_eq!(
        state.semantics.status, "complete",
        "{:?}",
        state.semantics.diagnostics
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
