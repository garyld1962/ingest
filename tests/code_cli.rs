use serde_json::Value;
use std::{fs, path::Path, process::Command};
use tempfile::tempdir;
fn run(root: &Path, args: &[&str]) -> Value {
    let out = Command::new(env!("CARGO_BIN_EXE_ingest-code"))
        .arg("--root")
        .arg(root)
        .args(args)
        .output()
        .unwrap();
    assert!(
        out.status.success(),
        "{}",
        String::from_utf8_lossy(&out.stdout)
    );
    serde_json::from_slice(&out.stdout).unwrap()
}
/// Indexes two C# files through the CLI and checks the JSON answers of
/// `find-method`, `find-symbol`, `outline`, `search` and `context`, the
/// `disabled` semantic status under `capabilities.languages.csharp`, and that
/// an edited file reads as stale until the next `index`.
#[test]
fn lookup_outline_search_context_and_staleness_are_json() {
    let root = tempdir().unwrap();
    let source = "using System;\nnamespace N;\npartial class C { public void M(int x) { Console.WriteLine(\"a_b *literal*\"); } public void M(string x) {} }\n";
    fs::write(root.path().join("A.cs"), source).unwrap();
    fs::write(
        root.path().join("B.cs"),
        "namespace N; partial class C { void Other() {} }",
    )
    .unwrap();
    let index = run(root.path(), &["index"]);
    assert_eq!(index["data"]["parsed"], 2);
    assert_eq!(
        index["capabilities"]["languages"]["csharp"]["semantic_status"],
        "disabled"
    );
    let find = run(root.path(), &["find-method", "N.C.M", "--limit", "1"]);
    assert_eq!(find["data"]["total"], 2);
    assert_eq!(find["data"]["next_offset"], 1);
    let overload = run(
        root.path(),
        &["find-method", "M", "--signature", "public void M(int x)"],
    );
    assert_eq!(overload["data"]["total"], 1);
    let partial = run(root.path(), &["find-symbol", "N.C"]);
    assert_eq!(partial["data"]["total"], 2);
    assert_eq!(
        partial["data"]["items"][0]["logical_id"],
        partial["data"]["items"][1]["logical_id"]
    );
    let outline = run(root.path(), &["outline", "--path", "B.cs"]);
    assert_eq!(outline["data"]["total"], 2);
    let search = run(root.path(), &["search", "a_b *literal*"]);
    assert_eq!(search["data"]["total"], 1);
    assert!(search["data"]["items"][0]["text"]
        .as_str()
        .unwrap()
        .contains("a_b *literal*"));
    let context = run(
        root.path(),
        &[
            "context",
            "N.C.M",
            "--signature",
            "public void M(int x)",
            "--budget",
            "1000",
        ],
    );
    assert!(!context["data"]["items"].as_array().unwrap().is_empty());
    assert!(context["data"]["tokens_used"].as_u64().unwrap() <= 1000);
    let small = run(root.path(), &["context", "N.C.M", "--budget", "1"]);
    assert!(small["data"]["items"].as_array().unwrap().is_empty());
    assert!(!small["data"]["omitted"].as_array().unwrap().is_empty());
    let changed = "class Changed {}";
    fs::write(root.path().join("A.cs"), changed).unwrap();
    let stale = run(root.path(), &["find-method", "M"]);
    assert_eq!(stale["freshness"]["stale"], true);
    assert!(stale["provenance"]["file_hashes"]["A.cs"].is_string());
    assert_eq!(stale["data"]["total"], 2);
    run(root.path(), &["index"]);
    assert_eq!(run(root.path(), &["find-method", "M"])["data"]["total"], 0);
}
/// Checks that a missing index and an unknown command each print a JSON error
/// object, and that `callees` on a syntax-only index returns an unresolved
/// call with the C# `call_graph` capability false.
#[test]
fn errors_are_structured_and_lookup_needs_no_provider() {
    let root = tempdir().unwrap();
    for args in [vec!["status"], vec!["unknown-command"]] {
        let out = Command::new(env!("CARGO_BIN_EXE_ingest-code"))
            .arg("--root")
            .arg(root.path())
            .args(args)
            .output()
            .unwrap();
        assert!(!out.status.success());
        let value: Value = serde_json::from_slice(&out.stdout).unwrap();
        assert!(value["error"]["code"].is_string());
    }
    fs::write(
        root.path().join("A.cs"),
        "class C { void M() { Unknown(); } }",
    )
    .unwrap();
    run(root.path(), &["index"]);
    let calls = run(root.path(), &["callees", "M"]);
    assert_eq!(calls["data"]["items"][0]["resolved"], false);
    assert_eq!(
        calls["capabilities"]["languages"]["csharp"]["call_graph"],
        false
    );
    assert_eq!(run(root.path(), &["find-method", "M"])["data"]["total"], 1);
}
#[test]
fn context_budget_splits_preserve_ranges_with_unicode_and_metadata() {
    let root = tempdir().unwrap();
    let body = "Console.WriteLine(\"中 café\");\n".repeat(500);
    let source = format!("class C {{ void M() {{ {body} }} }}");
    fs::write(root.path().join("A.cs"), &source).unwrap();
    run(root.path(), &["index"]);
    let context = run(root.path(), &["context", "M", "--budget", "1000"]);
    let items = &context["data"]["items"];
    let bytes = serde_json::to_vec(items).unwrap().len();
    assert!(bytes.div_ceil(4) <= 1000);
    for item in items.as_array().unwrap() {
        let range = &item["chunk"]["range"];
        assert_eq!(
            item["chunk"]["text"].as_str().unwrap(),
            &source[range["start_byte"].as_u64().unwrap() as usize
                ..range["end_byte"].as_u64().unwrap() as usize]
        );
    }
    assert!(!context["data"]["omitted"].as_array().unwrap().is_empty());
}

#[test]
fn targeted_responses_exclude_unrelated_relationships_but_keep_repository_counts() {
    let root = tempdir().unwrap();
    fs::write(
        root.path().join("A.cs"),
        "class A { void Focus() { Wanted(); } void Other() { Noise(); } }",
    )
    .unwrap();
    fs::write(
        root.path().join("B.cs"),
        "class B { void Elsewhere() { MoreNoise(); } }",
    )
    .unwrap();
    fs::write(root.path().join("Broken.cs"), "class Broken {").unwrap();
    let index = run(root.path(), &["index"]);
    assert_eq!(index["unresolved_relationships_total"], 3);
    assert_eq!(
        index["unresolved_relationships"].as_array().unwrap().len(),
        3
    );
    for args in [
        vec!["find-method", "Focus"],
        vec!["context", "Focus", "--budget", "1000"],
        vec!["context", "Focus", "--budget", "1"],
        vec!["callees", "Focus"],
        vec!["search", "Wanted"],
    ] {
        let response = run(root.path(), &args);
        assert_eq!(response["unresolved_relationships_total"], 3);
        assert_eq!(response["unresolved_relationships_selected_total"], 1);
        let entries = response["unresolved_relationships"].as_array().unwrap();
        assert_eq!(entries.len(), 1, "{args:?}");
        assert_eq!(entries[0]["target_name"], "Wanted");
        assert!(response["diagnostics_total"].as_u64().unwrap() > 0);
        assert!(
            response["diagnostics_by_severity"]["warning"]
                .as_u64()
                .unwrap()
                > 0
        );
        assert!(response["diagnostics"].as_array().unwrap().is_empty());
    }
    let outline = run(root.path(), &["outline", "--path", "B.cs"]);
    assert_eq!(outline["unresolved_relationships_selected_total"], 1);
    assert_eq!(
        outline["unresolved_relationships"][0]["target_name"],
        "MoreNoise"
    );
    let empty = run(root.path(), &["find-method", "Absent"]);
    assert!(empty["unresolved_relationships"]
        .as_array()
        .unwrap()
        .is_empty());
    assert_eq!(empty["unresolved_relationships_total"], 3);
    let status = run(root.path(), &["status"]);
    assert_eq!(status["unresolved_relationships_selected_total"], 3);
    assert_eq!(
        status["unresolved_relationships"].as_array().unwrap().len(),
        3
    );
    assert!(!status["diagnostics"].as_array().unwrap().is_empty());
}

#[test]
fn metadata_selection_happens_before_the_repository_sample_limit() {
    let root = tempdir().unwrap();
    let noise = "Unknown();".repeat(125);
    fs::write(
        root.path().join("A.cs"),
        format!("class A {{ void Noise() {{ {noise} }} }}"),
    )
    .unwrap();
    fs::write(
        root.path().join("Z.cs"),
        "class Z { void Focus() { Wanted(); } }",
    )
    .unwrap();
    run(root.path(), &["index"]);
    let response = run(root.path(), &["find-method", "Focus"]);
    assert_eq!(response["unresolved_relationships_total"], 126);
    assert_eq!(response["unresolved_relationships_selected_total"], 1);
    assert_eq!(
        response["unresolved_relationships"][0]["target_name"],
        "Wanted"
    );
}

/// Checks that `index` given both `--helper` and `--csharp-helper` exits with
/// code 2, prints an `INVALID_ARGUMENT` error and creates no index.
#[test]
fn helper_and_csharp_helper_together_is_an_argument_error() {
    let root = tempdir().unwrap();
    fs::write(root.path().join("A.cs"), "class C {}").unwrap();
    let out = Command::new(env!("CARGO_BIN_EXE_ingest-code"))
        .arg("--root")
        .arg(root.path())
        .args(["index", "--helper", "a.dll", "--csharp-helper", "b.dll"])
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(2));
    let value: Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(value["error"]["code"], "INVALID_ARGUMENT");
    assert!(!root.path().join(".ingest-code").exists());
}

/// Checks that `--helper` and `--csharp-helper` store the same settings, with
/// the path under `helpers.csharp`.
#[test]
fn helper_flag_is_an_alias_for_csharp_helper() {
    let root = tempdir().unwrap();
    fs::write(root.path().join("A.cs"), "class C {}").unwrap();
    let helper = root.path().join("missing").join("IngestCode.Roslyn.dll");
    let helper = helper.to_str().unwrap();
    run(root.path(), &["index", "--helper", helper]);
    let alias = run(root.path(), &["status"])["data"]["settings"].clone();
    run(root.path(), &["index", "--csharp-helper", helper]);
    let named = run(root.path(), &["status"])["data"]["settings"].clone();
    assert_eq!(alias, named);
    assert_eq!(named["helpers"]["csharp"], helper);
}

/// Checks that `--ts-helper` and `--ts-project` are stored under
/// `helpers.typescript` and `projects.typescript` in the settings that
/// `status` prints.
#[test]
fn ts_helper_and_ts_project_flags_are_stored() {
    let root = tempdir().unwrap();
    fs::write(root.path().join("a.ts"), "export const a = 1;\n").unwrap();
    fs::write(root.path().join("tsconfig.json"), "{}").unwrap();
    let tools = tempdir().unwrap();
    let helper = tools.path().canonicalize().unwrap().join("helper.mjs");
    fs::write(&helper, "").unwrap();
    let helper = helper.to_str().unwrap();
    run(
        root.path(),
        &[
            "index",
            "--ts-helper",
            helper,
            "--ts-project",
            "tsconfig.json",
        ],
    );
    let settings = &run(root.path(), &["status"])["data"]["settings"];
    assert_eq!(settings["helpers"]["typescript"], helper);
    assert_eq!(settings["projects"]["typescript"], "tsconfig.json");
}

/// Writes a repository with one C# and one TypeScript Source File, each with
/// an unresolved call, plus a file of each Language with a syntax error.
fn mixed_repository(root: &Path) {
    fs::write(
        root.join("A.cs"),
        "class C { void Shared() { CsMissing(); } }",
    )
    .unwrap();
    fs::write(root.join("Broken.cs"), "class Broken {").unwrap();
    fs::write(
        root.join("a.ts"),
        "export function Shared() { tsMissing(); }\n",
    )
    .unwrap();
    fs::write(root.join("broken.ts"), "export function broken( {\n").unwrap();
}

/// Runs `ingest-code` and parses stdout whatever the exit code.
fn run_any(root: &Path, args: &[&str]) -> Value {
    let out = Command::new(env!("CARGO_BIN_EXE_ingest-code"))
        .arg("--root")
        .arg(root)
        .args(args)
        .output()
        .unwrap();
    serde_json::from_slice(&out.stdout).unwrap()
}

/// The Language a path belongs to, as printed in the envelope.
fn language_of(path: &str) -> &'static str {
    if path.ends_with(".cs") {
        "csharp"
    } else {
        "typescript"
    }
}

/// Checks that `protocol_version` is 2 in both error responses and in the
/// response of each command run on a mixed repository.
#[test]
fn every_response_carries_envelope_version_2() {
    let empty = tempdir().unwrap();
    assert_eq!(run_any(empty.path(), &["status"])["protocol_version"], 2);
    assert_eq!(
        run_any(empty.path(), &["unknown-command"])["protocol_version"],
        2
    );
    let root = tempdir().unwrap();
    mixed_repository(root.path());
    for args in [
        vec!["index"],
        vec!["status"],
        vec!["outline"],
        vec!["search", "Shared"],
        vec!["context", "Shared", "--budget", "1000"],
        vec!["find-symbol", "Shared"],
    ] {
        assert_eq!(run(root.path(), &args)["protocol_version"], 2, "{args:?}");
    }
}

/// Checks that `capabilities.languages` has one entry per Language with Source
/// Files, each `disabled` with no helper version and every edge flag false,
/// that a C#-only repository has no `typescript` entry, and that the version 1
/// top-level semantic fields are gone.
#[test]
fn capabilities_report_each_language_present() {
    let root = tempdir().unwrap();
    mixed_repository(root.path());
    let csharp_only = tempdir().unwrap();
    fs::write(csharp_only.path().join("A.cs"), "class C {}").unwrap();
    let mixed = run(root.path(), &["index"]);
    let single = run(csharp_only.path(), &["index"]);
    for language in ["csharp", "typescript"] {
        let entry = &mixed["capabilities"]["languages"][language];
        assert_eq!(entry["semantic_status"], "disabled", "{language}");
        assert!(entry["helper_version"].is_null());
        for flag in ["resolved_references", "call_graph", "implementations"] {
            assert_eq!(entry[flag], false, "{language} {flag}");
        }
    }
    let languages = single["capabilities"]["languages"].as_object().unwrap();
    assert!(languages.contains_key("csharp"));
    assert!(!languages.contains_key("typescript"));
    for response in [mixed, single, run(root.path(), &["find-symbol", "Shared"])] {
        let capabilities = response["capabilities"].as_object().unwrap();
        for removed in [
            "semantic_status",
            "resolved_references",
            "call_graph",
            "implementations",
        ] {
            assert!(!capabilities.contains_key(removed), "{removed}");
        }
    }
}

/// Checks that every entry of `diagnostics` and `unresolved_relationships`
/// carries the `language` of its path, and that both lists hold entries of
/// both Languages.
#[test]
fn shared_lists_carry_language_on_every_entry() {
    let root = tempdir().unwrap();
    mixed_repository(root.path());
    let status = run(root.path(), &["index"]);
    let diagnostics = status["diagnostics"].as_array().unwrap();
    let unresolved = status["unresolved_relationships"].as_array().unwrap();
    for list in [diagnostics, unresolved] {
        let languages: std::collections::BTreeSet<_> = list
            .iter()
            .map(|entry| {
                let path = entry["path"].as_str().unwrap();
                assert_eq!(entry["language"], language_of(path), "{entry}");
                language_of(path)
            })
            .collect();
        assert_eq!(languages.len(), 2, "{list:?}");
    }
}

/// Checks that `status` prints `data.analysis` keyed by Language, with a
/// `disabled` block and its totals for `csharp` and `typescript`.
#[test]
fn status_reports_one_analysis_block_per_language() {
    let root = tempdir().unwrap();
    mixed_repository(root.path());
    run(root.path(), &["index"]);
    let status = run(root.path(), &["status"]);
    let analysis = &status["data"]["analysis"];
    assert_eq!(analysis["csharp"]["status"], "disabled");
    assert_eq!(analysis["typescript"]["status"], "disabled");
    assert!(analysis["csharp"]["declarations_total"].is_u64());
}

/// Checks that `search`, `outline` and `find-symbol` on a mixed repository
/// each return items from both Languages.
#[test]
fn lookup_commands_return_both_languages() {
    let root = tempdir().unwrap();
    mixed_repository(root.path());
    run(root.path(), &["index"]);
    for args in [
        vec!["search", "Shared"],
        vec!["outline"],
        vec!["find-symbol", "Shared"],
    ] {
        let response = run(root.path(), &args);
        let paths: std::collections::BTreeSet<_> = response["data"]["items"]
            .as_array()
            .unwrap()
            .iter()
            .map(|item| language_of(item["path"].as_str().unwrap()))
            .collect();
        assert_eq!(paths.len(), 2, "{args:?}");
    }
}

fn offline_output(root: &Path, args: &[&str]) -> std::process::Output {
    Command::new(env!("CARGO_BIN_EXE_ingest-code"))
        .arg("--root")
        .arg(root)
        .args(args)
        .env_remove("ANTHROPIC_API_KEY")
        .env_remove("OPENAI_API_KEY")
        .env_remove("GITHUB_TOKEN")
        .env_remove("OLLAMA_HOST")
        .output()
        .unwrap()
}

fn run_offline(root: &Path, args: &[&str]) -> Value {
    let out = offline_output(root, args);
    assert!(
        out.status.success(),
        "{args:?}: {}",
        String::from_utf8_lossy(&out.stdout)
    );
    serde_json::from_slice(&out.stdout).unwrap()
}

/// The set of Languages among the paths in `items`, read from `field`.
fn languages_in(
    items: &Value,
    field: impl Fn(&Value) -> &Value,
) -> std::collections::BTreeSet<&'static str> {
    items
        .as_array()
        .unwrap()
        .iter()
        .map(|item| language_of(field(item).as_str().unwrap()))
        .collect()
}

/// Runs `index`, `status`, `outline`, `search`, `find-symbol` and `context` on
/// a mixed repository with the provider variables removed, and checks that
/// each succeeds and covers both Languages.
#[test]
fn mixed_syntax_navigation_needs_no_provider_or_key() {
    let root = tempdir().unwrap();
    mixed_repository(root.path());
    let both = std::collections::BTreeSet::from(["csharp", "typescript"]);
    let index = run_offline(root.path(), &["index"]);
    let indexed: std::collections::BTreeSet<_> = index["capabilities"]["languages"]
        .as_object()
        .unwrap()
        .keys()
        .map(String::as_str)
        .collect();
    assert_eq!(indexed, both);
    let status = run_offline(root.path(), &["status"]);
    let analysed: std::collections::BTreeSet<_> = status["data"]["analysis"]
        .as_object()
        .unwrap()
        .iter()
        .inspect(|(_, block)| assert!(block["status"].is_string()))
        .map(|(language, _)| language.as_str())
        .collect();
    assert_eq!(analysed, both);
    assert_eq!(status["data"]["files"], 4);
    for args in [
        vec!["outline"],
        vec!["search", "Shared"],
        vec!["find-symbol", "Shared"],
    ] {
        let response = run_offline(root.path(), &args);
        assert_eq!(
            languages_in(&response["data"]["items"], |item| &item["path"]),
            both,
            "{args:?}"
        );
    }
    let context = run_offline(root.path(), &["context", "Shared", "--budget", "1000"]);
    assert_eq!(
        languages_in(&context["data"]["items"], |item| &item["chunk"]["path"]),
        both
    );
}
/// Two modules that each declare a top-level `helper` share one TypeScript
/// logical identity, because that identity has no path. A relationship query
/// by one module's exact Symbol id must still return that module's calls
/// only. Serves FR-4 and FR-9.
#[test]
fn ts_callees_by_symbol_id_stay_in_their_own_module() {
    let root = tempdir().unwrap();
    fs::write(
        root.path().join("a.ts"),
        "export function helper(): void { fromA(); }\n",
    )
    .unwrap();
    fs::write(
        root.path().join("b.ts"),
        "export function helper(): void { fromB(); }\n",
    )
    .unwrap();
    run(root.path(), &["index"]);
    let found = run(root.path(), &["find-symbol", "helper"]);
    let symbols = found["data"]["items"].as_array().unwrap();
    assert_eq!(symbols.len(), 2);
    assert_eq!(symbols[0]["logical_id"], symbols[1]["logical_id"]);
    for symbol in symbols {
        let path = symbol["path"].as_str().unwrap();
        let calls = run(root.path(), &["callees", symbol["id"].as_str().unwrap()]);
        let paths: Vec<_> = calls["data"]["items"]
            .as_array()
            .unwrap()
            .iter()
            .map(|c| c["path"].as_str().unwrap())
            .collect();
        assert_eq!(paths, [path], "callees of helper in {path}");
    }
}

fn python_status(root: &Path, expected: &str) -> Value {
    syntax_status(root, "python", expected)
}

fn syntax_status(root: &Path, language: &str, expected: &str) -> Value {
    let status = run_offline(root, &["status"]);
    assert_eq!(status["protocol_version"], 2);
    let analysis = &status["data"]["analysis"][language];
    let capabilities = &status["capabilities"]["languages"][language];
    assert_eq!(analysis["status"], expected);
    assert_eq!(capabilities["semantic_status"], analysis["status"]);
    for entry in [analysis, capabilities] {
        assert_eq!(entry.get("helper_version"), Some(&Value::Null));
    }
    for key in [
        "declarations_total",
        "relationships_total",
        "non_call_ranges_total",
    ] {
        assert_eq!(analysis[key], 0);
    }
    for key in ["resolved_references", "call_graph", "implementations"] {
        assert_eq!(capabilities[key], false);
    }
    status
}

#[test]
fn test_tc_18_mixed_python_navigation_offline() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    mixed_repository(root);
    let source = format!(
        "import os\r\nclass Reader:\r\n    def Shared(self):\r\n        return '{}'\r\n",
        "中é".repeat(600)
    );
    fs::write(root.join("reader.py"), &source).unwrap();
    let index = run_offline(root, &["index"]);
    assert_eq!(index["protocol_version"], 2);
    let status = python_status(root, "disabled");
    assert_eq!(status["data"]["files"], 5);
    assert_eq!(
        status["capabilities"]["languages"],
        index["capabilities"]["languages"]
    );
    for language in ["csharp", "typescript", "python"] {
        assert_eq!(status["data"]["analysis"][language]["status"], "disabled");
    }
    for args in [
        vec!["outline"],
        vec!["find-symbol", "Shared"],
        vec!["find-method", "Shared"],
        vec!["search", "Shared"],
    ] {
        let result = run_offline(root, &args);
        assert_eq!(result["protocol_version"], 2);
        let items = result["data"]["items"].as_array().unwrap();
        assert!(items.iter().any(|item| item["path"] == "reader.py"));
        assert!(items.iter().any(|item| item["path"] == "A.cs"));
        if args[0] != "find-method" {
            assert!(items.iter().any(|item| item["path"] == "a.ts"));
        }
    }
    let hash = ingest::extract::cache::hash_bytes(source.as_bytes());
    let method_start = source.find("def Shared").unwrap();
    let method_end = source.trim_end_matches("\r\n").len();
    for budget in [8000, 600] {
        let result = run_offline(
            root,
            &[
                "context",
                "Shared",
                "--path",
                "reader.py",
                "--budget",
                &budget.to_string(),
            ],
        );
        assert_eq!(result["protocol_version"], 2);
        assert_eq!(
            result["provenance"]["file_hashes"],
            serde_json::json!({"reader.py":hash})
        );
        let items = result["data"]["items"].as_array().unwrap();
        let requested = items.first().expect("context must include Reader.Shared");
        assert_eq!(requested["symbol"]["qualified_name"], "Reader.Shared");
        assert_eq!(requested["reason"], "requested declaration");
        let method = &requested["chunk"];
        assert_eq!(
            result["data"]["matches"],
            serde_json::json!([requested["symbol"]["id"]])
        );
        assert_eq!(method["symbol_id"], requested["symbol"]["id"]);
        assert_eq!(method["range"]["start_byte"], method_start);
        let returned_end = method["range"]["end_byte"].as_u64().unwrap() as usize;
        assert!(serde_json::to_vec(items).unwrap().len().div_ceil(4) <= budget);
        for item in items {
            assert_eq!(item["content_hash"], hash);
            let chunk = &item["chunk"];
            assert_eq!(chunk["path"], "reader.py");
            let start = chunk["range"]["start_byte"].as_u64().unwrap() as usize;
            let end = chunk["range"]["end_byte"].as_u64().unwrap() as usize;
            assert_eq!(chunk["text"], &source[start..end]);
        }
        if budget == 8000 {
            assert_eq!(returned_end, method_end);
            assert_eq!(method["strategy"], "symbol");
            assert!(items
                .iter()
                .any(|item| item["chunk"]["text"] == "import os"));
        } else {
            assert!(method_start < returned_end && returned_end < method_end);
            assert_eq!(method["strategy"], "context_budget_split");
            let omitted_tail = format!("Source tail omitted: bytes {returned_end}..{method_end}");
            assert!(result["data"]["omitted"]
                .as_array()
                .unwrap()
                .iter()
                .any(|omission| omission["chunk_id"] == method["id"]
                    && omission["reason"] == omitted_tail));
        }
    }
    fs::remove_file(root.join("reader.py")).unwrap();
    run_offline(root, &["index"]);
    let after = run_offline(root, &["status"]);
    assert!(after["data"]["analysis"].get("python").is_none());
    assert!(after["capabilities"]["languages"].get("python").is_none());
}

#[test]
fn test_tc_19_python_modes_and_index_failures() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    fs::write(root.join("a.py"), "def f(): pass").unwrap();
    for flags in [
        ["--semantic", "--no-semantic"],
        ["--no-semantic", "--semantic"],
    ] {
        assert_offline_error(root, &["index", flags[0], flags[1]], 2, "INVALID_ARGUMENT");
        assert!(!root.join(".ingest-code/index.sqlite").exists());
    }
    run_offline(root, &["index"]);
    let default = python_status(root, "disabled");
    run_offline(root, &["index", "--no-semantic"]);
    let disabled = python_status(root, "disabled");
    assert_eq!(disabled["data"], default["data"]);
    assert_eq!(disabled["data"]["settings"]["semantic"], false);
    assert_eq!(disabled["diagnostics_total"], 0);
    run_offline(root, &["index", "--semantic"]);
    let unavailable = python_status(root, "unavailable");
    assert_eq!(unavailable["diagnostics_total"], 1);
    assert_eq!(unavailable["diagnostics"][0]["severity"], "warning");
    assert_eq!(unavailable["diagnostics"][0]["language"], "python");
    fs::write(root.join("a.py"), [0xff]).unwrap();
    assert_offline_error(root, &["index"], 1, "CODE_INDEX_ERROR");
}

fn assert_offline_error(root: &Path, args: &[&str], exit: i32, code: &str) {
    let out = offline_output(root, args);
    assert_eq!(out.status.code(), Some(exit));
    let value: Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(value["protocol_version"], 2);
    assert_eq!(value["error"]["code"], code);
    assert!(
        value["error"]["message"]
            .as_str()
            .is_some_and(|message| !message.trim().is_empty()),
        "expected nonempty error.message for {code} from {args:?}, got {value}"
    );
}

fn python_edges(
    root: &Path,
    direction: &str,
    selector: &str,
    expected: &[(&str, &str)],
) -> Vec<Value> {
    syntax_edges(root, direction, selector, expected)
}

fn syntax_edges(
    root: &Path,
    direction: &str,
    selector: &str,
    expected: &[(&str, &str)],
) -> Vec<Value> {
    let response = run_offline(root, &[direction, selector]);
    assert_eq!(response["protocol_version"], 2);
    let edges = response["data"]["items"].as_array().unwrap();
    let kind = match direction {
        "callers" | "callees" => "call",
        "references" => "reference",
        "implementations" => "implementation",
        _ => unreachable!(),
    };
    let sites: Vec<_> = edges
        .iter()
        .map(|edge| {
            assert_eq!(edge["kind"], kind);
            assert_eq!(edge["resolved"], false);
            assert_eq!(edge["reason"], "syntax candidate");
            assert_eq!(edge.get("target_id"), Some(&Value::Null));
            assert_eq!(edge.get("project"), Some(&Value::Null));
            assert!(edge["source_id"].is_string());
            (
                edge["path"].as_str().unwrap(),
                edge["target_name"].as_str().unwrap(),
            )
        })
        .collect();
    assert_eq!(sites, expected, "{direction} {selector}");
    edges.clone()
}

#[test]
fn test_tc_20_python_overload_edges_stay_in_one_file() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    fs::write(
        root.join("a.py"),
        "def helper(): first()\ndef helper(x): second()\ndef use(): helper()",
    )
    .unwrap();
    fs::write(root.join("b.py"), "def helper(): third()").unwrap();
    fs::write(root.join("a.pyi"), "def helper(): ...").unwrap();
    run_offline(root, &["index"]);
    let found = run_offline(root, &["find-symbol", "helper"]);
    let symbols = found["data"]["items"].as_array().unwrap();
    assert_eq!(symbols.len(), 4);
    let all = [("a.py", "first"), ("a.py", "second"), ("b.py", "third")];
    for symbol in symbols {
        let expected = match symbol["path"].as_str().unwrap() {
            "a.py" => &all[..2],
            "b.py" => &all[2..],
            "a.pyi" => &all[..0],
            path => panic!("unexpected helper in {path}"),
        };
        let id = symbol["id"].as_str().unwrap();
        python_edges(root, "callees", id, expected);
        let incoming: &[(&str, &str)] = if symbol["path"] == "a.py" {
            &[("a.py", "helper")]
        } else {
            &[]
        };
        python_edges(root, "callers", id, incoming);
    }
    python_edges(root, "callees", "helper", &all);
    python_edges(
        root,
        "callees",
        symbols[0]["logical_id"].as_str().unwrap(),
        &all,
    );
}

#[test]
fn test_tc_21_python_reverse_queries_are_direct_and_unambiguous() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let source = "class Base: pass
class Child(Base): pass
class Other(Child): pass
class A:
    def act(self): pass
class B:
    def act(self): pass
def factory(): pass
def use():
    factory()()
    obj.factory()
    foreign()
    act()
    return Base, obj.Base";
    fs::write(root.join("a.py"), source).unwrap();
    fs::write(root.join("b.py"), "def foreign(): pass").unwrap();
    run_offline(root, &["index"]);
    python_edges(root, "implementations", "Base", &[("a.py", "Base")]);
    python_edges(root, "references", "Base", &[("a.py", "Base")]);
    python_edges(root, "callers", "factory", &[("a.py", "factory")]);
    for name in ["act", "A.act", "foreign"] {
        python_edges(root, "callers", name, &[]);
    }
    let outgoing = python_edges(
        root,
        "callees",
        "use",
        &[
            ("a.py", "factory()"),
            ("a.py", "factory"),
            ("a.py", "obj.factory"),
            ("a.py", "foreign"),
            ("a.py", "act"),
        ],
    );
    for edge in &outgoing[..2] {
        let start = edge["range"]["start_byte"].as_u64().unwrap() as usize;
        let end = edge["range"]["end_byte"].as_u64().unwrap() as usize;
        assert_eq!(start, source.find("factory()()").unwrap());
        assert_eq!(
            &source[start..end],
            format!("{}()", edge["target_name"].as_str().unwrap())
        );
    }
    let context = run_offline(root, &["context", "factory", "--related"]);
    assert_eq!(context["data"]["items"].as_array().unwrap().len(), 1);
}

#[test]
fn test_tc_22_python_metadata_is_selected_before_sampling() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    fs::write(
        root.join("a.py"),
        format!(
            "def broken(: pass\ndef noise():\n{}",
            "    missing()\n".repeat(105)
        ),
    )
    .unwrap();
    let source = "def broken(: pass\ndef chosen(): return unique()";
    fs::write(root.join("z.py"), source).unwrap();
    let index = run_offline(root, &["index"]);
    let selection = run_offline(root, &["find-symbol", "chosen"]);
    for (response, diagnostics, selected, sample) in [(&index, 2, 106, 100), (&selection, 1, 1, 1)]
    {
        assert_eq!(response["protocol_version"], 2);
        assert_eq!(response["diagnostics_total"], 2);
        assert_eq!(response["diagnostics_selected_total"], diagnostics);
        assert_eq!(
            response["diagnostics"].as_array().unwrap().len(),
            diagnostics
        );
        assert_eq!(response["unresolved_relationships_total"], 106);
        assert_eq!(
            response["unresolved_relationships_selected_total"],
            selected
        );
        assert_eq!(
            response["unresolved_relationships"]
                .as_array()
                .unwrap()
                .len(),
            sample
        );
        for field in [
            "projects",
            "semantic_declarations",
            "diagnostics",
            "unresolved_relationships",
        ] {
            for entry in response[field].as_array().unwrap() {
                assert_eq!(entry["language"], "python");
                assert!(entry["path"].is_string());
                assert!(entry.get("entry").is_none());
            }
        }
        assert_eq!(response["projects"], serde_json::json!([]));
        assert_eq!(response["semantic_declarations"], serde_json::json!([]));
    }
    assert_eq!(selection["diagnostics"][0]["path"], "z.py");
    assert_eq!(selection["unresolved_relationships"][0]["path"], "z.py");
    assert_eq!(
        selection["unresolved_relationships"][0]["target_name"],
        "unique"
    );
    assert_eq!(
        selection["provenance"]["file_hashes"],
        serde_json::json!({"z.py":ingest::extract::cache::hash_bytes(source.as_bytes())})
    );
}

fn offline_v2(root: &Path, args: &[&str]) -> Value {
    let response = run_offline(root, args);
    assert_eq!(response["protocol_version"], 2);
    response
}

fn byte_slice<'a>(source: &'a str, range: &Value) -> &'a str {
    let offset = |key: &str| usize::try_from(range[key].as_u64().unwrap()).unwrap();
    &source[offset("start_byte")..offset("end_byte")]
}

#[test]
fn test_tc_43_four_language_navigation() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    mixed_repository(root);
    fs::write(root.join("reader.py"), "def Shared(): pass").unwrap();
    fs::create_dir_all(root.join("src/code")).unwrap();
    fs::write(root.join("src/lib.rs"), "pub mod code;").unwrap();
    fs::write(root.join("src/code/mod.rs"), "mod query;").unwrap();
    let path = "src/code/query.rs";
    let import = "use std::path::Path;";
    let method = format!(
        "fn Shared(&self) {{\r\n        {import}\r\n        Path::new(\"{}\");\r\n    }}",
        "中é".repeat(700)
    );
    let source = format!("\u{feff}struct Reader;\r\nimpl Reader {{\r\n    {method}\r\n}}\r\n");
    fs::write(root.join(path), &source).unwrap();
    let hash = ingest::extract::cache::hash_bytes(source.as_bytes());
    let index = offline_v2(root, &["index"]);
    let status = syntax_status(root, "rust", "disabled");
    let languages = &status["capabilities"]["languages"];
    assert_eq!(languages, &index["capabilities"]["languages"]);
    assert_eq!(languages.as_object().unwrap().len(), 4);
    for lang in ["csharp", "typescript", "python", "rust"] {
        assert_eq!(languages[lang]["semantic_status"], "disabled");
        assert_eq!(status["data"]["analysis"][lang]["status"], "disabled");
    }
    let found = offline_v2(root, &["find-symbol", "Shared"]);
    let symbols = found["data"]["items"].as_array().unwrap();
    assert_eq!(symbols.len(), 4);
    for expected in ["A.cs", "a.ts", "reader.py", path] {
        assert!(symbols.iter().any(|s| s["path"] == expected));
    }
    let symbol = symbols.iter().find(|s| s["path"] == path).unwrap();
    assert_eq!(symbol["language"], "rust");
    assert_eq!(symbol["qualified_name"], "impl<Reader>::Shared");
    assert_eq!(byte_slice(&source, &symbol["source_range"]), method);
    let outline = offline_v2(root, &["outline", "--path", path, "--limit", "1"]);
    assert_eq!(outline["data"]["total"], 2);
    assert_eq!(outline["data"]["next_offset"], 1);
    assert_eq!(outline["data"]["items"][0]["name"], "Reader");
    for args in [
        vec!["outline", "--path", path, "--limit", "1", "--offset", "1"],
        vec!["find-method", "Shared", "--path", path],
        vec!["search", "Shared", "--path", path],
    ] {
        let result = offline_v2(root, &args);
        assert_eq!(
            result["provenance"]["file_hashes"],
            serde_json::json!({(path):hash})
        );
        let page = &result["data"];
        assert_eq!(page["next_offset"], Value::Null);
        let items = page["items"].as_array().unwrap();
        assert_eq!(items.len(), 1);
        if args[0] == "search" {
            let hit = &items[0];
            assert_eq!(hit["path"], path);
            assert_eq!(hit["content_hash"], hash);
            assert_eq!(byte_slice(&source, &hit["match_range"]), "Shared");
            assert_eq!(byte_slice(&source, &hit["range"]), hit["text"]);
        } else {
            assert_eq!(&items[0], symbol);
        }
    }
    for budget in [8000, 600] {
        let context = offline_v2(
            root,
            &[
                "context",
                "Shared",
                "--path",
                path,
                "--budget",
                &budget.to_string(),
            ],
        );
        assert_eq!(
            context["provenance"]["file_hashes"],
            serde_json::json!({(path):hash})
        );
        let items = context["data"]["items"].as_array().unwrap();
        assert!(serde_json::to_vec(items).unwrap().len().div_ceil(4) <= budget);
        for item in items {
            assert_eq!(item["content_hash"], hash);
            let chunk = &item["chunk"];
            assert_eq!(chunk["path"], path);
            assert_eq!(byte_slice(&source, &chunk["range"]), chunk["text"]);
        }
        let requested = &items[0]["chunk"];
        assert_eq!(requested["symbol_id"], symbol["id"]);
        assert_eq!(
            requested["range"]["start_byte"],
            source.find(&method).unwrap()
        );
        if budget == 8000 {
            assert_eq!(requested["text"], method);
            assert!(items
                .iter()
                .any(|i| i["chunk"]["text"] == import && i["chunk"]["symbol_id"].is_null()));
        } else {
            assert_eq!(requested["strategy"], "context_budget_split");
            let end = requested["range"]["end_byte"].as_u64().unwrap();
            let full_end = symbol["source_range"]["end_byte"].as_u64().unwrap();
            assert!(end < full_end);
            assert!(context["data"]["omitted"]
                .as_array()
                .unwrap()
                .iter()
                .any(|o| o["chunk_id"] == requested["id"]
                    && o["reason"] == format!("Source tail omitted: bytes {end}..{full_end}")));
        }
    }
    for file in [path, "src/code/mod.rs", "src/lib.rs"] {
        fs::remove_file(root.join(file)).unwrap();
    }
    offline_v2(root, &["index"]);
    let after = offline_v2(root, &["status"]);
    assert!(after["data"]["analysis"].get("rust").is_none());
    assert!(after["capabilities"]["languages"].get("rust").is_none());
}

#[test]
fn test_tc_44_rust_modes_and_errors() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    for args in [vec!["--help"], vec!["index", "--help"]] {
        let out = offline_output(root, &args);
        assert!(out.status.success());
        let help = String::from_utf8(out.stdout).unwrap();
        assert!(help.contains("Rust"));
        if args[0] == "index" {
            assert!(help.contains("Python and Rust remain syntax-only"));
        }
    }
    fs::write(root.join("a.rs"), "fn run() {}").unwrap();
    for flags in [
        ["--semantic", "--no-semantic"],
        ["--no-semantic", "--semantic"],
    ] {
        assert_offline_error(root, &["index", flags[0], flags[1]], 2, "INVALID_ARGUMENT");
        assert!(!root.join(".ingest-code").exists());
    }
    for args in [vec!["index"], vec!["index", "--no-semantic"]] {
        offline_v2(root, &args);
        let status = syntax_status(root, "rust", "disabled");
        assert_eq!(status["data"]["settings"]["semantic"], false);
        assert_eq!(status["diagnostics_total"], 0);
    }
    offline_v2(root, &["index", "--semantic"]);
    let status = syntax_status(root, "rust", "unavailable");
    assert_eq!(status["diagnostics_total"], 1);
    let warning = &status["diagnostics"][0];
    assert_eq!(warning["language"], "rust");
    assert_eq!(warning["severity"], "warning");
    assert_eq!(warning["origin"], "rust-adapter");
    assert_eq!(
        offline_v2(root, &["find-symbol", "run"])["data"]["items"][0]["path"],
        "a.rs"
    );
    fs::write(root.join("a.rs"), [0xff]).unwrap();
    assert_offline_error(root, &["index"], 1, "CODE_INDEX_ERROR");
}

#[test]
fn test_tc_45_rust_widens_cfg_variants_within_each_path() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    fs::write(root.join("a.rs"), "#[cfg(unix)] fn run(){ first(); }\n#[cfg(windows)] fn run(){ second(); }\nfn caller(){ run(); }").unwrap();
    fs::write(root.join("b.rs"), "fn run(){ third(); }").unwrap();
    offline_v2(root, &["index"]);
    let found = offline_v2(root, &["find-symbol", "run"]);
    let symbols = found["data"]["items"].as_array().unwrap();
    assert_eq!(symbols.len(), 3);
    let all = [("a.rs", "first"), ("a.rs", "second"), ("b.rs", "third")];
    let union = syntax_edges(root, "callees", "run", &all);
    for (symbol, edge) in symbols.iter().zip(&union) {
        assert_eq!(symbol["logical_id"], symbols[0]["logical_id"]);
        assert_eq!(edge["source_id"], symbol["id"]);
        let id = symbol["id"].as_str().unwrap();
        if symbol["path"] == "a.rs" {
            assert_eq!(syntax_edges(root, "callees", id, &all[..2]), union[..2]);
            syntax_edges(root, "callers", id, &[("a.rs", "run")]);
        } else {
            assert_eq!(syntax_edges(root, "callees", id, &all[2..]), union[2..]);
            syntax_edges(root, "callers", id, &[]);
        }
    }
}

#[test]
fn test_tc_46_rust_direct_candidates_and_nested_calls() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let source = "trait B {} trait A: B {} trait C: A {} struct Foo; impl B for Foo {}
fn factory() {} fn caller(){ let _ = factory; factory()(); }";
    fs::write(root.join("a.rs"), source).unwrap();
    offline_v2(root, &["index"]);
    let outline = offline_v2(root, &["outline"]);
    let id = |name: &str| {
        &outline["data"]["items"]
            .as_array()
            .unwrap()
            .iter()
            .find(|s| s["name"] == name)
            .unwrap()["id"]
    };
    let outgoing = syntax_edges(
        root,
        "callees",
        "caller",
        &[("a.rs", "factory()"), ("a.rs", "factory")],
    );
    for (edge, call) in outgoing.iter().zip(["factory()()", "factory()"]) {
        assert_eq!(&edge["source_id"], id("caller"));
        assert_eq!(
            edge["range"]["start_byte"],
            source.find("factory()()").unwrap()
        );
        assert_eq!(byte_slice(source, &edge["range"]), call);
    }
    assert_eq!(
        syntax_edges(root, "callers", "factory", &[("a.rs", "factory")]),
        outgoing[1..]
    );
    let reads = syntax_edges(root, "references", "factory", &[("a.rs", "factory")]);
    assert_eq!(&reads[0]["source_id"], id("caller"));
    assert_eq!(byte_slice(source, &reads[0]["range"]), "factory");
    let base = syntax_edges(
        root,
        "implementations",
        "B",
        &[("a.rs", "B"), ("a.rs", "B")],
    );
    assert_eq!(&base[0]["source_id"], id("A"));
    assert_eq!(&base[1]["source_id"], id("Foo"));
    let derived = syntax_edges(root, "implementations", "A", &[("a.rs", "A")]);
    assert_eq!(&derived[0]["source_id"], id("C"));
}

#[test]
fn test_tc_47_rust_rejects_ambiguous_and_nonlocal_targets() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    fs::write(root.join("a.rs"),"trait A { fn act(); } trait B { fn act(); }
fn run() {} fn local() {}
fn caller(){ act(); other::run(); obj.run(); foreign(); local(); let _ = (act, other::run, foreign); }").unwrap();
    fs::write(root.join("b.rs"), "fn foreign() {}").unwrap();
    offline_v2(root, &["index"]);
    let methods = offline_v2(root, &["find-method", "act"]);
    assert_eq!(methods["data"]["total"], 2);
    for direction in ["callers", "references"] {
        for name in ["act", "A::act", "B::act", "run", "foreign"] {
            syntax_edges(root, direction, name, &[]);
        }
        for method in methods["data"]["items"].as_array().unwrap() {
            syntax_edges(root, direction, method["id"].as_str().unwrap(), &[]);
        }
    }
    syntax_edges(
        root,
        "callees",
        "caller",
        &[
            ("a.rs", "act"),
            ("a.rs", "other::run"),
            ("a.rs", "obj.run"),
            ("a.rs", "foreign"),
            ("a.rs", "local"),
        ],
    );
    syntax_edges(root, "callers", "local", &[("a.rs", "local")]);
    for name in ["caller", "local"] {
        let context = offline_v2(root, &["context", name, "--related"]);
        let items = context["data"]["items"].as_array().unwrap();
        assert_eq!(items.len(), 1);
        assert_eq!(items[0]["symbol"]["name"], name);
    }
}

#[test]
fn test_tc_48_rust_selection_precedes_sampling() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    fs::write(
        root.join("a.rs"),
        format!("fn noise() {{ {} }}", "missing();".repeat(101)),
    )
    .unwrap();
    fs::write(root.join("broken.rs"), "fn broken( {").unwrap();
    let source = "fn chosen() { unique(); }";
    fs::write(root.join("z.rs"), source).unwrap();
    let index = offline_v2(root, &["index"]);
    let selection = offline_v2(root, &["find-symbol", "chosen"]);
    for (response, total, sample) in [(&index, 102, 100), (&selection, 1, 1)] {
        assert_eq!(response["unresolved_relationships_total"], 102);
        assert_eq!(response["unresolved_relationships_selected_total"], total);
        let edges = response["unresolved_relationships"].as_array().unwrap();
        assert_eq!(edges.len(), sample);
        assert!(edges.iter().all(|e| e["kind"] == "call"));
        for field in [
            "projects",
            "semantic_declarations",
            "diagnostics",
            "unresolved_relationships",
        ] {
            for item in response[field].as_array().unwrap() {
                assert_eq!(item["language"], "rust");
                assert!(item["path"].is_string());
                assert!(item.get("entry").is_none());
            }
        }
        assert_eq!(response["projects"], serde_json::json!([]));
        assert_eq!(response["semantic_declarations"], serde_json::json!([]));
        assert_eq!(response["diagnostics_total"], 1);
    }
    assert_eq!(index["diagnostics_selected_total"], 1);
    assert_eq!(index["diagnostics"][0]["path"], "broken.rs");
    assert_eq!(selection["diagnostics_selected_total"], 0);
    assert_eq!(selection["diagnostics"], serde_json::json!([]));
    assert!(index["unresolved_relationships"]
        .as_array()
        .unwrap()
        .iter()
        .all(|e| e["path"] == "a.rs" && e["target_name"] == "missing"));
    let call = &selection["unresolved_relationships"][0];
    assert_eq!(call["path"], "z.rs");
    assert_eq!(call["target_name"], "unique");
    assert_eq!(call["source_id"], selection["data"]["items"][0]["id"]);
    assert_eq!(byte_slice(source, &call["range"]), "unique()");
}
