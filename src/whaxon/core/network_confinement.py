"""Authenticated client for per-task Linux network confinement."""
from __future__ import annotations

import http.client
import json
import os
import socket
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CONFINEMENT_SOCKET = "/run/whaxon-net/confinement.sock"
SERVICE_UID_FILE = "/run/whaxon-net/service.uid"


def _peer_uid(sock: socket.socket) -> int:
    if not hasattr(socket, "SO_PEERCRED"):
        raise RuntimeError("network confinement requires Linux Unix peer credentials")
    raw = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    _pid, uid, _gid = struct.unpack("3i", raw)
    return uid


@dataclass(frozen=True)
class NetworkLease:
    lease_id: str
    namespace_path: str
    policy_digest: str
    unit_name: str
    interface_name: str = ""


class NetworkConfinementClient:
    """Ask the privileged service to derive and provision an approved task policy.

    The caller sends only durable task identity. Destination addresses, protocols,
    ports, packet budgets, and any L2 allowlist are derived by Core from the
    persisted plan and current approval through Core Authorization IPC.
    """

    def __init__(
        self,
        socket_path: str = CONFINEMENT_SOCKET,
        *,
        expected_service_uid: int | None = 0,
        timeout: float = 10.0,
    ) -> None:
        self.socket_path = socket_path
        self.expected_service_uid = expected_service_uid
        self.timeout = timeout

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        data = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        try:
            sock.connect(self.socket_path)
            if self.expected_service_uid is not None:
                if _peer_uid(sock) != self.expected_service_uid:
                    raise PermissionError("network confinement service UID mismatch")
            conn = http.client.HTTPConnection("localhost", timeout=self.timeout)
            conn.sock = sock
            conn.putrequest("POST", path)
            conn.putheader("Host", "localhost")
            conn.putheader("Content-Type", "application/json")
            conn.putheader("Content-Length", str(len(data)))
            conn.endheaders(data)
            response = conn.getresponse()
            raw = response.read(64 * 1024 + 1)
            if len(raw) > 64 * 1024:
                raise RuntimeError("network confinement response exceeds its bound")
            if response.status >= 400:
                try:
                    error = json.loads(raw)
                    reason = error.get("error", "request denied")
                except Exception:
                    reason = "request denied"
                raise PermissionError(f"network confinement denied task: {reason}")
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise RuntimeError("network confinement response is malformed")
            return result
        finally:
            sock.close()

    def prepare(self, *, plan_id: str, task_id: str, attempt_id: str) -> NetworkLease:
        for name, value in (("plan_id", plan_id), ("task_id", task_id), ("attempt_id", attempt_id)):
            if not isinstance(value, str) or not value or value != value.strip() or len(value) > 128:
                raise ValueError(f"{name} must be a normalized identifier")
        result = self._post("/v1/prepare", {
            "plan_id": plan_id,
            "task_id": task_id,
            "attempt_id": attempt_id,
        })
        lease_id = result.get("lease_id")
        namespace_path = result.get("namespace_path", "")
        policy_digest = result.get("policy_digest")
        unit_name = result.get("unit_name")
        interface_name = result.get("interface_name", "")
        if (
            not isinstance(lease_id, str) or len(lease_id) != 32
            or not isinstance(namespace_path, str)
            or (namespace_path and not namespace_path.startswith("/run/netns/"))
            or not isinstance(policy_digest, str) or len(policy_digest) != 64
            or not isinstance(unit_name, str)
            or not __import__("re").fullmatch(r"whaxon-v2-[0-9a-f]{12}\\.slice", unit_name)
            or not isinstance(interface_name, str)
        ):
            raise RuntimeError("network confinement service returned an invalid lease")
        return NetworkLease(lease_id, namespace_path, policy_digest, unit_name, interface_name)

    def consume(self, lease_id: str, *, packet_count: int = 1) -> bool:
        if not isinstance(lease_id, str) or len(lease_id) != 32:
            raise ValueError("lease_id must be a 32-character token")
        if type(packet_count) is not int or packet_count < 1:
            raise ValueError("packet_count must be a positive integer")
        return self._post("/v1/consume", {
            "lease_id": lease_id, "packet_count": packet_count,
        }).get("consumed") is True

    def revoke(self, *, plan_id: str, task_id: str, attempt_id: str) -> int:
        for name, value in (("plan_id", plan_id), ("task_id", task_id), ("attempt_id", attempt_id)):
            if not isinstance(value, str) or not value:
                raise ValueError(f"{name} is required")
        return int(self._post("/v1/revoke", {
            "plan_id": plan_id, "task_id": task_id, "attempt_id": attempt_id,
        }).get("terminated", 0))

    def release(self, lease_id: str) -> bool:
        if not isinstance(lease_id, str) or len(lease_id) != 32:
            raise ValueError("lease_id must be a 32-character token")
        return self._post("/v1/release", {"lease_id": lease_id}).get("released") is True
