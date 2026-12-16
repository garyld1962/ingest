use ingest::code::{model::SourceRange, syntax_py::parse_python};
use sha2::{Digest, Sha256};

fn digest(parts: &[&str]) -> String {
    format!("{:x}", Sha256::digest(parts.join("\0").as_bytes()))
}

#[test]
fn test_tc_1_direct_definitions() {
    let source = "async def start(): pass
class A:
    class B:
        @staticmethod
        async def run(): pass
        @classmethod
        def make(cls): pass
        @property
        def x(self): pass
        def __init__(self): pass";
    let file = parse_python("a.py", source, 4096).unwrap();
    assert!(file.diagnostics.is_empty());
    let rows: Vec<_> = file
        .symbols
        .iter()
        .map(|s| {
            assert_eq!(s.language, "python");
            assert!(!s.partial && s.documentation.is_empty());
            (
                s.qualified_name.as_str(),
                s.kind.as_str(),
                s.signature.as_str(),
                s.enclosing
                    .iter()
                    .map(|e| e.qualified_name.as_str())
                    .collect::<Vec<_>>(),
            )
        })
        .collect();
    assert_eq!(
        rows,
        [
            ("start", "function", "async def start():", vec![]),
            ("A", "class", "class A:", vec![]),
            ("A.B", "class", "class B:", vec!["A"]),
            (
                "A.B.run",
                "method",
                "@staticmethod\n        async def run():",
                vec!["A", "A.B"]
            ),
            (
                "A.B.make",
                "method",
                "@classmethod\n        def make(cls):",
                vec!["A", "A.B"]
            ),
            (
                "A.B.x",
                "method",
                "@property\n        def x(self):",
                vec!["A", "A.B"]
            ),
            (
                "A.B.__init__",
                "method",
                "def __init__(self):",
                vec!["A", "A.B"]
            ),
        ]
    );
    assert_eq!(
        file.chunks
            .iter()
            .map(|c| c.text.as_str())
            .collect::<String>(),
        source.replace("pass\nclass A", "passclass A")
    );
}

#[test]
fn test_tc_2_omit_indirect_and_local_definitions() {
    let file = parse_python(
        "m.py",
        "CONST = 3
type Alias = int
if flag:
    def conditional(): pass
class A:
    x: int
    if flag:
        class Nested: pass
    def run(self):
        local = lambda: 1
        def f(): pass
        class Local: pass",
        1024,
    )
    .unwrap();
    assert!(file.diagnostics.is_empty());
    assert_eq!(
        file.symbols
            .iter()
            .map(|s| s.name.as_str())
            .collect::<Vec<_>>(),
        ["A", "run"]
    );
}

#[test]
fn test_tc_3_overload_ids() {
    let overload = digest(&["python", "function", "café"]);
    let unrelated = digest(&["python", "function", "other"]);
    let mut ids = std::collections::HashSet::new();
    for path in ["a.pyi", "a.py", "pkg/__init__.py"] {
        let file = parse_python(
            path,
            "@overload\ndef café(a: str): ...\ndef other(): ...\n@overload\ndef café(b: int): ...",
            1024,
        )
        .unwrap();
        let expected = [(&overload, "0"), (&unrelated, "0"), (&overload, "1")];
        assert_eq!(file.symbols.len(), expected.len());
        for (s, (logical, occurrence)) in file.symbols.iter().zip(expected) {
            assert_eq!(&s.logical_id, logical);
            assert_eq!(
                s.id,
                digest(&[path, logical, occurrence]),
                "{path}: {}",
                s.name
            );
            assert!(ids.insert(s.id.clone()));
        }
    }
}

#[test]
fn test_tc_4_stacked_decorators() {
    let source = "# lead\n@a\n@b()\nclass C:\n    @c\n    @d\n    async def f(): pass\n";
    let file = parse_python("a.py", source, 4096).unwrap();
    assert_eq!(file.symbols.len(), 2);
    for (symbol, start) in file.symbols.iter().zip(["@a", "@c"]) {
        assert_eq!(symbol.declaration_range, symbol.source_range);
        assert_eq!(symbol.source_range.start_byte, source.find(start).unwrap());
        assert_eq!(symbol.source_range.end_byte, source.len() - 1);
    }
}

fn check_range(source: &str, r: &SourceRange) {
    for (offset, line, col) in [
        (r.start_byte, r.start_line, r.start_column),
        (r.end_byte, r.end_line, r.end_column),
    ] {
        let prefix = &source[..offset];
        assert_eq!(line, prefix.split('\n').count());
        assert_eq!(col, prefix.rsplit('\n').next().unwrap().len());
    }
}

#[test]
fn test_tc_5_byte_coordinates() {
    let source = "\u{feff}import os\r\n# λ\r\nclass A:\r\n    def café(self):\r\n        \"😄\"\r\n        return café(π)\r\n";
    let file = parse_python("a.py", source, 1024).unwrap();
    assert!(file.diagnostics.is_empty());
    assert_eq!(file.source, source);
    assert_eq!(file.content_hash, digest(&[source]));
    let locate = |expected: &str| source.find(expected).unwrap();
    let assert_span_at = |range: &SourceRange, start: usize, expected: &str| {
        let end = start + expected.len();
        assert_eq!(
            (range.start_byte, range.end_byte),
            (start, end),
            "{expected:?}"
        );
        check_range(source, range);
    };

    let assert_span = |range: &SourceRange, expected: &str| {
        assert_span_at(range, locate(expected), expected);
    };

    let class_span = "class A:\r\n    def café(self):\r\n        \"😄\"\r\n        return café(π)";
    let method_span = &class_span[class_span.find("def café").unwrap()..];
    assert_eq!(file.symbols.len(), 2);
    for (symbol, (name, span)) in file
        .symbols
        .iter()
        .zip([("A", class_span), ("café", method_span)])
    {
        assert_eq!(symbol.name, name);
        assert_span(&symbol.source_range, span);
        assert_span(&symbol.declaration_range, span);
    }
    assert!(file.symbols[0].enclosing.is_empty());
    let enclosing = &file.symbols[1].enclosing;
    assert_eq!(enclosing.len(), 1);
    assert_eq!(enclosing[0].qualified_name, "A");
    assert_span(&enclosing[0].range, class_span);

    let relationships = [("call", "café", "café(π)"), ("reference", "π", "π")];
    assert_eq!(file.relationships.len(), relationships.len());
    for (kind, target, span) in relationships {
        let relationship = file
            .relationships
            .iter()
            .find(|r| r.kind == kind && r.target_name == target)
            .unwrap_or_else(|| panic!("missing {kind} to {target}"));
        assert_span(&relationship.range, span);
    }

    let header = "class A:";
    let chunk_spans = [
        (locate(header), header),
        (locate(header) + header.len(), "\r\n    "),
        (locate(method_span), method_span),
    ];
    assert_eq!(file.chunks.len(), chunk_spans.len());
    assert_eq!(file.imports.len(), 1);
    for (chunk, (start, span)) in file.chunks.iter().chain(&file.imports).zip(
        chunk_spans
            .into_iter()
            .chain([(locate("import os"), "import os")]),
    ) {
        assert_span_at(&chunk.range, start, span);
        assert_eq!(chunk.text, span);
        assert_eq!(
            chunk.id,
            digest(&[
                "a.py",
                chunk.symbol_id.as_deref().unwrap_or(""),
                &chunk.range.start_byte.to_string(),
                &chunk.range.end_byte.to_string(),
                &chunk.strategy
            ])
        );
    }
}

#[test]
fn test_tc_6_chunk_limits_and_recovery() {
    assert!(parse_python("a.py", "", 3).is_err());
    assert!(parse_python("a.py", "", 4).unwrap().chunks.is_empty());
    for source in [
        "a=1\nb='😄'",
        "def f(): return '😄'",
        "def f(:\n  return '😄'",
    ] {
        let f = parse_python("a.py", source, 4).unwrap();
        let malformed = source.contains("(:");
        assert_eq!(f.diagnostics.len(), usize::from(malformed));
        if malformed {
            assert_eq!(f.diagnostics[0].origin, "tree-sitter");
            assert_eq!(f.diagnostics[0].severity, "warning");
            check_range(source, f.diagnostics[0].range.as_ref().unwrap());
        }
        if source.starts_with("a=") {
            assert_eq!(f.chunks[0].strategy, "syntax_split");
            assert_eq!(f.chunks[0].text, "a=1");
        }
        assert!(f.chunks.iter().all(|c| c.text.len() <= 4));
        assert_eq!(
            f.chunks
                .iter()
                .filter(|c| !malformed || c.strategy == "syntax_error_fallback")
                .map(|c| c.text.as_str())
                .collect::<String>(),
            source
        );
    }
}

#[test]
fn test_tc_7_imports() {
    let imports = [
        "import a",
        "import a as b",
        "from pkg.mod import x, y as z",
        "from . import x",
        "from ..sub import y",
    ];
    let f = parse_python(
        "a.py",
        &format!("{}\ndef f(): pass", imports.join("\n")),
        4096,
    )
    .unwrap();
    assert_eq!(f.chunks.len(), 1);
    assert_eq!(f.chunks[0].text, "def f(): pass");
    assert_eq!(
        f.imports
            .iter()
            .map(|c| c.text.as_str())
            .collect::<Vec<_>>(),
        imports
    );
    assert!(f
        .imports
        .iter()
        .all(|c| c.symbol_id.is_none() && c.strategy == "import"));
    assert!(f.relationships.is_empty());
    let source = "def f():\n    import something\nclass A:\n    def g(self):\n        from ..long import module\n";
    let local = parse_python("a.py", source, 4).unwrap();
    assert_eq!(local.imports.len(), 2);
    for (chunk, stmt) in local
        .imports
        .iter()
        .zip(["import something", "from ..long import module"])
    {
        let start = source.find(stmt).unwrap();
        let end = start + stmt.len();
        assert_eq!(chunk.text, stmt);
        assert_eq!(chunk.strategy, "import");
        assert_eq!(chunk.symbol_id, None);
        assert_eq!((chunk.range.start_byte, chunk.range.end_byte), (start, end));
        assert_eq!(
            chunk.id,
            digest(&["a.py", "", &start.to_string(), &end.to_string(), "import"])
        );
    }
}

#[test]
fn test_tc_8_syntax_candidates() {
    let source = "class Child(Base, metaclass=M):\n    def f(self): return use(value)";
    let f = parse_python("a.py", source, 4096).unwrap();
    for r in &f.relationships {
        assert!(!r.resolved && r.project.is_none() && r.target_id.is_none());
        assert_eq!(r.reason.as_deref(), Some("syntax candidate"));
    }
    for (kind, name, site, index) in [
        ("implementation", "Base", "Base", 0),
        ("call", "use", "use(value)", 1),
        ("reference", "value", "value", 1),
    ] {
        let matches = f
            .relationships
            .iter()
            .filter(|r| r.target_name == name)
            .collect::<Vec<_>>();
        assert_eq!(matches.len(), 1);
        let r = matches[0];
        assert_eq!(r.kind, kind);
        assert_eq!(r.source_id.as_ref(), Some(&f.symbols[index].id));
        assert_eq!(&source[r.range.start_byte..r.range.end_byte], site);
    }
    assert!(f.relationships.iter().all(|r| !matches!(
        r.target_name.as_str(),
        "Child" | "self" | "metaclass" | "f"
    ) && (r.kind != "implementation"
        || r.target_name == "Base")));
}

#[test]
fn test_tc_9_nested_calls() {
    let f = parse_python("a.py", "factory()()", 1024).unwrap();
    assert_eq!(f.relationships.len(), 2);
    for (name, end) in [("factory", 9), ("factory()", 11)] {
        assert!(f.relationships.iter().any(|r| r.source_id.is_none()
            && r.kind == "call"
            && r.target_name == name
            && r.range.start_byte == 0
            && r.range.end_byte == end));
    }
}

#[test]
fn test_tc_10_byte_contract() {
    let src = include_str!("../src/code/syntax_py.rs");
    let module_docs = src
        .lines()
        .map_while(|line| line.strip_prefix("//!"))
        .map(str::trim)
        .collect::<Vec<_>>()
        .join(" ");
    assert!(
        ["original UTF-8 bytes", "BOM", "CRLF", "shift"]
            .iter()
            .all(|term| module_docs.contains(term)),
        "module docs must explain how BOM or CRLF changes shift byte ranges"
    );

    let item_docs = |declaration| {
        let (before, _) = src.split_once(declaration).unwrap();
        let lines = before
            .lines()
            .rev()
            .map_while(|line| line.strip_prefix("///"))
            .map(str::trim)
            .collect::<Vec<_>>();
        lines.into_iter().rev().collect::<Vec<_>>().join(" ")
    };
    let parser_docs = item_docs("pub fn parse_python");
    assert!(
        [
            "exclusive byte ends",
            "original source",
            "line endings",
            "# Errors"
        ]
        .iter()
        .all(|term| parser_docs.contains(term)),
        "parser docs must explain byte ranges, source preservation, and errors"
    );
    for (item, docs, citation) in [
        ("module", module_docs, "Serves FR-4."),
        ("Extractor", item_docs("struct Extractor"), "Serves FR-3."),
    ] {
        assert!(docs.contains(citation), "{item} docs must cite {citation}");
    }
}

#[test]
fn test_tc_8_references_exclude_bindings_and_callees() {
    let source = "def f[T](arg: T, opt=default, *args, **kwargs):
    one, two = pair
    for item in values:
        with ctx() as resource:
            service.run(label=obj.part.leaf)
    def local(p):
        return read(item)
    return result";
    let file = parse_python("a.py", source, 4096).unwrap();
    assert!(file.diagnostics.is_empty());
    let reads: Vec<_> = file
        .relationships
        .iter()
        .filter(|r| r.kind == "reference")
        .map(|r| {
            assert_eq!(r.source_id.as_ref(), Some(&file.symbols[0].id));
            r.target_name.as_str()
        })
        .collect();
    assert_eq!(
        reads,
        [
            "T",
            "default",
            "pair",
            "values",
            "obj.part.leaf",
            "item",
            "result"
        ]
    );
}

#[test]
fn large_module_preserves_byte_coordinates() {
    let lines = 2_500;
    let mut source = String::from("\u{feff}import os\r\ndef process():\r\n");
    for i in 0..lines {
        source.push_str(&format!("    résultat_{i} = café(entrée, 値)\r\n"));
    }
    let started = std::time::Instant::now();
    let file = parse_python("large.py", &source, 1024).unwrap();
    let elapsed = started.elapsed();
    assert!(
        elapsed < std::time::Duration::from_secs(2),
        "parse took {elapsed:?}"
    );
    assert!(file.diagnostics.is_empty());
    assert_eq!(file.symbols.len(), 1);
    assert_eq!(file.imports.len(), 1);
    assert!(file.chunks.len() > 1);
    assert_eq!(file.relationships.len(), lines * 3);

    // Count each byte once, including the BOM and CR, without using the parser's index.
    let mut points = vec![(1, 0)];
    for byte in source.bytes() {
        let &(line, column) = points.last().unwrap();
        points.push(if byte == b'\n' {
            (line + 1, 0)
        } else {
            (line, column + 1)
        });
    }
    let symbol = &file.symbols[0];
    for range in [&symbol.source_range, &symbol.declaration_range]
        .into_iter()
        .chain(file.imports.iter().chain(&file.chunks).map(|c| &c.range))
        .chain(file.relationships.iter().map(|r| &r.range))
    {
        assert_eq!(
            points[range.start_byte],
            (range.start_line, range.start_column)
        );
        assert_eq!(points[range.end_byte], (range.end_line, range.end_column));
    }
    for (i, group) in file.relationships.as_chunks::<3>().0.iter().enumerate() {
        for (r, span) in group.iter().zip(["café(entrée, 値)", "entrée", "値"]) {
            assert_eq!(r.range.start_line, i + 3);
            assert_eq!(&source[r.range.start_byte..r.range.end_byte], span);
        }
    }
}

#[test]
fn deeply_nested_calls_reach_the_innermost_reference() {
    let depth = 2_000;
    let source = format!(
        "def run():\n    return {}value{}\n",
        "f(".repeat(depth),
        ")".repeat(depth)
    );
    let file = parse_python("deep.py", &source, 1024).unwrap();
    assert!(file.diagnostics.is_empty());
    assert_eq!(file.relationships.len(), depth + 1);
    assert!(file.relationships[..depth]
        .iter()
        .all(|r| r.kind == "call" && r.target_name == "f"));
    let inner = &file.relationships[depth];
    assert_eq!(inner.kind, "reference");
    assert_eq!(inner.target_name, "value");
    assert_eq!(inner.source_id.as_ref(), Some(&file.symbols[0].id));
}
