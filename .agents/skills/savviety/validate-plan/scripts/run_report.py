#!/usr/bin/env python3
"""Write the Run Report: one self-contained ``report.html`` for a person, from the receipt and the Issue Log.

The receipt is the record for machines; this page tells a person what the
run did. Every count, Level, state, commit and path is read here from the
frozen receipt and the Issue Log, and an agent supplies only the plain-words
explanations, through ``--prose``. A report that misstates what happened is
worse than a technical one, so the facts never pass through an agent. The
page has no script, no stylesheet link and no other network resource, so it
reads the same offline and from any folder. Every value is HTML-escaped,
since summaries and evidence quote code. Serves FR-57.

The outcome states the receipt's three facts: whether the gates passed on
the candidate, how many Findings wait for a decision, and which tasks are
parked. When the run folder holds ``decisions.json`` the page also shows
the engineer's decisions, read through ``dispose.py`` so that the page and
``dispose.py list`` count the same way. The page is written once at the
freeze and again after each decision; it never says whether the run is
accepted, which is for ``validate_receipt.py`` alone to say (Closed
Decisions "The three facts" and "`ACCEPTED`" of
docs/plans/2026-12-04-pipeline-fix-phase-1/plan.md).
"""
from __future__ import annotations

import argparse
import html
import json
from pathlib import Path
import re
import sys

import dispose
import issue_log
from issue_log import LEVELS, STATES, load_issues, run_sightings
from validate_receipt import auto_resolved
from workflow_schema import read_receipt

PARKED_SECTION = ("incomplete-tasks", "Incomplete Tasks")
"""The section that leads the page of a run that did not build every task; a page with all built has none."""

SECTIONS = (
    ("outcome", "Outcome"),
    ("needs-decision", "Needs your decision"),
    ("built", "What was built"),
    ("fixed", "What was fixed"),
    ("left", "What was left"),
)
"""The report's sections as (id, heading), in the order the Closed Decision "Run Report, order" sets."""

GAP_RULE = "unlisted-case-gap"
"""The rule of a test case a reviewer suggested that the AERS Test Cases section does not hold."""

GAP_HEADING = "Test cases a reviewer suggested that the Test Cases section does not hold"
"""The heading under "What was left" for Issues of :data:`GAP_RULE`."""

SET_ASIDE = (("Deferred", "Deferred: medium or low severity"),
             ("Dismissed", "Dismissed: not a fault"))
"""The Issue states listed last under "What was left", each under a heading of its own.

A step-script run's judges set these aside so that the engineer does not
have to decide them. They stay on the page as lists to scan: a judge that
grades a real fault as medium, or as not a fault, can only be caught there.
"""

STYLE = """
:root { --bg: #fbfbf9; --fg: #1d1d1b; --muted: #5f5f5a; --rule: #dcdcd6; --accent: #8a3b12; }
@media (prefers-color-scheme: dark) {
  :root { --bg: #161615; --fg: #ececea; --muted: #a3a39e; --rule: #3a3a37; --accent: #f0a36b; }
}
body { background: var(--bg); color: var(--fg); margin: 0;
  font: 16px/1.55 system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width: 46rem; margin: 0 auto; padding: 1.5rem 1rem 4rem; }
h1 { font-size: 1.5rem; margin: 0 0 .25rem; }
h2 { font-size: 1.15rem; margin: 2rem 0 .5rem; border-bottom: 1px solid var(--rule); padding-bottom: .25rem; }
h3 { font-size: 1rem; margin: 1.25rem 0 .25rem; color: var(--accent); }
dl { display: grid; grid-template-columns: max-content auto; gap: .15rem 1rem; margin: 1rem 0; }
dt { color: var(--muted); }
dd { margin: 0; }
ul { padding-left: 1.1rem; }
li.issue { margin: 0 0 1rem; }
li.issue p { margin: 0 0 .2rem; }
.decision { font-size: .95rem; }
.where { color: var(--muted); font-size: .9rem; overflow-wrap: anywhere; }
code { font: .9em ui-monospace, SFMono-Regular, Menlo, monospace; overflow-wrap: anywhere; }
table { border-collapse: collapse; width: 100%; }
th, td { text-align: left; padding: .25rem .5rem .25rem 0; border-bottom: 1px solid var(--rule); }
.none { color: var(--muted); }
.notice { border-left: 3px solid var(--accent); padding-left: .75rem; }
"""
"""The page's only styling, inline, with a dark variant for a browser set to dark mode."""


ACCEPTED_WORD = re.compile(r"\bACCEPTED\b")
"""The validator's word, which no text an agent supplies may put on the page."""


class Refused(Exception):
    """Input the report cannot be written from: an unreadable receipt, a bad prose file, or a log without the run's Issues."""


def esc(value) -> str:
    """Escapes any value for HTML text or a quoted attribute."""
    return html.escape(str(value), quote=True)


def load_prose(path: Path | None, seen: set[str]) -> dict:
    """Reads the prose file and refuses one that names an Issue the run did not see.

    An entry for an unknown Issue means the agent explained something this
    run did not find, so the report would attach words to nothing; it is
    refused rather than dropped so the mistake is seen (Closed Decision
    "Run Report, prose").
    """
    if path is None:
        return {"outcome": None, "issues": {}}
    try:
        prose = json.loads(path.read_text())
    except (OSError, ValueError) as err:
        raise Refused(f"cannot read the prose file {path}: {err}") from err
    outcome = prose.get("outcome") if isinstance(prose, dict) else None
    issues = prose.get("issues", {}) if isinstance(prose, dict) else None
    if not isinstance(prose, dict) or not (outcome is None or isinstance(outcome, str)) \
            or not isinstance(issues, dict) or not all(isinstance(v, str) for v in issues.values()):
        raise Refused('the prose file must be {"outcome": "<text>", "issues": {"<issue id>": "<text>"}}')
    if any(ACCEPTED_WORD.search(text) for text in (outcome or "", *issues.values())):
        raise Refused("the prose file says ACCEPTED: only validate_receipt.py says whether a run is accepted")
    unknown = sorted(set(issues) - seen)
    if unknown:
        raise Refused(f"the prose file names Issues this run did not see: {', '.join(unknown)}")
    return {"outcome": outcome, "issues": issues}


def split_issues(issues: list[dict], terminal: str,
                 open_issues: set | None = None) -> tuple[list[dict], list[dict], list[dict]]:
    """Sorts the run's Issues into needs-decision, fixed and left.

    With no decisions file (``open_issues`` is None) the run's own states
    decide: an Issue in state Needs decision needs a person, and so does an
    Open critical Issue when the run ended Approval required, since that
    Finding is the question the run stopped on; showing it only under "left"
    would bury it. Everything else not Fixed is left.

    With a decisions file the engineer's decisions decide: an Issue needs a
    decision exactly when one of its Findings is open by ``dispose.py``'s
    rule, whatever state the run gave it. So a signed run lists nothing
    under "Needs your decision" and an Issue whose requested fix has no
    re-check that found it fixed stays there. The section follows the
    outcome's "Findings still open", which counts the undecided Findings
    and the requested fixes not yet confirmed.
    """
    decide, fixed, left = [], [], []
    for issue in issues:
        if open_issues is not None:
            needs = issue["id"] in open_issues
        else:
            needs = issue["state"] == "Needs decision" or (
                terminal == "Approval required" and issue["state"] == "Open" and issue["level"] == "critical")
        if needs:
            decide.append(issue)
        elif issue["state"] == "Fixed":
            fixed.append(issue)
        else:
            left.append(issue)
    return decide, fixed, left


def load_decisions(run_dir: Path, findings: list[dict]) -> dict | None:
    """Reads the engineer's decisions for the run, or returns None when the run folder has no decisions file.

    The result holds ``view``, what ``dispose.py list --format json`` prints;
    ``lines``, the rendered decision lines of each Issue by Issue id;
    ``open_issues``, the ids of the Issues with an open Finding; and
    ``loose``, the lines of the Findings that need a decision and belong to
    no Issue. The page shows Issues and a decision is on a Finding, so each
    Issue gets the lines of the Findings it stands for in this run, and a
    Finding marked a duplicate is shown under the Issue of its target, where
    the Issue Log counts it. Two kinds of Finding have no Issue: a check,
    which the Issue Log never holds and which needs a decision when the
    gates failed, and a finding a repair round added. Raises :class:`Refused` when ``dispose.py`` refuses
    the files: a page with the decisions left out would understate them.
    """
    if not (run_dir / "decisions.json").exists():
        return None
    try:
        receipt, digest = dispose.load_receipt(run_dir)
        doc, _ = dispose.load_decisions(run_dir, receipt, digest)
        view = dispose.build_list(receipt, doc, run_dir, dispose.repo_root(run_dir))
    except dispose.Refused as err:
        raise Refused(f"cannot read the decisions: {err}") from err
    shown = {f["id"]: f for group in view["groups"] for f in group["findings"]}
    by_id = {f["id"]: f for f in findings}
    lines: dict[str, list[str]] = {}
    open_issues, loose = set(), []
    for f in findings:
        entry = shown.get(f["id"])
        if entry is None or "open" not in entry:
            continue  # auto-resolved: it needs no decision
        if issue_log.is_check(f):
            loose.append(loose_line(entry))
            continue
        home = issue_log.duplicate_target(f, by_id) if f.get("disposition") == "duplicate" else f
        issue = issue_log.finding_issue_id(home)
        lines.setdefault(issue, []).append(decision_line(entry))
        if entry["open"]:
            open_issues.add(issue)
    loose += [loose_line(entry) for entry in shown.values() if "added" in entry]
    return {"view": view, "lines": lines, "open_issues": open_issues, "loose": loose}


def loose_line(shown: dict) -> str:
    """Renders a Finding that belongs to no Issue: its decision line, then its file, rule or round, severity and summary."""
    origin = f'added in round {esc(shown["added"]["round"])}' if "added" in shown else f'check <code>{esc(shown["rule"])}</code>'
    where = [f'<code>{esc(shown["file"])}</code>'] if shown.get("file") else []
    where += [origin, esc(shown.get("severity")), esc(shown.get("summary"))]
    return f'{decision_line(shown)}<p class="where">{" · ".join(where)}</p>'


def decision_line(shown: dict) -> str:
    """Renders what stands for one Finding that needs a decision: the decision with who made it and why, then its re-check."""
    fid = f'<code>{esc(shown["id"])}</code>'
    decision = shown.get("decision")
    if not decision:
        return f'<p class="decision" data-finding="{esc(shown["id"])}">{fid}: no decision yet</p>'
    text = f'{fid}: <b>{esc(decision["decision"])}</b> by {esc(decision["by"])}: {esc(decision["reason"])}'
    recheck = shown.get("recheck")
    if recheck:
        text += f' Re-check: <b>{esc(recheck["result"])}</b> by {esc(recheck["by"])}: {esc(recheck["evidence"])}'
    return f'<p class="decision" data-finding="{esc(shown["id"])}">{text}</p>'


def judged_lines(findings: list[dict]) -> dict[str, list[str]]:
    """Renders, by Issue id, what a step-script run's judges decided of each Finding and why.

    An Issue holds the reviewer's summary and not the judge's reason, and
    under "Needs your decision" the reason is the question the engineer is
    asked. For a fault the run fixed it is the last history cause, which
    names the fix commit and the proof. A duplicate has no line of its own:
    it is listed with the Finding it repeats.
    """
    lines: dict[str, list[str]] = {}
    for finding in findings:
        judged = finding.get("judged")
        if not isinstance(judged, dict) or finding.get("disposition") == "duplicate":
            continue
        fixed = finding.get("state") == "Verified"
        reason = finding["history"][-1]["cause"] if fixed else finding.get("disposition_reason") or judged.get("reason")
        repeats = [f["id"] for f in findings if f.get("duplicate_of") == finding["id"]]
        also = f' (also reported as {", ".join(esc(i) for i in repeats)})' if repeats else ""
        lines.setdefault(issue_log.finding_issue_id(finding), []).append(
            f'<p class="decision" data-judged="{esc(finding["id"])}"><code>{esc(finding["id"])}</code>{also}: judged '
            f'<b>{esc("fixed" if fixed else judged.get("outcome"))}</b>: {esc(reason)}</p>')
    return lines


def facts(receipt: dict, decisions: dict | None) -> str:
    """Renders the three facts and the state of the decisions as rows of the outcome's list.

    "Pending Decisions" counts the Findings with no decision, and
    "Findings still open" adds those whose requested fix no re-check has
    confirmed; a round can be signed only when the second is 0.
    With a decisions file the gates and the candidate are the current
    round's, as ``dispose.py list`` gives them, since that is the round the
    engineer signs; without one they are the receipt's. A value the receipt
    does not hold is shown as "not recorded" and never guessed.
    """
    source = decisions["view"]["facts"] if decisions else receipt
    gates = source.get("gates")
    candidate = source.get("candidate")
    on = f' on candidate <code>{esc(candidate[:12])}</code>' if isinstance(candidate, str) and candidate else ""
    rows = [("gates", "Gates", f"{esc(gates)}{on}" if gates else "not recorded")]
    failures = source.get("gate_failures") or []
    if failures:
        rows.append(("gate-failures", "Checks that fell short",
                     "<ul>" + "".join(f"<li>{esc(dispose.failure_line(f))}</li>" for f in failures) + "</ul>"))
    parked = receipt.get("incomplete_tasks")
    rows.append(("incomplete-tasks", "Incomplete Tasks",
                 "not recorded" if parked is None else esc(", ".join(str(p) for p in parked) or "none")))
    if not decisions:
        pending_decisions = receipt.get("pending_decisions")
        rows.append(("to-decide", "Pending Decisions", "not recorded" if pending_decisions is None else esc(pending_decisions)))
        rows.append(("decisions", "Decisions", "No decision has been recorded."))
    else:
        view, counts = decisions["view"], decisions["view"]["counts"]
        rows.append(("to-decide", "Pending Decisions", esc(counts["to_decide"])))
        rows.append(("open", "Findings still open", esc(counts["open"])))
        rows.append(("decisions", "Decisions",
                     f'{counts["waived"]} waived, {counts["fix_requested"]} fix requested, '
                     f'{counts["dismissed"]} dismissed'))
        signature = view["rounds"][-1].get("signature")
        rows.append(("signed", "Signature",
                     f'round {esc(view["round"])} signed by {esc(signature.get("by"))} at {esc(signature.get("at"))}'
                     if isinstance(signature, dict) and signature.get("by")
                     else f'round {esc(view["round"])} is not signed'))
    return "".join(f'<dt>{esc(label)}</dt><dd data-fact="{key}">{value}</dd>' for key, label, value in rows)


def numbers(run_dir: Path, receipt: dict | None = None) -> dict:
    """Counts what a step-script run did with its judged faults, from the files the run folder keeps.

    ``fixes_proved`` and ``fixes_undone`` are read from ``fixes.json``, which
    the run writes after its last checks. Both are None when the folder has
    no such file (an older run, or one the Workflow script drove): the
    receipt cannot tell a fix that was undone from a fault nobody tried to
    fix, so the count is not guessed from it.

    ``auto_resolved_without_engineer`` is the receipt's Findings that carry a
    judge's mark and need no decision. It is what the run auto-resolved, so a
    judge the engineer later overruled is still counted; the decisions show
    the overrule.

    ``run.py`` puts the same object in its ``finished`` record, so the page
    and the record cannot differ.
    """
    if receipt is None:
        receipt = json.loads((run_dir / "receipt.json").read_text(encoding="utf-8"))
    try:
        fixes = json.loads((run_dir / "fixes.json").read_text(encoding="utf-8"))["fixes"]
    except FileNotFoundError:
        fixes = None
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as err:
        raise Refused(f"cannot read {run_dir / 'fixes.json'}: {err}") from err
    count = lambda state: None if fixes is None else sum(fix.get("state") == state for fix in fixes)  # noqa: E731
    return {"fixes_proved": count("proved"), "fixes_undone": count("undone"),
            "auto_resolved_without_engineer": sum(isinstance(f.get("judged"), dict) and auto_resolved(f, receipt.get("gates"))
                                            for f in receipt.get("findings", []))}


NUMBER_LABELS = (("fixes_proved", "Fixes proved"), ("fixes_undone", "Fixes undone"),
                 ("auto_resolved_without_engineer", "Judged findings auto-resolved without you"))
"""The rows of the outcome that show :func:`numbers`, as (key, label)."""

NOT_SUPPORTED = ("The Adversarial review did not run. This repository sets <code>adversarial_review: on</code>, "
                 "and the step script cannot run that review, so no other vendor's tool read this change.")
"""What the page says first when the Adversarial review Stage was skipped with the reason ``not supported``."""


def render_issue(issue: dict, prose: dict, lines: dict) -> str:
    """Renders one Issue: what goes wrong first, then where it is, then the decisions on its Findings.

    The prose entry replaces the fallback, which is the consequence and then
    the summary. The Level, state, path, rule, target, id and fix commit come
    next, for whoever fixes it. ``lines`` holds the decision lines by Issue id.
    """
    text = prose["issues"].get(issue["id"])
    if text is not None:
        body = f'<p class="text">{esc(text)}</p>'
    else:
        parts = [p for p in (issue.get("consequence"), issue.get("summary")) if p]
        body = "".join(f'<p class="text">{esc(p)}</p>' for p in dict.fromkeys(parts))
    fp = issue["fingerprint"]
    where = [esc(issue["level"].capitalize()), esc(issue["state"]), f"<code>{esc(fp['file'])}</code>",
             f"rule <code>{esc(fp['rule'])}</code>", f"target <code>{esc(fp['target'])}</code>",
             f"<code>{esc(issue['id'])}</code>"]
    if issue.get("fixed_by"):
        where.append(f"fixed by <code>{esc(issue['fixed_by'])}</code>")
    return (f'<li class="issue">{body}<p class="where">{" · ".join(where)}</p>'
            f'{"".join(lines.get(issue["id"], []))}</li>')


def issue_list(issues: list[dict], prose: dict, lines: dict) -> str:
    """Renders a list of Issues, highest Level first, or a note that there are none."""
    if not issues:
        return '<p class="none">None.</p>'
    ordered = sorted(issues, key=lambda i: (LEVELS.index(i["level"]), STATES.index(i["state"]), i["id"]))
    return "<ul>" + "".join(render_issue(i, prose, lines) for i in ordered) + "</ul>"


def render(receipt: dict, issues: list[dict], prose: dict, decisions: dict | None, run_numbers: dict, trace="") -> str:
    """Builds the page's HTML from the receipt, the run's Issues, the prose and the decisions, when there are any.

    ``run_numbers`` is what :func:`numbers` returned for the run folder.
    """
    terminal = receipt.get("terminal_state", "running")
    tasks = receipt.get("tasks", [])
    decide, fixed, left = split_issues(issues, terminal, decisions["open_issues"] if decisions else None)
    lines = judged_lines(receipt.get("findings", []))
    for issue_id, decided in (decisions["lines"] if decisions else {}).items():
        lines[issue_id] = lines.get(issue_id, []) + decided
    loose = decisions["loose"] if decisions else []
    outcome = prose["outcome"] or f"The run ended {terminal}."
    parked_count = sum(t.get("status") == "parked" for t in tasks)
    counts = [("tasks", "Tasks in the plan's run", len(tasks)),
              ("tasks-done", "Tasks done", sum(t.get("status") == "done" for t in tasks)),
              # Shown only above zero, so the page of a run that parked nothing is what it always was.
              *([("tasks-parked", "Tasks parked", parked_count)] if parked_count else []),
              ("findings", "Findings in the receipt", len(receipt.get("findings", []))),
              ("issues", "Issues this run saw", len(issues)),
              ("needs-decision", "Need a decision", len(decide)),
              ("fixed", "Fixed", len(fixed)),
              ("left", "Left", len(left))]
    body = {
        "outcome": (f"<p>{esc(outcome)}</p><dl><dt>Terminal state</dt><dd>{esc(terminal)}</dd>"
                    + facts(receipt, decisions)
                    + "".join(f'<dt>{esc(label)}</dt><dd data-count="{key}">{n}</dd>' for key, label, n in counts)
                    + "".join(f'<dt>{esc(label)}</dt><dd data-number="{key}">'
                              f'{"not recorded" if run_numbers[key] is None else run_numbers[key]}</dd>'
                              for key, label in NUMBER_LABELS)
                    + "</dl>"
                    + (f'<h3 id="no-issue">Findings that belong to no Issue</h3><ul>'
                       + "".join(f'<li class="issue">{line}</li>' for line in loose) + "</ul>" if loose else "")),
        "needs-decision": issue_list(decide, prose, lines),
        "built": built_table(tasks),
        "fixed": issue_list(fixed, prose, lines),
        "left": left_groups(left, prose, lines),
    }
    tasks = dispose.not_built(receipt)
    shown = SECTIONS
    if tasks:
        # First on the page: the engineer has a question to answer before the findings are worth reading.
        body[PARKED_SECTION[0]] = "<ul>" + "".join(
            f'<li data-task="{esc(entry["task"])}"><strong>Task {esc(entry["task"])}</strong> '
            f"{esc(dispose.not_built_line(entry))}</li>" for entry in tasks) + "</ul>"
        shown = (PARKED_SECTION, *SECTIONS)
    sections = "".join(f'<section id="{sid}"><h2>{esc(title)}</h2>{body[sid]}</section>' for sid, title in shown)
    run_id = esc(receipt.get("run_id", ""))
    unsupported = any(isinstance(stage, dict) and stage.get("name") == "Adversarial review"
                      and stage.get("skip_reason") == "not supported" for stage in receipt.get("stages", []))
    notice = f'<p class="notice" data-notice="adversarial-review">{NOT_SUPPORTED}</p>' if unsupported else ""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>Run Report</title><style>{STYLE}</style></head>"
            f"<body><main><h1>Run Report</h1><p class=\"where\"><code>{run_id}</code></p>{notice}{sections}{trace}</main></body></html>\n")


def left_groups(left: list[dict], prose: dict, lines: dict) -> str:
    """Renders "What was left": one group per Level, then the unlisted test cases under their own heading.

    Issues of :data:`GAP_RULE` are listed only under their own heading and
    not again in their Level's group, so each Issue left appears once and
    the "Left" count still matches what the section lists. The heading is
    left out when the run saw no such Issue. Serves FR-66.

    Deferred and Dismissed Issues come last, each under its own heading and
    in no other group (:data:`SET_ASIDE`).
    """
    aside = {state for state, _ in SET_ASIDE}
    gaps = [i for i in left if i["fingerprint"]["rule"] == GAP_RULE and i["state"] not in aside]
    rest = [i for i in left if i["fingerprint"]["rule"] != GAP_RULE and i["state"] not in aside]
    out = "".join(f'<h3 id="left-{level}">{level.capitalize()}</h3>'
                  + issue_list([i for i in rest if i["level"] == level], prose, lines) for level in LEVELS)
    if gaps:
        out += f'<h3 id="left-{GAP_RULE}">{esc(GAP_HEADING)}</h3>' + issue_list(gaps, prose, lines)
    for state, heading in SET_ASIDE:
        listed = [i for i in left if i["state"] == state]
        if listed:
            out += f'<h3 id="left-{state.lower()}">{esc(heading)} ({len(listed)})</h3>' + issue_list(listed, prose, lines)
    return out


def built_table(tasks: list[dict]) -> str:
    """Renders the receipt's task results: id, status, attempts and commit."""
    if not tasks:
        return '<p class="none">No task ran.</p>'
    rows = "".join(f"<tr><td>{esc(t.get('id', ''))}</td><td>{esc(t.get('status', ''))}</td>"
                   f"<td>{esc(t.get('attempts', ''))}</td><td><code>{esc(t.get('commit', ''))}</code></td></tr>"
                   for t in tasks)
    return f"<table><tr><th>Task</th><th>Status</th><th>Attempts</th><th>Commit</th></tr>{rows}</table>"


def traceability(run_dir):
    """Keep older reports byte-stable. Render the procedure offline without a JavaScript runtime."""
    import context_graph
    import pipeline_graph

    graph = context_graph.read(run_dir / "context_graph.jsonld")
    if graph is None:
        return ""
    report = context_graph.read(run_dir / "shacl_report.json", {})
    decisions = run_dir / "decisions.json"
    receipt = next(n for n in graph["@graph"] if n["@type"] == "RunReceipt")
    if (receipt.get("decisionsHash") != (context_graph.digest(decisions.read_bytes()) if decisions.exists() else None)
            or receipt.get("receiptHash") != context_graph.digest((run_dir / "receipt.json").read_bytes())):
        graph, report = context_graph.refresh(run_dir)
    nodes = {node["@id"]: node for node in graph["@graph"]}

    def targets(node, relation):
        return [nodes[ref["@id"]] for ref in node.get(relation, [])]

    rows = []
    for task in nodes.values():
        if task["@type"] != "Task":
            continue
        findings = targets(task, "finding")
        choices = targets(task, "decisionRecord") + [d for f in findings for d in targets(f, "decision")]
        cells = [task["key"], ", ".join(c["sha"][:12] for c in targets(task, "commit")),
                 ", ".join(f["key"] for f in findings),
                 ", ".join(dict.fromkeys(d.get("summary") or d["key"] for d in choices))]
        rows.append("<tr>" + "".join(f"<td>{esc(cell or '—')}</td>" for cell in cells) + "</tr>")
    status = report.get("error") or ("Passed" if report.get("conforms") else "Failed" if report else "Not checked")
    if report.get("graphHash") != context_graph.digest((run_dir / "context_graph.jsonld").read_bytes()):
        status = "No matching validation report"
    procedure = pipeline_graph.load()
    return ('<section id="traceability"><h2>Traceability &amp; Verification Graph</h2>'
            f'<p>SHACL · {esc(status)} · {len(report.get("violations", []))} violations · '
            f'{len(report.get("warnings", []))} warnings</p>'
            '<table><thead><tr><th>Task</th><th>Commit</th><th>Finding</th><th>Decision</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>'
            f'<details><summary>Procedure by phase</summary>{pipeline_graph.diagram(procedure)}</details>'
            '<details><summary>Mermaid diagram source</summary><pre class="mermaid" style="overflow:auto">'
            f'{esc(pipeline_graph.mermaid(procedure))}</pre></details></section>')


def write_report(run_dir: Path, issues_dir: Path, prose_path: Path | None) -> Path:
    """Reads the receipt, the run's Issues, the prose and any decisions, and writes ``report.html`` into ``run_dir``.

    It may be run again on the same folder with the same prose file: after
    each decision the page is rewritten, so it shows the decisions as they
    stand.

    The run's Issues are those whose sightings include the run id, which is
    what ``issue_log.py sync`` writes for every Issue a run reports, so the
    report shows the same Issues the log commit recorded.

    Raises :class:`Refused` when the log lacks an Issue that a levelled
    Finding of the receipt maps to, or lacks this run's sighting of it. The
    log was then not synced from this receipt, and a report written from it
    would say "None" under "Needs your decision" while the receipt holds
    unresolved Findings. Refusing is chosen over a notice on the page so
    that no report exists that understates the run.
    """
    try:
        receipt = read_receipt(json.loads((run_dir / "receipt.json").read_text()))
    except (OSError, ValueError) as err:
        raise Refused(f"cannot read {run_dir / 'receipt.json'}: {err}") from err
    run_id = receipt.get("run_id")
    try:
        issues = [i for i in load_issues(issues_dir).values() if run_id in i.get("sightings", [])]
    except issue_log.Refused as err:
        raise Refused(f"cannot read the Issue Log: {err}") from err
    try:
        groups, duplicate_only = run_sightings(receipt.get("findings", []))
    except issue_log.Refused as err:
        raise Refused(f"cannot read the receipt's Findings: {err}") from err
    missing = sorted((set(groups) | duplicate_only) - {i["id"] for i in issues})
    if missing:
        raise Refused(f"the Issue Log at {issues_dir} does not hold this run's Issues ({', '.join(missing)}); "
                      f"run issue_log.py sync --run-dir {run_dir} --issues-dir {issues_dir} first")
    prose = load_prose(prose_path, {i["id"] for i in issues})
    decisions = load_decisions(run_dir, receipt.get("findings", []))
    out = run_dir / "report.html"
    out.write_text(render(receipt, issues, prose, decisions, numbers(run_dir, receipt), traceability(run_dir)))
    return out


def main(argv: list[str] | None = None) -> int:
    """Parses the command line, writes the report and prints its path; exits 1 on refused input."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run-dir", required=True, type=Path)
    parser.add_argument("--issues-dir", required=True, type=Path)
    parser.add_argument("--prose", type=Path)
    args = parser.parse_args(argv)
    try:
        print(write_report(args.run_dir, args.issues_dir, args.prose))
    except Refused as err:
        print(f"run_report: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
