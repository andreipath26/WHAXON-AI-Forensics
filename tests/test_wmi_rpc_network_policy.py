"""WMI DCOM/RPC network confinement policy regressions."""
from __future__ import annotations

import ipaddress
import struct
from types import SimpleNamespace

import pytest

from whaxon.core.network_confinement_service import (
    _bpf_l3_flow_entries,
    _nft_l3_script,
)
from whaxon.core.network_policy import (
    NetworkPolicyError,
    _task_ports,
    validate_network_policy,
)


def _wmi_task(inputs):
    return SimpleNamespace(capability_id="session.wmi.command", inputs=inputs)


def _policy():
    return validate_network_policy({
        "version": 1,
        "mode": "l3",
        "plan_id": "plan-wmi",
        "task_id": "task-wmi",
        "attempt_id": "attempt-wmi",
        "capability_id": "session.wmi.command",
        "target_ips": ["192.0.2.10"],
        "tcp_ports": [135, 1445],
        "tcp_port_ranges": [[49152, 49155]],
        "udp_ports": [],
        "remote_effect_targets": [],
        "icmp_types": [],
        "ip_protocols": [],
        "packet_budget": 1,
        "interval_s": 0.0,
        "timeout_s": 20.0,
    })


def test_wmi_requires_an_explicit_bounded_rpc_range_and_keeps_smb_port_exact():
    task = _wmi_task({
        "port": 1445,
        "rpc_port_min": 49152,
        "rpc_port_max": 49155,
    })
    assert _task_ports(None, task, None) == ([135, 1445], [], [])

    for inputs in (
        {"port": 1445},
        {"port": 1445, "rpc_port_min": 49151, "rpc_port_max": 65535},
        {"port": True, "rpc_port_min": 49152, "rpc_port_max": 49155},
        {"port": 1445, "rpc_port_min": 49156, "rpc_port_max": 49152},
    ):
        with pytest.raises(NetworkPolicyError):
            _task_ports(None, _wmi_task(inputs), None)


def test_wmi_rpc_range_is_identical_in_nft_and_exact_bpf_flows():
    policy = _policy()
    lease_id = "0123456789abcdef0123456789abcdef"
    slice_name = "whaxon-v2-0123456789ab.slice"

    nft_script = _nft_l3_script(
        policy, slice_name, lease_id, cgroup_path=f"system.slice/{slice_name}"
    )
    assert 'tcp dport 49152-49155 accept' in nft_script
    assert "tcp dport 49151" not in nft_script
    assert "tcp dport 49156" not in nft_script
    assert f'socket cgroupv2 level 2 "system.slice/{slice_name}" ip daddr {{ 192.0.2.10 }} tcp dport 49152-49155 accept' in nft_script
    assert f'socket cgroupv2 level 2 "system.slice/{slice_name}" drop' in nft_script

    entries = _bpf_l3_flow_entries(policy)
    decoded = {struct.unpack("<IBBH16s", key) for key, value in entries if value == b"\1"}
    target = ipaddress.IPv4Address("192.0.2.10").packed + (b"\0" * 12)
    expected_ports = {135, 1445, 49152, 49153, 49154, 49155}
    assert decoded == {(2, 6, 1, port, target) for port in expected_ports}
    assert len(entries) == len(expected_ports)
