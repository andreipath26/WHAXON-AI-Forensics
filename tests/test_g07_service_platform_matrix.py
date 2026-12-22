"""G07 service-mode and supported-platform qualification matrix."""
from __future__ import annotations

import shlex
from pathlib import Path

import pytest

from whaxon.core.setup_environment import detect_setup_environment

ROOT = Path(__file__).resolve().parents[1]

def _unit(path: str) -> dict[str, dict[str, str]]:
    sections: dict[str, dict[str, str]] = {}
    current: dict[str, str] | None = None
    joined: list[str] = []
    for raw in (ROOT / path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")): continue
        if joined and joined[-1].endswith("\\"): joined[-1] = joined[-1][:-1].rstrip() + " " + line
        else: joined.append(line)
    for line in joined:
        if line.startswith("[") and line.endswith("]"): current = sections.setdefault(line[1:-1], {})
        elif "=" in line and current is not None:
            key, value = line.split("=", 1); current[key.strip()] = value.strip()
    return sections

def test_g07_systemd_web_and_worker_have_explicit_restart_and_mount_contracts():
    web = _unit("whaxon.service"); worker = _unit("whaxon-workflow-worker.service")
    for unit in (web, worker):
        service = unit["Service"]
        assert service["Type"] == "simple"; assert service["Restart"] == "on-failure"; assert service["RestartSec"]
        assert service["EnvironmentFile"] == "-/etc/whaxon/whaxon.env"
        assert service["UMask"] == "0077"; assert service["NoNewPrivileges"] == "true"; assert service["ProtectSystem"] == "strict"; assert service["ProtectHome"] == "true"
        assert set(unit["Unit"]["RequiresMountsFor"].split()) == {"/var/lib/whaxon/data", "/var/lib/whaxon/keys"}
    assert "WHAXON_V2_EXTERNAL_WORKER=1" in web["Service"]["Environment"].split()
    assert "WHAXON_V2_EXTERNAL_WORKER=1" not in worker["Service"]["Environment"].split()
    assert "serve-requests" in shlex.split(worker["Service"]["ExecStart"])

def test_g07_compose_web_worker_contract_matches_systemd_boundaries():
    compose = (ROOT / "docker-compose.e5.yml").read_text(encoding="utf-8"); web, worker = compose.split("  workflow-worker:", 1)
    assert "  web:" in web; assert "  workflow-worker:" not in web
    for service in (web, worker):
        assert "read_only: true" in service; assert "no-new-privileges:true" in service; assert "      - ALL" in service
        assert "      - e5-state:/data" in service; assert "WHAXON_DATA: /data" in service
        assert "WHAXON_AUTH_USER:" in service; assert "WHAXON_AUTH_PASS:" in service
    assert "WHAXON_V2_EXTERNAL_WORKER:" in web; assert "WHAXON_V2_EXTERNAL_WORKER:" not in worker
    assert "127.0.0.1:5001:5001" in web; assert "healthcheck:" in web and "healthcheck:" in worker

@pytest.mark.parametrize("system,machine,distribution,expected_status,expected_installer", [
    ("Linux", "x86_64", "debian", "linux-curated-installer-available", "apt"),
    ("Linux", "aarch64", "ubuntu", "linux-curated-installer-available", "apt"),
    ("Linux", "x86_64", "kali", "linux-curated-installer-available", "apt"),
    ("Linux", "x86_64", "arch", "linux-manual", None), ("Darwin", "arm64", "", "macos-curated-installer-available", "brew"),
    ("Windows", "AMD64", "", "windows-manual", None), ("FreeBSD", "amd64", "", "unsupported", None),
])
def test_g07_platform_matrix_is_explicit_and_read_only(system, machine, distribution, expected_status, expected_installer):
    calls: list[str] = []
    def which(binary: str):
        calls.append(binary)
        if system == "Linux" and binary == "apt-get": return "/usr/bin/apt-get"
        if system == "Darwin" and binary == "brew": return "/opt/homebrew/bin/brew"
        if system == "Windows" and binary == "winget": return "C:/Windows/winget.exe"
        return None
    result = detect_setup_environment(system=system, machine=machine, release="test-release", distribution_id=distribution or None, which=which)
    assert result["support_status"] == expected_status
    assert result["supported_installers"] == ([expected_installer] if expected_installer else [])
    assert result["safety"] == {"read_only": True, "commands_executed": False, "network_accessed": False, "privilege_escalation_attempted": False}
    assert calls
