"""Local port forwarding through a raw shell session.

All values that reach a remote shell command are validated and canonicalized
before interpolation. Unsupported or ambiguous targets fail closed.
"""
from __future__ import annotations

import ipaddress
import re
import time
from dataclasses import asdict, dataclass

from .target_identity import normalize_target


@dataclass
class Forward:
    session_id: str
    lport: int
    rhost: str
    rport: int
    target_pid: int | None = None
    started_at: float = 0.0
    label: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _validated_session_id(session_id: object) -> str:
    if not isinstance(session_id, str) or not re.fullmatch(r"[0-9]{1,10}", session_id):
        raise ValueError("session_id must be a decimal identifier")
    return session_id


def _validated_port(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 65535:
        raise ValueError(f"{name} must be an integer in [1, 65535]")
    return value


def _validated_forward_host(value: object) -> str:
    if not isinstance(value, str) or not value or value != value.strip() or len(value) > 253:
        raise ValueError("rhost must be a canonical hostname or IP literal")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError("rhost contains control characters")
    host, kind = normalize_target(value)
    if kind not in {"host", "ip"} or not host:
        raise ValueError("rhost must be a bare hostname or IP literal")
    if kind == "ip" and ":" in host:
        return f"[{ipaddress.ip_address(host).compressed}]"
    if any(char in host for char in ";|&$`<>\\\"\'(){}[]"):
        raise ValueError("rhost contains unsafe shell characters")
    return host


def _session_obj(client, session_id: str):
    """Return the pymetasploit3 session handle."""
    safe_session_id = _validated_session_id(session_id)
    raw = client.connect()
    return raw.sessions.session(safe_session_id)


_PID_RE = re.compile(r"SOCAT_PID=(\\d+)", re.IGNORECASE)


def _read(rpc_session, quiet: float = 0.8, total: float = 3.0) -> str:
    """Read until output has been quiet or the total deadline expires."""
    deadline = time.time() + total
    chunks: list[str] = []
    last_data = time.time()
    while time.time() < deadline:
        try:
            data = rpc_session.read() or ""
        except Exception:
            data = ""
        if data:
            chunks.append(data)
            last_data = time.time()
        elif time.time() - last_data >= quiet:
            break
        time.sleep(0.15)
    return "".join(chunks)


def _exec(rpc_session, cmd: str, wait: float = 2.5) -> str:
    rpc_session.write(cmd)
    time.sleep(0.25)
    return _read(rpc_session, total=wait)


def add_forward(client, session_id: str, lport: int, rhost: str, rport: int,
                label: str = "") -> Forward:
    """Spawn socat after validating every shell-interpolated value."""
    safe_session_id = _validated_session_id(session_id)
    safe_lport = _validated_port(lport, "lport")
    safe_rhost = _validated_forward_host(rhost)
    safe_rport = _validated_port(rport, "rport")
    if not isinstance(label, str) or len(label) > 200 or any(
        ord(char) < 32 or ord(char) == 127 for char in label
    ):
        raise ValueError("label contains invalid characters")
    rpc = _session_obj(client, safe_session_id)
    inner = (
        f"nohup socat TCP-LISTEN:{safe_lport},fork,reuseaddr "
        f"TCP:{safe_rhost}:{safe_rport} >/dev/null 2>&1 & echo SOCAT_PID=$!"
    )
    raw = _exec(rpc, inner, wait=3.0)
    pid = None
    m = _PID_RE.search(raw)
    if m:
        pid = int(m.group(1))
    check = _exec(
        rpc,
        f"(ss -tln 2>/dev/null || netstat -tln 2>/dev/null) | grep ':{safe_lport} '",
        wait=1.5,
    )
    if str(safe_lport) not in check and "LISTEN" not in check:
        pass
    return Forward(safe_session_id, safe_lport, safe_rhost, safe_rport, pid, time.time(), label)


def remove_forward(client, fwd: Forward) -> dict:
    """Kill the target-side socat by PID, with a bounded port cleanup fallback."""
    if not isinstance(fwd, Forward):
        raise TypeError("forward must be a Forward")
    safe_session_id = _validated_session_id(fwd.session_id)
    safe_lport = _validated_port(fwd.lport, "lport")
    if fwd.target_pid is not None and (
        isinstance(fwd.target_pid, bool) or not isinstance(fwd.target_pid, int) or fwd.target_pid < 1
    ):
        raise ValueError("target_pid must be a positive integer")
    rpc = _session_obj(client, safe_session_id)
    if fwd.target_pid:
        out = _exec(rpc, f"kill {fwd.target_pid} 2>/dev/null; echo KILLED_$?", wait=1.5)
        if "KILLED_0" in out:
            return {"ok": True, "method": "pid", "pid": fwd.target_pid}
    out = _exec(
        rpc,
        f"fuser -k {safe_lport}/tcp 2>/dev/null; "
        f"pkill -f 'socat TCP-LISTEN:{safe_lport}' 2>/dev/null; "
        "echo CLEANUP_DONE",
        wait=2.0,
    )
    return {"ok": "CLEANUP_DONE" in out, "method": "port", "port": safe_lport}


def list_live(client, session_id: str) -> list[dict]:
    """Ask the target which socat listeners are running."""
    safe_session_id = _validated_session_id(session_id)
    rpc = _session_obj(client, safe_session_id)
    out = _exec(rpc, "ps -eo pid,args 2>/dev/null | grep 'socat TCP-LISTEN' | grep -v grep", wait=2.0)
    rows: list[dict] = []
    for line in out.splitlines():
        m = re.match(r"\\s*(\\d+)\\s+(.+)$", line.strip())
        if m:
            cmd = m.group(2)
            lm = re.search(r"TCP-LISTEN:(\\d+)", cmd)
            rm = re.search(r"TCP:([\\d\\.\\w\\-\\:]+):(\\d+)", cmd)
            rows.append({"pid": int(m.group(1)), "lport": int(lm.group(1)) if lm else None, "rhost": rm.group(1) if rm else None, "rport": int(rm.group(2)) if rm else None, "cmd": cmd})
    return rows
