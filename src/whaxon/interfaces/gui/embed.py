"""Own the desktop's foreground, loopback-only WHAXON web service.

Readiness travels through this child's private stdout pipe, not an arbitrary
TCP listener. An independently started service is never adopted or stopped.
"""
from __future__ import annotations

import os
import secrets
import socket
import subprocess
import sys
import threading
from pathlib import Path

HOST = "127.0.0.1"
PORT = 5001
URL = f"http://{HOST}:{PORT}/ui-v2"
_READY_PREFIX = b"WHAXON_DESKTOP_READY "


def _data_path() -> Path:
    configured = os.environ.get("WHAXON_DATA")
    if configured:
        return Path(configured).expanduser().resolve()
    # Keep an existing checkout/workspace's state rather than silently
    # migrating it. Installed GUI launches without a workspace use user data.
    existing = Path.cwd() / "data"
    if existing.is_dir():
        return existing.resolve()
    from platformdirs import user_data_path

    return user_data_path("whaxon", appauthor=False).resolve()


class EmbeddedServer:
    """Manage only the foreground process created by this desktop instance."""

    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._ready = threading.Event()
        self._reader: threading.Thread | None = None
        self.error = ""
        self.log_path: Path | None = None

    def is_running(self) -> bool:
        return bool(self._proc is not None and self._proc.poll() is None and self._ready.is_set())

    def _read_output(self, proc: subprocess.Popen, ready_line: bytes, ready: threading.Event) -> None:
        """Drain logs throughout the child's lifetime and accept its exact acknowledgement."""
        stream = proc.stdout
        assert stream is not None
        assert self.log_path is not None
        try:
            with self.log_path.open("ab") as log:
                for line in iter(stream.readline, b""):
                    if line.rstrip(b"\r\n") == ready_line:
                        ready.set()
                    else:
                        log.write(line)
                        log.flush()
        except OSError:
            # Never grant readiness when logging/startup handling failed.
            return
        finally:
            stream.close()

    def start(self, timeout: float = 15.0) -> bool:
        if self.is_running():
            return True
        if not self.stop():
            return False
        self.error = ""
        self._ready = threading.Event()
        try:
            data = _data_path()
            data.mkdir(parents=True, exist_ok=True)
            self.log_path = data / "whaxon-desktop.log"
            # Check writability before spawning and never use the installed
            # package directory as the runtime workspace.
            with self.log_path.open("ab"):
                pass
            env = os.environ.copy()
            env.update({"WHAXON_DATA": str(data), "WHAXON_HOST": HOST, "WHAXON_PORT": str(PORT)})
            # This is a direct local listener, never a trusted reverse proxy.
            env.pop("WHAXON_TRUST_PROXY", None)
            nonce = secrets.token_hex(32)
            env["WHAXON_DESKTOP_READY_NONCE"] = nonce
            proc = subprocess.Popen(
                [sys.executable, "-u", "-m", "whaxon.interfaces.gui.embed"],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            self._proc = proc
        except (OSError, RuntimeError) as exc:
            self.error = f"Unable to start the desktop service: {exc}"
            return False

        ready_line = _READY_PREFIX + nonce.encode("ascii")
        self._reader = threading.Thread(
            target=self._read_output, args=(proc, ready_line, self._ready), daemon=True,
        )
        self._reader.start()
        # A child which exits before acknowledgement should fail immediately.
        import time

        deadline = time.monotonic() + timeout
        while proc.poll() is None and time.monotonic() < deadline:
            if self._ready.wait(timeout=min(0.1, max(0, deadline - time.monotonic()))):
                if self.is_running():
                    return True
                break
        self.error = (
            f"Desktop service could not bind or initialize at {HOST}:{PORT}. "
            f"An existing listener is not reused. See {self.log_path}."
        )
        self.stop()
        return False

    def stop(self) -> bool:
        """Terminate only our own subprocess handle; never use a pidfile or process-name search."""
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired) as exc:
                if proc.poll() is None:
                    self.error = f"Unable to stop the desktop service: {exc}"
                    return False
        if self._reader is not None:
            self._reader.join(timeout=1)
        self._proc = None
        self._reader = None
        self._ready.clear()
        return True


def _serve() -> None:
    """Start the same app factory on a socket owned exclusively by this child.

    Reserve the address before initializing Core, so a busy port cannot trigger
    a second application/worker startup. No daemonization or OS-specific fork.
    """
    from waitress import create_server

    from whaxon.interfaces.web.server import create_app_factory

    nonce = os.environ.pop("WHAXON_DESKTOP_READY_NONCE", "")
    if not nonce:
        raise RuntimeError("The desktop service requires a parent readiness handshake")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if sys.platform == "win32":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind((HOST, PORT))
        app = create_app_factory(host=HOST, port=PORT)
        server = create_server(app, sockets=[listener])
        try:
            print(_READY_PREFIX.decode("ascii") + nonce, flush=True)
            server.run()
        finally:
            server.close()


if __name__ == "__main__":
    _serve()
