"""Structured security knowledge catalog (A144-A147) and skill registry (A149-A151)."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class KnowledgeEntry:
    framework: str  # "MITRE_ATTACK" | "CWE" | "OWASP_WSTG"
    entry_id: str
    title: str
    summary: str
    tactics_or_category: tuple[str, ...] = ()
    related_ids: tuple[str, ...] = ()


_KNOWLEDGE_SEED: tuple[KnowledgeEntry, ...] = (
    # CWE (A145)
    KnowledgeEntry("CWE", "CWE-79", "Cross-site Scripting (XSS)", "Improper neutralization of input during web page generation.", ("injection", "web"), ("WSTG-INPV-01", "T1190")),
    KnowledgeEntry("CWE", "CWE-89", "SQL Injection", "Improper neutralization of special elements used in an SQL command.", ("injection", "database"), ("WSTG-INPV-05", "T1190")),
    KnowledgeEntry("CWE", "CWE-22", "Path Traversal", "Improper limitation of a pathname to a restricted directory.", ("filesystem", "web"), ("WSTG-ATHZ-01", "T1190")),
    KnowledgeEntry("CWE", "CWE-78", "OS Command Injection", "Improper neutralization of special elements used in an OS command.", ("execution", "injection"), ("WSTG-INPV-12", "T1059")),
    KnowledgeEntry("CWE", "CWE-918", "Server-Side Request Forgery (SSRF)", "Server-side application issues requests to an unintended location.", ("network", "web"), ("WSTG-INPV-19", "T1190")),
    KnowledgeEntry("CWE", "CWE-287", "Improper Authentication", "Actor claims an identity without sufficient verification.", ("auth",), ("WSTG-ATHN-01", "T1078")),
    KnowledgeEntry("CWE", "CWE-639", "Authorization Bypass Through User-Controlled Key (IDOR)", "System uses user-controlled key without authorization check.", ("authz", "business-logic"), ("WSTG-ATHZ-04", "T1078")),
    KnowledgeEntry("CWE", "CWE-502", "Deserialization of Untrusted Data", "Application deserializes untrusted data without verification.", ("execution",), ("T1190",)),
    # OWASP WSTG (A146)
    KnowledgeEntry("OWASP_WSTG", "WSTG-INPV-01", "Testing for Reflected Cross Site Scripting", "Verify input encoding and context-aware output escaping.", ("input-validation",), ("CWE-79",)),
    KnowledgeEntry("OWASP_WSTG", "WSTG-INPV-05", "Testing for SQL Injection", "Verify parameterized queries and error/timing behavior.", ("input-validation",), ("CWE-89",)),
    KnowledgeEntry("OWASP_WSTG", "WSTG-ATHN-01", "Testing for Credentials Transported over an Encrypted Channel", "Verify TLS enforcement on authentication endpoints.", ("authentication",), ("CWE-287",)),
    KnowledgeEntry("OWASP_WSTG", "WSTG-ATHZ-02", "Testing for Bypassing Authorization Schema", "Verify server-side enforcement across roles and tenants.", ("authorization",), ("CWE-639",)),
    KnowledgeEntry("OWASP_WSTG", "WSTG-CONF-04", "Review Old Backup and Unreferenced Files", "Check for exposed backup archives, keys, or config files.", ("configuration",), ("CWE-200",)),
    KnowledgeEntry("OWASP_WSTG", "WSTG-BUSL-01", "Testing Business Logic Data Validation", "Verify state-machine and workflow invariants.", ("business-logic",), ("CWE-840",)),
    KnowledgeEntry("OWASP_WSTG", "WSTG-APIT-01", "Testing GraphQL / API Input & Auth", "Verify schema bounds, authz, and rate limits on APIs.", ("api",), ("CWE-287", "CWE-639")),
    # MITRE ATT&CK (A144)
    KnowledgeEntry("MITRE_ATTACK", "T1190", "Exploit Public-Facing Application", "Exploiting internet-facing software weaknesses for initial access.", ("initial-access",), ("CWE-79", "CWE-89", "CWE-918")),
    KnowledgeEntry("MITRE_ATTACK", "T1059", "Command and Scripting Interpreter", "Abusing command or script interpreters to execute commands.", ("execution",), ("CWE-78",)),
    KnowledgeEntry("MITRE_ATTACK", "T1078", "Valid Accounts", "Using legitimate or default credentials for access or persistence.", ("initial-access", "persistence", "privilege-escalation"), ("CWE-287",)),
    KnowledgeEntry("MITRE_ATTACK", "T1110", "Brute Force", "Systematic credential guessing against authentication services.", ("credential-access",), ("CWE-307",)),
    KnowledgeEntry("MITRE_ATTACK", "T1021", "Remote Services", "Using valid credentials with SSH, SMB, RDP, or WMI.", ("lateral-movement",), ()),
    KnowledgeEntry("MITRE_ATTACK", "T1046", "Network Service Discovery", "Enumerating open ports and listening services on hosts.", ("discovery",), ()),
    KnowledgeEntry("MITRE_ATTACK", "T1552", "Unsecured Credentials", "Searching files, env vars, or configs for stored secrets.", ("credential-access",), ()),
)

_KIND_CROSSWALK: dict[str, tuple[str, ...]] = {
    "xss": ("CWE-79", "WSTG-INPV-01", "T1190"),
    "sqli": ("CWE-89", "WSTG-INPV-05", "T1190"),
    "path_traversal": ("CWE-22", "WSTG-ATHZ-01", "T1190"),
    "command_injection": ("CWE-78", "T1059"),
    "ssrf": ("CWE-918", "T1190"),
    "idor": ("CWE-639", "WSTG-ATHZ-02"),
    "open_port": ("T1046",),
}


class SecurityKnowledgeBase:
    """Offline deterministic lookup for ATT&CK, CWE, and OWASP WSTG (A144-A147)."""

    def __init__(self, entries: tuple[KnowledgeEntry, ...] = _KNOWLEDGE_SEED) -> None:
        self._by_id: dict[str, KnowledgeEntry] = {
            e.entry_id.upper(): e for e in entries
        }

    def get(self, entry_id: str) -> KnowledgeEntry | None:
        return self._by_id.get(entry_id.strip().upper())

    def by_framework(self, framework: str) -> list[KnowledgeEntry]:
        fw = framework.strip().upper()
        return [e for e in self._by_id.values() if e.framework == fw]

    def search(self, query: str, *, framework: str | None = None) -> list[KnowledgeEntry]:
        q = query.strip().lower()
        fw = framework.strip().upper() if framework else None
        out: list[KnowledgeEntry] = []
        for entry in self._by_id.values():
            if fw and entry.framework != fw:
                continue
            haystack = f"{entry.entry_id} {entry.title} {entry.summary}".lower()
            if q in haystack:
                out.append(entry)
        return out

    def crosswalk_for_kind(self, finding_kind: str) -> list[KnowledgeEntry]:
        ids = _KIND_CROSSWALK.get(finding_kind.strip().lower(), ())
        return [self._by_id[eid] for eid in ids if eid in self._by_id]


@dataclass(frozen=True)
class SkillDefinition:
    """Advisory assessment/remediation skill metadata (A149); never grants authority."""

    skill_id: str
    name: str
    category: str  # e.g. "evidence_interpretation", "remediation_validation", "recon"
    description: str
    guidance_steps: tuple[str, ...]
    knowledge_refs: tuple[str, ...] = ()
    # Stable metadata consumed by the governance registry and serialized
    # skill catalogs.  Keep a default for callers created before versioning
    # became part of the public definition contract.
    version: str = "1.0"


@dataclass
class SkillRegistry:
    """Modular skill registry with usage analytics (A150, A151)."""

    _skills: dict[str, SkillDefinition] = field(default_factory=dict)
    _usage_counts: dict[str, int] = field(default_factory=dict)

    def register(self, skill: SkillDefinition) -> None:
        sid = skill.skill_id.strip().lower()
        if not sid:
            raise ValueError("skill_id must be non-empty")
        self._skills[sid] = skill
        self._usage_counts.setdefault(sid, 0)

    def get(self, skill_id: str) -> SkillDefinition | None:
        return self._skills.get(skill_id.strip().lower())

    def by_category(self, category: str) -> list[SkillDefinition]:
        cat = category.strip().lower()
        return [s for s in self._skills.values() if s.category.lower() == cat]

    def record_usage(self, skill_id: str) -> int:
        sid = skill_id.strip().lower()
        if sid not in self._skills:
            raise KeyError(f"unknown skill: {skill_id}")
        self._usage_counts[sid] = self._usage_counts.get(sid, 0) + 1
        return self._usage_counts[sid]

    def usage_stats(self) -> dict[str, int]:
        return dict(self._usage_counts)
