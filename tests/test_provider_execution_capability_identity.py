"""Fail-closed identity tests for the Engine V2 persisted provider boundary."""

import pytest

from whaxon.core.provider_execution import (
    provider_capability_identity_is_known,
    provider_tool_id_for_capability,
)


@pytest.mark.parametrize(
    "capability_id",
    ["", "tool.", "tool. ", "tool.\n", "tool.Nmap", "tool.nmap/other",
     "tool.nmap\x00", "tool..nmap", "tool._nmap", "tool." + "a" * 125],
)
def test_malformed_provider_capability_ids_are_not_admitted(capability_id):
    assert provider_capability_identity_is_known(capability_id) is False
    with pytest.raises(ValueError, match="invalid workflow capability identity"):
        provider_tool_id_for_capability(capability_id)


@pytest.mark.parametrize("capability_id", [None, 42, [], {}])
def test_non_string_provider_capability_ids_fail_closed(capability_id):
    assert provider_capability_identity_is_known(capability_id) is False
    with pytest.raises(ValueError, match="invalid workflow capability identity"):
        provider_tool_id_for_capability(capability_id)


@pytest.mark.parametrize(
    ("capability_id", "tool_id"),
    [
        ("tool.nmap", "nmap"),
        ("tool.my_custom_scanner", "my_custom_scanner"),
        ("network.services.discover", "nmap"),
        ("session.ssh.command", "session.ssh.command"),
    ],
)
def test_valid_provider_capability_ids_retain_durable_mapping(capability_id, tool_id):
    assert provider_capability_identity_is_known(capability_id) is True
    assert provider_tool_id_for_capability(capability_id) == tool_id


def test_unknown_but_well_formed_non_catalog_capability_is_not_known():
    assert provider_capability_identity_is_known("missing.capability") is False
    assert provider_tool_id_for_capability("missing.capability") == "missing.capability"
    assert provider_tool_id_for_capability("network.port_scan") == "network.port_scan"
