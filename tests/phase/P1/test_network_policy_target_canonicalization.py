"""P1 regression coverage for canonical network-policy target authorities."""
from __future__ import annotations

import pytest

from whaxon.core.network_policy import NetworkPolicyError, _target_host


@pytest.mark.parametrize(
    "target",
    [
        "https://user:password@example.test",
        "https://example.test:443?token=secret",
        "https://example.test/path#fragment",
        "https://example.test:",
    ],
)
def test_target_host_rejects_noncanonical_authority(target):
    with pytest.raises(NetworkPolicyError, match="canonical"):
        _target_host(target)


def test_target_host_keeps_exact_host_port_and_scheme():
    assert _target_host("https://example.test:8443") == (
        "example.test", 8443, "https",
    )

