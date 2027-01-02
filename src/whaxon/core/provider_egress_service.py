"""Dedicated provider egress broker service entrypoint."""
from __future__ import annotations

import os
import pwd
import signal
import stat
from pathlib import Path

from .provider_authorization import (ProviderCapabilityAuthority, SqliteCapabilityNonceStore,
                                    _write_trusted_uid_file)
from .provider_authorization_ipc import CORE_AUTH_SOCKET, CoreAuthorizationIPCClient
from .provider_egress_broker import ProviderEgressBroker

BROKER_SOCKET = "/run/whaxon-egress/provider.sock"
BROKER_UID_PATH = "/run/whaxon-egress/broker.uid"
NONCE_DATABASE = "/var/lib/whaxon-egress/nonces.sqlite"
BROKER_ISSUER = "whaxon-provider-egress-broker"
BROKER_AUDIENCE = "whaxon-provider-egress-v1"
_MAX_CAPABILITY_KEY_BYTES = 4096


def _read_credential_bytes(path: Path) -> bytes:
    """Read a systemd credential without following an attacker-controlled link."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise RuntimeError("broker capability credential must be a regular file")
        if info.st_size > _MAX_CAPABILITY_KEY_BYTES:
            raise RuntimeError("broker capability credential is too large")
        with os.fdopen(fd, "rb") as stream:
            fd = -1
            value = stream.read(_MAX_CAPABILITY_KEY_BYTES + 1)
            if len(value) > _MAX_CAPABILITY_KEY_BYTES:
                raise RuntimeError("broker capability credential is too large")
            return value
    finally:
        if fd >= 0:
            os.close(fd)


def _write_runtime_key(path: Path, key_bytes: bytes) -> None:
    """Materialize the broker key with no symlink traversal and mode 0600."""
    if not isinstance(key_bytes, bytes) or not 32 <= len(key_bytes) <= _MAX_CAPABILITY_KEY_BYTES:
        raise ValueError("broker capability key must be between 32 and 4096 bytes")
    parent = path.parent
    if parent.is_symlink() or not parent.is_dir():
        raise RuntimeError("broker runtime key directory is not a real directory")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise RuntimeError("broker runtime key must be a regular file")
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as stream:
            fd = -1
            stream.write(key_bytes)
            stream.flush()
            os.fsync(stream.fileno())
    finally:
        if fd >= 0:
            os.close(fd)


def main() -> int:
    """Run with the dedicated systemd identity and credential-provided key."""
    credentials_dir = os.environ.get("CREDENTIALS_DIRECTORY")
    if not credentials_dir:
        raise RuntimeError("systemd broker credential directory is required")
    credential_key = Path(credentials_dir) / "capability-key"
    runtime_key = Path("/run/whaxon-egress/capability.key")
    key_bytes = _read_credential_bytes(credential_key)
    _write_runtime_key(runtime_key, key_bytes)
    authority = ProviderCapabilityAuthority.from_key_file(
        runtime_key, broker_uid=os.geteuid(),
        issuer=BROKER_ISSUER, audience=BROKER_AUDIENCE,
    )
    os.umask(0o077)
    _write_trusted_uid_file(BROKER_UID_PATH, os.geteuid())
    core = CoreAuthorizationIPCClient(socket_path=CORE_AUTH_SOCKET)
    broker = ProviderEgressBroker(
        BROKER_SOCKET,
        authority=authority,
        nonce_store=SqliteCapabilityNonceStore(NONCE_DATABASE),
        revalidate=core.revalidate,
        grant_resolver=core.derive,
        allow_loopback_http=True,
        allowed_client_uids={pwd.getpwnam("whaxon").pw_uid},
    )
    previous = {}

    def stop(_signum, _frame):
        broker.shutdown()

    for sig in (signal.SIGTERM, signal.SIGINT):
        previous[sig] = signal.signal(sig, stop)
    try:
        broker.serve_forever()
    finally:
        broker.shutdown()
        for sig, old in previous.items():
            signal.signal(sig, old)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
