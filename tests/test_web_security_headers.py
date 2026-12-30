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


async def test_ui_v2_inline_bootstrap_scripts_receive_a_response_nonce(tmp_path) -> None:
    core = Core(data_dir=tmp_path / "data")
    await core.initialize(drain=False)
    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    client = app.test_client()

    resp = client.get("/ui-v2/run")
    csp = resp.headers["Content-Security-Policy"]
    html = resp.get_data(as_text=True)
    nonce = csp.split("'nonce-", 1)[1].split("'", 1)[0]

    assert nonce
    assert f"script-src 'self' 'nonce-{nonce}'" in csp
    assert f'<script nonce="{nonce}"' in html
    script_policy = csp.split("script-src ", 1)[1].split(";", 1)[0]
    assert "'unsafe-inline'" not in script_policy


async def test_ui_v2_tailwind_configuration_is_inert_without_runtime(tmp_path) -> None:
    """The bundled UI must not execute a config for the removed CDN runtime."""
    core = Core(data_dir=tmp_path / "data")
    await core.initialize(drain=False)
    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    client = app.test_client()

    for route in ("/ui-v2/retest", "/ui-v2/settings", "/ui-v2/diagnostics"):
        html = client.get(route).get_data(as_text=True)
        assert '<script id="tailwind-config" type="text/plain">' in html
