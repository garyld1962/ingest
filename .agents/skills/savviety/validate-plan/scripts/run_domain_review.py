#!/usr/bin/env python3
"""The Domain review of a plan run, as two commands a session drives: write one prompt per Domain, then read the reports.

Usage:
  run_domain_review.py prepare --plan <plan-folder> --range <commit>..<commit> --out <dir>
  run_domain_review.py collect --out <dir>

Run from the repository root. Each command prints one JSON object and exits 0
unless its arguments are wrong, as run.py and run_review.py do.

`prepare` selects the Domains of the `full` profile that apply to the range
(`select`), writes one prompt file per Domain and prints, for each reviewer,
its name, domain, model, prompt_file and result_file. Each Domain,
including concept/architecture, has its own Reviewer.

`collect` reads each result file, checks it as run_review.py checks a Review
Report and prints the findings with the Domain of the reviewer that wrote
each, counts by severity and by Domain, every reviewer whose file is
missing or invalid, and a warning for each finding reported under a source or
rule that is not its reviewer's. It writes the same object to `<dir>/findings.json`.
A finding's quote is checked against the commit that was reviewed, as
run_review.py checks it.

What this does not do yet. It is a first round only: there is no re-check
round, no Fixer and no Triage Judge, and findings are not merged, so two
Domains that report one fault give two findings. It records nothing in a
receipt.
"""
import argparse
import json
from pathlib import Path
import re
import shlex
import sys

import yaml

import change_kind
import doc_standard
import ledger
import review_rules
import run_review
from validate_plan import parse_plan

PROFILE = "full"
"""The profile used for Domain review."""

ARCHITECTURE = "concept/architecture"
"""The Domain the Workflow gives a reviewer of its own, with wording of its own."""

TESTS = "concept/tests"
"""The Domain whose reviewer is given the plan's Test Cases."""

MAINTAINABILITY = "concept/maintainability"
"""The Domain that judges each code file against a Documentation Standard."""

DEFAULT_KINDS = ("code", "other")
"""The Change Kinds a Domain reviews when it names none: everything that is not skill prose."""

OVERLAY_KINDS = ("dialect", "platform")
"""The folders of the overlays, which add smells to a selected Domain and never select one."""

EXTENDS = {"concept/async": "concept/concurrency", "concept/style": "concept/correctness"}
"""An overlay's `extends` value that names no Domain file, and the Domain it stands for (domain-review SKILL.md, 3a)."""

IMPORT_LINE = re.compile(r"^\s*(?:import|from|using|use|#include)\b|^\s*\}\s*from\b|\brequire\s*\(|\bimport\s*\(")
"""A line that brings in a module, in the languages the overlays name; `} from` ends an import wrapped over lines."""

MANIFEST = "domain-review.json"
"""The file `prepare` leaves in the out folder so that `collect` knows which result files to expect."""


def changed_files(root, commit_range, instructions, excluded):
    """The Change Kind of each file the range changed, in git's order, or None when git cannot read the range.

    A file under one of the `excluded` folders is left out: the reviewers are
    told not to review the plan, the decision records or the run's receipts,
    so none of them may select a Domain either.
    """
    diff = run_review.git(root, "diff", "--name-only", commit_range)
    if diff.returncode != 0:
        return None
    globs = [g for g in change_kind.read_globs(instructions) or [] if g.lstrip("!")]
    patterns = [change_kind.glob_to_regex(g) for g in globs if not g.startswith("!")]
    not_prose = [change_kind.glob_to_regex(g[1:]) for g in globs if g.startswith("!")]
    return {path: change_kind.classify(path, patterns, not_prose) for path in diff.stdout.splitlines()
            if path and not any(path.startswith(f"{folder}/") for folder in excluded)}


def matches(globs, paths):
    """The first of the paths that one of the globs matches, or None."""
    patterns = [change_kind.glob_to_regex(glob) for glob in globs or []]
    return next((path for path in paths if any(pattern.match(path) for pattern in patterns)), None)


def imports(root, path, names):
    """The first of the names that the file imports, or None; a file that cannot be read imports nothing.

    A name counts only on a line that brings in a module and only as a whole
    name, so the overlay for the `pg` package is not selected by a variable
    called `pg` or by a module called `pgvector`.
    """
    try:
        lines = [line for line in (root / path).read_text(encoding="utf-8").splitlines() if IMPORT_LINE.search(line)]
    except (OSError, UnicodeError):
        return None
    for name in names or []:
        whole = re.compile(rf"(?<![\w@/.-]){re.escape(name)}(?![\w-])")
        if any(whole.search(line) for line in lines):
            return name
    return None


def importing(root, files, names):
    """Why the first of the files that imports one of the names counts, as `<file> imports <name>`, or None."""
    return next((f"{file} imports {name}" for file in files for name in [imports(root, file, names)] if name), None)


def overlays_of(domains, root, selected):
    """The overlays to attach to each selected Domain, by Domain id, each with why it was attached.

    An overlay is attached when one of its parent's files under review matches
    its `triggers.paths` or imports one of its `triggers.imports`. It cannot
    select its parent (domain-review SKILL.md, 3a).
    """
    attached = {}
    for _, meta in review_rules.domain_files([domains / kind for kind in OVERLAY_KINDS]):
        parent = EXTENDS.get(meta.get("extends"), meta.get("extends"))
        triggers = meta.get("triggers") or {}
        files = selected.get(parent, {}).get("files", [])
        path = matches(triggers.get("paths"), files)
        why = f"{path} matches its paths" if path else importing(root, files, triggers.get("imports"))
        if why:
            attached.setdefault(parent, []).append({"id": meta["id"], "why": why})
    return attached


def select(domains, root, kinds, forced):
    """The Domains of the profile that apply to the changed files, and those left out with the reason.

    It follows steps 3 and 3a of the domain-review skill, which the Workflow's
    reviewer runs. An `always` Domain is selected. A `conditional` Domain is
    selected when a changed file matches its `triggers.paths` or imports one
    of its `triggers.imports`, as an overlay is attached, or its
    `triggers.profiles` lists the profile. Nothing here is left for a model
    to judge: a trigger written as prose is not read, because a session
    asked to judge one decided differently from run to run. A person who
    knows better names the Domain with `--domain`. A selected Domain
    reviews the files of its `triggers.change_kinds`, or code and other files
    when it names none, and is left out when no such file changed.

    concept/architecture reviews the changed code files when there are any,
    as its reviewer does in the Workflow, whose rules are about code.

    @param kinds - the Change Kind of each changed file
    @param forced - the ids of conditional Domains named with `--domain`
    @returns the selected Domains by id, each with `files`, `why` and
      `overlays`, and the list of Domains left out
    """
    profile = yaml.safe_load((domains / "profiles" / f"{PROFILE}.yaml").read_text(encoding="utf-8"))
    metas = {meta["id"]: meta for _, meta in review_rules.domain_files([domains / "concept"])}
    listed = [entry["id"] for entry in profile["domains"]]
    unknown = [domain for domain in forced if domain not in listed]
    if unknown:
        raise ValueError(f"--domain {unknown[0]} is not a Domain of the {PROFILE} profile ({', '.join(listed)})")
    selected, skipped = {}, []
    for entry in profile["domains"]:
        domain = entry["id"]
        if domain not in metas:
            raise ValueError(f"the {PROFILE} profile lists {domain}, which has no Domain file under {domains}")
        triggers = metas[domain].get("triggers") or {}
        matched = matches(triggers.get("paths"), kinds)
        if entry.get("mode") == "always":
            why = "always"
        elif domain in forced:
            why = "conditional: named with --domain"
        elif matched:
            why = f"conditional: {matched} matches its paths"
        elif PROFILE in (triggers.get("profiles") or []):
            why = f"conditional: its profiles list {PROFILE}"
        else:
            imported = importing(root, kinds, triggers.get("imports"))
            if not imported:
                skipped.append({"domain": domain,
                                "why": "conditional: no changed file matches its paths or imports what it names"})
                continue
            why = f"conditional: {imported}"
        wanted = triggers.get("change_kinds") or DEFAULT_KINDS
        files = [path for path, kind in kinds.items() if kind in wanted]
        code = [path for path in files if kinds[path] == "code"]
        if domain == ARCHITECTURE and code:
            files = code
        if files:
            selected[domain] = {"files": files, "why": why, "overlays": []}
        else:
            skipped.append({"domain": domain, "why": f"no changed file of kind {' or '.join(wanted)}"})
    for domain, overlays in overlays_of(domains, root, selected).items():
        selected[domain]["overlays"] = overlays
    return selected, skipped


def standards_text(domains, files, kinds):
    """The Documentation Standard of each code file, for the maintainability reviewer; empty when it has no code file."""
    by_standard = {}
    for path in files:
        if kinds[path] == "code":
            by_standard.setdefault(doc_standard.standard_for(doc_standard.normalise(path)), []).append(path)
    if not by_standard:
        return ""
    return ("Documentation Standards (standard file: the code files it governs). Read each standard in full and "
            "judge each file against its own standard only:\n" +
            "\n".join(f"- {domains}/standards/{standard}.md: {', '.join(paths)}"
                      for standard, paths in by_standard.items()))


def prompt(domain, choice, commit_range, intent, domains, kinds, rules_review, context):
    """The prompt of one Domain's reviewer.

    The architecture Reviewer inspects sibling modules and trade-offs.
    Other Reviewers receive the plan intent and their overlays and standards.
    """
    architecture = domain == ARCHITECTURE
    files = choice["files"]
    all_code = all(kinds[path] == "code" for path in files)
    end = commit_range.rsplit("..", 1)[-1].lstrip(".") or "HEAD"
    rule_file = (domains / f"{domain}.md").read_text(encoding="utf-8")
    bar = ", including its bar-raising instruction" if "Bar-raising instruction" in rule_file else ""
    lines = [
        f"Apply one review Domain, {domain}, to the diff {commit_range}. Do NOT edit files. Read "
        f"{domains}/{domain}.md in full, and {domains}/concept/_severity.md "
        f"for the severity scale, and follow that Domain exactly{bar}. "
        f"Review these changed {'code ' if architecture and all_code else ''}files: {', '.join(files)}. Read each at {end}, "
        f"and read the surrounding code and sibling modules where a rule needs it"
        f"{', for example to find a parallel implementation or a duplicated list' if architecture else ''}. "
        f"Report every finding you can support with evidence, each with source "
        f"{domain}, and apply no other Domain; list {domain} in domains_applied."
        f"{' Do not report a trade-off that a comment in the code already states and explains.' if architecture else ''}"
        f" Other reviewers apply the other Domains to this diff; leave their rules to them.",
        "" if architecture or not intent else f"What the change is for: \"{intent}\".",
    ]
    for overlay in choice["overlays"]:
        lines.append(f"Supplemental smells: after the Domain's own review, read {domains}/{overlay['id']}.md in full "
                     f"and look for its smells in the files under review. Report such a finding with the source "
                     f"{overlay['id']} under one of its rule ids, and list {overlay['id']} in domains_applied.")
    if domain == MAINTAINABILITY:
        lines.append(standards_text(domains, files, kinds))
    lines += [rules_review, context]
    return "\n".join(line for line in lines if line)


def review_context(plan, plan_rel, done_ids, root, domain, choice, kinds, rules, result_file, parked=(), earlier=(), head="HEAD"):
    """Limit the review context to the Domain and its overlays.

    Each Reviewer gets the names of its own code files and the rule ids of
    its Domain and overlays.
    The Test Cases go to the tests reviewer only, since the instruction that
    comes with them is about the tests Domain's rules; it gets every case the
    plan owns, because the Domain review reads the whole run, less the cases
    of a parked task, which has no code and no test.
    """
    sources = {domain, *(overlay["id"] for overlay in choice["overlays"])}
    all_ids = {task["id"] for task in plan["tasks"]} - set(parked)
    excluded_globs = [f"{plan_rel}/**", "docs/decisions/**", f"{run_review.RUNS_ROOT}/**",
                      *(f"{folder}/**" for folder in run_review.installed_skill_prefixes(root))]
    parts = [
        run_review.progress_text(plan, done_ids, parked, earlier),
        run_review.symbols_text(root, [path for path in choice["files"] if kinds[path] == "code"], head),
        run_review.rules_text([rule for rule in rules if rule["source"] in sources], bool(plan.get("test_cases"))),
        run_review.cases_text(plan, all_ids) if domain == TESTS else "",
        f"Exclude from review: {', '.join(excluded_globs)}.",
        "Make no absence claim about a surface you did not inspect; list such a surface in "
        "not_verified instead. Do not add Findings to reach a count.",
        run_review.report_text(result_file, True),
    ]
    return "\n".join(part for part in parts if part)


def in_git_folder(path):
    """Whether the path is inside a `.git` folder, where Claude Code refuses an agent's write."""
    return ".git" in path.parts


def prepare(root, plan_path, commit_range, out, domains, forced, parked=(), earlier=()):
    """Selects the Domains, writes a prompt file for each and the manifest; returns what `prepare` prints.

    `parked` is the ids of the tasks set aside on a question, and `earlier` of those built before this
    run's base; every reviewer is told of both.
    """
    if in_git_folder(out):
        return {"ok": False, "reason": f"--out {out} is inside .git, where an agent cannot write its report; "
                                       f"give a folder in the work tree"}
    plan = parse_plan(plan_path)
    if plan["errors"]:
        return {"ok": False, "reason": f"the plan does not validate: {plan['errors'][0]}"}
    plan_rel = plan_path.relative_to(root).as_posix()
    repo = run_review.repo_settings(root)
    pin = run_review.pinned(root, commit_range)
    excluded = (plan_rel, "docs/decisions", run_review.RUNS_ROOT, *run_review.installed_skill_prefixes(root))
    kinds = changed_files(root, pin[0], repo["instructions"], excluded) if pin else None
    if kinds is None:
        return {"ok": False, "reason": f"git cannot read the range {commit_range}"}
    commit_range, head = pin
    try:
        rules = review_rules.read_rules([domains / kind for kind in ("concept", *OVERLAY_KINDS)])
        selected, skipped = select(domains, root, kinds, forced)
    except review_rules.RuleError as error:
        return {"ok": False, "reason": f"the Domain rules cannot be read: {error}"}
    if not selected:
        return {"ok": False, "reason": f"the range {commit_range} changes no file a Domain reviews", "skipped": skipped}
    done_ids = {line["id"] for line in ledger.standing(plan_path, root)}
    rules_review = run_review.code_rules_review(repo["code_rules"], repo["copy_plumbing"])
    out.mkdir(parents=True, exist_ok=True)
    reviewers, rule_ids = [], {}
    for domain, choice in selected.items():
        name = domain.split("/", 1)[1]
        prompt_file, result_file = out / f"{name}.prompt.md", out / f"{name}.result.json"
        context = review_context(plan, plan_rel, done_ids, root, domain, choice, kinds, rules, result_file, parked,
                                 earlier, head)
        prompt_file.write_text(prompt(domain, choice, commit_range, plan["metadata"].get("intent"), domains, kinds,
                                      rules_review, context) + "\n", encoding="utf-8")
        # A report left by an earlier review of this folder would be read as this one's.
        result_file.unlink(missing_ok=True)
        sources = (domain, *(overlay["id"] for overlay in choice["overlays"]))
        rule_ids[name] = {source: [rule["id"] for rule in rules if rule["source"] == source] for source in sources}
        reviewers.append({"name": name, "domain": domain, "model": repo["model"], "why": choice["why"],
                          "overlays": [overlay["id"] for overlay in choice["overlays"]], "files": choice["files"],
                          "prompt_file": str(prompt_file), "result_file": str(result_file)})
    counts = {kind: sum(1 for k in kinds.values() if k == kind) for kind in ("code", "skill prose", "other")}
    # The rule ids go in the manifest and not in what is printed: `collect` needs them and the session does not.
    (out / MANIFEST).write_text(json.dumps({"plan": plan_rel, "range": commit_range,
                                            **run_review.reviewed(root, head, True), "reviewers": reviewers,
                                            "rule_ids": rule_ids}, indent=1) + "\n", encoding="utf-8")
    return {"ok": True, "plan": plan_rel, "range": commit_range, "change_kinds": counts,
            "reviewers": reviewers, "skipped": skipped,
            # The object says what to do with it, so a session whose context was summarized can carry on from it alone.
            "do": (f"Start one agent for each reviewer, all at once, each on its `model` and with exactly this "
                   f"prompt: \"Read <prompt_file> and do what it says.\" Do not review the change yourself. "
                   f"When all have stopped, whatever they say, run: "
                   f"{shlex.join([sys.executable, str(Path(__file__).resolve()), 'collect', '--out', str(out)])}")}


def outside_domain(finding, rule_ids):
    """What is wrong with a finding's source or rule for the reviewer that wrote it, or None.

    @param rule_ids - the rule ids of the reviewer's Domain and of each of its overlays, by source
    """
    source, rule = finding["source"], finding["rule"]
    if source not in rule_ids:
        return f"the source {source} is not this reviewer's Domain or one of its overlays ({', '.join(rule_ids)})"
    if rule not in rule_ids[source]:
        return f"the rule {rule} is not a rule id of {source}"
    return None


def collect(out):
    """Reads and checks each Domain reviewer's report, writes findings.json and returns what `collect` prints.

    A report that fails the check gives no findings, as in run_review.py: its
    reviewer has to be run again. Each finding is given the `domain` of the
    reviewer that wrote it, which is not always its `source`: a finding under
    an overlay's rule has the overlay as its source.

    A finding whose source is not the reviewer's Domain or overlay, or whose
    rule is not one of that source's ids, is kept and listed in `warnings`.
    It is not a reason to refuse the report: the Workflow records such a
    finding too, and the fault it describes may be real. The warning is for
    whatever later joins findings by file, source, rule and target.
    """
    try:
        manifest = json.loads((out / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return {"ok": False, "reason": f"{out / MANIFEST} cannot be read; run `prepare` first ({error})"}
    if not isinstance(manifest, dict) or not manifest.get("reviewers"):
        return {"ok": False, "reason": "the review manifest names no reviewers"}
    findings, reviewers, warnings = [], [], []
    for reviewer in manifest["reviewers"]:
        # The result file is worked out from --out, not taken from the manifest, so a report is only ever read from there.
        path = out / f"{reviewer['name']}.result.json"
        entry = {"name": reviewer["name"], "domain": reviewer["domain"], "result_file": str(path)}
        if not path.is_file():
            reviewers.append({**entry, "status": "missing", "errors": ["the reviewer wrote no result file"]})
            continue
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
            errors = run_review.report_errors(report, run_review.reviewed_at(manifest))
        except (OSError, ValueError, RecursionError) as error:
            errors = [f"the file is not JSON: {error}"]
        if errors:
            reviewers.append({**entry, "status": "invalid", "errors": errors})
            continue
        reviewers.append({**entry, "status": "ok", "findings": len(report["findings"])})
        findings += [{"domain": reviewer["domain"], **finding} for finding in report["findings"]]
        # A manifest written before the rule ids were kept has none, and then nothing can be said of a finding.
        own_rules = manifest.get("rule_ids", {}).get(reviewer["name"])
        for number, finding in enumerate(report["findings"], 1):
            problem = outside_domain(finding, own_rules) if own_rules else None
            if problem:
                warnings.append({"reviewer": reviewer["name"], "domain": reviewer["domain"], "finding": number,
                                 "file": finding["file"], "source": finding["source"], "rule": finding["rule"],
                                 "problem": problem})
    problems = [reviewer for reviewer in reviewers if reviewer["status"] != "ok"]
    result = {"ok": not problems, "plan": manifest["plan"], "range": manifest["range"], "findings": findings,
              "by_severity": {level: sum(1 for f in findings if f["severity"] == level)
                              for level in run_review.SEVERITIES},
              "by_domain": {reviewer["domain"]: sum(1 for f in findings if f["domain"] == reviewer["domain"])
                            for reviewer in manifest["reviewers"]},
              "reviewers": reviewers, "problems": problems, "warnings": warnings}
    (out / "findings.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return result


def main(argv=None):
    """Runs one command and prints its JSON object; exit 0 unless the arguments are wrong."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=".", help="repository root")
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("--plan", required=True)
    prep.add_argument("--range", required=True, dest="commit_range", help="<commit>..<commit>, the diff under review")
    prep.add_argument("--out", required=True, help="a folder in the work tree, outside .git")
    prep.add_argument("--domains-dir", help="the domain-review skill folder; found beside this script when left out")
    prep.add_argument("--domain", action="append", default=[],
                      help="a conditional Domain to apply although no changed file matches its paths or "
                           "imports, such as concept/api-contract; may be given more than once")
    prep.add_argument("--parked", help="the numbers of the tasks set aside on a question, such as 2,3")
    commands.add_parser("collect").add_argument("--out", required=True)
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    out = (root / args.out).resolve()
    try:
        if args.command == "prepare":
            parked = {int(s) for s in args.parked.split(",")} if args.parked else set()
            result = prepare(root, (root / args.plan).resolve(), args.commit_range, out,
                             run_review.domains_dir(args.domains_dir), args.domain, parked)
        else:
            result = collect(out)
    except (OSError, ValueError, KeyError, yaml.YAMLError) as error:
        result = {"ok": False, "reason": str(error)}
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
