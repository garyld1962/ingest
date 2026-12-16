//! Versioned adapter boundary; syntax indexing does not depend on .NET availability.
//!
//! Each supported compiler runs in a separate helper process: the C#
//! helper (`IngestCode.Roslyn`) is started with `dotnet <dll>` and the
//! TypeScript helper with `node <path>`. Each reads one JSON request with a
//! `protocol_version` on stdin and writes one JSON response on stdout, and
//! each run is sent only its own Language's Source Files. Keeping the
//! compilers out of process means syntax lookup needs no .NET or Node.js
//! runtime, and a helper problem can only reduce that Language's semantic
//! coverage. See
//! docs/decisions/ingest-code-typescript-m1/0003-out-of-process-helper-protocol.md.
//!
//! Failure modes: a missing helper, launch failure, timeout, non-zero exit,
//! oversized or malformed response, protocol mismatch, or a response that
//! names unknown symbols or invalid ranges all become a [`SemanticAnalysis`]
//! with status `unavailable` and one warning diagnostic, never an index error.
//! The syntax index is still committed, so lookup keeps working.
//!
//! Limits: the helper is killed after
//! [`IndexSettings::semantic_timeout_seconds`], stdout is capped at 64 MiB and
//! stderr at 1 MiB. Helper stderr is drained but never shown, because it can
//! contain the analysed repository's MSBuild output.
//!
//! Serves FR-3, FR-9 and FR-10.
use super::model::*;
use serde::Serialize;
use std::path::Path;
use std::process::Stdio;
use tokio::io::{AsyncReadExt, AsyncWriteExt};

/// Fingerprints the helper of `language` at `helper`.
///
/// C# uses [`helper_fingerprint`]. TypeScript hashes the helper entry file
/// only, as the plan's TypeScript fingerprint decision states; Milestone 3 may
/// widen it. Python has no adapter, so even a configured path is ignored.
/// Returns `None` when the files cannot be read. Serves FR-10.
pub fn language_fingerprint(language: Language, helper: &str) -> Option<String> {
    match language {
        Language::Python => None,
        Language::Csharp => helper_fingerprint(helper),
        Language::Typescript => Some(crate::extract::cache::hash_bytes(
            &std::fs::read(helper).ok()?,
        )),
    }
}

/// Track the helper, Roslyn dependencies and available SDKs, not just the entry DLL.
///
/// Hashes the helper DLL, the `Microsoft.CodeAnalysis*` and
/// `Microsoft.Build.Locator` assemblies beside it, its `.deps.json` and
/// `.runtimeconfig.json`, and the output of `dotnet --list-sdks`. A change to
/// any of them can change analysis results, so a new fingerprint makes the
/// next semantic index run refresh all relationships and marks the stored
/// snapshot stale. The hash detects version changes; it is not a dependency
/// integrity check.
///
/// Returns `None` when the helper or one of those files cannot be read.
/// [`super::index::freshness`] reports a helper problem only when the
/// fingerprint differs from the stored one, so a helper that was unreadable
/// both at index time and now is not reported. Serves FR-10.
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

/// The Helper Protocol request written to the helper's stdin.
///
/// Fields borrow from [`IndexSettings`] and the parsed files, so building the
/// request copies no source text. The helper reads the files itself from
/// `root`. See
/// docs/decisions/ingest-code-typescript-m1/0003-out-of-process-helper-protocol.md.
/// Serves FR-9.
#[derive(Serialize)]
struct Request<'a> {
    /// Must equal [`HELPER_PROTOCOL_VERSION`]; the helper answers `unavailable` to
    /// any other version.
    protocol_version: u32,
    /// Canonical repository root the helper loads projects from.
    root: String,
    /// Project path relative to `root` for this request's Language (a C#
    /// project or solution, or a `tsconfig.json`), or `None` to let the
    /// helper discover projects.
    project: Option<&'a String>,
    /// MSBuild configuration, such as `Debug`. Sent unchanged to the
    /// TypeScript helper, which ignores it.
    configuration: &'a str,
    /// One target framework to select in a multi-target project. Sent
    /// unchanged to the TypeScript helper, which ignores it.
    target_framework: &'a Option<String>,
    /// The indexed files and the syntax symbols the helper may bind to.
    files: Vec<FileRequest<'a>>,
}
/// One indexed file in a [`Request`].
///
/// The helper must answer only with ids from `symbols`, which lets
/// [`validate_response`] reject anything that does not match the syntax index.
/// Serves FR-9.
#[derive(Serialize)]
struct FileRequest<'a> {
    /// Repository-relative path with `/` separators.
    path: &'a str,
    /// SHA-256 hash of the bytes the symbols were parsed from.
    content_hash: &'a str,
    /// Syntax symbols for this file, with their ids and source ranges.
    symbols: &'a [Symbol],
}

/// Builds the Helper Protocol request for the helper of `language` from the
/// Source Files in `files` that belong to that Language.
///
/// Files of another Language are left out here rather than by the caller, so
/// a helper can never be sent a file it cannot bind. The request carries
/// [`HELPER_PROTOCOL_VERSION`] and the project configured for `language`.
/// Serves FR-3 and FR-9.
pub fn helper_request(
    root: &Path,
    settings: &IndexSettings,
    language: Language,
    files: &[ParsedFile],
) -> serde_json::Value {
    serde_json::to_value(request(
        root,
        settings,
        language,
        &own_files(language, files),
    ))
    .expect("a request of strings and numbers always serializes")
}
/// Returns copies of the files in `files` whose path belongs to `language`.
fn own_files(language: Language, files: &[ParsedFile]) -> Vec<ParsedFile> {
    files
        .iter()
        .filter(|f| Language::from_path(&f.path) == Some(language))
        .cloned()
        .collect()
}
/// Builds the [`Request`] for `language` over `files`, which are already
/// limited to that Language.
fn request<'a>(
    root: &Path,
    settings: &'a IndexSettings,
    language: Language,
    files: &'a [ParsedFile],
) -> Request<'a> {
    Request {
        protocol_version: HELPER_PROTOCOL_VERSION,
        root: root.to_string_lossy().into(),
        project: settings.projects.get(&language),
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
    }
}

/// Runs the semantic analysis of `language` over that Language's files in
/// `files` and always returns a result, never an error.
///
/// Any failure in [`invoke`] becomes status `unavailable` with one warning
/// diagnostic that carries the cause. Semantic analysis is optional
/// enrichment, so a missing toolchain, a timeout or a broken helper must not
/// cost the user the syntax index they asked for, and one Language's failure
/// does not touch the other's analysis. The diagnostic's `origin` is
/// `roslyn-adapter` for C# and `typescript-adapter` for TypeScript, so a
/// caller can tell which helper failed. The index layer also retries an
/// `unavailable` result on the next update. See
/// docs/decisions/ingest-code-typescript-m1/0003-out-of-process-helper-protocol.md.
/// Serves FR-3, FR-9 and FR-10.
pub async fn analyze(
    root: &Path,
    settings: &IndexSettings,
    language: Language,
    files: &[ParsedFile],
) -> SemanticAnalysis {
    match invoke(root, settings, language, files).await {
        Ok(s) => s,
        Err(e) => SemanticAnalysis {
            protocol_version: HELPER_PROTOCOL_VERSION,
            status: "unavailable".into(),
            diagnostics: vec![Diagnostic {
                path: None,
                range: None,
                severity: "warning".into(),
                message: format!("Semantic analysis unavailable: {e:#}"),
                origin: match language {
                    Language::Csharp => "roslyn-adapter",
                    Language::Typescript => "typescript-adapter",
                    Language::Python => "python-adapter",
                }
                .into(),
            }],
            ..Default::default()
        },
    }
}
/// Launches the helper of `language`, exchanges one request and response,
/// and validates the result.
///
/// The C# helper is started as `dotnet <dll>` and the TypeScript helper as
/// `node <path>`; both get the same exchange and limits below. stdin, stdout
/// and stderr are serviced concurrently, because writing the
/// whole request before reading would deadlock once the helper fills a pipe
/// buffer. stdout is read up to one byte past 64 MiB so an oversized response
/// is detected without reading the rest of it, and stderr is bounded at
/// 1 MiB and discarded. The whole exchange runs under
/// [`IndexSettings::semantic_timeout_seconds`]; on timeout the process is
/// killed, and `kill_on_drop` covers every other early return. The response
/// is validated against that Language's files only.
///
/// # Errors
///
/// Returns an error when no helper is configured or found, the runtime cannot
/// be launched, the exchange times out, the helper exits non-zero, or the
/// response is too large, not valid JSON, or fails [`validate_response`].
/// [`analyze`] turns every such error into `unavailable`. Serves FR-3 and FR-9.
async fn invoke(
    root: &Path,
    settings: &IndexSettings,
    language: Language,
    files: &[ParsedFile],
) -> anyhow::Result<SemanticAnalysis> {
    use anyhow::{bail, ensure, Context};
    let (runtime, flag, name) = match language {
        Language::Csharp => (
            "dotnet",
            "--csharp-helper <IngestCode.Roslyn.dll>",
            "Roslyn",
        ),
        Language::Typescript => ("node", "--ts-helper <helper.mjs>", "TypeScript"),
        Language::Python => bail!("Python has no semantic adapter"),
    };
    let helper = settings
        .helpers
        .get(&language)
        .with_context(|| format!("Pass {flag} for semantic analysis"))?;
    let helper = Path::new(helper)
        .canonicalize()
        .with_context(|| format!("Cannot locate {name} helper"))?;
    let files = own_files(language, files);
    let request = serde_json::to_vec(&request(root, settings, language, &files))?;
    let mut command = tokio::process::Command::new(runtime);
    command
        .arg(helper)
        .current_dir(root)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .kill_on_drop(true);
    let mut process = command
        .spawn()
        .with_context(|| format!("Cannot launch {runtime}"))?;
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
        ensure!(exit.success(), "{name} helper exited with {exit}");
        let response: SemanticAnalysis = serde_json::from_slice(&output)
            .with_context(|| format!("Invalid {name} JSON response"))?;
        validate_response(&response, &files)?;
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
                "{name} analysis timed out after {} seconds",
                settings.semantic_timeout_seconds
            );
        }
    }
}

/// Checks that a helper response is consistent with the syntax index before
/// it is stored.
///
/// The helper is a separate program, so its output is treated as untrusted.
/// The protocol version and status must be known; every declaration and
/// relationship must name symbol ids from `files`; and every non-call and
/// relationship range must lie inside an indexed file, on UTF-8 character
/// boundaries, with lines and columns that match the indexed bytes exactly.
/// This keeps a stale or faulty helper from storing ranges that would slice
/// the wrong source. See
/// docs/decisions/ingest-code-typescript-m1/0003-out-of-process-helper-protocol.md.
///
/// # Errors
///
/// Returns an error naming the first check that fails. Serves FR-9 and FR-10.
pub fn validate_response(response: &SemanticAnalysis, files: &[ParsedFile]) -> anyhow::Result<()> {
    use anyhow::{ensure, Context};
    ensure!(
        response.protocol_version == HELPER_PROTOCOL_VERSION,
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
