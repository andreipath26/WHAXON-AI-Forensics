#!/usr/bin/env python3
"""Validate and record the exact distributions for a release candidate.

The wheel and source archive do not contain a publisher signature.  This
manifest therefore binds their hashes, distribution metadata, version, and
the source SHA supplied by the CI job into one retained evidence record.
Existing manifests are never silently replaced: a mismatch is a release
failure.
"""
from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import json
import re
import tarfile
import zipfile
from email.parser import Parser
from pathlib import Path
from typing import Any

SCHEMA = "whaxon.release-artifact-manifest.v1"
SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _metadata(raw: bytes, source: str) -> dict[str, str]:
    message = Parser().parsestr(raw.decode("utf-8"))
    name = message.get("Name")
    version = message.get("Version")
    if not name or not version:
        raise ValueError(f"{source}: metadata must contain Name and Version")
    return {"name": name, "version": version}


def _wheel_metadata(path: Path, package: str, version: str) -> dict[str, Any]:
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        metadata_names = [name for name in names if name.endswith(".dist-info/METADATA")]
        wheel_names = [name for name in names if name.endswith(".dist-info/WHEEL")]
        record_names = [name for name in names if name.endswith(".dist-info/RECORD")]
        if len(metadata_names) != 1 or len(wheel_names) != 1 or len(record_names) != 1:
            raise ValueError(f"{path.name}: wheel must contain one METADATA, WHEEL, and RECORD")
        metadata = _metadata(archive.read(metadata_names[0]), path.name)
        if metadata != {"name": package, "version": version}:
            raise ValueError(f"{path.name}: METADATA is {metadata}, expected {package} {version}")
        if not archive.read(wheel_names[0]).strip():
            raise ValueError(f"{path.name}: WHEEL is empty")

        checked = 0
        for row in csv.reader(archive.read(record_names[0]).decode("utf-8").splitlines()):
            if len(row) != 3 or not row[0]:
                raise ValueError(f"{path.name}: malformed RECORD row {row!r}")
            member, digest, size = row
            if member not in names:
                raise ValueError(f"{path.name}: RECORD names missing member {member}")
            payload = archive.read(member)
            if size and int(size) != len(payload):
                raise ValueError(f"{path.name}: RECORD size mismatch for {member}")
            if digest:
                algorithm, encoded = digest.split("=", 1)
                if algorithm != "sha256":
                    raise ValueError(f"{path.name}: unsupported RECORD hash for {member}")
                actual = base64.urlsafe_b64encode(hashlib.sha256(payload).digest()).rstrip(b"=").decode()
                if actual != encoded:
                    raise ValueError(f"{path.name}: RECORD hash mismatch for {member}")
            checked += 1
        return {"metadata": metadata, "record_entries": checked}


def _sdist_metadata(path: Path, package: str, version: str) -> dict[str, Any]:
    with tarfile.open(path, "r:gz") as archive:
        names = archive.getnames()
        pkg_info = [name for name in names if name.endswith("/PKG-INFO")]
        if len(pkg_info) != 1:
            raise ValueError(f"{path.name}: source archive must contain one PKG-INFO")
        member = archive.extractfile(pkg_info[0])
        if member is None:
            raise ValueError(f"{path.name}: cannot read PKG-INFO")
        metadata = _metadata(member.read(), path.name)
        if metadata != {"name": package, "version": version}:
            raise ValueError(f"{path.name}: PKG-INFO is {metadata}, expected {package} {version}")
        root = pkg_info[0].split("/", 1)[0] + "/"
        required = {root + "pyproject.toml", root + "src/whaxon"}
        if root + "pyproject.toml" not in names or not any(name.startswith(root + "src/whaxon/") for name in names):
            raise ValueError(f"{path.name}: source archive is missing pyproject.toml or src/whaxon")
        return {"metadata": metadata, "required_source_prefixes": sorted(required)}


def _load_pyproject(repo_root: Path) -> tuple[str, str]:
    import tomllib

    project = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    return str(project["name"]), str(project["version"])


def verify_artifacts(
    artifact_dir: Path,
    candidate_sha: str,
    package: str,
    version: str,
    manifest_path: Path,
) -> dict[str, Any]:
    if not SHA_RE.fullmatch(candidate_sha):
        raise ValueError("candidate SHA must be the full 40-digit hexadecimal Git SHA")
    artifacts = sorted(
        path for path in artifact_dir.iterdir()
        if path.is_file() and (path.name.endswith(".whl") or path.name.endswith(".tar.gz"))
    ) if artifact_dir.is_dir() else []
    wheels = [path for path in artifacts if path.name.endswith(".whl")]
    sdists = [path for path in artifacts if path.name.endswith(".tar.gz")]
    if len(wheels) != 1 or len(sdists) != 1:
        raise ValueError(f"expected exactly one wheel and one sdist in {artifact_dir}")
    normalized = package.replace("-", "_")
    expected_prefix = f"{normalized}-{version}"
    if any(not path.name.startswith(expected_prefix) for path in artifacts):
        raise ValueError(f"artifact filename is not bound to {package} {version}")
    wheel_info = _wheel_metadata(wheels[0], package, version)
    sdist_info = _sdist_metadata(sdists[0], package, version)
    inventory = [
        {"filename": path.name, "size_bytes": path.stat().st_size, "sha256": sha256(path)}
        for path in artifacts
    ]
    manifest: dict[str, Any] = {
        "schema_version": SCHEMA,
        "candidate": {"commit_sha": candidate_sha, "package": package, "version": version},
        "artifacts": inventory,
        "metadata": {"wheel": wheel_info, "sdist": sdist_info},
    }
    if manifest_path.exists():
        existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        if existing != manifest:
            raise ValueError(f"existing artifact manifest does not match the exact candidate: {manifest_path}")
    else:
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument("--candidate-sha", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--package", default=None)
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args(argv)
    package, source_version = _load_pyproject(args.repo_root.resolve())
    if args.package and args.package != package:
        raise SystemExit(f"--package {args.package!r} does not match pyproject.toml {package!r}")
    if args.version != source_version:
        raise SystemExit(f"--version {args.version!r} does not match pyproject.toml {source_version!r}")
    try:
        manifest = verify_artifacts(args.artifact_dir.resolve(), args.candidate_sha, package, args.version, args.manifest.resolve())
    except (OSError, ValueError, json.JSONDecodeError, tarfile.TarError, zipfile.BadZipFile) as exc:
        raise SystemExit(f"release artifact verification failed: {exc}") from exc
    print(json.dumps(manifest, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
