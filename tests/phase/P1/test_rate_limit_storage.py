"""P1 rate-limit backend boundaries.

The default memory backend is intentionally process-local. Multi-worker
deployments must opt into a shared backend and the application must expose
that limitation explicitly.
"""

from __future__ import annotations

from whaxon.interfaces.web.server import _rate_limit_storage_config


def test_default_rate_limit_backend_is_explicitly_process_local(monkeypatch):
    monkeypatch.delenv("WHAXON_RATE_LIMIT_STORAGE_URI", raising=False)

    storage, shared, limitation = _rate_limit_storage_config()

    assert storage == "memory://"
    assert shared is False
    assert limitation == (
        "process-local; configure WHAXON_RATE_LIMIT_STORAGE_URI "
        "for multi-worker deployments"
    )


def test_shared_rate_limit_backend_is_explicitly_detected(monkeypatch):
    monkeypatch.setenv(
        "WHAXON_RATE_LIMIT_STORAGE_URI",
        "rediss://rate-limit.example.internal:6380/0",
    )

    storage, shared, limitation = _rate_limit_storage_config()

    assert storage == "rediss://rate-limit.example.internal:6380/0"
    assert shared is True
    assert limitation == "shared across workers"


def test_blank_rate_limit_backend_fails_back_to_process_local(monkeypatch):
    monkeypatch.setenv("WHAXON_RATE_LIMIT_STORAGE_URI", "   ")

    storage, shared, limitation = _rate_limit_storage_config()

    assert storage == "memory://"
    assert shared is False
    assert "process-local" in limitation
