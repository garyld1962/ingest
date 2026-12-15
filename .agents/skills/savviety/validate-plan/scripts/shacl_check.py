#!/usr/bin/env python3
"""Check a portable Savviety graph in process. No imports, network or inference from the data."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import warnings

SHAPES = Path(__file__).resolve().parent.parent / "shapes"


def parse_graph(content):
    from rdflib import Graph
    # RDFLib's JSON-LD parser constructs this deprecated class internally.
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", r"^ConjunctiveGraph is deprecated, use Dataset instead\.$",
                                DeprecationWarning, r"^rdflib\.plugins\.parsers\.jsonld$")
        return Graph().parse(data=content, format="json-ld")


def check(path):
    content = path.read_bytes()
    report = {"conforms": False, "violations": [], "warnings": [],
              "checkedAt": datetime.now(timezone.utc).isoformat(),
              "graphHash": "sha256:" + hashlib.sha256(content).hexdigest()}
    try:
        from pyshacl import validate
        from rdflib import BNode, Graph, RDF, SH
    except ImportError:
        report["error"] = "SHACL unavailable. Install with python3 -m pip install pyshacl"
        return report

    doc = json.loads(content)
    context = json.loads((SHAPES / "savviety.context.jsonld").read_text())["@context"]
    if doc.get("@context") != context or not isinstance(doc.get("@graph"), list):
        raise ValueError("expected the embedded Savviety v5 context and an @graph array")

    def reject_nested_context(value):
        if isinstance(value, dict):
            if "@context" in value:
                raise ValueError("nested JSON-LD contexts are not allowed")
            for item in value.values():
                reject_nested_context(item)
        elif isinstance(value, list):
            for item in value:
                reject_nested_context(item)

    reject_nested_context({key: value for key, value in doc.items() if key != "@context"})
    data = parse_graph(content)
    shapes = Graph().parse(SHAPES / "savviety.shacl.ttl", format="turtle")
    conforms, results, _ = validate(data, shacl_graph=shapes, allow_warnings=True, inference="none")
    report["conforms"] = conforms
    for result in results.subjects(RDF.type, SH.ValidationResult):
        bucket = "warnings" if results.value(result, SH.resultSeverity) == SH.Warning else "violations"
        def field(predicate):
            value = results.value(result, predicate)
            return "(anonymous)" if isinstance(value, BNode) else str(value or "")
        report[bucket].append({"focus": field(SH.focusNode), "path": field(SH.resultPath),
                               "message": field(SH.resultMessage)})
    for key in ("warnings", "violations"):
        report[key].sort(key=lambda row: (row["focus"], row["path"], row["message"]))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        report = check(args.graph)
        text = json.dumps(report, indent=2)
        if args.out:
            args.out.write_text(text + "\n")
        print(text)
        if "error" in report:
            print(report["error"], file=sys.stderr)
            return 2
        return 0 if report["conforms"] else 1
    except (OSError, ValueError, TypeError, AttributeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
