"""Target identity fingerprinting (A119) and external asset inventory sync (A120)."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class TargetIdentity:
    hostname: str = ""
    ip: str = ""
    port: int | None = None
    tls_spki_sha256: str = ""

    def fingerprint(self) -> str:
        payload = {
            "hostname": self.hostname.strip().lower(),
            "ip": self.ip.strip().lower(),
            "port": self.port,
            "tls_spki_sha256": self.tls_spki_sha256.strip().lower(),
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def diff_external_inventory(
    local_targets: Sequence[TargetIdentity],
    external_targets: Sequence[TargetIdentity],
) -> dict[str, list[str]]:
    """Compute added, removed, and unchanged target fingerprints without auto-expanding scope."""
    local_fps = {t.fingerprint() for t in local_targets}
    ext_fps = {t.fingerprint() for t in external_targets}
    return {
        "added_candidates": sorted(ext_fps - local_fps),
        "removed_from_external": sorted(local_fps - ext_fps),
        "unchanged": sorted(local_fps & ext_fps),
    }
