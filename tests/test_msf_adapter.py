"""MSF adapter parsing helpers and execution retirement tests."""
from __future__ import annotations

import pytest

from whaxon.adapters.msf import MsfAdapter, parse_kv_args, parse_msf_tool_id


def test_parse_msf_tool_id() -> None:
    assert parse_msf_tool_id("msf:exploit:multi/samba/usermap_script") == (
        "exploit", "multi/samba/usermap_script"
    )
    assert parse_msf_tool_id("msf:post:multi/gather/env") == ("post", "multi/gather/env")
    assert parse_msf_tool_id("not-msf") is None


def test_parse_kv_args() -> None:
    assert parse_kv_args("RHOSTS=1.2.3.4 RPORT=445") == {
        "RHOSTS": "1.2.3.4", "RPORT": "445",
    }
    assert parse_kv_args("") == {}
    assert parse_kv_args("PAYLOAD=generic/shell_reverse_tcp") == {
        "PAYLOAD": "generic/shell_reverse_tcp",
    }


def test_msf_adapter_is_parse_only():
    assert MsfAdapter().parse([], {}) == []


def test_msf_adapter_module_execution_is_default_deny():
    with pytest.raises(RuntimeError, match="task-specific, approved Engine V2 workflow"):
        MsfAdapter().run_module(
            "msf:exploit:multi/handler",
            "PAYLOAD=generic/shell_reverse_tcp LHOST=127.0.0.1 LPORT=4444",
        )
