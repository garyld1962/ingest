//! Tests of the document pipeline through the `ingest` library's public API.
//!
//! [inferred] One file covers walking, question parsing, token estimates,
//! chunking, Markdown cleanup, provenance, output, the SQLite store,
//! configuration, the Merkle tree and the strategies, so the pipeline's
//! behaviour is pinned in one place and stays unchanged while other work
//! reformats or documents it. Every test runs offline: stores are in-memory
//! or in a temporary directory, and LLM and embedding calls go to scripted
//! mocks. Serves FR-1 and FR-2.

use std::io::Write;
use std::path::Path;
use tempfile::TempDir;

// We need to reference ingest's lib — but it's a binary crate.
// Tests live as unit tests inside each module. This file holds
// integration-style tests that exercise multiple modules together.

/// Helper: create a temp directory with test files
fn create_test_corpus() -> TempDir {
    let dir = TempDir::new().unwrap();

    let files = vec![
        (
            "readme.md",
            "# My Project\n\nThis is a **test** project.\n\n## Features\n\n- Fast\n- Reliable\n",
        ),
        (
            "config.toml",
            "[server]\nhost = \"localhost\"\nport = 8080\n",
        ),
        (
            "src/main.rs",
            "fn main() {\n    println!(\"Hello, world!\");\n}\n",
        ),
        ("empty.txt", ""),
        ("notes.md", "- Item one\n- Item two\n- Item three\n"),
    ];

    for (name, content) in files {
        let path = dir.path().join(name);
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent).unwrap();
        }
        let mut f = std::fs::File::create(&path).unwrap();
        f.write_all(content.as_bytes()).unwrap();
    }

    dir
}

/// Helper: create a binary file
fn create_binary_file(dir: &Path) {
    let path = dir.join("binary.bin");
    let mut f = std::fs::File::create(&path).unwrap();
    f.write_all(&[0x00, 0x01, 0x02, 0xFF, 0x00]).unwrap();
}

/// Helper: create a questions file
fn create_questions_file(dir: &Path, filename: &str, content: &str) -> std::path::PathBuf {
    let path = dir.join(filename);
    std::fs::write(&path, content).unwrap();
    path
}

// ---- Walk tests ----

/// [inferred] The walk returns the four non-empty text files of the sample
/// corpus; the empty file is left out.
#[test]
fn test_walk_directory_finds_text_files() {
    let dir = create_test_corpus();
    let docs = ingest_walk_directory(dir.path());

    // Should find readme.md, config.toml, src/main.rs, notes.md
    // Should NOT find empty.txt (empty files are skipped)
    assert_eq!(docs.len(), 4, "Expected 4 non-empty text files");
}

/// [inferred] A file containing null bytes is left out of the walk.
#[test]
fn test_walk_directory_skips_binary_files() {
    let dir = create_test_corpus();
    create_binary_file(dir.path());

    let docs = ingest_walk_directory(dir.path());

    // binary.bin should be skipped
    let has_binary = docs.iter().any(|d| d.relative_path.contains("binary"));
    assert!(!has_binary, "Binary file should be skipped");
}

/// [inferred] Documents carry paths relative to the walked root, including
/// files in nested directories.
#[test]
fn test_walk_directory_relative_paths() {
    let dir = create_test_corpus();
    let docs = ingest_walk_directory(dir.path());

    let paths: Vec<&str> = docs.iter().map(|d| d.relative_path.as_str()).collect();
    assert!(
        paths.contains(&"src/main.rs"),
        "Should have relative path src/main.rs"
    );
    assert!(
        paths.contains(&"readme.md"),
        "Should have relative path readme.md"
    );
}

/// [inferred] Documents come back sorted by relative path, so later stages see
/// a stable order.
#[test]
fn test_walk_directory_sorted() {
    let dir = create_test_corpus();
    let docs = ingest_walk_directory(dir.path());

    let paths: Vec<&str> = docs.iter().map(|d| d.relative_path.as_str()).collect();
    let mut sorted = paths.clone();
    sorted.sort();
    assert_eq!(paths, sorted, "Documents should be sorted by relative path");
}

/// [inferred] Walking a single file yields one document named by its file name
/// alone.
#[test]
fn test_walk_single_file() {
    let dir = create_test_corpus();
    let file_path = dir.path().join("config.toml");
    let docs = ingest_walk_directory(&file_path);

    assert_eq!(docs.len(), 1);
    assert_eq!(docs[0].relative_path, "config.toml");
    assert!(docs[0].content.contains("[server]"));
}

/// [inferred] The walker never returns files from the `.ingest` state
/// directory.
#[test]
fn test_walk_directory_ignores_ingest_dir() {
    let dir = create_test_corpus();
    let ingest_dir = dir.path().join(".ingest");
    std::fs::create_dir_all(&ingest_dir).unwrap();
    std::fs::write(ingest_dir.join("merkle.json"), r#"{"root_hash": "abc"}"#).unwrap();
    let docs = ingest_walk_directory(dir.path());
    let has_ingest = docs.iter().any(|d| d.relative_path.contains(".ingest"));
    assert!(!has_ingest, ".ingest files should not be walked");
}

/// [inferred] A missing path must not produce documents. The wrapper unwraps,
/// so an error surfaces as a panic that `catch_unwind` accepts alongside an
/// empty result.
#[test]
fn test_walk_nonexistent_path() {
    let result = std::panic::catch_unwind(|| {
        ingest_walk_directory(Path::new("/nonexistent/path/that/does/not/exist"))
    });
    assert!(result.is_err() || result.unwrap().is_empty());
}

// ---- Question parsing tests ----

/// [inferred] `1.` numbered lines become questions with the numbering removed.
#[test]
fn test_parse_numbered_questions() {
    let dir = TempDir::new().unwrap();
    let path = create_questions_file(
        dir.path(),
        "q.md",
        "1. What is the architecture?\n2. How does auth work?\n3. What are the risks?\n",
    );
    let questions = ingest_parse_questions(&path);

    assert_eq!(questions.len(), 3);
    assert_eq!(questions[0], "What is the architecture?");
    assert_eq!(questions[1], "How does auth work?");
    assert_eq!(questions[2], "What are the risks?");
}

/// [inferred] `-` bullet lines become questions with the bullet removed.
#[test]
fn test_parse_bullet_questions() {
    let dir = TempDir::new().unwrap();
    let path = create_questions_file(
        dir.path(),
        "q.md",
        "- What is the architecture?\n- How does auth work?\n",
    );
    let questions = ingest_parse_questions(&path);

    assert_eq!(questions.len(), 2);
    assert_eq!(questions[0], "What is the architecture?");
}

/// [inferred] Numbered and bulleted lines are both accepted in one file, while
/// headings and free prose are skipped.
#[test]
fn test_parse_mixed_format_questions() {
    let dir = TempDir::new().unwrap();
    let path = create_questions_file(
        dir.path(),
        "q.md",
        "# Questions\n\n1. First question\n2. Second question\n\nSome notes here\n\n- Third question\n* Fourth question\n",
    );
    let questions = ingest_parse_questions(&path);

    // Should get 4 questions, skip header and notes
    assert_eq!(questions.len(), 4);
    assert_eq!(questions[0], "First question");
    assert_eq!(questions[3], "Fourth question");
}

/// [inferred] An empty questions file yields no questions rather than an error.
#[test]
fn test_parse_empty_questions_file() {
    let dir = TempDir::new().unwrap();
    let path = create_questions_file(dir.path(), "q.md", "");
    let questions = ingest_parse_questions(&path);
    assert!(questions.is_empty());
}

/// [inferred] `1)` numbering is accepted like `1.` numbering.
#[test]
fn test_parse_questions_with_parenthesis_numbering() {
    let dir = TempDir::new().unwrap();
    let path = create_questions_file(
        dir.path(),
        "q.md",
        "1) First question\n2) Second question\n",
    );
    let questions = ingest_parse_questions(&path);
    assert_eq!(questions.len(), 2);
    assert_eq!(questions[0], "First question");
}

// ---- Token estimation tests ----

/// [inferred] Empty text estimates to zero tokens.
#[test]
fn test_approx_tokens_empty() {
    assert_eq!(ingest_approx_tokens(""), 0);
}

/// [inferred] A five-character word estimates to a small non-zero count. The
/// bounds are loose so the test does not pin the exact rounding.
#[test]
fn test_approx_tokens_short() {
    // "hello" = 5 chars, (5+3)/4 = 2 tokens
    let tokens = ingest_approx_tokens("hello");
    assert!(
        tokens > 0 && tokens < 5,
        "Short string should be 1-4 tokens"
    );
}

/// [inferred] Longer text estimates to more tokens than shorter text.
#[test]
fn test_approx_tokens_proportional() {
    let short = ingest_approx_tokens("hello world");
    let long =
        ingest_approx_tokens("hello world this is a much longer string with many more words");
    assert!(long > short, "Longer text should have more tokens");
}

/// [inferred] Summing the estimate over the walked sample corpus gives a
/// non-zero total.
#[test]
fn test_approx_corpus_tokens() {
    let dir = create_test_corpus();
    let docs = ingest_walk_directory(dir.path());
    let total = docs
        .iter()
        .map(|d| ingest_approx_tokens(&d.content))
        .sum::<usize>();
    assert!(total > 0, "Corpus should have non-zero tokens");
}

// ---- Chunking tests ----

/// [inferred] Text within the budget comes back as one unchanged chunk.
#[test]
fn test_chunk_small_text_returns_single() {
    let chunks = ingest_chunk_text("Hello world", 100);
    assert_eq!(chunks.len(), 1);
    assert_eq!(chunks[0], "Hello world");
}

/// [inferred] Text over the budget splits into several chunks, none of which
/// begins with a paragraph break.
#[test]
fn test_chunk_respects_paragraph_boundaries() {
    let text = "Paragraph one.\n\nParagraph two.\n\nParagraph three.";
    // With very small max, should split at paragraph boundaries
    let chunks = ingest_chunk_text(text, 10);
    assert!(chunks.len() > 1, "Should split into multiple chunks");

    // Each chunk should contain complete paragraphs (no mid-paragraph splits)
    for chunk in &chunks {
        assert!(
            !chunk.starts_with("\n\n"),
            "Chunk should not start with double newline"
        );
    }
}

/// [inferred] A single line longer than the budget is hard-split, with every
/// chunk near the limit and no characters lost.
#[test]
fn test_chunk_enforces_size_limit_on_long_lines() {
    // A single line longer than the max — must be hard-split
    let long_line = "x".repeat(200);
    let chunks = ingest_chunk_text(&long_line, 10); // 10 tokens = ~40 chars

    for chunk in &chunks {
        assert!(
            chunk.len() <= 44, // 40 chars + small rounding tolerance
            "Chunk exceeds limit: {} chars (max ~40)",
            chunk.len()
        );
    }
    // All content must be preserved
    let reassembled: String = chunks.iter().flat_map(|c| c.chars()).collect();
    assert_eq!(reassembled.len(), 200, "All content must be preserved");
}

/// [inferred] A very small budget never produces a blank chunk.
#[test]
fn test_chunk_no_empty_chunks() {
    let text = "A\n\nB\n\nC\n\nD\n\nE";
    let chunks = ingest_chunk_text(text, 2);
    for chunk in &chunks {
        assert!(!chunk.trim().is_empty(), "No empty chunks allowed");
    }
}

/// [inferred] Every paragraph of the input appears in some chunk.
#[test]
fn test_chunk_preserves_all_content() {
    let text = "First paragraph with some content.\n\nSecond paragraph with different content.\n\nThird paragraph here.";
    let chunks = ingest_chunk_text(text, 20);

    // All original content should appear somewhere in the chunks
    assert!(
        chunks.iter().any(|c| c.contains("First paragraph")),
        "First paragraph must appear"
    );
    assert!(
        chunks.iter().any(|c| c.contains("Second paragraph")),
        "Second paragraph must appear"
    );
    assert!(
        chunks.iter().any(|c| c.contains("Third paragraph")),
        "Third paragraph must appear"
    );
}

/// [inferred] Two sections that fit separately but not together split at the
/// heading, and each chunk keeps its heading with its body.
#[test]
fn test_chunk_splits_on_heading_boundaries() {
    // Two sections that each fit comfortably within the budget but the
    // combined text exceeds it — chunker should split at the heading.
    let section_a = "content-a ".repeat(15); // ~150 chars
    let section_b = "content-b ".repeat(15); // ~150 chars
    let text = format!("## Section A\n\n{section_a}\n\n## Section B\n\n{section_b}");

    // Budget: ~60 tokens = ~240 chars. Each section ~165 chars (fits whole).
    // Combined ~330+ chars exceeds; expect split at heading.
    let chunks = ingest_chunk_text(&text, 60);

    assert!(
        chunks.len() >= 2,
        "expected at least 2 chunks split at heading boundary, got {}: {:?}",
        chunks.len(),
        chunks
    );
    assert!(
        chunks
            .iter()
            .any(|c| c.contains("## Section A") && c.contains("content-a")),
        "Section A chunk should carry its heading and body; chunks were: {:?}",
        chunks
    );
    assert!(
        chunks
            .iter()
            .any(|c| c.contains("## Section B") && c.contains("content-b")),
        "Section B chunk should carry its heading and body; chunks were: {:?}",
        chunks
    );
}

/// [inferred] Oversized text without headings still splits, and no heading text
/// is invented.
#[test]
fn test_chunk_falls_back_to_paragraphs_when_no_headings() {
    // No headings present — chunker should use paragraph-based splitting.
    let big = "a ".repeat(200);
    let chunks = ingest_chunk_text(&big, 40);
    assert!(chunks.len() >= 2, "oversized plain text should split");
    // No heading characters in output
    assert!(chunks.iter().all(|c| !c.contains("## ")));
}

/// [inferred] A single section larger than the budget is split inside the
/// section.
#[test]
fn test_chunk_splits_oversized_section_internally() {
    // One single huge section that exceeds the budget on its own.
    let big_content = "line of content. ".repeat(200);
    let text = format!("## Big\n\n{big_content}");
    let chunks = ingest_chunk_text(&text, 40);
    assert!(
        chunks.len() >= 2,
        "oversized section should be split internally"
    );
}

// ---- Markdown stripping tests ----

/// [inferred] Heading markers of levels one to three are removed and the
/// heading text kept.
#[test]
fn test_strip_markdown_headers() {
    assert_eq!(
        ingest_strip_markdown("## Hello World").trim(),
        "Hello World"
    );
    assert_eq!(
        ingest_strip_markdown("### Sub heading").trim(),
        "Sub heading"
    );
    assert_eq!(ingest_strip_markdown("# Top level").trim(), "Top level");
}

/// [inferred] Bold markers are removed and the emphasised text kept.
#[test]
fn test_strip_markdown_bold() {
    assert_eq!(
        ingest_strip_markdown("This is **bold** text").trim(),
        "This is bold text"
    );
}

/// [inferred] A link is reduced to its link text; the URL is dropped.
#[test]
fn test_strip_markdown_links() {
    assert_eq!(
        ingest_strip_markdown("See [docs](https://example.com) here").trim(),
        "See docs here"
    );
}

/// [inferred] An image is reduced to its alt text; the target is dropped.
#[test]
fn test_strip_markdown_images() {
    assert_eq!(
        ingest_strip_markdown("Look ![alt text](image.png) here").trim(),
        "Look alt text here"
    );
}

/// [inferred] Backticks are removed and the code text kept.
#[test]
fn test_strip_markdown_inline_code() {
    assert_eq!(
        ingest_strip_markdown("Use `cargo build` here").trim(),
        "Use cargo build here"
    );
}

/// [inferred] A `---` rule is removed while the lines around it stay.
#[test]
fn test_strip_markdown_horizontal_rule() {
    let result = ingest_strip_markdown("Above\n---\nBelow");
    assert!(!result.contains("---"));
    assert!(result.contains("Above"));
    assert!(result.contains("Below"));
}

/// [inferred] Text with no Markdown passes through unchanged apart from
/// surrounding whitespace.
#[test]
fn test_strip_markdown_preserves_plain_text() {
    let plain = "This is plain text with no markdown formatting at all.";
    assert_eq!(ingest_strip_markdown(plain).trim(), plain);
}

/// [inferred] Bold markers and whitespace wrapped around an LLM field value are
/// removed; plain values are unchanged.
#[test]
fn test_strip_field_markers() {
    assert_eq!(
        ingest_strip_field_markers("** some answer **"),
        "some answer"
    );
    assert_eq!(ingest_strip_field_markers("**HIGH**"), "HIGH");
    assert_eq!(ingest_strip_field_markers("plain text"), "plain text");
    assert_eq!(ingest_strip_field_markers("  **wrapped**  "), "wrapped");
}

// ---- Provenance tests ----

/// [inferred] The same source and excerpt always produce the same content hash.
#[test]
fn test_citation_hash_deterministic() {
    let c1 = ingest_citation_new("file.md", "some excerpt");
    let c2 = ingest_citation_new("file.md", "some excerpt");
    assert_eq!(
        c1.content_hash, c2.content_hash,
        "Same content should produce same hash"
    );
}

/// [inferred] Different excerpts produce different content hashes.
#[test]
fn test_citation_hash_different_for_different_content() {
    let c1 = ingest_citation_new("file.md", "excerpt one");
    let c2 = ingest_citation_new("file.md", "excerpt two");
    assert_ne!(
        c1.content_hash, c2.content_hash,
        "Different content should produce different hash"
    );
}

/// [inferred] The content hash is a twelve-character truncation of the SHA-256
/// digest.
#[test]
fn test_citation_hash_length() {
    let c = ingest_citation_new("file.md", "test");
    assert_eq!(
        c.content_hash.len(),
        12,
        "Hash should be 12 characters (truncated SHA256)"
    );
}

/// [inferred] The summary counts answers per confidence level and reports zero
/// for a level with no answers.
#[test]
fn test_coverage_summary_counts() {
    use ingest::provenance::{Confidence, CoverageSummary};

    let answers = vec![
        make_answer("q1", Confidence::High),
        make_answer("q2", Confidence::High),
        make_answer("q3", Confidence::Supported),
        make_answer("q4", Confidence::Gap),
        make_answer("q5", Confidence::Conflicted),
    ];

    let summary = CoverageSummary::from_answers(&answers);
    assert_eq!(summary.total_questions, 5);
    assert_eq!(summary.high, 2);
    assert_eq!(summary.supported, 1);
    assert_eq!(summary.gaps, 1);
    assert_eq!(summary.conflicted, 1);
    assert_eq!(summary.inferred, 0);
}

/// [inferred] No answers gives a summary with zero questions.
#[test]
fn test_coverage_summary_empty() {
    use ingest::provenance::CoverageSummary;
    let summary = CoverageSummary::from_answers(&[]);
    assert_eq!(summary.total_questions, 0);
}

// ---- Output tests ----

/// [inferred] The Markdown report opens with its title and names the strategy
/// used.
#[test]
fn test_markdown_output_contains_header() {
    let result = make_test_result();
    let md = ingest::output::to_markdown(&result);
    assert!(md.contains("# Ingest Report"));
    assert!(md.contains("**Strategy:** pack"));
}

/// [inferred] The Markdown report includes the coverage summary table.
#[test]
fn test_markdown_output_contains_coverage_table() {
    let result = make_test_result();
    let md = ingest::output::to_markdown(&result);
    assert!(md.contains("Coverage Summary"));
    assert!(md.contains("| Total questions |"));
}

/// [inferred] The Markdown report lists each question with its answer under a
/// numbered heading.
#[test]
fn test_markdown_output_contains_answers() {
    let result = make_test_result();
    let md = ingest::output::to_markdown(&result);
    assert!(md.contains("### Q1:"));
    assert!(md.contains("test question"));
    assert!(md.contains("test answer"));
}

/// [inferred] A result with a gap answer makes the Markdown report carry a
/// warning.
#[test]
fn test_markdown_output_gap_warning() {
    use ingest::provenance::{Confidence, CoverageSummary, IngestResult};

    let answers = vec![make_answer("question", Confidence::Gap)];
    let result = IngestResult {
        strategy_used: "pack".to_string(),
        total_files: 1,
        total_tokens: 100,
        coverage_summary: CoverageSummary::from_answers(&answers),
        answers,
    };

    let md = ingest::output::to_markdown(&result);
    assert!(md.contains("Warning"), "Should warn about gaps");
}

/// [inferred] The JSON report parses and carries the strategy and file count.
#[test]
fn test_json_output_valid() {
    let result = make_test_result();
    let json = ingest::output::to_json(&result).unwrap();
    let parsed: serde_json::Value = serde_json::from_str(&json).unwrap();
    assert_eq!(parsed["strategy_used"], "pack");
    assert_eq!(parsed["total_files"], 5);
}

/// [inferred] The JSON report deserializes back into an equivalent
/// `IngestResult`.
#[test]
fn test_json_output_roundtrip() {
    let result = make_test_result();
    let json = ingest::output::to_json(&result).unwrap();
    let deserialized: ingest::provenance::IngestResult = serde_json::from_str(&json).unwrap();
    assert_eq!(deserialized.strategy_used, result.strategy_used);
    assert_eq!(deserialized.total_files, result.total_files);
    assert_eq!(deserialized.answers.len(), result.answers.len());
}

// ---- SQLite store tests ----

/// [inferred] Creating the schema in an in-memory database succeeds.
#[test]
fn test_database_init() {
    let db = ingest::store::Database::open(Path::new(":memory:")).unwrap();
    db.init().unwrap();
    // Should not panic — tables created successfully
}

/// [inferred] Inserting a chunk with an embedding returns a positive row id.
#[test]
fn test_database_insert_and_retrieve() {
    let db = ingest::store::Database::open(Path::new(":memory:")).unwrap();
    db.init().unwrap();

    let embedding = vec![0.1f32, 0.2, 0.3, 0.4];
    let id = db
        .insert_document("test.md", 0, "test content", 10, Some(&embedding))
        .unwrap();
    assert!(id > 0);
}

/// [inferred] Inserting a chunk without an embedding is allowed and returns a
/// positive row id.
#[test]
fn test_database_insert_without_embedding() {
    let db = ingest::store::Database::open(Path::new(":memory:")).unwrap();
    db.init().unwrap();

    let id = db
        .insert_document("test.md", 0, "test content", 10, None)
        .unwrap();
    assert!(id > 0);
}

/// [inferred] Similarity search ranks the exact match first and the nearest
/// other vector second, and honours `top_k`.
#[test]
fn test_cosine_similarity_search() {
    let db = ingest::store::Database::open(Path::new(":memory:")).unwrap();
    db.init().unwrap();

    // Insert documents with known embeddings
    let emb_a = vec![1.0f32, 0.0, 0.0, 0.0];
    let emb_b = vec![0.0f32, 1.0, 0.0, 0.0];
    let emb_c = vec![0.9f32, 0.1, 0.0, 0.0]; // similar to A

    db.insert_document("a.md", 0, "content a", 10, Some(&emb_a))
        .unwrap();
    db.insert_document("b.md", 0, "content b", 10, Some(&emb_b))
        .unwrap();
    db.insert_document("c.md", 0, "content c", 10, Some(&emb_c))
        .unwrap();

    // Query similar to A
    let query = vec![1.0f32, 0.0, 0.0, 0.0];
    let results = db.find_similar(&query, 2).unwrap();

    assert_eq!(results.len(), 2);
    // a.md should be most similar (exact match)
    assert_eq!(results[0].source_file, "a.md");
    assert!(
        (results[0].similarity - 1.0).abs() < 0.01,
        "Exact match should be ~1.0"
    );
    // c.md should be second (close to A)
    assert_eq!(results[1].source_file, "c.md");
    assert!(
        results[1].similarity > 0.9,
        "Similar vector should score high"
    );
}

/// [inferred] An orthogonal vector scores about zero and ranks after the exact
/// match.
#[test]
fn test_cosine_similarity_orthogonal() {
    let db = ingest::store::Database::open(Path::new(":memory:")).unwrap();
    db.init().unwrap();

    let emb_x = vec![1.0f32, 0.0];
    let emb_y = vec![0.0f32, 1.0];

    db.insert_document("x.md", 0, "x content", 5, Some(&emb_x))
        .unwrap();
    db.insert_document("y.md", 0, "y content", 5, Some(&emb_y))
        .unwrap();

    let query = vec![1.0f32, 0.0];
    let results = db.find_similar(&query, 2).unwrap();

    assert_eq!(results[0].source_file, "x.md");
    assert!((results[0].similarity - 1.0).abs() < 0.01);
    assert!(
        results[1].similarity.abs() < 0.01,
        "Orthogonal vectors should have ~0 similarity"
    );
}

/// [inferred] A NaN embedding is rejected at insert with a `non-finite` error,
/// and search still works on the valid rows. The name predates insert-time
/// validation.
#[test]
fn test_find_similar_nan_embeddings_no_panic() {
    let db = ingest::store::Database::open(Path::new(":memory:")).unwrap();
    db.init().unwrap();

    // NaN embeddings are rejected at insert time — boundary validation
    // is cleaner than silently degrading similarity to 0.
    let nan_emb = vec![f32::NAN, 0.0, 1.0];
    let err = db
        .insert_document("nan.md", 0, "nan content", 5, Some(&nan_emb))
        .expect_err("insert with NaN embedding must fail");
    let msg = format!("{err}");
    assert!(
        msg.contains("non-finite"),
        "error should mention non-finite; got: {msg}"
    );

    // A valid embedding still inserts and retrieves normally.
    let good_emb = vec![1.0f32, 0.0, 0.0];
    db.insert_document("good.md", 0, "good content", 5, Some(&good_emb))
        .unwrap();

    let query = vec![1.0f32, 0.0, 0.0];
    let results = db.find_similar(&query, 2).unwrap();
    assert_eq!(results.len(), 1);
    assert_eq!(results[0].source_file, "good.md");
    assert!((results[0].similarity - 1.0).abs() < 0.01);
}

/// [inferred] An infinite embedding is rejected at insert with a `non-finite`
/// error, and search still works on the valid rows.
#[test]
fn test_find_similar_inf_embeddings_no_panic() {
    let db = ingest::store::Database::open(Path::new(":memory:")).unwrap();
    db.init().unwrap();

    let inf_emb = vec![f32::INFINITY, 0.0];
    let err = db
        .insert_document("inf.md", 0, "inf content", 5, Some(&inf_emb))
        .expect_err("insert with Inf embedding must fail");
    assert!(format!("{err}").contains("non-finite"));

    let good_emb = vec![1.0f32, 0.0];
    db.insert_document("good.md", 0, "good content", 5, Some(&good_emb))
        .unwrap();

    let query = vec![1.0f32, 0.0];
    let results = db.find_similar(&query, 2).unwrap();
    assert_eq!(results.len(), 1);
}

/// [inferred] Searching an empty database returns no results rather than an
/// error.
#[test]
fn test_find_similar_empty_db() {
    let db = ingest::store::Database::open(Path::new(":memory:")).unwrap();
    db.init().unwrap();

    let query = vec![1.0f32, 0.0, 0.0];
    let results = db.find_similar(&query, 5).unwrap();
    assert!(results.is_empty());
}

/// [inferred] Search returns exactly `top_k` results when more rows exist.
#[test]
fn test_find_similar_top_k_limit() {
    let db = ingest::store::Database::open(Path::new(":memory:")).unwrap();
    db.init().unwrap();

    // Seed with non-zero-norm embeddings (cosine distance is undefined on
    // zero vectors). The ordering is deterministic via the first component.
    for i in 1..=10 {
        let emb = vec![i as f32, 0.1, 0.0];
        db.insert_document(&format!("{}.md", i), 0, "content", 5, Some(&emb))
            .unwrap();
    }

    let query = vec![5.0f32, 0.1, 0.0];
    let results = db.find_similar(&query, 3).unwrap();
    assert_eq!(results.len(), 3, "Should return exactly top_k results");
}

// ---- Metadata store tests ----

/// [inferred] A metadata value can be read back after it is set.
#[test]
fn test_metadata_set_and_get() {
    let db = ingest::store::Database::open(Path::new(":memory:")).unwrap();
    db.init().unwrap();
    db.set_metadata("embedding_model", "mxbai-embed-large")
        .unwrap();
    let val = db.get_metadata("embedding_model").unwrap();
    assert_eq!(val, Some("mxbai-embed-large".to_string()));
}

/// [inferred] Reading an unset metadata key returns `None` rather than an
/// error.
#[test]
fn test_metadata_missing_key_returns_none() {
    let db = ingest::store::Database::open(Path::new(":memory:")).unwrap();
    db.init().unwrap();
    let val = db.get_metadata("nonexistent").unwrap();
    assert_eq!(val, None);
}

/// [inferred] Setting an existing metadata key replaces its value.
#[test]
fn test_metadata_upsert() {
    let db = ingest::store::Database::open(Path::new(":memory:")).unwrap();
    db.init().unwrap();
    db.set_metadata("embedding_model", "old-model").unwrap();
    db.set_metadata("embedding_model", "new-model").unwrap();
    let val = db.get_metadata("embedding_model").unwrap();
    assert_eq!(val, Some("new-model".to_string()));
}

/// [inferred] The check passes when the stored embedding model and provider
/// equal the current ones.
#[test]
fn test_check_model_match_passes() {
    let db = ingest::store::Database::open(Path::new(":memory:")).unwrap();
    db.init().unwrap();
    db.set_metadata("embedding_model", "mxbai-embed-large")
        .unwrap();
    db.set_metadata("embedding_provider", "ollama").unwrap();
    let result = db.check_model_match("mxbai-embed-large", "ollama");
    assert!(result.is_ok());
}

/// [inferred] The check fails on a different model and names both the stored
/// and the current model in the error.
#[test]
fn test_check_model_match_fails_on_mismatch() {
    let db = ingest::store::Database::open(Path::new(":memory:")).unwrap();
    db.init().unwrap();
    db.set_metadata("embedding_model", "mxbai-embed-large")
        .unwrap();
    db.set_metadata("embedding_provider", "ollama").unwrap();
    let result = db.check_model_match("text-embedding-3-small", "github");
    assert!(result.is_err());
    let err = result.unwrap_err().to_string();
    assert!(
        err.contains("mxbai-embed-large"),
        "Should mention stored model: {}",
        err
    );
    assert!(
        err.contains("text-embedding-3-small"),
        "Should mention current model: {}",
        err
    );
}

/// [inferred] The check passes when no model has been recorded yet.
#[test]
fn test_check_model_match_passes_on_empty_db() {
    let db = ingest::store::Database::open(Path::new(":memory:")).unwrap();
    db.init().unwrap();
    let result = db.check_model_match("any-model", "any-provider");
    assert!(result.is_ok());
}

/// [inferred] Deleting by source file removes every chunk of that file and
/// leaves other files alone.
#[test]
fn test_delete_by_source_file() {
    let db = ingest::store::Database::open(Path::new(":memory:")).unwrap();
    db.init().unwrap();
    let emb = vec![1.0f32, 0.0, 0.0];
    db.insert_document("file_a.md", 0, "chunk 0", 10, Some(&emb))
        .unwrap();
    db.insert_document("file_a.md", 1, "chunk 1", 10, Some(&emb))
        .unwrap();
    db.insert_document("file_b.md", 0, "other", 10, Some(&emb))
        .unwrap();
    let deleted = db.delete_by_source_file("file_a.md").unwrap();
    assert_eq!(deleted, 2);
    let results = db.find_similar(&[1.0, 0.0, 0.0], 10).unwrap();
    assert_eq!(results.len(), 1);
    assert_eq!(results[0].source_file, "file_b.md");
}

/// [inferred] `init` refuses a legacy v1 schema until `drop_legacy_schema`
/// removes it; after that the database works as new. Uses a file on disk so
/// the legacy table written through a plain connection is visible to
/// `Database::open`.
#[test]
fn test_rebuild_migrates_legacy_v1_schema() {
    let dir = TempDir::new().unwrap();
    let db_path = dir.path().join("legacy.db");
    {
        let conn = rusqlite::Connection::open(&db_path).unwrap();
        conn.execute_batch(
            "CREATE TABLE documents (
                id INTEGER PRIMARY KEY,
                source_file TEXT, chunk_index INTEGER,
                content TEXT, token_count INTEGER,
                embedding BLOB
            );
            INSERT INTO documents VALUES (1, 'old.md', 0, 'old', 3, x'00');",
        )
        .unwrap();
    }

    let db = ingest::store::Database::open(&db_path).unwrap();
    // Without rebuild, init must keep refusing the legacy schema.
    assert!(db.init().is_err());
    // The rebuild path drops the legacy schema so init can recreate v2.
    db.drop_legacy_schema().unwrap();
    db.init().unwrap();
    let emb = vec![1.0f32, 0.0, 0.0];
    db.insert_document("new.md", 0, "fresh", 5, Some(&emb))
        .unwrap();
    let results = db.find_similar(&[1.0, 0.0, 0.0], 10).unwrap();
    assert_eq!(results.len(), 1);
    assert_eq!(results[0].source_file, "new.md");
}

// ---- Pack strategy tests ----

/// [inferred] The packed corpus wraps each file's content between a header
/// naming the file and an end marker.
#[test]
fn test_pack_corpus_format() {
    let docs = vec![
        ingest::walk::Document {
            absolute_path: "/tmp/a.md".to_string(),
            relative_path: "a.md".to_string(),
            content: "Content A".to_string(),
        },
        ingest::walk::Document {
            absolute_path: "/tmp/b.md".to_string(),
            relative_path: "b.md".to_string(),
            content: "Content B".to_string(),
        },
    ];

    let packed = ingest::strategy::pack::pack_corpus(&docs);

    assert!(
        packed.contains("│── file: a.md ──│"),
        "Should contain file header"
    );
    assert!(packed.contains("Content A"), "Should contain file content");
    assert!(packed.contains("│── file: b.md ──│"));
    assert!(packed.contains("Content B"));
    assert!(packed.contains("│── end ──│"), "Should contain end marker");
}

/// [inferred] Packing no documents gives an empty string.
#[test]
fn test_pack_corpus_empty() {
    let packed = ingest::strategy::pack::pack_corpus(&[]);
    assert!(packed.is_empty());
}

// ---- Provider / Config tests ----

/// [inferred] With no settings, both providers are Ollama with its default
/// models.
#[test]
fn test_config_default_provider_is_ollama() {
    let map = std::collections::HashMap::new();
    let cfg = ingest::config::Config::from_map(&map).unwrap();
    assert_eq!(cfg.embedding_provider, "ollama");
    assert_eq!(cfg.llm_provider, "ollama");
    assert_eq!(cfg.embedding_model, "mxbai-embed-large");
    assert_eq!(cfg.llm_model, "qwen3:14b");
}

/// [inferred] Selecting the GitHub provider with a token picks the GitHub
/// default models and endpoint.
#[test]
fn test_config_github_provider_defaults() {
    let mut map = std::collections::HashMap::new();
    map.insert("EMBEDDING_PROVIDER".to_string(), "github".to_string());
    map.insert("LLM_PROVIDER".to_string(), "github".to_string());
    map.insert("GITHUB_TOKEN".to_string(), "ghp_test123".to_string());
    let cfg = ingest::config::Config::from_map(&map).unwrap();
    assert_eq!(cfg.embedding_provider, "github");
    assert_eq!(cfg.llm_provider, "github");
    assert_eq!(cfg.embedding_model, "text-embedding-3-small");
    assert_eq!(cfg.llm_model, "gpt-4o");
    assert_eq!(cfg.github_token.as_deref(), Some("ghp_test123"));
    assert_eq!(
        cfg.github_models_url,
        "https://models.inference.ai.azure.com"
    );
}

/// [inferred] Selecting the GitHub provider without a token is an error that
/// names `GITHUB_TOKEN`.
#[test]
fn test_config_github_provider_missing_token_errors() {
    let mut map = std::collections::HashMap::new();
    map.insert("EMBEDDING_PROVIDER".to_string(), "github".to_string());
    let result = ingest::config::Config::from_map(&map);
    assert!(result.is_err());
    let err = result.unwrap_err().to_string();
    assert!(
        err.contains("GITHUB_TOKEN"),
        "Error should mention GITHUB_TOKEN: {}",
        err
    );
}

/// [inferred] An explicit `EMBEDDING_MODEL` wins over the provider's default
/// model.
#[test]
fn test_config_explicit_model_overrides_provider_default() {
    let mut map = std::collections::HashMap::new();
    map.insert("EMBEDDING_PROVIDER".to_string(), "github".to_string());
    map.insert("GITHUB_TOKEN".to_string(), "ghp_test123".to_string());
    map.insert(
        "EMBEDDING_MODEL".to_string(),
        "text-embedding-3-large".to_string(),
    );
    let cfg = ingest::config::Config::from_map(&map).unwrap();
    assert_eq!(cfg.embedding_model, "text-embedding-3-large");
}

/// [inferred] The default configuration builds an embedder and an LLM that
/// report the configured model names. Construction makes no network call.
#[test]
fn test_create_ollama_providers() {
    let map = std::collections::HashMap::new();
    let cfg = ingest::config::Config::from_map(&map).unwrap();
    let (embedder, llm) = ingest::llm::create_providers(&cfg).unwrap();
    assert_eq!(embedder.model_name(), "mxbai-embed-large");
    assert_eq!(llm.model_name(), "qwen3:14b");
}

// ---- Config tests (use from_map to avoid env var races) ----

/// [inferred] An empty map yields the default URL, models and context budget.
#[test]
fn test_config_defaults() {
    let empty: std::collections::HashMap<String, String> = std::collections::HashMap::new();
    let cfg = ingest::config::Config::from_map(&empty).unwrap();
    assert_eq!(cfg.llm_url, "http://localhost:11434");
    assert_eq!(cfg.llm_model, "qwen3:14b");
    assert_eq!(cfg.embedding_model, "mxbai-embed-large");
    assert_eq!(cfg.max_context_tokens, 80_000);
}

/// [inferred] Supplied settings are used, and unset settings keep their
/// defaults.
#[test]
fn test_config_override() {
    let mut map = std::collections::HashMap::new();
    map.insert("LLM_URL".to_string(), "http://localhost:11434".to_string());
    map.insert("LLM_MODEL".to_string(), "llama3".to_string());

    let cfg = ingest::config::Config::from_map(&map).unwrap();
    assert_eq!(cfg.llm_url, "http://localhost:11434");
    assert_eq!(cfg.llm_model, "llama3");
    // Unset fields should still get defaults
    assert_eq!(cfg.embedding_model, "mxbai-embed-large");
}

/// [inferred] An unparsable `MAX_CONTEXT_TOKENS` falls back to the default
/// instead of failing.
#[test]
fn test_config_invalid_max_tokens_falls_back_with_warning() {
    let mut map = std::collections::HashMap::new();
    map.insert("MAX_CONTEXT_TOKENS".to_string(), "not_a_number".to_string());

    let cfg = ingest::config::Config::from_map(&map).unwrap();
    assert_eq!(
        cfg.max_context_tokens, 80_000,
        "Should fall back to default on invalid value"
    );
}

// ---- Merkle tree tests ----

/// [inferred] Building a tree over the sample corpus gives a root hash and an
/// entry per tracked file.
#[test]
fn test_merkle_tree_build() {
    use ingest::merkle::MerkleTree;
    let dir = create_test_corpus();
    let tree = MerkleTree::build(dir.path(), None).unwrap();
    assert!(!tree.root_hash.is_empty());
    assert!(tree.files.len() >= 4);
}

/// [inferred] DOCX and PDF files are tracked even though they contain null
/// bytes, so `init` embeds them.
#[test]
fn test_merkle_tree_includes_binary_extractable_formats() {
    use ingest::merkle::MerkleTree;
    let dir = create_test_corpus();
    // DOCX is a zip archive and real PDFs carry compressed streams — both
    // contain null bytes. They must still be tracked so init embeds them.
    std::fs::write(dir.path().join("report.docx"), b"PK\x03\x04\x00\x00binary").unwrap();
    std::fs::write(dir.path().join("paper.pdf"), b"%PDF-1.4\n\x00\x00stream").unwrap();
    let tree = MerkleTree::build(dir.path(), None).unwrap();
    assert!(
        tree.files.contains_key("report.docx"),
        "docx missing from merkle tree"
    );
    assert!(
        tree.files.contains_key("paper.pdf"),
        "pdf missing from merkle tree"
    );
}

/// [inferred] With `rebuild`, every file is reported as new even when the trees
/// are identical, because the database was cleared.
#[test]
fn test_changes_for_run_rebuild_treats_all_files_as_new() {
    use ingest::merkle::{changes_for_run, FileChange, MerkleTree};
    let dir = create_test_corpus();
    let tree1 = MerkleTree::build(dir.path(), None).unwrap();
    let tree2 = MerkleTree::build(dir.path(), Some(&tree1)).unwrap();
    // Unchanged corpus: a plain diff is empty, but rebuild clears the DB
    // first, so every file must be re-embedded.
    assert!(tree1.diff(&tree2).is_empty());
    let changes = changes_for_run(Some(&tree1), &tree2, true);
    assert_eq!(changes.len(), tree2.files.len());
    assert!(changes.iter().all(|c| matches!(c, FileChange::New { .. })));
}

/// [inferred] Without `rebuild`, only the difference between the two trees is
/// reported.
#[test]
fn test_changes_for_run_no_rebuild_uses_diff() {
    use ingest::merkle::{changes_for_run, FileChange, MerkleTree};
    let dir = create_test_corpus();
    let tree1 = MerkleTree::build(dir.path(), None).unwrap();
    std::fs::write(dir.path().join("new_file.md"), "new content").unwrap();
    let tree2 = MerkleTree::build(dir.path(), Some(&tree1)).unwrap();
    let changes = changes_for_run(Some(&tree1), &tree2, false);
    assert_eq!(changes.len(), 1);
    assert!(matches!(&changes[0], FileChange::New { path } if path == "new_file.md"));
}

/// [inferred] Two builds of an unchanged corpus share a root hash and diff to
/// nothing.
#[test]
fn test_merkle_tree_no_changes() {
    use ingest::merkle::MerkleTree;
    let dir = create_test_corpus();
    let tree1 = MerkleTree::build(dir.path(), None).unwrap();
    let tree2 = MerkleTree::build(dir.path(), Some(&tree1)).unwrap();
    assert_eq!(tree1.root_hash, tree2.root_hash);
    let changes = tree1.diff(&tree2);
    assert!(changes.is_empty(), "No files changed, diff should be empty");
}

/// [inferred] An added file changes the root hash and appears as one `New`
/// change.
#[test]
fn test_merkle_tree_detects_new_file() {
    use ingest::merkle::{FileChange, MerkleTree};
    let dir = create_test_corpus();
    let tree1 = MerkleTree::build(dir.path(), None).unwrap();
    std::fs::write(dir.path().join("new_file.md"), "new content").unwrap();
    let tree2 = MerkleTree::build(dir.path(), Some(&tree1)).unwrap();
    assert_ne!(tree1.root_hash, tree2.root_hash);
    let changes = tree1.diff(&tree2);
    let new_files: Vec<_> = changes
        .iter()
        .filter(|c| matches!(c, FileChange::New { .. }))
        .collect();
    assert_eq!(new_files.len(), 1);
}

/// [inferred] A rewritten file changes the root hash and appears as one
/// `Modified` change. The short sleep makes the modification time differ, so
/// the build re-hashes the file instead of reusing the previous hash.
#[test]
fn test_merkle_tree_detects_modified_file() {
    use ingest::merkle::{FileChange, MerkleTree};
    let dir = create_test_corpus();
    let tree1 = MerkleTree::build(dir.path(), None).unwrap();
    std::thread::sleep(std::time::Duration::from_millis(50));
    std::fs::write(dir.path().join("notes.md"), "modified content here").unwrap();
    let tree2 = MerkleTree::build(dir.path(), Some(&tree1)).unwrap();
    assert_ne!(tree1.root_hash, tree2.root_hash);
    let changes = tree1.diff(&tree2);
    let modified: Vec<_> = changes
        .iter()
        .filter(|c| matches!(c, FileChange::Modified { .. }))
        .collect();
    assert_eq!(modified.len(), 1);
}

/// [inferred] A removed file changes the root hash and appears as one `Deleted`
/// change.
#[test]
fn test_merkle_tree_detects_deleted_file() {
    use ingest::merkle::{FileChange, MerkleTree};
    let dir = create_test_corpus();
    let tree1 = MerkleTree::build(dir.path(), None).unwrap();
    std::fs::remove_file(dir.path().join("notes.md")).unwrap();
    let tree2 = MerkleTree::build(dir.path(), Some(&tree1)).unwrap();
    assert_ne!(tree1.root_hash, tree2.root_hash);
    let changes = tree1.diff(&tree2);
    let deleted: Vec<_> = changes
        .iter()
        .filter(|c| matches!(c, FileChange::Deleted { .. }))
        .collect();
    assert_eq!(deleted.len(), 1);
}

/// [inferred] A rebuild against a previous tree gives every unchanged file the
/// same content hash as before.
#[test]
fn test_merkle_tree_mtime_fast_path() {
    use ingest::merkle::MerkleTree;
    let dir = create_test_corpus();
    let tree1 = MerkleTree::build(dir.path(), None).unwrap();
    let tree2 = MerkleTree::build(dir.path(), Some(&tree1)).unwrap();
    for (path, entry) in &tree2.files {
        let prev = tree1.files.get(path).unwrap();
        assert_eq!(
            entry.content_hash, prev.content_hash,
            "Hash should be reused for {}",
            path
        );
    }
}

/// [inferred] A tree survives a round trip through its JSON form.
#[test]
fn test_merkle_tree_serialize_roundtrip() {
    use ingest::merkle::MerkleTree;
    let dir = create_test_corpus();
    let tree = MerkleTree::build(dir.path(), None).unwrap();
    let json = tree.to_json().unwrap();
    let restored = MerkleTree::from_json(&json).unwrap();
    assert_eq!(tree.root_hash, restored.root_hash);
    assert_eq!(tree.files.len(), restored.files.len());
}

/// [inferred] Files under `.ingest` are left out of the tree, so saved state
/// never counts as a corpus change.
#[test]
fn test_merkle_tree_ignores_ingest_dir() {
    use ingest::merkle::MerkleTree;
    let dir = create_test_corpus();
    let ingest_dir = dir.path().join(".ingest");
    std::fs::create_dir_all(&ingest_dir).unwrap();
    std::fs::write(ingest_dir.join("merkle.json"), "{}").unwrap();
    let tree = MerkleTree::build(dir.path(), None).unwrap();
    let has_ingest = tree.files.keys().any(|k| k.contains(".ingest"));
    assert!(
        !has_ingest,
        ".ingest files should be excluded from the tree"
    );
}

// ---- Helpers ----

// Wrappers that call into the ingest crate
/// [inferred] Walks `path` with the library walker and unwraps, so a walk error
/// fails the calling test.
fn ingest_walk_directory(path: &Path) -> Vec<ingest::walk::Document> {
    ingest::walk::walk_directory(path).unwrap()
}

/// [inferred] Parses the questions file at `path` and unwraps the result.
fn ingest_parse_questions(path: &Path) -> Vec<String> {
    ingest::walk::parse_questions(path).unwrap()
}

/// [inferred] Forwards to the library's token estimate.
fn ingest_approx_tokens(text: &str) -> usize {
    ingest::tokens::approx_tokens(text)
}

/// [inferred] Forwards to the library's chunker.
fn ingest_chunk_text(text: &str, max_tokens: usize) -> Vec<String> {
    ingest::tokens::chunk_text(text, max_tokens)
}

/// [inferred] Forwards to the library's Markdown stripper.
fn ingest_strip_markdown(text: &str) -> String {
    ingest::markdown::strip_markdown(text)
}

/// [inferred] Forwards to the library's field-marker stripper.
fn ingest_strip_field_markers(text: &str) -> String {
    ingest::markdown::strip_field_markers(text)
}

/// [inferred] Builds a citation through the library constructor, which computes
/// the content hash.
fn ingest_citation_new(source: &str, excerpt: &str) -> ingest::provenance::Citation {
    ingest::provenance::Citation::new(source, excerpt)
}

/// [inferred] Builds an answer with the given confidence, fixed answer text and
/// no citations, for tests that only count confidence levels.
fn make_answer(
    question: &str,
    confidence: ingest::provenance::Confidence,
) -> ingest::provenance::Answer {
    ingest::provenance::Answer {
        question: question.to_string(),
        answer: "test answer".to_string(),
        confidence,
        citations: vec![],
        verification_note: None,
    }
}

/// [inferred] Builds a one-answer `pack` result with one citation, shared by
/// the output tests so their expected values agree.
fn make_test_result() -> ingest::provenance::IngestResult {
    use ingest::provenance::{Answer, Confidence, CoverageSummary, IngestResult};

    let answers = vec![Answer {
        question: "test question".to_string(),
        answer: "test answer".to_string(),
        confidence: Confidence::High,
        citations: vec![ingest::provenance::Citation::new("test.md", "test excerpt")],
        verification_note: None,
    }];

    IngestResult {
        strategy_used: "pack".to_string(),
        total_files: 5,
        total_tokens: 1000,
        coverage_summary: CoverageSummary::from_answers(&answers),
        answers,
    }
}

// ---- Init path convention ----

/// [inferred] The default database lives at `.ingest/db.sqlite` under the
/// corpus root.
#[test]
fn test_default_db_path_under_ingest_dir() {
    let dir = TempDir::new().unwrap();
    let derived = ingest::store::default_db_path(dir.path());
    assert_eq!(derived, dir.path().join(".ingest").join("db.sqlite"));
}

/// [inferred] The default path is derived without touching the filesystem, so a
/// root that does not exist yet still works.
#[test]
fn test_default_db_path_accepts_file_like_argument() {
    // init should still derive a sensible path even if the user passes
    // a path that doesn't exist yet; canonicalization is the caller's job.
    let p = Path::new("/tmp/nonexistent-corpus");
    let derived = ingest::store::default_db_path(p);
    assert_eq!(derived, p.join(".ingest").join("db.sqlite"));
}

/// [inferred] An explicit database path that exists is returned as given.
#[test]
fn test_resolve_db_path_uses_explicit_when_supplied() {
    let dir = TempDir::new().unwrap();
    let explicit = dir.path().join("custom.db");
    std::fs::write(&explicit, b"").unwrap();
    let resolved = ingest::store::resolve_db_path(Some(&explicit), dir.path()).unwrap();
    assert_eq!(resolved, explicit);
}

/// [inferred] With no explicit path, the database is found at the default
/// location under the search root.
#[test]
fn test_resolve_db_path_auto_locates_in_search_root() {
    let dir = TempDir::new().unwrap();
    let ingest_dir = dir.path().join(".ingest");
    std::fs::create_dir_all(&ingest_dir).unwrap();
    let db = ingest_dir.join("db.sqlite");
    std::fs::write(&db, b"").unwrap();

    let resolved = ingest::store::resolve_db_path(None, dir.path()).unwrap();
    assert_eq!(resolved, db);
}

/// [inferred] With no explicit path and no database, the error suggests running
/// `ingest init`.
#[test]
fn test_resolve_db_path_missing_auto_db_errors_helpfully() {
    let dir = TempDir::new().unwrap(); // no .ingest/db.sqlite
    let err = ingest::store::resolve_db_path(None, dir.path())
        .expect_err("expected error when no db present");
    let msg = format!("{}", err);
    assert!(
        msg.contains("ingest init"),
        "error should suggest `ingest init`; got: {msg}"
    );
}

/// [inferred] A missing explicit database path is an error that names the path.
#[test]
fn test_resolve_db_path_missing_explicit_db_errors_helpfully() {
    let dir = TempDir::new().unwrap();
    let missing = dir.path().join("nope.db");
    let err = ingest::store::resolve_db_path(Some(&missing), dir.path())
        .expect_err("expected error when explicit db missing");
    let msg = format!("{}", err);
    assert!(
        msg.contains("nope.db"),
        "error should name the path; got: {msg}"
    );
}

// ---- retrieve-only mode ----

/// [inferred] Builds an in-memory document whose absolute and relative paths
/// are both `rel`, for tests that never read the file from disk.
fn mk_doc(rel: &str, content: &str) -> ingest::walk::Document {
    ingest::walk::Document {
        absolute_path: rel.to_string(),
        relative_path: rel.to_string(),
        content: content.to_string(),
    }
}

/// [inferred] Retrieval without an LLM returns one list of chunks per question,
/// drawn from the embedded corpus.
#[tokio::test]
async fn test_retrieve_only_returns_chunks() {
    use ingest::llm::mock::MockEmbedder;

    let embedder = MockEmbedder::new("mock-embed", 8);

    let db = ingest::store::Database::open(std::path::Path::new(":memory:")).unwrap();
    db.init().unwrap();

    let corpus = vec![
        mk_doc("alpha.md", "alpha section about authentication"),
        mk_doc("beta.md", "beta section about networking"),
        mk_doc("gamma.md", "gamma section about storage"),
    ];
    ingest::store::embed_corpus(&db, &embedder, &corpus, 2000)
        .await
        .unwrap();

    let questions = vec!["authentication".to_string()];
    let results = ingest::strategy::query::retrieve_only(&db, &embedder, &questions, 10)
        .await
        .unwrap();

    assert_eq!(results.len(), 1, "one result list per question");
    assert!(!results[0].is_empty(), "should return at least one chunk");

    // Each chunk carries the source_file we embedded with.
    let files: std::collections::HashSet<_> =
        results[0].iter().map(|c| c.source_file.as_str()).collect();
    assert!(
        files
            .iter()
            .any(|f| *f == "alpha.md" || *f == "beta.md" || *f == "gamma.md"),
        "chunks should be sourced from the embedded corpus; got: {files:?}"
    );
}

/// [inferred] Pins the key names of the JSON report at every level, so a
/// renamed or dropped field fails here before it reaches callers.
#[test]
fn test_query_json_schema_locked() {
    // Guards the on-the-wire shape agents depend on. If a field is renamed
    // or dropped, this test fails and the caller can be migrated before
    // the change ships.
    let result = make_test_result();
    let json = ingest::output::to_json(&result).unwrap();
    let parsed: serde_json::Value = serde_json::from_str(&json).unwrap();

    // Top-level shape
    for key in [
        "strategy_used",
        "total_files",
        "total_tokens",
        "answers",
        "coverage_summary",
    ] {
        assert!(
            parsed.get(key).is_some(),
            "top-level key `{key}` missing from query JSON"
        );
    }

    // Answer shape
    let a = &parsed["answers"][0];
    for key in [
        "question",
        "answer",
        "confidence",
        "citations",
        "verification_note",
    ] {
        assert!(a.get(key).is_some(), "answer key `{key}` missing");
    }

    // Citation shape
    let c = &a["citations"][0];
    for key in ["source_file", "excerpt", "content_hash"] {
        assert!(c.get(key).is_some(), "citation key `{key}` missing");
    }

    // Coverage summary shape
    let cs = &parsed["coverage_summary"];
    for key in [
        "total_questions",
        "high",
        "supported",
        "conflicted",
        "inferred",
        "gaps",
    ] {
        assert!(
            cs.get(key).is_some(),
            "coverage_summary key `{key}` missing"
        );
    }
}

/// [inferred] Retrieved chunks serialize to JSON with the five keys agents
/// read.
#[tokio::test]
async fn test_retrieve_only_returns_json_serializable_chunks() {
    // The output of retrieve_only must round-trip through serde_json so
    // agents can consume it directly.
    use ingest::llm::mock::MockEmbedder;

    let embedder = MockEmbedder::new("mock-embed", 8);
    let db = ingest::store::Database::open(std::path::Path::new(":memory:")).unwrap();
    db.init().unwrap();

    let corpus = vec![mk_doc("doc.md", "hello world content")];
    ingest::store::embed_corpus(&db, &embedder, &corpus, 2000)
        .await
        .unwrap();

    let questions = vec!["hello".to_string()];
    let results = ingest::strategy::query::retrieve_only(&db, &embedder, &questions, 5)
        .await
        .unwrap();

    let json = serde_json::to_value(&results).expect("must serialize");
    assert!(json.is_array());
    let first = &json[0][0];
    assert!(first.get("source_file").is_some());
    assert!(first.get("chunk_index").is_some());
    assert!(first.get("similarity").is_some());
    assert!(first.get("content").is_some());
    assert!(first.get("token_count").is_some());
}

// ---- Extraction cache ----

/// [inferred] A cached extraction reads back by its key, an unknown key misses,
/// and the cache file name carries the `.md.v1` schema suffix.
#[test]
fn test_extract_cache_roundtrip() {
    let dir = TempDir::new().unwrap();
    let root = dir.path().join("extract-cache");

    ingest::extract::cache::write(&root, "deadbeef", "extracted text").unwrap();

    let got = ingest::extract::cache::read(&root, "deadbeef");
    assert_eq!(got, Some("extracted text".to_string()));

    let miss = ingest::extract::cache::read(&root, "0000");
    assert_eq!(miss, None);

    let path = ingest::extract::cache::cache_path(&root, "deadbeef");
    assert!(path.exists(), "cache file should exist at derived path");
    assert!(
        path.to_string_lossy().ends_with(".md.v1"),
        "cache filename should carry the schema suffix for easy invalidation"
    );
}

/// [inferred] The cache key is the 64-character SHA-256 hex of the bytes: equal
/// bytes give equal keys and different bytes differ.
#[test]
fn test_extract_cache_hash_is_stable_and_content_addressed() {
    // Same bytes always produce the same key; different bytes don't collide.
    let a = ingest::extract::cache::hash_bytes(b"hello world");
    let b = ingest::extract::cache::hash_bytes(b"hello world");
    let c = ingest::extract::cache::hash_bytes(b"hello there");
    assert_eq!(a, b);
    assert_ne!(a, c);
    assert_eq!(a.len(), 64, "SHA-256 hex is 64 chars");
}

// ---- Partial-failure isolation ----

/// [inferred] An LLM failure on one question turns only that answer into a gap
/// with an error note; the questions before and after it still succeed.
#[tokio::test]
async fn test_answer_questions_isolates_per_question_llm_failure() {
    use ingest::llm::mock::{MockEmbedder, MockLlm};
    use ingest::provenance::Confidence;

    let embedder = MockEmbedder::new("mock-embed", 8);
    // Canned response shaped to parse as a HIGH-confidence answer.
    let canned = "ANSWER: something\nCONFIDENCE: HIGH\nSOURCES: [a.md]\nEVIDENCE: ev";
    // Fail on the 2nd call (index 1) — should not sink the run.
    let llm = MockLlm::new("mock-llm", canned).with_failure_on_call(1);

    let db = ingest::store::Database::open(Path::new(":memory:")).unwrap();
    db.init().unwrap();
    let corpus = vec![mk_doc("a.md", "some content")];
    ingest::store::embed_corpus(&db, &embedder, &corpus, 2000)
        .await
        .unwrap();

    let questions = vec!["q0?".to_string(), "q1?".to_string(), "q2?".to_string()];
    let answers = ingest::strategy::query::answer_questions(&db, &embedder, &llm, &questions, 5)
        .await
        .unwrap();

    assert_eq!(answers.len(), 3);
    assert!(
        !matches!(answers[0].confidence, Confidence::Gap),
        "q0 should succeed, got {:?}",
        answers[0].confidence
    );
    assert!(
        matches!(answers[1].confidence, Confidence::Gap),
        "q1 should be GAP after scripted LLM failure, got {:?}",
        answers[1].confidence
    );
    assert!(
        !matches!(answers[2].confidence, Confidence::Gap),
        "q2 should succeed after q1's failure, got {:?}",
        answers[2].confidence
    );

    let note = answers[1].verification_note.as_deref().unwrap_or("");
    assert!(
        note.contains("error") || note.contains("scripted"),
        "GAP answer should carry an error note; got: {note:?}"
    );
}

/// [inferred] All questions are embedded in one embedder call rather than one
/// call per question.
#[tokio::test]
async fn test_answer_questions_batches_embeddings() {
    use ingest::llm::mock::{MockEmbedder, MockLlm};

    let embedder = MockEmbedder::new("mock-embed", 8);
    let canned = "ANSWER: x\nCONFIDENCE: HIGH\nSOURCES: [a.md]\nEVIDENCE: e";
    let llm = MockLlm::new("mock-llm", canned);

    let db = ingest::store::Database::open(Path::new(":memory:")).unwrap();
    db.init().unwrap();
    ingest::store::embed_corpus(&db, &embedder, &[mk_doc("a.md", "some content")], 2000)
        .await
        .unwrap();

    let baseline_calls = embedder.log().len();

    let questions: Vec<String> = (0..5).map(|i| format!("q{i}")).collect();
    let _ = ingest::strategy::query::answer_questions(&db, &embedder, &llm, &questions, 5)
        .await
        .unwrap();

    let delta = embedder.log().len() - baseline_calls;
    assert_eq!(
        delta, 1,
        "expected 1 batched embedding call for 5 questions, got {delta}"
    );
}

/// [inferred] A failed extract call on one chunk does not sink the run: the
/// other chunk still supplies non-gap answers for both questions.
#[tokio::test]
async fn test_mapreduce_isolates_per_chunk_extract_failure() {
    use ingest::llm::mock::MockLlm;

    // Two chunks, two questions. Script the LLM to fail on the FIRST
    // extract call so chunk 0 produces no partials. Chunk 1 still
    // processes, and merge produces real answers for both questions.
    let extract_response =
        "Q1: found on chunk 1\nSOURCE_EXCERPT: excerpt one\nQ2: also on chunk 1\nSOURCE_EXCERPT: excerpt two";
    let llm = MockLlm::new("mock-llm", extract_response).with_failure_on_call(0);

    // Each document is large enough that two won't fit in one chunk.
    let corpus: Vec<ingest::walk::Document> = (0..2)
        .map(|i| {
            mk_doc(
                &format!("doc{i}.md"),
                &format!("content for doc {i}. {}", "padding text ".repeat(20)),
            )
        })
        .collect();

    let questions = vec!["q1?".to_string(), "q2?".to_string()];

    // Small chunk budget so each document lands in its own chunk.
    let result = ingest::strategy::mapreduce::execute_with(&corpus, &questions, &llm, 50)
        .await
        .unwrap();

    assert_eq!(result.answers.len(), 2);
    // Both answers should have citations sourced from chunk 1's extraction
    // (chunk 0 failed and contributed nothing).
    for a in &result.answers {
        assert!(
            !matches!(a.confidence, ingest::provenance::Confidence::Gap),
            "expected non-GAP answer after chunk 0 failure; got {a:?}"
        );
    }
    // The LLM should have been called more than once (1 failed extract +
    // 1 successful extract + N merge calls).
    assert!(
        llm.log().len() >= 2,
        "expected at least 2 LLM calls after retrying past failure; got {}",
        llm.log().len()
    );
}
