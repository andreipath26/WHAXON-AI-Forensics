from __future__ import annotations

import pytest

from whaxon.core.msf_inventory import MetasploitReadOnlyInventory


class FakeRpc:
    def __init__(self):
        self.calls = []

    def call(self, method, arguments):
        self.calls.append((method, arguments))
        if method == "core.version":
            return {"version": "6.4.20-dev", "ruby": "3.2"}
        if method == "module.auxiliary":
            return ["scanner/http/title", "../unsafe", "scanner/smb/version"]
        if method == "module.exploits":
            return ["multi/http/example"]
        if method == "module.search":
            return [
                {"type": "auxiliary", "fullname": "scanner/http/title", "rank": 300},
                {"type": "exploit", "fullname": "multi/http/example"},
            ]
        if method == "module.info":
            return {
                "name": "title", "fullname": "auxiliary/scanner/http/title",
                "description": "A bounded metadata description",
                "rank": 300, "untrusted_extra": "must not pass through",
            }
        if method == "module.options":
            return {
                "RHOSTS": {"type": "address", "required": True},
                "PASSWORD": {"type": "string", "default": "do-not-leak"},
                "api_token": {"type": "string", "default": "also-do-not-leak"},
            }
        if method == "module.targets":
            return {"0": "Automatic"}
        if method == "module.compatible_payloads":
            return ["generic/shell_reverse_tcp"]
        if method == "module.target_compatible_payloads":
            return {"0": ["generic/shell_reverse_tcp"]}
        if method in {"module.post", "module.payloads", "module.encoders", "module.nops", "module.evasion"}:
            raise RuntimeError("unsupported family")
        raise AssertionError(f"unexpected RPC: {method}")


def test_inventory_discovers_live_family_identity_and_bounds_module_names():
    rpc = FakeRpc()
    inventory = MetasploitReadOnlyInventory(rpc, endpoint="https://msf.local:55553", max_results=3)

    identity = inventory.identity()

    assert identity.version["version"] == "6.4.20-dev"
    assert identity.edition == "unknown"
    assert "auxiliary" in identity.supported_families
    assert "exploit" in identity.supported_families
    assert "payload" not in identity.supported_families
    assert len(identity.instance_id) == 24
    assert inventory.list_modules("auxiliary", limit=2) == [
        "scanner/http/title", "scanner/smb/version",
    ]
    assert all(call[0].startswith(("core.", "module.")) for call in rpc.calls)


def test_module_metadata_uses_read_only_rpc_and_returns_typed_discovery_data():
    rpc = FakeRpc()
    inventory = MetasploitReadOnlyInventory(rpc, endpoint="http://127.0.0.1:55553")

    metadata = inventory.module_metadata("auxiliary", "scanner/http/title")

    assert metadata["fullname"] == "auxiliary/scanner/http/title"
    assert metadata["options"]["RHOSTS"]["required"] is True
    assert metadata["options"]["PASSWORD"]["default"] == "[redacted]"
    assert metadata["options"]["api_token"]["default"] == "[redacted]"
    assert metadata["targets"] == {"0": "Automatic"}
    assert metadata["compatible_payloads"] == ["generic/shell_reverse_tcp"]
    assert "untrusted_extra" not in metadata
    assert not any("execute" in method or "console" in method for method, _ in rpc.calls)


def test_search_and_rpc_methods_are_bounded_and_allowlisted():
    rpc = FakeRpc()
    inventory = MetasploitReadOnlyInventory(rpc, endpoint="http://127.0.0.1:55553")

    assert len(inventory.search("http", limit=1)) == 1
    with pytest.raises(ValueError):
        inventory.search(" ")
    with pytest.raises(ValueError):
        inventory.search("http", limit=201)
    with pytest.raises(ValueError):
        inventory.list_modules("unknown")
    with pytest.raises(ValueError):
        inventory._call("module.execute", ["exploit", "bad", {}])
    with pytest.raises(ValueError):
        inventory.module_metadata("exploit", "../escape")

def test_endpoint_rejects_embedded_credentials_and_drops_query_secrets():
    rpc = FakeRpc()
    with pytest.raises(ValueError, match="must not contain credentials"):
        MetasploitReadOnlyInventory(rpc, endpoint="https://user:secret@msf.local:55553/rpc")
    inventory = MetasploitReadOnlyInventory(
        rpc, endpoint="https://msf.local:55553/rpc?token=secret"
    )
    assert inventory.endpoint == "https://msf.local:55553/rpc"
