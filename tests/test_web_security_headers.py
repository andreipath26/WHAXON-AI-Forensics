"""Tests for baseline HTTP security headers (A086)."""
from __future__ import annotations

from whaxon.core import Core
from whaxon.interfaces.web.server import AsyncRunner, JobRegistry, create_app


async def test_security_headers_attached_to_responses(tmp_path) -> None:
    core = Core(data_dir=tmp_path / "data")
    await core.initialize(drain=False)
    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    client = app.test_client()

    resp = client.get("/api/health/simple")
    assert resp.status_code == 200
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert resp.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert resp.headers.get("Permissions-Policy") == "camera=(), microphone=(), geolocation=()"
    assert resp.headers.get("Cross-Origin-Opener-Policy") == "same-origin"
    assert resp.headers.get("Cross-Origin-Resource-Policy") == "same-origin"
    csp = resp.headers.get("Content-Security-Policy", "")
    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp


async def test_security_headers_present_on_ui_v2_routes(tmp_path) -> None:
    core = Core(data_dir=tmp_path / "data")
    await core.initialize(drain=False)
    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    client = app.test_client()

    resp = client.get("/ui-v2")
    assert resp.status_code == 200
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
