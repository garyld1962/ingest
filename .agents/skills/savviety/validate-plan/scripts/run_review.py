#!/usr/bin/env python3
"""The milestone review of a plan run, as two commands a session drives: write the reviewers' prompts, then read their reports.

Usage:
  run_review.py prepare --plan <plan-folder> --range <commit>..<commit> --out <dir>
  run_review.py check --file <report>
  run_review.py collect --out <dir>

Run from the repository root. Each command prints one JSON object and exits 0
unless its arguments are wrong, as run.py does.

`prepare` writes one prompt per Reviewer. Start the listed agents together.
Routine milestones use spec-1 and tests. A risk trigger adds spec-2.

`collect` reads each result file, checks it against the Review Report a
reviewer returns and prints the
findings, a count by severity and every reviewer whose file is missing or
invalid. It writes the same object to `<dir>/findings.json`.

A finding about code is one of two kinds (`quote_errors`). One about a line
that is there gives `line` and `quote`, and the quote is looked for on or
near that line of the file at the commit that was reviewed. One about
something missing gives `location` and no quote. A report with a quote that
is not there is refused. The manifest `prepare` leaves names the repository
and that commit, so `check` and `collect` read the same file the reviewer
was asked to read, whatever the work tree holds by then.

What this does not do yet. It is a first round only: there is no re-check
round, no Fixer and no Triage Judge, so two reports of one fault are two
findings here. It records nothing in a receipt.
"""
import argparse
import bisect
import functools
import json
import os
from pathlib import Path
import re
import subprocess
import shlex
import sys

import yaml

import change_kind
import ledger
import review_rules
from prompt_slices import REVIEW, Sources, diff_text
from scope_check import owns
import symbols
from commands_check import settings
from validate_plan import parse_plan
from validate_review_report import string_list
from workflow_schema import SEVERITIES, VERSION

RISK = re.compile(r"(?:^|[^a-z0-9])(?:auth|oauth|jwt|authentication|authorization|proxy|middleware|migrations?|security|csrf|billing|payments?|schema)"
                  r"(?=$|[^a-z0-9])")


def review_mode(tasks, paths, override=None):
    """A Task without a lane runs deep, the same default as run.model_for."""
    if override == "always":
        return "dual-spec", "dual_spec_review: always"
    for task in tasks:
        if task.get("lane", "deep") == "deep":
            return "dual-spec", f"deep Task {task['id']}"
    for path in paths:
        words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "-", path)
        if RISK.search(words.lower()):
            return "dual-spec", f"high-risk path {path}"
    return "single-spec", "fast Tasks with no high-risk paths"


FINDING_STRINGS = ("severity", "file", "source", "rule", "target", "summary", "evidence")
"""The keys every finding must hold, each a string."""

FINDING_OPTIONAL_STRINGS = ("fix", "acceptance_criterion", "quote", "quote_source", "location", "failing_test")
"""Keys a finding may hold; each is a string when present."""

REPORT_LISTS = ("inspected", "not_verified", "considered_rejected")
"""The string lists every report must hold."""

VERDICTS = ("fixed", "still_present", "not_checked")
"""The verdicts of a re-check entry. No prompt here asks for one, but a report that holds one is still checked."""

PLATFORM_MODEL_DEFAULTS = {
    "claude": {"deep": "opus", "fast": "sonnet"},
    "codex": {"deep": "gpt-6.3-astra", "fast": "gpt-6.2-sol"},
    "agy": {"deep": "pro", "fast": "flash"},
    "copilot": {"deep": "gpt-5.4", "fast": "gpt-5.4"},
}
"""Default (deep, fast) model names per Savviety CLI platform when the repo omits task_models / review_models."""


INSTALLED_SKILL_ROOTS = (
    ".agents/skills/savviety",
    ".agents/skills",
    ".claude/skills",
    ".github/skills",
)
"""Installed Savviety skill roots in target repos; excluded from product reviews when stamped."""


def installed_skill_prefixes(root):
    """Return installed Savviety skill directories present in `root` (those carrying a source stamp)."""
    base = Path(root)
    return tuple(folder for folder in INSTALLED_SKILL_ROOTS if (base / folder / ".savviety-source.json").is_file())


@functools.lru_cache(maxsize=64)
def _read_stamp_platform(stamp_str, mtime_ns):
    """Read the `platform` field from a source stamp, returning None on malformed or non-object JSON."""
    del mtime_ns  # key part only: invalidates the cache when a stamp file is rewritten
    try:
        data = json.loads(Path(stamp_str).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    platform = str(data.get("platform", "")).strip().lower()
    return platform if platform in PLATFORM_MODEL_DEFAULTS else None


def detect_platform(script_path=None):
    """Identify which CLI platform owns this script copy: claude, codex, agy, or copilot."""
    env_platform = os.environ.get("SAVVIETY_PLATFORM", "").strip().lower()
    if env_platform in PLATFORM_MODEL_DEFAULTS:
        return env_platform
    resolved = Path(script_path or __file__).resolve()
    for parent in resolved.parents[:4]:
        stamp = parent / ".savviety-source.json"
        if stamp.is_file():
            try:
                mtime_ns = stamp.stat().st_mtime_ns
            except OSError:
                continue
            platform = _read_stamp_platform(str(stamp), mtime_ns)
            if platform:
                return platform
    parts = resolved.parts
    for index, part in enumerate(parts):
        if part == ".agents":
            return "codex" if "savviety" in parts[index + 1:] else "agy"
        if part == ".github":
            return "copilot"
        if part == ".claude":
            return "claude"
    for candidate in ("codex", "agy", "copilot", "claude"):
        if candidate in parts:
            return candidate
    return "claude"


def platform_models(script_path=None):
    """Return {'fast': ..., 'deep': ...} default model aliases for the active platform."""
    return dict(PLATFORM_MODEL_DEFAULTS[detect_platform(script_path)])


def platform_review_defaults(script_path=None):
    """Return default model for each review role on the active platform."""
    pair = platform_models(script_path)
    return {
        "first_round": pair["deep"],
        "recheck": pair["fast"],
        "judge": pair["fast"],
        "fix": pair["fast"],
        "report": pair["fast"],
        "tests": pair["fast"],
        "contract_lint": pair["deep"],
    }


FIRST_ROUND_MODEL = platform_models()["deep"]
"""The model of a first review round when the repo names none."""

TESTS = "concept/tests"
"""The Domain the tests reviewer applies."""

CASE_RULES = ("listed-case-unproven", "unlisted-case-gap")
"""The two tests Domain rules a missing test is reported under when the plan owns Test Cases."""

RUNS_ROOT = "docs/runs"
"""Where a run's receipts are written; a reviewer leaves it out, as it does the plan folder."""

MANIFEST = "review.json"
"""The file `prepare` leaves in the out folder so that `collect` knows which result files to expect."""

MANIFESTS = (MANIFEST, "domain-review.json")
"""The manifest names `check` looks for beside a report; the second is the Domain review's (run_domain_review.py)."""

NEAR = 3
"""How many lines either side of a finding's `line` its quote may start.

A reviewer reads a diff and counts a line or two off, and a quote that is
in the file but far from the cited line is more often a quote of another
place than a slip. The refusal says where the quote is, so the reviewer
can correct the line.
"""


def git(root, *args):
    """A git command's result in root; the caller reads the exit code, because a bad range must be told apart from an empty diff."""
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)


def repo_settings(root):
    """The settings a review reads from `CLAUDE.md ## Commands`: both code-rule groups and the first-round model.

    `code_rules` is on unless the repo sets `off` and `copy_plumbing` is off
    unless it sets `on`. A missing file
    or section gives the defaults, so a repo with no settings is still reviewed.
    """
    try:
        text = (root / "CLAUDE.md").read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        text = ""
    values = {name: value for _, name, value in settings(text) or []}
    return {"dual_spec_review": values.get("dual_spec_review"),
            "code_rules": values.get("code_rules") != "off",
            "copy_plumbing": values.get("copy_plumbing") == "on",
            "model": first_round_model(text),
            "tests_model": first_round_model(text, "tests"),
            "instructions": text}


def first_round_model(text, role="first_round"):
    """The repo's model for the lens, preserving an explicit first_round override.

    `review_models` is the one setting read here that holds a map, written
    either on its line (`review_models: {first_round: sonnet}`) or as indented
    lines under it. commands_check.settings reads only the first line of a
    setting, so the indented lines are gathered here and read as YAML.
    """
    pair = platform_models()
    default = pair["fast"] if role == "tests" else pair["deep"]
    lines = text.splitlines()
    for at, line in enumerate(lines):
        if not line.startswith("review_models:"):
            continue
        body = [line[len("review_models:"):]]
        for later in lines[at + 1:]:
            if later.strip() and not later.startswith((" ", "\t")):
                break
            body.append(later)
        try:
            models = yaml.safe_load("\n".join(body))
        except yaml.YAMLError:
            return default
        chosen = models.get(role, models.get("first_round")) if isinstance(models, dict) else None
        return chosen if isinstance(chosen, str) and chosen else default
    return default


def code_rules_review(code_rules, copy_plumbing):
    """What a spec reviewer is told when the code was written to the generated-code rules; empty when neither group is on.

    Several of the rules run
    against what a reviewer reports by habit (a copied helper, a long function,
    a long name), so without this the reviewer reports what the Implementer was
    told to do.
    """
    if not (code_rules or copy_plumbing):
        return ""
    allowed = [copy_plumbing and "plumbing copied where it is used (a row mapping, a client, a test's set-up helper)",
               copy_plumbing and "a long function whose steps run top to bottom",
               code_rules and "a long name"]
    return ("This repo's code is written to rules that differ from common practice, so "
            "do not report what they ask for: " + ", or ".join(text for text in allowed if text) +
            ". Do report: a product rule of the spec written in two places or worked out again inline "
            "(concept/architecture, parallel-implementation); and a test an earlier task committed, a "
            "schema, an applied migration or an exported signature changed to make code pass.")


def domains_dir(given):
    """The folder of the Domain files: the one given, else the `domain-review` folder beside this script's skill.

    The script is kept in two places. Beside an installed skill
    (`<skills>/validate-plan/scripts/`) the Domains are the sibling folder
    `<skills>/domain-review`. For the copy under `shared/` they are
    `shared/domain-review`, the source every platform's copy is made from.
    """
    return Path(given).resolve() if given else Path(__file__).resolve().parents[2] / "domain-review"


def pinned(root, commit_range):
    """The range with its end written as a commit id, and that id; None when git cannot read the end.

    A range that ends at `HEAD` names a different commit once a later task
    is committed, and a reviewer's quotes are checked against the commit it
    was sent, so the word is never kept.
    """
    start, dots, end = commit_range.rpartition("..")
    if not dots:
        return None
    found = git(root, "rev-parse", "--verify", "--quiet", f"{end or 'HEAD'}^{{commit}}")
    head = found.stdout.strip()
    return (f"{start}..{head}", head) if found.returncode == 0 and head else None


def changed_code_files(files, instructions):
    """Classify only files in this review's pinned diff."""
    globs = [g for g in change_kind.read_globs(instructions) or [] if g.lstrip("!")]
    patterns = [change_kind.glob_to_regex(g) for g in globs if not g.startswith("!")]
    excluded = [change_kind.glob_to_regex(g[1:]) for g in globs if g.startswith("!")]
    return [path for path in files
            if path and change_kind.classify(path, patterns, excluded) == "code"]


def progress_text(plan, done_ids, parked=(), earlier=()):
    """Tells a reviewer which tasks have not run or are parked, so it does not report their work as missing.

    `earlier` is the ids of the done tasks an earlier run built before
    this run's base. Their code is in the repository and not in this run's
    diff, which a reviewer told nothing would report as work not done.

    `parked` is the ids of the tasks set aside on an Implementer's question.
    They are named apart from those not yet run: a parked task will not be
    built in this run at all, so a built task that leans on one is a fault
    only a reviewer can see. Empty once every task has run, none is parked
    and this run built them all.
    """
    named = lambda tasks: ", ".join(f"Task {task['id']} (\"{task['title']}\")" for task in tasks)  # noqa: E731
    pending = [task for task in plan["tasks"] if task["id"] not in done_ids and task["id"] not in parked]
    set_aside = [task for task in plan["tasks"] if task["id"] in parked]
    before = sorted(set(earlier))
    if not pending and not set_aside and not before:
        return ""
    text = f"Plan progress: tasks {', '.join(str(i) for i in sorted(done_ids))} have run."
    if before:
        text += (f" Built before this run, outside this diff: {', '.join(f'Task {i}' for i in before)}. Raise no "
                 f"finding for work of theirs that this diff does not show.")
    if pending:
        text += (f" Not yet run: {named(pending)}. Their work is expected to be absent from this diff; do not raise "
                 f"a finding for its absence.")
    if set_aside:
        text += (f" Parked, waiting for the engineer to answer a question: {named(set_aside)}. Their work is absent "
                 f"from this diff on purpose; do not raise a finding for its absence. A built task that "
                 f"describes, imports or calls a parked task's work is a finding: that work does not exist in "
                 f"this run, and no check of the built task fails for it.")
    return text


def symbols_text(root, code_files, head="HEAD"):
    """The symbol names of each changed code file, so every reviewer writes a target the same way; empty when none has any.

    A listed symbol can hold functions symbols.py does not list, and two
    faults under one rule written with the one listed name would be taken for
    one fault, so the reviewer is told to add the inner function's name.
    """
    source = Sources(root, head, "")
    listed = [(path, symbols.file_names(path, text=source.read(path))) for path in code_files]
    listed = [(path, names) for path, names in listed if names]
    if not listed:
        return ""
    return ("Symbol names of each changed code file at the commit under review (path: names):\n" +
            "\n".join(f"- {path}: {', '.join(names)}" for path, names in listed) +
            "\nWhen a fault on one of these files is in a listed symbol, write its target exactly as "
            "one of that file's names. When the fault is in a function declared inside a listed symbol "
            "and that function is not itself listed, write the target as the listed name, a \".\" and the "
            "inner function's name (for example `outer.inner`), so that two faults in one listed symbol "
            "keep separate targets.")


def rules_text(rules, has_cases):
    """The rule ids each Domain reports under. A plan that owns no Test Case is not given the two Test Case rules."""
    by_source = {}
    for rule in rules:
        if has_cases or rule["id"] not in CASE_RULES:
            by_source.setdefault(rule["source"], []).append(rule["id"])
    return ("Rule ids: each Domain reports a finding only under a rule id in its own `rules` "
            "(Domain: rule ids):\n" + "\n".join(f"- {source}: {', '.join(ids)}" for source, ids in by_source.items()))


def cases_text(plan, task_ids):
    """The Test Case rows the tasks under review own, and where to report a missing test; empty when the plan owns no case.

    The instruction is given whenever the plan owns a case, even when the
    tasks under review own none, so a missing test is never reported under
    the older tests rules once the plan lists cases.
    """
    cases = plan.get("test_cases") or []
    if not cases:
        return ""
    owned = {case for task in plan["tasks"] if task["id"] in task_ids for case in task.get("test_cases", [])}
    rows = [row for row in cases if row["id"] in owned]
    table = ("Test Cases owned by the tasks under review, from the AERS:\n| Id | Requirement | Kind | Case | Layer |\n" +
             "\n".join(f"| {r['id']} | {r['requirement']} | {r['kind']} | {r['case']} | {r['layer']} |" for r in rows)
             ) if rows else "No task under review owns a Test Case."
    return (f"{table}\nReport a missing test under one of the tests Domain rules {CASE_RULES[0]} and {CASE_RULES[1]}, "
            f"and not under happy-path-only, missing-negative-test or untested-input-assumption: "
            f"{CASE_RULES[0]} when a test carries a Test Case id but would still pass if that case's behaviour "
            f"were wrong, and {CASE_RULES[1]} when behaviour that no Test Case covers has no test.")


QUOTES_TEXT = (
    "Every finding is one of two kinds, and its fields say which. "
    "A finding about a line that is there gives `line` and `quote`: one line of the file as it is at the commit "
    "under review, copied exactly, not paraphrased and not shortened with \"...\". "
    "A finding about something that is missing (a check, a transaction, a test that is not there) gives no "
    "`quote`; it gives `location`, the name of the enclosing function, or the file's path when no function "
    "encloses the place. `location` is apart from `target`, which keeps its meaning. Never give both `quote` and "
    "`location`. When the words you quote are a requirement's and not the code's, also give `quote_source`, the "
    "repo-relative path of the file they are in. The check below refuses a report whose quote is not on or near "
    "its line of the file at that commit, or not in its `quote_source`.")
"""What a reviewer of code is told about the two kinds of finding; the wording `quote_errors` enforces."""


def report_text(result_file, quotes):
    """How a reviewer hands in its report: as a JSON file a script checks, with a one-line reply.

    The Workflow asked for the same fields as structured output. A file keeps
    the report out of the session that started the reviewer, which only needs
    to know the reviewer stopped.

    Structured output held a reviewer to the shape; a file does not. In the
    first live Domain review three of ten reports failed the check twice,
    each with a list of objects where strings belong. So the text states the
    shapes that went wrong, and the reviewer runs the check itself.

    @param quotes - whether the reviewer's findings are about code, and so
      fall under the quotation rule. Plan alignment, PRD acceptance and the
      Checkpoint's exercise report against a task or a criterion, where no
      line of a file is at fault, and are told nothing of it.
    """
    check = shlex.join([sys.executable, str(Path(__file__).resolve()), "check", "--file", str(result_file)])
    return (f"Write a Review Report as one JSON object to the file {result_file}: inspected (surfaces you "
            f"inspected), not_verified, considered_rejected, absence_claims ({{surface, claim}}), domains_applied "
            f"(kind/id of each Domain applied), file_domains (when you applied Domains: one entry "
            f"per file under review, with the kind/id of each Domain applied to that file) "
            f"and findings, each with severity (critical, high, "
            f"medium or low), file (repo-relative), line, source, rule, target (the symbol, setting "
            f"or text at fault, stable across rounds), summary, evidence and fix. "
            f"{QUOTES_TEXT + ' ' if quotes else ''}inspected, not_verified, "
            f"considered_rejected and findings must each be present, as an empty list when there is nothing "
            f"to list. inspected, not_verified, considered_rejected and domains_applied are lists of plain "
            f"strings, one sentence each and never an object; file_domains is a list of "
            f"{{file, domains}} with domains a list of strings. Write that file and no other. "
            f"Then run `{check}` and correct "
            f"the file until it prints \"ok\": true. Then reply with one line: "
            f"the number of findings you wrote, or why you could not write the file.")


def review_context(plan, plan_rel, done_ids, task_ids, root, code_files, rules, result_file, parked=(), earlier=(), head="HEAD"):
    """The text every reviewer prompt ends with: progress, the symbol and rule lists, what to leave out and how to report.
    """
    parts = [
        progress_text(plan, done_ids, parked, earlier),
        symbols_text(root, code_files, head),
        rules_text(rules, bool(plan.get("test_cases"))) if rules else "",
        # A parked task has no code and no test, so its Test Cases are not this review's to check.
        cases_text(plan, set(task_ids) - set(parked)),
        f"Exclude from review: {plan_rel}/**, docs/decisions/** and {RUNS_ROOT}/**.",
        "Make no absence claim about a surface you did not inspect; list such a surface in "
        "not_verified instead. Do not add Findings to reach a count.",
        report_text(result_file, True),
    ]
    return "\n".join(part for part in parts if part)


def prompts(commit_range, source_prd, domains, rules_review, context, reviewers):
    """The milestone review prompt for each named Reviewer.

    `context` gives a reviewer's closing text from its name, because each
    reviewer writes to a result file of its own. The reviewers are told not to
    run the test suites: three suites started at once on one local stack fail
    each other.
    """
    spec = (f"The spec is the folder that holds {source_prd}: the PRD and, when there is one, the "
            f"AERS beside it. The spec is the authority on what the code must do. {REVIEW}")
    bar = ("The Task checks passed. "
           "Report only what is worth an engineer's time to decide. Do not run the test suites and do not "
           "start or stop a service.")
    told = f"{rules_review}\n" if rules_review else ""

    def spec_prompt(name):
        return (f"Review one change, the diff {commit_range}. Do NOT edit files.\n{spec}\n{bar} "
                f"Your job is what the tests, lint and build cannot do. Look for:\n"
                f"- code that passes its tests and does not do what the spec says;\n"
                f"- a test that would still pass if the behaviour it names were wrong;\n"
                f"- a fault in the design that will cost later;\n"
                f"- anything else you judge a real fault.\n"
                f"Do not report style. Read no Domain's rule file. Give each finding the source and rule id "
                f"from the rule list below that fit it best, and when none fits, the source concept/correctness "
                f"and the rule correctness-other. List in domains_applied each source you reported under.\n"
                f"{told}{context(name)}")

    # The tests lens already has a one-line description per rule in its frontmatter.
    # Include the guard and mutation exercise without duplicating every example.
    rubric = (domains / f"{TESTS}.md").read_text(encoding="utf-8")
    guidance, _, examples = rubric.partition("Actively hunt for:")
    exercise = examples.partition("**Bar-raising instruction:**")[2].partition("## Output format")[0]
    lens = guidance + "\n" + exercise
    scale = (domains / "concept/_severity.md").read_text(encoding="utf-8").split("Use these rules to classify plan")[0]
    tests_prompt = (f"Review one change, the diff {commit_range}, through one lens only. Do NOT edit files.\n{spec}\n"
                    f"Your lens is the tests: whether each test would fail if the behaviour it names were wrong, and "
                    f"what is not tested. Apply the supplied rules from {domains}/{TESTS}.md and the severity "
                    f"scale from {domains}/concept/_severity.md.\n{lens}\n{scale}\nReport each finding with the "
                    f"source {TESTS} under its rule id. List {TESTS} in domains_applied.\n{bar}\n{context('tests')}")
    return {name: tests_prompt if name == "tests" else spec_prompt(name) for name in reviewers}


def prepare(root, plan_path, commit_range, out, domains, tasks, parked=(), earlier=(), run_base=None):
    """Writes the selected prompt files and the manifest; returns what `prepare` prints.

    `parked` is the ids of the tasks set aside on a question, and `earlier` of those built before this
    run's base; the reviewers are told of both.
    """
    plan = parse_plan(plan_path)
    if plan["errors"]:
        return {"ok": False, "reason": f"the plan does not validate: {plan['errors'][0]}"}
    plan_rel = plan_path.relative_to(root).as_posix()
    repo = repo_settings(root)
    pin = pinned(root, commit_range)
    if not pin:
        return {"ok": False, "reason": f"git cannot read the range {commit_range}"}
    requested_range = commit_range
    commit_range, head = pin
    try:
        rules = review_rules.read_rules([domains / kind for kind in ("concept", "dialect", "platform")])
    except review_rules.RuleError as error:
        return {"ok": False, "reason": f"the Domain rules cannot be read: {error}"}
    done_ids = {line["id"] for line in ledger.standing(plan_path, root)}
    # Without --tasks infer the relevant contracts from paths in the pinned range.
    paths = git(root, "diff", "--name-only", "--no-renames", "-z", commit_range, "--")
    if paths.returncode:
        return {"ok": False, "reason": f"git cannot list files for {requested_range}"}
    excluded_prefixes = (plan_rel + "/", "docs/decisions/", RUNS_ROOT + "/",
                         *(folder + "/" for folder in installed_skill_prefixes(root)))
    files = [p for p in paths.stdout.split("\0") if p and not p.startswith(excluded_prefixes)]
    code_files = changed_code_files(files, repo["instructions"])
    risk_paths = files
    if run_base and not commit_range.startswith(run_base + ".."):
        # Risk follows the run, even when a later milestone only changes routine files.
        touched = git(root, "diff", "--name-only", "--no-renames", "-z", f"{run_base}..{head}", "--")
        if touched.returncode:
            return {"ok": False, "reason": f"git cannot list changes since {run_base}"}
        risk_paths = files + [p for p in touched.stdout.split("\0") if p and not p.startswith(excluded_prefixes)]
    mode, reason = review_mode(plan["tasks"], risk_paths, repo["dual_spec_review"])
    policy = {"review_mode": mode, "review_reason": reason}
    names = ("spec-1", "spec-2", "tests") if mode == "dual-spec" else ("spec-1", "tests")
    task_ids = tasks
    if task_ids is None:
        task_ids = {t["id"] for t in plan["tasks"]
                    if any(owns(s, p) for s in t["write_scope"] for p in files)} or done_ids
    included = [t for t in plan["tasks"] if t["id"] in task_ids and t["id"] not in parked]
    sources = Sources(root, head, plan["prd"]["source"], plan_rel)
    try:
        evidence = sources.contracts(plan_rel, included) + "\n## Unified diff\n" + diff_text(root, commit_range, files)
    except (OSError, ValueError) as error:
        return {"ok": False, "reason": f"cannot prepare review evidence: {error}"}
    import context_graph
    prior = context_graph.prompt(root, files, task_ids, plan["metadata"]["slug"])
    if prior:
        evidence = prior + "\n\n" + evidence
    out.mkdir(parents=True, exist_ok=True)
    result_files = {name: out / f"{name}.result.json" for name in names}
    texts = prompts(commit_range, plan["prd"]["source"], domains,
                    code_rules_review(repo["code_rules"], repo["copy_plumbing"]),
                    lambda name: evidence + "\n" + review_context(
                        plan, plan_rel, done_ids, task_ids, root, code_files, [] if name == "tests" else rules,
                        result_files[name], parked, earlier, head), names)
    reviewers = []
    if "spec-2" not in names:
        (out / "spec-2.prompt.md").unlink(missing_ok=True)
    for name in names:
        prompt_file = out / f"{name}.prompt.md"
        prompt_file.write_text(texts[name] + "\n", encoding="utf-8")
        # A report left by an earlier review of this folder would be read as this one's.
        result_files[name].unlink(missing_ok=True)
        reviewers.append({"name": name, "model": repo["tests_model"] if name == "tests" else repo["model"],
                          "prompt_file": str(prompt_file),
                          "result_file": str(result_files[name])})
    (out / MANIFEST).write_text(json.dumps({"plan": plan_rel, "range": commit_range, **reviewed(root, head, True),
                                            **policy, "reviewers": reviewers}, indent=1) + "\n", encoding="utf-8")
    return {"ok": True, "plan": plan_rel, "range": commit_range, **policy, "reviewers": reviewers,
            # The object says what to do with it, so a session whose context was summarized can carry on from it alone.
            "do": (f"Start one agent for each reviewer, all at once, each on its `model` and with exactly this "
                   f"prompt: \"Read <prompt_file> and do what it says.\" Do not review the change yourself. "
                   f"When all have stopped, whatever they say, run: "
                   f"{shlex.join(['python3', str(Path(__file__).resolve()), 'collect', '--out', str(out)])}")}


def object_list(value, strings):
    """Whether value is a list of objects that each hold the named keys as strings."""
    return isinstance(value, list) and all(
        isinstance(item, dict) and all(isinstance(item.get(key), str) for key in strings) for item in value)


def reviewed(root, head, quotes):
    """What a manifest records of the commit its reviewers read, for `reviewed_at` to give back.

    @param quotes - whether the reviewers' findings are about code, and so fall under the quotation rule
    """
    return {"repo": str(root), "head": head, "quotes": quotes}


def reviewed_at(manifest):
    """The repository and commit a manifest's reviewers read, or None when it names none.

    A manifest written before the quotation check has no `head`, and its
    reports are checked for their shape only, as they were when written.
    """
    if not (isinstance(manifest, dict) and isinstance(manifest.get("repo"), str)
            and isinstance(manifest.get("head"), str)):
        return None
    return {"repo": Path(manifest["repo"]), "head": manifest["head"], "quotes": manifest.get("quotes") is True}


def squeezed(text):
    """The text with every run of whitespace as one space, so that indentation and line wrapping do not count."""
    return " ".join(text.split())


def file_lines(at, path, cache):
    """The lines of a file at the reviewed commit, or None when the commit holds no such file."""
    if path not in cache:
        text = Sources(at["repo"], at["head"], "").read(path)
        cache[path] = text.splitlines() if text else None
    return cache[path]


def quote_starts(lines, quote):
    """The numbers of the lines on which a squeezed quote starts, reading the file as one squeezed text.

    Read that way a quote of several lines is found however the reviewer
    wrapped it, and with or without the blank lines between.
    """
    text, offsets, numbers = "", [], []
    for number, line in enumerate(lines, 1):
        line = squeezed(line)
        if line:
            offsets.append(len(text) + 1 if text else 0)
            numbers.append(number)
            text += (" " if text else "") + line
    starts, found = [], text.find(quote)
    while found >= 0:
        number = numbers[bisect.bisect_right(offsets, found) - 1]
        if number not in starts:
            starts.append(number)
        found = text.find(quote, found + 1)
    return starts


def quote_error(finding, at, cache):
    """What is wrong with a finding's quote, or None: it must be where the finding says, at the reviewed commit.

    A requirement's words are wrapped as prose, so a quote with a
    `quote_source` may be anywhere in that file. A quote of code must start
    within NEAR lines of `line`.
    """
    quote, commit = squeezed(finding["quote"]), at["head"][:12]
    if not quote:
        return "quote is empty"
    source = finding.get("quote_source")
    lines = file_lines(at, source or finding["file"], cache)
    if lines is None:
        return f"{'quote_source ' if source else 'file '}{source or finding['file']} is not a file at commit {commit}"
    starts = quote_starts(lines, quote)
    if source:
        return None if starts else f"the quote is not in {source} at commit {commit}"
    line = finding["line"]
    if any(abs(number - line) <= NEAR for number in starts):
        return None
    where = (f"it is at line {', '.join(map(str, starts[:5]))}" if starts
             else "it is nowhere in that file: copy the line exactly")
    return f"the quote is not within {NEAR} lines of line {line} of {finding['file']} at commit {commit}; {where}"


def quote_errors(finding, at, cache):
    """Every way a finding breaks the quotation rule; empty when it keeps it or its fields are not yet well formed.

    A finding whose `quote_source` is given is checked whoever wrote it. The
    rule that a finding says which of the two kinds it is holds for
    reviewers of code only (`at["quotes"]`).
    """
    strings = all(isinstance(finding.get(key, ""), str) for key in ("file", "quote", "quote_source", "location"))
    line = finding.get("line")
    if not strings or isinstance(line, bool) or not isinstance(line, (int, type(None))):
        return []
    quote, source, location = (finding.get(key) for key in ("quote", "quote_source", "location"))
    if source is not None:
        if quote is None:
            return ["quote_source needs the quote it is the source of"]
        return [quote_error(finding, at, cache)]
    if not at["quotes"]:
        return []
    if quote is None:
        return [] if (location or "").strip() else [
            "give line and quote (a line that is there) or location (something missing)"]
    errors = [] if location is None else ["a finding with a quote takes no location: it is about a line that is there"]
    if line is None or line < 1:
        return errors + ["a quote needs the line it is on, counted from 1"]
    return errors + [quote_error(finding, at, cache)]


def report_errors(report, at=None):
    """List violations of the incoming Review Report contract.

    validate_review_report.py is not used for this: it checks the report a run
    stores, which has an id, a Stage, a round, an outcome and Finding ids that
    a receipt holds, and a reviewer returns none of those.

    @param at - the repository and commit that were reviewed (`reviewed_at`);
      with it the quotes are checked too, and without it only the shape
    """
    if not isinstance(report, dict):
        return ["the report must be a JSON object"]
    errors = [f"missing {key}" for key in (*REPORT_LISTS, "findings") if key not in report]
    for key in (*REPORT_LISTS, "domains_applied"):
        if key in report and not string_list(report[key]):
            errors.append(f"{key} must be a list of strings")
    if "absence_claims" in report and not object_list(report["absence_claims"], ("surface", "claim")):
        errors.append("absence_claims must be a list of objects with string surface and claim")
    domains = report.get("file_domains", [])
    if not (object_list(domains, ("file",)) and all(string_list(entry.get("domains")) for entry in domains)):
        errors.append("file_domains must be a list of objects with a string file and a list of domains")
    rechecks = report.get("rechecks", [])
    if not (object_list(rechecks, ("file", "rule", "target", "verdict"))
            and all(entry["verdict"] in VERDICTS for entry in rechecks)):
        errors.append(f"rechecks must be a list of objects with file, rule, target and a verdict of {list(VERDICTS)}")
    findings = report.get("findings", [])
    if not isinstance(findings, list):
        return errors + ["findings must be a list"]
    cache = {}
    for number, finding in enumerate(findings, 1):
        if not isinstance(finding, dict):
            errors.append(f"finding {number} must be an object")
            continue
        for key in FINDING_STRINGS:
            if not isinstance(finding.get(key), str):
                errors.append(f"finding {number}: {key} must be a string" if key in finding
                              else f"finding {number}: missing {key}")
        if isinstance(finding.get("severity"), str) and finding["severity"] not in SEVERITIES:
            errors.append(f"finding {number}: severity {finding['severity']!r} is not one of {list(SEVERITIES)}")
        for key in FINDING_OPTIONAL_STRINGS:
            if key in finding and not isinstance(finding[key], str):
                errors.append(f"finding {number}: {key} must be a string")
        # bool is an int in Python, and `true` is not a line number.
        if "line" in finding and (isinstance(finding["line"], bool) or not isinstance(finding["line"], int)):
            errors.append(f"finding {number}: line must be an integer")
        if "requirements" in finding and not string_list(finding["requirements"]):
            errors.append(f"finding {number}: requirements must be a list of strings")
        if at:
            errors += [f"finding {number}: {error}" for error in quote_errors(finding, at, cache) if error]
    return errors


def manifest_beside(path):
    """The manifest in the folder of a report, or None: `prepare` writes each result file beside its manifest."""
    for name in MANIFESTS:
        try:
            return json.loads((path.parent / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
    return None


def check(path):
    """Checks one report file, as the object `check` prints; a reviewer runs it on its own report before it stops.

    The quotes are checked against the commit the manifest beside the report
    names, so the reviewer is told of a quote `collect` would refuse.
    """
    try:
        errors = report_errors(json.loads(path.read_text(encoding="utf-8")), reviewed_at(manifest_beside(path)))
    except (OSError, ValueError, RecursionError) as error:
        errors = [f"the file is not JSON: {error}"]
    return {"ok": not errors, "errors": errors}


def collect(out):
    """Reads and checks each reviewer's report, writes findings.json and returns what `collect` prints.

    A report that fails the check gives no findings: a finding with no
    severity or file cannot be counted or sent to anyone, and taking the rest
    of a broken report would hide that the reviewer has to be run again.
    """
    try:
        manifest = json.loads((out / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return {"ok": False, "reason": f"{out / MANIFEST} cannot be read; run `prepare` first ({error})"}
    if not isinstance(manifest, dict) or not manifest.get("reviewers"):
        return {"ok": False, "reason": "the review manifest names no reviewers"}
    findings, reviewers = [], []
    for reviewer in manifest["reviewers"]:
        entry = {"name": reviewer["name"], "result_file": reviewer["result_file"]}
        path = Path(reviewer["result_file"])
        if not path.is_file():
            reviewers.append({**entry, "status": "missing", "errors": ["the reviewer wrote no result file"]})
            continue
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
            errors = report_errors(report, reviewed_at(manifest))
        except (OSError, ValueError, RecursionError) as error:
            errors = [f"the file is not JSON: {error}"]
        if errors:
            reviewers.append({**entry, "status": "invalid", "errors": errors})
            continue
        reviewers.append({**entry, "status": "ok", "findings": len(report["findings"])})
        findings += [{"reviewer": reviewer["name"], **finding} for finding in report["findings"]]
    problems = [reviewer for reviewer in reviewers if reviewer["status"] != "ok"]
    result = {"schema_version": VERSION, "ok": not problems, "plan": manifest["plan"], "range": manifest["range"], "findings": findings,
              "by_severity": {level: sum(1 for f in findings if f["severity"] == level) for level in SEVERITIES},
              "reviewers": reviewers, "problems": problems}
    (out / "findings.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return result


def main(argv=None):
    """Runs one command and prints its JSON object; exit 0 unless the arguments are wrong."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=".", help="repository root")
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("--plan", required=True)
    prep.add_argument("--range", required=True, dest="commit_range", help="<commit>..<commit>, the milestone's diff")
    prep.add_argument("--out", required=True)
    prep.add_argument("--domains-dir", help="the domain-review skill folder; found beside this script when left out")
    prep.add_argument("--tasks", help="the milestone's task numbers, such as 1,2; every done task when left out")
    prep.add_argument("--parked", help="the numbers of the tasks set aside on a question, such as 2,3")
    commands.add_parser("collect").add_argument("--out", required=True)
    commands.add_parser("check").add_argument("--file", required=True, help="one reviewer's report")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if args.command == "check":
        print(json.dumps(check((root / args.file).resolve()), indent=1))
        return 0
    out = (root / args.out).resolve()
    try:
        if args.command == "prepare":
            tasks = {int(s) for s in args.tasks.split(",")} if args.tasks else None
            parked = {int(s) for s in args.parked.split(",")} if args.parked else set()
            result = prepare(root, (root / args.plan).resolve(), args.commit_range, out,
                             domains_dir(args.domains_dir), tasks, parked)
        else:
            result = collect(out)
    except (OSError, ValueError, KeyError) as error:
        result = {"ok": False, "reason": str(error)}
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
