use ingest::code::syntax_py::parse_python;

#[test]
fn only_indexed_python_classes_source_implementations() {
    let source = "\
class Base: pass
def make():
    @decorate
    class Local(Base): pass
if enabled:
    class Conditional(Base): pass
@decorate
class Indexed(Base): pass
";
    let file = parse_python("a.py", source, 4096).unwrap();
    assert!(file.diagnostics.is_empty());
    let indexed = file.symbols.iter().find(|s| s.name == "Indexed").unwrap();
    let sources: Vec<_> = file
        .relationships
        .iter()
        .filter(|r| r.kind == "implementation" && r.target_name == "Base")
        .map(|r| {
            r.source_id.as_deref().map(|id| {
                file.symbols
                    .iter()
                    .find(|symbol| symbol.id == id)
                    .unwrap()
                    .name
                    .as_str()
            })
        })
        .collect();
    assert_eq!(sources, [Some(indexed.name.as_str())]);
}
