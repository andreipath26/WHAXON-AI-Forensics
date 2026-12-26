"""Tests for startup isolation self-tests (A084)."""
from __future__ import annotations

import os

import pytest

from whaxon.core.isolation_selftest import (
    IsolationSelfTestError,
    run_startup_isolation_selftest,
)


def test_selftest_fails_closed_on_permissive_key(tmp_path) -> None:
    key = tmp_path / "vault.key"
    key.write_bytes(b"secret-key-material")
    os.chmod(key, 0o644)

    with pytest.raises(IsolationSelfTestError, match=r"key_permissions:vault\.key"):
        run_startup_isolation_selftest(
            key_paths=[key],
            require_enforced=False,
            fail_closed=True,
        )


def test_selftest_passes_on_mode_0600_key_and_valid_mounts(tmp_path) -> None:
    key = tmp_path / "broker.key"
    key.write_bytes(b"secret-key-material")
    os.chmod(key, 0o600)

    cgroup = tmp_path / "cgroup.controllers"
    cgroup.write_text("cpu memory\n", encoding="ascii")
    mounts = tmp_path / "mounts"
    mounts.write_text("bpf /sys/fs/bpf bpf rw,nosuid,nodev,noexec 0 0\n", encoding="ascii")

    report = run_startup_isolation_selftest(
        key_paths=[key],
        cgroup_controllers=cgroup,
        mounts_path=mounts,
        confinement_socket=tmp_path / "missing.sock",
        which_fn=lambda name: f"/usr/sbin/{name}",
        require_enforced=False,
        fail_closed=True,
    )
    assert report.ok is True
    assert report.enforced is False
    assert any(c.name == "key_permissions:broker.key" and c.passed for c in report.checks)
    assert any(c.name == "kernel_bpffs_mount" and c.passed for c in report.checks)


def test_selftest_enforced_mode_requires_kernel_mounts_and_socket(tmp_path) -> None:
    with pytest.raises(IsolationSelfTestError, match="kernel_cgroup_v2"):
        run_startup_isolation_selftest(
            cgroup_controllers=tmp_path / "no-cgroup",
            mounts_path=tmp_path / "no-mounts",
            confinement_socket=tmp_path / "no-sock",
            which_fn=lambda _: None,
            require_enforced=True,
            fail_closed=True,
        )
