"""Deterministic release-gate checks must inspect shipped deployment contracts."""
from __future__ import annotations

from scripts.release_acceptance_audit import (
    RELEASE_SCRIPTS,
    SYSTEMD_UNITS,
    check_systemd_contracts,
)


def test_release_scripts_and_systemd_units_are_complete():
    assert set(RELEASE_SCRIPTS) >= {
        "release_acceptance_audit.py",
        "validate_production_qualification.py",
        "verify_release_artifacts.py",
        "verify_release_commit.py",
        "qualify_offline_install.py",
        "qualify_upgrade_rollback.py",
        "verify_pypi_release.py",
    }
    assert all(name.endswith(".service") for name in SYSTEMD_UNITS)
    assert check_systemd_contracts() == []


def test_systemd_contract_checker_rejects_missing_fail_closed_policy(monkeypatch, tmp_path):
    import scripts.release_acceptance_audit as audit

    for name in SYSTEMD_UNITS:
        (tmp_path / name).write_text(
            "[Service]\nExecStart=/bin/true\nRestart=on-failure\n",
            encoding="utf-8",
        )
    monkeypatch.setattr(audit, "ROOT", tmp_path)
    errors = audit.check_systemd_contracts()
    assert any("NoNewPrivileges" in error for error in errors)
