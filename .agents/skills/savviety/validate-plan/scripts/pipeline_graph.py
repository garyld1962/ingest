#!/usr/bin/env python3
"""Validate the shared procedure against the Orchestrator and render it for readers."""
import argparse
from pathlib import Path
import re
import sys

import yaml

from validate_plan import UniqueLoader

SCRIPTS = Path(__file__).resolve().parent
BUNDLE = SCRIPTS.parent
SOURCE = BUNDLE.parent if BUNDLE.name == "workflow-contracts" else BUNDLE
GRAPH = SOURCE / "pipeline.graph.yaml"
ONTOLOGY = (SOURCE.parent if SOURCE.name == "shared" else SOURCE) / "ONTOLOGY.md"
GUIDE = SOURCE.parent / "docs/system-guide-simplified.md"
START, END = "<!-- pipeline.graph:start -->", "<!-- pipeline.graph:end -->"
PHASES = ("specification", "planning", "build_and_verify", "release_signoff")
KINDS = {"human_gate": "Human Judgment", "deterministic_script": "Deterministic Orchestrator",
         "bounded_agent": "Bounded Stateless Agents"}
FIELDS = {"id", "phase", "kind", "role", "script_or_skill", "inputs", "outputs", "max_attempts", "edges"}
STAGE_NODES = ("prd_validation", "planning", "task_execute", "milestone_review", "checkpoint_invariants",
               "domain_review", "adversarial_review", "doc_pass", "plan_alignment", "prd_acceptance")


# The graph documents run.py. Check every outcome independently of reachability.
TRANSITIONS = {
    "spec_package": {"on_pass": ["prd_validation"]},
    "prd_validation": {"on_pass": ["planning"], "on_fail": ["blocked"], "on_question": ["spec_package"]},
    "planning": {"on_pass": ["preflight"], "on_fail": ["blocked"]},
    "preflight": {"on_pass": ["contract_lint"], "on_fail": ["blocked"], "on_question": ["planning"]},
    "contract_lint": {"on_pass": ["task_execute"], "on_fail": ["blocked"], "on_skip": ["task_execute"]},
    "task_execute": {"on_pass": ["write_scope_gate"], "on_fail": ["task_execute"], "on_exhausted": ["blocked"],
                     "on_question": ["report_triage"], "on_skip": ["checkpoint_checks"]},
    "report_triage": {"on_pass": ["task_execute"], "on_fail": ["task_execute"], "on_question": ["task_execute"]},
    "write_scope_gate": {"on_pass": ["task_check"], "on_fail": ["task_execute"], "on_exhausted": ["blocked"]},
    "task_check": {"on_pass": ["record_task"], "on_fail": ["task_execute"], "on_exhausted": ["blocked"]},
    "record_task": {"on_pass": ["milestone_review"], "on_fail": ["task_execute"], "on_exhausted": ["blocked"]},
    "milestone_review": {"on_pass": ["task_execute"], "on_fail": ["blocked"], "on_skip": ["task_execute"]},
    "checkpoint_checks": {"on_pass": ["checkpoint_invariants", "domain_review"],
                          "on_fail": ["checkpoint_fix"], "on_exhausted": ["blocked"]},
    "checkpoint_fix": {"on_pass": ["checkpoint_checks"], "on_fail": ["blocked"]},
    "checkpoint_invariants": {"on_pass": ["adversarial_review"], "on_fail": ["blocked"]},
    "domain_review": {"on_pass": ["adversarial_review"], "on_fail": ["blocked"]},
    "adversarial_review": {"on_skip": ["doc_pass"]},
    "doc_pass": {"on_pass": ["documentation_review", "plan_alignment", "prd_acceptance"],
                 "on_fail": ["blocked"], "on_skip": ["plan_alignment", "prd_acceptance"]},
    "documentation_review": {"on_pass": ["triage_judge"], "on_fail": ["blocked"]},
    "plan_alignment": {"on_pass": ["triage_judge"], "on_fail": ["blocked"]},
    "prd_acceptance": {"on_pass": ["triage_judge"], "on_fail": ["blocked"]},
    "triage_judge": {"on_pass": ["triage_second_pass"], "on_fail": ["triage_policy"], "on_skip": ["final_checks"]},
    "triage_second_pass": {"on_pass": ["triage_policy"], "on_fail": ["triage_policy"], "on_skip": ["triage_policy"]},
    "triage_policy": {"on_pass": ["defect_fix_and_prove"], "on_skip": ["final_checks"]},
    "defect_fix_and_prove": {"on_pass": ["prove_fix"], "on_fail": ["final_checks"], "on_skip": ["final_checks"]},
    "prove_fix": {"on_pass": ["defect_fix_and_prove"], "on_fail": ["defect_fix_and_prove"], "on_unsafe": ["blocked"]},
    "final_checks": {"on_pass": ["freeze_receipt"], "on_fail": ["rollback_fixes"], "on_skip": ["freeze_receipt"]},
    "rollback_fixes": {"on_pass": ["freeze_receipt"], "on_fail": ["blocked"]},
    "blocked": {"on_pass": ["freeze_receipt"]},
    "freeze_receipt": {"on_pass": ["shacl_validate"]},
    "shacl_validate": {"on_pass": ["issue_sync"], "on_fail": ["issue_sync"]},
    "issue_sync": {"on_pass": ["run_report"], "on_skip": ["run_report"]},
    "run_report": {"on_pass": ["lead_signoff"], "on_skip": ["lead_signoff"]},
    "lead_signoff": {"on_pass": ["release_approval"], "on_fail": ["repair_round"], "on_question": ["spec_package"]},
    "repair_round": {"on_pass": ["lead_signoff"], "on_fail": ["repair_round"]},
    "release_approval": {},
}


def load(path=GRAPH):
    data = yaml.load(path.read_text(), Loader=UniqueLoader)
    if not isinstance(data, dict) or set(data) != {"nodes"} or not isinstance(data["nodes"], list):
        raise ValueError("expected a nodes list")
    return data["nodes"]


def strings(values):
    return isinstance(values, list) and values and all(isinstance(v, str) and v.strip() for v in values)


def validate(nodes):
    import run

    actors = ONTOLOGY.read_text().split("### Actors and roles", 1)[-1].split("###", 1)[0]
    roles = set(re.findall(r"^\| ([A-Za-z ]+) \|", actors, re.M)) - {"Role"}
    if len(roles) != 8:
        raise ValueError("expected eight roles in ONTOLOGY.md")
    by_id = {}
    for node in nodes:
        if not isinstance(node, dict) or set(node) - {"stage"} != FIELDS:
            raise ValueError(f"invalid node fields: {node}")
        name = node["id"]
        if not isinstance(name, str) or not re.fullmatch("[a-z][a-z_0-9]*", name) or name in by_id:
            raise ValueError(f"invalid or duplicate id: {name}")
        if (not all(isinstance(node[k], str) for k in ("phase", "kind", "role", "script_or_skill"))
                or node["phase"] not in PHASES or node["kind"] not in KINDS or node["role"] not in roles):
            raise ValueError(f"{name}: invalid phase, kind or role")
        if not strings(node["inputs"]) or not strings(node["outputs"]):
            raise ValueError(f"{name}: missing inputs or outputs")
        if type(node["max_attempts"]) is not int or node["max_attempts"] < 1:
            raise ValueError(f"{name}: invalid max_attempts")
        script = node["script_or_skill"]
        if script not in ("execute-plan", "prd-create") and not (
                re.fullmatch(r"\w+\.py", script) and (SCRIPTS / script).is_file()):
            raise ValueError(f"{name}: unknown script or skill {script}")
        edges = node["edges"]
        if not isinstance(edges, dict) or bool(edges) == (name == "release_approval") or any(
                key not in ("on_pass", "on_fail", "on_skip", "on_question", "on_exhausted", "on_unsafe") or not strings(dest)
                for key, dest in edges.items()):
            raise ValueError(f"{name}: invalid edges")
        by_id[name] = node
    if ([n["id"] for n in nodes if "stage" in n] != list(STAGE_NODES)
            or [n["stage"] for n in nodes if "stage" in n] != list(run.STAGES)
            or [by_id[k]["stage"] for k in STAGE_NODES if k in (
                "checkpoint_invariants", "domain_review", "doc_pass", "plan_alignment", "prd_acceptance")]
            != list(run.STAGE_OF.values())):
        raise ValueError("receipt stages differ from run.py")
    for key, limit in (("task_execute", run.ATTEMPTS), ("write_scope_gate", run.ATTEMPTS),
                       ("task_check", run.ATTEMPTS), ("checkpoint_checks", run.CHECK_ROUNDS),
                       ("checkpoint_fix", run.CHECK_ROUNDS - 1)):
        if by_id.get(key, {}).get("max_attempts") != limit:
            raise ValueError(f"{key}: retry count differs from run.py")
    for key in ("contract_lint", "write_scope_gate", "task_check", "report_triage", "triage_judge",
                "defect_fix_and_prove", "freeze_receipt", "shacl_validate", "lead_signoff"):
        if key not in by_id:
            raise ValueError(f"missing procedure node: {key}")
    seen, todo = set(), ["spec_package"]
    while todo:
        name = todo.pop()
        if name not in by_id:
            raise ValueError(f"unknown destination: {name}")
        if name not in seen:
            seen.add(name)
            todo.extend(dest for values in by_id[name]["edges"].values() for dest in values)
    if seen != set(by_id):
        raise ValueError(f"unreachable nodes: {sorted(set(by_id) - seen)}")
    for name, expected in TRANSITIONS.items():
        if name not in by_id or by_id[name]["edges"] != expected:
            raise ValueError(f"{name}: outcome edges differ from the Orchestrator")
    can_finish = {"release_approval"}
    for _ in nodes:
        for name, node in by_id.items():
            if any(dest in can_finish for values in node["edges"].values() for dest in values):
                can_finish.add(name)
    if can_finish != seen:
        raise ValueError("missing terminal node or no path to release approval")


def groups(nodes):
    for phase in PHASES:
        yield phase.replace("_", " ").title(), [n for n in nodes if n["phase"] == phase]


def label(node):
    return node.get("stage", node["id"].replace("_", " ").capitalize()) + " · " + node["role"]


def mermaid(nodes):
    lines = ["flowchart TB"]
    for i, (title, group) in enumerate(groups(nodes)):
        lines.append(f'  subgraph phase{i}["{title}"]')
        for kind, heading in KINDS.items():
            members = [n for n in group if n["kind"] == kind]
            if members:
                lines.append(f'    subgraph p{i}_{kind}["{heading}"]')
                lines.extend(f'      {n["id"]}["{label(n)}"]' for n in members)
                lines.append("    end")
        lines.append("  end")
    for node in nodes:
        for outcome, targets in node["edges"].items():
            for target in targets:
                lines.append(f'  {node["id"]} -->|{outcome[3:]}| {target}')
    return "\n".join(lines) + "\n"


def diagram(nodes):
    """Show the same labeled edges offline. Following a destination jumps to its outgoing branches."""
    from html import escape

    labels = {node["id"]: label(node).split(" · ")[0] for node in nodes}
    lines = []
    y = 0
    for title, group in groups(nodes):
        y += 30
        lines.append(f'<text x="12" y="{y}" font-size="16" font-weight="bold">{escape(title)}</text>')
        y += 14
        for node in group:
            branches = [(event[3:], dest) for event, targets in node["edges"].items() for dest in targets]
            height = max(56, len(branches) * 30)
            mid = y + height // 2
            lines.extend([
                f'<g id="step-{escape(node["id"])}">',
                f'<rect x="8" y="{y}" width="235" height="{height}" rx="6" fill="var(--rule)"/>',
                f'<text x="18" y="{mid - 3}" font-weight="bold">{escape(labels[node["id"]])}</text>',
                f'<text x="18" y="{mid + 15}" fill="var(--muted)">{escape(node["role"])}</text>'])
            for i, (outcome, target) in enumerate(branches):
                row = mid + (2 * i - len(branches) + 1) * 15
                lines.extend([
                    f'<path d="M243 {mid} H257 V{row} H269 M340 {row} h22 l-5 -4 m5 4 l-5 4" '
                    'stroke="currentColor" fill="none"/>',
                    f'<text x="275" y="{row + 4}">{escape(outcome)}</text>',
                    f'<a href="#step-{escape(target)}"><text x="372" y="{row + 4}" fill="var(--accent)" '
                    f'text-decoration="underline">{escape(labels[target])}</text></a>'])
            lines.append("</g>")
            y += height + 8
    return (f'<svg viewBox="0 0 620 {y}" width="100%" fill="currentColor" font-size="13" '
            'aria-label="Procedure by phase. Select a destination to follow the next step.">'
            + "".join(lines) + "</svg>")


def render(out, diagram, check):
    original = out.read_text() if out.exists() else ""
    if out.suffix == ".md":
        if original.count(START) != 1 or original.count(END) != 1:
            raise ValueError(f"{out}: expected one marked diagram")
        before, rest = original.split(START)
        _, after = rest.split(END)
        diagram = before + START + "\n```mermaid\n" + diagram + "```\n" + END + after
    if check and original != diagram:
        raise ValueError(f"{out} is stale. Run pipeline_graph.py render-mermaid --out {out}")
    if not check:
        out.write_text(diagram)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate")
    draw = commands.add_parser("render-mermaid")
    draw.add_argument("--check", action="store_true")
    draw.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        nodes = load()
        validate(nodes)
        if args.command == "render-mermaid":
            if args.check or args.out:
                render(args.out or GUIDE, mermaid(nodes), args.check)
            else:
                sys.stdout.write(mermaid(nodes))
    except (OSError, ValueError, TypeError, yaml.YAMLError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
