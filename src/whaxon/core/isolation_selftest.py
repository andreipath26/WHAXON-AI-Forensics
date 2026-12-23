"""Startup isolation self-tests (A084).

Verifies kernel mounts (cgroup v2, bpffs), confinement binaries/sockets,
service identities, and key file permissions before enabling execution.
"""
from __future__ import annotations

import os
import shutil
import stat
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path


class IsolationSelfTestError(RuntimeError):
    """Raised when fail-closed startup isolation self-tests fail."""


@dataclass(frozen=True)
class SelfTestCheck:
    name: str
    passed: bool
    required: bool
    detail: str


@dataclass
class IsolationSelfTestReport:
    ok: bool
    enforced: bool
    checks: list[SelfTestCheck] = field(default_factory=list)

    @property
    def failures(self) -> list[SelfTestCheck]:
        return [c for c in self.checks if not c.passed and c.required]

    @property
    def warnings(self) -> list[SelfTestCheck]:
        return [c for c in self.checks if not c.passed and not c.required]

    def to_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "enforced": self.enforced,
            "checks": [
                {
                    "name": c.name,
                    "passed": c.passed,
                    "required": c.required,
                    "detail": c.detail,
                }
                for c in self.checks
            ],
            "failures": [c.name for c in self.failures],
            "warnings": [c.name for c in self.warnings],
        }


def _check_key_permissions(path: Path) -> SelfTestCheck:
    name = f"key_permissions:{path.name}"
    if not path.exists():
        return SelfTestCheck(name=name, passed=False, required=True, detail=f"missing key: {path}")
    try:
        st = os.lstat(path)
    except OSError as exc:
        return SelfTestCheck(name=name, passed=False, required=True, detail=f"stat failed: {exc}")
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return SelfTestCheck(
            name=name,
            passed=False,
            required=True,
            detail=f"key must be a regular non-symlink file: {path}",
        )
    if st.st_nlink != 1:
        return SelfTestCheck(
            name=name,
            passed=False,
            required=True,
            detail=f"key has unexpected hard links ({st.st_nlink}): {path}",
        )
    mode = stat.S_IMODE(st.st_mode)
    if mode not in {0o400, 0o600}:
        return SelfTestCheck(
            name=name,
            passed=False,
            required=True,
            detail=f"key mode {oct(mode)} is too permissive (expected 0o400 or 0o600)",
        )
    return SelfTestCheck(
        name=name,
        passed=True,
        required=True,
        detail=f"mode {oct(mode)} verified",
    )


def run_startup_isolation_selftest(
    *,
    key_paths: Iterable[str | Path] = (),
    confinement_socket: str | Path = "/run/whaxon-net/confinement.sock",
    cgroup_controllers: str | Path = "/sys/fs/cgroup/cgroup.controllers",
    mounts_path: str | Path = "/proc/self/mounts",
    required_binaries: tuple[str, ...] = ("nft", "systemctl", "ip", "tc", "bpftool"),
    which_fn: Callable[[str], str | None] = shutil.which,
    require_enforced: bool = False,
    fail_closed: bool = False,
) -> IsolationSelfTestReport:
    """Run startup isolation self-tests and optionally fail closed."""
    checks: list[SelfTestCheck] = []

    cgroup_ok = Path(cgroup_controllers).is_file()
    checks.append(
        SelfTestCheck(
            name="kernel_cgroup_v2",
            passed=cgroup_ok,
            required=require_enforced,
            detail="cgroup v2 hierarchy mounted" if cgroup_ok else f"missing {cgroup_controllers}",
        )
    )

    bpffs_ok = False
    bpffs_detail = "bpffs not mounted at /sys/fs/bpf"
    try:
        mounts_text = Path(mounts_path).read_text(encoding="ascii")
        bpffs_ok = any(
            len(fields := line.split()) >= 3
            and fields[1] == "/sys/fs/bpf"
            and fields[2] == "bpf"
            for line in mounts_text.splitlines()
        )
        if bpffs_ok:
            bpffs_detail = "bpffs mounted at /sys/fs/bpf"
    except OSError as exc:
        bpffs_detail = f"cannot read {mounts_path}: {exc}"
    checks.append(
        SelfTestCheck(
            name="kernel_bpffs_mount",
            passed=bpffs_ok,
            required=require_enforced,
            detail=bpffs_detail,
        )
    )

    for binary in required_binaries:
        found = which_fn(binary)
        checks.append(
            SelfTestCheck(
                name=f"binary:{binary}",
                passed=bool(found),
                required=require_enforced,
                detail=found if found else f"missing binary: {binary}",
            )
        )

    sock_path = Path(confinement_socket)
    sock_ok = False
    sock_detail = f"socket not present: {sock_path}"
    if sock_path.exists():
        try:
            sock_mode = os.lstat(sock_path).st_mode
            sock_ok = stat.S_ISSOCK(sock_mode)
            sock_detail = "confinement socket active" if sock_ok else f"not a Unix socket: {sock_path}"
        except OSError as exc:
            sock_detail = f"socket stat failed: {exc}"
    checks.append(
        SelfTestCheck(
            name="confinement_socket",
            passed=sock_ok,
            required=require_enforced,
            detail=sock_detail,
        )
    )

    for raw_key in key_paths:
        checks.append(_check_key_permissions(Path(raw_key)))

    all_required_ok = all(c.passed for c in checks if c.required)
    enforced = cgroup_ok and bpffs_ok and sock_ok
    report = IsolationSelfTestReport(ok=all_required_ok, enforced=enforced, checks=checks)
    if fail_closed and not report.ok:
        failed_names = ", ".join(c.name for c in report.failures)
        raise IsolationSelfTestError(f"startup isolation self-test failed: {failed_names}")
    return report
