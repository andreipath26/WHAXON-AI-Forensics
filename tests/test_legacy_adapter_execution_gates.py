"""Legacy adapter execution surfaces stay closed outside Engine V2."""
from __future__ import annotations

import pytest

from whaxon.adapters.hashcat import HashcatAdapter
from whaxon.adapters.impacket import ImpacketAdapter


@pytest.mark.parametrize(
    ("adapter", "message"),
    [
        (ImpacketAdapter(), "Impacket execution requires a task-specific, approved Engine V2 workflow"),
        (HashcatAdapter(), "Hashcat execution requires a task-specific, approved Engine V2 workflow"),
    ],
)
def test_legacy_adapter_execution_is_default_deny(adapter, message):
    with pytest.raises(RuntimeError, match=message):
        adapter.run_module(adapter.tool_id, "secretsdump 10.0.0.5")


def test_impacket_adapter_remains_parse_only():
    findings = ImpacketAdapter().parse(
        [("stdout", "DOMAIN\\alice:1001:aad3b435b51404eeaad3b435b51404ee:"
                   "5f4dcc3b5aa765d61d8327deb882cf99:::")],
        {"extra_args": "secretsdump"},
    )
    assert len(findings) == 1
    assert findings[0].kind == "ntlm_hash"
