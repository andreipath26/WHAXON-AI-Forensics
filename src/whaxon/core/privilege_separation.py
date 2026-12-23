"""Execution privilege separation policy (A080)."""
from __future__ import annotations

from dataclasses import dataclass


class PrivilegeSeparationError(PermissionError):
    """Raised when an unprivileged worker attempts privileged execution."""


@dataclass(frozen=True)
class PrivilegeSeparationPolicy:
    worker_uid: int
    broker_socket: str = "/run/whaxon/provider-egress.sock"
    confinement_socket: str = "/run/whaxon-net/confinement.sock"

    def assert_unprivileged_worker(self) -> None:
        if self.worker_uid == 0:
            raise PrivilegeSeparationError("scanner worker must not run as root (uid 0)")
