//! Map-reduce strategy: extract per chunk, merge per question, verify.
//!
//! [inferred] Chosen when the corpus is too large to pack and every chunk
//! must be read, unlike RAG which reads only similar chunks. Failures are
//! isolated per chunk and per question so a long run still returns an
//! answer for every question. Serves FR-1 (document-pipeline behaviour
//! this work keeps unchanged) and FR-2.

use anyhow::Result;

use crate::config::Config;
use crate::llm::LlmProvider;
use crate::provenance::{Answer, Confidence, CoverageSummary, IngestResult, PartialAnswer};
use crate::tokens;
use crate::walk::Document;

/// Map-reduce: chunk corpus, extract per question, merge, verify.
/// Builds LLM provider from config.
///
/// [inferred] A thin wrapper so the pipeline itself lives in
/// [`execute_with`], where tests inject a mock provider.
pub async fn execute(
    corpus: &[Document],
    questions: &[String],
    cfg: &Config,
    max_chunk_tokens: usize,
) -> Result<IngestResult> {
    let (_, llm) = crate::llm::create_providers(cfg)?;
    execute_with(corpus, questions, llm.as_ref(), max_chunk_tokens).await
}

/// Map-reduce with an injected LLM provider. Used by `execute` and by tests.
/// Per-chunk extraction failures are logged and skipped; per-question merge
/// and verification failures become GAP answers with an error note.
///
/// [inferred] Chunks are processed one at a time rather than concurrently,
/// which keeps load on a local model predictable and log output ordered.
/// GAP answers skip verification because there is nothing to check.
pub async fn execute_with(
    corpus: &[Document],
    questions: &[String],
    llm: &dyn LlmProvider,
    max_chunk_tokens: usize,
) -> Result<IngestResult> {
    let total_tokens = tokens::approx_corpus_tokens(corpus);

    if questions.is_empty() {
        anyhow::bail!("Map-reduce requires questions to extract against");
    }

    // Phase 1: Chunk the corpus
    let chunks = build_chunks(corpus, max_chunk_tokens);
    eprintln!("Split corpus into {} chunks", chunks.len());

    // Phase 2: Map — extract partial answers from each chunk. Per-chunk
    // failures are logged and skipped so one bad chunk does not abort the run.
    let mut all_partials: Vec<Vec<PartialAnswer>> = vec![vec![]; questions.len()];

    for (chunk_idx, chunk) in chunks.iter().enumerate() {
        eprintln!(
            "Processing chunk {}/{} (~{} tokens)...",
            chunk_idx + 1,
            chunks.len(),
            tokens::approx_tokens(&chunk.content)
        );

        match extract_from_chunk(llm, chunk, questions).await {
            Ok(partials) => {
                for partial in partials {
                    if partial.question_index < all_partials.len() {
                        all_partials[partial.question_index].push(partial);
                    }
                }
            }
            Err(e) => {
                eprintln!(
                    "  WARNING: extract failed for chunk {}: {e}; skipping",
                    chunk_idx + 1
                );
            }
        }
    }

    // Phase 3: Reduce — merge partial answers per question. Per-question
    // merge failures become GAP answers.
    eprintln!("Merging partial answers...");
    let mut answers = Vec::new();

    for (i, question) in questions.iter().enumerate() {
        let partials = &all_partials[i];

        if partials.is_empty() {
            answers.push(Answer {
                question: question.clone(),
                answer: "No information found in any source document.".to_string(),
                confidence: Confidence::Gap,
                citations: vec![],
                verification_note: None,
            });
            continue;
        }

        match merge_partials(llm, question, partials).await {
            Ok(merged) => answers.push(merged),
            Err(e) => {
                eprintln!("  WARNING: merge failed for question {}: {e}", i + 1);
                answers.push(Answer {
                    question: question.clone(),
                    answer: format!("Merge failed: {e}"),
                    confidence: Confidence::Gap,
                    citations: vec![],
                    verification_note: Some(format!("error: {e}")),
                });
            }
        }
    }

    // Phase 4: Verify — check merged answers against partials. A verification
    // failure is non-fatal: keep the merged answer, note the verify error.
    eprintln!("Verifying merged answers...");
    for (i, answer) in answers.iter_mut().enumerate() {
        let partials = &all_partials[i];
        if !partials.is_empty() && !matches!(answer.confidence, Confidence::Gap) {
            match crate::verify::verify_answer(llm, answer, partials).await {
                Ok(note) => answer.verification_note = Some(note),
                Err(e) => {
                    eprintln!("  WARNING: verification failed for question {}: {e}", i + 1);
                    answer.verification_note = Some(format!("verification error: {e}"));
                }
            }
        }
    }

    let coverage_summary = CoverageSummary::from_answers(&answers);

    Ok(IngestResult {
        strategy_used: "map-reduce".to_string(),
        total_files: corpus.len(),
        total_tokens,
        answers,
        coverage_summary,
    })
}

/// One map-phase unit of work: delimited file text and the files it came
/// from.
///
/// [inferred] Carries its source files so every partial answer can cite
/// them without re-parsing the delimiters.
/// Serves FR-1 and FR-2.
struct Chunk {
    /// File text wrapped in `│── file: … ──│` delimiters.
    content: String,
    /// Relative paths of the files in `content`.
    source_files: Vec<String>,
}

/// Build chunks from corpus, keeping files together when possible.
///
/// [inferred] Small files are packed together to cut LLM calls, and a file
/// larger than the budget is split with [`tokens::chunk_text`] into
/// chunks marked `(partial)` that each cite only that file.
fn build_chunks(corpus: &[Document], max_chunk_tokens: usize) -> Vec<Chunk> {
    let mut chunks = Vec::new();
    let mut current_content = String::new();
    let mut current_sources = Vec::new();
    let mut current_tokens = 0;

    for doc in corpus {
        let doc_tokens = tokens::approx_tokens(&doc.content);

        // If adding this doc would exceed limit, finalize current chunk
        if current_tokens + doc_tokens > max_chunk_tokens && !current_content.is_empty() {
            chunks.push(Chunk {
                content: current_content.clone(),
                source_files: current_sources.clone(),
            });
            current_content.clear();
            current_sources.clear();
            current_tokens = 0;
        }

        // If a single doc exceeds chunk size, split it
        if doc_tokens > max_chunk_tokens {
            let text_chunks = tokens::chunk_text(&doc.content, max_chunk_tokens);
            for text_chunk in text_chunks {
                chunks.push(Chunk {
                    content: format!(
                        "│── file: {} (partial) ──│\n{}\n│── end ──│\n",
                        doc.relative_path, text_chunk
                    ),
                    source_files: vec![doc.relative_path.clone()],
                });
            }
        } else {
            current_content.push_str(&format!(
                "│── file: {} ──│\n{}\n│── end ──│\n\n",
                doc.relative_path, doc.content
            ));
            current_sources.push(doc.relative_path.clone());
            current_tokens += doc_tokens;
        }
    }

    if !current_content.is_empty() {
        chunks.push(Chunk {
            content: current_content,
            source_files: current_sources,
        });
    }

    chunks
}

/// Extract partial answers from a single chunk.
///
/// [inferred] All questions are asked in one prompt per chunk. Answer
/// lines that do not parse, or that say `NO_INFO`, are dropped rather than
/// failing the chunk. The citation hashes the quoted source excerpt, or the
/// extracted text when no excerpt is given, so provenance points at source
/// wording rather than the model's paraphrase. A `Q0:` line is out of
/// range and underflows `num - 1`.
async fn extract_from_chunk(
    llm: &dyn crate::llm::LlmProvider,
    chunk: &Chunk,
    questions: &[String],
) -> Result<Vec<PartialAnswer>> {
    let questions_block = questions
        .iter()
        .enumerate()
        .map(|(i, q)| format!("{}. {}", i + 1, q))
        .collect::<Vec<_>>()
        .join("\n");

    let prompt = format!(
        r#"You are extracting information from a document chunk to answer specific questions.
For each question, extract ONLY information present in this chunk.
If this chunk contains no relevant information for a question, respond with "NO_INFO".

CHUNK (from files: {sources}):
{content}

QUESTIONS:
{questions}

For each question, respond in this exact format:
Q[number]: [extracted information or NO_INFO]
SOURCE_EXCERPT: [brief quote from the chunk that supports this, or NONE]

Be precise. Do not infer beyond what is explicitly stated."#,
        sources = chunk.source_files.join(", "),
        content = chunk.content,
        questions = questions_block,
    );

    let response = llm.generate(&prompt).await?;

    let mut partials = Vec::new();
    let lines: Vec<&str> = response.lines().collect();
    let source_files = chunk.source_files.join(", ");

    let mut i = 0;
    while i < lines.len() {
        let trimmed = lines[i].trim();
        if let Some(rest) = trimmed.strip_prefix('Q') {
            if let Some((num_str, content)) = rest.split_once(':') {
                let num_str = num_str.trim().trim_end_matches(']').trim_start_matches('[');
                if let Ok(num) = num_str.parse::<usize>() {
                    let content = content.trim();
                    if content != "NO_INFO" && !content.is_empty() {
                        // Look ahead for SOURCE_EXCERPT on the next line
                        let excerpt = if i + 1 < lines.len() {
                            let next = crate::markdown::strip_field_markers(lines[i + 1]);
                            if let Some(ex) = next.strip_prefix("SOURCE_EXCERPT:") {
                                let ex = ex.trim();
                                if ex != "NONE" && !ex.is_empty() {
                                    i += 1; // consume the excerpt line
                                    ex.to_string()
                                } else {
                                    content.to_string() // fallback to extracted content
                                }
                            } else {
                                content.to_string()
                            }
                        } else {
                            content.to_string()
                        };

                        partials.push(PartialAnswer {
                            question_index: num - 1,
                            content: content.to_string(),
                            citation: crate::provenance::Citation::new(
                                &source_files,
                                &excerpt, // hash the source excerpt, not the LLM answer
                            ),
                        });
                    }
                }
            }
        }
        i += 1;
    }

    Ok(partials)
}

/// Merge multiple partial answers into a single comprehensive answer.
///
/// [inferred] A single partial is returned as SUPPORTED with no LLM call.
/// An unparsed confidence defaults to SUPPORTED rather than GAP, because
/// partials exist; an unparsed answer keeps the full response. Reported
/// conflicts go into `verification_note`.
async fn merge_partials(
    llm: &dyn crate::llm::LlmProvider,
    question: &str,
    partials: &[PartialAnswer],
) -> Result<Answer> {
    if partials.len() == 1 {
        return Ok(Answer {
            question: question.to_string(),
            answer: partials[0].content.clone(),
            confidence: Confidence::Supported,
            citations: vec![partials[0].citation.clone()],
            verification_note: None,
        });
    }

    let partials_block = partials
        .iter()
        .enumerate()
        .map(|(i, p)| {
            format!(
                "Partial {}: (from {})\n{}",
                i + 1,
                p.citation.source_file,
                p.content
            )
        })
        .collect::<Vec<_>>()
        .join("\n\n");

    let prompt = format!(
        r#"You are merging multiple partial answers into one comprehensive answer.

QUESTION: {question}

PARTIAL ANSWERS FROM DIFFERENT SOURCES:
{partials}

INSTRUCTIONS:
1. Combine ALL information from the partials — do not drop any detail
2. If partials conflict, note the conflict explicitly
3. Determine confidence: HIGH (multiple corroborating), SUPPORTED (consistent), CONFLICTED (disagreement), INFERRED (you had to reason beyond the partials)

Respond in this exact format:
MERGED: [comprehensive merged answer]
CONFIDENCE: [HIGH|SUPPORTED|CONFLICTED|INFERRED]
CONFLICTS: [any conflicts found, or NONE]"#,
        question = question,
        partials = partials_block,
    );

    let response = llm.generate(&prompt).await?;

    let merged_text = extract_line_value(&response, "MERGED:");
    let confidence_text = extract_line_value(&response, "CONFIDENCE:");
    let conflicts_text = extract_line_value(&response, "CONFLICTS:");

    let confidence = match confidence_text.to_uppercase().as_str() {
        "HIGH" => Confidence::High,
        "SUPPORTED" => Confidence::Supported,
        "CONFLICTED" => Confidence::Conflicted,
        "INFERRED" => Confidence::Inferred,
        _ => Confidence::Supported,
    };

    let citations = partials.iter().map(|p| p.citation.clone()).collect();

    let mut answer = Answer {
        question: question.to_string(),
        answer: if merged_text.is_empty() {
            response.clone() // fallback: use full response
        } else {
            merged_text
        },
        confidence,
        citations,
        verification_note: None,
    };

    if conflicts_text != "NONE" && !conflicts_text.is_empty() {
        answer.verification_note = Some(format!("Conflicts noted: {}", conflicts_text));
    }

    Ok(answer)
}

/// Value after the first line starting with `prefix`, or empty.
///
/// [inferred] Strips bold markers first, as models often bold the labels.
fn extract_line_value(text: &str, prefix: &str) -> String {
    for line in text.lines() {
        let trimmed = crate::markdown::strip_field_markers(line);
        if let Some(rest) = trimmed.strip_prefix(prefix) {
            return crate::markdown::strip_field_markers(rest);
        }
    }
    String::new()
}
