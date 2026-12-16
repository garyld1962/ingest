use ingest::code::{model::SourceRange, syntax_py::parse_python};

#[test]
fn match_patterns_distinguish_reads_from_bindings() {
    for (pattern, expected_reads) in [
        ("handle", &[][..]),
        ("Color.RED", &["Color.RED"][..]),
        ("Color.RED as handle", &["Color.RED"][..]),
        (
            "[Color.RED | Color.BLUE, *rest]",
            &["Color.RED", "Color.BLUE"][..],
        ),
        ("{Color.RED: handle, **rest}", &["Color.RED"][..]),
        (
            "Point(label=Color.RED, other=handle)",
            &["Point", "Color.RED"][..],
        ),
        ("geometry.Point(label=handle)", &["geometry.Point"][..]),
    ] {
        let source = format!("def handle(): pass\nmatch subject:\n    case {pattern}: pass\n");
        let file = parse_python("patterns.py", &source, 4096).unwrap();
        assert!(
            file.diagnostics.is_empty(),
            "{pattern}: {:?}",
            file.diagnostics
        );

        let reads: Vec<_> = file
            .relationships
            .iter()
            .filter(|relationship| relationship.kind == "reference")
            .map(|relationship| {
                (
                    relationship.target_name.as_str(),
                    relationship.range.clone(),
                )
            })
            .collect();
        let expected: Vec<_> = std::iter::once("subject")
            .chain(expected_reads.iter().copied())
            .map(|name| {
                let start = source.rfind(name).unwrap();
                (name, SourceRange::new(&source, start, start + name.len()))
            })
            .collect();
        assert_eq!(reads, expected, "{pattern}");
    }
}
