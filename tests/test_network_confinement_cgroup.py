"""Regression coverage for systemd-authoritative confinement cgroups."""

import pytest

from whaxon.core import network_confinement_service as service


def test_slice_creation_uses_the_cgroup_systemd_reports(monkeypatch, tmp_path):
    slice_dir = tmp_path / "systemd"
    slice_dir.mkdir()
    cgroup_root = tmp_path / "cgroup"
    active = cgroup_root / "system.slice" / "whaxon-v2-0123456789ab.slice"
    active.mkdir(parents=True)
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        if argv[:2] == ["systemctl", "show"]:
            return "/system.slice/whaxon-v2-0123456789ab.slice\n"
        return ""

    monkeypatch.setattr(service, "SLICE_DIR", slice_dir)
    monkeypatch.setattr(service, "CGROUP_ROOT", cgroup_root)
    monkeypatch.setattr(service, "_run", fake_run)

    result = service._create_systemd_slice("whaxon-v2-0123456789ab.slice")

    assert result == "system.slice/whaxon-v2-0123456789ab.slice"
    assert ["systemctl", "start", "whaxon-v2-0123456789ab.slice"] in calls
    assert calls[-1] == [
        "systemctl", "show", "whaxon-v2-0123456789ab.slice",
        "--property=ControlGroup", "--value",
    ]


def test_slice_creation_rejects_a_nonexistent_systemd_cgroup(monkeypatch, tmp_path):
    slice_dir = tmp_path / "systemd"
    slice_dir.mkdir()
    monkeypatch.setattr(service, "SLICE_DIR", slice_dir)
    monkeypatch.setattr(service, "CGROUP_ROOT", tmp_path / "cgroup")
    monkeypatch.setattr(
        service,
        "_run",
        lambda argv, **kwargs: (
            "/system.slice/whaxon-v2-0123456789ab.slice\n"
            if argv[:2] == ["systemctl", "show"] else ""
        ),
    )

    with pytest.raises(RuntimeError, match="does not exist"):
        service._create_systemd_slice("whaxon-v2-0123456789ab.slice")


def test_nft_policy_level_matches_the_resolved_cgroup_path():
    policy = {
        "target_ips": ["192.0.2.10"], "tcp_ports": [445], "udp_ports": [],
        "icmp_types": [], "ip_protocols": [], "tcp_port_ranges": [],
    }

    script = service._nft_l3_script(
        policy, "whaxon-v2-0123456789ab.slice", "0123456789abcdef0123456789abcdef",
        cgroup_path="whaxon-v2-0123456789ab.slice",
    )

    assert 'socket cgroupv2 level 1 "whaxon-v2-0123456789ab.slice"' in script
