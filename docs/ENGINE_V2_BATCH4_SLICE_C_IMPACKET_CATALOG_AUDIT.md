# Engine V2 Batch 4 — Slice C: Impacket/catalog coverage

## Decision

The highest-value remaining gap in this slice was catalog truthfulness, not a
new unrestricted Impacket module. The repository already has a typed,
plan-bound `SmbSessionCapabilityProvider` for the fixed `default_remote` and
`ntds_ntlm` `secretsdump` modes. The canonical catalog row advertised only the
legacy `tool.impacket` alias, so catalog consumers could not see the typed
capability that actually owns the operation.

The canonical row now declares exactly:

| Catalog tool | Typed capability | Provider | Admission boundary |
| --- | --- | --- | --- |
| `impacket` | `tool.impacket` | `whaxon.session.smb` | critical approval, SMB scope, credentials, encrypted evidence |
| `impacket` | `session.smb.secretsdump` | `whaxon.session.smb` | critical approval, SMB scope, credentials, encrypted evidence |

`session.smb.secretsdump` is also registered as a known durable provider
identity. The readiness inventory remains truthful: binary presence alone is
not operational readiness. Missing or unsafe `WHAXON_SMB_PASS` blocks the
capability; secretsdump additionally requires an operator-owned 32-byte
sensitive-vault key with mode `0400` or `0600`.

## Remaining Impacket roadmap boundary

This slice does not claim general Impacket parity. `smbexec`, `atexec`,
`dcomexec`, `ntlmrelayx`, LDAP/AD enumeration, Kerberos tooling, and other
modules remain unadmitted. The legacy adapter is parse-only and its
`run_module()` entry point remains default-deny, so those modules cannot bypass
Engine V2 authorization, scope, lifecycle, or evidence contracts.

Nemesis and Hydra files were not edited.

## Qualification

`tests/test_batch4_slice_c_impacket_catalog.py` verifies:

- the canonical catalog declares only the two admitted Impacket capabilities;
- both declarations have matching `whaxon.session.smb` provider bindings;
- readiness reports a present binary as blocked when credentials/evidence
  prerequisites are missing;
- the legacy Impacket execution hook remains unusable.
