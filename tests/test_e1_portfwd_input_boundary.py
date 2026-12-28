from __future__ import annotations

import pytest

from whaxon.core.portfwd import (
    Forward,
    _validated_forward_host,
    add_forward,
    list_live,
    remove_forward,
)


@pytest.mark.parametrize("value", ["127.0.0.1; touch /tmp/pwned", "host$(id)", "host`id`", "bad host", "https://example.test/"])
def test_port_forward_rejects_shell_or_ambiguous_hosts(value):
    with pytest.raises(ValueError):
        _validated_forward_host(value)


def test_port_forward_canonicalizes_ipv6_before_shell_interpolation():
    assert _validated_forward_host("2001:0db8::1") == "[2001:db8::1]"


@pytest.mark.parametrize("value", ["", "1;id", "abc", "00000000001"])
def test_port_forward_rejects_non_decimal_session_ids(value):
    with pytest.raises(ValueError):
        list_live(object(), value)


@pytest.mark.parametrize("name,value", [("lport", 0), ("lport", 65536), ("rport", -1), ("rport", True)])
def test_port_forward_rejects_invalid_ports(name, value):
    kwargs = {"session_id": "1", "lport": 8080, "rhost": "127.0.0.1", "rport": 80}
    kwargs[name] = value
    with pytest.raises(ValueError):
        add_forward(object(), **kwargs)


class _FakeSession:
    def write(self, command):
        self.command = command

    def read(self):
        return "SOCAT_PID=42"


class _FakeSessions:
    def __init__(self):
        self.session_id = None
        self.handle = _FakeSession()

    def session(self, session_id):
        self.session_id = session_id
        return self.handle


class _FakeRpc:
    def __init__(self):
        self.sessions = _FakeSessions()


class _FakeClient:
    def __init__(self):
        self.rpc = _FakeRpc()

    def connect(self):
        return self.rpc


def test_add_forward_interpolates_only_canonical_values(monkeypatch):
    client = _FakeClient()
    commands = []
    monkeypatch.setattr("whaxon.core.portfwd._exec", lambda _rpc, command, wait=2.5: commands.append(command) or "SOCAT_PID=42")
    forward = add_forward(client, "1", 8080, "EXAMPLE.COM.", 443)
    assert forward.rhost == "example.com"
    assert client.rpc.sessions.session_id == "1"
    assert commands[0] == "nohup socat TCP-LISTEN:8080,fork,reuseaddr TCP:example.com:443 >/dev/null 2>&1 & echo SOCAT_PID=$!"
    # The fixed command contains shell operators by design; the assertion is
    # that the canonicalized host is the only user value interpolated into it.
    assert "EXAMPLE.COM." not in commands[0]


def test_remove_forward_rejects_malicious_pid():
    with pytest.raises(ValueError):
        remove_forward(object(), Forward("1", 8080, "127.0.0.1", 80, target_pid=-4))
