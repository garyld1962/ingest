use ingest::code::{
    model::{Freshness, IndexSettings, IndexState, PARSER_VERSION, SCHEMA_VERSION},
    query::Snapshot,
    syntax_py::parse_python,
};

#[test]
fn caller_metadata_counts_only_selected_python_call_sites() {
    let path = "example.py";
    let source = "def f(): pass\nf()\ndef g():\n    f()\nother()\n";
    let settings = IndexSettings::default();
    let file = parse_python(path, source, settings.max_chunk_bytes).unwrap();
    let snapshot = Snapshot {
        state: IndexState {
            schema_version: SCHEMA_VERSION,
            parser_version: PARSER_VERSION.into(),
            root: ".".into(),
            indexed_commit: None,
            indexed_at: 0,
            content_hash: file.content_hash.clone(),
            input_hashes: [(path.into(), file.content_hash.clone())].into(),
            settings,
            helper_hashes: Default::default(),
            semantic_analyses: Default::default(),
        },
        files: [(path.into(), file)].into(),
        freshness: Freshness {
            stale: false,
            changed_inputs: vec![],
            reasons: vec![],
        },
    };

    for (limit, offset, expected_lines) in [(2, 0, &[2, 4][..]), (1, 0, &[2][..]), (1, 1, &[4][..])]
    {
        let response = snapshot.response(snapshot.related("f", "callers", limit, offset).unwrap());
        let call_lines: Vec<_> = response
            .data
            .items
            .iter()
            .map(|edge| edge.range.start_line)
            .collect();
        assert_eq!(call_lines, expected_lines);
        assert_eq!(
            response.unresolved_relationships_selected_total,
            expected_lines.len(),
            "metadata count for callers page with limit {limit} and offset {offset}"
        );
        let metadata_lines: Vec<_> = response
            .unresolved_relationships
            .iter()
            .map(|edge| edge.entry.range.start_line)
            .collect();
        assert_eq!(metadata_lines, expected_lines);
    }
}
