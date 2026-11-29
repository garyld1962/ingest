//! Versioned adapter boundary; syntax indexing does not depend on .NET availability.
use super::model::*;
use serde::Serialize;
use std::path::Path;
use std::process::Stdio;
use tokio::io::{AsyncReadExt, AsyncWriteExt};

/// Track the helper, Roslyn dependencies and available SDKs, not just the entry DLL.
pub fn helper_fingerprint(helper: &str) -> Option<String> {
    use crate::extract::cache::hash_bytes;
    let path = Path::new(helper);
    let parent = path.parent()?;
    let mut hashes = std::collections::BTreeMap::new();
    hashes.insert("entry".to_string(), hash_bytes(&std::fs::read(path).ok()?));
    let stem = path.file_stem()?.to_string_lossy();
    for entry in std::fs::read_dir(parent).ok()? {
        let entry = entry.ok()?;
        let name = entry.file_name().to_string_lossy().to_string();
        if name.starts_with("Microsoft.CodeAnalysis") && name.ends_with(".dll")
            || name == "Microsoft.Build.Locator.dll"
            || name == format!("{stem}.deps.json")
            || name == format!("{stem}.runtimeconfig.json")
        {
            hashes.insert(name, hash_bytes(&std::fs::read(entry.path()).ok()?));
        }
    }
    if let Ok(sdks) = std::process::Command::new("dotnet")
        .arg("--list-sdks")
        .output()
    {
        hashes.insert("sdk_inventory".into(), hash_bytes(&sdks.stdout));
    }
    Some(hash_bytes(&serde_json::to_vec(&hashes).ok()?))
}

#[derive(Serialize)]
struct Request<'a> {
    protocol_version: u32,
    root: String,
    project: &'a Option<String>,
    configuration: &'a str,
    target_framework: &'a Option<String>,
    files: Vec<FileRequest<'a>>,
}
#[derive(Serialize)]
struct FileRequest<'a> {
    path: &'a str,
    content_hash: &'a str,
    symbols: &'a [Symbol],
}

pub async fn analyze(
    root: &Path,
    settings: &IndexSettings,
    files: &[ParsedFile],
) -> SemanticAnalysis {
    match invoke(root, settings, files).await {
        Ok(s) => s,
        Err(e) => SemanticAnalysis {
            protocol_version: PROTOCOL_VERSION,
            status: "unavailable".into(),
            diagnostics: vec![Diagnostic {
                path: None,
                range: None,
                severity: "warning".into(),
                message: format!("Semantic analysis unavailable: {e:#}"),
                origin: "roslyn-adapter".into(),
            }],
            ..Default::default()
        },
    }
}
async fn invoke(
    root: &Path,
    settings: &IndexSettings,
    files: &[ParsedFile],
) -> anyhow::Result<SemanticAnalysis> {
    use anyhow::{bail, ensure, Context};
    let helper = settings
        .helper
        .as_ref()
        .context("Pass --helper <IngestCode.Roslyn.dll> for semantic analysis")?;
    let helper = Path::new(helper)
        .canonicalize()
        .context("Cannot locate Roslyn helper")?;
    let request = serde_json::to_vec(&Request {
        protocol_version: PROTOCOL_VERSION,
        root: root.to_string_lossy().into(),
        project: &settings.project,
        configuration: &settings.configuration,
        target_framework: &settings.target_framework,
        files: files
            .iter()
            .map(|f| FileRequest {
                path: &f.path,
                content_hash: &f.content_hash,
                symbols: &f.symbols,
            })
            .collect(),
    })?;
    let mut command = tokio::process::Command::new("dotnet");
    command
        .arg(helper)
        .current_dir(root)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .kill_on_drop(true);
    let mut process = command.spawn().context("Cannot launch dotnet")?;
    let mut input = process.stdin.take().unwrap();
    let stdout = process.stdout.take().unwrap();
    let stderr = process.stderr.take().unwrap();
    let task = async {
        let write = async {
            input.write_all(&request).await?;
            input.shutdown().await?;
            drop(input);
            Ok::<_, std::io::Error>(())
        };
        // Bound protocol output. Reading in parallel avoids pipe-buffer deadlocks.
        let read = async {
            let mut output = vec![];
            stdout
                .take(64 * 1024 * 1024 + 1)
                .read_to_end(&mut output)
                .await?;
            Ok::<_, std::io::Error>(output)
        };
        let errors = async {
            let mut output = vec![];
            stderr
                .take(1024 * 1024 + 1)
                .read_to_end(&mut output)
                .await?;
            Ok::<_, std::io::Error>(output)
        };
        let (_, output, _errors) = tokio::try_join!(write, read, errors)?;
        ensure!(
            output.len() <= 64 * 1024 * 1024,
            "Helper response exceeds 64 MiB"
        );
        let exit = process.wait().await?;
        // Never replay helper stderr: it can contain repository MSBuild output.
        ensure!(exit.success(), "Roslyn helper exited with {exit}");
        let response: SemanticAnalysis =
            serde_json::from_slice(&output).context("Invalid Roslyn JSON response")?;
        validate_response(&response, files)?;
        Ok(response)
    };
    match tokio::time::timeout(
        std::time::Duration::from_secs(settings.semantic_timeout_seconds),
        task,
    )
    .await
    {
        Ok(result) => result,
        Err(_) => {
            let _ = process.kill().await;
            bail!(
                "Roslyn analysis timed out after {} seconds",
                settings.semantic_timeout_seconds
            );
        }
    }
}

pub fn validate_response(response: &SemanticAnalysis, files: &[ParsedFile]) -> anyhow::Result<()> {
    use anyhow::{ensure, Context};
    ensure!(
        response.protocol_version == PROTOCOL_VERSION,
        "Unsupported Roslyn protocol version"
    );
    ensure!(
        matches!(
            response.status.as_str(),
            "complete" | "incomplete" | "unavailable"
        ),
        "Invalid semantic status"
    );
    let ids: std::collections::BTreeSet<_> = files
        .iter()
        .flat_map(|f| f.symbols.iter().map(|s| s.id.as_str()))
        .collect();
    for declaration in &response.declarations {
        ensure!(
            ids.contains(declaration.symbol_id.as_str()),
            "Helper returned an unknown declaration ID"
        );
    }
    for non_call in &response.non_call_ranges {
        let source = files
            .iter()
            .find(|f| f.path == non_call.path)
            .context("Helper returned a non-call outside indexed source")?;
        let range = &non_call.range;
        ensure!(
            range.start_byte <= range.end_byte
                && range.end_byte <= source.source.len()
                && source.source.is_char_boundary(range.start_byte)
                && source.source.is_char_boundary(range.end_byte),
            "Helper returned an invalid non-call source range"
        );
        ensure!(
            *range == SourceRange::new(&source.source, range.start_byte, range.end_byte),
            "Helper non-call coordinates do not match indexed bytes"
        );
    }
    for edge in &response.relationships {
        ensure!(
            edge.source_id.as_deref().is_none_or(|id| ids.contains(id))
                && edge.target_id.as_deref().is_none_or(|id| ids.contains(id)),
            "Helper returned an unknown relationship ID"
        );
        let source = files
            .iter()
            .find(|f| f.path == edge.path)
            .map(|f| f.source.as_str());
        ensure!(
            source.is_some(),
            "Helper returned a relationship outside indexed source"
        );
        let source = source.unwrap();
        let range = &edge.range;
        ensure!(
            range.start_byte <= range.end_byte
                && range.end_byte <= source.len()
                && source.is_char_boundary(range.start_byte)
                && source.is_char_boundary(range.end_byte),
            "Helper returned an invalid source range"
        );
        ensure!(
            *range == SourceRange::new(source, range.start_byte, range.end_byte),
            "Helper source coordinates do not match indexed bytes"
        );
        ensure!(
            matches!(edge.kind.as_str(), "call" | "reference" | "implementation"),
            "Helper returned an unsupported relationship kind"
        );
    }
    Ok(())
}
