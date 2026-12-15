#!/usr/bin/env python3
"""Verify a Commonplace v1 export and unpack its seed files into docs/prds/."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

ARTIFACTS = {"ontologyMd": "ONTOLOGY.md", "ubiquitousLanguageMd": "UBIQUITOUS_LANGUAGE.md",
             "prdSeedMd": "PRD-seed.md", "clingoLp": "domain.lp",
             "acceptanceCases": "acceptance-cases.json", "sessionRecapMd": "session-recap.md"}
MANIFEST = "commonplace-manifest.json"
NUMBER = r"(?:0|[1-9][0-9]*)"
PRE = rf"(?:{NUMBER}|[0-9]*[a-zA-Z-][0-9a-zA-Z-]*)"
SEMVER = re.compile(rf"{NUMBER}\.{NUMBER}\.{NUMBER}(?:-{PRE}(?:\.{PRE})*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?")


def validate(package):
    try:
        import rfc8785
    except ImportError:
        raise ValueError("Install the importer dependency with python3 -m pip install rfc8785") from None
    if not isinstance(package, dict) or not isinstance(package.get("manifest"), dict):
        raise ValueError("expected a Spec Package with a manifest")
    manifest = package["manifest"]
    if manifest.get("schemaVersion") != "1":
        raise ValueError("expected Commonplace manifest.schemaVersion 1")
    for field in ("domainName", "modelVersion", "status", "wholeModelHash", "specPackageHash"):
        if not isinstance(manifest.get(field), str) or not manifest[field].strip():
            raise ValueError(f"invalid manifest.{field}")
    if not SEMVER.fullmatch(manifest["modelVersion"]):
        raise ValueError("invalid manifest.modelVersion")
    if manifest["status"] not in ("draft", "reviewed", "annotated", "frozen"):
        raise ValueError("invalid manifest.status")
    if not isinstance(manifest.get("mandatoryCoreComplete"), bool):
        raise ValueError("invalid manifest.mandatoryCoreComplete")
    counts = manifest.get("counts")
    if not isinstance(counts, dict) or not {"terms", "factTypes", "constraints"} <= counts.keys() or not all(
            type(n) is int and n >= 0 for n in counts.values()):
        raise ValueError("invalid manifest.counts")
    for field in ("wholeModelHash", "specPackageHash"):
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", manifest[field]):
            raise ValueError(f"invalid manifest.{field}")
    for key in ARTIFACTS:
        if key != "acceptanceCases" and not isinstance(package.get(key), str):
            raise ValueError(f"expected text for {key}")
    cases = package.get("acceptanceCases")
    if not isinstance(cases, dict) or not isinstance(cases.get("cases"), list) or not all(
            isinstance(case, dict) and isinstance(case.get("id"), str) for case in cases["cases"]):
        raise ValueError("expected an acceptanceCases bundle with case IDs")
    for key in ("wholeModelHash", "domainName", "modelVersion", "schemaVersion"):
        if cases.get(key) != manifest.get(key):
            raise ValueError(f"acceptanceCases.{key} differs from manifest")
    payload = rfc8785.dumps({key: package[key] for key in ARTIFACTS})
    if "sha256:" + hashlib.sha256(payload).hexdigest() != manifest["specPackageHash"]:
        raise ValueError("specPackageHash differs from the six exported artifacts")
    return manifest


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None  # Never forward a bearer token to a redirect target.


def fetch(url, token_env):
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username is not None:
        raise ValueError("use an HTTPS URL without embedded credentials")
    token = os.environ.get(token_env)
    if not token:
        raise ValueError(f"set {token_env} to the Commonplace API token")
    try:
        request = Request(url, headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
        with build_opener(NoRedirect()).open(request, timeout=30) as response:
            return json.load(response)
    except (OSError, ValueError):
        raise ValueError("Commonplace export failed. Check the endpoint, access and JSON format.") from None


def unpack(package, root, slug=None, force=False, dry_run=False):
    manifest = validate(package)
    if slug is None:
        slug = re.sub("[^a-z0-9]+", "-", manifest["domainName"].lower()).strip("-")
    if not re.fullmatch("[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise ValueError("use --slug with a kebab-case name")
    folder = root / "docs/prds" / slug
    if folder.is_symlink() or not folder.resolve().is_relative_to(root.resolve()):
        raise ValueError("unsafe output folder")
    data = {file: package[key] for key, file in ARTIFACTS.items()}
    data[MANIFEST] = manifest
    files = {name: (value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2) + "\n")
             for name, value in data.items()}
    for name in files:
        path = folder / name
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError(f"unsafe output file {name}")
    old = json.loads((folder / MANIFEST).read_text()) if (folder / MANIFEST).exists() else {}
    changed = [name for name, text in files.items()
               if not (folder / name).exists() or (folder / name).read_bytes() != text.encode()]
    for key in ("wholeModelHash", "specPackageHash"):
        print(f"{key} {old.get(key, '(new)')} -> {manifest[key]}")
    print(f"{folder} changed files: {', '.join(changed) or 'none'}")
    if dry_run:
        return folder
    if folder.exists() and not force:
        raise ValueError("folder exists. Review changes and pass --force to update seed files")
    folder.mkdir(parents=True, exist_ok=force)
    with tempfile.TemporaryDirectory(dir=folder) as staging:
        for name in changed:
            (Path(staging) / name).write_bytes(files[name].encode())
        for name in changed:
            (Path(staging) / name).replace(folder / name)
    return folder


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--file", type=Path)
    source.add_argument("--url")
    parser.add_argument("--token-env", default="COMMONPLACE_API_TOKEN")
    parser.add_argument("--slug")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        package = json.loads(args.file.read_bytes()) if args.file else fetch(args.url, args.token_env)
        unpack(package, Path.cwd(), args.slug, args.force, args.dry_run)
    except (ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
