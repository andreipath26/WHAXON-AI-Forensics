#!/usr/bin/env python3
"""Run the bounded, offline G07 backup/restore controlled-lab qualification.

This lab uses only a temporary SQLite state directory and synthetic workflow
plans. It never contacts a target, provider, package index, or network service.
The report is deliberately fail-closed: a single failed check makes the
command exit non-zero and records the failure in the JSON evidence bundle.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
import time
import tomllib
from pathlib import Path

from whaxon.core import Core, state_snapshot
from whaxon.core.state_snapshot import (
    create_offline_snapshot,
    restore_offline_snapshot,
    verify_offline_snapshot,
)
from whaxon.core.workflow import WorkflowPlan, WorkflowTask


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _plan(core: Core, mission_id: str, plan_id: str) -> None:
    core.create_mission(mission_id, f"G07 synthetic controlled-lab {mission_id}")
    core.save_workflow_plan(
        plan_id,
        WorkflowPlan(mission_id, (WorkflowTask(f"task-{plan_id}", "unsupported.fixture", "192.0.2.10"),)),
    )


def _check(checks: list[dict], check_id: str, passed: bool, detail: str) -> None:
    checks.append({"id": check_id, "status": "passed" if passed else "failed", "detail": detail})
    if not passed:
        raise AssertionError(f"{check_id}: {detail}")


def _run_lab(*, candidate_sha: str, version: str) -> dict:
    checks: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="whaxon-g07-backup-restore-") as temporary:
        root = Path(temporary)
        source_dir = root / "source-state"
        snapshot_dir = root / "snapshot"
        restored_dir = root / "restored-state"
        interrupted_dir = root / "interrupted-state"

        source = Core(source_dir)
        _plan(source, "mission-queued", "plan-queued")
        _plan(source, "mission-stale", "plan-stale")
        stale = source.enqueue_workflow_run("plan-stale")
        queued = source.enqueue_workflow_run("plan-queued")
        stale_claim = source.workflow_requests.claim("controlled-lab-worker")
        _check(checks, "source_queue_seed", stale_claim is not None, "queued and claimed synthetic requests created")
        with source.store._conn() as conn:
            conn.execute(
                "UPDATE workflow_run_requests SET heartbeat_at=? WHERE id=?",
                (time.time() - 600, stale["id"]),
            )

        evidence = source_dir / "evidence" / "synthetic-fixture.txt"
        evidence.parent.mkdir(parents=True, exist_ok=True)
        evidence.write_text("controlled-lab evidence; no external target\n", encoding="utf-8")

        backup = create_offline_snapshot(source_dir, snapshot_dir)
        manifest_digest = _sha256(snapshot_dir / "e5-snapshot-manifest.json")
        verified = verify_offline_snapshot(
            snapshot_dir,
            expected_manifest_sha256=manifest_digest,
        )
        _check(
            checks,
            "external_manifest_anchor",
            verified["external_anchor_verified"] is True,
            "snapshot verified against independently retained manifest digest",
        )
        _check(
            checks,
            "standalone_snapshot",
            backup["files_verified"] is True and not any(snapshot_dir.glob("whaxon.db-*")),
            "snapshot contains a verified standalone database without SQLite sidecars",
        )

        original_copy = state_snapshot._copy_verified_file

        def interrupted_copy(source_path: Path, target: Path, *args, **kwargs) -> None:
            original_copy(source_path, target, *args, **kwargs)
            if kwargs.get("display_name") == "evidence/synthetic-fixture.txt":
                raise RuntimeError("synthetic interruption after first restored file")

        state_snapshot._copy_verified_file = interrupted_copy
        try:
            try:
                restore_offline_snapshot(snapshot_dir, interrupted_dir, expected_manifest_sha256=manifest_digest)
            except RuntimeError as exc:
                interrupted_detail = str(exc)
            else:
                interrupted_detail = "restore unexpectedly completed"
        finally:
            state_snapshot._copy_verified_file = original_copy
        leftovers = list(root.glob(".whaxon-e5-restore-*"))
        _check(
            checks,
            "interruption_cleanup",
            "synthetic interruption" in interrupted_detail
            and not interrupted_dir.exists()
            and not leftovers,
            "interrupted restore removed its staging directory and published no partial destination",
        )

        restore_offline_snapshot(
            snapshot_dir,
            restored_dir,
            expected_manifest_sha256=manifest_digest,
        )
        restored_core = Core(restored_dir)
        restored_stale = restored_core.workflow_run_request(stale["id"])
        reconciled = restored_core.workflow_requests.reconcile_stale(older_than_s=60)
        restored_queued = restored_core.workflow_run_request(queued["id"])
        claim_after_restore = restored_core.workflow_requests.claim("restarted-controlled-lab-worker")
        _check(
            checks,
            "queue_reconciliation",
            reconciled == 1
            and restored_stale["status"] == "running"
            and restored_core.workflow_run_request(stale["id"])["status"] == "uncertain"
            and restored_queued["status"] == "queued"
            and claim_after_restore is not None
            and claim_after_restore["id"] == queued["id"],
            "stale lease became uncertain while the independent queued request remained claimable",
        )
        _check(
            checks,
            "identity_preservation",
            restored_core.workflow_run_request(queued["id"])["plan_digest"] == queued["plan_digest"]
            and restored_core.store.verify_workflow_plan_integrity("plan-queued")["digest"] == queued["plan_digest"]
            and (restored_dir / "evidence" / "synthetic-fixture.txt").read_text(encoding="utf-8")
            == evidence.read_text(encoding="utf-8"),
            "queue identity, plan digest, and synthetic evidence survived restore",
        )
        _check(
            checks,
            "private_restore_permissions",
            (restored_dir / "whaxon.db").stat().st_mode & 0o777 == 0o600
            and (restored_dir / "evidence").stat().st_mode & 0o777 == 0o700
            and (restored_dir / "evidence" / "synthetic-fixture.txt").stat().st_mode & 0o777 == 0o600,
            "restored state remains operator-private",
        )

    return {
        "schema_version": "whaxon.g07.backup-restore-controlled-lab.v1",
        "gate": "G07",
        "qualification": "backup_restore_controlled_lab",
        "candidate": {"commit_sha": candidate_sha, "version": version},
        "target_policy": {"external_targets": False, "network_access": False, "fixture_cidr": "192.0.2.0/24"},
        "checks": checks,
        "result": "passed" if all(item["status"] == "passed" for item in checks) else "failed",
    }


def run_lab(*, candidate_sha: str, version: str) -> dict:
    """Run the lab with an ephemeral operator key when one is not supplied."""
    configured = os.environ.get("WHAXON_SENSITIVE_VAULT_KEY_FILE")
    if configured:
        return _run_lab(candidate_sha=candidate_sha, version=version)
    with tempfile.TemporaryDirectory(prefix="whaxon-g07-vault-") as temporary:
        key_file = Path(temporary) / "sensitive-vault.key"
        key_file.write_bytes(os.urandom(32))
        key_file.chmod(0o400)
        os.environ["WHAXON_SENSITIVE_VAULT_KEY_FILE"] = str(key_file)
        try:
            return _run_lab(candidate_sha=candidate_sha, version=version)
        finally:
            os.environ.pop("WHAXON_SENSITIVE_VAULT_KEY_FILE", None)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--candidate-sha", default=os.environ.get("GITHUB_SHA", "unknown"))
    parser.add_argument("--version", default=None)
    args = parser.parse_args(argv)
    version = args.version or tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    try:
        report = run_lab(candidate_sha=args.candidate_sha, version=version)
    except Exception as exc:
        report = {
            "schema_version": "whaxon.g07.backup-restore-controlled-lab.v1",
            "gate": "G07",
            "qualification": "backup_restore_controlled_lab",
            "candidate": {"commit_sha": args.candidate_sha, "version": version},
            "target_policy": {"external_targets": False, "network_access": False},
            "checks": [],
            "result": "failed",
            "error": f"{type(exc).__name__}: {exc}",
        }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["result"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
