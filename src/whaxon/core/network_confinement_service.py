"""Privileged per-task nftables/macvlan confinement service.

The service accepts only durable V2 attempt identities. It obtains the policy
from Core Authorization IPC, installs a cgroup-bound output filter before the
runner starts, and removes or kills the exact transient slice on revocation.
"""
from __future__ import annotations

import json
import os
import pwd
import re
import socket
import struct
import subprocess
import threading
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

from .network_policy import network_policy_digest, validate_network_policy
from .provider_authorization_ipc import CoreAuthorizationIPCClient

RUNTIME_DIR = Path("/run/whaxon-net")
SOCKET_PATH = str(RUNTIME_DIR / "confinement.sock")
SERVICE_UID_PATH = str(RUNTIME_DIR / "service.uid")
LEASES: dict[str, dict[str, Any]] = {}
LEASES_LOCK = threading.RLock()
SLICE_DIR = Path("/run/systemd/system")
NETNS_DIR = Path("/run/netns")
L2_CONFIG = Path("/etc/whaxon/network-confinement.json")
CGROUP_ROOT = Path("/sys/fs/cgroup")


def _peer_uid(sock: socket.socket) -> int:
    if not hasattr(socket, "SO_PEERCRED"):
        raise RuntimeError("confinement service requires Linux SO_PEERCRED")
    raw = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    _pid, uid, _gid = struct.unpack("3i", raw)
    return uid


def _run(argv: list[str], *, input_text: str | None = None, timeout: float = 15.0) -> str:
    if not argv or any(not isinstance(item, str) or "\0" in item for item in argv):
        raise ValueError("invalid confinement command")
    result = subprocess.run(
        argv, input=input_text, text=True, capture_output=True, timeout=timeout, check=False,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C"},
    )
    if result.returncode:
        raise RuntimeError(
            f"{Path(argv[0]).name} failed ({result.returncode}): "
            f"{(result.stderr or result.stdout)[-1000:]}"
        )
    return result.stdout


def _ensure_root() -> None:
    if os.geteuid() != 0:
        raise PermissionError("network confinement service must run as root")
    import shutil

    for binary in ("nft", "systemctl", "ip", "tc", "clang", "bpftool"):
        if not shutil.which(binary):
            raise FileNotFoundError(f"required network confinement binary is missing: {binary}")
    if not Path("/sys/fs/cgroup/cgroup.controllers").is_file():
        raise RuntimeError("network confinement requires a mounted cgroup v2 hierarchy")
    try:
        mounts = Path("/proc/self/mounts").read_text(encoding="ascii")
    except OSError as exc:
        raise RuntimeError("cannot verify required bpffs mount") from exc
    bpffs_mounted = any(
        len(fields := line.split()) >= 3
        and fields[1] == "/sys/fs/bpf"
        and fields[2] == "bpf"
        for line in mounts.splitlines()
    )
    if not bpffs_mounted:
        raise RuntimeError("network confinement requires bpffs mounted at /sys/fs/bpf")


def _safe_slice(lease_id: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{32}", lease_id):
        raise ValueError("invalid lease id")
    return "whaxon-v2-" + lease_id[:12] + ".slice"


def _cgroup_path(slice_name: str) -> str:
    """Return the historical path for compatibility-only callers.

    Production callers must use ``_create_systemd_slice``'s returned path.
    systemd is authoritative for the hierarchy: a slice can be installed
    below a different parent than the service's old hard-coded assumption.
    """
    if not re.fullmatch(r"whaxon-v2-[0-9a-f]{12}\.slice", slice_name):
        raise ValueError("invalid transient slice")
    return "system.slice/" + slice_name


def _cgroup_level(cgroup_path: str) -> int:
    parts = cgroup_path.strip("/").split("/")
    if not parts or any(not part for part in parts):
        raise ValueError("invalid active cgroup path")
    return len(parts)


def _active_systemd_cgroup(slice_name: str) -> str:
    """Resolve and verify the cgroup systemd actually created for a slice."""
    raw = _run([
        "systemctl", "show", slice_name,
        "--property=ControlGroup", "--value",
    ]).strip()
    if not raw.startswith("/") or "\n" in raw or "\x00" in raw:
        raise RuntimeError(f"systemd returned an invalid cgroup for {slice_name}")
    relative = raw.lstrip("/")
    cgroup = CGROUP_ROOT / relative
    if not cgroup.is_dir():
        raise RuntimeError(
            f"systemd cgroup for {slice_name} does not exist: {raw}"
        )
    return relative


def _nft_table(lease_id: str) -> str:
    return "whaxon_" + lease_id[:12]


def _nft_set(values: list[Any]) -> str:
    if not values:
        return ""
    return "{ " + ", ".join(str(value) for value in values) + " }"


def _nft_l3_script(
    policy: dict[str, Any], slice_name: str, lease_id: str, *,
    cgroup_path: str | None = None,
) -> str:
    cgroup = cgroup_path or _cgroup_path(slice_name)
    level = _cgroup_level(cgroup)
    table = _nft_table(lease_id)
    targets4 = [value for value in policy["target_ips"] if ":" not in value]
    targets6 = [value for value in policy["target_ips"] if ":" in value]
    rules: list[str] = []
    def add(family: str, target_expr: str, transport: str, ports: list[int]) -> None:
        if ports:
            rules.append(
                f'    socket cgroupv2 level {level} "{cgroup}" {family} daddr {target_expr} '
                f'{transport} dport {_nft_set(ports)} accept'
            )
        if transport == "tcp":
            for low, high in policy.get("tcp_port_ranges", []):
                rules.append(
                    f'    socket cgroupv2 level {level} "{cgroup}" {family} daddr {target_expr} '
                    f'tcp dport {low}-{high} accept'
                )
    for family, targets in (("ip", targets4), ("ip6", targets6)):
        if not targets:
            continue
        target_expr = _nft_set(targets)
        add(family, target_expr, "tcp", policy["tcp_ports"])
        add(family, target_expr, "udp", policy["udp_ports"])
        if family == "ip" and policy["icmp_types"]:
            rules.append(
                f'    socket cgroupv2 level {level} "{cgroup}" ip daddr {target_expr} '
                f'icmp type {_nft_set(policy["icmp_types"])} accept'
            )
        if policy.get("ip_protocols"):
            rules.append(
                f'    socket cgroupv2 level {level} "{cgroup}" {family} daddr {target_expr} '
                f'{family} protocol {_nft_set(policy["ip_protocols"])} accept'
            )
    # This final rule is the deny-by-default boundary for every socket assigned
    # to this task's systemd slice, including sockets using unapproved ports.
    rules.append(f'    socket cgroupv2 level {level} "{cgroup}" drop')
    return (
        f"table inet {table} {{\n"
        "  chain output {\n"
        "    type filter hook output priority -150; policy accept;\n"
        + "\n".join(rules) + "\n"
        "  }\n"
        "}\n"
    )


def _allowlisted_l2_interfaces() -> set[str]:
    path = L2_CONFIG
    st = path.lstat()
    if not path.is_file() or path.is_symlink() or st.st_uid != 0 or st.st_mode & 0o022:
        raise PermissionError("L2 interface allowlist must be a root-owned, non-writable regular file")
    raw = json.loads(path.read_text(encoding="utf-8"))
    values = raw.get("l2_interfaces") if isinstance(raw, dict) else None
    if not isinstance(values, list) or not values:
        raise ValueError("L2 interface allowlist is empty or malformed")
    result = set()
    for interface in values:
        if not isinstance(interface, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,32}", interface):
            raise ValueError("L2 interface allowlist contains an invalid name")
        result.add(interface)
    return result


def _create_systemd_slice(slice_name: str) -> str:
    path = SLICE_DIR / slice_name
    if path.exists() or path.is_symlink():
        raise FileExistsError("transient network slice already exists")
    content = (
        "[Unit]\nDescription=WHAXON per-task network confinement\n"
        "[Slice]\nCPUAccounting=yes\nMemoryAccounting=yes\nTasksMax=256\n"
    )
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    _run(["systemctl", "daemon-reload"])
    _run(["systemctl", "start", slice_name])
    return _active_systemd_cgroup(slice_name)


def _bytes_hex(value: bytes) -> list[str]:
    return [f"{byte:02x}" for byte in value]


def _bpftool_map_update(path: Path, key: bytes, value: bytes) -> None:
    _run(["bpftool", "map", "update", "pinned", str(path), "key", "hex", *_bytes_hex(key), "value", "hex", *_bytes_hex(value), "any"])


def _bpftool_map_updates(path: Path, entries: list[tuple[bytes, bytes]]) -> None:
    """Populate an exact-flow map in one bpftool process, including large approved RPC ranges."""
    if not entries:
        return
    if len(entries) > 32768:
        raise RuntimeError("BPF exact-flow map update exceeds its hard entry cap")
    commands = []
    for key, value in entries:
        commands.append(
            "map update pinned " + str(path)
            + " key hex " + " ".join(_bytes_hex(key))
            + " value hex " + " ".join(_bytes_hex(value)) + " any"
        )
    _run(["bpftool", "batch", "file", "-"], input_text="\n".join(commands) + "\n", timeout=180.0)


def _bpf_policy(policy: dict[str, Any]) -> bytes:
    import ipaddress
    import struct

    if policy["mode"] == "l3":
        return struct.pack("<II6s6sHHII", 1, policy["packet_budget"], b"\0" * 6, b"\0" * 6, 0, 0, 0, 0)
    source = bytes.fromhex(policy["source_mac"].replace(":", ""))
    target = bytes.fromhex(policy["target_mac"].replace(":", ""))
    kind = policy.get("l2_packet_kind")
    if kind in {1, 2}:
        target_ipv4 = policy.get("arp_target_ipv4")
    elif kind == 4:
        targets = policy.get("target_ips", [])
        if len(targets) != 1:
            raise RuntimeError("L2 IPv4 policy requires one exact target address")
        target_ipv4 = targets[0]
    else:
        target_ipv4 = None
    tpa = ipaddress.IPv4Address(target_ipv4).packed if target_ipv4 else b"\0" * 4
    operation = int(policy.get("arp_operation", 0))
    flags = (
        (1 if policy.get("broadcast_approved") else 0)
        | (2 if policy.get("multicast_approved") else 0)
    )
    return struct.pack("<II6s6sHH4sI", 2, policy["packet_budget"], source, target, policy["ether_type"], flags, tpa, operation)


def _bpf_l3_flow_entries(policy: dict[str, Any]) -> list[tuple[bytes, bytes]]:
    """Encode the exact IPv4/IPv6 flows, including bounded TCP ranges, for BPF."""
    import ipaddress
    import struct

    flows = []
    for address_text in policy["target_ips"]:
        address = ipaddress.ip_address(address_text)
        destination = address.packed + (b"\0" * (16 - len(address.packed)))
        family = 2 if address.version == 4 else 10
        for protocol, ports in ((6, policy["tcp_ports"]), (17, policy["udp_ports"])):
            for port in ports:
                flows.append((family, protocol, 1, port, destination))
        for low, high in policy.get("tcp_port_ranges", []):
            if high - low + 1 > 16384:
                raise RuntimeError("BPF TCP port range exceeds its approved hard cap")
            for port in range(low, high + 1):
                flows.append((family, 6, 1, port, destination))
        for icmp_type in policy["icmp_types"]:
            protocol = 1 if address.version == 4 else 58
            flows.append((family, protocol, 2, icmp_type, destination))
        for protocol in policy.get("ip_protocols", []):
            flows.append((family, protocol, 3, protocol, destination))
    if not flows:
        raise RuntimeError("BPF policy has no exact flow tuples")
    if len(flows) > 32768:
        raise RuntimeError("BPF policy exceeds exact-flow map capacity")
    return [
        (struct.pack("<IBBH16s", family, protocol, selector, value, destination), b"\1")
        for family, protocol, selector, value, destination in flows
    ]


def _compile_attach_bpf(
    policy: dict[str, Any], lease_id: str, slice_name: str, *,
    cgroup_path: str | None = None, namespace: str = "", interface: str = "",
) -> Path:
    import shutil
    import sysconfig

    clang = shutil.which("clang")
    bpftool = shutil.which("bpftool")
    if not clang or not bpftool:
        raise RuntimeError("clang and bpftool are required for packet-count enforcement")
    source = Path(__file__).resolve().parents[1] / "data" / "bpf" / "whaxon_packet_boundary.bpf.c"
    if not source.is_file():
        raise RuntimeError("WHAXON packet boundary BPF source is missing")
    # bpffs is a pin namespace, not a regular filesystem: clang cannot create
    # an ELF object below /sys/fs/bpf. Keep transient compiler output in the
    # normal service runtime directory and pin only loaded programs/maps into
    # bpffs.
    root = Path("/sys/fs/bpf/whaxon")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    work = root / lease_id
    work.mkdir(mode=0o700)
    runtime_root = Path("/run/whaxon-net")
    runtime_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    obj = runtime_root / f"{lease_id}.boundary.o"
    programs = work / "programs"
    maps = work / "maps"
    try:
        import platform

        clang_args = [clang, "-O2", "-g", "-target", "bpf"]
        arch = platform.machine().lower()
        if arch in {"x86_64", "amd64"}:
            clang_args.append("-D__x86_64__")
        elif arch in {"aarch64", "arm64"}:
            clang_args.append("-D__aarch64__")
        multiarch = sysconfig.get_config_var("MULTIARCH")
        include_dir = Path("/usr/include") / multiarch if multiarch else None
        if include_dir is not None and include_dir.is_dir():
            clang_args.extend(["-I", str(include_dir)])
        clang_args.extend(["-c", str(source), "-o", str(obj)])
        _run(clang_args)
        programs.mkdir(mode=0o700)
        maps.mkdir(mode=0o700)
        _run([bpftool, "prog", "loadall", str(obj), str(programs), "pinmaps", str(maps)])
    finally:
        obj.unlink(missing_ok=True)
    policy_map = maps / "policy_map"
    counter_map = maps / "packet_count_map"
    flow_map = maps / "l3_flow_map"
    if not policy_map.exists() or not counter_map.exists() or not flow_map.exists():
        raise RuntimeError("BPF object did not pin the required policy and budget maps")
    _bpftool_map_update(policy_map, b"\0\0\0\0", _bpf_policy(policy))
    _bpftool_map_update(counter_map, b"\0\0\0\0", b"\0" * 8)
    l2_ipv4 = policy["mode"] == "l2" and policy.get("l2_packet_kind") == 4
    if policy["mode"] == "l3" or l2_ipv4:
        _bpftool_map_updates(flow_map, _bpf_l3_flow_entries(policy))
        if policy["mode"] == "l3":
            active_path = cgroup_path or _cgroup_path(slice_name)
            cgroup = CGROUP_ROOT / active_path
            if not cgroup.is_dir():
                raise RuntimeError("per-task systemd cgroup is unavailable for BPF attachment")
            _run([bpftool, "cgroup", "attach", str(cgroup), "egress", "pinned", str(programs / "whaxon_l3_egress")])
            attached = _run([bpftool, "cgroup", "show", str(cgroup)])
            if "egress" not in attached:
                raise RuntimeError("BPF egress program attachment could not be verified")
            return work
    if not namespace or not interface:
        raise RuntimeError("L2 BPF attachment requires its isolated interface")
    _run(["ip", "netns", "exec", namespace, "tc", "qdisc", "add", "dev", interface, "clsact"])
    _run(["ip", "netns", "exec", namespace, "tc", "filter", "add", "dev", interface, "egress", "bpf", "direct-action", "pinned", str(programs / "whaxon_l2_egress")])
    show = _run(["ip", "netns", "exec", namespace, "tc", "filter", "show", "dev", interface, "egress"])
    if "bpf" not in show:
        raise RuntimeError("L2 BPF egress filter attachment could not be verified")
    return work


def _create_l3(policy: dict[str, Any], lease_id: str, slice_name: str) -> dict[str, str]:
    cgroup_path = _create_systemd_slice(slice_name)
    try:
        _run([
            "nft", "-f", "-"],
            input_text=_nft_l3_script(
                policy, slice_name, lease_id, cgroup_path=cgroup_path,
            ),
        )
        _compile_attach_bpf(
            policy, lease_id, slice_name, cgroup_path=cgroup_path,
        )
    except Exception:
        _kill_slice(slice_name)
        try:
            _run(["nft", "delete", "table", "inet", _nft_table(lease_id)])
        except Exception:
            pass
        try:
            import shutil
            pin_root = Path("/sys/fs/bpf/whaxon") / lease_id
            if pin_root.exists() and not pin_root.is_symlink():
                shutil.rmtree(pin_root)
        except Exception:
            pass
        try:
            (SLICE_DIR / slice_name).unlink(missing_ok=True)
            _run(["systemctl", "daemon-reload"])
        except Exception:
            pass
        raise
    return {"namespace_path": "", "interface_name": ""}


def _create_l2(policy: dict[str, Any], lease_id: str, slice_name: str) -> dict[str, str]:
    allowed = _allowlisted_l2_interfaces()
    interface = policy["interface"]
    if interface not in allowed:
        raise PermissionError("requested L2 interface is not operator-allowlisted")
    ns_name = "whaxon-" + lease_id[:12]
    iface_name = "wx" + lease_id[:10]
    namespace_path = str(NETNS_DIR / ns_name)
    _run(["ip", "netns", "add", ns_name])
    try:
        _run(["ip", "link", "add", "link", interface, "name", iface_name, "type", "macvlan", "mode", "bridge"])
        _run(["ip", "link", "set", iface_name, "netns", ns_name])
        _run(["ip", "netns", "exec", ns_name, "ip", "link", "set", "lo", "up"])
        _run(["ip", "netns", "exec", ns_name, "ip", "link", "set", iface_name, "up"])
        cgroup_path = _create_systemd_slice(slice_name)
        _compile_attach_bpf(
            policy, lease_id, slice_name, cgroup_path=cgroup_path,
            namespace=ns_name, interface=iface_name,
        )
        return {"namespace_path": namespace_path, "interface_name": iface_name}
    except Exception:
        # The macvlan may still be in the host namespace if moving it failed.
        try:
            _run(["ip", "link", "del", iface_name])
        except Exception:
            pass
        try:
            _run(["ip", "netns", "exec", ns_name, "ip", "link", "del", iface_name])
        except Exception:
            pass
        try:
            _run(["ip", "netns", "del", ns_name])
        except Exception:
            pass
        try:
            _kill_slice(slice_name)
        except Exception:
            pass
        try:
            import shutil
            pin_root = Path("/sys/fs/bpf/whaxon") / lease_id
            if pin_root.exists() and not pin_root.is_symlink():
                shutil.rmtree(pin_root)
        except Exception:
            pass
        try:
            (SLICE_DIR / slice_name).unlink(missing_ok=True)
            _run(["systemctl", "daemon-reload"])
        except Exception:
            pass
        raise


def _start(policy: dict[str, Any], *, plan_id: str, task_id: str, attempt_id: str) -> dict[str, Any]:
    lease_id = uuid.uuid4().hex
    slice_name = _safe_slice(lease_id)
    table = _nft_table(lease_id)
    if policy["mode"] == "l3":
        created = _create_l3(policy, lease_id, slice_name)
    else:
        created = _create_l2(policy, lease_id, slice_name)
    digest = network_policy_digest(policy)
    lease = {
        "lease_id": lease_id, "plan_id": plan_id, "task_id": task_id,
        "attempt_id": attempt_id, "slice_name": slice_name, "table": table,
        "policy": policy, "policy_digest": digest, "consumed": 0,
        "namespace_path": created["namespace_path"],
        "interface_name": created["interface_name"],
    }
    with LEASES_LOCK:
        LEASES[lease_id] = lease
    return {
        "lease_id": lease_id,
        "namespace_path": lease["namespace_path"],
        "interface_name": lease["interface_name"],
        "unit_name": slice_name,
        "policy_digest": digest,
    }


def _kill_slice(slice_name: str) -> None:
    try:
        _run(["systemctl", "kill", "--kill-whom=all", "--signal=KILL", slice_name])
    except Exception:
        pass
    try:
        _run(["systemctl", "stop", slice_name])
    except Exception:
        pass


def _stop(lease: dict[str, Any]) -> None:
    # Kill the exact per-attempt systemd slice before deleting its deny rule.
    _kill_slice(lease["slice_name"])
    try:
        _run(["nft", "delete", "table", "inet", lease["table"]])
    except Exception:
        pass
    namespace_path = lease.get("namespace_path")
    if namespace_path:
        try:
            ns_name = Path(namespace_path).name
            _run(["ip", "netns", "del", ns_name])
        except Exception:
            pass
    try:
        path = SLICE_DIR / lease["slice_name"]
        path.unlink(missing_ok=True)
        _run(["systemctl", "daemon-reload"])
    except Exception:
        pass
    try:
        import shutil
        pin_root = Path("/sys/fs/bpf/whaxon") / str(lease["lease_id"])
        if pin_root.exists() and not pin_root.is_symlink():
            shutil.rmtree(pin_root)
    except Exception as exc:
        raise RuntimeError("could not remove per-attempt BPF pins") from exc


class ConfinementServer(HTTPServer):
    address_family = socket.AF_UNIX
    allow_reuse_address = False

    def __init__(self, path: str, core_client: CoreAuthorizationIPCClient, allowed_uids: set[int]):
        self.bind_path = path
        self.core_client = core_client
        self.allowed_uids = frozenset(allowed_uids)
        # HTTPServer's public annotation requires a TCP (host, port) tuple.
        # server_bind below intentionally ignores it and binds the AF_UNIX path.
        super().__init__(("", 0), self.Handler)

    def server_bind(self):
        self.socket = socket.socket(self.address_family, self.socket_type)
        self.server_address = self.bind_path
        self.socket.bind(self.bind_path)
        os.chmod(self.bind_path, 0o660)
        import grp
        try:
            group_id = grp.getgrnam("whaxon-egress").gr_gid
        except KeyError as exc:
            raise RuntimeError("required whaxon-egress socket group is missing") from exc
        os.chown(self.bind_path, 0, group_id)
        self.server_activate()

    def get_request(self):
        connection, address = super().get_request()
        try:
            if _peer_uid(connection) not in self.allowed_uids:
                raise PermissionError("network confinement client UID is not authorized")
            return connection, address
        except Exception:
            connection.close()
            raise

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            owner = self.server
            try:
                if self.path not in {"/v1/prepare", "/v1/consume", "/v1/release", "/v1/revoke"}:
                    self.send_error(404)
                    return
                size = int(self.headers.get("Content-Length", "0"))
                if size <= 0 or size > 16 * 1024:
                    raise ValueError("confinement request size is invalid")
                payload = json.loads(self.rfile.read(size))
                if self.path == "/v1/prepare":
                    ids = {key: payload[key] for key in ("plan_id", "task_id", "attempt_id")}
                    for value in ids.values():
                        if not isinstance(value, str) or not value:
                            raise ValueError("task identity is incomplete")
                    policy = validate_network_policy(owner.core_client.derive_network_policy(**ids))
                    if (
                        policy["plan_id"] != ids["plan_id"]
                        or policy["task_id"] != ids["task_id"]
                        or policy["attempt_id"] != ids["attempt_id"]
                    ):
                        raise PermissionError("Core policy identity does not match request")
                    result = _start(policy, **ids)
                elif self.path == "/v1/consume":
                    lease_id = payload.get("lease_id")
                    packet_count = payload.get("packet_count", 1)
                    if not isinstance(lease_id, str) or type(packet_count) is not int or packet_count < 1:
                        raise ValueError("invalid consume request")
                    with LEASES_LOCK:
                        lease = LEASES.get(lease_id)
                        if lease is None:
                            raise PermissionError("network lease is unavailable")
                        current = validate_network_policy(owner.core_client.derive_network_policy(
                            lease["plan_id"], lease["task_id"], lease["attempt_id"],
                        ))
                        if network_policy_digest(current) != lease["policy_digest"]:
                            raise PermissionError("network policy changed or approval was revoked")
                        if lease["consumed"] + packet_count > current["packet_budget"]:
                            raise PermissionError("network packet budget exhausted")
                        lease["consumed"] += packet_count
                    result = {"consumed": True, "remaining": current["packet_budget"] - lease["consumed"]}
                elif self.path == "/v1/release":
                    lease_id = payload.get("lease_id")
                    with LEASES_LOCK:
                        lease = LEASES.pop(lease_id, None) if isinstance(lease_id, str) else None
                    if lease is not None:
                        _stop(lease)
                    result = {"released": lease is not None}
                else:
                    context = {key: payload.get(key) for key in ("plan_id", "task_id", "attempt_id")}
                    if not all(isinstance(v, str) and v for v in context.values()):
                        raise ValueError("revoke identity is incomplete")
                    victims = []
                    with LEASES_LOCK:
                        for lease_id, lease in list(LEASES.items()):
                            if all(lease.get(key) == value for key, value in context.items()):
                                victims.append(LEASES.pop(lease_id))
                    for lease in victims:
                        _stop(lease)
                    result = {"terminated": len(victims)}
                body = json.dumps(result, sort_keys=True, separators=(",", ":")).encode()
                self.send_response(200)
            except Exception as exc:
                body = json.dumps({"error": f"{type(exc).__name__}: {str(exc)[:240]}"}).encode()
                self.send_response(403)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _format, *_args):
            return


def _reconcile_owned_kernel_state() -> None:
    """Remove WHAXON-owned transient state left by a daemon crash."""
    try:
        table_output = _run(["nft", "list", "tables"])
        for line in table_output.splitlines():
            match = re.fullmatch(r"table inet (whaxon_[0-9a-f]{12})", line.strip())
            if match:
                _run(["nft", "delete", "table", "inet", match.group(1)])
    except Exception as exc:
        raise RuntimeError("could not reconcile WHAXON nft state") from exc
    try:
        ns_output = _run(["ip", "netns", "list"])
        for line in ns_output.splitlines():
            name = line.split()[0] if line.split() else ""
            if re.fullmatch(r"whaxon-[0-9a-f]{12}", name):
                _run(["ip", "netns", "del", name])
        link_output = _run(["ip", "-o", "link", "show"])
        for line in link_output.splitlines():
            match = re.match(r"\s*\d+: (wx[0-9a-f]{10})@", line)
            if match:
                _run(["ip", "link", "del", match.group(1)])
    except Exception as exc:
        raise RuntimeError("could not reconcile WHAXON network namespaces") from exc
    try:
        units = _run(["systemctl", "list-units", "--all", "--plain", "--no-legend", "whaxon-v2-*.slice"])
        for line in units.splitlines():
            unit = line.split()[0] if line.split() else ""
            if re.fullmatch(r"whaxon-v2-[0-9a-f]{12}\.slice", unit):
                _kill_slice(unit)
        for path in SLICE_DIR.glob("whaxon-v2-*.slice"):
            if re.fullmatch(r"whaxon-v2-[0-9a-f]{12}\.slice", path.name):
                path.unlink(missing_ok=True)
        _run(["systemctl", "daemon-reload"])
    except Exception as exc:
        raise RuntimeError("could not reconcile WHAXON transient slices") from exc


def main() -> int:
    _ensure_root()
    RUNTIME_DIR.mkdir(mode=0o755, parents=True, exist_ok=True)
    if RUNTIME_DIR.is_symlink():
        raise RuntimeError("network confinement runtime directory is a symlink")
    _reconcile_owned_kernel_state()
    try:
        import shutil
        bpf_root = Path("/sys/fs/bpf/whaxon")
        if bpf_root.exists() and not bpf_root.is_symlink():
            for child in bpf_root.iterdir():
                if re.fullmatch(r"[0-9a-f]{32}", child.name) and child.is_dir() and not child.is_symlink():
                    shutil.rmtree(child)
    except Exception as exc:
        raise RuntimeError("could not reconcile stale WHAXON BPF pins") from exc
    try:
        os.unlink(SOCKET_PATH)
    except FileNotFoundError:
        pass
    allowed = {pwd.getpwnam("whaxon").pw_uid}
    service_uid_path = Path(SERVICE_UID_PATH)
    service_uid_path.write_text(f"{os.geteuid()}\n", encoding="ascii")
    os.chmod(service_uid_path, 0o444)
    server = ConfinementServer(
        SOCKET_PATH, CoreAuthorizationIPCClient(), allowed,
    )
    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        server.server_close()
        for lease in list(LEASES.values()):
            _stop(lease)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
