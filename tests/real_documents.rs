//! Acceptance tests against real-world documents.
//!
//! Everything in `tests/unit_tests.rs` runs on synthetic input: `.md` strings
//! written inline, 12-byte fake DOCX/PDF headers, mock providers. That leaves
//! `src/extract/docx.rs` and `src/extract/pdf.rs` — the two components whose
//! entire job is coping with files other people's software produced — with no
//! coverage at all.
//!
//! This suite fixes that. It runs the real pipeline over four real documents
//! published by NIST, GSA, and the IRS (see `tests/fixtures/README.md` for
//! provenance and licensing), asserting on text those documents actually
//! contain.
//!
//! Assertions here were derived by running the extractors and reading the
//! output, not by predicting what the code should do. Where real documents
//! exposed defects, the defect is recorded as an `#[ignore]`d test at the
//! bottom of this file asserting the *correct* behavior, so `cargo test` stays
//! green while `cargo test -- --ignored` shows the outstanding gap.

use ingest::extract::{cache, extract_if_supported};
use ingest::merkle::{FileChange, MerkleTree};
use ingest::tokens::chunk_text;
use ingest::walk::{walk_directory, walk_directory_cached};
use std::path::{Path, PathBuf};
use tempfile::TempDir;

const BIA: &str = "nist-bia-template.docx";
const POAM: &str = "nist-cui-poam-template.docx";
const GSA: &str = "gsa-change-request-form.docx";
const W9: &str = "irs-form-w9.pdf";

const ALL_FIXTURES: [&str; 4] = [GSA, W9, BIA, POAM];

fn corpus_dir() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/corpus")
}

fn fixture(name: &str) -> PathBuf {
    corpus_dir().join(name)
}

/// Extract a fixture, failing the test with context rather than a bare unwrap.
fn extract(name: &str) -> String {
    let path = fixture(name);
    match extract_if_supported(&path, None) {
        Some(Ok(text)) => text,
        Some(Err(e)) => panic!("extraction failed for {name}: {e:#}"),
        None => panic!("{name} was not recognized as an extractable format"),
    }
}

fn heading_lines(text: &str) -> Vec<&str> {
    text.lines()
        .filter(|l| l.trim_start().starts_with('#'))
        .collect()
}

fn table_rows(text: &str) -> Vec<&str> {
    text.lines()
        .filter(|l| l.trim_start().starts_with('|'))
        .collect()
}

// ---------------------------------------------------------------------------
// Fixture integrity
//
// Every other assertion in this file is keyed to these exact bytes. If a
// fixture is re-downloaded and the upstream document has changed, this test
// fails first so the cause is obvious.
// ---------------------------------------------------------------------------

#[test]
fn test_fixture_bytes_are_unmodified() {
    // (file, byte length, sha256) — see tests/fixtures/README.md
    let expected = [
        (
            GSA,
            37781usize,
            "e147ec8ac3a5616c4cb57a39aabd94a3a9b8ce85a68d22469414f1f2ad203720",
        ),
        (
            W9,
            140815,
            "2d420cbb4123dcf1fb82595b2359cfbb5d81f00b9df9d359fcc7af361d093f53",
        ),
        (
            BIA,
            28783,
            "3fe358f1cf866c3a6208692517e1705b86581c08bfba49000b95998bc0b581a0",
        ),
        (
            POAM,
            30683,
            "0aa3cbb67eb49f8e74e74df2789403bc030b19b7b2964c2f3a1dc0b4f886f7dd",
        ),
    ];

    for (name, len, sha) in expected {
        let bytes =
            std::fs::read(fixture(name)).unwrap_or_else(|e| panic!("missing fixture {name}: {e}"));
        assert_eq!(bytes.len(), len, "{name} changed size");
        assert_eq!(
            cache::hash_bytes(&bytes),
            sha,
            "{name} content changed — re-derive this file's assertions before updating the hash"
        );
    }
}

// ---------------------------------------------------------------------------
// DOCX — GSA change request form
//
// The only fixture authored with real Word `Heading1` styles, so it is the
// one that exercises style-ID → markdown heading conversion end to end.
// ---------------------------------------------------------------------------

#[test]
fn test_gsa_docx_converts_word_heading_styles_to_markdown() {
    let text = extract(GSA);

    for heading in [
        "# Contents",
        "# Requirements Change Request Information",
        "# Change Control Board Approval Information",
    ] {
        assert!(
            text.contains(heading),
            "expected Word heading style to become {heading:?}"
        );
    }

    // The document has exactly three Heading1 paragraphs; nothing else should
    // be promoted to a heading.
    let headings = heading_lines(&text);
    assert_eq!(
        headings.len(),
        3,
        "expected exactly 3 markdown headings, got {headings:?}"
    );
}

#[test]
fn test_gsa_docx_renders_tables_as_pipe_delimited_rows() {
    let text = extract(GSA);

    assert!(
        text.contains("| Release No. | Date | Author | Revision Description |"),
        "document history header row missing from extraction"
    );
    assert!(
        text.contains("| 1.0 |  |  | Initial Draft Version |"),
        "populated table row missing — empty cells should still hold their column position"
    );

    // Form tables dominate this document; the extractor should surface all of
    // them, not just the first.
    let rows = table_rows(&text);
    assert_eq!(rows.len(), 23, "expected 23 table rows, got {}", rows.len());
}

#[test]
fn test_gsa_docx_preserves_body_prose_between_tables() {
    let text = extract(GSA);
    assert!(
        text.contains("Office of Shared Solutions and Performance Improvement (OSSPI)"),
        "narrative paragraph between tables was dropped"
    );
    assert!(
        text.contains("MANAGEMENT CERTIFICATION"),
        "certification block was dropped"
    );
}

// ---------------------------------------------------------------------------
// DOCX — NIST Business Impact Analysis template
//
// Prose-heavy, and its visible headings ("1. Overview") are direct-formatted
// rather than styled. This is the common real-world shape that gives the
// chunker nothing to split on.
// ---------------------------------------------------------------------------

#[test]
fn test_nist_bia_docx_extracts_full_narrative_body() {
    let text = extract(BIA);

    assert!(
        text.len() > 9_000,
        "expected ~9.8k chars of prose, got {}",
        text.len()
    );
    assert!(text.contains(
        "This Business Impact Analysis (BIA) is developed as part of the contingency planning process"
    ));
    assert!(text.contains(
        "Identify resource requirements.  Realistic recovery efforts require a thorough evaluation"
    ));
}

#[test]
fn test_nist_bia_docx_yields_no_headings_when_word_styles_are_absent() {
    let text = extract(BIA);

    // The document's numbered sections are direct-formatted, not Heading1/2
    // styles, so there is nothing for the extractor to map. Recorded here
    // because it is the input shape that forces `chunk_text` onto its
    // paragraph fallback — see the chunking test below.
    assert!(
        heading_lines(&text).is_empty(),
        "unexpected markdown headings: {:?}",
        heading_lines(&text)
    );

    // The section numbers survive as body text, tab separator intact — this is
    // the `<w:tab/>` → '\t' path.
    assert!(
        text.contains("3.1\tDetermine Process and System Criticality"),
        "numbered section text or its tab separator was lost"
    );
}

#[test]
fn test_nist_bia_docx_extracts_tables_interleaved_with_prose() {
    let text = extract(BIA);

    assert!(text.contains(
        "| Pay vendor invoice | Process of obligating funds, issuing check or electronic payment and acknowledging receipt |"
    ), "example table row missing");

    let rows = table_rows(&text);
    assert_eq!(rows.len(), 11, "expected 11 table rows, got {}", rows.len());
}

// ---------------------------------------------------------------------------
// DOCX — NIST CUI Plan of Action template
//
// A single landscape table: 26 rows and 208 cells in the source XML, of which
// only the header row carries text. The rest is a blank form.
// ---------------------------------------------------------------------------

#[test]
fn test_nist_poam_docx_emits_header_row_and_drops_blank_template_rows() {
    let text = extract(POAM);

    let rows = table_rows(&text);
    assert_eq!(
        rows.len(),
        1,
        "the 25 blank template rows should collapse away, leaving only the \
         populated header row; got {rows:?}"
    );

    for column in [
        "Weaknesses",
        "Scheduled Completion Date",
        "Milestones with Interim Completion Dates",
        "Changes to Milestones",
        "How was the weakness identified?",
        "Status (Ongoing or Complete)",
    ] {
        assert!(
            text.contains(column),
            "column header {column:?} missing from extracted header row"
        );
    }
}

/// Regression test.
///
/// Two of this document's header cells are built from two Word paragraphs
/// each: "Responsible" + "Office/ Organization", and "Resource Estimate" +
/// "(funded/ unfunded/ reallocation)".
///
/// `parse_document_xml` used to clear `current_paragraph` at every `<w:p>`
/// start but only read it at `</w:tc>`, so every paragraph in a cell except
/// the last was silently discarded — the words "Responsible" and "Resource
/// Estimate" never reached the corpus at all.
#[test]
fn test_nist_poam_docx_keeps_every_paragraph_of_a_multi_paragraph_cell() {
    let text = extract(POAM);

    assert!(
        text.contains("Responsible Office/ Organization"),
        "the two paragraphs of the 'Responsible Office/ Organization' header \
         cell should join into one field; got: {text}"
    );
    assert!(
        text.contains("Resource Estimate (funded/ unfunded/ reallocation)"),
        "the two paragraphs of the 'Resource Estimate' header cell should join \
         into one field; got: {text}"
    );
}

// ---------------------------------------------------------------------------
// PDF — IRS Form W-9
// ---------------------------------------------------------------------------

#[test]
fn test_irs_w9_pdf_extracts_text_from_every_page() {
    let text = extract(W9);

    assert!(
        text.len() > 35_000,
        "expected ~38k chars from the 6-page form, got {}",
        text.len()
    );
    assert!(text.contains("Request for Taxpayer"));
    assert!(text.contains("Identification Number and Certification"));

    // The form prints its own page footer on pages 2-6. Their presence proves
    // every page's text layer was reached, independent of how the extractor
    // chooses to mark page boundaries.
    for page in 2..=6 {
        assert!(
            text.contains(&format!("Form W-9 (Rev. 3-2024) Page {page}")),
            "no text recovered from page {page}"
        );
    }
}

#[test]
fn test_irs_w9_pdf_preserves_instructional_prose_and_form_fields() {
    let text = extract(W9);

    // Form field labels.
    assert!(text.contains("Name of entity/individual"));
    assert!(text.contains("Business name/disregarded entity name"));
    // Body prose from the instructions pages.
    assert!(text.contains("Form 1099-INT (interest earned or paid)"));
    assert!(text.contains("Cat. No. 10231X"));
}

#[test]
fn test_irs_w9_pdf_output_contains_no_stray_control_characters() {
    let text = extract(W9);

    let offenders: Vec<u32> = text
        .chars()
        .filter(|c| c.is_control() && *c != '\n' && *c != '\t')
        .map(|c| c as u32)
        .collect();

    assert!(
        offenders.is_empty(),
        "extracted PDF text carried control characters through to output: {offenders:?}"
    );
}

// ---------------------------------------------------------------------------
// Extraction cache, exercised on real document bytes
// ---------------------------------------------------------------------------

#[test]
fn test_extraction_cache_is_keyed_on_real_file_bytes() {
    let tmp = TempDir::new().unwrap();
    let cache_root = tmp.path().join("extract-cache");
    let path = fixture(W9);

    let first = extract_if_supported(&path, Some(&cache_root))
        .expect("pdf is extractable")
        .expect("extraction succeeds");

    let bytes = std::fs::read(&path).unwrap();
    let key = cache::hash_bytes(&bytes);
    assert!(
        cache::cache_path(&cache_root, &key).exists(),
        "extraction did not populate the cache at the content-addressed path"
    );
    assert_eq!(
        cache::read(&cache_root, &key).as_deref(),
        Some(first.as_str())
    );

    let second = extract_if_supported(&path, Some(&cache_root))
        .unwrap()
        .unwrap();
    assert_eq!(
        first, second,
        "cached extraction diverged from the first run"
    );
}

#[test]
fn test_extraction_cache_is_actually_consulted_on_second_read() {
    let tmp = TempDir::new().unwrap();
    let cache_root = tmp.path().join("extract-cache");
    let path = fixture(GSA);

    extract_if_supported(&path, Some(&cache_root))
        .unwrap()
        .unwrap();

    // Overwrite the cache entry with a sentinel. If the second extraction
    // returns the sentinel, the parser was genuinely skipped; if it returns
    // the document text, the cache was silently bypassed.
    let key = cache::hash_bytes(&std::fs::read(&path).unwrap());
    cache::write(&cache_root, &key, "SENTINEL — served from cache").unwrap();

    let second = extract_if_supported(&path, Some(&cache_root))
        .unwrap()
        .unwrap();
    assert_eq!(
        second, "SENTINEL — served from cache",
        "second extraction re-parsed the DOCX instead of using the cache"
    );
}

// ---------------------------------------------------------------------------
// Corpus walk over the real mixed-format directory
// ---------------------------------------------------------------------------

#[test]
fn test_walk_real_corpus_extracts_all_binary_documents() {
    let docs = walk_directory(&corpus_dir()).unwrap();

    // README.md sits one level up, so the corpus dir holds exactly the four
    // binary documents. None may be skipped by the null-byte binary check.
    let names: Vec<&str> = docs.iter().map(|d| d.relative_path.as_str()).collect();
    let mut expected = ALL_FIXTURES.to_vec();
    expected.sort();
    assert_eq!(names, expected, "walk did not return all four documents");

    for doc in &docs {
        assert!(
            !doc.content.trim().is_empty(),
            "{} extracted to empty content",
            doc.relative_path
        );
        assert!(
            doc.absolute_path.ends_with(&doc.relative_path),
            "absolute/relative path mismatch for {}",
            doc.relative_path
        );
    }
}

#[test]
fn test_walk_real_corpus_is_identical_with_and_without_cache() {
    let tmp = TempDir::new().unwrap();
    let cache_root = tmp.path().join("extract-cache");

    let uncached = walk_directory(&corpus_dir()).unwrap();
    let cold = walk_directory_cached(&corpus_dir(), Some(&cache_root)).unwrap();
    let warm = walk_directory_cached(&corpus_dir(), Some(&cache_root)).unwrap();

    assert_eq!(uncached.len(), cold.len());
    assert_eq!(cold.len(), warm.len());
    for ((u, c), w) in uncached.iter().zip(&cold).zip(&warm) {
        assert_eq!(u.relative_path, c.relative_path);
        assert_eq!(
            u.content, c.content,
            "cold cache walk changed {}",
            u.relative_path
        );
        assert_eq!(
            c.content, w.content,
            "warm cache walk changed {}",
            u.relative_path
        );
    }
}

// ---------------------------------------------------------------------------
// Merkle change detection over real binary documents
// ---------------------------------------------------------------------------

#[test]
fn test_merkle_tracks_real_documents_and_detects_a_real_edit() {
    let tmp = TempDir::new().unwrap();
    for name in ALL_FIXTURES {
        std::fs::copy(fixture(name), tmp.path().join(name)).unwrap();
    }

    let before = MerkleTree::build(tmp.path(), None).unwrap();
    assert_eq!(
        before.files.len(),
        4,
        "binary documents must be tracked, not skipped as unreadable"
    );

    // Rebuilding an untouched tree must report nothing.
    let unchanged = MerkleTree::build(tmp.path(), Some(&before)).unwrap();
    assert_eq!(before.root_hash, unchanged.root_hash);
    assert!(before.diff(&unchanged).is_empty());

    // Replace the PDF with a different real document.
    std::thread::sleep(std::time::Duration::from_millis(50));
    std::fs::copy(fixture(BIA), tmp.path().join(W9)).unwrap();

    let after = MerkleTree::build(tmp.path(), Some(&before)).unwrap();
    assert_ne!(before.root_hash, after.root_hash);

    let modified: Vec<String> = before
        .diff(&after)
        .into_iter()
        .filter_map(|c| match c {
            FileChange::Modified { path } => Some(path),
            _ => None,
        })
        .collect();

    assert_eq!(
        modified,
        vec![W9.to_string()],
        "expected exactly the PDF to be flagged"
    );
}

// ---------------------------------------------------------------------------
// Chunking real extracted text
// ---------------------------------------------------------------------------

#[test]
fn test_chunking_real_documents_is_lossless_and_respects_budget() {
    let strip_ws = |s: &str| s.chars().filter(|c| !c.is_whitespace()).collect::<String>();

    for name in ALL_FIXTURES {
        let text = extract(name);

        for budget in [200usize, 512, 2000] {
            let chunks = chunk_text(&text, budget);
            assert!(!chunks.is_empty(), "{name} @ {budget} produced no chunks");

            // No chunk may exceed the character budget the chunker works to.
            let max_chars = budget * 4;
            for (i, chunk) in chunks.iter().enumerate() {
                assert!(
                    chunk.len() <= max_chars,
                    "{name} @ {budget}: chunk {i} is {} chars, over the {max_chars} limit",
                    chunk.len()
                );
                assert!(
                    !chunk.trim().is_empty(),
                    "{name} @ {budget}: chunk {i} is blank"
                );
            }

            // Chunking may re-flow whitespace but must not drop content.
            let rejoined: String = chunks.iter().map(|c| strip_ws(c)).collect();
            assert_eq!(
                rejoined,
                strip_ws(&text),
                "{name} @ {budget}: chunking lost or reordered document content"
            );
        }
    }
}

#[test]
fn test_chunking_splits_gsa_document_on_its_word_headings() {
    // The GSA form is the fixture with real headings, so it should exercise
    // the heading-aware path rather than the paragraph fallback.
    let text = extract(GSA);
    let chunks = chunk_text(&text, 200);

    assert!(chunks.len() > 1, "expected the document to split");
    assert!(
        chunks.iter().any(|c| c
            .trim_start()
            .starts_with("# Requirements Change Request Information")),
        "no chunk began at a heading boundary"
    );
}

// ---------------------------------------------------------------------------
// End-to-end: real corpus → extract → chunk → embed → retrieve → prompt
// ---------------------------------------------------------------------------

#[tokio::test]
async fn test_end_to_end_real_corpus_reaches_the_llm_with_real_content() {
    use ingest::llm::mock::{MockEmbedder, MockLlm};
    use ingest::provenance::Confidence;

    let corpus = walk_directory(&corpus_dir()).unwrap();
    assert_eq!(corpus.len(), 4);

    let embedder = MockEmbedder::new("mock-embed", 16);
    let llm = MockLlm::new(
        "mock-llm",
        "ANSWER: The W-9 collects a taxpayer identification number.\n\
         CONFIDENCE: HIGH\n\
         SOURCES: [irs-form-w9.pdf]\n\
         EVIDENCE: Request for Taxpayer Identification Number and Certification",
    );

    let db = ingest::store::Database::open(Path::new(":memory:")).unwrap();
    db.init().unwrap();
    ingest::store::embed_corpus(&db, &embedder, &corpus, 512)
        .await
        .unwrap();

    let questions = vec![
        "What is the purpose of Form W-9?".to_string(),
        "What must a business impact analysis determine?".to_string(),
    ];
    let answers = ingest::strategy::query::answer_questions(&db, &embedder, &llm, &questions, 5)
        .await
        .unwrap();

    assert_eq!(answers.len(), 2);
    for answer in &answers {
        assert!(
            !matches!(answer.confidence, Confidence::Gap),
            "retrieval over the real corpus returned nothing for {:?}",
            answer.question
        );
        assert!(
            !answer.citations.is_empty(),
            "answer for {:?} carried no citations",
            answer.question
        );
    }

    // The decisive assertion: text that only exists inside a real DOCX or PDF
    // must have travelled through extraction, chunking, embedding, and
    // retrieval to land in the prompt the LLM actually saw.
    let prompts = llm.log().prompts();
    assert_eq!(prompts.len(), 2, "expected one LLM call per question");
    assert!(
        prompts
            .iter()
            .any(|p| ALL_FIXTURES.iter().any(|f| p.contains(f))),
        "no retrieval context cited a real source document"
    );
    assert!(
        prompts.iter().any(|p| {
            p.contains("Request for Taxpayer")
                || p.contains("Business Impact Analysis")
                || p.contains("Requirements Change Request")
                || p.contains("Weaknesses")
        }),
        "no real document text reached the prompt"
    );
}

#[tokio::test]
async fn test_end_to_end_real_corpus_survives_a_mid_run_llm_failure() {
    use ingest::llm::mock::{MockEmbedder, MockLlm};
    use ingest::provenance::Confidence;

    let corpus = walk_directory(&corpus_dir()).unwrap();
    let embedder = MockEmbedder::new("mock-embed", 16);
    let llm = MockLlm::new(
        "mock-llm",
        "ANSWER: ok\nCONFIDENCE: HIGH\nSOURCES: [irs-form-w9.pdf]\nEVIDENCE: e",
    )
    .with_failure_on_call(0);

    let db = ingest::store::Database::open(Path::new(":memory:")).unwrap();
    db.init().unwrap();
    ingest::store::embed_corpus(&db, &embedder, &corpus, 512)
        .await
        .unwrap();

    let questions = vec!["q one?".to_string(), "q two?".to_string()];
    let answers = ingest::strategy::query::answer_questions(&db, &embedder, &llm, &questions, 5)
        .await
        .unwrap();

    assert_eq!(answers.len(), 2);
    assert!(matches!(answers[0].confidence, Confidence::Gap));
    assert!(!matches!(answers[1].confidence, Confidence::Gap));
}

// ---------------------------------------------------------------------------
// Known defects
//
// Assert the behavior the extractors *should* have, but do not yet. Ignored so
// CI stays green; run `cargo test -- --ignored` to see the outstanding gap.
// Found by running the code over the real documents above.
// ---------------------------------------------------------------------------

/// `src/extract/pdf.rs` splits on form feeds (`\x0C`) to emit `## Page N`
/// markers "so the downstream chunker can split on them". `pdf-extract` 0.7
/// does not emit form feeds, so `pages.len()` is always 1 and the whole
/// branch is unreachable — verified against two unrelated PDF producers
/// (this IRS form and a NIST publication), both yielding zero markers.
///
/// The consequence is not cosmetic: without page headings, `chunk_text` falls
/// back to paragraph splitting for every PDF, and no citation can name a page.
#[test]
#[ignore = "known defect: PDF page markers are never emitted; pdf-extract does not produce form feeds"]
fn test_pdf_extraction_marks_page_boundaries() {
    let text = extract(W9);

    // The form's own footers confirm six pages of text were recovered.
    assert!(text.contains("Form W-9 (Rev. 3-2024) Page 6"));

    assert!(
        text.contains("## Page 2"),
        "no page-boundary markers emitted for a 6-page PDF"
    );
}
