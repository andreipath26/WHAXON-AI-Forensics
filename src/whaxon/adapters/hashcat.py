"""Hashcat result parser; execution is owned by the V2 provider."""
from __future__ import annotations

from .base import Adapter


def _find_hashes(store):
    """Read legacy NTLM findings for offline migration and adapter compatibility."""
    hashes = []
    for job in store.history(limit=500):
        try:
            for finding in store.get_findings(job["id"]) or []:
                if finding.get("kind") == "ntlm_hash":
                    hashes.append(finding.get("data") or {})
        except Exception:
            continue
    return hashes
from .registry import register


class HashcatAdapter(Adapter):
    tool_id = "hashcat"

    def parse(self, lines, ctx=None):
        # The V2 provider parses into bounded Finding objects itself and keeps
        # recovered plaintext in a separate mode-0600 sensitive artifact.
        return []

    def run_module(self, tool_id, extra_args, ctx=None):
        raise RuntimeError(
            "Hashcat execution requires a task-specific, approved Engine V2 workflow"
        )


register(HashcatAdapter())
