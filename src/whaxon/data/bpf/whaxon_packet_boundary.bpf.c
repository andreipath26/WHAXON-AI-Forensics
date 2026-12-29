// SPDX-License-Identifier: GPL-2.0-only
/*
 * WHAXON per-attempt packet boundary.
 *
 * The root network-confinement service compiles this object with clang
 * (-O2 -g -target bpf), loads it with bpftool, pins the maps, writes the
 * per-attempt policy, and attaches:
 *
 *   tc filter add dev <task-if> egress bpf direct-action obj <obj> sec tc
 *   bpftool cgroup attach <attempt-cgroup> egress pinned <l3-prog> multi
 *
 * Map contract (all map key 0 values are host-endian except arp_tpa_be):
 *
 *   policy_map: ARRAY<u32, struct whaxon_policy> (one entry)
 *   packet_count_map: ARRAY<u32, u64> (one shared atomic counter)
 *   l3_flow_map: HASH<struct whaxon_flow_key, u8> (only approved L3 tuples)
 *
 * Update policy_map and reset packet_count_map before the service starts the
 * attempt slice. Insert every approved L3 tuple into l3_flow_map. For a TCP or
 * UDP rule, protocol is IPPROTO_TCP/IPPROTO_UDP, selector_kind is PORT, and
 * selector_value is the exact destination port. For ICMP, selector_kind is
 * ICMP_TYPE and selector_value is the exact type. For other IP protocols,
 * selector_kind is IP_PROTOCOL and both protocol fields equal the approved
 * protocol number. IPv4 addresses occupy the first four bytes of destination;
 * IPv6 uses all sixteen. The root service must fail closed if compilation,
 * map population, attachment, or policy revalidation fails.
 *
 * The counter is incremented atomically only after the complete packet tuple
 * matches. Concurrent packets beyond packet_budget are dropped. TC handles
 * AF_PACKET and checks the L2 header plus ARP/RARP target protocol address;
 * cgroup_skb handles L3 socket egress. IPv6 extension and fragmented packets
 * are rejected instead of being parsed loosely.
 */
#include <linux/bpf.h>
#include <linux/in.h>
#include <linux/in6.h>
#include <linux/pkt_cls.h>
#include <linux/if_ether.h>
#ifndef ARPHRD_ETHER
#define ARPHRD_ETHER 1
#endif
#include <linux/icmp.h>
#include <linux/icmpv6.h>
#include <linux/ip.h>
#ifndef IP_MF
#define IP_MF 0x2000
#endif
#ifndef IP_OFFSET
#define IP_OFFSET 0x1fff
#endif
#include <linux/ipv6.h>
#include <linux/tcp.h>
#include <linux/udp.h>
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_endian.h>

#define WHAXON_MODE_L3 1
#define WHAXON_MODE_L2 2
#define WHAXON_SELECTOR_PORT 1
#define WHAXON_SELECTOR_ICMP_TYPE 2
#define WHAXON_SELECTOR_IP_PROTOCOL 3
#define WHAXON_FLAG_BROADCAST_APPROVED 1
#define WHAXON_FLAG_MULTICAST_APPROVED 2
#define WHAXON_FRAGMENT_TTL_NS 5000000000ULL

struct whaxon_policy {
    __u32 mode;
    __u32 packet_budget;
    __u8 source_mac[6];
    __u8 target_mac[6];
    __u16 ether_type;       /* host byte order */
    __u16 flags;
    __be32 arp_tpa_be;      /* exact approved ARP/RARP target protocol address */
    __u32 arp_operation;     /* host byte order: ARP/RARP opcode */
} __attribute__((packed));

struct whaxon_flow_key {
    __u32 family;           /* AF_INET or AF_INET6 */
    __u8 protocol;
    __u8 selector_kind;
    __u16 selector_value;   /* host byte order */
    __u8 destination[16];
};

struct whaxon_fragment_key {
    __be32 source;
    __be32 destination;
    __be16 identification;
    __u8 protocol;
    __u8 padding;
} __attribute__((packed));
struct whaxon_l2_flow {
    __u8 destination[6];
    __u8 source[6];
    __be16 ether_type;
} __attribute__((packed));

struct whaxon_arp_ipv4 {
    __be16 hardware_type;
    __be16 protocol_type;
    __u8 hardware_len;
    __u8 protocol_len;
    __be16 operation;
    __u8 sender_hardware[6];
    __be32 sender_protocol;
    __u8 target_hardware[6];
    __be32 target_protocol;
} __attribute__((packed));

struct {
    __uint(type, BPF_MAP_TYPE_ARRAY);
    __uint(max_entries, 1);
    __type(key, __u32);
    __type(value, struct whaxon_policy);
    __uint(pinning, LIBBPF_PIN_BY_NAME);
} policy_map SEC(".maps");

struct {
    __uint(type, BPF_MAP_TYPE_ARRAY);
    __uint(max_entries, 1);
    __type(key, __u32);
    __type(value, __u64);
    __uint(pinning, LIBBPF_PIN_BY_NAME);
} packet_count_map SEC(".maps");

struct {
    __uint(type, BPF_MAP_TYPE_HASH);
    __uint(max_entries, 32768);
    __type(key, struct whaxon_flow_key);
    __type(value, __u8);
    __uint(pinning, LIBBPF_PIN_BY_NAME);
} l3_flow_map SEC(".maps");
/* Per-attempt association: only later fragments of a first fragment whose
 * exact destination/protocol/port tuple already matched may pass. */
struct {
    __uint(type, BPF_MAP_TYPE_LRU_HASH);
    __uint(max_entries, 4096);
    __type(key, struct whaxon_fragment_key);
    __type(value, __u64);
    __uint(pinning, LIBBPF_PIN_BY_NAME);
} fragment_map SEC(".maps");

static __always_inline int bytes_equal(const __u8 *left, const __u8 *right, __u32 length)
{
#pragma unroll
    for (int i = 0; i < 16; i++) {
        if ((__u32)i < length && left[i] != right[i])
            return 0;
    }
    return 1;
}

static __always_inline int is_broadcast_mac(const __u8 mac[6])
{
#pragma unroll
    for (int i = 0; i < 6; i++) {
        if (mac[i] != 0xff)
            return 0;
    }
    return 1;
}

static __always_inline int consume_packet(const struct whaxon_policy *policy)
{
    __u32 zero = 0;
    __u64 *count;

    if (!policy || policy->packet_budget == 0)
        return 0;
    count = bpf_map_lookup_elem(&packet_count_map, &zero);
    if (!count)
        return 0;
    /*
     * A bounded compare-and-swap loop saturates the counter at the approved
     * budget. Contention may fail closed after 16 retries; it can never grant
     * an extra packet or wrap the counter.
     */
#pragma unroll
    for (int attempt = 0; attempt < 16; attempt++) {
        __u64 current = *count;
        __u64 observed;

        if (current >= policy->packet_budget)
            return 0;
        observed = __sync_val_compare_and_swap(count, current, current + 1);
        if (observed == current)
            return 1;
    }
    return 0;
}

static __always_inline const struct whaxon_policy *get_policy(void)
{
    __u32 zero = 0;
    return bpf_map_lookup_elem(&policy_map, &zero);
}

static __always_inline int match_l3(
    __u32 family, __u8 protocol, __u16 selector_kind,
    __u16 selector_value, const __u8 destination[16])
{
    struct whaxon_flow_key key = {};
    __u8 *found;

    key.family = family;
    key.protocol = protocol;
    key.selector_kind = selector_kind;
    key.selector_value = selector_value;
#pragma unroll
    for (int i = 0; i < 16; i++)
        key.destination[i] = destination[i];
    found = bpf_map_lookup_elem(&l3_flow_map, &key);
    if (found)
        return 1;
    /*
     * A task may explicitly approve an IP protocol number without an L4
     * selector (for example generic IP with protocol 6). That exact protocol
     * rule is a separate approved tuple and intentionally allows its ports.
     */
    if (selector_kind != WHAXON_SELECTOR_IP_PROTOCOL
        && protocol != IPPROTO_TCP && protocol != IPPROTO_UDP
        && protocol != IPPROTO_ICMP && protocol != IPPROTO_ICMPV6) {
        key.selector_kind = WHAXON_SELECTOR_IP_PROTOCOL;
        key.selector_value = protocol;
        found = bpf_map_lookup_elem(&l3_flow_map, &key);
    }
    return found != 0;
}

static __always_inline int parse_l3_v4(struct __sk_buff *skb, __u32 offset, __u32 expected_mode)
{
    struct iphdr ip = {};
    struct whaxon_policy *policy;
    __u8 destination[16] = {};
    __u32 zero = 0;
    __u32 ihl;
    __u16 frag;
    __u16 fragment_offset;
    __u16 selector = 0;
    __u16 selector_kind = WHAXON_SELECTOR_IP_PROTOCOL;
    __u8 protocol;
    struct whaxon_fragment_key fragment = {};

    policy = (struct whaxon_policy *)bpf_map_lookup_elem(&policy_map, &zero);
    if (!policy || policy->mode != expected_mode || skb->len < offset + sizeof(ip))
        return 0;
    if (bpf_skb_load_bytes(skb, offset, &ip, sizeof(ip)) < 0 || ip.version != 4)
        return 0;
    ihl = (__u32)ip.ihl * 4;
    if (ihl < sizeof(ip) || ihl > 60 || skb->len < offset + ihl)
        return 0;
    if (bpf_ntohs(ip.tot_len) < ihl || skb->len < offset + bpf_ntohs(ip.tot_len))
        return 0;
    frag = bpf_ntohs(ip.frag_off);
    fragment_offset = frag & IP_OFFSET;
    protocol = ip.protocol;
    __builtin_memcpy(destination, &ip.daddr, 4);
    if (fragment_offset != 0) {
        __u64 *expiry;
        __u64 now = bpf_ktime_get_ns();
        fragment.source = ip.saddr;
        fragment.destination = ip.daddr;
        fragment.identification = ip.id;
        fragment.protocol = protocol;
        expiry = bpf_map_lookup_elem(&fragment_map, &fragment);
        if (!expiry)
            return 0;
        if (*expiry < now) {
            bpf_map_delete_elem(&fragment_map, &fragment);
            return 0;
        }
        return consume_packet(policy);
    }

    if (protocol == IPPROTO_TCP || protocol == IPPROTO_UDP) {
        __be16 port_be;
        if (protocol == IPPROTO_TCP) {
            if (skb->len < offset + ihl + sizeof(struct tcphdr))
                return 0;
            if (bpf_skb_load_bytes(skb, offset + ihl + 2, &port_be, sizeof(port_be)) < 0)
                return 0;
        } else {
            if (skb->len < offset + ihl + sizeof(struct udphdr))
                return 0;
            if (bpf_skb_load_bytes(skb, offset + ihl + 2, &port_be, sizeof(port_be)) < 0)
                return 0;
        }
        selector_kind = WHAXON_SELECTOR_PORT;
        selector = bpf_ntohs(port_be);
    } else if (protocol == IPPROTO_ICMP) {
        __u8 type;
        if (skb->len < offset + ihl + 1 || bpf_skb_load_bytes(skb, offset + ihl, &type, 1) < 0)
            return 0;
        selector_kind = WHAXON_SELECTOR_ICMP_TYPE;
        selector = type;
    }
    if (!match_l3(AF_INET, protocol, selector_kind, selector, destination))
        return 0;
    if (frag & IP_MF) {
        __u64 expiry = bpf_ktime_get_ns() + WHAXON_FRAGMENT_TTL_NS;
        if (!consume_packet(policy))
            return 0;
        fragment.source = ip.saddr;
        fragment.destination = ip.daddr;
        fragment.identification = ip.id;
        fragment.protocol = protocol;
        if (bpf_map_update_elem(&fragment_map, &fragment, &expiry, BPF_ANY) < 0)
            return 0;
        return 1;
    }
    return consume_packet(policy);
}

static __always_inline int parse_l3_v6(struct __sk_buff *skb)
{
    struct ipv6hdr ip6 = {};
    struct whaxon_policy *policy;
    __u8 destination[16];
    __u32 zero = 0;
    __u8 protocol;
    __u16 selector = 0;
    __u16 selector_kind = WHAXON_SELECTOR_IP_PROTOCOL;

    policy = (struct whaxon_policy *)bpf_map_lookup_elem(&policy_map, &zero);
    if (!policy || policy->mode != WHAXON_MODE_L3 || skb->len < sizeof(ip6))
        return 0;
    if (bpf_skb_load_bytes(skb, 0, &ip6, sizeof(ip6)) < 0)
        return 0;
    protocol = ip6.nexthdr;
    /* Extension headers are intentionally fail-closed until represented in policy. */
    if (protocol == IPPROTO_HOPOPTS || protocol == IPPROTO_ROUTING
        || protocol == IPPROTO_FRAGMENT || protocol == IPPROTO_DSTOPTS
        || protocol == IPPROTO_AH || protocol == IPPROTO_ESP)
        return 0;
    __builtin_memcpy(destination, &ip6.daddr, sizeof(destination));

    if (protocol == IPPROTO_TCP || protocol == IPPROTO_UDP) {
        __be16 port_be;
        if (skb->len < sizeof(ip6) + 4
            || bpf_skb_load_bytes(skb, sizeof(ip6) + 2, &port_be, sizeof(port_be)) < 0)
            return 0;
        selector_kind = WHAXON_SELECTOR_PORT;
        selector = bpf_ntohs(port_be);
    } else if (protocol == IPPROTO_ICMPV6) {
        __u8 type;
        if (skb->len < sizeof(ip6) + 1
            || bpf_skb_load_bytes(skb, sizeof(ip6), &type, 1) < 0)
            return 0;
        selector_kind = WHAXON_SELECTOR_ICMP_TYPE;
        selector = type;
    }
    if (!match_l3(AF_INET6, protocol, selector_kind, selector, destination))
        return 0;
    return consume_packet(policy);
}

SEC("cgroup_skb/egress")
int whaxon_l3_egress(struct __sk_buff *skb)
{
    __u8 version;
    if (!skb || skb->len < 1 || bpf_skb_load_bytes(skb, 0, &version, 1) < 0)
        return 0;
    version >>= 4;
    if (version == 4)
        return parse_l3_v4(skb, 0, WHAXON_MODE_L3);
    if (version == 6)
        return parse_l3_v6(skb);
    return 0;
}

SEC("tc")
int whaxon_l2_egress(struct __sk_buff *skb)
{
    struct whaxon_l2_flow eth = {};
    struct whaxon_arp_ipv4 arp = {};
    struct whaxon_policy *policy;
    __u32 zero = 0;
    __u16 ether_type;

    policy = (struct whaxon_policy *)bpf_map_lookup_elem(&policy_map, &zero);
    if (!policy || policy->mode != WHAXON_MODE_L2 || skb->len < sizeof(eth))
        return TC_ACT_SHOT;
    if (bpf_skb_load_bytes(skb, 0, &eth, sizeof(eth)) < 0)
        return TC_ACT_SHOT;
    ether_type = bpf_ntohs(eth.ether_type);
    if (!bytes_equal(eth.source, policy->source_mac, 6)
        || !bytes_equal(eth.destination, policy->target_mac, 6)
        || ether_type != policy->ether_type)
        return TC_ACT_SHOT;

    if (policy->ether_type == ETH_P_IP)
        return parse_l3_v4(skb, sizeof(eth), WHAXON_MODE_L2);

    if (policy->ether_type == ETH_P_ARP || policy->ether_type == ETH_P_RARP) {
        if (skb->len < sizeof(eth) + sizeof(arp)
            || bpf_skb_load_bytes(skb, sizeof(eth), &arp, sizeof(arp)) < 0)
            return TC_ACT_SHOT;
        if (bpf_ntohs(arp.hardware_type) != ARPHRD_ETHER
            || bpf_ntohs(arp.protocol_type) != ETH_P_IP
            || arp.hardware_len != 6 || arp.protocol_len != 4
            || !bytes_equal(arp.sender_hardware, policy->source_mac, 6)
            || arp.target_protocol != policy->arp_tpa_be
            || bpf_ntohs(arp.operation) != policy->arp_operation)
            return TC_ACT_SHOT;
    }
    if (is_broadcast_mac(policy->target_mac)) {
        if ((policy->flags & WHAXON_FLAG_BROADCAST_APPROVED) == 0)
            return TC_ACT_SHOT;
    } else if (policy->target_mac[0] & 1) {
        if ((policy->flags & WHAXON_FLAG_MULTICAST_APPROVED) == 0)
            return TC_ACT_SHOT;
    }
    return consume_packet(policy) ? TC_ACT_OK : TC_ACT_SHOT;
}

char LICENSE[] SEC("license") = "GPL";
