"""Wire formats shared by the Orchestrator and its offline readers.

Normalize copies only. Digests, plan hashes and signatures always refer to
the original bytes on disk.
"""
from copy import deepcopy

VERSION = 5
RECEIPT_VERSIONS = (4, VERSION)
SEVERITIES = ("critical", "high", "medium", "low")
LEGACY_SEVERITIES = {"major": "high", "minor": "medium", "nit": "low"}
LEGACY_PROOFS = {"fail-first test": "regression_test", "break-it check": "mutation_proof"}


def severity(value, version):
    if isinstance(value, str) and type(version) is int and 1 <= version <= 4:
        return LEGACY_SEVERITIES.get(value, value)
    return value


def valid_judged_severity(value, version):
    # A v4 Triage Judge could reject a claim without assigning a grade.
    return value in SEVERITIES or (version == 4 and value == "none")


def proof(value):
    return LEGACY_PROOFS.get(value, value) if isinstance(value, str) else value


def receipt_view(receipt):
    """Translate a v4 receipt without changing its identity or its caller's data."""
    if not isinstance(receipt, dict) or receipt.get("schema_version") != 4:
        return receipt
    view = deepcopy(receipt)
    for old, new in (("undisposed", "pending_decisions"), ("parked", "incomplete_tasks")):
        if old in view:
            view[new] = view.pop(old)
    findings = view.get("findings")
    for finding in findings if isinstance(findings, list) else []:
        if not isinstance(finding, dict):
            continue
        raised = finding.get("raised")
        for step in raised if isinstance(raised, list) else []:
            if isinstance(step, dict) and "from" in step:
                step["from"] = severity(step["from"], 4)
        for entry in (finding, finding.get("judged")):
            if isinstance(entry, dict) and "severity" in entry:
                entry["severity"] = severity(entry["severity"], 4)
    return view


def read_receipt(receipt):
    """Readers that don't run the full validator still enforce the severity scale."""
    view = receipt_view(receipt)
    if not isinstance(view, dict):
        raise ValueError("expected a receipt object")
    version = view.get("schema_version", VERSION)
    if type(version) is not int or version not in RECEIPT_VERSIONS:
        raise ValueError(f"unsupported receipt schema_version {version!r}")
    for finding in view.get("findings") or []:
        if not isinstance(finding, dict) or finding.get("severity") not in SEVERITIES:
            raise ValueError("invalid Finding severity")
        judged = finding.get("judged")
        if isinstance(judged, dict) and "severity" in judged and not valid_judged_severity(judged["severity"], version):
            raise ValueError("invalid judged severity")
        for step in finding.get("raised", []):
            if not isinstance(step, dict) or step.get("from") not in SEVERITIES:
                raise ValueError("invalid raised severity")
    return view


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def read_rounds(rounds, version):
    """Read a freshly parsed Sign-off Record in memory, never rewriting a signed round."""
    for entry in rounds:
        signature = entry.get("signature")
        if version == 4 and isinstance(signature, dict) and "parked" in signature:
            signature["incomplete_tasks"] = signature.pop("parked")
        for finding in entry.get("added", []):
            level = severity(finding.get("severity"), version)
            if level not in SEVERITIES:
                raise ValueError("invalid added Finding severity")
            finding["severity"] = level
        for choice in entry.get("decisions", []):
            if version == 4 and choice.get("decision") == "accept":
                choice["decision"] = "waive"
            if choice.get("decision") not in ("waive", "fix", "dismiss"):
                raise ValueError("invalid decision")
            if not all(nonempty(choice.get(field)) for field in ("by", "reason")):
                raise ValueError("decision needs an author and reason")
            if not isinstance(choice.get("ids"), list) or not choice["ids"] or not all(map(nonempty, choice["ids"])):
                raise ValueError("decision needs Finding ids")
    return rounds
