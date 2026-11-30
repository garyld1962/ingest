#!/usr/bin/env python3
"""Check ingest-code navigation against a restored Stateless checkout."""

import argparse
import json
from pathlib import Path
import sqlite3
import subprocess


def main():
    """Index the Stateless checkout with the C# helper and verify navigation.

    Reads Response Envelope version 2: C# semantic capabilities come from
    ``capabilities.languages.csharp``, the ``status`` analysis block from
    ``data.analysis.csharp``, and the stored C# Semantic Analysis from the
    index state's ``semantic_analyses.csharp``. Writes the same results report
    as before, to stdout and to ``--output`` when given. Serves FR-9 and FR-10.
    """
    workspace = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", type=Path, default=workspace / "stateless")
    parser.add_argument("--binary", type=Path, default=workspace / "target/debug/ingest-code")
    parser.add_argument("--helper", type=Path, default=workspace / "helpers/IngestCode.Roslyn/bin/Debug/net10.0/IngestCode.Roslyn.dll")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    root = args.repository.resolve()
    binary = args.binary.resolve()

    def request(*arguments):
        process = subprocess.run([str(binary), "--root", str(root), *arguments],
                                 capture_output=True, text=True, check=True)
        response = json.loads(process.stdout)
        assert not response["freshness"]["stale"], arguments
        return response, len(process.stdout.encode("utf-8"))

    indexed, _ = request("index", "--semantic", "--helper", str(args.helper.resolve()),
                         "--project", "example/OnOffExample/OnOffExample.csproj",
                         "--target-framework", "net10.0")
    assert len(indexed["projects"]) == 2, indexed["projects"]
    assert all(project["complete"] for project in indexed["projects"])
    assert indexed["diagnostics_by_severity"].get("error", 0) == 0
    csharp = indexed["capabilities"]["languages"]["csharp"]
    assert csharp["call_graph"]

    index_uri = (root / ".ingest-code/index.sqlite").as_uri() + "?mode=ro"
    with sqlite3.connect(index_uri, uri=True) as connection:
        state = json.loads(connection.execute("SELECT json FROM state").fetchone()[0])
    semantic = state["semantic_analyses"]["csharp"]
    assert not [edge for edge in semantic["relationships"] if not edge["resolved"]]
    assert semantic["non_call_ranges"]

    def data(*arguments):
        return request(*arguments)[0]["data"]

    overloads = data("find-method", "Fire", "--path", "src/Stateless/StateMachine.cs")["items"]
    assert len(overloads) == 5
    semantic_ids = [{declaration["semantic_id"] for declaration in semantic["declarations"]
                     if declaration["symbol_id"] == symbol["id"]} for symbol in overloads]
    assert all(len(ids) == 1 for ids in semantic_ids)
    assert len(set.union(*semantic_ids)) == 5
    for symbol in overloads:
        calls = data("callees", symbol["id"])["items"]
        assert any(edge["resolved"] and ".InternalFire(" in edge["target_name"] for edge in calls)
        assert not any(edge["target_name"].startswith("nameof(") for edge in calls)

    fire = next(symbol for symbol in overloads if symbol["signature"] == "public void Fire(TTrigger trigger)")
    example_path = "example/OnOffExample/Program.cs"
    incoming = data("callers", fire["id"])["items"]
    example_calls = [edge for edge in incoming if edge["path"] == example_path]
    assert len(example_calls) == 1
    edge = example_calls[0]
    source = (root / edge["path"]).read_bytes()
    assert source[edge["range"]["start_byte"]:edge["range"]["end_byte"]].decode() == "onOffSwitch.Fire(pressed)"
    main_symbol = data("find-method", edge["source_id"])["items"][0]
    assert main_symbol["qualified_name"] == "OnOffExample.Program.Main"
    assert any(edge["target_id"] == fire["id"] for edge in data("callees", main_symbol["id"])["items"])
    assert any(edge["path"] == example_path for edge in data("references", fire["id"])["items"])
    assert data("callers", "InternalFire")["total"] == 5
    assert data("callers", "InternalFireQueued")["total"] == 1

    partials = data("find-symbol", "Stateless.StateMachine<TState,TTrigger>")["items"]
    assert len(partials) > 1
    assert len({symbol["logical_id"] for symbol in partials}) == 1
    first = data("references", partials[0]["id"])["total"]
    last = data("references", partials[-1]["id"])["total"]
    assert first == last and first > 0

    execute = data("find-method", "Execute", "--path", "src/Stateless/EntryActionBehaviour.cs")["items"]
    contract = next(symbol for symbol in execute if "abstract" in symbol["signature"])
    implementations = data("implementations", contract["id"])
    assert {edge["source_id"] for edge in implementations["items"]} == {
        symbol["id"] for symbol in execute if "override" in symbol["signature"]
    }
    assert implementations["total"] == 4

    focused, focused_bytes = request("context", "InternalFireQueued", "--path",
                                     "src/Stateless/StateMachine.cs", "--budget", "3000")
    assert not focused["unresolved_relationships"]
    assert focused["diagnostics_selected_total"] == 0
    assert focused["diagnostics_total"] > 0  # Unselected projects remain syntax-only.
    assert focused["data"]["tokens_used"] <= 3000
    for item in focused["data"]["items"]:
        chunk = item["chunk"]
        source = (root / chunk["path"]).read_bytes()
        assert source[chunk["range"]["start_byte"]:chunk["range"]["end_byte"]].decode() == chunk["text"]

    status, status_bytes = request("status")
    status_analysis = status["data"]["analysis"]["csharp"]
    assert "relationships" not in status_analysis
    assert "declarations" not in status_analysis
    repeated, _ = request("index", "--semantic", "--helper", str(args.helper.resolve()),
                          "--project", "example/OnOffExample/OnOffExample.csproj",
                          "--target-framework", "net10.0")
    assert repeated["data"]["parsed"] == 0
    assert repeated["data"]["reused"] == status["data"]["files"]
    # The indexer deliberately retries incomplete coverage, including files
    # outside the selected projects. This does not imply a failed binding.
    assert repeated["data"]["semantic_refreshed"] == (
        repeated["capabilities"]["languages"]["csharp"]["semantic_status"] == "incomplete"
    )

    report = {
        "repository": "dotnet-state-machine/stateless",
        "commit": indexed["provenance"]["indexed_commit"],
        "framework": "net10.0",
        "projects": indexed["projects"],
        "semantic_status": csharp["semantic_status"],
        "diagnostics_by_severity": indexed["diagnostics_by_severity"],
        "files": status["data"]["files"],
        "symbols": status["data"]["symbols"],
        "semantic_declarations": len(semantic["declarations"]),
        "semantic_relationships": len(semantic["relationships"]),
        "semantic_unresolved_relationships": 0,
        "compile_time_nameof_expressions": len(semantic["non_call_ranges"]),
        "fire_overloads_verified": len(overloads),
        "partial_locations_verified": len(partials),
        "override_implementations_verified": implementations["total"],
        "cross_project_callers_callees_references_verified": True,
        "source_ranges_verified": True,
        "unchanged_syntax_files_reused": repeated["data"]["reused"],
        "semantic_refreshed_on_incomplete_coverage": repeated["data"]["semantic_refreshed"],
        "focused_context_response_bytes": focused_bytes,
        "focused_context_estimated_item_tokens": focused["data"]["tokens_used"],
        "status_response_bytes": status_bytes,
        "coverage_limit": "Only Stateless and OnOffExample were loaded; other examples and tests remain syntax-only.",
    }
    output = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(output)
    print(output, end="")


if __name__ == "__main__":
    main()
