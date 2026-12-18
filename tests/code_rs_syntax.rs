use ingest::code::{model::SourceRange, syntax_rs::parse_rust};
use sha2::{Digest, Sha256};

fn digest(parts: &[&str]) -> String {
    format!("{:x}", Sha256::digest(parts.join("\0")))
}

#[test]
fn test_tc_23_direct_items() {
    let source = "mod m { mod n { struct S; enum E {} trait T { fn f(); fn g(&self) {} }
impl S { fn make() {} } impl T for S { fn f() {} }
async fn a() {} unsafe fn b() {} const fn c() {} extern \"C\" fn d() {} } }";
    let file = parse_rust("a.rs", source, 4096).unwrap();
    assert!(file.diagnostics.is_empty());
    assert_eq!(
        file.symbols
            .iter()
            .map(|s| {
                assert_eq!(s.language, "rust");
                assert!(!s.partial && s.documentation.is_empty());
                (s.qualified_name.as_str(), s.kind.as_str())
            })
            .collect::<Vec<_>>(),
        [
            ("m", "module"),
            ("m::n", "module"),
            ("m::n::S", "struct"),
            ("m::n::E", "enum"),
            ("m::n::T", "trait"),
            ("m::n::T::f", "method"),
            ("m::n::T::g", "method"),
            ("m::n::impl<S>::make", "method"),
            ("m::n::impl<S as T>::f", "method"),
            ("m::n::a", "function"),
            ("m::n::b", "function"),
            ("m::n::c", "function"),
            ("m::n::d", "function")
        ]
    );
    assert_eq!(
        file.symbols[8]
            .enclosing
            .iter()
            .map(|e| (e.kind.as_str(), e.qualified_name.as_str()))
            .collect::<Vec<_>>(),
        [
            ("module", "m"),
            ("module", "m::n"),
            ("impl", "m::n::impl<S as T>")
        ]
    );
    assert_eq!(
        file.chunks
            .iter()
            .map(|c| c.text.as_str())
            .collect::<String>(),
        source
    );
}

#[test]
fn test_tc_24_exclusions() {
    let source = r#"mod ext; extern "C" { fn foreign(); } type Alias = u32; const C:u8=0; static V:u8=0;
macro_rules! m { () => { fn hidden() {} } } m!();
struct S { field:u8 } enum E {Variant} fn outer(){ let a=||{fn nested(){}}; fn local(){} }"#;
    let file = parse_rust("a.rs", source, 512).unwrap();
    assert!(file.diagnostics.is_empty());
    assert_eq!(
        file.symbols
            .iter()
            .map(|s| s.name.as_str())
            .collect::<Vec<_>>(),
        ["S", "E", "outer"]
    );
}

#[test]
fn test_tc_25_identity() {
    let source = r#"mod m { mod n {
impl Foo { fn run(){} }
impl Bar for Foo { fn run(){} fn run(){} }
impl Baz for Foo { fn run(){} }
impl<T> a::Bar < T > for Foo /* gap */ < T, { "x y" } > where T: Copy { fn run(){} }
}}"#;
    for path in ["a.rs", "b.rs"] {
        let file = parse_rust(path, source, 512).unwrap();
        assert!(file.diagnostics.is_empty());
        assert_eq!(file.symbols.len(), 7);
        for (symbol, (name, index)) in file.symbols[2..].iter().zip([
            ("m::n::impl<Foo>::run", "0"),
            ("m::n::impl<Foo as Bar>::run", "0"),
            ("m::n::impl<Foo as Bar>::run", "1"),
            ("m::n::impl<Foo as Baz>::run", "0"),
            (r#"m::n::impl<Foo<T,{"x y"}> as a::Bar<T>>::run"#, "0"),
        ]) {
            let logical = digest(&["rust", "method", name]);
            assert_eq!(symbol.qualified_name, name);
            assert_eq!(symbol.logical_id, logical);
            assert_eq!(symbol.id, digest(&[path, &logical, index]));
        }
    }
}

#[test]
fn test_tc_26_attributes() {
    let source="// before\n #[derive(Debug)]\n// gap\n#[cfg(test)] /*x*/ pub(crate) struct S { x:u8 } // after
pub trait T { fn f(); } struct Pair(u8,u8);";
    let file = parse_rust("a.rs", source, 512).unwrap();
    assert_eq!(file.symbols.len(), 4);
    for (s, expected) in file.symbols.iter().zip([
        "#[derive(Debug)]\n// gap\n#[cfg(test)] /*x*/ pub(crate) struct S { x:u8 }",
        "pub trait T { fn f(); }",
        "fn f();",
        "struct Pair(u8,u8);",
    ]) {
        assert_eq!(s.source_range, s.declaration_range);
        assert_eq!(
            &source[s.source_range.start_byte..s.source_range.end_byte],
            expected
        );
        assert_eq!(
            s.signature,
            &expected[..expected.find('{').map_or(expected.len(), |i| i + 1)]
        );
    }
}

fn check_range<'a>(source: &'a str, r: &SourceRange) -> &'a str {
    for (byte, line, col) in [
        (r.start_byte, r.start_line, r.start_column),
        (r.end_byte, r.end_line, r.end_column),
    ] {
        let prefix = &source[..byte];
        assert_eq!(line, 1 + prefix.matches('\n').count());
        assert_eq!(col, prefix.rsplit('\n').next().unwrap().len());
    }
    &source[r.start_byte..r.end_byte]
}

#[test]
fn test_tc_27_raw_coordinates() {
    let source="\u{feff}mod café {\r\n /*🙂*/ use foo::bar;\r\n impl S { fn g(){ /*🙂*/ bar(café); } }\r\n}";
    let file = parse_rust("a.rs", source, 512).unwrap();
    assert_eq!(file.content_hash, digest(&[source]));
    assert_eq!(file.source, source);
    assert_eq!(
        (
            file.symbols.len(),
            file.imports.len(),
            file.relationships.len()
        ),
        (2, 1, 2)
    );
    let enclosing = &file.symbols[1].enclosing;
    assert_eq!(enclosing.len(), 2);
    assert_eq!(
        check_range(source, &enclosing[0].range),
        source.trim_start_matches('\u{feff}')
    );
    assert_eq!(
        check_range(source, &enclosing[1].range),
        "impl S { fn g(){ /*🙂*/ bar(café); } }"
    );
    for s in &file.symbols {
        assert_eq!(s.source_range, s.declaration_range);
        assert!(check_range(source, &s.source_range).starts_with(&s.signature));
        for e in &s.enclosing {
            assert!(check_range(source, &e.range).starts_with(&e.signature));
        }
    }
    for c in file.chunks.iter().chain(&file.imports) {
        assert_eq!(check_range(source, &c.range), c.text);
        assert_eq!(
            c.id,
            digest(&[
                "a.rs",
                c.symbol_id.as_deref().unwrap_or(""),
                &c.range.start_byte.to_string(),
                &c.range.end_byte.to_string(),
                &c.strategy
            ])
        );
    }
    assert_eq!(
        file.relationships
            .iter()
            .map(|e| check_range(source, &e.range))
            .collect::<Vec<_>>(),
        ["bar(café)", "café"]
    );
}

#[test]
fn test_tc_28_splits() {
    assert!(parse_rust("a.rs", "", 3).is_err());
    assert!(parse_rust("a.rs", "", 4).unwrap().chunks.is_empty());
    for (src, limit, label) in [
        ("// 🙂", 16, "file"),
        ("fn f(){let x=1;let y=2;}", 16, "syntax_split"),
        ("fn f(){ /*🙂*/ }", 4, "text_split"),
        ("fn f(){} fn broken(🙂", 4, "syntax_error_fallback"),
    ] {
        let file = parse_rust("a.rs", src, limit).unwrap();
        let fallback = label == "syntax_error_fallback";
        if fallback {
            assert!(file
                .diagnostics
                .iter()
                .any(|d| d.origin == "tree-sitter" && d.severity == "warning"));
            assert_eq!(file.symbols[0].name, "f");
        }
        assert!(file.chunks.iter().any(|c| c.strategy == label));
        assert_eq!(
            file.chunks
                .iter()
                .filter(|c| !fallback || c.strategy == label)
                .map(|c| {
                    assert!(c.text.len() <= limit);
                    assert_eq!(c.text, check_range(src, &c.range));
                    c.text.as_str()
                })
                .collect::<String>(),
            src
        );
    }
}

fn check_uses(source: &str, expected: &[&str], limit: usize) {
    let file = parse_rust("a.rs", source, limit).unwrap();
    assert!(file.diagnostics.is_empty());
    assert!(file.relationships.is_empty());
    assert_eq!(file.imports.len(), expected.len());
    for (c, want) in file.imports.iter().zip(expected) {
        assert!(c.symbol_id.is_none());
        assert_eq!(c.strategy, "import");
        assert_eq!(&c.text, want);
        assert_eq!(check_range(source, &c.range), *want);
        assert_eq!(
            c.id,
            digest(&[
                "a.rs",
                "",
                &c.range.start_byte.to_string(),
                &c.range.end_byte.to_string(),
                "import"
            ])
        );
    }
}

#[test]
fn test_tc_29_verbatim_imports() {
    let uses = [
        "use foo::bar;",
        "use foo::{a, b as c};",
        "use super::x;",
        "use crate::code::model::*;",
        "pub use foo::x;",
    ];
    check_uses(&format!("#[cfg(test)] {}", uses.join("\n")), &uses, 512);
}

#[test]
fn test_tc_30_local_imports() {
    let u = "use foo::{long_name, another as alias};";
    let f = "use foo::function;";
    let g = "use foo::method;";
    check_uses(
        &format!("mod m {{ {u} fn f(){{ {f} }} impl S {{ fn g(){{ {{ {g} }} }} }} }}"),
        &[u, f, g],
        4,
    );
}

#[test]
fn test_tc_31_candidates() {
    let source="trait D: Base + a::T<u8> + 'static {} impl D for S {} struct S;
impl S { #[attr(hidden)] fn f(x:Foo) { use a::b; let bind: Type = path::VALUE; dest = other; hidden!(skip);
obj.method(a::call::<Foo>(arg), nested()); let _ = S { label: value }; } }";
    let file = parse_rust("a.rs", source, 512).unwrap();
    assert!(file.diagnostics.is_empty());
    let rows = file
        .relationships
        .iter()
        .map(|e| {
            assert!(!e.resolved && e.target_id.is_none() && e.project.is_none());
            assert_eq!(e.reason.as_deref(), Some("syntax candidate"));
            let owner = file
                .symbols
                .iter()
                .find(|s| Some(&s.id) == e.source_id.as_ref())
                .unwrap();
            (
                e.kind.as_str(),
                e.target_name.as_str(),
                check_range(source, &e.range),
                owner.name.as_str(),
            )
        })
        .collect::<Vec<_>>();
    assert_eq!(
        rows,
        [
            ("implementation", "Base", "Base", "D"),
            ("implementation", "a::T<u8>", "a::T<u8>", "D"),
            ("implementation", "D", "D", "S"),
            ("reference", "path::VALUE", "path::VALUE", "f"),
            ("reference", "other", "other", "f"),
            (
                "call",
                "obj.method",
                "obj.method(a::call::<Foo>(arg), nested())",
                "f"
            ),
            ("reference", "obj", "obj", "f"),
            ("call", "a::call::<Foo>", "a::call::<Foo>(arg)", "f"),
            ("reference", "arg", "arg", "f"),
            ("call", "nested", "nested()", "f"),
            ("reference", "value", "value", "f")
        ]
    );
    for source in [
        "struct S; struct S; impl D for S {}",
        "struct S; mod m { impl D for S {} }",
        "struct S; impl D for crate::S {}",
    ] {
        let file = parse_rust("a.rs", source, 512).unwrap();
        assert_eq!(file.relationships.len(), 1);
        assert!(file.relationships[0].source_id.is_none());
    }
}

#[test]
fn test_tc_32_large_body() {
    let head = "\u{feff}fn café(){\r\n";
    let prefix = " /*🙂*/ ";
    let line = format!("{prefix}call(read);\r\n");
    let source = format!("{head}{}}}", line.repeat(2_500));
    let started = std::time::Instant::now();
    let file = parse_rust("a.rs", &source, 512).unwrap();
    let elapsed = started.elapsed();
    assert!(
        elapsed < std::time::Duration::from_secs(2),
        "parse took {elapsed:?}"
    );
    assert!(file.diagnostics.is_empty());
    assert_eq!(file.symbols[0].source_range.start_byte, 3);
    assert_eq!(file.relationships.len(), 5_000);
    for (i, pair) in file.relationships.as_chunks::<2>().0.iter().enumerate() {
        let start = head.len() + i * line.len();
        for (edge, delta, want) in [(&pair[0], 0, "call(read)"), (&pair[1], 5, "read")] {
            let col = prefix.len() + delta;
            assert_eq!(
                edge.range,
                SourceRange {
                    start_byte: start + col,
                    end_byte: start + col + want.len(),
                    start_line: i + 2,
                    end_line: i + 2,
                    start_column: col,
                    end_column: col + want.len()
                }
            );
            assert_eq!(&source[edge.range.start_byte..edge.range.end_byte], want);
        }
    }
}

#[test]
fn test_tc_33_nested_calls() {
    let source = format!(
        "fn f() {{ {}inner{}; }}",
        "g(".repeat(1536),
        ")".repeat(1536)
    );
    let file = parse_rust("a.rs", &source, 512).unwrap();
    assert_eq!(file.relationships.len(), 1537);
    assert!(file.relationships[..1536]
        .iter()
        .all(|e| e.kind == "call" && e.target_name == "g"));
    let deepest = &file.relationships[1536];
    assert_eq!(deepest.kind, "reference");
    assert_eq!(check_range(&source, &deepest.range), "inner");
}

const MODULE: &str = include_str!("../src/code/syntax_rs.rs");

#[test]
fn test_tc_34_docs() {
    let docs = MODULE
        .lines()
        .map_while(|s| s.strip_prefix("//!"))
        .collect::<String>();
    for term in ["UTF-8", "BOM", "CRLF"] {
        assert!(docs.contains(term));
    }
    let before = MODULE.split_once("pub fn parse_rust").unwrap().0;
    let parser = before
        .lines()
        .rev()
        .map_while(|s| s.strip_prefix("///"))
        .collect::<String>();
    for term in [
        "candidates",
        "warning",
        "exclusive",
        "four",
        "# Errors",
        "grammar",
        "no tree",
    ] {
        assert!(parser.contains(term), "{term}");
    }
}

#[test]
fn test_tc_35_comment_policy() {
    let mut parser = tree_sitter::Parser::new();
    parser
        .set_language(&tree_sitter_rust::LANGUAGE.into())
        .unwrap();
    let tree = parser.parse(MODULE, None).unwrap();
    let mut pending = vec![tree.root_node()];
    while let Some(node) = pending.pop() {
        if !matches!(node.kind(), "line_comment" | "block_comment") {
            pending.extend(node.named_children(&mut node.walk()));
            continue;
        }
        let line = &MODULE[node.byte_range()];
        for term in ["fr-", "tc-", "adr-", "task ", "[inferred]"] {
            assert!(!line.to_lowercase().contains(term), "{line}");
        }
    }
}

#[test]
fn test_tc_31_guard_and_assignment() {
    let source =
        "fn f(){ match input { Some(x) if valid(x) => x, _ => other } arr[index(i)] = rhs; }";
    let file = parse_rust("a.rs", source, 512).unwrap();
    assert!(file.diagnostics.is_empty());
    assert_eq!(
        file.relationships
            .iter()
            .map(|e| e.target_name.as_str())
            .collect::<Vec<_>>(),
        ["input", "valid", "x", "x", "other", "index", "i", "rhs"]
    );
}

#[test]
fn deep_modules_bound_context_copies_and_keep_source() {
    let source = format!(
        "{}fn leaf() {{}}{}fn sibling() {{}}",
        "mod m {".repeat(1500),
        "}".repeat(1500)
    );
    let file = parse_rust("deep.rs", &source, 512).unwrap();
    assert_eq!(file.diagnostics.len(), 1);
    assert!(file.diagnostics[0].message.contains("context limit"));
    assert_eq!(file.symbols.last().unwrap().qualified_name, "sibling");
    assert!(
        file.symbols
            .iter()
            .map(|s| s.enclosing.len())
            .sum::<usize>()
            < 60_000
    );
    assert_eq!(
        file.chunks
            .iter()
            .map(|c| c.text.as_str())
            .collect::<String>(),
        source
    );
}

#[test]
fn chained_calls_bound_target_bytes_and_keep_all_ranges() {
    for step in ["()", ".café()"] {
        let count = 8192;
        let separate = format!("crate::{}", "x".repeat(200));
        let source = format!("fn f() {{ start(){}; {separate}(); }}", step.repeat(count));
        let file = parse_rust("chain.rs", &source, 512).unwrap();
        assert_eq!(file.diagnostics.len(), 1);
        assert!(file.diagnostics[0].message.contains("callee"));
        let (last, chain) = file.relationships.split_last().unwrap();
        assert_eq!(last.target_name, separate);
        assert_eq!(chain.len(), count + 1);
        let start = source.find("start").unwrap();
        let mut bytes = 0;
        for (i, edge) in chain.iter().rev().enumerate() {
            assert_eq!(edge.kind, "call");
            assert_eq!(edge.range.start_byte, start);
            assert_eq!(edge.range.end_byte, start + 7 + i * step.len());
            let exact = &source[start..edge.range.end_byte - 2];
            assert!(exact.ends_with(edge.target_name.trim_start_matches('…')));
            bytes += edge.target_name.len();
        }
        assert_eq!(chain.last().unwrap().target_name, "start");
        assert!(bytes < 100 * source.len());
    }
}

#[test]
fn generic_reads_bounds_and_array_lengths_keep_their_owners() {
    let source = "fn f<T: Base>(_: [u8; len(N)]) where T: Other {
        trait Local<T: Hidden>: Parent {}
        let _ = crate::helper::<T>; helper::<T>();
    }
    impl S { fn method<U: Bound>() -> [u8; size()] where U: Extra { todo!() } }";
    let file = parse_rust("lib.rs", source, 512).unwrap();
    assert!(file.diagnostics.is_empty());
    let rows = file
        .relationships
        .iter()
        .map(|e| {
            let owner = e.source_id.as_ref().map(|id| {
                file.symbols
                    .iter()
                    .find(|s| &s.id == id)
                    .unwrap()
                    .name
                    .as_str()
            });
            (e.kind.as_str(), e.target_name.as_str(), owner)
        })
        .collect::<Vec<_>>();
    assert_eq!(
        rows,
        [
            ("reference", "Base", Some("f")),
            ("call", "len", Some("f")),
            ("reference", "N", Some("f")),
            ("reference", "Other", Some("f")),
            ("implementation", "Parent", None),
            ("reference", "crate::helper", Some("f")),
            ("call", "helper::<T>", Some("f")),
            ("reference", "Bound", Some("method")),
            ("call", "size", Some("method")),
            ("reference", "Extra", Some("method"))
        ]
    );
}

#[test]
fn tuple_struct_destinations_are_neither_calls_nor_reads() {
    let source = "struct Pair(i32,i32); fn split(p: Pair) { let (a,b); Pair(a,b) = p; }";
    let file = parse_rust("lib.rs", source, 512).unwrap();
    assert!(file.diagnostics.is_empty());
    assert_eq!(file.relationships.len(), 1);
    assert_eq!(file.relationships[0].kind, "reference");
    assert_eq!(file.relationships[0].target_name, "p");
}

#[test]
fn negative_pattern_comments_do_not_change_method_identity() {
    let source = "impl Buf<{ match 0 { -1 => 2, _ => 3 } }> { fn run() {} }";
    let plain = parse_rust("lib.rs", source, 512).unwrap();
    for pattern in ["- /* gap */ 1", "- // gap\n 1"] {
        let file = parse_rust("lib.rs", &source.replace("-1", pattern), 512).unwrap();
        assert!(file.diagnostics.is_empty());
        assert_eq!(
            plain.symbols[0].qualified_name,
            file.symbols[0].qualified_name
        );
        assert_eq!(plain.symbols[0].logical_id, file.symbols[0].logical_id);
        assert_eq!(plain.symbols[0].id, file.symbols[0].id);
    }
}
