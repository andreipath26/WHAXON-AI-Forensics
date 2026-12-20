"""Desktop destination matches the live default UI without requiring Qt."""
from urllib.parse import urlsplit

from whaxon.core import Core
from whaxon.interfaces.gui import embed
from whaxon.interfaces.web.server import AsyncRunner, JobRegistry, create_app


def test_desktop_destination_matches_default_and_renders_supplied_ui(tmp_path, monkeypatch):
    monkeypatch.setenv("WHAXON_DATA", str(tmp_path))
    core = Core(tmp_path)
    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    app.config["TESTING"] = True
    client = app.test_client()

    destination = urlsplit(embed.URL)
    assert destination.hostname == "127.0.0.1"
    assert destination.port == 5001
    root = client.get("/")
    assert root.status_code == 302
    assert root.headers["Location"] == destination.path == "/ui-v2"
    response = client.get(destination.path)
    assert response.status_code == 200
    assert b'data-path="dashboard-zero-state"' in response.data
    # Existing users of the reference route keep compatibility.
    assert client.get("/ui").status_code == 200


def test_desktop_restarts_are_idempotent_for_owned_child(tmp_path, monkeypatch):
    monkeypatch.setenv("WHAXON_DATA", str(tmp_path))
    parent_popen = embed.subprocess.Popen
    spawns = []

    def spawn_inert_child(command, **kwargs):
        spawns.append(command)
        assert "--daemon" not in command
        assert kwargs["env"]["WHAXON_DATA"] == str(tmp_path)
        assert kwargs["env"]["WHAXON_HOST"] == "127.0.0.1"
        assert "WHAXON_TRUST_PROXY" not in kwargs["env"]
        return parent_popen([
            embed.sys.executable, "-u", "-c",
            "import os,time; print('WHAXON_DESKTOP_READY '+os.environ['WHAXON_DESKTOP_READY_NONCE'], flush=True); time.sleep(60)",
        ], **kwargs)

    monkeypatch.setenv("WHAXON_TRUST_PROXY", "1")
    monkeypatch.setenv("WHAXON_HOST", "0.0.0.0")
    monkeypatch.setattr(embed.subprocess, "Popen", spawn_inert_child)
    server = embed.EmbeddedServer()
    try:
        assert server.start(timeout=5)
        assert server.is_running()
        child = server._proc
        assert server.start(timeout=5)
        assert server._proc is child
        assert len(spawns) == 1
    finally:
        assert server.stop()
    assert child.poll() is not None
    assert not server.is_running()


def test_desktop_rejects_unacknowledged_child_and_stops_it(tmp_path, monkeypatch):
    monkeypatch.setenv("WHAXON_DATA", str(tmp_path))
    parent_popen = embed.subprocess.Popen
    children = []

    def spawn_inert_child(command, **kwargs):
        child = parent_popen([
            embed.sys.executable, "-u", "-c",
            "import time; print('WHAXON_DESKTOP_READY wrong', flush=True); time.sleep(60)",
        ], **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(embed.subprocess, "Popen", spawn_inert_child)
    server = embed.EmbeddedServer()
    assert not server.start(timeout=0.3)
    assert not server.is_running()
    assert children[0].poll() is not None
    assert "not reused" in server.error
    assert "wrong" in server.log_path.read_text()


def test_desktop_existing_listener_is_neither_adopted_nor_stopped(monkeypatch):
    import socket

    import pytest

    from whaxon.interfaces.web import server as web_server

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind((embed.HOST, 0))
        listener.listen()
        monkeypatch.setattr(embed, "PORT", listener.getsockname()[1])
        monkeypatch.setenv("WHAXON_DESKTOP_READY_NONCE", "test-nonce")

        def unexpected_app(*args, **kwargs):
            raise AssertionError("Core must not initialize on an occupied port")

        monkeypatch.setattr(web_server, "create_app_factory", unexpected_app)
        server = embed.EmbeddedServer()
        assert not server.is_running()
        with pytest.raises(OSError):
            embed._serve()
        assert server.stop()
        assert listener.fileno() != -1


def test_desktop_uses_platform_user_data_when_no_workspace(tmp_path, monkeypatch):
    import platformdirs

    monkeypatch.delenv("WHAXON_DATA", raising=False)
    monkeypatch.chdir(tmp_path)
    data = tmp_path / "user-data"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: data)
    assert embed._data_path() == data
    (tmp_path / "data").mkdir()
    assert embed._data_path() == tmp_path / "data"
