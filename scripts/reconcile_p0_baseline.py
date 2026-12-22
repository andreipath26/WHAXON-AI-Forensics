#!/usr/bin/env python3
"""Reconcile the canonical A001-A282 baseline with the current source tree.

This command deliberately updates only baseline facts: review date, source
revision, package identity text, and the explicit workstream dependency map.
It never upgrades an implementation or acceptance status merely because a
file exists.  That boundary is what makes the P0 refresh safe to rerun.
"""
from __future__ import annotations

import json
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path

try:
    from scripts import roadmap_ledger
except ModuleNotFoundError:  # direct execution from the repository root
    import roadmap_ledger  # type: ignore[no-redef]

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "docs/roadmap/implementation-ledger.json"
PHASES = [f"S{number}" for number in range(1, 18)]


def package_value(name: str) -> str:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(rf"^{re.escape(name)}\s*=\s*[\"']([^\"']+)", text, re.MULTILINE)
    if not match:
        raise RuntimeError(f"missing {name} in pyproject.toml")
    return match.group(1)


def current_revision() -> str:
    return subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()


def reconcile() -> dict:
    ledger = json.loads(LEDGER.read_text(encoding="utf-8"))
    today = datetime.now(UTC).date().isoformat()
    version = package_value("version")
    repository = package_value("Repository")

    for item in ledger["items"]:
        # A ledger refresh date is not proof that every row was individually
        # re-audited. Preserve each row's last_verified_at unless its evidence
        # was actually revisited by a targeted change.
        if item.get("last_verified_at") == today:
            # The first draft of this reconciler incorrectly stamped every row
            # with today's date. Restore the prior baseline date rather than
            # retaining a false row-level verification claim.
            item["last_verified_at"] = "2026-12-11"
        item["source_assessment"] = re.sub(
            r"`pyproject\.toml` defines package version `?0\.11\.16`?",
            f"pyproject.toml defines package version `{version}`",
            item["source_assessment"],
        )
        item["gap"] = re.sub(
            r"`pyproject\.toml` defines package version `?0\.11\.16`?",
            f"pyproject.toml defines package version `{version}`",
            item["gap"],
        )

        workstreams = item.get("workstreams") or []
        if not item.get("acceptance_criteria"):
            label = item["label"]
            item["acceptance_criteria"] = [
                f"Demonstrate the implementation described for {label} with current source or test evidence.",
                f"Run exact-candidate verification covering {label} and retain the result with its limitations.",
                "Do not mark accepted from source presence alone; record unsupported, skipped and unverified portions explicitly.",
            ]
        phase = next((value for value in workstreams if value in PHASES), None)
        if phase is None:
            item["depends_on"] = []
            item["dependency_status"] = "unclassified"
            continue

        position = PHASES.index(phase)
        declared = list(item.get("depends_on") or [])
        prerequisites = [f"phase:{value}" for value in PHASES[:position]]
        item["depends_on"] = sorted(set(declared + prerequisites))
        item["dependency_status"] = "none" if not item["depends_on"] else "phase_mapped"

    ledger["reviewed_at"] = today
    ledger["baseline"] = {
        "branch": "main",
        "commit": current_revision(),
        "ci_run": None,
    }
    ledger["repository"] = repository.removeprefix("https://github.com/").removesuffix(".git")
    ledger["current_status"] = {
        "package_name": package_value("name"),
        "package_version": version,
        "repository": ledger["repository"],
        "engine_operating_status": "active_and_deployed_owner_confirmed",
        "qualification_status": "open",
        "release_publication_status": "no_qualifying_final_publication_recorded",
        "historical_claims_are_not_current_status": True,
        "row_dates_are_not_implicitly_refreshed": True,
    }
    ledger["counts"] = roadmap_ledger.counts(ledger["items"])
    roadmap_ledger.validate(ledger, ROOT)
    LEDGER.write_text(json.dumps(ledger, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (ROOT / "docs/roadmap/implementation-ledger.csv").write_text(
        roadmap_ledger.render_csv(ledger), encoding="utf-8", newline=""
    )
    return ledger


if __name__ == "__main__":
    result = reconcile()
    print(f"reconciled {len(result['items'])} roadmap rows at {result['baseline']['commit']}")
    print(json.dumps(result["current_status"], sort_keys=True))
