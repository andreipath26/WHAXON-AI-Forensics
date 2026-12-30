#!/usr/bin/env python3
"""Aggregate exact-candidate evidence for production qualification.

The command is deliberately fail-closed. It validates package metadata and
artifacts locally, merges retained JSON evidence for coverage/install/upgrade/
rollback, writes a deterministic report, and exits non-zero unless every row in
the manifest is passed. It never treats source declarations as execution proof.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tarfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

try:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.verify_release_artifacts import verify_artifacts as _verify_artifacts
except ModuleNotFoundError:  # pragma: no cover - direct script execution
    from verify_release_artifacts import verify_artifacts as _verify_artifacts  # type: ignore[no-redef]

DEFAULT_MANIFEST = Path(__file__).resolve().parents[1] / "docs" / "PRODUCTION_QUALIFICATION_MANIFEST.json"
HEX_SHA = re.compile(r"^[0-9a-fA-F]{40}$")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value


def load_manifest(path: Path) -> dict[str, Any]:
    manifest = read_json(path)
    if not isinstance(manifest.get("categories"), list):
        raise ValueError("manifest categories must be a list")
    return manifest


def required_checks(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for category in manifest["categories"]:
        if not isinstance(category, dict) or not isinstance(category.get("checks"), list):
            raise ValueError("manifest contains an invalid category")
        category_id = category.get("id")
        if not isinstance(category_id, str):
            raise ValueError("manifest category id must be a string")
        for check in category["checks"]:
            if not isinstance(check, dict) or not isinstance(check.get("id"), str):
                raise ValueError("manifest contains an invalid check")
            check_id = check["id"]
            if check_id in result:
                raise ValueError(f"duplicate manifest check id: {check_id}")
            result[check_id] = {"category": category_id, "title": check.get("title", check_id)}
    return result


def candidate_from_pyproject(repo_root: Path) -> tuple[str, str]:
    import tomllib

    data = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))
    project = data.get("project", {})
    name = project.get("name")
    version = project.get("version")
    if not isinstance(name, str) or not name:
        raise ValueError("pyproject.toml has no project.name")
    if not isinstance(version, str) or not version:
        raise ValueError("pyproject.toml has no project.version")
    return name, version


def discover_evidence(directory: Path) -> tuple[list[dict[str, Any]], list[str]]:
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    if not directory.is_dir():
        # A missing evidence directory is represented by blocked manifest rows;
        # it is not itself a malformed evidence record.
        return records, []
    for path in sorted(directory.rglob("*.json")):
        try:
            record = read_json(path)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            errors.append(f"{path}: {type(exc).__name__}: {exc}")
            continue
        record["_source"] = str(path)
        records.append(record)
    return records, errors


def evidence_rows(records: list[dict[str, Any]]) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    rows: dict[str, list[dict[str, Any]]] = {}
    errors: list[str] = []
    for record in records:
        checks = record.get("checks")
        if not isinstance(checks, list):
            continue
        for check in checks:
            if not isinstance(check, dict) or not isinstance(check.get("id"), str):
                errors.append(f"{record.get('_source', '<unknown>')}: invalid check row")
                continue
            status = check.get("status")
            if status not in {"passed", "failed", "blocked"}:
                errors.append(f"{record.get('_source', '<unknown>')}: invalid status for {check['id']}")
                continue
            check_id = check["id"]
            manual_review = (
                check_id in {"operator_release_authorization"}
                or check_id in {f"engine_E{i}" for i in range(1, 10)}
                or check_id in {f"ui_D{i}" for i in range(1, 7)}
            )
            if manual_review and status == "passed":
                fields = (
                    ("approved_by", "approval_reference", "approved_at")
                    if check_id == "operator_release_authorization" else
                    ("reviewed_by", "proof", "reviewed_at")
                )
                if any(
                    not isinstance(check.get(key), str) or not check[key].strip()
                    for key in fields
                ):
                    errors.append(
                        f"{record.get('_source', '<unknown>')}: "
                        f"{check_id} requires exact-candidate reviewer/approval proof"
                    )
                    continue
            row = dict(check)
            row["_source"] = record.get("_source", "<unknown>")
            rows.setdefault(check["id"], []).append(row)
    return rows, errors


def identity_errors(records: list[dict[str, Any]], sha: str, version: str) -> list[str]:
    errors: list[str] = []
    for record in records:
        identity = record.get("candidate")
        if not isinstance(identity, dict):
            errors.append(f"{record.get('_source', '<unknown>')}: missing candidate identity")
            continue
        commit = identity.get("commit_sha")
        if not isinstance(commit, str) or commit.lower() != sha.lower():
            errors.append(f"{record['_source']}: candidate commit does not match {sha}")
        if identity.get("version") != version:
            errors.append(f"{record['_source']}: candidate version does not match {version}")
    return errors


def artifact_evidence(repo_root: Path, package_name: str, version: str, artifact_dir: Path) -> tuple[list[dict[str, Any]], list[str]]:
    artifacts = sorted(
        path for path in artifact_dir.iterdir()
        if path.is_file() and (path.name.endswith(".whl") or path.name.endswith(".tar.gz"))
    ) if artifact_dir.is_dir() else []
    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    if not artifacts:
        return rows, [f"no wheel or sdist artifacts found in {artifact_dir}"]
    normalized_name = package_name.replace("-", "_")
    for path in artifacts:
        if path.name.endswith(".whl"):
            try:
                with zipfile.ZipFile(path) as archive:
                    metadata = next(
                        name for name in archive.namelist()
                        if name.endswith(".dist-info/METADATA")
                    )
                    text = archive.read(metadata).decode("utf-8")
                if f"Name: {package_name}\n" not in text or f"Version: {version}\n" not in text:
                    errors.append(f"{path.name}: wheel METADATA does not match {package_name} {version}")
            except (OSError, KeyError, zipfile.BadZipFile, UnicodeDecodeError) as exc:
                errors.append(f"{path.name}: cannot inspect wheel metadata ({type(exc).__name__})")
        else:
            try:
                with tarfile.open(path, "r:gz") as archive:
                    names = archive.getnames()
                    metadata_name = next(name for name in names if name.endswith("/PKG-INFO"))
                    member = archive.extractfile(metadata_name)
                    text = member.read().decode("utf-8") if member else ""
                if f"Name: {package_name}\n" not in text or f"Version: {version}\n" not in text:
                    errors.append(f"{path.name}: sdist PKG-INFO does not match {package_name} {version}")
            except (OSError, KeyError, tarfile.TarError, UnicodeDecodeError, StopIteration) as exc:
                errors.append(f"{path.name}: cannot inspect sdist metadata ({type(exc).__name__})")
        expected_name = (
            f"{normalized_name}-{version}.tar.gz"
            if path.name.endswith(".tar.gz")
            else f"{normalized_name}-{version}-"
        )
        if not path.name.startswith(expected_name):
            errors.append(f"{path.name}: filename is not bound to {package_name} {version}")
    inventory = [{"filename": path.name, "size_bytes": path.stat().st_size, "sha256": sha256(path)} for path in artifacts]
    detail = {"artifacts": inventory, "artifact_dir": str(artifact_dir)}
    status = "failed" if errors else "passed"
    metadata_errors: list[str] = []
    try:
        import tomllib
        project = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        scripts = project.get("scripts", {})
        missing_scripts = sorted({"whaxon", "whaxon-tui", "whaxon-gui"} - set(scripts))
        if missing_scripts:
            metadata_errors.append(f"missing console entry points: {', '.join(missing_scripts)}")
        if not isinstance(project.get("requires-python"), str) or not project["requires-python"].strip():
            metadata_errors.append("requires-python is missing")
    except (OSError, KeyError, TypeError, ValueError, UnicodeDecodeError) as exc:
        metadata_errors.append(f"cannot validate package metadata ({type(exc).__name__})")
    metadata_status = "failed" if metadata_errors else "passed"
    rows.extend([
        {"id": "artifact_inventory", "status": status, "evidence": [str(artifact_dir)], "details": detail},
        {"id": "artifact_hashes", "status": status, "evidence": [str(artifact_dir)], "details": detail},
        {"id": "artifact_metadata", "status": status, "evidence": [str(artifact_dir)], "details": detail},
        {"id": "artifact_candidate", "status": status, "evidence": [str(artifact_dir)], "details": detail},
        {"id": "package_metadata", "status": metadata_status, "evidence": [str(repo_root / "pyproject.toml")], "details": {"name": package_name, "version": version, "errors": metadata_errors}},
        {"id": "package_version", "status": status, "evidence": [str(artifact_dir)], "details": {"name": package_name, "version": version}},
        {"id": "package_entry_points", "status": metadata_status, "evidence": [str(repo_root / "pyproject.toml")], "details": {"source": "pyproject.toml", "errors": metadata_errors}},
    ])
    return rows, errors


def validate(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    repo_root = args.repo_root.resolve()
    manifest = load_manifest(args.manifest.resolve())
    required = required_checks(manifest)
    package_name, version = candidate_from_pyproject(repo_root)
    candidate_sha = args.candidate_sha
    if not candidate_sha:
        raise ValueError("--candidate-sha is required for exact-candidate validation")
    if not HEX_SHA.fullmatch(candidate_sha):
        raise ValueError("--candidate-sha must be the full 40-digit hexadecimal Git SHA")
    if args.version and args.version != version:
        raise ValueError(f"--version {args.version} does not match pyproject.toml version {version}")
    records, parse_errors = discover_evidence(args.evidence_dir.resolve())
    rows, row_errors = evidence_rows(records)
    identity_errors_found = identity_errors(records, candidate_sha, version)
    generated, artifact_errors = artifact_evidence(repo_root, package_name, version, args.artifact_dir.resolve())
    if args.artifact_manifest:
        try:
            _verify_artifacts(
                args.artifact_dir.resolve(),
                candidate_sha,
                package_name,
                version,
                args.artifact_manifest.resolve(),
            )
        except (OSError, ValueError, json.JSONDecodeError, tarfile.TarError, zipfile.BadZipFile) as exc:
            artifact_errors.append(f"candidate artifact manifest: {exc}")
    else:
        artifact_errors.append("candidate artifact manifest is required for exact-candidate validation")
    for row in generated:
        rows.setdefault(row["id"], []).append(row)
    checks: list[dict[str, Any]] = []
    for check_id, definition in required.items():
        candidates = rows.get(check_id, [])
        statuses = {row["status"] for row in candidates}
        if len(statuses) > 1:
            status = "failed"
            reason = "conflicting evidence statuses"
        elif candidates:
            status = next(iter(statuses))
            reason = None
        else:
            status = "blocked"
            reason = "no retained evidence row"
        if check_id.startswith("artifact_") or check_id.startswith("package_"):
            if artifact_errors:
                status = "failed"
                reason = "; ".join(artifact_errors)
        checks.append({
            "id": check_id, "category": definition["category"], "title": definition["title"],
            "status": status, "reason": reason,
            "evidence": sorted({str(row.get("_source", row.get("evidence", ""))) for row in candidates}),
        })
    structural_errors = parse_errors + row_errors + identity_errors_found
    if not args.artifact_manifest:
        structural_errors.append("candidate artifact manifest is required for exact-candidate validation")
    if structural_errors:
        checks.append({"id": "evidence_integrity", "category": "coverage", "title": "Evidence is structurally valid and candidate-bound", "status": "failed", "reason": "; ".join(structural_errors), "evidence": []})
    failed = [check for check in checks if check["status"] == "failed"]
    blocked = [check for check in checks if check["status"] == "blocked"]
    report: dict[str, Any] = {
        "schema_version": "whaxon.production-qualification.report.v1",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "candidate": {"commit_sha": candidate_sha, "package": package_name, "version": version},
        "manifest": str(args.manifest.resolve()),
        "evidence_directory": str(args.evidence_dir.resolve()),
        "artifact_directory": str(args.artifact_dir.resolve()),
        "checks": checks,
        "summary": {"total": len(checks), "passed": len(checks) - len(failed) - len(blocked), "failed": len(failed), "blocked": len(blocked)},
        "decision": "QUALIFIED" if not failed and not blocked and not structural_errors else "HOLD",
        "limitations": manifest.get("limitations", []),
    }
    return report, 0 if report["decision"] == "QUALIFIED" or args.allow_missing else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Aggregate exact-candidate production qualification evidence.")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--evidence-dir", type=Path, default=Path("artifacts/production-qualification/evidence"))
    parser.add_argument("--artifact-dir", type=Path, default=Path("dist"))
    parser.add_argument("--candidate-sha", help="full or abbreviated candidate Git SHA")
    parser.add_argument("--version", help="candidate package version; defaults to pyproject.toml")
    parser.add_argument("--artifact-manifest", type=Path, help="candidate-bound artifact manifest")
    parser.add_argument("--output", type=Path, default=Path("artifacts/production-qualification/report.json"))
    parser.add_argument("--allow-missing", action="store_true", help="inventory mode; still reports HOLD and never qualifies")
    args = parser.parse_args(argv)
    try:
        report, exit_code = validate(args)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"production qualification: ERROR: {exc}", file=sys.stderr)
        return 2
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    digest = sha256(output)
    output.with_suffix(output.suffix + ".sha256").write_text(f"{digest}  {output.name}\n", encoding="ascii")
    print(f"production qualification: {report['decision']} ({report['summary']})")
    print(f"report: {output}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
