"""Typed IPv4 packet construction for the libnet/Nemesis V2 broker.

Only structured protocol fields are accepted. Paths and shell fragments never
come from a workflow plan; binary payloads are passed as private placeholders
that the runner materializes in a protected per-task directory.
"""
from __future__ import annotations

import base64
import binascii
import ipaddress
import re
from typing import Any

from ..core.findings import Finding
from .base import Adapter
from .registry import register

_UPSTREAM_PROTOCOLS = frozenset({
    "arp", "rarp", "dns", "dhcp", "ethernet", "icmp", "igmp", "ip",
    "ospf", "rip", "tcp", "udp",
})
_L3_PROTOCOLS = frozenset({"dns", "dhcp", "icmp", "igmp", "ip", "ospf", "rip", "tcp", "udp"})
_MAC_RE = re.compile(r"^(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")
_IFNAME_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,32}$")
_FILE_PLACEHOLDERS = {
    "payload_b64": "@WHAXON_PAYLOAD@",
    "ip_options_b64": "@WHAXON_IP_OPTIONS@",
    "tcp_options_b64": "@WHAXON_TCP_OPTIONS@",
    "icmp_original_ip_options_b64": "@WHAXON_ICMP_ORIGINAL_IP_OPTIONS@",
}

_COMMON_FIELDS = {
    "protocol", "layer", "packet_count", "interval_s", "source_ipv4",
    "source_port", "destination_port", "source_mac", "destination_mac", "allow_broadcast", "allow_multicast", "ipv6", "source_ip", "ipv6_hop_limit",
    "interface", "payload_b64", "ip_options_b64", "tcp_options_b64",
    "ip_id", "ip_tos", "ip_ttl", "ip_fragment_flags",
    "ip_fragment_offset", "tcp_flags", "tcp_sequence", "tcp_ack",
    "tcp_window", "tcp_urgent", "icmp_mode", "icmp_type", "icmp_code",
    "icmp_id", "icmp_sequence", "icmp_gateway", "icmp_mask",
    "icmp_timestamp_transmit", "icmp_timestamp_reply_transmit", "icmp_timestamp_reply_received",
    "icmp_original_destination_ipv4", "icmp_original_source_ipv4",
    "icmp_original_fragment_flags", "icmp_original_fragment_offset",
    "icmp_original_tos", "icmp_original_ttl", "icmp_original_protocol_number",
    "icmp_original_ip_options_b64",
    "dns_tcp", "dns_id", "dns_flags", "dns_questions", "dns_answers",
    "dns_authorities", "dns_additional",
    "igmp_type", "igmp_response_code", "igmp_group",
    "ip_protocol_number",
    "rip_version", "rip_command", "rip_address_family", "rip_route",
    "rip_mask", "rip_metric", "rip_next_hop", "rip_domain", "rip_route_tag",
    "ospf_type", "ospf_router_id", "ospf_area_id", "ospf_neighbor",
    "ospf_dead_interval", "ospf_interval", "ospf_max_datagram_length",
    "ospf_exchange_type", "ospf_lsa_count", "ospf_link_state_id",
    "ospf_link_count", "ospf_link_id", "ospf_link_data", "ospf_link_type",
    "ospf_link_tos", "ospf_metric", "ospf_forward_address",
    "ospf_external_tag", "ospf_netmask", "ospf_attached_router",
    "ospf_lsa_age", "ospf_authorization_type", "ospf_options", "ospf_sequence",
    "ospf_advertising_router", "ospf_source_router_id", "ospf_summary_cost",
    "dhcp_opcode", "dhcp_flags", "dhcp_gateway", "dhcp_server",
    "dhcp_client", "dhcp_your_ip", "dhcp_client_mac",
    "ethernet_type", "arp_reply", "arp_solaris_target_mac",
    "arp_sender_mac", "arp_target_mac",
}
_PROTOCOL_FIELDS = {
    "arp": {"source_ipv4", "source_mac", "destination_mac", "interface",
            "payload_b64", "arp_reply", "arp_solaris_target_mac",
            "arp_sender_mac", "arp_target_mac"},
    "rarp": {"source_ipv4", "source_mac", "destination_mac", "interface",
             "payload_b64", "arp_sender_mac", "arp_target_mac"},
    "ethernet": {"source_mac", "destination_mac", "interface",
                 "payload_b64", "ethernet_type"},
    "tcp": {"source_ipv4", "source_port", "destination_port", "source_mac",
            "destination_mac", "interface", "payload_b64", "ip_options_b64",
            "tcp_options_b64", "ip_id", "ip_tos", "ip_ttl",
            "ip_fragment_flags", "ip_fragment_offset", "tcp_flags",
            "tcp_sequence", "tcp_ack", "tcp_window", "tcp_urgent"},
    "udp": {"source_ipv4", "source_port", "destination_port", "source_mac",
            "destination_mac", "interface", "payload_b64", "ip_options_b64",
            "ip_id", "ip_tos", "ip_ttl", "ip_fragment_flags",
            "ip_fragment_offset", "ipv6", "source_ip", "ipv6_hop_limit"},
    "dns": {"source_ipv4", "source_port", "destination_port", "source_mac",
            "destination_mac", "interface", "payload_b64", "ip_options_b64",
            "tcp_options_b64", "ip_id", "ip_tos", "ip_ttl",
            "ip_fragment_flags", "ip_fragment_offset", "tcp_flags",
            "tcp_sequence", "tcp_ack", "tcp_window", "tcp_urgent", "dns_tcp",
            "dns_id", "dns_flags", "dns_questions", "dns_answers",
            "dns_authorities", "dns_additional"},
    "dhcp": {"source_ipv4", "source_port", "destination_port", "source_mac",
             "destination_mac", "interface", "payload_b64", "ip_options_b64",
             "ip_id", "ip_tos", "ip_ttl", "ip_fragment_flags",
             "ip_fragment_offset", "dhcp_opcode", "dhcp_flags",
             "dhcp_gateway", "dhcp_server", "dhcp_client", "dhcp_your_ip",
             "dhcp_client_mac"},
    "icmp": {"source_ipv4", "source_mac", "destination_mac", "interface",
             "payload_b64", "ip_options_b64", "ip_id", "ip_tos", "ip_ttl",
             "ip_fragment_flags", "ip_fragment_offset", "icmp_mode",
             "icmp_type", "icmp_code", "icmp_id", "icmp_sequence",
             "icmp_gateway", "icmp_mask", "icmp_timestamp_transmit",
             "icmp_timestamp_reply_transmit", "icmp_timestamp_reply_received",
             "icmp_original_destination_ipv4", "icmp_original_source_ipv4",
             "icmp_original_fragment_flags", "icmp_original_fragment_offset",
             "icmp_original_tos", "icmp_original_ttl", "icmp_original_protocol_number",
             "icmp_original_ip_options_b64"},
    "igmp": {"source_ipv4", "source_mac", "destination_mac", "interface",
             "payload_b64", "ip_options_b64", "ip_id", "ip_tos", "ip_ttl",
             "ip_fragment_flags", "ip_fragment_offset", "igmp_type",
             "igmp_response_code", "igmp_group"},
    "ip": {"source_ipv4", "source_mac", "destination_mac", "interface",
           "payload_b64", "ip_options_b64", "ip_id", "ip_tos", "ip_ttl",
           "ip_fragment_flags", "ip_fragment_offset", "ip_protocol_number"},
    "rip": {"source_ipv4", "source_port", "destination_port", "source_mac",
            "destination_mac", "interface", "payload_b64", "ip_options_b64",
            "ip_id", "ip_tos", "ip_ttl", "ip_fragment_flags",
            "ip_fragment_offset", "rip_version", "rip_command",
            "rip_address_family", "rip_route", "rip_mask", "rip_metric",
            "rip_next_hop", "rip_domain", "rip_route_tag"},
    "ospf": {"source_ipv4", "source_mac", "destination_mac", "interface",
             "payload_b64", "ip_options_b64", "ip_id", "ip_tos", "ip_ttl",
             "ip_fragment_flags", "ip_fragment_offset", "ospf_type",
             "ospf_router_id", "ospf_area_id", "ospf_neighbor",
             "ospf_dead_interval", "ospf_interval", "ospf_max_datagram_length",
             "ospf_exchange_type", "ospf_lsa_count", "ospf_link_state_id",
             "ospf_link_count", "ospf_link_id", "ospf_link_data",
             "ospf_link_type", "ospf_link_tos", "ospf_metric",
             "ospf_forward_address", "ospf_external_tag", "ospf_netmask",
             "ospf_attached_router", "ospf_lsa_age", "ospf_authorization_type", "ospf_options", "ospf_sequence",
             "ospf_advertising_router", "ospf_source_router_id", "ospf_summary_cost"},
}

def _canonical_ipv4(value: Any, label: str) -> str:
    if not isinstance(value, str) or value != value.strip():
        raise ValueError(f"{label} must be a normalized IPv4 literal")
    try:
        address = ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError as exc:
        raise ValueError(f"{label} must be an IPv4 literal") from exc
    if str(address) != value:
        raise ValueError(f"{label} must use canonical IPv4 notation")
    return value


def _canonical_ipv6(value: Any, label: str) -> str:
    if not isinstance(value, str) or value != value.strip():
        raise ValueError(f"{label} must be a normalized IPv6 literal")
    try:
        address = ipaddress.IPv6Address(value)
    except ipaddress.AddressValueError as exc:
        raise ValueError(f"{label} must be an IPv6 literal") from exc
    if str(address) != value:
        raise ValueError(f"{label} must use canonical IPv6 notation")
    return value

def _integer(value: Any, label: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise ValueError(f"{label} must be an integer from {minimum} to {maximum}")
    return value


def normalize_nemesis_packet_spec(packet_spec: dict[str, Any], target: str) -> dict[str, Any]:
    """Validate a typed packet description and pin its sole IP destination."""
    if not isinstance(packet_spec, dict):
        raise ValueError("Nemesis packet_spec must be an object")
    if set(packet_spec) - _COMMON_FIELDS:
        raise ValueError("unexpected Nemesis packet field")
    protocol = packet_spec.get("protocol")
    if not isinstance(protocol, str) or protocol not in _UPSTREAM_PROTOCOLS:
        raise ValueError("unknown Nemesis protocol")
    layer = packet_spec.get("layer", "l3")
    if layer not in {"l2", "l3"}:
        raise ValueError("layer must be l2 or l3")
    ipv6 = packet_spec.get("ipv6", False)
    if not isinstance(ipv6, bool):
        raise ValueError("ipv6 must be boolean")
    if ipv6:
        if protocol != "udp" or layer != "l3":
            raise ValueError("Nemesis IPv6 is supported only for UDP at layer 3")
        _canonical_ipv6(target, "target")
    else:
        _canonical_ipv4(target, "target")
    if protocol in {"arp", "rarp", "ethernet"} and layer != "l2":
        raise ValueError(f"{protocol} requires the link layer")
    allowed = _PROTOCOL_FIELDS[protocol] | {"protocol", "layer", "packet_count", "interval_s"}
    if set(packet_spec) - allowed:
        raise ValueError(f"fields do not apply to Nemesis {protocol}")

    spec = dict(packet_spec)
    spec["layer"] = layer
    if layer == "l2" and protocol in _L3_PROTOCOLS:
        # L2 IP modes are carried only as exact Ethernet IPv4 frames. The
        # operator supplies the MAC/interface tuple; protocol ports/types are
        # separately pinned in the per-attempt kernel flow map.
        spec["ethernet_type"] = 0x0800
    count = _integer(spec.get("packet_count", 1), "packet_count", 1, 100)
    interval = spec.get("interval_s", 0.1)
    if isinstance(interval, bool) or not isinstance(interval, (int, float)) or not 0.1 <= interval <= 5:
        raise ValueError("interval_s must be from 0.1 to 5 seconds")
    if (count - 1) * float(interval) > 20:
        raise ValueError("packet_count and interval exceed the 20-second task ceiling")
    spec["packet_count"] = count
    spec["interval_s"] = float(interval)

    if "source_ipv4" in spec:
        spec["source_ipv4"] = _canonical_ipv4(spec["source_ipv4"], "source_ipv4")
    if "source_ip" in spec:
        spec["source_ip"] = _canonical_ipv6(spec["source_ip"], "source_ip") if ipv6 else _canonical_ipv4(spec["source_ip"], "source_ip")
    for field in ("icmp_original_destination_ipv4", "icmp_original_source_ipv4"):
        if field in spec:
            spec[field] = _canonical_ipv4(spec[field], field)
    for field in ("icmp_gateway", "icmp_mask", "igmp_group", "rip_route",
                  "rip_mask", "rip_next_hop", "ospf_router_id", "ospf_area_id",
                  "ospf_neighbor", "ospf_link_state_id", "ospf_link_id",
                  "ospf_link_data", "ospf_forward_address", "ospf_netmask",
                  "ospf_attached_router", "ospf_advertising_router", "ospf_source_router_id", "dhcp_gateway", "dhcp_server",
                  "dhcp_client", "dhcp_your_ip"):
        if field in spec and field in {
            "icmp_gateway", "igmp_group", "rip_route", "rip_mask",
            "rip_next_hop", "ospf_router_id", "ospf_area_id",
            "ospf_neighbor", "ospf_link_state_id", "ospf_link_id",
            "ospf_link_data", "ospf_forward_address", "ospf_netmask",
            "ospf_attached_router", "ospf_advertising_router", "ospf_source_router_id", "dhcp_gateway", "dhcp_server",
            "dhcp_client", "dhcp_your_ip",
        }:
            spec[field] = _canonical_ipv4(spec[field], field)
    for field in ("source_port", "destination_port"):
        if field in spec:
            spec[field] = _integer(spec[field], field, 1, 65535)
    if protocol in {"tcp", "udp"} and "destination_port" not in spec:
        raise ValueError(f"{protocol} requires destination_port")
    if protocol == "dns" and "destination_port" not in spec:
        spec["destination_port"] = 53
    if protocol in {"rip", "dhcp"} and "destination_port" not in spec:
        spec["destination_port"] = 520 if protocol == "rip" else 67
    if protocol in {"tcp", "udp", "dns", "rip", "dhcp"} and "destination_port" in spec:
        _integer(spec["destination_port"], "destination_port", 1, 65535)

    int_bounds = {
        "ip_id": (0, 65535), "ip_tos": (0, 255), "ip_ttl": (1, 255),
        "tcp_sequence": (0, 0xFFFFFFFF), "tcp_ack": (0, 0xFFFFFFFF),
        "tcp_window": (0, 65535), "tcp_urgent": (0, 65535),
        "icmp_type": (0, 255), "icmp_code": (0, 255),
        "icmp_id": (0, 65535), "icmp_sequence": (0, 65535),
        "icmp_timestamp_transmit": (0, 0xFFFFFFFF),
        "icmp_timestamp_reply_transmit": (0, 0xFFFFFFFF),
        "icmp_timestamp_reply_received": (0, 0xFFFFFFFF),
        "icmp_original_tos": (0, 255), "icmp_original_ttl": (1, 255),
        "icmp_original_protocol_number": (0, 255),
        "icmp_original_fragment_offset": (0, 8189),
        "dns_id": (0, 65535), "dns_flags": (0, 65535),
        "dns_questions": (0, 65535), "dns_answers": (0, 65535),
        "dns_authorities": (0, 65535), "dns_additional": (0, 65535),
        "igmp_type": (0, 255), "igmp_response_code": (0, 255),
        "ip_protocol_number": (0, 255), "rip_address_family": (0, 65535),
        "rip_metric": (1, 16), "rip_domain": (0, 65535),
        "rip_route_tag": (0, 65535), "ospf_dead_interval": (1, 3600),
        "ospf_interval": (1, 3600), "ospf_max_datagram_length": (0, 65535),
        "ospf_exchange_type": (0, 255), "ospf_lsa_count": (0, 100),
        "ospf_link_count": (0, 100), "ospf_link_type": (0, 255),
        "ospf_link_tos": (0, 255), "ospf_metric": (0, 0xFFFFFFFF),
        "ospf_external_tag": (0, 0xFFFFFFFF), "ospf_lsa_age": (0, 0xFFFF), "ospf_authorization_type": (0, 65535),
        "ospf_options": (0, 255), "ospf_sequence": (0, 0xFFFFFFFF),
        "ospf_summary_cost": (0, 0xFFFFFFFF),
        "dhcp_opcode": (1, 2), "dhcp_flags": (0, 65535),
        "ethernet_type": (0, 65535), "ip_fragment_offset": (0, 8189),
        "ipv6_hop_limit": (1, 255),
    }
    for field, (low, high) in int_bounds.items():
        if field in spec:
            spec[field] = _integer(spec[field], field, low, high)

    if "tcp_flags" in spec:
        flags = spec["tcp_flags"]
        if not isinstance(flags, list) or any(flag not in {"S", "A", "R", "P", "F", "U", "E", "C"} for flag in flags):
            raise ValueError("tcp_flags must be a list of supported flag letters")
        if len(set(flags)) != len(flags):
            raise ValueError("tcp_flags cannot contain duplicates")
    if "ip_fragment_flags" in spec:
        flags = spec["ip_fragment_flags"]
        if not isinstance(flags, list) or any(flag not in {"D", "M", "R"} for flag in flags):
            raise ValueError("ip_fragment_flags accepts D, M, and R")
        if len(set(flags)) != len(flags):
            raise ValueError("ip_fragment_flags cannot contain duplicates")
    if "icmp_original_fragment_flags" in spec:
        flags = spec["icmp_original_fragment_flags"]
        if not isinstance(flags, list) or any(flag not in {"D", "M", "R"} for flag in flags):
            raise ValueError("icmp_original_fragment_flags accepts D, M, and R")
        if len(set(flags)) != len(flags):
            raise ValueError("icmp_original_fragment_flags cannot contain duplicates")
    if ipv6:
        ipv4_only_fields = {"source_ipv4", "ip_options_b64", "ip_id", "ip_tos", "ip_ttl", "ip_fragment_flags", "ip_fragment_offset"}
        if set(spec) & ipv4_only_fields:
            raise ValueError("IPv6 UDP does not accept IPv4 header fields")
    elif "ipv6_hop_limit" in spec:
        raise ValueError("ipv6_hop_limit requires ipv6=true")
    if "dns_tcp" in spec and not isinstance(spec["dns_tcp"], bool):
        raise ValueError("dns_tcp must be boolean")
    if protocol == "dns" and spec.get("dns_tcp"):
        _integer(spec.get("destination_port", 53), "destination_port", 1, 65535)
    if "rip_version" in spec and spec["rip_version"] not in {1, 2}:
        raise ValueError("rip_version must be 1 or 2")
    if "rip_command" in spec and spec["rip_command"] not in {1, 2, 5, 6, 7}:
        raise ValueError("rip_command is unsupported")
    if "ospf_type" in spec and spec["ospf_type"] not in {"H", "D", "R", "U", "UR", "UN", "US", "UE"}:
        raise ValueError("ospf_type is unsupported")
    if "icmp_mode" in spec and spec["icmp_mode"] not in {"echo", "mask", "unreachable", "time_exceeded", "redirect", "timestamp"}:
        raise ValueError("icmp_mode is unsupported")

    for field in ("source_mac", "destination_mac", "arp_sender_mac",
                  "arp_target_mac", "dhcp_client_mac"):
        if field in spec and (
            not isinstance(spec[field], str) or not _MAC_RE.fullmatch(spec[field])
        ):
            raise ValueError(f"{field} must be a colon-separated MAC address")
        if field in spec:
            spec[field] = spec[field].lower()
    if "allow_broadcast" in spec and not isinstance(spec["allow_broadcast"], bool):
        raise ValueError("allow_broadcast must be boolean")
    if "allow_multicast" in spec and not isinstance(spec["allow_multicast"], bool):
        raise ValueError("allow_multicast must be boolean")
    for field in ("arp_reply", "arp_solaris_target_mac"):
        if field in spec and not isinstance(spec[field], bool):
            raise ValueError(f"{field} must be boolean")
    if layer == "l2":
        if protocol not in {"arp", "rarp", "ethernet"} | _L3_PROTOCOLS:
            raise ValueError("unsupported Nemesis L2 protocol")
        interface = spec.get("interface")
        if not isinstance(interface, str) or not _IFNAME_RE.fullmatch(interface):
            raise ValueError("L2 injection requires a bounded interface name")
        if "source_mac" not in spec or "destination_mac" not in spec:
            raise ValueError("L2 injection requires exact source_mac and destination_mac values")
        broadcast_mac = "ff:ff:ff:ff:ff:ff"
        destination_mac = spec["destination_mac"].lower()
        is_broadcast = destination_mac == broadcast_mac
        source_octet = int(spec["source_mac"].split(":", 1)[0], 16)
        destination_octet = int(destination_mac.split(":", 1)[0], 16)
        is_multicast = bool(destination_octet & 1) and not is_broadcast
        if is_broadcast:
            if spec.get("allow_broadcast") is not True:
                raise ValueError("L2 broadcast requires explicit allow_broadcast approval")
        elif spec.get("allow_broadcast") is True:
            raise ValueError("allow_broadcast applies only to the exact broadcast MAC")
        if is_multicast:
            if spec.get("allow_multicast") is not True:
                raise ValueError("L2 multicast requires explicit allow_multicast approval")
        elif spec.get("allow_multicast") is True:
            raise ValueError("allow_multicast applies only to an exact multicast MAC")
        if source_octet & 1 or spec["source_mac"] == "00:00:00:00:00:00":
            raise ValueError("L2 source_mac must be a nonzero unicast address")
        if protocol in _L3_PROTOCOLS:
            target_ip = ipaddress.IPv4Address(target)
            if is_multicast:
                if not target_ip.is_multicast:
                    raise ValueError("an L2 multicast MAC requires an exact IPv4 multicast target")
                octets = target_ip.packed
                expected_mac = "01:00:5e:%02x:%02x:%02x" % (octets[1] & 0x7f, octets[2], octets[3])
                if destination_mac != expected_mac:
                    raise ValueError("L2 multicast MAC does not match the exact IPv4 multicast target")
            elif target_ip.is_multicast:
                raise ValueError("an IPv4 multicast target requires its exact mapped L2 multicast MAC")
    elif "interface" in spec or "source_mac" in spec or "destination_mac" in spec:
        raise ValueError("interface and MAC fields require layer=l2")

    for field, max_bytes in (
        ("payload_b64", 65415), ("ip_options_b64", 40), ("tcp_options_b64", 40),
        ("icmp_original_ip_options_b64", 40),
    ):
        value = spec.get(field)
        if value is not None:
            if not isinstance(value, str) or len(value) > ((max_bytes + 2) // 3) * 4 + 8:
                raise ValueError(f"{field} is not valid bounded base64 data")
            try:
                raw = base64.b64decode(value, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise ValueError(f"{field} must be valid base64") from exc
            if len(raw) > max_bytes:
                raise ValueError(f"{field} exceeds its {max_bytes}-byte limit")
            if layer == "l2" and len(raw) > 1500:
                raise ValueError(f"{field} exceeds the 1500-byte L2 frame payload limit")
    if protocol in {"arp", "rarp"} and "arp_sender_mac" not in spec and "source_mac" not in spec:
        raise ValueError(f"{protocol} requires arp_sender_mac or source_mac")
    if protocol == "ospf" and "ospf_type" not in spec:
        raise ValueError("OSPF requires an explicit packet type")
    if protocol == "ospf":
        packet_type = spec["ospf_type"]
        if "ospf_router_id" in spec and "ospf_source_router_id" in spec:
            raise ValueError("use only one OSPF source router ID field")
        if "ospf_sequence" in spec and packet_type != "D":
            raise ValueError("ospf_sequence applies only to database description packets")
        if "ospf_lsa_count" in spec and packet_type != "U":
            raise ValueError("ospf_lsa_count applies only to link-state updates")
        if "ospf_summary_cost" in spec and packet_type not in {"U", "US"}:
            raise ValueError("ospf_summary_cost applies only to summary LSAs or updates")
        for field in ("ospf_dead_interval", "ospf_interval", "ospf_neighbor"):
            if field in spec and packet_type != "H":
                raise ValueError(f"{field} applies only to OSPF hello packets")
    if protocol == "ip" and "ip_protocol_number" not in spec:
        raise ValueError("IP injection requires ip_protocol_number")
    if protocol == "ethernet" and "ethernet_type" not in spec:
        raise ValueError("Ethernet injection requires ethernet_type")
    return spec


def _append(argv: list[str], flag: str, value: Any | None) -> None:
    if value is not None:
        argv.extend([flag, str(value)])


def nemesis_l2_policy(packet_spec: dict[str, Any], target: str, *, timeout_s: float) -> dict[str, Any]:
    """Derive exact L2 MAC and IPv4 tuple policy from approved typed inputs."""
    spec = normalize_nemesis_packet_spec(packet_spec, target)
    if spec["layer"] != "l2":
        raise ValueError("L2 policy requires layer=l2")
    protocol = spec["protocol"]
    if protocol not in {"arp", "rarp", "ethernet"} | _L3_PROTOCOLS:
        raise ValueError("unsupported L2 protocol")
    if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)) or not 0 < timeout_s <= 20:
        raise ValueError("L2 policy timeout must be from 0 to 20 seconds")

    tcp_ports: list[int] = []
    udp_ports: list[int] = []
    icmp_types: list[int] = []
    ip_protocols: list[int] = []
    if protocol == "tcp":
        tcp_ports = [spec["destination_port"]]
    elif protocol in {"udp", "dhcp", "rip"}:
        udp_ports = [spec["destination_port"]]
    elif protocol == "dns":
        if spec.get("dns_tcp"):
            tcp_ports = [spec["destination_port"]]
        else:
            udp_ports = [spec["destination_port"]]
    elif protocol == "icmp":
        mode_types = {
            "echo": 8, "mask": 17, "unreachable": 3,
            "time_exceeded": 11, "redirect": 5, "timestamp": 13,
        }
        icmp_types = [spec.get("icmp_type", mode_types[spec.get("icmp_mode", "echo")])]
    elif protocol == "igmp":
        ip_protocols = [2]
    elif protocol == "ip":
        ip_protocols = [spec["ip_protocol_number"]]
    elif protocol == "ospf":
        ip_protocols = [89]

    is_ipv4 = protocol in _L3_PROTOCOLS
    is_arp = protocol in {"arp", "rarp"}
    kind = 4 if is_ipv4 else {"arp": 1, "rarp": 2, "ethernet": 3}[protocol]
    ether_type = 0x0800 if is_ipv4 else (
        0x0806 if protocol == "arp" else
        0x8035 if protocol == "rarp" else
        spec["ethernet_type"]
    )
    return {
        "mode": "l2",
        "target_ipv4": target,
        "protocol": protocol,
        "l2_packet_kind": kind,
        "interface": spec["interface"],
        "source_mac": spec["source_mac"],
        "target_mac": spec["destination_mac"],
        "arp_target_ipv4": target if is_arp else None,
        # ARP opcodes: request=1, reply=2; RARP request=3.
        "arp_operation": (
            1 if protocol == "arp" and not spec.get("arp_reply") else
            2 if protocol == "arp" else
            3 if protocol == "rarp" else
            0
        ),
        "ether_type": ether_type,
        "tcp_ports": tcp_ports,
        "udp_ports": udp_ports,
        "icmp_types": icmp_types,
        "ip_protocols": ip_protocols,
        "broadcast_approved": bool(spec.get("allow_broadcast", False)),
        "multicast_approved": bool(spec.get("allow_multicast", False)),
        "packet_budget": spec["packet_count"],
        "interval_s": spec["interval_s"],
        "timeout_s": float(timeout_s),
    }


def build_nemesis_argv(
    *, target: str, protocol: str | None = None,
    destination_port: int | None = None,
    packet_spec: dict[str, Any] | None = None,
) -> list[str]:
    """Build argv from a closed typed protocol contract, never raw arguments."""
    if packet_spec is None:
        # Backwards compatibility for older broker callers.
        packet_spec = {"protocol": protocol}
        if destination_port is not None:
            packet_spec["destination_port"] = destination_port
    spec = normalize_nemesis_packet_spec(packet_spec, target)
    protocol = spec["protocol"]
    layer = spec["layer"]
    if layer == "l2" and protocol not in {"arp", "rarp", "ethernet"} | _L3_PROTOCOLS:
        raise ValueError("Nemesis L2 mode requires a supported exact packet policy")
    command_protocol = "arp" if protocol == "rarp" else protocol
    argv = ["nemesis", command_protocol]
    if protocol == "udp" and spec.get("ipv6"):
        argv.append("-6")
    if protocol != "ethernet":
        argv.extend(["-D", target])
    if layer == "l2":
        argv.extend(["-d", spec["interface"], "-H", spec.get("source_mac", spec.get("arp_sender_mac"))])
        argv.extend(["-M", spec["destination_mac"]])
        if protocol in {"arp", "rarp"}:
            if spec.get("arp_sender_mac"):
                argv.extend(["-h", spec["arp_sender_mac"]])
            if spec.get("arp_target_mac"):
                argv.extend(["-m", spec["arp_target_mac"]])
        else:
            argv.extend(["-T", str(spec["ethernet_type"])])
    # The runner invokes this builder once per packet and applies the
    # approved interval between invocations. Keep each child to one packet;
    # several upstream modes reuse -c/-i for protocol fields.
    if protocol not in {"dns", "icmp", "rip", "ospf"}:
        argv.extend(["-c", "1"])
    if protocol == "rarp":
        argv.append("-R")
    if protocol == "arp" and spec.get("arp_reply"):
        argv.append("-r")
    if protocol == "arp" and spec.get("arp_solaris_target_mac"):
        argv.append("-s")
    if protocol in {"tcp", "udp", "dns", "dhcp", "rip"}:
        source_address = spec.get("source_ip", spec.get("source_ipv4"))
        if source_address is not None:
            _append(argv, "-S", source_address)
        if protocol == "udp" and spec.get("ipv6"):
            _append(argv, "-H", spec.get("ipv6_hop_limit"))
        _append(argv, "-x", spec.get("source_port"))
        _append(argv, "-y", spec.get("destination_port"))

    if protocol in {"tcp", "dns"}:
        if "tcp_flags" in spec:
            argv.append("-f" + ("".join(spec["tcp_flags"]) or "-"))
        for field, flag in (("tcp_sequence", "-s"), ("tcp_ack", "-a"),
                            ("tcp_window", "-w"), ("tcp_urgent", "-u")):
            _append(argv, flag, spec.get(field))
        if spec.get("dns_tcp"):
            argv.append("-k")
        _append(argv, "-i", spec.get("dns_id"))
        _append(argv, "-g", spec.get("dns_flags"))
        _append(argv, "-q", spec.get("dns_questions"))
        _append(argv, "-b", spec.get("dns_answers"))
        _append(argv, "-A", spec.get("dns_authorities"))
        _append(argv, "-r", spec.get("dns_additional"))
    elif protocol == "udp":
        pass
    elif protocol == "dhcp":
        for field, flag in (
            ("dhcp_opcode", "-o"), ("dhcp_flags", "-f"),
            ("dhcp_gateway", "-g"), ("dhcp_server", "-s"),
            ("dhcp_client", "-C"), ("dhcp_your_ip", "-Y"),
            ("dhcp_client_mac", "-h"),
        ):
            _append(argv, flag, spec.get(field))
    elif protocol == "icmp":
        modes = {
            "echo": "E", "mask": "M", "unreachable": "U",
            "time_exceeded": "X", "redirect": "R", "timestamp": "T",
        }
        argv.extend(["-q" + modes[spec.get("icmp_mode", "echo")]])
        for field, flag in (
            ("icmp_type", "-i"), ("icmp_code", "-c"), ("icmp_id", "-e"),
            ("icmp_sequence", "-s"), ("icmp_gateway", "-G"),
            ("icmp_mask", "-m"),
            ("icmp_timestamp_reply_transmit", "-a"),
            ("icmp_original_destination_ipv4", "-b"),
            ("icmp_original_source_ipv4", "-B"),
            ("icmp_original_tos", "-j"), ("icmp_original_ttl", "-J"),
            ("icmp_original_protocol_number", "-p"),
        ):
            _append(argv, flag, spec.get(field))
        for field, flag in (
            ("icmp_timestamp_transmit", "-o"),
            ("icmp_timestamp_reply_received", "-r"),
        ):
            _append(argv, flag, spec.get(field))
        if "icmp_original_fragment_flags" in spec or "icmp_original_fragment_offset" in spec:
            original_fragment = list(spec.get("icmp_original_fragment_flags", []))
            if "icmp_original_fragment_offset" in spec:
                original_fragment.append(str(spec["icmp_original_fragment_offset"]))
            argv.extend(["-f", ",".join(original_fragment)])
        if "icmp_original_ip_options_b64" in spec:
            argv.extend(["-l", _FILE_PLACEHOLDERS["icmp_original_ip_options_b64"]])
    elif protocol == "igmp":
        for field, flag in (
            ("igmp_type", "-p"), ("igmp_response_code", "-r"),
            ("igmp_group", "-g"),
        ):
            _append(argv, flag, spec.get(field))
    elif protocol == "ip":
        _append(argv, "-p", spec["ip_protocol_number"])
    elif protocol == "rip":
        for field, flag in (
            ("rip_address_family", "-a"), ("rip_command", "-c"),
            ("rip_next_hop", "-h"), ("rip_route", "-i"),
            ("rip_mask", "-k"), ("rip_metric", "-m"),
            ("rip_domain", "-r"), ("rip_route_tag", "-R"),
            ("rip_version", "-V"),
        ):
            _append(argv, flag, spec.get(field))
    elif protocol == "ospf":
        packet_type = spec["ospf_type"]
        # -p takes the packet type as its argument (H/D/R/U/UR/UN/US/UE).
        argv.extend(["-p", packet_type])
        for field, flag in (
            ("ospf_area_id", "-A"),
            ("ospf_neighbor", "-N"), ("ospf_dead_interval", "-i"),
            ("ospf_interval", "-l"),
            ("ospf_max_datagram_length", "-z"),
            ("ospf_exchange_type", "-x"), ("ospf_lsa_count", "-B"),
            ("ospf_link_state_id", "-L"), ("ospf_link_count", "-u"),
            ("ospf_link_id", "-j"), ("ospf_link_data", "-k"),
            ("ospf_link_type", "-y"), ("ospf_link_tos", "-w"),
            ("ospf_metric", "-m"), ("ospf_forward_address", "-f"),
            ("ospf_external_tag", "-g"), ("ospf_netmask", "-n"),
            ("ospf_attached_router", "-h"), ("ospf_lsa_age", "-G"),
            ("ospf_authorization_type", "-a"), ("ospf_options", "-o"),
            ("ospf_sequence", "-s"), ("ospf_advertising_router", "-r"),
            ("ospf_source_router_id", "-R"), ("ospf_summary_cost", "-c"),
        ):
            _append(argv, flag, spec.get(field))
        source_router_id = spec.get("ospf_source_router_id", spec.get("ospf_router_id"))
        _append(argv, "-R", source_router_id)

    if "ip_fragment_flags" in spec:
        for flag in spec["ip_fragment_flags"]:
            argv.append("-F" + flag)
    if "ip_fragment_offset" in spec:
        _append(argv, "-F", spec["ip_fragment_offset"])
    for field, flag in (
        ("ip_id", "-I"), ("ip_tos", "-t"), ("ip_ttl", "-T"),
    ):
        _append(argv, flag, spec.get(field))
    if "source_ipv4" in spec and protocol not in {"tcp", "udp", "dns", "dhcp", "rip"}:
        _append(argv, "-S", spec["source_ipv4"])
    if "payload_b64" in spec:
        argv.extend(["-P", _FILE_PLACEHOLDERS["payload_b64"]])
    if "ip_options_b64" in spec:
        argv.extend(["-O", _FILE_PLACEHOLDERS["ip_options_b64"]])
    if "tcp_options_b64" in spec:
        argv.extend(["-o", _FILE_PLACEHOLDERS["tcp_options_b64"]])
    return argv


def materialize_placeholders(argv: list[str], paths: dict[str, str]) -> list[str]:
    """Replace only the three known binary-file placeholders."""
    result = list(argv)
    for field, marker in _FILE_PLACEHOLDERS.items():
        if marker in result:
            path = paths.get(field)
            if not path:
                raise ValueError(f"missing private materialization for {field}")
            result[result.index(marker)] = path
    return result


def validate_nemesis_argv(
    argv: list[str] | tuple[str, ...], target: str,
    packet_spec: dict[str, Any] | None = None,
    materialized_paths: dict[str, str] | None = None,
) -> tuple[str, int | None]:
    """Reject argv not exactly derived from its approved structured packet."""
    if not isinstance(argv, (list, tuple)) or not all(isinstance(item, str) for item in argv):
        raise ValueError("Nemesis argv must be a sequence of text arguments")
    if packet_spec is None:
        if len(argv) < 2:
            raise ValueError("Nemesis argv or protocol is missing")
        protocol = argv[1]
        if protocol in {"tcp", "udp"} and len(argv) >= 2 and "-y" in argv:
            try:
                port = int(argv[argv.index("-y") + 1])
            except (ValueError, IndexError) as exc:
                raise ValueError("Nemesis destination port must be decimal") from exc
        else:
            port = None
        if protocol in {"tcp", "udp", "icmp"}:
            packet_spec = {"protocol": protocol}
            if port is not None:
                packet_spec["destination_port"] = port
        else:
            raise ValueError("Nemesis packet specification is required")
    expected = build_nemesis_argv(target=target, packet_spec=packet_spec)
    if materialized_paths:
        expected = materialize_placeholders(expected, materialized_paths)
    if list(argv) != expected:
        raise ValueError("Nemesis argv violates the exact approved packet contract")
    spec = normalize_nemesis_packet_spec(packet_spec, target)
    return spec["protocol"], spec.get("destination_port")


class NemesisAdapter(Adapter):
    """Report generator activity without claiming target receipt or response."""

    tool_id = "nemesis"

    def parse(self, lines, ctx=None):
        output = [text.strip() for _stream, text in lines if text.strip()]
        if not output:
            return []
        ctx = ctx or {}
        argv = list(ctx.get("argv") or [])
        command_start = argv.index("--") + 1 if "--" in argv else 0
        command_argv = argv[command_start:]
        if command_argv and command_argv[0] == "nemesis":
            command_argv = command_argv[1:]
        protocol = command_argv[0] if command_argv else "unknown"
        destination_port = None
        packet_count = None
        if "-y" in command_argv:
            try:
                destination_port = int(command_argv[command_argv.index("-y") + 1])
            except (ValueError, IndexError):
                destination_port = None
        if "-c" in command_argv:
            try:
                packet_count = int(command_argv[command_argv.index("-c") + 1])
            except (ValueError, IndexError):
                packet_count = None
        elif protocol in _UPSTREAM_PROTOCOLS:
            packet_count = 1
        raw = "\n".join(output)[:2000]
        packet_spec = ctx.get("nemesis_packet_spec")
        requested_count = (
            packet_spec.get("packet_count")
            if isinstance(packet_spec, dict)
            and isinstance(packet_spec.get("packet_count"), int)
            and not isinstance(packet_spec.get("packet_count"), bool)
            else None
        )
        invocation_count = ctx.get("nemesis_invocation_count")
        if isinstance(invocation_count, bool) or not isinstance(invocation_count, int):
            invocation_count = None
        confinement_lease = ctx.get("network_confinement_lease")
        policy_digest = ctx.get("network_policy_digest")
        return [Finding(
            kind="packet_probe_activity", severity="info", source="nemesis",
            data={
                "protocol": protocol, "target": ctx.get("target", ""),
                "destination_port": destination_port,
                "generator_packet_count": packet_count,
                "requested_packet_count": requested_count,
                "completed_generator_invocations": invocation_count,
                "local_exit_code": ctx.get("exit_code"),
                "network_confinement_lease": confinement_lease,
                "network_policy_digest": policy_digest,
                "observation": "generator_output_only",
                "target_receipt_verified": False,
            },
            raw_line=raw, remediation="",
            impact="The generator output records local packet crafting activity; it does not prove target receipt or response.",
            references=("https://github.com/libnet/nemesis",),
        )]


register(NemesisAdapter())
