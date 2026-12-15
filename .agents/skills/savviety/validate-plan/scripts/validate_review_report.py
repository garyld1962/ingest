#!/usr/bin/env python3
"""Check a Review Report against references/review-report.md; does not attest evidence truth."""
from __future__ import annotations

import argparse
import re
import sys

from validate_receipt import STAGES, load
from workflow_schema import RECEIPT_VERSIONS, SEVERITIES, receipt_view

OUTCOMES = ("Block", "Needs changes", "Approve")
REPORT_FIELDS = ("id", "stage", "round", "outcome", "inspected", "not_verified", "considered_rejected", "findings")
STRING_LISTS = ("inspected", "not_verified", "considered_rejected", "components",
                "incomplete_reviewers", "skipped_optional_reviewers")


def string_list(value):
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def derived_outcome(severities):
    if "critical" in severities:
        return "Block"
    if "high" in severities:
        return "Needs changes"
    return "Approve"


def severity_seen(finding, rid):
    """The Finding's severity when report rid cited it: the severity before the
    first raise made by a report that cited the Finding after rid did."""
    reports = finding.get("reports")
    raised = finding.get("raised")
    if isinstance(reports, list) and isinstance(raised, list) and rid in reports:
        for step in raised:
            if isinstance(step, dict) and step.get("report") in reports \
                    and reports.index(rid) < reports.index(step["report"]):
                return step.get("from")
    return finding.get("severity")


def validate(report, receipt=None):
    if not isinstance(report, dict):
        return ["report must be a JSON object"]
    errors = [f"missing {field}" for field in REPORT_FIELDS if field not in report]

    receipt = receipt_view(receipt)
    version = report.get("schema_version")
    expected_version = receipt.get("schema_version") if isinstance(receipt, dict) else None
    # Historical Review Reports inherit the enclosing v4 receipt version.
    if version is not None and (type(version) is not int or version not in RECEIPT_VERSIONS):
        errors.append("unsupported Review Report schema_version")
    if expected_version is not None and version != expected_version and not (version is None and expected_version == 4):
        errors.append("Review Report schema_version differs from receipt")
    stage = report.get("stage")
    if "stage" in report and not (isinstance(stage, str) and stage in STAGES):
        errors.append(f"stage {stage!r} is not one of the ten stage names")
    rnd = report.get("round")
    if "round" in report and not (isinstance(rnd, int) and not isinstance(rnd, bool) and rnd > 0):
        errors.append("round must be a positive integer")
    if "id" in report and stage in STAGES and isinstance(rnd, int):
        suffix = f"/{stage.lower().replace(' ', '-')}/r{rnd}"
        run_id = receipt.get("run_id") if isinstance(receipt, dict) else None
        rid = report["id"]
        if not (isinstance(rid, str) and rid.endswith(suffix) and len(rid) > len(suffix)
                and "/" not in rid[:-len(suffix)] and (run_id is None or rid == run_id + suffix)):
            errors.append(f"id must be <run_id>{suffix}" if run_id is None else f"id must be {run_id}{suffix}")

    outcome = report.get("outcome")
    if "outcome" in report and not (isinstance(outcome, str) and outcome in OUTCOMES):
        errors.append(f"outcome {outcome!r} is not one of {list(OUTCOMES)}")
    for field in STRING_LISTS:
        if field in report and not string_list(report[field]):
            errors.append(f"{field} must be a list of strings")

    findings = report.get("findings", [])
    if not (string_list(findings) and all(re.fullmatch(r"F-[0-9]+", f) for f in findings)):
        errors.append("findings must be a list of F-<n> ids")
        findings = []

    claims = report.get("absence_claims", [])
    if not (isinstance(claims, list) and all(
            isinstance(c, dict) and isinstance(c.get("surface"), str) and isinstance(c.get("claim"), str)
            for c in claims)):
        errors.append("absence_claims must be a list of objects with string surface and claim")
        claims = []
    not_verified = report.get("not_verified") if string_list(report.get("not_verified")) else []
    incomplete = report.get("incomplete_reviewers") or any(
        re.fullmatch(r"reviewer .+ gave no report", item) for item in not_verified)
    if incomplete and outcome != "Block":
        errors.append("an incomplete required review must Block")
    if incomplete and isinstance(receipt, dict) and receipt.get("terminal_state") == "Success":
        errors.append("a successful run cannot have an incomplete required review")
    for c in claims:
        if c["surface"] in not_verified:
            errors.append(f"absence claim about {c['surface']!r}, which is listed in not_verified")

    if "dropped_absence_claims" in report:
        dropped = report["dropped_absence_claims"]
        if not (isinstance(dropped, list) and all(
                isinstance(c, dict) and isinstance(c.get("surface"), str) and isinstance(c.get("claim"), str)
                for c in dropped)):
            errors.append("dropped_absence_claims must be a list of objects with string surface and claim")
            dropped = []
        for c in dropped:
            if c["surface"] not in not_verified:
                errors.append(f"dropped absence claim about {c['surface']!r}, which is not listed in not_verified")

    if "grades" in report:
        errors.append("grades are not a field of a Review Report")

    if isinstance(receipt, dict):
        held = {f["id"]: severity_seen(f, report.get("id")) for f in receipt.get("findings", [])
                if isinstance(f, dict) and isinstance(f.get("id"), str)}
        for fid in findings:
            if fid not in held:
                errors.append(f"finding {fid!r} is not in the receipt")
            elif held[fid] not in SEVERITIES:
                errors.append(f"finding {fid!r} has an invalid severity")
        expected = "Block" if incomplete else derived_outcome([held.get(fid) for fid in findings])
        if outcome in OUTCOMES and outcome != expected:
            errors.append(f"outcome {outcome!r} differs from {expected!r}, derived from the cited Findings' severities")
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report")
    parser.add_argument("--receipt", help="Run Receipt holding the cited Findings")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(errors="backslashreplace")
    report, error = load(args.report)
    errors = [error] if error else []
    receipt = None
    if args.receipt:
        receipt, rerror = load(args.receipt)
        if rerror:
            errors.append(rerror)
        elif not isinstance(receipt, dict):
            errors.append(f"{args.receipt} must hold a JSON object")
    if not errors:
        try:
            errors += validate(report, receipt)
        except RecursionError:
            errors.append(f"{args.report} is nested too deeply to check")
    for line in errors:
        print(f"ERROR: {line}")
    if errors:
        return 1
    print(f"PASS: {args.report} matches the Review Report format")
    return 0


if __name__ == "__main__":
    sys.exit(main())
