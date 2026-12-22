"""Validate the canonical roadmap inventory and generate its CSV projection.

A ledger status is an inventory assessment, not an acceptance determination.
Historical crosswalk references are retained for provenance but cannot serve
as current source/test evidence.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import subprocess
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RELATIVE_LEDGER = Path("docs/roadmap/implementation-ledger.json")
FIELDS = (
    "id", "label", "domain", "implementation_status", "acceptance_status",
    "crosswalk_status", "evidence_paths", "historical_references",
    "source_assessment", "gap", "acceptance_criteria", "workstreams",
    "depends_on", "dependency_status", "owner", "last_verified_at", "active_work",
)
CURRENT_KINDS = {"source_or_test_path", "crosswalk_path_reference"}
HISTORICAL_KIND = "historical_crosswalk_reference"


def counts(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "items": len(items),
        "implementation_status": dict(sorted(Counter(
            item["implementation_status"] for item in items
        ).items())),
        "acceptance_status": dict(sorted(Counter(
            item["acceptance_status"] for item in items
        ).items())),
    }


def validate(ledger: dict[str, Any], root: Path) -> None:
    items = ledger["items"]
    expected_ids = [f"A{number:03d}" for number in range(1, 283)]
    if [item["id"] for item in items] != expected_ids:
        raise ValueError("ledger must contain A001-A282, exactly once and in order")
    if ledger["counts"] != counts(items):
        raise ValueError("ledger summary counts do not match rows")
    reviewed_at = date.fromisoformat(ledger["reviewed_at"])
    baseline_commit = ledger.get("baseline", {}).get("commit")
    if baseline_commit and (root / ".git").exists():
        result = subprocess.run(
            ["git", "cat-file", "-e", f"{baseline_commit}^{{commit}}"],
            cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        )
        if result.returncode:
            raise ValueError("baseline commit does not exist")

    package = root / "pyproject.toml"
    if package.exists() and ledger.get("current_status"):
        text = package.read_text(encoding="utf-8")
        version_match = re.search(r'^version\s*=\s*["\']([^"\']+)', text, re.M)
        repository_match = re.search(r'^Repository\s*=\s*["\']([^"\']+)', text, re.M)
        current = ledger["current_status"]
        if version_match and current.get("package_version") != version_match.group(1):
            raise ValueError("ledger package version disagrees with pyproject.toml")
        if repository_match and current.get("repository") != repository_match.group(1).removeprefix("https://github.com/").removesuffix(".git"):
            raise ValueError("ledger repository disagrees with pyproject.toml")

    valid_phases = {f"phase:S{number}" for number in range(1, 18)}
    valid_ids = {f"A{number:03d}" for number in range(1, 283)}
    for item in items:
        identifier = item["id"]
        if item["implementation_status"] not in ledger["status_definitions"]:
            raise ValueError(f"{identifier}: invalid implementation status")
        if item["acceptance_status"] not in ledger["acceptance_status_definitions"]:
            raise ValueError(f"{identifier}: invalid acceptance status")
        for field in ("label", "domain", "source_assessment", "gap"):
            if not isinstance(item[field], str) or not item[field].strip():
                raise ValueError(f"{identifier}: missing {field}")
        dependency_status = item.get("dependency_status")
        if dependency_status not in {"none", "phase_mapped", "explicit", "unclassified"}:
            raise ValueError(f"{identifier}: invalid dependency status")
        if dependency_status == "unclassified":
            raise ValueError(f"{identifier}: dependency mapping is incomplete")
        if dependency_status == "none" and item.get("depends_on"):
            raise ValueError(f"{identifier}: none dependency status has edges")
        if dependency_status == "phase_mapped" and not item.get("depends_on"):
            raise ValueError(f"{identifier}: phase-mapped dependency has no edges")
        dependencies = item.get("depends_on") or []
        if len(dependencies) != len(set(dependencies)):
            raise ValueError(f"{identifier}: duplicate dependency")
        if identifier in dependencies:
            raise ValueError(f"{identifier}: self dependency")
        invalid = [dependency for dependency in dependencies if dependency not in valid_ids | valid_phases]
        if invalid:
            raise ValueError(f"{identifier}: invalid dependency reference {invalid[0]}")
        verified = item.get("last_verified_at")
        if verified and date.fromisoformat(verified) > reviewed_at:
            raise ValueError(f"{identifier}: verification date is after ledger review date")
        for evidence in item["evidence"]:
            path = Path(evidence["path"])
            kind = evidence["kind"]
            if path.is_absolute() or ".." in path.parts:
                raise ValueError(f"{identifier}: non-repository evidence path {path}")
            if kind in CURRENT_KINDS:
                resolved = (root / path).resolve()
                if not resolved.is_relative_to(root.resolve()) or not resolved.exists():
                    raise ValueError(f"{identifier}: current evidence missing: {path}")
            elif kind != HISTORICAL_KIND:
                raise ValueError(f"{identifier}: unknown evidence kind {kind}")
        if item["acceptance_status"] == "accepted":
            # Never derive acceptance merely from a path or a green adjacent test.
            acceptance = item.get("acceptance_evidence")
            required = ("candidate_sha", "run_url", "assertions", "limitations", "reviewer")
            if not isinstance(acceptance, dict) or not all(acceptance.get(k) for k in required):
                raise ValueError(f"{identifier}: explicit acceptance evidence required")


def render_csv(ledger: dict[str, Any]) -> str:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    for item in ledger["items"]:
        row = {field: item.get(field) for field in FIELDS}
        row["evidence_paths"] = ";".join(
            e["path"] for e in item["evidence"] if e["kind"] in CURRENT_KINDS
        )
        row["historical_references"] = ";".join(
            e["path"] for e in item["evidence"] if e["kind"] == HISTORICAL_KIND
        )
        row["acceptance_criteria"] = json.dumps(item["acceptance_criteria"], ensure_ascii=False)
        for field in ("workstreams", "depends_on", "active_work"):
            row[field] = ";".join(item.get(field) or [])
        writer.writerow(row)
    return output.getvalue()


def synchronize(root: Path = ROOT, *, write: bool = False) -> None:
    source = root / RELATIVE_LEDGER
    ledger = json.loads(source.read_text(encoding="utf-8"))
    validate(ledger, root)
    target = source.with_suffix(".csv")
    expected = render_csv(ledger)
    if write:
        target.write_text(expected, encoding="utf-8", newline="")
    elif not target.exists() or target.read_bytes() != expected.encode("utf-8"):
        raise ValueError("CSV drift: run python -m scripts.roadmap_ledger --write")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="regenerate CSV from canonical JSON")
    args = parser.parse_args()
    try:
        synchronize(write=args.write)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(1, f"Roadmap ledger invalid: {exc}\n")
    print("Roadmap ledger and CSV projection are consistent.")


if __name__ == "__main__":
    main()
