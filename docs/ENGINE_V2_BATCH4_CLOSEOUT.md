# Engine V2 Batch 4 closeout

## Scope completed

Batch 4 closes the implementation-side provider parity boundary for the
roadmap's remaining Nemesis, Hydra and Impacket gaps:

- corrected Nemesis OSPF source-router option parity so the typed aliases emit
  one approved `-R` argument;
- strengthened Hydra service/module and credential-source tests, including
  typed HTTP-form argv rendering;
- rejected Hydra proxy-side secondary effects because the local network
  boundary cannot enforce requests emitted by a remote proxy;
- added `session.smb.secretsdump` to the typed Impacket catalog/provider
  identity while preserving default-deny legacy adapter execution;
- retained explicit WMI DCOM/RPC range bounds and network-policy tests.

## Acceptance evidence

The required `batch4-provider-parity` CI job runs the provider parity,
network-policy, provider inventory and legacy-adapter suites and is included
in `full-merge-gate`. The same candidate passed 172 focused tests locally,
plus Ruff, Python compilation, CI YAML parsing and `git diff --check`.

## Explicit boundary

This is implementation parity, not external target qualification. Nemesis
L2/L3/BPF enforcement, WMI negotiated-port enforcement on a target host,
remote proxy receipt, and production release qualification remain separate
acceptance gates. Unsupported or unprovable provider effects remain blocked.
