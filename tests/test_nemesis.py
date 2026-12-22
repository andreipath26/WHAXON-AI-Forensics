from __future__ import annotations

from types import SimpleNamespace

import pytest

from whaxon.adapters.nemesis import NemesisAdapter, build_nemesis_argv, validate_nemesis_argv
from whaxon.core.capabilities import CapabilityRegistry
from whaxon.core.events import EventBus
from whaxon.core.nemesis_provider import NemesisProvider
from whaxon.core.runner import ToolRunner
from whaxon.core.scope import ScopeMatch
from whaxon.core.workflow import WorkflowTask


@pytest.mark.parametrize(
    ("protocol", "port", "expected"),
    [
        ("tcp", 443, ["nemesis", "tcp", "-D", "192.0.2.10", "-c", "1", "-y", "443"]),
        ("udp", 53, ["nemesis", "udp", "-D", "192.0.2.10", "-c", "1", "-y", "53"]),
        ("icmp", None, ["nemesis", "icmp", "-D", "192.0.2.10", "-qE"]),
    ],
)
def test_builder_creates_only_one_packet_for_supported_protocols(protocol, port, expected):
    argv = build_nemesis_argv(target="192.0.2.10", protocol=protocol, destination_port=port)
    assert argv == expected
    assert validate_nemesis_argv(argv, "192.0.2.10") == (protocol, port)


@pytest.mark.parametrize(
    ("target", "protocol", "port"),
    [
        ("example.com", "tcp", 443), ("192.0.2.010", "tcp", 443),
        ("192.0.2.10", "arp", None), ("192.0.2.10", "tcp", 70000),
        ("192.0.2.10", "udp", True), ("192.0.2.10", "icmp", 7),
    ],
)
def test_builder_rejects_noncanonical_targets_and_unapproved_modes(target, protocol, port):
    with pytest.raises(ValueError):
        build_nemesis_argv(target=target, protocol=protocol, destination_port=port)


def test_closed_argv_validation_rejects_source_payload_and_count_overrides():
    argv = build_nemesis_argv(target="192.0.2.10", protocol="tcp", destination_port=443)
    for extra in ("-S", "-P", "-d", "-F", "-c"):
        with pytest.raises(ValueError):
            validate_nemesis_argv([*argv, extra, "1"], "192.0.2.10")


class _Scope:
    enabled = True

    def load(self):
        return None

    def check_for_pinned_execution(self, target):
        return ScopeMatch(True, "in scope", "192.0.2.0/24")

    def resolve_for_execution(self, target, *, port):
        return SimpleNamespace(
            allowed=True, match=ScopeMatch(True, "in scope", "192.0.2.0/24"),
            addresses=(SimpleNamespace(sockaddr=(target, port)),),
        )


def _provider(scope=None):
    return NemesisProvider(
        runner=None, store=None, registry=CapabilityRegistry(), scope=scope or _Scope(),
    )


def _task(provider, protocol="tcp", port=443):
    inputs = {"protocol": protocol}
    if port is not None:
        inputs["destination_port"] = port
    return WorkflowTask(
        id="task-1", capability_id=provider.manifest.capability_id,
        target="192.0.2.10", inputs=inputs,
        permissions=provider.manifest.permissions, impact=provider.manifest.impact,
        timeout_s=provider.manifest.timeout_s,
    )


def test_provider_requires_enabled_scope_and_literal_ipv4():
    provider = _provider()
    assert provider.resolve_task(_task(provider), require_installed=False).manifest == provider.manifest
    with pytest.raises(ValueError, match="literal IPv4"):
        provider.resolve_task(WorkflowTask(
            id="task-2", capability_id=provider.manifest.capability_id,
            target="example.com", inputs={"protocol": "icmp"},
            permissions=provider.manifest.permissions, impact="high", timeout_s=20,
        ))
    disabled = _Scope()
    disabled.enabled = False
    with pytest.raises(ValueError, match="enabled scope"):
        _provider(disabled).resolve_task(_task(provider), require_installed=False)


def test_adapter_labels_output_as_generator_activity_only():
    finding, = NemesisAdapter().parse(
        [("stdout", "sending packet"), ("stderr", "done")],
        {"argv": ["nemesis", "tcp"], "target": "192.0.2.10"},
    )
    assert finding.kind == "packet_probe_activity"
    assert finding.data["target_receipt_verified"] is False


def test_nemesis_sandbox_requires_attempt_network_namespace():
    runner = ToolRunner(EventBus(), catalog=None, scope=_Scope())
    argv = build_nemesis_argv(target="192.0.2.10", protocol="tcp", destination_port=443)
    with pytest.raises(RuntimeError, match="provisioned per-task network namespace"):
        runner._sandbox_nemesis_argv(
            argv, "192.0.2.10", packet_spec={}, materialized_paths={},
            network_lease=None,
        )



def test_manifest_and_inventory_match_implemented_nemesis_modes():
    provider = _provider()
    l3_modes = ("dns", "dhcp", "icmp", "igmp", "ip", "ospf", "rip", "tcp", "udp")
    l2_modes = ("arp", "rarp", "ethernet", *l3_modes)
    expected_protocols = tuple(
        [f"ipv4/{protocol}" for protocol in l3_modes]
        + [
            "ethernet/frame" if protocol == "ethernet" else f"ethernet/{protocol}"
            for protocol in l2_modes
        ]
    )

    assert provider.manifest.protocols == expected_protocols
    inventory, = provider.inventory()
    assert inventory["protocols"] == list(expected_protocols)
    assert inventory["implemented_l3_modes"] == list(l3_modes)
    assert inventory["implemented_l2_modes"] == list(l2_modes)
    assert inventory["active_protocol_gaps"] == [
        "upstream_mode_and_field_parity",
        "target_host_l2_l3_bpf_qualification",
    ]
    assert inventory["qualification_status"] == "not_qualified"


def test_provider_resolves_typed_l2_packet_modes():
    provider = _provider()
    common = {
        "layer": "l2",
        "interface": "eth0",
        "source_mac": "02:00:00:00:00:01",
        "destination_mac": "02:00:00:00:00:02",
    }
    packet_specs = (
        {"protocol": "arp", **common},
        {"protocol": "rarp", **common},
        {"protocol": "ethernet", "ethernet_type": 0x0800, **common},
        {"protocol": "tcp", "destination_port": 443, **common},
    )
    for index, packet_spec in enumerate(packet_specs):
        task = WorkflowTask(
            id=f"l2-task-{index}",
            capability_id=provider.manifest.capability_id,
            target="192.0.2.10",
            inputs={"packet_spec": packet_spec},
            permissions=provider.manifest.permissions,
            impact=provider.manifest.impact,
            timeout_s=provider.manifest.timeout_s,
        )
        assert provider.resolve_task(task, require_installed=False).manifest == provider.manifest


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("ospf_source_router_id", "192.0.2.9"),
        ("ospf_router_id", "192.0.2.9"),
    ],
)
def test_ospf_source_router_id_is_emitted_once(field, value):
    """The two typed source-router aliases share Nemesis' single -R option."""
    argv = build_nemesis_argv(
        target="192.0.2.10",
        packet_spec={
            "protocol": "ospf",
            "ospf_type": "H",
            field: value,
        },
    )

    assert argv.count("-R") == 1
    assert argv[argv.index("-R") + 1] == value
