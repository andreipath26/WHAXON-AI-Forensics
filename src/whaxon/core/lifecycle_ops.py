"""One-command installer (A236), automated upgrade (A237), and update checks (A252)."""
from __future__ import annotations

import re
from dataclasses import dataclass

_SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


class LifecycleOpsError(ValueError):
    """Raised when an install, upgrade, or update-check policy fails."""


def _parse_semver(version: str) -> tuple[int, int, int]:
    m = _SEMVER_RE.fullmatch(version.strip())
    if not m:
        raise LifecycleOpsError(f"invalid semantic version: {version!r}")
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


@dataclass(frozen=True)
class InstallPlan:
    profile: str  # "core" | "web" | "tui" | "full"
    python_bin: str
    venv_dir: str
    offline_wheelhouse: str | None = None

    def build_argv(self) -> list[str]:
        if self.profile not in {"core", "web", "tui", "full"}:
            raise LifecycleOpsError(f"unsupported install profile: {self.profile!r}")
        target = "." if self.profile == "core" else f".[{self.profile}]"
        argv = [self.python_bin, "-m", "pip", "install"]
        if self.offline_wheelhouse:
            argv.extend(["--no-index", "--find-links", self.offline_wheelhouse])
        argv.append(target)
        return argv


@dataclass(frozen=True)
class UpgradePlan:
    current_version: str
    target_version: str
    snapshot_required: bool = True

    def validate(self) -> dict[str, object]:
        cur = _parse_semver(self.current_version)
        tgt = _parse_semver(self.target_version)
        if tgt < cur:
            raise LifecycleOpsError("downgrade requires explicit rollback, not upgrade")
        if not self.snapshot_required:
            raise LifecycleOpsError("pre-upgrade state snapshot is mandatory")
        return {
            "from": self.current_version,
            "to": self.target_version,
            "major_upgrade": tgt[0] > cur[0],
            "snapshot_required": True,
        }


def check_update_available(*, current_version: str, latest_version: str) -> dict[str, object]:
    """Read-only update check (A252); never downloads or executes automatically."""
    cur = _parse_semver(current_version)
    lat = _parse_semver(latest_version)
    return {
        "current_version": current_version,
        "latest_version": latest_version,
        "update_available": lat > cur,
        "auto_apply": False,
    }
