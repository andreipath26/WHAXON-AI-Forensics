"""P1 regression coverage for revocation of provider TLS sockets."""
from __future__ import annotations

import socket

from whaxon.core import provider_egress_broker as broker
from whaxon.core.provider_authorization import ProviderCapabilityClaims


class _FakeSocket:
    def __init__(self) -> None:
        self.closed = False
        self.connected_to = None

    def settimeout(self, _timeout) -> None:
        return None

    def connect(self, address) -> None:
        self.connected_to = address

    def close(self) -> None:
        self.closed = True


class _FakeTLSContext:
    def __init__(self, tls_socket: _FakeSocket) -> None:
        self.tls_socket = tls_socket

    def wrap_socket(self, _raw_socket, *, server_hostname):
        assert server_hostname == "provider.example"
        return self.tls_socket


class _FakeResponse:
    status = 200

    def isclosed(self):
        return False

    def read(self, _size):
        return b""

    def getheaders(self):
        return [("Content-Type", "text/plain")]


class _FakeConnection:
    def __init__(self, _host, _port, timeout):
        self.sock = None
        self.timeout = timeout

    def putrequest(self, *_args, **_kwargs):
        return None

    def putheader(self, *_args, **_kwargs):
        return None

    def endheaders(self, *_args, **_kwargs):
        return None

    def getresponse(self):
        return _FakeResponse()

    def close(self):
        if self.sock is not None:
            self.sock.close()


def _claims() -> ProviderCapabilityClaims:
    digest = "a" * 64
    return ProviderCapabilityClaims(
        issuer="issuer",
        audience="audience",
        plan_id="plan",
        plan_digest=digest,
        task_id="task",
        attempt_id="attempt",
        approval_id="approval",
        provider_id="provider",
        provider_version="1",
        manifest_fingerprint=digest,
        target="provider.example",
        target_digest=digest,
        request_digest=digest,
        scope_digest=digest,
        origin="https://provider.example",
        method="GET",
        path="/health",
        port=443,
        protocol="https",
        issued_at=100,
        expires_at=120,
        nonce="n" * 32,
    )


def test_https_request_unregisters_raw_and_tls_sockets(monkeypatch):
    raw_socket = _FakeSocket()
    tls_socket = _FakeSocket()
    created = []
    closed = []

    monkeypatch.setattr(
        broker, "_resolve_public",
        lambda *_args, **_kwargs: [(socket.AF_INET, ("203.0.113.10", 443))],
    )
    monkeypatch.setattr(broker.socket, "socket", lambda *_args, **_kwargs: raw_socket)
    monkeypatch.setattr(
        broker.ssl,
        "create_default_context",
        lambda: _FakeTLSContext(tls_socket),
    )
    monkeypatch.setattr(broker.http.client, "HTTPConnection", _FakeConnection)

    status, headers, body = broker._pinned_request(
        _claims(), {}, b"", 5.0,
        before_connect=lambda: True,
        on_socket_created=created.append,
        on_socket_closed=closed.append,
    )

    assert (status, headers, body) == (200, {"Content-Type": "text/plain"}, b"")
    assert created == [raw_socket, tls_socket]
    assert closed == [tls_socket, raw_socket]
    assert raw_socket.closed is True
    assert tls_socket.closed is True

