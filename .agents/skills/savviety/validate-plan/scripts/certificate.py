#!/usr/bin/env python3
"""Write `certificate.md` beside a signed run's receipt: what produced the code and who approved it.

    certificate.py --run-dir <run folder>

The receipt records the launch settings and plan checksum. The signed
commit supplies the specification, ledger and lockfiles. A missing input
or install revision is marked unavailable.

The file goes in the run folder because a commit that changes anything
outside it voids the signature. Exit 2 means there is nothing to certify: the
receipt is not frozen or the run is not signed. It starts nothing but git.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import dispose
from validate_plan import frontmatter, mapping
from validate_receipt import check_reports, validate
from workflow_schema import SEVERITIES, receipt_view

LOCKFILES = ["pnpm-lock.yaml", "package-lock.json", "yarn.lock", "uv.lock", "poetry.lock",
             "Cargo.lock", "go.sum", "packages.lock.json"]
MISSING = "not recorded"
UNAVAILABLE = "unavailable"


def blob(root, commit, path):
    """Read original bytes, including the file's line endings, from the signed tree."""
    result = subprocess.run(["git", "cat-file", "blob", f"{commit}:{path}"], cwd=root, capture_output=True)
    return result.stdout if not result.returncode else None


def table(rows):
    return "\n".join(["| | |", "|---|---|"] + [f"| {name} | {value} |" for name, value in rows])


def build(root, run_dir):
    try:
        with dispose.locked(run_dir):
            receipt = json.loads((run_dir / "receipt.json").read_bytes())
            if not isinstance(receipt, dict) or not receipt.get("frozen_at"):
                raise ValueError(f"no frozen receipt in {run_dir}")
            errors = validate(receipt) or check_reports(receipt, run_dir)
            if not errors:
                decisions, errors = dispose.checked_decisions(run_dir, receipt, use_git=True)
            if errors:
                raise ValueError("run not accepted: " + "; ".join(errors))
    except dispose.Refused as error:
        raise ValueError(str(error)) from error
    receipt = receipt_view(receipt)
    rounds = decisions["rounds"]
    signature = rounds[-1]["signature"]
    candidate = signature["candidate"]

    code = [("Run", f"`{receipt['run_id']}`"),
            ("Branch", f"`{(receipt.get('launch') or {}).get('branch', MISSING)}`"),
            ("Signed code (candidate)", f"`{signature.get('candidate', MISSING)}`"),
            ("Built on top of", f"`{receipt.get('base_sha', MISSING)}`")]

    plan = receipt.get("plan") or ""
    inputs = [("Plan", f"`{plan}`, checksum `{receipt.get('plan_sha', MISSING)}`")]
    index = blob(root, candidate, f"{plan}/plan.md")
    header = frontmatter(index.decode("utf-8-sig").splitlines(), []) if index else None
    source = mapping(header[0], "plan", []).get("source_prd") if header else None
    files = subprocess.run(["git", "ls-tree", "-rz", "--name-only", candidate], cwd=root, capture_output=True)
    names = set(files.stdout.decode(errors="surrogateescape").split("\0")) if not files.returncode else set()

    def hash_input(name):
        raw = blob(root, candidate, name)
        value = f"sha256 `{hashlib.sha256(raw).hexdigest()}`" if raw is not None else UNAVAILABLE
        inputs.append((f"`{name}`", value))

    if source and source in names:
        for name in sorted(names):
            if name.endswith(".md") and Path(name).parent == Path(source).parent:
                hash_input(name)
    else:
        inputs.append(("Requirements", UNAVAILABLE))
    stamp = receipt.get("skills_source")
    if isinstance(stamp, dict) and stamp.get("commit") and isinstance(stamp.get("dirty"), bool):
        state = "modified after install" if stamp["dirty"] else "installed unmodified"
        inputs.append(("Pipeline skills", f"commit `{stamp['commit']}`, {state}"))
    else:
        inputs.append(("Pipeline skills", UNAVAILABLE))
    locks = [name for name in LOCKFILES if name in names]
    for name in locks:
        hash_input(name)
    if not locks:
        inputs.append(("Dependency lockfile", UNAVAILABLE))

    stages = receipt.get("stages") or []
    results = {}
    for stage in stages:
        results[stage.get("result")] = results.get(stage.get("result"), 0) + 1
    run = [("Result", receipt.get("terminal_state", MISSING)),
           ("Stages", ", ".join(f"{count} {name}" for name, count in sorted(results.items())) or MISSING),
           ("Gates", rounds[-1].get("gates", receipt["gates"])),
           ("Frozen", receipt["frozen_at"]),
           ("Evidence digest", f"`{rounds[-1].get('evidence_digest', MISSING)}`")]
    ledger = blob(root, candidate, f"{plan}/ledger.jsonl")
    if ledger is not None:
        built = {}
        for line in ledger.splitlines():
            entry = json.loads(line)
            if entry.get("kind") in ("task", "story"):
                built.setdefault(entry.get("run"), []).append(entry.get("task", entry.get("story")))
        for name, tasks in built.items():
            run.append((f"Tasks built by `{name}`", ", ".join(str(s) for s in sorted(tasks))))

    findings = receipt.get("findings") or []
    severities = {}
    for finding in findings:
        severities[finding.get("severity")] = severities.get(finding.get("severity"), 0) + 1
    choices = {}
    for entry in (d for r in rounds for d in r.get("decisions") or []):
        choices[entry.get("decision")] = choices.get(entry.get("decision"), 0) + len(entry.get("ids") or [])
    approval = [("Signed by", signature.get("by", MISSING)),
                ("Signed at", signature.get("at", MISSING)),
                ("Target", f"`{signature.get('target', MISSING)}` at `{signature.get('target_revision', MISSING)}`"),
                ("Findings", f"{len(findings)}" + (": " + ", ".join(
                    f"{severities[name]} {name}" for name in SEVERITIES if name in severities) if findings else "")),
                ("Decisions", ", ".join(f"{count} {name}" for name, count in sorted(choices.items())) or "none"),
                ("Incomplete Tasks", ", ".join(str(s) for s in signature.get("incomplete_tasks") or []) or "none")]

    asked = (receipt.get("settings") or {}).get("models") or {}
    pairs = lambda names: ", ".join(f"{name} on `{model}`" for name, model in sorted(names.items()))  # noqa: E731
    used = sorted({task["model"] for task in receipt.get("tasks") or [] if task.get("model")})
    models = [("Session", f"`{asked['session']}`" if asked.get("session") else MISSING),
              ("Tasks, by lane", pairs(asked["task"]) if asked.get("task") else MISSING),
              ("Tasks this run built ran on", ", ".join(f"`{name}`" for name in used) or "none built"),
              ("Reviews and fixes", pairs(asked["review"]) if asked.get("review") else MISSING)]

    return f"""# Certificate: {receipt.get('plan_slug', plan)}

This page states what produced one version of the code, who approved it and
what the run checked. `certificate.py` wrote it from the signed commit and the run records in
`receipt.json` and `decisions.json`.

## The code

{table(code)}

## What it was built from

{table(inputs)}

## The run

{table(run)}

## The models

{table(models)}

A name such as `opus` is the alias the run asked for. The receipt does not
record which model version the alias meant on the day.

## Approval

{table(approval)}

## What this does not certify

- That the same inputs give the same code again. The models are not
  deterministic.
- That the code has no faults. It states which checks ran and what they found.
- Anything about a deployment, or about checks made outside the run.
"""


def main(argv=None):
    parser = argparse.ArgumentParser(description="Write certificate.md beside a signed run's receipt.")
    parser.add_argument("--run-dir", required=True)
    args = parser.parse_args(argv)
    run_dir = Path(args.run_dir).resolve()
    try:
        done = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=run_dir, capture_output=True, text=True)
        if done.returncode:
            raise ValueError(f"{run_dir} is not inside a git repository")
        text = build(Path(done.stdout.strip()), run_dir)
    except (ValueError, OSError) as error:
        print(f"certificate: {error}", file=sys.stderr)
        return 2
    (run_dir / "certificate.md").write_text(text)
    print(run_dir / "certificate.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
