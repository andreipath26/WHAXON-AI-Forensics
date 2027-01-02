"""Core-derived network confinement policy for one active V2 attempt."""
from __future__ import annotations

import hashlib
import ipaddress
import json
import re
from typing import Any
from urllib.parse import urlsplit

from .workflow import WorkflowPlan

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_MAX_PORTS = 4096
_MAX_PORT_RANGE_WIDTH = 16384
_MAX_PACKET_BUDGET = 10000


class NetworkPolicyError(PermissionError):
    """The persisted V2 task cannot be represented as a bounded network policy."""


def _ports(value: Any, label: str) -> list[int]:
    if not isinstance(value, (list, tuple, set)):
        raise NetworkPolicyError(f"{label} must be a collection of ports")
    items = list(value)
    if len(items) > _MAX_PORTS:
        raise NetworkPolicyError(f"{label} exceeds the per-task port budget")
    result: set[int] = set()
    for port in items:
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise NetworkPolicyError(f"{label} contains an invalid port")
        result.add(port)
    return sorted(result)


def validate_network_policy(value: Any) -> dict[str, Any]:
    """Validate a policy obtained from Core IPC before privileged setup."""
    if not isinstance(value, dict) or value.get("version") != 1:
        raise NetworkPolicyError("network policy version is invalid")
    mode = value.get("mode")
    if mode not in {"l3", "l2"}:
        raise NetworkPolicyError("network policy mode is invalid")
    target_ips = value.get("target_ips")
    if not isinstance(target_ips, list) or not target_ips or len(target_ips) > 32:
        raise NetworkPolicyError("network policy has no bounded pinned target set")
    canonical_ips = []
    for item in target_ips:
        try:
            address = ipaddress.ip_address(item)
        except (ValueError, TypeError) as exc:
            raise NetworkPolicyError("network policy target address is invalid") from exc
        if not address.is_global and not address.is_private:
            raise NetworkPolicyError("network policy target address class is unsupported")
        canonical_ips.append(address.compressed)
    if len(set(canonical_ips)) != len(canonical_ips):
        raise NetworkPolicyError("network policy target addresses are duplicated")
    tcp_ports = _ports(value.get("tcp_ports", []), "tcp_ports")
    udp_ports = _ports(value.get("udp_ports", []), "udp_ports")
    raw_remote_targets = value.get("remote_effect_targets", [])
    if not isinstance(raw_remote_targets, list) or len(raw_remote_targets) > 256:
        raise NetworkPolicyError("remote effect target list is invalid")
    # A local task namespace can constrain the proxy server connection, but it
    # cannot constrain requests emitted by a remote HTTP proxy.  Do not accept
    # a policy that merely records those destinations as if nftables/BPF could
    # enforce them.  A future receipt-capable proxy transport must introduce a
    # new policy version and an explicit provider contract.
    if raw_remote_targets:
        raise NetworkPolicyError(
            "remote proxy effects require a receipt-capable provider contract; "
            "the current local network policy cannot enforce them"
        )
    remote_effect_targets = []
    for entry in raw_remote_targets:
        if not isinstance(entry, dict) or set(entry) != {"url", "port", "target_ips"}:
            raise NetworkPolicyError("remote effect target entry is malformed")
        url = entry.get("url")
        port = entry.get("port")
        ips_value = entry.get("target_ips")
        if (not isinstance(url, str) or not url or len(url) > 2048
                or type(port) is not int or not 1 <= port <= 65535
                or not isinstance(ips_value, list) or not ips_value or len(ips_value) > 32):
            raise NetworkPolicyError("remote effect target fields are invalid")
        try:
            parsed_url = urlsplit(url)
        except ValueError as exc:
            raise NetworkPolicyError("remote effect target URL is invalid") from exc
        if (parsed_url.scheme not in {"http", "https"} or not parsed_url.hostname
                or parsed_url.username is not None or parsed_url.password is not None
                or parsed_url.fragment or parsed_url.port != port):
            raise NetworkPolicyError("remote effect target URL is not an exact HTTP(S) endpoint")
        canonical_remote_ips = []
        for address_text in ips_value:
            try:
                address = ipaddress.ip_address(address_text)
            except (TypeError, ValueError) as exc:
                raise NetworkPolicyError("remote effect target address is invalid") from exc
            if not (address.is_global or address.is_private):
                raise NetworkPolicyError("remote effect target address class is unsupported")
            canonical_remote_ips.append(address.compressed)
        if len(set(canonical_remote_ips)) != len(canonical_remote_ips):
            raise NetworkPolicyError("remote effect target addresses are duplicated")
        remote_effect_targets.append({
            "url": url, "port": port, "target_ips": sorted(canonical_remote_ips),
        })
    raw_tcp_ranges = value.get("tcp_port_ranges", [])
    if not isinstance(raw_tcp_ranges, list) or len(raw_tcp_ranges) > 4:
        raise NetworkPolicyError("tcp_port_ranges must contain at most four explicit ranges")
    tcp_port_ranges = []
    for item in raw_tcp_ranges:
        if (not isinstance(item, (list, tuple)) or len(item) != 2
                or type(item[0]) is not int or type(item[1]) is not int
                or not 1 <= item[0] <= item[1] <= 65535
                or item[1] - item[0] + 1 > _MAX_PORT_RANGE_WIDTH):
            raise NetworkPolicyError("TCP port range is invalid or exceeds its bound")
        tcp_port_ranges.append([item[0], item[1]])
    if len(tcp_ports) + sum(high - low + 1 for low, high in tcp_port_ranges) > _MAX_PORTS + _MAX_PORT_RANGE_WIDTH:
        raise NetworkPolicyError("TCP port list and ranges exceed the per-task port budget")
    ip_protocols = value.get("ip_protocols", [])
    if not isinstance(ip_protocols, list) or len(ip_protocols) > 32 or any(type(number) is not int or not 0 <= number <= 255 for number in ip_protocols):
        raise NetworkPolicyError("network policy IP protocol numbers are invalid")
    if set(ip_protocols) & {1, 6, 17, 58}:
        raise NetworkPolicyError("TCP, UDP, ICMPv4, and ICMPv6 require typed port or type selectors")
    icmp_types = value.get("icmp_types", [])
    if not isinstance(icmp_types, list) or len(icmp_types) > 16:
        raise NetworkPolicyError("network policy ICMP types are invalid")
    if any(type(number) is not int or not 0 <= number <= 255 for number in icmp_types):
        raise NetworkPolicyError("network policy ICMP type is invalid")
    packet_budget = value.get("packet_budget", 1)
    if type(packet_budget) is not int or not 1 <= packet_budget <= _MAX_PACKET_BUDGET:
        raise NetworkPolicyError("network policy packet budget is invalid")
    interval_s = value.get("interval_s", 0.0)
    if isinstance(interval_s, bool) or not isinstance(interval_s, (int, float)) or not 0 <= interval_s <= 60:
        raise NetworkPolicyError("network policy interval is invalid")
    policy = {
        "version": 1,
        "mode": mode,
        "plan_id": value.get("plan_id"),
        "task_id": value.get("task_id"),
        "attempt_id": value.get("attempt_id"),
        "capability_id": value.get("capability_id"),
        "target_ips": sorted(canonical_ips),
        "tcp_ports": tcp_ports,
        "tcp_port_ranges": tcp_port_ranges,
        "udp_ports": udp_ports,
        "remote_effect_targets": remote_effect_targets,
        "icmp_types": sorted(set(icmp_types)),
        "ip_protocols": sorted(set(ip_protocols)),
        "packet_budget": packet_budget,
        "interval_s": float(interval_s),
        "timeout_s": value.get("timeout_s", 300.0),
    }
    for key in ("plan_id", "task_id", "attempt_id", "capability_id"):
        if not isinstance(policy[key], str) or not policy[key] or len(policy[key]) > 128:
            raise NetworkPolicyError(f"network policy {key} is invalid")
    timeout_s = policy["timeout_s"]
    if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)) or not 0 < timeout_s <= 3600:
        raise NetworkPolicyError("network policy timeout is invalid")
    policy["timeout_s"] = float(timeout_s)
    # The per-attempt kernel flow map holds at most 32768 exact tuples.
    # Bound address expansion here before the privileged service populates it.
    flow_tuple_count = len(canonical_ips) * (
        len(tcp_ports)
        + sum(high - low + 1 for low, high in tcp_port_ranges)
        + len(udp_ports) + len(icmp_types) + len(ip_protocols)
    )
    if flow_tuple_count > 32768:
        raise NetworkPolicyError("network policy exceeds the kernel exact-flow map capacity")
    if mode == "l3" and not (tcp_ports or udp_ports or icmp_types or ip_protocols):
        raise NetworkPolicyError("L3 policy has no approved protocol or destination port")
    if mode == "l2":
        interface = value.get("interface")
        protocol = value.get("protocol")
        kind = value.get("l2_packet_kind")
        ip_packet_protocols = {"tcp", "udp", "dns", "dhcp", "rip", "icmp", "igmp", "ospf", "ip"}
        if kind == 4:
            if protocol not in ip_packet_protocols:
                raise NetworkPolicyError("L2 IPv4 packet protocol is invalid")
            if value.get("ether_type") != 0x0800:
                raise NetworkPolicyError("L2 IPv4 packets require EtherType IPv4")
            if not (tcp_ports or udp_ports or icmp_types or ip_protocols):
                raise NetworkPolicyError("L2 IPv4 packet has no exact protocol selector")
            if len(canonical_ips) != 1 or ":" in canonical_ips[0]:
                raise NetworkPolicyError("L2 IPv4 policy requires one exact IPv4 target")
        elif kind in {1, 2, 3}:
            expected_protocol = {1: "arp", 2: "rarp", 3: "ethernet"}[kind]
            if protocol != expected_protocol:
                raise NetworkPolicyError("L2 packet kind does not match protocol")
        else:
            raise NetworkPolicyError("L2 packet kind is invalid")
        if not isinstance(interface, str) or not _ID_RE.fullmatch(interface):
            raise NetworkPolicyError("L2 interface name is invalid")
        mac_re = re.compile(r"^(?:[0-9a-f]{2}:){5}[0-9a-f]{2}$")
        source_mac = value.get("source_mac", "").lower()
        target_mac = value.get("target_mac", "").lower()
        if not mac_re.fullmatch(source_mac) or not mac_re.fullmatch(target_mac):
            raise NetworkPolicyError("L2 MAC address is invalid")
        if kind in {1, 2} and value.get("ether_type") != ({1: 0x0806, 2: 0x8035}[kind]):
            raise NetworkPolicyError("ARP/RARP EtherType is invalid")
        if kind == 3 and (type(value.get("ether_type")) is not int or not 0 <= value["ether_type"] <= 65535):
            raise NetworkPolicyError("Ethernet EtherType is invalid")
        broadcast = value.get("broadcast_approved")
        multicast = value.get("multicast_approved", False)
        if type(broadcast) is not bool or type(multicast) is not bool:
            raise NetworkPolicyError("L2 group-address approval is invalid")
        is_broadcast = target_mac == "ff:ff:ff:ff:ff:ff"
        is_multicast = bool(int(target_mac.split(":", 1)[0], 16) & 1) and not is_broadcast
        if is_broadcast != broadcast:
            raise NetworkPolicyError("L2 broadcast address and explicit approval do not match")
        if is_multicast != multicast:
            raise NetworkPolicyError("L2 multicast address and explicit approval do not match")
        if kind == 4:
            target_ip = ipaddress.IPv4Address(canonical_ips[0])
            if target_ip.is_multicast:
                octets = target_ip.packed
                expected_mac = "01:00:5e:%02x:%02x:%02x" % (octets[1] & 0x7f, octets[2], octets[3])
                if not is_multicast or target_mac != expected_mac:
                    raise NetworkPolicyError("L2 multicast MAC does not match the exact IPv4 group")
            elif is_multicast:
                raise NetworkPolicyError("L2 multicast MAC requires an exact IPv4 multicast target")
        arp_operation = value.get("arp_operation")
        if (kind == 1 and type(arp_operation) is not int) or (kind == 2 and type(arp_operation) is not int):
            raise NetworkPolicyError("L2 ARP/RARP operation is required")
        expected_operations = {1: {1, 2}, 2: {3}, 3: {0}, 4: {0}}
        if arp_operation is None and kind in {3, 4}:
            arp_operation = 0
        if arp_operation not in expected_operations[kind]:
            raise NetworkPolicyError("L2 ARP/RARP operation is invalid")
        arp_target = None
        if kind in {1, 2}:
            try:
                arp_target = str(ipaddress.IPv4Address(value.get("arp_target_ipv4")))
            except (ValueError, TypeError) as exc:
                raise NetworkPolicyError("L2 ARP target IPv4 is invalid") from exc
        policy.update({
            "l2_packet_kind": kind,
            "arp_operation": arp_operation,
            "protocol": protocol,
            "interface": interface,
            "source_mac": source_mac,
            "target_mac": target_mac,
            "ether_type": value["ether_type"],
            "arp_target_ipv4": arp_target,
            "broadcast_approved": broadcast,
            "multicast_approved": multicast,
        })
    return policy


def _target_host(target: str) -> tuple[str, int | None, str]:
    if not isinstance(target, str) or not target or target != target.strip():
        raise NetworkPolicyError("task target is not normalized")
    candidate = target if "://" in target else "//" + target
    try:
        parsed = urlsplit(candidate)
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise NetworkPolicyError("task target URL is invalid") from exc
    if (
        not host
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or parsed.query
        or parsed.netloc.endswith(":")
        or port == 0
    ):
        raise NetworkPolicyError("task target authority is not canonical")
    scheme = parsed.scheme.lower()
    if port is None and scheme in {"http", "https"}:
        port = 443 if scheme == "https" else 80
    return host, port, scheme


def _task_ports(core, task, manifest) -> tuple[list[int], list[int], list[int]]:
    capability_id = task.capability_id
    if capability_id == "network.packet.inject":
        from ..adapters.nemesis import normalize_nemesis_packet_spec
        raw = task.inputs.get("packet_spec", task.inputs)
        spec = normalize_nemesis_packet_spec(raw, task.target)
        protocol = spec["protocol"]
        if spec["layer"] == "l2":
            return [], [], []
        if protocol == "tcp":
            return [spec["destination_port"]], [], []
        if protocol == "udp":
            return [], [spec["destination_port"]], []
        if protocol == "dns":
            return [], [spec.get("destination_port", 53)], []
        if protocol == "dhcp":
            return [], [67, 68], []
        if protocol == "icmp":
            mode = spec.get("icmp_mode", "echo")
            types = {"echo": 8, "mask": 17, "unreachable": 3, "time_exceeded": 11, "redirect": 5, "timestamp": 13}
            value = spec.get("icmp_type", types.get(mode))
            if type(value) is not int or not 0 <= value <= 255:
                raise NetworkPolicyError("Nemesis ICMP type is invalid")
            return [], [], [value]
        # Other typed probes are represented by an exact IP protocol number.
        return [], [], []

    if capability_id.startswith("session.smb."):
        return [445], [], []
    if capability_id.startswith("session.ssh."):
        port = task.inputs.get("port", 22)
        if type(port) is not int or not 1 <= port <= 65535:
            raise NetworkPolicyError("SSH requires a valid TCP port")
        return [port], [], []
    if capability_id.startswith("session.wmi."):
        # DCOM endpoint mapper and SMB transport are exact fixed ports. Its
        # separately approved bounded dynamic RPC interval is carried in the
        # policy range field and enforced by nft plus exact BPF flow tuples.
        smb_port = task.inputs.get("port", 445)
        low = task.inputs.get("rpc_port_min")
        high = task.inputs.get("rpc_port_max")
        if (type(smb_port) is not int or not 1 <= smb_port <= 65535
                or type(low) is not int or type(high) is not int
                or not 1 <= low <= high <= 65535
                or high - low + 1 > 16384):
            raise NetworkPolicyError("WMI requires an explicit RPC port interval of at most 16384 ports")
        return sorted(set([135, smb_port])), [], []
    if capability_id == "tool.hashcat" or capability_id == "tool.echo":
        raise NetworkPolicyError("offline/local capability does not need network confinement")

    _host, target_port, _scheme = _target_host(task.target)
    tool_id = capability_id.removeprefix("tool.") if capability_id.startswith("tool.") else ""
    argv: list[str] = []
    if tool_id:
        if tool_id == "hydra":
            values = task.inputs
            raw_port: object = values.get("port")
            hydra_port: int | None
            if raw_port is None:
                hydra_port = None
            elif isinstance(raw_port, int) and not isinstance(raw_port, bool):
                if type(raw_port) is not int:
                    raise NetworkPolicyError("Hydra task has no exact approved service port")
                hydra_port = raw_port
            else:
                raise NetworkPolicyError("Hydra task has no exact approved service port")
            if hydra_port is None:
                service = values.get("service", "")
                defaults = {
                    "ftp": 21, "ssh": 22, "telnet": 23, "smtp": 25,
                    "http-get": 80, "http-head": 80, "http-post": 80,
                    "https-get": 443, "https-head": 443, "https-post": 443,
                    "smb": 445, "smb2": 445, "rdp": 3389,
                    "mysql": 3306, "mssql": 1433, "postgres": 5432,
                    "imap": 143, "imaps": 993, "pop3": 110, "pop3s": 995,
                    "ldap": 389, "ldaps": 636, "vnc": 5900,
                }
                hydra_port = defaults.get(service)
            if hydra_port is None:
                hydra_port = target_port
            if type(hydra_port) is not int:
                raise NetworkPolicyError("Hydra task has no exact approved service port")
            return [hydra_port], [], []
        try:
            argv = core.runner.build_argv(tool_id, task.target)
        except Exception as exc:
            raise NetworkPolicyError("could not reconstruct the provider's pinned argv") from exc
    from .port_filter import extract_argv_ports
    ports = sorted(set(extract_argv_ports(argv)))
    if target_port is not None:
        ports = sorted(set(ports) | {target_port})
    if not ports:
        defaults = {
            "dig": 53, "dnsrecon": 53, "dnsenum": 53, "dnsx": 53,
            "whois": 43, "ssh": 22, "smbclient": 445,
        }
        if tool_id in defaults:
            ports = [defaults[tool_id]]
    if not ports:
        raise NetworkPolicyError("provider does not declare an exact remote port set")
    lowered = {str(item).lower() for item in argv}
    is_udp = tool_id in {"dig", "dnsrecon", "dnsenum", "dnsx"} or "-su" in lowered or "--udp" in lowered
    has_tcp = not is_udp or "-st" in lowered or "-ss" in lowered or "-sa" in lowered
    return (ports if has_tcp else [], ports if is_udp else [], [])


def derive_approved_task_network_policy(
    core,
    *,
    plan_id: str,
    task_id: str,
    attempt_id: str,
) -> dict[str, Any]:
    """Derive a kernel policy only from an active, exact, approved persisted task."""
    context = core.store.workflow_attempt_context(attempt_id)
    if (
        not isinstance(context, dict) or context.get("plan_id") != plan_id
        or context.get("task_id") != task_id or context.get("attempt_id") != attempt_id
    ):
        raise NetworkPolicyError("network policy requires the exact active workflow attempt")
    row = core.store.get_workflow_plan(plan_id)
    if row is None or row.get("status") == "cancel_requested":
        raise NetworkPolicyError("network policy plan is stopped or unavailable")
    core.store.verify_workflow_plan_integrity(plan_id)
    plan = WorkflowPlan.from_dict(row["plan"])
    if plan.digest != row.get("digest"):
        raise NetworkPolicyError("network policy plan digest does not match")
    matches = [task for task in plan.tasks if task.id == task_id]
    if len(matches) != 1:
        raise NetworkPolicyError("network policy task is ambiguous")
    task = matches[0]
    object.__setattr__(task, "_plan_id", plan_id)
    object.__setattr__(task, "_attempt_id", attempt_id)
    if not core.authorize_workflow_task_for_plan(plan_id, task):
        raise NetworkPolicyError("current task authorization is revoked or invalid")
    scope = core.scope
    scope.load()
    if not scope.check_for_pinned_execution(task.target).allowed:
        raise NetworkPolicyError("task target is out of current scope")
    try:
        resolution = core.providers.resolve_task(task, require_installed=True)
        manifest = resolution.manifest
    except Exception as exc:
        raise NetworkPolicyError("task provider is unavailable") from exc
    capability_id = manifest.capability_id
    if capability_id == "network.packet.inject":
        from ..adapters.nemesis import nemesis_l2_policy, normalize_nemesis_packet_spec
        packet_spec = task.inputs.get("packet_spec", task.inputs)
        normalized = normalize_nemesis_packet_spec(packet_spec, task.target)
        if normalized["layer"] == "l2":
            raw_policy = nemesis_l2_policy(packet_spec, task.target, timeout_s=task.timeout_s)
            # Network policy target_ips are the approved target only; the
            # separately allowlisted interface is checked by the root service.
            raw_policy.update({
                "target_ips": [task.target],
                "plan_id": plan_id,
                "task_id": task_id,
                "attempt_id": attempt_id,
                "capability_id": capability_id,
                "timeout_s": min(float(task.timeout_s), float(manifest.timeout_s)),
            })
            return validate_network_policy(raw_policy)
        tcp_ports, udp_ports, icmp_types = _task_ports(core, task, manifest)
        ip_protocols = []
        if normalized["protocol"] in {"igmp", "ospf", "ip"}:
            ip_protocols = [2 if normalized["protocol"] == "igmp" else 89 if normalized["protocol"] == "ospf" else normalized["ip_protocol_number"]]
        elif normalized["protocol"] == "rip":
            udp_ports = [normalized.get("destination_port", 520)]
    else:
        tcp_ports, udp_ports, icmp_types = _task_ports(core, task, manifest)
        ip_protocols = []
    if not (tcp_ports or udp_ports or icmp_types or ip_protocols):
        raise NetworkPolicyError("task has no network protocol policy")
    host, _target_port, _scheme = _target_host(task.target)
    checked = []
    for port in sorted(set(tcp_ports + udp_ports)) or [53]:
        resolved = scope.resolve_for_execution(host, port=port)
        if not resolved.allowed or not resolved.addresses:
            raise NetworkPolicyError("scope did not provide pinned destination addresses for every approved port")
        checked.append(resolved)
    baseline = {str(ipaddress.ip_address(a.sockaddr[0].split("%", 1)[0])) for a in checked[0].addresses}
    for result in checked[1:]:
        current = {str(ipaddress.ip_address(a.sockaddr[0].split("%", 1)[0])) for a in result.addresses}
        if current != baseline:
            raise NetworkPolicyError("scope DNS pin differs across approved ports")
    resolved = checked[0]
    target_ips = []
    for address in resolved.addresses:
        try:
            parsed = ipaddress.ip_address(address.sockaddr[0].split("%", 1)[0])
        except (ValueError, AttributeError, IndexError) as exc:
            raise NetworkPolicyError("scope returned an invalid pinned address") from exc
        if not (parsed.is_global or parsed.is_private):
            raise NetworkPolicyError("scope returned a non-routable destination address")
        target_ips.append(parsed.compressed)
    tcp_port_ranges = []
    if capability_id.startswith("session.wmi."):
        tcp_port_ranges = [[task.inputs["rpc_port_min"], task.inputs["rpc_port_max"]]]
    remote_effect_targets = []
    if capability_id == "tool.hydra":
        service_name = task.inputs.get("service")
        raw_urls = task.inputs.get("secondary_targets", [])
        if not isinstance(raw_urls, list) or len(raw_urls) > 256:
            raise NetworkPolicyError("Hydra secondary target list is invalid")
        if raw_urls:
            raise NetworkPolicyError(
                "Hydra proxy-side effects are not executable: the local network "
                "policy cannot constrain requests emitted by the remote proxy"
            )
        if raw_urls and service_name not in {"http-proxy", "http-proxy-urlenum"}:
            raise NetworkPolicyError("Hydra secondary target URLs are only valid for proxy services")
        for remote_url in raw_urls:
            if not isinstance(remote_url, str) or not remote_url or remote_url != remote_url.strip():
                raise NetworkPolicyError("Hydra secondary URL is not normalized")
            try:
                parsed_remote = urlsplit(remote_url)
                remote_host = parsed_remote.hostname
                remote_port = parsed_remote.port
            except ValueError as exc:
                raise NetworkPolicyError("Hydra secondary URL is invalid") from exc
            if (parsed_remote.scheme not in {"http", "https"} or not remote_host
                    or parsed_remote.username is not None or parsed_remote.password is not None
                    or parsed_remote.fragment):
                raise NetworkPolicyError("Hydra secondary target must be an absolute HTTP(S) URL")
            if remote_port is None:
                remote_port = 443 if parsed_remote.scheme == "https" else 80
            remote_resolution = scope.resolve_for_execution(remote_host, port=remote_port)
            if not remote_resolution.allowed or not remote_resolution.addresses:
                raise NetworkPolicyError("Hydra secondary destination is outside current pinned scope")
            remote_ips = sorted({
                str(ipaddress.ip_address(address.sockaddr[0].split("%", 1)[0])).replace("%", "")
                for address in remote_resolution.addresses
            })
            remote_effect_targets.append({
                "url": remote_url, "port": remote_port, "target_ips": remote_ips,
            })
    raw_policy = {
        "version": 1,
        "mode": "l3",
        "plan_id": plan_id,
        "task_id": task_id,
        "attempt_id": attempt_id,
        "capability_id": capability_id,
        "target_ips": sorted(set(target_ips)),
        "tcp_ports": tcp_ports,
        "tcp_port_ranges": tcp_port_ranges,
        "udp_ports": udp_ports,
        "remote_effect_targets": remote_effect_targets,
        "icmp_types": icmp_types,
        "ip_protocols": ip_protocols,
        "packet_budget": 10000,
        "interval_s": 0.0,
        "timeout_s": min(float(task.timeout_s), float(manifest.timeout_s)),
    }
    return validate_network_policy(raw_policy)


def network_policy_digest(policy: dict[str, Any]) -> str:
    canonical = json.dumps(policy, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(canonical).hexdigest()
