use ingest::code::syntax::parse_csharp;

#[test]
fn extracts_scopes_signatures_docs_and_exact_ranges() {
    let source = "using System;\r\nnamespace Acme;\r\n/// <summary>Café</summary>\r\n[Serializable]\r\npublic partial class Box<T> {\r\n    /// <summary>Construct</summary>\r\n    public Box(int count) {}\r\n    public string Name { get; set; }\r\n    public T Echo(T value) => value;\r\n    class Nested { public void Run() {} }\r\n}\r\n";
    let f = parse_csharp("Box.cs", source, 256).unwrap();
    assert!(f.diagnostics.is_empty());
    let ty = f.symbols.iter().find(|s| s.kind == "class").unwrap();
    assert_eq!(ty.qualified_name, "Acme.Box<T>");
    assert!(ty.partial);
    assert!(ty.documentation.contains("Café"));
    assert!(ty.signature.starts_with("[Serializable]"));
    assert_eq!(ty.source_range.start_line, 3);
    assert_eq!(ty.declaration_range.start_line, 4);
    let method = f.symbols.iter().find(|s| s.name == "Echo").unwrap();
    assert_eq!(method.signature, "public T Echo(T value)");
    assert_eq!(method.enclosing[0].qualified_name, "Acme");
    assert_eq!(method.enclosing[1].qualified_name, "Acme.Box<T>");
    assert!(f.symbols.iter().any(|s| s.kind == "constructor"));
    assert!(f.symbols.iter().any(|s| s.kind == "property"));
    assert!(f
        .symbols
        .iter()
        .any(|s| s.qualified_name == "Acme.Box<T>.Nested.Run"));
    for c in f.chunks.iter().chain(&f.imports) {
        assert_eq!(c.text, source[c.range.start_byte..c.range.end_byte]);
        assert!(c.text.len() <= 256);
    }
}

#[test]
fn overloads_are_distinct_and_partial_locations_share_identity() {
    let a = parse_csharp(
        "A.cs",
        "namespace N { partial class C { partial void M(int x); void M(string x) {} } }",
        256,
    )
    .unwrap();
    let b = parse_csharp(
        "B.cs",
        "namespace N { partial class C { partial void M(int renamed) {} } }",
        256,
    )
    .unwrap();
    assert_eq!(a.symbols[0].logical_id, b.symbols[0].logical_id);
    assert_ne!(a.symbols[0].id, b.symbols[0].id);
    let methods: Vec<_> = a.symbols.iter().filter(|s| s.name == "M").collect();
    assert_ne!(methods[0].logical_id, methods[1].logical_id);
    assert_eq!(methods[0].logical_id, b.symbols[1].logical_id);
}

#[test]
fn oversized_method_splits_at_statements_and_preserves_all_bytes() {
    let statements = "        Console.WriteLine(\"Café 中\");\n".repeat(80);
    let source = format!("class C {{ void Large() {{\n{statements}    }} }}");
    let f = parse_csharp("Large.cs", &source, 128).unwrap();
    let method = f.symbols.iter().find(|s| s.name == "Large").unwrap();
    let chunks: Vec<_> = f
        .chunks
        .iter()
        .filter(|c| c.symbol_id.as_deref() == Some(&method.id))
        .collect();
    assert!(chunks.len() > 3);
    assert!(chunks.iter().any(|c| c.strategy == "syntax_split"));
    assert_eq!(
        chunks.iter().map(|c| c.text.as_str()).collect::<String>(),
        source[method.source_range.start_byte..method.source_range.end_byte]
    );
    assert!(chunks.iter().all(|c| c.text.len() <= 128));
}

#[test]
fn oversized_single_statement_and_broken_syntax_have_labeled_fallback() {
    let source = format!(
        "class C {{ void M() {{ var s = \"{}\"; }} }}",
        "中".repeat(100)
    );
    let f = parse_csharp("A.cs", &source, 31).unwrap();
    assert!(f.chunks.iter().any(|c| c.strategy == "text_split"));
    assert!(f.chunks.iter().all(|c| c.text.len() <= 31));
    let broken = "class C { void Valid() {} void Broken( { 中";
    let f = parse_csharp("B.cs", broken, 16).unwrap();
    assert!(!f.diagnostics.is_empty());
    let fallback: String = f
        .chunks
        .iter()
        .filter(|c| c.strategy == "syntax_error_fallback")
        .map(|c| c.text.as_str())
        .collect();
    assert_eq!(fallback, broken);
}

#[test]
fn block_namespaces_explicit_interfaces_and_ref_overloads() {
    let source = "namespace A { namespace B { interface I { void M(); } class C : I { void I.M() {} void M(ref int a) {} void M(int a) {} } } }";
    let f = parse_csharp("A.cs", source, 256).unwrap();
    assert!(f.symbols.iter().any(|s| s.qualified_name == "A.B.C.I.M"));
    let m: Vec<_> = f
        .symbols
        .iter()
        .filter(|s| s.qualified_name == "A.B.C.M")
        .collect();
    assert_ne!(m[0].logical_id, m[1].logical_id);
}

#[test]
fn generic_parameter_names_do_not_split_partial_identity_and_block_docs_attach() {
    let a = parse_csharp("A.cs", "/** <summary>A generic type</summary> */\npartial class C<T> { partial void M<U>(T first, U second); }", 256).unwrap();
    let b = parse_csharp(
        "B.cs",
        "partial class C<V> { partial void M<W>(V renamed, W other) {} }",
        256,
    )
    .unwrap();
    assert!(a.symbols[0].documentation.contains("generic type"));
    assert_eq!(a.symbols[0].logical_id, b.symbols[0].logical_id);
    assert_eq!(a.symbols[1].logical_id, b.symbols[1].logical_id);
}

#[test]
fn type_context_keeps_fields_and_enum_values_without_copying_method_bodies() {
    let source = "class C { public int Count; void M() { Count++; } public const string Label = \"a_b\"; } enum State { Open, Closed }";
    let f = parse_csharp("A.cs", source, 256).unwrap();
    let ty = f.symbols.iter().find(|s| s.name == "C").unwrap();
    let context: String = f
        .chunks
        .iter()
        .filter(|c| c.symbol_id.as_deref() == Some(&ty.id))
        .map(|c| c.text.as_str())
        .collect();
    assert!(context.contains("public int Count"));
    assert!(context.contains("public const string Label"));
    assert!(!context.contains("Count++"));
    let enumeration = f.symbols.iter().find(|s| s.name == "State").unwrap();
    let context: String = f
        .chunks
        .iter()
        .filter(|c| c.symbol_id.as_deref() == Some(&enumeration.id))
        .map(|c| c.text.as_str())
        .collect();
    assert!(context.contains("Open, Closed"));
}
