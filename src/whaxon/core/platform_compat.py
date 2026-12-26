"""Cross-platform archive (A238) and Docker Desktop compatibility checks (A240)."""
from __future__ import annotations

import platform
from pathlib import Path


def check_docker_desktop_compatibility(
    *,
    system: str | None = None,
    docker_socket: str | Path = "/var/run/docker.sock",
    is_wsl: bool = False,
) -> dict[str, object]:
    """Assess Docker Desktop / container-runtime compatibility without mutating host."""
    sys_name = (system or platform.system()).strip()
    sock = Path(docker_socket)
    sock_present = sock.exists()
    supported = sys_name in {"Linux", "Darwin", "Windows"}
    notes: list[str] = []
    if sys_name == "Windows" and not is_wsl:
        notes.append("Docker Desktop on Windows requires WSL2 backend for Linux confinement")
    if not sock_present:
        notes.append(f"Docker socket not detected at {sock}")
    return {
        "system": sys_name,
        "is_wsl": is_wsl,
        "supported_host_os": supported,
        "docker_socket_present": sock_present,
        "ready": supported and sock_present,
        "notes": notes,
    }
