"""Tests for provider contracts, lifecycle ops, and V2 auxiliary API endpoints."""
from __future__ import annotations

import pytest

from whaxon.core import Core
from whaxon.core.lifecycle_ops import (
    InstallPlan,
    LifecycleOpsError,
    UpgradePlan,
    check_update_available,
)
from whaxon.core.provider_contracts import (
    HydraProxyPolicy,
    NemesisProbePolicy,
    ProviderContractError,
    SessionPivotPolicy,
    WMIPortRangePolicy,
)
from whaxon.interfaces.web.server import AsyncRunner, JobRegistry, create_app


def test_provider_protocol_contracts() -> None:
    with pytest.raises(ProviderContractError, match="requires interface"):
        NemesisProbePolicy(mode="arp", target_ip="10.0.0.5")
    assert NemesisProbePolicy(mode="arp", target_ip="10.0.0.5", interface="eth0").vlan_id is None

    wmi = WMIPortRangePolicy()
    assert wmi.allows_port(135) is True
    assert wmi.allows_port(50000) is True
    assert wmi.allows_port(445) is False

    with pytest.raises(ProviderContractError, match="credentials"):
        HydraProxyPolicy(module="ssh", credential_source="vault_ref", proxy_url="http://u:p@127.0.0.1:8080")

    piv = SessionPivotPolicy(
        transport="msf_session",
        session_id="sess-1",
        allowed_cidrs=("10.10.0.0/16",),
        approval_id="app-1",
    )
    assert piv.transport == "msf_session"


def test_lifecycle_ops_install_upgrade_and_update_check() -> None:
    plan = InstallPlan(profile="web", python_bin="python3", venv_dir=".venv", offline_wheelhouse="/wheels")
    argv = plan.build_argv()
    assert "--no-index" in argv
    assert ".[web]" in argv

    up = UpgradePlan(current_version="1.0.0", target_version="1.1.0").validate()
    assert up["snapshot_required"] is True

    with pytest.raises(LifecycleOpsError, match="downgrade"):
        UpgradePlan(current_version="1.1.0", target_version="1.0.0").validate()

    upd = check_update_available(current_version="1.0.0", latest_version="1.0.1")
    assert upd["update_available"] is True
    assert upd["auto_apply"] is False


async def test_v2_auxiliary_service_endpoints(tmp_path) -> None:
    core = Core(data_dir=tmp_path / "data")
    await core.initialize(drain=False)
    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    client = app.test_client()

    r1 = client.get("/api/v2/knowledge/crosswalk?kind=sqli")
    assert r1.status_code == 200
    assert any(e["id"] == "CWE-89" for e in r1.get_json()["entries"])

    r2 = client.get("/api/v2/i18n/de")
    assert r2.status_code == 200
    assert r2.get_json()["entries"]["nav.dashboard"] == "Übersicht"

    r3 = client.get("/api/v2/diagnostics/isolation")
    assert r3.status_code == 200
    assert "checks" in r3.get_json()
