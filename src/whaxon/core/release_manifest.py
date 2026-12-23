"""Pinned container dependencies (A247), offline wheelhouse (A249), and revision info (A251)."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

_PINNED_LINE_RE = re.compile(
    r"^[A-Za-z0-9_.-]+(?:\[[A-Za-z0-9_,.-]+\])?(?:==[^\s;#]+|@https?://\S+)$"
)


class ReleaseManifestError(ValueError):
    """Raised when container pins or offline wheelhouse verification fails."""


def verify_pinned_requirements(requirements_text: str) -> list[str]:
    """Verify every non-comment requirement line is strictly pinned (A247)."""
    pinned: list[str] = []
    for raw in requirements_text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if not _PINNED_LINE_RE.match(line):
            raise ReleaseManifestError(f"unpinned dependency specification: {line!r}")
        pinned.append(line)
    return pinned


@dataclass(frozen=True)
class WheelhouseCheckResult:
    ok: bool
    wheel_digests: dict[str, str]
    missing_packages: tuple[str, ...]


def verify_offline_wheelhouse(
    wheelhouse_dir: str | Path,
    required_prefixes: tuple[str, ...],
) -> WheelhouseCheckResult:
    """Verify required offline wheels exist and compute their SHA-256 digests (A249)."""
    root = Path(wheelhouse_dir)
    if not root.is_dir():
        raise ReleaseManifestError(f"wheelhouse directory not found: {root}")
    wheels = sorted(root.glob("*.whl"))
    digests: dict[str, str] = {}
    for whl in wheels:
        digests[whl.name] = hashlib.sha256(whl.read_bytes()).hexdigest()

    missing = tuple(
        pkg
        for pkg in required_prefixes
        if not any(name.lower().startswith(pkg.lower().replace("-", "_")) for name in digests)
    )
    return WheelhouseCheckResult(
        ok=len(missing) == 0,
        wheel_digests=digests,
        missing_packages=missing,
    )


def build_revision_info(*, version: str, commit_sha: str, dirty: bool = False) -> dict[str, object]:
    """Return structured version and build revision metadata (A251)."""
    if not version.strip() or not re.fullmatch(r"[0-9a-f]{7,40}", commit_sha.strip()):
        raise ReleaseManifestError("valid version and hex commit_sha are required")
    return {
        "version": version.strip(),
        "commit_sha": commit_sha.strip(),
        "dirty": bool(dirty),
    }
