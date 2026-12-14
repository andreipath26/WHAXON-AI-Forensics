"""Sensitive Wapiti artifacts and update-path configuration."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def update_directory() -> str:
    """Resolve the operator-configured Wappalyzer data directory fail-closed."""
    configured = os.environ.get("WHAXON_WAPITI_DATA_DIR", "")
    if not configured or not Path(configured).is_absolute():
        raise RuntimeError("Wapiti updater requires an absolute WHAXON_WAPITI_DATA_DIR")
    path = Path(configured)
    try:
        metadata = path.stat(follow_symlinks=False)
    except OSError as exc:
        raise RuntimeError("Wapiti data directory is unavailable") from exc
    if (not path.is_dir() or path.is_symlink() or metadata.st_uid != os.getuid()
            or metadata.st_mode & 0o022):
        raise RuntimeError("Wapiti data directory must be a non-symlink directory owned by the service account and not group/world writable")
    return str(path)


def cookie_output_handler(store, task, manifest, job_id: str):
    """Encrypt Wapiti-getcookie's private output before the runner deletes it."""
    def capture(raw: bytes) -> dict[str, Any]:
        if not isinstance(raw, bytes) or not raw or len(raw) > 4 * 1024 * 1024:
            raise RuntimeError("Wapiti cookie output is empty or exceeds 4 MiB")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise RuntimeError("Wapiti cookie output is not valid UTF-8 JSON") from exc
        if not isinstance(payload, (dict, list)):
            raise RuntimeError("Wapiti cookie output has an unsupported structure")
        attempt_id = getattr(task, "_attempt_id", None)
        if not isinstance(attempt_id, str):
            raise RuntimeError("Wapiti cookie output has no matching sealed attempt context")
        attempt = store.workflow_attempt_context(attempt_id)
        if (not isinstance(attempt, dict) or attempt.get("attempt_id") != attempt_id
                or attempt.get("task_id") != task.id or attempt.get("target") != task.target):
            raise RuntimeError("Wapiti cookie output has no matching sealed attempt context")
        from .sensitive_vault import SensitiveEvidenceVault
        vault = SensitiveEvidenceVault(store.path.parent / "sensitive-evidence")
        artifact = vault.store(
            raw, job_id=job_id, plan_id=attempt["plan_id"], task_id=attempt["task_id"],
            attempt_id=attempt_id, target=attempt["target"], purpose="wapiti-cookie-jar",
            provider_id=manifest.provider_id, provider_version=manifest.provider_version,
            manifest_fingerprint=manifest.fingerprint,
        )
        context = {
            "job_id": job_id, "plan_id": attempt["plan_id"], "task_id": task.id,
            "task_key": attempt.get("task_key"), "attempt_id": attempt_id,
            "target": attempt["target"], "capability_id": task.capability_id,
            "purpose": "wapiti-cookie-jar", "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
            "manifest_fingerprint": manifest.fingerprint,
        }
        store.add_evidence(
            job_id, "sensitive_evidence", artifact["artifact_id"], path=artifact["path"],
            note=json.dumps({"artifact": artifact, "context": context},
                            sort_keys=True, separators=(",", ":")),
        )
        return {
            "artifact_id": artifact["artifact_id"],
            "ciphertext_sha256": artifact["ciphertext_sha256"],
            "encrypted": True,
        }
    return capture
