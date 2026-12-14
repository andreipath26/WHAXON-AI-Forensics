"""Source-backed Nemesis CLI-to-typed-schema parity contract."""
from __future__ import annotations

import json
from pathlib import Path

from whaxon.adapters.nemesis import (\n    _COMMON_FIELDS,\n    _PROTOCOL_FIELDS,\n    _UPSTREAM_PROTOCOLS,\n)


_PARITY = Path(__file__).parents[1] / "src" / "whaxon" / "data" / "nemesis_upstream_parity.json"


def test_upstream_injector_and_option_mapping_matches_live_typed_schema():
    contract = json.loads(_PARITY.read_text(encoding="utf-8"))
    injectors = contract["injectors"]

    assert set(injectors) == set(_UPSTREAM_PROTOCOLS)
    assert set(injectors) == set(_PROTOCOL_FIELDS)
    assert contract["source"]["repository"] == "https://github.com/libnet/nemesis"
    assert len(contract["source"]["ref"]) == 40

    for protocol, entry in injectors.items():
        assert entry["manual"] == f"man/nemesis-{ 'arp' if protocol == 'rarp' else protocol }.1"
        assert entry["fields"], protocol
        for field in entry["fields"]:
            assert field in _COMMON_FIELDS, f"{protocol}.{field} missing from typed input schema"
            assert field in _COMMON_FIELDS or field in _PROTOCOL_FIELDS[protocol], (
                f"{protocol}.{field} is not accepted by normalize_nemesis_packet_spec"
            )
        unsupported = entry["unsupported"]
        assert unsupported, f"{protocol} must explicitly list unrepresented upstream behavior"
        assert all(item.get("upstream") and item.get("reason") for item in unsupported)

    assert contract["common"]["fields"]
    assert all(item.get("upstream") and item.get("reason") for item in contract["common"]["unsupported"])
