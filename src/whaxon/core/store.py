import base64
import hashlib
import hmac
import json
import math
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Literal

from .provider_execution import (
    provider_capability_identity_is_known,
    provider_supports_result_only_recovery,
    provider_tool_id_for_capability,
)
from .sensitive_redaction import redact_har_finding


def _workflow_attempt_error_category(status, error):
    """Project persisted failure details to safe report categories only."""
    if not isinstance(error, str) or not error or status == "succeeded":
        return None
    fixed_categories = {
        "deterministic policy denied task": "authorization_denied",
        "dispatch-boundary policy denied task": "dispatch_authorization_denied",
        "cancelled before provider dispatch": "cancelled_before_dispatch",
        "durable execution gate closed before provider dispatch": "dispatch_gate_closed",
        "task timed out; reconcile before retry": "provider_timeout_uncertain",
        "cancellation requested while provider was executing; outcome requires reconciliation":
            "cancelled_outcome_uncertain",
        "scheduler cancelled while task was active; reconcile before retry":
            "scheduler_cancelled_outcome_uncertain",
    }
    if error in fixed_categories:
        return fixed_categories[error]
    if error.startswith("policy authorization failed closed:"):
        return "authorization_check_failed_closed"
    if error.startswith("dispatch-boundary authorization failed closed:"):
        return "dispatch_authorization_check_failed_closed"
    if error.startswith("provider outcome unknown after dispatch:"):
        return "provider_outcome_uncertain"
    return {
        "blocked": "authorization_blocked",
        "failed": "task_failed",
        "cancelled": "task_cancelled",
        "uncertain": "outcome_uncertain",
    }.get(status, "attempt_error")


_APPROVAL_CANDIDATE_PAGE_SIZE = 256
_APPROVAL_CANDIDATE_SCAN_BUDGET = 10_000

SCHEMA = """
-- The engine that owns a job is durable, not a process-local event hint.
-- Registered V2 jobs must never be dispatched by legacy follow-up rules.
CREATE TABLE IF NOT EXISTS engine_v2_execution_jobs (
    job_id TEXT PRIMARY KEY,
    marked_at REAL NOT NULL,
    capability_id TEXT,
    provider_id TEXT,
    provider_version TEXT,
    manifest_fingerprint TEXT,
    effect_state TEXT NOT NULL DEFAULT 'intent_recorded',
    effect_started_at REAL,
    effect_finished_at REAL,
    effect_error TEXT,
    recovery_state TEXT NOT NULL DEFAULT 'pending',
    last_reconciled_at REAL
);
CREATE TABLE IF NOT EXISTS v2_provider_preferences (
    capability_id TEXT PRIMARY KEY NOT NULL,
    provider_id TEXT NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS engine_v2_provider_result_seals (
    attempt_id TEXT PRIMARY KEY, job_id TEXT NOT NULL, digest TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1, sealed_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS engine_v2_provider_effect_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    effect_state TEXT NOT NULL,
    source TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_engine_v2_provider_effect_events_job
    ON engine_v2_provider_effect_events(job_id, id);
CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, tool TEXT DEFAULT '', target TEXT DEFAULT '', status TEXT DEFAULT 'starting', exit_code INTEGER, error TEXT, started_at REAL, finished_at REAL, duration_s REAL, lease_owner TEXT, lease_token TEXT, heartbeat_at REAL);
CREATE TABLE IF NOT EXISTS lines (job_id TEXT, seq INTEGER, stream TEXT, text TEXT, PRIMARY KEY (job_id, seq));
CREATE TABLE IF NOT EXISTS findings (job_id TEXT, seq INTEGER, kind TEXT, severity TEXT, source TEXT, data_json TEXT, raw_line TEXT, enrichment_json TEXT DEFAULT '{}', verification_status TEXT DEFAULT 'candidate', verified_by TEXT DEFAULT 'engine', verification_reason TEXT DEFAULT '', PRIMARY KEY (job_id, seq));
CREATE TABLE IF NOT EXISTS coverage (job_id TEXT, seq INTEGER, tool_id TEXT, target TEXT, kind TEXT, detail TEXT, phase TEXT DEFAULT '', at REAL, PRIMARY KEY (job_id, seq));
CREATE INDEX IF NOT EXISTS idx_jobs_started ON jobs(started_at DESC);
CREATE INDEX IF NOT EXISTS idx_lines_job ON lines(job_id, seq);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    host TEXT,
    type TEXT,
    info_json TEXT,
    opened_at REAL,
    last_seen REAL,
    status TEXT DEFAULT 'open',
    durable_identity TEXT,
    transport TEXT,
    generation INTEGER NOT NULL DEFAULT 1,
    reconnect_count INTEGER NOT NULL DEFAULT 0,
    identity_confidence TEXT NOT NULL DEFAULT 'weak',
    last_error TEXT,
    closed_at REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_sessions_durable_identity
    ON sessions(durable_identity) WHERE durable_identity IS NOT NULL;
CREATE TABLE IF NOT EXISTS session_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    durable_identity TEXT NOT NULL,
    from_state TEXT,
    to_state TEXT NOT NULL,
    reason TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_session_events_identity
    ON session_events(durable_identity, id);
CREATE TABLE IF NOT EXISTS evidence (
    job_id TEXT, seq INTEGER, kind TEXT, name TEXT, path TEXT, note TEXT,
    sha256 TEXT, size_bytes INTEGER, added_at REAL,
    PRIMARY KEY (job_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_evidence_job ON evidence(job_id, seq);
CREATE TABLE IF NOT EXISTS ai_runs (id TEXT PRIMARY KEY, goal TEXT NOT NULL, provider TEXT DEFAULT 'null', status TEXT DEFAULT 'running', started_at REAL, finished_at REAL, error TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS ai_run_steps (run_id TEXT, seq INTEGER, action_json TEXT, result_json TEXT, created_at REAL, PRIMARY KEY (run_id, seq));
CREATE INDEX IF NOT EXISTS idx_ai_runs_started ON ai_runs(started_at DESC);
CREATE INDEX IF NOT EXISTS idx_ai_run_steps_run ON ai_run_steps(run_id, seq);
CREATE TABLE IF NOT EXISTS missions (
    id TEXT PRIMARY KEY, objective TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'draft',
    metadata_json TEXT NOT NULL DEFAULT '{}', created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS workflow_plans (
    id TEXT PRIMARY KEY, mission_id TEXT NOT NULL, schema_version TEXT NOT NULL,
    digest TEXT NOT NULL, plan_json TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'proposed',
    created_at REAL NOT NULL, UNIQUE(mission_id, digest)
);
CREATE INDEX IF NOT EXISTS idx_workflow_plans_mission ON workflow_plans(mission_id, created_at);
CREATE TABLE IF NOT EXISTS workflow_tasks (
    id TEXT PRIMARY KEY, task_key TEXT NOT NULL, plan_id TEXT NOT NULL, capability_id TEXT NOT NULL,
    target TEXT NOT NULL, inputs_json TEXT NOT NULL, depends_on_json TEXT NOT NULL,
    permissions_json TEXT NOT NULL, impact TEXT NOT NULL, timeout_s REAL NOT NULL,
    idempotency_key TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'pending',
    result_json TEXT, error TEXT, active_attempt_id TEXT,
    created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workflow_tasks_plan ON workflow_tasks(plan_id);
CREATE TABLE IF NOT EXISTS capability_manifests (capability_id TEXT NOT NULL, provider_id TEXT NOT NULL, provider_version TEXT NOT NULL, fingerprint TEXT NOT NULL, manifest_json TEXT NOT NULL, registered_at REAL NOT NULL, PRIMARY KEY (capability_id, provider_id, provider_version));
CREATE TABLE IF NOT EXISTS workflow_approvals (
    approval_id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL,
    task_key TEXT NOT NULL,
    actor TEXT NOT NULL,
    policy_version TEXT NOT NULL,
    binding_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    revoked_at REAL
);
CREATE INDEX IF NOT EXISTS idx_workflow_approvals_plan ON workflow_approvals(plan_id, task_key);
CREATE TABLE IF NOT EXISTS workflow_auth_epochs (
    plan_id TEXT PRIMARY KEY,
    auth_epoch INTEGER NOT NULL DEFAULT 1,
    revocation_in_flight INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workflow_auth_epochs_plan ON workflow_auth_epochs(plan_id);
CREATE TABLE IF NOT EXISTS workflow_rate_limits (
    plan_id TEXT PRIMARY KEY,
    min_spacing_s REAL NOT NULL,
    last_claimed_at REAL
);
CREATE TABLE IF NOT EXISTS workflow_deadlines (
    plan_id TEXT PRIMARY KEY, deadline_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS mission_rate_limits (
    mission_id TEXT PRIMARY KEY,
    min_spacing_s REAL NOT NULL,
    last_claimed_at REAL
);
CREATE TABLE IF NOT EXISTS mission_cost_limits (
    mission_id TEXT PRIMARY KEY, max_cost_microusd INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS workflow_attempt_costs (
    attempt_id TEXT PRIMARY KEY, cost_microusd INTEGER NOT NULL,
    source TEXT NOT NULL, recorded_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workflow_attempt_costs_attempt ON workflow_attempt_costs(attempt_id);
CREATE TABLE IF NOT EXISTS mission_deadlines (
    mission_id TEXT PRIMARY KEY,
    deadline_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS mission_execution_limits (
    mission_id TEXT PRIMARY KEY,
    max_total_attempts INTEGER NOT NULL,
    max_concurrency INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS mission_runtime_limits (
    mission_id TEXT PRIMARY KEY,
    max_runtime_s REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS workflow_limits (
    plan_id TEXT PRIMARY KEY,
    max_total_attempts INTEGER NOT NULL,
    max_concurrency INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS workflow_event_cursors (
    plan_id TEXT NOT NULL,
    consumer_id TEXT NOT NULL,
    last_event_id INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL,
    PRIMARY KEY (plan_id, consumer_id)
);
CREATE TABLE IF NOT EXISTS workflow_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id TEXT NOT NULL, task_ref TEXT, attempt_id TEXT,
    event_type TEXT NOT NULL, detail_json TEXT NOT NULL DEFAULT '{}',
    at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workflow_events_plan ON workflow_events(plan_id, id);
CREATE TABLE IF NOT EXISTS task_attempts (
    id TEXT PRIMARY KEY, task_id TEXT NOT NULL, attempt_no INTEGER NOT NULL,
    status TEXT NOT NULL, worker_id TEXT NOT NULL DEFAULT '', idempotency_key TEXT NOT NULL DEFAULT '',
    started_at REAL NOT NULL, heartbeat_at REAL, finished_at REAL, result_json TEXT, error TEXT,
    UNIQUE(task_id, attempt_no)
);
CREATE TABLE IF NOT EXISTS workflow_attempt_reconciliations (
    attempt_id TEXT PRIMARY KEY, plan_id TEXT NOT NULL,
    disposition TEXT NOT NULL CHECK(disposition IN
      ('no_effect_verified','effect_observed','unresolved')),
    actor TEXT NOT NULL, evidence_ref TEXT NOT NULL, note TEXT NOT NULL,
    recorded_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attempt_reconciliations_plan
    ON workflow_attempt_reconciliations(plan_id, recorded_at);
CREATE INDEX IF NOT EXISTS idx_task_attempts_task ON task_attempts(task_id, attempt_no);
CREATE TABLE IF NOT EXISTS workflow_evidence_seals (
    attempt_id TEXT PRIMARY KEY, job_id TEXT NOT NULL, digest TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1, sealed_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workflow_evidence_seals_job ON workflow_evidence_seals(job_id);
CREATE TABLE IF NOT EXISTS workflow_partial_evidence_seals (
    attempt_id TEXT PRIMARY KEY, job_id TEXT NOT NULL, artifact_id TEXT NOT NULL,
    envelope_sha256 TEXT NOT NULL, context_digest TEXT NOT NULL,
    seal_status TEXT NOT NULL CHECK(seal_status='partial_terminal'),
    sealed_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workflow_partial_evidence_job
    ON workflow_partial_evidence_seals(job_id);
"""




def _workflow_evidence_digest(conn, *, attempt_id, job_id, target, capability_id, plan_digest):
    """Hash a canonical persisted database snapshot for drift detection.

    A local SHA-256 baseline is not a tamper-proof external audit signature.
    Evidence file paths are covered as metadata, not file contents.
    """
    job = conn.execute(
        "SELECT id, tool, target, status, exit_code, error, started_at, finished_at, "
        "duration_s FROM jobs WHERE id=?", (job_id,),
    ).fetchone()
    if not isinstance(capability_id, str) or not capability_id:
        return None
    expected_tool = provider_tool_id_for_capability(capability_id)
    if (
        job is None or job["tool"] != expected_tool
        or job["target"] != target or job["status"] != "finished"
        or not isinstance(job["exit_code"], int) or isinstance(job["exit_code"], bool)
    ):
        return None
    snapshot = {
        "version": 1, "attempt_id": attempt_id, "plan_digest": plan_digest,
        "capability_id": capability_id, "target": target, "job": dict(job),
    }
    for table, columns in (
        ("lines", "seq, stream, text"),
        ("findings", "seq, kind, severity, source, data_json, raw_line, "
                     "enrichment_json, verification_status, verified_by, verification_reason"),
        ("coverage", "seq, tool_id, target, kind, detail, phase, at"),
        ("evidence", "seq, kind, name, path, note, added_at"),
    ):
        snapshot[table] = [
            dict(row) for row in conn.execute(
                f"SELECT {columns} FROM {table} WHERE job_id=? ORDER BY seq",
                (job_id,),
            )
        ]
    encoded = json.dumps(snapshot, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _recovery_findings_are_well_formed(conn, job_id: str) -> bool:
    """Reject corrupt persisted finding rows before recovery seals them."""
    rows = conn.execute(
        "SELECT seq, kind, severity, source, data_json, raw_line, enrichment_json, "
        "verification_status, verified_by, verification_reason "
        "FROM findings WHERE job_id=? ORDER BY seq", (job_id,),
    ).fetchall()
    for row in rows:
        if (
            type(row["seq"]) is not int or row["seq"] < 0
            or any(not isinstance(row[key], str) for key in (
                "kind", "severity", "source", "raw_line", "verification_status",
                "verified_by", "verification_reason",
            ))
        ):
            return False
        try:
            data = json.loads(row["data_json"] or "{}")
            enrichment = json.loads(row["enrichment_json"] or "{}")
        except (TypeError, ValueError, json.JSONDecodeError):
            return False
        if not isinstance(data, dict) or not isinstance(enrichment, dict):
            return False
    return True


def _signature_for(kind: str, data: dict) -> str:
    """Build a stable per-finding signature for dedup."""
    if kind == "open_port":
        return f"port:{data.get('port')}/{data.get('protocol', 'tcp')}"
    if kind == "web_issue":
        # A single URL/path can host multiple independent issues (for example,
        # distinct Nikto plugin IDs). Preserve their identities while still
        # aggregating repeat observations of the same issue across jobs.
        path = data.get("path") or data.get("location") or ""
        issue_id = (
            data.get("nikto_id") or data.get("plugin_id")
            or data.get("issue_id") or ""
        )
        message = " ".join(
            str(data.get("message") or data.get("issue") or data.get("title") or "")
            .lower().split()
        )
        return f"path:{path}|issue:{issue_id}|message:{message}"
    if kind == "found_path":
        # A path is not a single fact: different tools or runs can observe
        # different status codes and response sizes for the same URL. Include
        # the observed response attributes so target-level aggregation never
        # silently discards contradictory scanner evidence.
        return "path:%s|status:%s|size:%s" % (
            data.get("path") or "",
            data.get("status") if data.get("status") is not None else "unknown",
            data.get("size") if data.get("size") is not None else "unknown",
        )
    if kind == "sqli":
        return f"param:{data.get('parameter') or ''}"
    if kind == "sqli_database":
        return f"db:{data.get('name') or ''}"
    if kind == "sqli_table":
        return f"table:{data.get('database') or ''}.{data.get('table') or ''}"
    if kind.startswith("sqli_"):
        return f"key:{data.get('key') or ''}"
    if kind == "domain_expiry":
        return "domain_expiry"
    if kind == "registrar":
        return f"registrar:{data.get('registrar') or ''}"
    if kind == "nameserver":
        return f"ns:{data.get('ns') or ''}"
    if kind == "vulnerability":
        return f"template:{data.get('template') or ''}"
    if kind == "correlated":
        # Correlator findings carry pattern + service + version + cve.
        # Distinct service/version combos must not collapse.
        return "pattern:%s|%s|%s|%s" % (
            data.get("pattern") or "",
            data.get("service") or "",
            data.get("version") or "",
            data.get("cve") or "",
        )
    if kind == "msf_session":
        return "msf:%s" % (data.get("session_id") or data.get("sid") or "")
    if kind == "ntlm_hash":
        return "ntlm:%s" % (data.get("user") or data.get("username") or "")
    if kind == "hashcat_crack":
        return "hashcat:%s" % (data.get("hash") or "")[:32]
    # Fallback: a stable hash of the whole data dict, never just the
    # first value. Two distinct findings with different data must never
    # produce the same signature.
    import hashlib as _hashlib
    import json as _json
    blob = _json.dumps(data or {}, sort_keys=True, default=str)
    return "data:" + _hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


_SENSITIVE_COLUMNS = {
    "organizations": ("name", "scope_json", "metadata_json"),
    "organization_scope_events": ("scope_json", "actor_id"),
    "assessments": ("name", "objective", "scope_json", "metadata_json", "outcome_json", "owner_id"),
    "assets": ("canonical_target", "display_name", "ownership_json", "context_json", "fingerprint_json"),
    "assessment_assets": ("added_by",),
    "assessment_asset_events": ("snapshot_json", "provenance_json", "actor_id", "asset_id"),
    "assessment_events": ("payload_json", "actor_id"),
    "assessment_records": ("label", "data_json", "provenance_json", "withdrawal_reason", "created_by", "supersedes_id"),
    "assessment_relations": ("source_id", "target_id", "provenance_json", "created_by"),
    "assessment_evidence_refs": ("asset_id", "note", "job_id"),
    "assessment_outcomes": ("summary", "reason", "source_record_ids_json", "resolution_note", "recorded_by", "resolved_by"),
    "assessment_templates": ("name", "description", "template_json", "created_by"),
    "inventory_syncs": ("source_metadata_json", "source_id", "imported_by"),
    "assessment_lessons": ("record_json", "created_by"),
    "assessment_lesson_events": ("payload_json", "actor_id"),
    "assessment_lesson_evaluations": ("notes", "evaluated_by"),
    "assessment_snapshots": ("document_json",),
    "assessment_outcome_events": ("payload_json", "actor_id"),
    "assessment_source_bindings": ("job_id", "bound_by"),
    "assessment_execution_bindings": (
        "job_id", "assessment_id", "organization_id", "mission_id",
        "run_request_id", "bound_by",
    ),
    "workflow_run_requests": ("execution_context_json",),
    "inventory_asset_sources": ("source_id", "asset_id"),
    "jobs": ("target", "error"),
    "lines": ("text",),
    "findings": ("data_json", "raw_line", "enrichment_json", "verification_reason"),
    "coverage": ("target", "detail"),
    "sessions": ("host", "info_json"),
    "evidence": ("path", "note"),
    "ai_runs": ("goal", "error", "phase_history", "pending_question", "owner"),
    "ai_run_steps": ("action_json", "result_json"),
    "approvals": ("user", "answer", "note"),
    "missions": ("objective", "metadata_json"),
    "workflow_plans": ("plan_json",),
    "workflow_tasks": ("target", "inputs_json", "permissions_json", "result_json", "error"),
    "workflow_approvals": ("actor", "binding_json"),
    "workflow_events": ("detail_json",),
    "workflow_attempt_reconciliations": ("actor", "evidence_ref", "note"),
    "task_attempts": ("result_json", "error"),
}
_SENSITIVE_PRIMARY_KEYS = {
    "organizations": ("id",),
    "organization_scope_events": ("id",),
    "organization_memberships": ("organization_id", "principal_id"),
    "assessments": ("id",),
    "assets": ("id",),
    "assessment_assets": ("assessment_id", "asset_id"),
    "assessment_asset_events": ("id",),
    "assessment_events": ("id",),
    "assessment_records": ("id",),
    "assessment_relations": ("id",),
    "assessment_evidence_refs": ("id",),
    "assessment_outcomes": ("id",),
    "assessment_templates": ("id",),
    "inventory_syncs": ("id",),
    "assessment_lessons": ("revision_id",),
    "assessment_lesson_events": ("id",),
    "assessment_lesson_evaluations": ("id",),
    "assessment_snapshots": ("id",),
    "assessment_outcome_events": ("id",),
    "assessment_source_bindings": ("binding_id",),
    "assessment_execution_bindings": ("binding_id",),
    "workflow_run_requests": ("id",),
    "inventory_asset_sources": ("assessment_id", "source_id", "asset_id"),
    "jobs": ("id",), "lines": ("job_id", "seq"), "findings": ("job_id", "seq"),
    "coverage": ("job_id", "seq"), "sessions": ("id",), "evidence": ("job_id", "seq"),
    "ai_runs": ("id",), "ai_run_steps": ("run_id", "seq"), "approvals": ("run_id", "seq"),
    "missions": ("id",), "workflow_plans": ("id",), "workflow_tasks": ("id",),
    "workflow_approvals": ("approval_id",), "workflow_events": ("id",),
    "workflow_attempt_reconciliations": ("attempt_id",), "task_attempts": ("id",),
}
_ENCRYPTED_COLUMN_PREFIX = "whaxon:encrypted-column:"


class _SensitiveRow:
    def __init__(self, names, values):
        self._names = tuple(names)
        self._values = tuple(values)
        self._by_name = dict(zip(self._names, self._values, strict=True))

    def __getitem__(self, key):
        return self._values[key] if isinstance(key, int) else self._by_name[key]

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def keys(self):
        return self._names

    def get(self, key, default=None):
        try:
            return self[key]
        except (KeyError, IndexError, TypeError):
            return default



def _sql_split_top_level(source, delimiter=","):
    """Split a SQL fragment while respecting strings, comments and nested expressions."""
    parts, start, depth = [], 0, 0
    quote = None
    bracket = line_comment = block_comment = False
    i = 0
    while i < len(source):
        char = source[i]
        nxt = source[i + 1] if i + 1 < len(source) else ""
        if line_comment:
            if char == "\n": line_comment = False
            i += 1; continue
        if block_comment:
            if char == "*" and nxt == "/": block_comment = False; i += 2
            else: i += 1
            continue
        if quote:
            if char == quote:
                if nxt == quote: i += 2; continue
                quote = None
            elif char == "\\" and quote == "'": i += 2; continue
            i += 1; continue
        if bracket:
            if char == "]":
                if nxt == "]": i += 2; continue
                bracket = False
            i += 1; continue
        if char == "-" and nxt == "-": line_comment = True; i += 2; continue
        if char == "/" and nxt == "*": block_comment = True; i += 2; continue
        if char in ("'", '"', chr(96)): quote = char; i += 1; continue
        if char == "[": bracket = True; i += 1; continue
        if char == "(": depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0: raise ValueError("Unbalanced SQL parentheses")
        elif char == delimiter and depth == 0:
            parts.append(source[start:i].strip()); start = i + 1
        i += 1
    if quote or bracket or block_comment or depth:
        raise ValueError("Unbalanced SQL fragment")
    parts.append(source[start:].strip())
    return parts


def _sql_count_placeholders(source):
    """Count anonymous ? binds only; quoted/commented question marks are text."""
    count = 0
    quote = None
    bracket = line_comment = block_comment = False
    i = 0
    while i < len(source):
        char = source[i]
        nxt = source[i + 1] if i + 1 < len(source) else ""
        if line_comment:
            if char == "\n": line_comment = False
            i += 1; continue
        if block_comment:
            if char == "*" and nxt == "/": block_comment = False; i += 2
            else: i += 1
            continue
        if quote:
            if char == quote:
                if nxt == quote: i += 2; continue
                quote = None
            elif char == "\\" and quote == "'": i += 2; continue
            i += 1; continue
        if bracket:
            if char == "]":
                if nxt == "]": i += 2; continue
                bracket = False
            i += 1; continue
        if char == "-" and nxt == "-": line_comment = True; i += 2; continue
        if char == "/" and nxt == "*": block_comment = True; i += 2; continue
        if char in ("'", '"', chr(96)): quote = char; i += 1; continue
        if char == "[": bracket = True; i += 1; continue
        if char == "?":
            if nxt.isdigit(): raise ValueError("Numbered parameters are unsupported for sensitive writes")
            count += 1
        i += 1
    if quote or bracket or block_comment: raise ValueError("Unbalanced SQL fragment")
    return count


def _sql_matching_paren(source, opening):
    if opening >= len(source) or source[opening] != "(": raise ValueError("Expected opening parenthesis")
    depth = 0
    quote = None
    bracket = line_comment = block_comment = False
    i = opening
    while i < len(source):
        char = source[i]
        nxt = source[i + 1] if i + 1 < len(source) else ""
        if line_comment:
            if char == "\n": line_comment = False
            i += 1; continue
        if block_comment:
            if char == "*" and nxt == "/": block_comment = False; i += 2
            else: i += 1
            continue
        if quote:
            if char == quote:
                if nxt == quote: i += 2; continue
                quote = None
            elif char == "\\" and quote == "'": i += 2; continue
            i += 1; continue
        if bracket:
            if char == "]":
                if nxt == "]": i += 2; continue
                bracket = False
            i += 1; continue
        if char == "-" and nxt == "-": line_comment = True; i += 2; continue
        if char == "/" and nxt == "*": block_comment = True; i += 2; continue
        if char in ("'", '"', chr(96)): quote = char; i += 1; continue
        if char == "[": bracket = True; i += 1; continue
        if char == "(": depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0: return i
        i += 1
    raise ValueError("Unbalanced SQL parentheses")


def _sql_find_top_level_keyword(source, keyword):
    depth = 0
    quote = None
    bracket = line_comment = block_comment = False
    upper, target, i = source.upper(), keyword.upper(), 0
    while i < len(source):
        char = source[i]
        nxt = source[i + 1] if i + 1 < len(source) else ""
        if line_comment:
            if char == "\n": line_comment = False
            i += 1; continue
        if block_comment:
            if char == "*" and nxt == "/": block_comment = False; i += 2
            else: i += 1
            continue
        if quote:
            if char == quote:
                if nxt == quote: i += 2; continue
                quote = None
            elif char == "\\" and quote == "'": i += 2; continue
            i += 1; continue
        if bracket:
            if char == "]":
                if nxt == "]": i += 2; continue
                bracket = False
            i += 1; continue
        if char == "-" and nxt == "-": line_comment = True; i += 2; continue
        if char == "/" and nxt == "*": block_comment = True; i += 2; continue
        if char in ("'", '"', chr(96)): quote = char; i += 1; continue
        if char == "[": bracket = True; i += 1; continue
        if char == "(": depth += 1; i += 1; continue
        if char == ")":
            depth -= 1
            if depth < 0: raise ValueError("Unbalanced SQL parentheses")
            i += 1; continue
        if depth == 0 and upper.startswith(target, i):
            before = source[i - 1] if i else " "
            after = source[i + len(target)] if i + len(target) < len(source) else " "
            if not (before.isalnum() or before == "_") and not (after.isalnum() or after == "_"): return i
        i += 1
    if quote or bracket or block_comment or depth: raise ValueError("Unbalanced SQL fragment")
    return None


def _sql_parse_sensitive_insert(sql):
    match = re.match(r"\s*(?:INSERT(?:\s+OR\s+\w+)?\s+INTO|REPLACE\s+INTO)\s+([A-Za-z_][A-Za-z0-9_]*)", sql, re.I)
    if not match: return None
    table, position = match.group(1).lower(), match.end()
    while position < len(sql) and sql[position].isspace(): position += 1
    columns = None
    if position < len(sql) and sql[position] == "(":
        end = _sql_matching_paren(sql, position)
        columns = [p.strip().strip('"[]') for p in _sql_split_top_level(sql[position + 1:end])]
        position = end + 1
    while position < len(sql) and sql[position].isspace(): position += 1
    values = re.match(r"VALUES\b", sql[position:], re.I)
    if not values: return None
    position += values.end()
    while position < len(sql) and sql[position].isspace(): position += 1
    if position >= len(sql) or sql[position] != "(": return None
    end = _sql_matching_paren(sql, position)
    if sql[end + 1:].strip() not in ("", ";"): return None
    return table, columns, _sql_split_top_level(sql[position + 1:end])


def _sql_parse_sensitive_update(sql):
    match = re.match(r"\s*UPDATE(?:\s+OR\s+\w+)?\s+([A-Za-z_][A-Za-z0-9_]*)\s+SET\b", sql, re.I)
    if not match: return None
    where_start = _sql_find_top_level_keyword(sql, "WHERE")
    if where_start is None or where_start < match.end(): return None
    table = match.group(1).lower()
    assignments = sql[match.end():where_start].strip()
    where = sql[where_start + len("WHERE"):].strip()
    if where.endswith(";"): where = where[:-1].rstrip()
    if not assignments or not where or _sql_find_top_level_keyword(where, "RETURNING") is not None: return None
    return table, assignments, where


class _SensitiveBatch:
    def __init__(self, statements):
        self.statements = statements


class _SensitiveCursor(sqlite3.Cursor):
    @property
    def rowcount(self):
        override = getattr(self, "_sensitive_rowcount_override", None)
        return super().rowcount if override is None else override

    def execute(self, sql, parameters=()):
        self._sensitive_rowcount_override = None
        store = self.connection._store
        sql = store._rewrite_sensitive_scalar_subqueries(sql)
        store._validate_sensitive_projection_shapes(sql)
        sql = store._include_identity_columns(sql)
        self._store_sql = sql
        self._store_params = parameters
        deferred_index = store._defer_autoincrement_sensitive_insert(sql, parameters, self.connection)
        if deferred_index is not None:
            values = list(parameters)
            plaintext = values[deferred_index]
            values[deferred_index] = ""
            own_tx = not self.connection.in_transaction
            savepoint = "whaxon_sensitive_insert"
            if own_tx:
                super().execute("BEGIN IMMEDIATE")
            else:
                super().execute("SAVEPOINT " + savepoint)
            try:
                super().execute(sql, tuple(values))
                event_id = self.lastrowid
                store._ensure_sensitive_key_state(self.connection)
                sealed = store._seal_sensitive_cell("workflow_events", "detail_json", {"id": event_id}, plaintext)
                super().execute("UPDATE workflow_events SET detail_json=? WHERE id=?", (sealed, event_id))
                if own_tx:
                    super().execute("COMMIT")
                else:
                    super().execute("RELEASE SAVEPOINT " + savepoint)
                return self
            except Exception:
                if own_tx:
                    super().execute("ROLLBACK")
                else:
                    super().execute("ROLLBACK TO SAVEPOINT " + savepoint)
                    super().execute("RELEASE SAVEPOINT " + savepoint)
                raise
        protected = store._protect_sensitive_write(self.connection, sql, parameters)
        if not isinstance(protected, _SensitiveBatch):
            return super().execute(sql, protected)
        own_transaction = not self.connection.in_transaction
        savepoint = "whaxon_sensitive_batch"
        total_rowcount = 0
        try:
            if own_transaction:
                super().execute("BEGIN IMMEDIATE")
            else:
                super().execute("SAVEPOINT " + savepoint)
            for statement, bound in protected.statements:
                super().execute(statement, bound)
                if self.rowcount > 0:
                    total_rowcount += self.rowcount
            if own_transaction:
                super().execute("COMMIT")
            else:
                super().execute("RELEASE SAVEPOINT " + savepoint)
            self._sensitive_rowcount_override = total_rowcount
            return self
        except Exception:
            self._sensitive_rowcount_override = None
            if own_transaction:
                if self.connection.in_transaction:
                    super().execute("ROLLBACK")
            else:
                super().execute("ROLLBACK TO SAVEPOINT " + savepoint)
                super().execute("RELEASE SAVEPOINT " + savepoint)
            raise

    def executemany(self, sql, seq_of_parameters):
        for parameters in seq_of_parameters:
            self.execute(sql, parameters)
        return self

    def _decode(self, row):
        if row is None:
            return None
        names = [item[0] for item in self.description or ()]
        values = list(row)
        row_values = dict(zip(names, values, strict=True))
        visible = [(name, value) for name, value in zip(names, values, strict=True) if not name.startswith("__whaxon_pk_")]
        output_names = [name for name, _ in visible]
        output_values = []
        for name, value in visible:
            if isinstance(value, str) and value.startswith(_ENCRYPTED_COLUMN_PREFIX):
                value = self.connection._store._decrypt_sensitive_cell(value, selected_column=name, row_values=row_values, query=getattr(self, "_store_sql", ""))
            output_values.append(value)
        return _SensitiveRow(output_names, output_values)

    def fetchone(self):
        return self._decode(super().fetchone())

    def fetchmany(self, size=None):
        rows = super().fetchmany() if size is None else super().fetchmany(size)
        return [self._decode(row) for row in rows]

    def fetchall(self):
        return [self._decode(row) for row in super().fetchall()]

    def __iter__(self):
        while True:
            row = self.fetchone()
            if row is None:
                break
            yield row


class _SensitiveConnection(sqlite3.Connection):
    def cursor(self, factory=None):
        return super().cursor(factory=factory or _SensitiveCursor)

    def execute(self, sql, parameters=()):
        return self.cursor().execute(sql, parameters)

    def executemany(self, sql, seq_of_parameters):
        return self.cursor().executemany(sql, seq_of_parameters)


class JobStore:
    def __init__(self, db_path):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._vault = None
        c = self._conn()
        try:
            c.executescript(SCHEMA)
            for column in (
                "capability_id TEXT", "provider_id TEXT", "provider_version TEXT",
                "manifest_fingerprint TEXT",
                "effect_state TEXT NOT NULL DEFAULT 'intent_recorded'",
                "effect_started_at REAL", "effect_finished_at REAL",
                "effect_error TEXT",
                "recovery_state TEXT NOT NULL DEFAULT 'pending'",
                "last_reconciled_at REAL",
            ):
                try:
                    c.execute(
                        f"ALTER TABLE engine_v2_execution_jobs ADD COLUMN {column}"
                    )
                except sqlite3.OperationalError:
                    pass
            # Durable worker leases. Existing databases are upgraded in place.
            try:
                c.execute("ALTER TABLE task_attempts ADD COLUMN heartbeat_at REAL")
            except sqlite3.OperationalError:
                pass
            for column, definition in (
                ("lease_owner", "TEXT"),
                ("lease_token", "TEXT"),
                ("heartbeat_at", "REAL"),
            ):
                try:
                    c.execute(f"ALTER TABLE jobs ADD COLUMN {column} {definition}")
                except sqlite3.OperationalError:
                    pass
            # Migration: add phase column to ai_runs if absent (step 2 of the
            # agent-architecture migration plan). Idempotent: SQLite raises
            # if the column exists, which we swallow.
            try:
                c.execute("ALTER TABLE ai_runs ADD COLUMN phase TEXT DEFAULT 'recon'")
            except sqlite3.OperationalError:
                pass
            try:
                c.execute("ALTER TABLE ai_runs ADD COLUMN phase_history TEXT DEFAULT '[]'")
            except sqlite3.OperationalError:
                pass
            try:
                c.execute("ALTER TABLE ai_runs ADD COLUMN pending_question TEXT DEFAULT ''")
            except sqlite3.OperationalError:
                pass
            try:
                c.execute("ALTER TABLE ai_runs ADD COLUMN tokens_in INTEGER DEFAULT 0")
            except sqlite3.OperationalError:
                pass
            try:
                c.execute("ALTER TABLE ai_runs ADD COLUMN tokens_out INTEGER DEFAULT 0")
            except sqlite3.OperationalError:
                pass
            try:
                c.execute("ALTER TABLE ai_runs ADD COLUMN cost_usd REAL")
            except sqlite3.OperationalError:
                pass
            try:
                c.execute("ALTER TABLE ai_runs ADD COLUMN owner TEXT DEFAULT 'local'")
            except sqlite3.OperationalError:
                pass
            try:
                c.execute("ALTER TABLE ai_runs ADD COLUMN consecutive_failures INTEGER DEFAULT 0")
            except sqlite3.OperationalError:
                pass
            try:
                c.execute("ALTER TABLE ai_runs ADD COLUMN auto INTEGER DEFAULT 0")
            except sqlite3.OperationalError:
                pass
            try:
                c.execute("ALTER TABLE findings ADD COLUMN verification_status TEXT DEFAULT 'candidate'")
            except sqlite3.OperationalError:
                pass
            try:
                c.execute("ALTER TABLE findings ADD COLUMN verified_by TEXT DEFAULT 'engine'")
            except sqlite3.OperationalError:
                pass
            try:
                c.execute("ALTER TABLE findings ADD COLUMN verification_reason TEXT DEFAULT ''")
            except sqlite3.OperationalError:
                pass
            try:
                c.execute("ALTER TABLE coverage ADD COLUMN phase TEXT DEFAULT ''")
            except sqlite3.OperationalError:
                pass
            for column, definition in (("sha256", "TEXT"), ("size_bytes", "INTEGER")):
                try:
                    c.execute(f"ALTER TABLE evidence ADD COLUMN {column} {definition}")
                except sqlite3.OperationalError:
                    pass
            try:
                c.execute("ALTER TABLE workflow_tasks ADD COLUMN active_attempt_id TEXT")
            except sqlite3.OperationalError:
                pass
            try:
                c.execute("ALTER TABLE workflow_tasks ADD COLUMN task_key TEXT")
            except sqlite3.OperationalError:
                pass
            c.execute("UPDATE workflow_tasks SET task_key=id WHERE task_key IS NULL")
            for column, definition in (
                ("durable_identity", "TEXT"),
                ("transport", "TEXT"),
                ("generation", "INTEGER NOT NULL DEFAULT 1"),
                ("reconnect_count", "INTEGER NOT NULL DEFAULT 0"),
                ("identity_confidence", "TEXT NOT NULL DEFAULT 'weak'"),
                ("last_error", "TEXT"),
                ("closed_at", "REAL"),
            ):
                try:
                    c.execute(f"ALTER TABLE sessions ADD COLUMN {column} {definition}")
                except sqlite3.OperationalError:
                    pass
            c.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_sessions_durable_identity "
                "ON sessions(durable_identity) WHERE durable_identity IS NOT NULL"
            )
            c.execute(
                "CREATE TABLE IF NOT EXISTS session_events ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, "
                "durable_identity TEXT NOT NULL, from_state TEXT, to_state TEXT NOT NULL, "
                "reason TEXT NOT NULL, detail_json TEXT NOT NULL DEFAULT '{}', at REAL NOT NULL)"
            )
            c.execute(
                "CREATE INDEX IF NOT EXISTS idx_session_events_identity "
                "ON session_events(durable_identity, id)"
            )
            c.execute("CREATE TABLE IF NOT EXISTS approvals (run_id TEXT, seq INTEGER, user TEXT, answer TEXT, note TEXT, at REAL, PRIMARY KEY (run_id, seq))")
            c.execute(
                "CREATE TABLE IF NOT EXISTS workflow_auth_epochs ("
                "plan_id TEXT PRIMARY KEY, auth_epoch INTEGER NOT NULL DEFAULT 1, "
                "revocation_in_flight INTEGER NOT NULL DEFAULT 0, updated_at REAL NOT NULL)"
            )
            from .assessment_store import migrate_assessment_schema
            migrate_assessment_schema(c)
            sensitive_migrated = self._migrate_sensitive_columns(c)
            har_redacted = self._migrate_har_sensitive_data(c)
        finally: c.close()
        if sensitive_migrated or har_redacted:
            maintenance = sqlite3.connect(self.path, timeout=10.0, isolation_level=None)
            try:
                maintenance.execute("PRAGMA secure_delete=ON")
                maintenance.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                maintenance.execute("VACUUM")
                maintenance.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                maintenance.execute(
                    "UPDATE sensitive_column_migrations SET vacuumed_at=? "
                    "WHERE migration_id='a230-field-encryption-v1'",
                    (time.time(),),
                )
                maintenance.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                maintenance.close()
    def _migrate_har_sensitive_data(self, connection):
        """Redact legacy HAR credentials once, before the store serves findings."""
        connection.execute(
            "CREATE TABLE IF NOT EXISTS whaxon_data_migrations ("
            "migration_id TEXT PRIMARY KEY, completed_at REAL NOT NULL, row_count INTEGER NOT NULL)"
        )
        migration_id = "har-sensitive-redaction-v1"
        if connection.execute(
            "SELECT 1 FROM whaxon_data_migrations WHERE migration_id=?", (migration_id,)
        ).fetchone():
            return False

        changed = False
        changed_rows = 0
        connection.execute("BEGIN IMMEDIATE")
        try:
            rows = connection.execute(
                "SELECT job_id, seq, source, data_json, raw_line FROM findings "
                "WHERE lower(source)='har'"
            ).fetchall()
            for row in rows:
                try:
                    data = json.loads(row["data_json"] or "{}")
                except (json.JSONDecodeError, TypeError):
                    # Leave malformed historical payloads untouched for a
                    # separate integrity review; never rewrite them as empty data.
                    continue
                safe_data, safe_line = redact_har_finding(data, row["raw_line"] or "")
                encoded = json.dumps(safe_data, ensure_ascii=False, separators=(",", ":"))
                if encoded == row["data_json"] and safe_line == (row["raw_line"] or ""):
                    continue
                connection.execute(
                    "UPDATE findings SET data_json=?, raw_line=? WHERE job_id=? AND seq=?",
                    (encoded, safe_line, row["job_id"], row["seq"]),
                )
                changed = True
                changed_rows += 1
            connection.execute(
                "INSERT INTO whaxon_data_migrations (migration_id, completed_at, row_count) "
                "VALUES (?, ?, ?)",
                (migration_id, time.time(), changed_rows),
            )
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        return changed

    def _migrate_sensitive_columns(self, connection):
        """Encrypt legacy plaintext cells and report whether VACUUM is pending."""
        from .sensitive_vault import SensitiveVaultError

        raw = sqlite3.Connection.cursor(connection)
        changed = False
        migrated_rows = 0
        encrypted_found = False
        vacuum_required = False
        try:
            raw.execute("BEGIN IMMEDIATE")
            raw.execute(
                "CREATE TABLE IF NOT EXISTS sensitive_column_key_state ("
                "singleton INTEGER PRIMARY KEY CHECK(singleton=1), "
                "key_id TEXT NOT NULL, envelope_version INTEGER NOT NULL, updated_at REAL NOT NULL)"
            )
            raw.execute(
                "CREATE TABLE IF NOT EXISTS sensitive_column_migrations ("
                "migration_id TEXT PRIMARY KEY, completed_at REAL NOT NULL, "
                "key_id TEXT NOT NULL, row_count INTEGER NOT NULL, vacuumed_at REAL)"
            )
            try:
                raw.execute("ALTER TABLE sensitive_column_migrations ADD COLUMN vacuumed_at REAL")
            except sqlite3.OperationalError:
                pass

            key_state = raw.execute(
                "SELECT key_id, envelope_version FROM sensitive_column_key_state WHERE singleton=1"
            ).fetchone()
            migration = raw.execute(
                "SELECT key_id, vacuumed_at FROM sensitive_column_migrations "
                "WHERE migration_id='a230-field-encryption-v1'"
            ).fetchone()

            for table, columns in _SENSITIVE_COLUMNS.items():
                pk = _SENSITIVE_PRIMARY_KEYS[table]
                present = {row[1] for row in raw.execute(f"PRAGMA table_info({table})").fetchall()}
                if not set(pk).issubset(present):
                    continue
                for column in columns:
                    if column not in present:
                        continue
                    select_cols = ", ".join([*pk, column])
                    rows = raw.execute(
                        f"SELECT {select_cols} FROM {table} "
                        f"WHERE {column} IS NOT NULL AND {column} != ''"
                    ).fetchall()
                    for row in rows:
                        value = row[column]
                        identity_values = {key: row[key] for key in pk}
                        identity = self._row_identity(table, identity_values)
                        if isinstance(value, str) and value.startswith(_ENCRYPTED_COLUMN_PREFIX):
                            envelope = json.loads(
                                base64.b64decode(value[len(_ENCRYPTED_COLUMN_PREFIX):], validate=True)
                            )
                            context = envelope.get("context", {})
                            if (
                                context.get("table") != table
                                or context.get("column") != column
                                or context.get("row_id") != identity
                            ):
                                raise SensitiveVaultError(
                                    "Existing encrypted column has invalid row binding"
                                )
                            self._sensitive_vault().open_column(
                                value, table=table, column=column, row_id=identity
                            )
                            encrypted_found = True
                            continue
                        sealed = self._seal_sensitive_cell(
                            table, column, identity_values, value
                        )
                        where = " AND ".join(f"{key}=?" for key in pk)
                        raw.execute(
                            f"UPDATE {table} SET {column}=? WHERE {where}",
                            (sealed, *(identity_values[key] for key in pk)),
                        )
                        changed = True
                        migrated_rows += 1

            if changed or encrypted_found:
                vault = self._sensitive_vault()
                if key_state is not None:
                    if key_state["key_id"] != vault.key_id:
                        raise SensitiveVaultError(
                            "Sensitive database key differs from the configured vault key"
                        )
                    if key_state["envelope_version"] != 1:
                        raise SensitiveVaultError(
                            "Unsupported sensitive database envelope version"
                        )
                else:
                    raw.execute(
                        "INSERT INTO sensitive_column_key_state "
                        "(singleton, key_id, envelope_version, updated_at) VALUES (1, ?, 1, ?)",
                        (vault.key_id, time.time()),
                    )

                if migration is not None and migration["key_id"] != vault.key_id:
                    raise SensitiveVaultError(
                        "Sensitive database migration key differs from the configured vault key"
                    )
                if changed or migration is None:
                    raw.execute(
                        "INSERT INTO sensitive_column_migrations "
                        "(migration_id, completed_at, key_id, row_count, vacuumed_at) "
                        "VALUES ('a230-field-encryption-v1', ?, ?, ?, NULL) "
                        "ON CONFLICT(migration_id) DO UPDATE SET "
                        "completed_at=excluded.completed_at, key_id=excluded.key_id, "
                        "row_count=excluded.row_count, vacuumed_at=NULL",
                        (time.time(), vault.key_id, migrated_rows),
                    )
                    migration = {"key_id": vault.key_id, "vacuumed_at": None}
                vacuum_required = migration["vacuumed_at"] is None

            # A prior process can stop after encrypting and deleting the last
            # affected row but before VACUUM. The durable marker still requires
            # compaction to remove any old plaintext pages from the live file.
            if migration is not None and migration["vacuumed_at"] is None:
                vacuum_required = True

            raw.execute("COMMIT")
        except Exception:
            try:
                raw.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            raw.close()
        return vacuum_required

    def _ensure_sensitive_key_state(self, connection):
        """Bind first-use encrypted writes to a durable, rotation-ready key state."""
        from .sensitive_vault import SensitiveVaultError

        vault = self._sensitive_vault()
        state = connection.execute(
            "SELECT key_id, envelope_version FROM sensitive_column_key_state WHERE singleton=1"
        ).fetchone()
        migration = connection.execute(
            "SELECT key_id FROM sensitive_column_migrations "
            "WHERE migration_id='a230-field-encryption-v1'"
        ).fetchone()
        if state is not None and (
            state["key_id"] != vault.key_id or state["envelope_version"] != 1
        ):
            raise SensitiveVaultError(
                "Sensitive database key differs from the configured vault key"
            )
        if migration is not None and migration["key_id"] != vault.key_id:
            raise SensitiveVaultError(
                "Sensitive database migration key differs from the configured vault key"
            )
        now = time.time()
        connection.execute(
            "INSERT OR IGNORE INTO sensitive_column_key_state "
            "(singleton, key_id, envelope_version, updated_at) VALUES (1, ?, 1, ?)",
            (vault.key_id, now),
        )
        connection.execute(
            "INSERT OR IGNORE INTO sensitive_column_migrations "
            "(migration_id, completed_at, key_id, row_count, vacuumed_at) "
            "VALUES ('a230-field-encryption-v1', ?, ?, 0, ?)",
            (now, vault.key_id, now),
        )
        state = connection.execute(
            "SELECT key_id, envelope_version FROM sensitive_column_key_state WHERE singleton=1"
        ).fetchone()
        migration = connection.execute(
            "SELECT key_id FROM sensitive_column_migrations "
            "WHERE migration_id='a230-field-encryption-v1'"
        ).fetchone()
        if (
            state is None or state["key_id"] != vault.key_id
            or state["envelope_version"] != 1
            or migration is None or migration["key_id"] != vault.key_id
        ):
            raise SensitiveVaultError(
                "Sensitive database key state could not be initialized safely"
            )

    def _sensitive_vault(self):
        if self._vault is None:
            from .sensitive_vault import SensitiveEvidenceVault
            try:
                self._vault = SensitiveEvidenceVault(self.path.parent / "sensitive-evidence")
            except Exception as exc:
                from .sensitive_vault import SensitiveVaultError
                raise SensitiveVaultError("Sensitive JobStore data is locked: configure WHAXON_SENSITIVE_VAULT_KEY_FILE with the operator-managed key") from exc
        return self._vault

    def sensitive_lookup_token(self, namespace, value):
        """Create a stable keyed index without storing plaintext sensitive identifiers."""
        return self._sensitive_vault().lookup_token(namespace, value)

    @staticmethod
    def _row_identity(table, values):
        keys = _SENSITIVE_PRIMARY_KEYS.get(table)
        if not keys:
            raise ValueError(f"No primary key configured for sensitive table {table}")
        identity = {}
        for key in keys:
            hidden = f"__whaxon_pk_{table}_{key}"
            if hidden in values:
                identity[key] = values[hidden]
            elif key in values:
                identity[key] = values[key]
            else:
                raise ValueError(f"Cannot bind sensitive {table} value to its row identity")
        if any(value is None for value in identity.values()):
            raise ValueError(f"Cannot bind sensitive {table} value to a complete row identity")
        return json.dumps(identity, sort_keys=True, separators=(",", ":"), default=str)

    def _seal_sensitive_cell(self, table, column, row_values, value):
        if value is None or value == "":
            return value
        if isinstance(value, bytes):
            value = value.decode("utf-8")
        if not isinstance(value, str):
            value = str(value)
        identity = self._row_identity(table, row_values)
        return self._sensitive_vault().seal_column(value, table=table, column=column, row_id=identity)

    def _rewrite_sensitive_scalar_subqueries(self, sql):
        # Rewrite direct sensitive projections at every SELECT scope, including
        # scalar subqueries, CTE bodies, and derived-table projections. The
        # source PK is passed to the registered SQL function, so row binding
        # remains exact even when the outer query has no row identity.
        aggregate_pattern = re.compile(
            r"(?P<head>\bSELECT\s+)(?P<aggregate>MIN|MAX|SUM|AVG)"
            r"\s*\(\s*(?P<qual>[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?"
            r"(?P<column>[A-Za-z_][A-Za-z0-9_]*)\s*\)"
            r"(?:\s+(?:AS\s+)?(?P<out>[A-Za-z_][A-Za-z0-9_]*))?"
            r"(?P<gap>\s+FROM\s+)"
            r"(?P<table>[A-Za-z_][A-Za-z0-9_]*)"
            r"(?:\s+(?:AS\s+)?(?P<alias>[A-Za-z_][A-Za-z0-9_]*))?",
            re.IGNORECASE,
        )
        count_distinct_pattern = re.compile(
            r"(?P<head>\bSELECT\s+)COUNT\s*\(\s*DISTINCT\s+"
            r"(?P<qual>[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?"
            r"(?P<column>[A-Za-z_][A-Za-z0-9_]*)\s*\)"
            r"(?:\s+(?:AS\s+)?(?P<out>[A-Za-z_][A-Za-z0-9_]*))?"
            r"(?P<gap>\s+FROM\s+)"
            r"(?P<table>[A-Za-z_][A-Za-z0-9_]*)"
            r"(?:\s+(?:AS\s+)?(?P<alias>[A-Za-z_][A-Za-z0-9_]*))?",
            re.IGNORECASE,
        )
        select_pattern = re.compile(
            r"(?P<head>\bSELECT\s+(?:DISTINCT\s+)?)"
            r"(?P<qual>[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?"
            r"(?P<column>[A-Za-z_][A-Za-z0-9_]*)"
            r"(?:\s+(?:AS\s+)?(?P<out>[A-Za-z_][A-Za-z0-9_]*))?"
            r"(?P<gap>\s+FROM\s+)"
            r"(?P<table>[A-Za-z_][A-Za-z0-9_]*)"
            r"(?:\s+(?:AS\s+)?(?P<alias>[A-Za-z_][A-Za-z0-9_]*))?",
            re.IGNORECASE,
        )
        reserved = {
            "where", "join", "left", "right", "inner", "outer", "cross",
            "full", "order", "group", "limit", "offset", "on", "union",
            "intersect", "except", "having", "window", "returning",
        }

        def replace_aggregate(match):
            column = match.group("column").lower()
            table = match.group("table").lower()
            raw_alias = (match.group("alias") or "").lower()
            has_alias = bool(raw_alias and raw_alias not in reserved)
            alias = raw_alias if has_alias else table
            if table not in _SENSITIVE_COLUMNS or column not in _SENSITIVE_COLUMNS[table]:
                return match.group(0)
            qualifier = match.group("qual")
            source = qualifier.rstrip().rstrip(".").strip() if qualifier else alias
            tail = sql[match.end():]
            next_select = re.search(r"\bSELECT\b", tail, re.IGNORECASE)
            scope_tail = tail[:next_select.start()] if next_select else tail
            if not qualifier and re.search(r"\bJOIN\b", scope_tail, re.IGNORECASE):
                return match.group(0)
            args = [repr(table), repr(column), source + "." + column]
            args.extend(source + "." + key for key in _SENSITIVE_PRIMARY_KEYS[table])
            expression = match.group("aggregate") + "(whaxon_decrypt(" + ", ".join(args) + "))"
            output_name = match.group("out")
            if output_name:
                expression += " AS " + output_name
            else:
                expression += " AS \"" + match.group("aggregate") + "(" + column + ")\""
            return match.group("head") + expression + match.group("gap") + match.group("table") + ((" " + match.group("alias")) if match.group("alias") else "")

        sql = aggregate_pattern.sub(replace_aggregate, sql)

        def replace_count_distinct(match):
            column = match.group("column").lower()
            table = match.group("table").lower()
            raw_alias = (match.group("alias") or "").lower()
            has_alias = bool(raw_alias and raw_alias not in reserved)
            alias = raw_alias if has_alias else table
            if table not in _SENSITIVE_COLUMNS or column not in _SENSITIVE_COLUMNS[table]:
                return match.group(0)
            qualifier = match.group("qual")
            source = qualifier.rstrip().rstrip(".").strip() if qualifier else alias
            tail = sql[match.end():]
            next_select = re.search(r"\bSELECT\b", tail, re.IGNORECASE)
            scope_tail = tail[:next_select.start()] if next_select else tail
            if not qualifier and re.search(r"\bJOIN\b", scope_tail, re.IGNORECASE):
                return match.group(0)
            args = [repr(table), repr(column), source + "." + column]
            args.extend(source + "." + key for key in _SENSITIVE_PRIMARY_KEYS[table])
            expression = "COUNT(DISTINCT whaxon_decrypt(" + ", ".join(args) + "))"
            output_name = match.group("out")
            expression += (" AS " + output_name) if output_name else " AS \"COUNT(DISTINCT " + column + ")\""
            return match.group("head") + expression + match.group("gap") + match.group("table") + ((" " + match.group("alias")) if match.group("alias") else "")

        sql = count_distinct_pattern.sub(replace_count_distinct, sql)

        def replace(match):
            column = match.group("column").lower()
            table = match.group("table").lower()
            raw_alias = (match.group("alias") or "").lower()
            has_alias = bool(raw_alias and raw_alias not in reserved)
            alias = raw_alias if has_alias else table
            if table not in _SENSITIVE_COLUMNS or column not in _SENSITIVE_COLUMNS[table]:
                return match.group(0)
            qualifier = match.group("qual")
            source = qualifier.rstrip().rstrip(".").strip() if qualifier else alias
            # An unqualified field in a joined query has ambiguous provenance.
            # Do not guess its source table.
            tail = sql[match.end():]
            next_select = re.search(r"\bSELECT\b", tail, re.IGNORECASE)
            scope_tail = tail[:next_select.start()] if next_select else tail
            if not qualifier and re.search(r"\bJOIN\b", scope_tail, re.IGNORECASE):
                return match.group(0)
            keys = _SENSITIVE_PRIMARY_KEYS[table]
            args = [repr(table), repr(column), source + "." + column]
            args.extend(source + "." + key for key in keys)
            output_name = match.group("out") or column
            # Retain the selected column name for outer CTE/derived references.
            return (
                match.group("head")
                + "whaxon_decrypt(" + ", ".join(args) + ") AS " + output_name
                + match.group("gap") + match.group("table")
                + ((" " + match.group("alias")) if match.group("alias") else "")
            )

        return select_pattern.sub(replace, sql)

    def _sql_decrypt(self, table, column, value, *primary_key_values):
        from .sensitive_vault import SensitiveVaultError
        table = str(table).lower()
        column = str(column).lower()
        if table not in _SENSITIVE_COLUMNS or column not in _SENSITIVE_COLUMNS[table]:
            raise SensitiveVaultError("SQL decrypt requested for an unclassified column")
        if not isinstance(value, str) or not value.startswith(_ENCRYPTED_COLUMN_PREFIX):
            return value
        keys = _SENSITIVE_PRIMARY_KEYS[table]
        if len(primary_key_values) != len(keys):
            raise SensitiveVaultError("SQL decrypt requires the complete source primary key")
        identity = self._row_identity(table, dict(zip(keys, primary_key_values, strict=True)))
        envelope = json.loads(base64.b64decode(value[len(_ENCRYPTED_COLUMN_PREFIX):], validate=True))
        context = envelope.get("context", {})
        if context.get("table") != table or context.get("column") != column or context.get("row_id") != identity:
            raise SensitiveVaultError("SQL decrypt source row does not match encrypted context")
        return self._sensitive_vault().open_column(value, table=table, column=column, row_id=identity)

    def _include_identity_columns(self, sql):
        start = re.match(r"\s*SELECT\s+(DISTINCT\s+)?", sql, re.IGNORECASE)
        if not start:
            return sql
        distinct = start.group(1)
        projection_start = start.end()
        quote = None
        depth = 0
        from_start = None
        i = projection_start
        while i < len(sql):
            char = sql[i]
            if quote:
                if char == quote:
                    if i + 1 < len(sql) and sql[i + 1] == quote:
                        i += 2
                        continue
                    quote = None
            elif char in ("'", '"', "`"):
                quote = char
            elif char == "(":
                depth += 1
            elif char == ")":
                depth = max(0, depth - 1)
            elif depth == 0 and sql[i:i + 4].upper() == "FROM":
                before_ok = i == 0 or not (sql[i - 1].isalnum() or sql[i - 1] == "_")
                after_ok = i + 4 == len(sql) or not (sql[i + 4].isalnum() or sql[i + 4] == "_")
                if before_ok and after_ok:
                    from_start = i
                    break
            i += 1
        if from_start is None:
            return sql
        projection = sql[projection_start:from_start].strip()
        remainder = sql[from_start + 4:].lstrip()
        # Only direct sources in this SELECT may supply hidden primary keys.
        # Nested subqueries can reference the same sensitive table under a
        # different alias; counting them here would suppress valid identity
        # projection for the outer source.
        top_level_remainder = []
        depth = 0
        quote = None
        index = 0
        while index < len(remainder):
            char = remainder[index]
            if quote:
                top_level_remainder.append(" ")
                if char == quote:
                    if index + 1 < len(remainder) and remainder[index + 1] == quote:
                        top_level_remainder.append(" ")
                        index += 2
                        continue
                    quote = None
            elif char in ("'", '"', "`"):
                quote = char
                top_level_remainder.append(" ")
            elif char == "(":
                depth += 1
                top_level_remainder.append(" ")
            elif char == ")":
                depth = max(0, depth - 1)
                top_level_remainder.append(" ")
            else:
                top_level_remainder.append(char if depth == 0 else " ")
            index += 1
        table_matches = []
        refs = re.finditer(
            r"\b(?:FROM|JOIN)\s+([A-Za-z_][A-Za-z0-9_]*)(?:\s+(?:AS\s+)?([A-Za-z_][A-Za-z0-9_]*))?",
            "FROM " + "".join(top_level_remainder), re.IGNORECASE,
        )
        reserved = {"where", "join", "left", "right", "inner", "outer", "cross", "full", "on", "order", "group", "limit", "offset", "union", "having"}
        for found in refs:
            table = found.group(1).lower()
            alias = (found.group(2) or table).lower()
            if alias in reserved:
                alias = table
            if table in _SENSITIVE_COLUMNS and (table, alias) not in table_matches:
                table_matches.append((table, alias))
        if not table_matches:
            return sql
        projection_lower = projection.lower()
        wildcard = projection == "*" or any(
            re.search(r"\b" + re.escape(alias) + r"\s*\.\s*\*", projection_lower)
            for _, alias in table_matches
        )
        sensitive_projected = []
        for table, alias in table_matches:
            if wildcard:
                sensitive_projected.append((table, alias))
                continue
            for column in _SENSITIVE_COLUMNS[table]:
                if re.search(r"(?:\b" + re.escape(alias) + r"\s*\.\s*|\b)" + re.escape(column) + r"\b", projection_lower):
                    sensitive_projected.append((table, alias))
                    break
        if not sensitive_projected:
            return sql
        # The current hidden-key labels are table-scoped. If a sensitive table
        # appears through multiple aliases, injecting one of those aliases'
        # keys could bind ciphertext from the other alias to the wrong row.
        # Leave the query shape untouched; strict decoding will fail closed.
        sensitive_tables = {table for table, _ in sensitive_projected}
        for table in sensitive_tables:
            aliases = {alias for candidate, alias in table_matches if candidate == table}
            if len(aliases) > 1:
                return sql
        top_level_projection = []
        projection_depth = 0
        projection_quote = None
        for char in projection:
            if projection_quote:
                top_level_projection.append(" ")
                if char == projection_quote:
                    projection_quote = None
            elif char in ("'", '"', "`"):
                projection_quote = char
                top_level_projection.append(" ")
            elif char == "(":
                projection_depth += 1
                top_level_projection.append(" ")
            elif char == ")":
                projection_depth = max(0, projection_depth - 1)
                top_level_projection.append(" ")
            else:
                top_level_projection.append(char if projection_depth == 0 else " ")
        if distinct or re.search(
            r"\b(GROUP\s+BY|UNION|INTERSECT|EXCEPT|HAVING)\b",
            "".join(top_level_remainder), re.IGNORECASE,
        ):
            return sql
        if re.search(
            r"\b(COUNT|SUM|AVG|MIN|MAX)\s*\(",
            "".join(top_level_projection), re.IGNORECASE,
        ):
            return sql
        selected = projection
        for table, alias in sensitive_projected:
            for key in _SENSITIVE_PRIMARY_KEYS[table]:
                hidden = "__whaxon_pk_" + table + "_" + key
                if hidden not in projection:
                    selected += ", " + alias + "." + key + " AS " + hidden
        return sql[:projection_start] + selected + " " + sql[from_start:]

    def _validate_sensitive_projection_shapes(self, sql):
        start = re.match(r"\s*SELECT\s+(?:DISTINCT\s+)?", sql, re.IGNORECASE)
        if not start:
            return
        projection_start = start.end()
        quote = None
        depth = 0
        from_start = None
        i = projection_start
        while i < len(sql):
            char = sql[i]
            if quote:
                if char == quote:
                    if i + 1 < len(sql) and sql[i + 1] == quote:
                        i += 2
                        continue
                    quote = None
            elif char in ("'", '"', "`"):
                quote = char
            elif char == "(":
                depth += 1
            elif char == ")":
                depth = max(0, depth - 1)
            elif depth == 0 and sql[i:i + 4].upper() == "FROM":
                before_ok = i == 0 or not (sql[i - 1].isalnum() or sql[i - 1] == "_")
                after_ok = i + 4 == len(sql) or not (sql[i + 4].isalnum() or sql[i + 4] == "_")
                if before_ok and after_ok:
                    from_start = i
                    break
            i += 1
        if from_start is None:
            return
        projection = sql[projection_start:from_start]
        parts = []
        quote = None
        depth = 0
        part_start = 0
        i = 0
        while i < len(projection):
            char = projection[i]
            if quote:
                if char == quote:
                    if i + 1 < len(projection) and projection[i + 1] == quote:
                        i += 2
                        continue
                    quote = None
            elif char in ("'", '"', "`"):
                quote = char
            elif char == "(":
                depth += 1
            elif char == ")":
                depth = max(0, depth - 1)
            elif char == "," and depth == 0:
                parts.append(projection[part_start:i].strip())
                part_start = i + 1
            i += 1
        parts.append(projection[part_start:].strip())

        # Only validate columns belonging to tables referenced by this query.
        # A sensitive field name can also be a normal alias or a column on an
        # unrelated table (for example, job_id).
        source_clause = sql[from_start:]
        source_tables = {
            table
            for table in _SENSITIVE_COLUMNS
            if re.search(
                rf"\b(?:FROM|JOIN)\s+(?:(?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?){re.escape(table)}(?=\s|$|,|\))",
                source_clause,
                re.IGNORECASE,
            )
        }

        from .sensitive_vault import SensitiveVaultError
        for expression in parts:
            # Generated decrypt calls carry the exact source PK and authenticate
            # the field before any surrounding SQL operation sees plaintext.
            if re.search(r"\bwhaxon_decrypt\s*\(", expression, re.IGNORECASE):
                continue
            searchable = re.sub(r"'(?:''|[^'])*'", "", expression)
            for table, columns in _SENSITIVE_COLUMNS.items():
                if table not in source_tables:
                    continue
                for column in columns:
                    if not re.search(r"(?<![A-Za-z0-9_])" + re.escape(column) + r"(?![A-Za-z0-9_])", searchable, re.IGNORECASE):
                        continue
                    direct = re.fullmatch(
                        r"\s*(?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?"
                        + re.escape(column)
                        + r"(?:\s+(?:AS\s+)?[A-Za-z_][A-Za-z0-9_]*)?\s*",
                        searchable,
                        re.IGNORECASE,
                    )
                    counted = re.fullmatch(
                        r"\s*COUNT\s*\(\s*(?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?"
                        + re.escape(column) + r"\s*\)(?:\s+AS\s+[A-Za-z_][A-Za-z0-9_]*)?\s*",
                        searchable,
                        re.IGNORECASE,
                    )
                    if direct or counted:
                        continue
                    raise SensitiveVaultError(
                        f"Sensitive SQL projection for {table}.{column} requires exact-source decryption"
                    )

    def _decrypt_sensitive_cell(self, value, *, selected_column, row_values, query=""):
        from .sensitive_vault import SensitiveVaultError
        try:
            envelope = json.loads(base64.b64decode(value[len(_ENCRYPTED_COLUMN_PREFIX):], validate=True))
            context = envelope["context"]
            table, column, identity = context["table"], context["column"], context["row_id"]
        except Exception as exc:
            raise SensitiveVaultError("Corrupt encrypted database column envelope") from exc
        if column != selected_column:
            alias_pattern = r"(?i)(?:\b[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?\b" + re.escape(column) + r"\b\s+(?:AS\s+)?" + re.escape(selected_column) + r"\b"
            if not re.search(alias_pattern, query):
                raise SensitiveVaultError("Encrypted database column was moved across columns")
        # Decryption must use a primary key projected specifically from the
        # source table by _include_identity_columns. A visible column named
        # "id" from an outer row or joined table is not proof of provenance.
        # This also makes derived-table/CTE/aggregate shapes fail closed unless
        # they were rewritten to whaxon_decrypt with the source key.
        bound_values = {}
        for key in _SENSITIVE_PRIMARY_KEYS.get(table, ()):
            hidden = f"__whaxon_pk_{table}_{key}"
            if hidden not in row_values or row_values[hidden] is None:
                raise SensitiveVaultError("Encrypted database column source identity is unavailable")
            bound_values[hidden] = row_values[hidden]
        actual = self._row_identity(table, bound_values)
        if actual != identity:
            raise SensitiveVaultError("Encrypted database column row binding mismatch")
        return self._sensitive_vault().open_column(value, table=table, column=column, row_id=identity)
    def _defer_autoincrement_sensitive_insert(self, sql, parameters, connection):
        parsed = _sql_parse_sensitive_insert(sql)
        if not parsed or not isinstance(parameters, (tuple, list)):
            return None
        table, declared_columns, expressions = parsed
        if table != "workflow_events":
            return None
        columns = declared_columns or [
            row[1] for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
        ]
        if "id" in columns or "detail_json" not in columns or len(columns) != len(expressions):
            return None
        detail_index = columns.index("detail_json")
        expression = expressions[detail_index].strip()
        if expression.upper() == "NULL":
            return None
        if expression != "?":
            raise ValueError("Sensitive workflow event detail must use a bound value")
        parameter_index = sum(_sql_count_placeholders(item) for item in expressions[:detail_index])
        if parameter_index >= len(parameters):
            raise ValueError("Sensitive workflow event bind count mismatch")
        return None if parameters[parameter_index] is None else parameter_index

    def _protect_sensitive_write(self, connection, sql, parameters):
        # Only canonical, unqualified INSERT/UPDATE forms are transformed. Any
        # ambiguous sensitive write is rejected rather than persisted in plaintext.
        scrubbed = re.sub(r"/\*.*?\*/|--[^\n]*", " ", sql, flags=re.DOTALL)
        scrubbed = re.sub(r"'(?:''|[^'])*'", " ", scrubbed)
        names = "|".join(re.escape(name) for name in sorted(_SENSITIVE_COLUMNS, key=len, reverse=True))
        target = re.search(
            r"\b(?:INSERT(?:\s+OR\s+\w+)?\s+INTO|REPLACE\s+INTO|UPDATE(?:\s+OR\s+\w+)?)"
            r"\s+(?:(?:\"[^\"]+\"|\x60[^\x60]+\x60|\[[^\]]+\]|[A-Za-z_][A-Za-z0-9_]*)\s*\.\s*)?"
            r"(?P<table>\"(?:" + names + r")\"|\x60(?:" + names + r")\x60|\[(?:" + names + r")\]|(?:" + names + r"))"
            r"(?=\s|\(|$)",
            scrubbed,
            re.IGNORECASE,
        )
        write = re.match(r"\s*(INSERT|REPLACE|UPDATE)\s+(?:OR\s+\w+\s+)?(?:INTO\s+)?([A-Za-z_][A-Za-z0-9_]*)", sql, re.I)
        if target:
            target_table = re.sub(r'["\x60\[\]]', "", target.group("table")).lower()
            if not write or write.group(2).lower() != target_table:
                raise ValueError(f"Unsupported sensitive write syntax for {target_table}; refusing plaintext write")
        if not write or write.group(2).lower() not in _SENSITIVE_COLUMNS:
            return parameters
        table = write.group(2).lower()
        if not isinstance(parameters, (tuple, list)):
            raise ValueError(f"Sensitive SQL writes to {table} require positional parameters")
        params = list(parameters)

        insert = _sql_parse_sensitive_insert(sql)
        if insert:
            actual_table, declared_columns, expressions = insert
            if actual_table != table:
                raise ValueError("Sensitive INSERT table parsing mismatch")
            columns = declared_columns or [
                row[1] for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
            ]
            if len(columns) != len(expressions):
                raise ValueError(f"Unsupported sensitive INSERT shape for {table}")
            if not any(column in _SENSITIVE_COLUMNS[table] for column in columns):
                return parameters
            row = {}
            offsets = []
            parameter_index = 0
            sensitive_nonnull = False
            for column, expression in zip(columns, expressions, strict=True):
                expression = expression.strip()
                count = _sql_count_placeholders(expression)
                offsets.append(parameter_index if expression == "?" else None)
                if expression == "?":
                    value = params[parameter_index]
                    if column in _SENSITIVE_COLUMNS[table]:
                        sensitive_nonnull = sensitive_nonnull or value is not None
                        row[column] = value
                    elif column in _SENSITIVE_PRIMARY_KEYS.get(table, ()):
                        row[column] = value
                    parameter_index += count
                elif expression.upper() == "NULL":
                    if column in _SENSITIVE_COLUMNS[table]:
                        row[column] = None
                else:
                    if column in _SENSITIVE_COLUMNS[table]:
                        raise ValueError(f"Sensitive INSERT expression for {table}.{column} must be bound or NULL")
                    if column in _SENSITIVE_PRIMARY_KEYS.get(table, ()):
                        raise ValueError(f"Sensitive INSERT identity expression for {table}.{column} is unsupported")
                    parameter_index += count
            if parameter_index != len(params):
                raise ValueError(f"Sensitive INSERT bind count mismatch for {table}")
            if not sensitive_nonnull:
                return tuple(params)
            self._ensure_sensitive_key_state(connection)
            self._row_identity(table, row)
            for index, column in enumerate(columns):
                bind_index = offsets[index]
                if column in _SENSITIVE_COLUMNS[table] and bind_index is not None:
                    value = params[bind_index]
                    if value is not None:
                        params[bind_index] = self._seal_sensitive_cell(table, column, row, value)
            return tuple(params)

        update = _sql_parse_sensitive_update(sql)
        if update:
            actual_table, set_clause, where = update
            if actual_table != table:
                raise ValueError("Sensitive UPDATE table parsing mismatch")
            assignments = _sql_split_top_level(set_clause)
            sensitive = []
            offset = 0
            any_nonnull_sensitive = False
            for assignment in assignments:
                parsed_assignment = re.fullmatch(
                    r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*",
                    assignment,
                    re.DOTALL,
                )
                if not parsed_assignment:
                    raise ValueError(f"Unsupported sensitive UPDATE assignment for {table}")
                column, expression = parsed_assignment.groups()
                expression = expression.strip()
                count = _sql_count_placeholders(expression)
                if column in _SENSITIVE_COLUMNS[table]:
                    if expression == "?":
                        if offset >= len(params):
                            raise ValueError(f"Sensitive UPDATE bind count mismatch for {table}.{column}")
                        sensitive.append((offset, column))
                        any_nonnull_sensitive = any_nonnull_sensitive or params[offset] is not None
                    elif expression.upper() == "NULL":
                        sensitive.append((None, column))
                    else:
                        raise ValueError(f"Unsupported sensitive UPDATE expression for {table}.{column}")
                offset += count
            where_count = _sql_count_placeholders(where)
            if offset + where_count != len(params):
                raise ValueError(f"Sensitive UPDATE bind count mismatch for {table}")
            if not sensitive:
                return parameters
            if not any_nonnull_sensitive:
                return tuple(params)
            keys = _SENSITIVE_PRIMARY_KEYS[table]
            rows = connection.execute(
                f"SELECT {', '.join(keys)} FROM {table} WHERE {where}",
                tuple(params[offset:]),
            ).fetchall()
            if not rows:
                return tuple(params)
            self._ensure_sensitive_key_state(connection)
            key_clause = " AND ".join(f"{key}=?" for key in keys)
            statement = f"UPDATE {table} SET {set_clause} WHERE ({where}) AND {key_clause}"
            statements = []
            for row in rows:
                identity = dict(zip(keys, row, strict=True))
                row_params = list(params)
                for bind_index, column in sensitive:
                    if bind_index is None:
                        continue
                    value = row_params[bind_index]
                    if value is not None:
                        row_params[bind_index] = self._seal_sensitive_cell(table, column, identity, value)
                statements.append((statement, tuple(row_params + [identity[key] for key in keys])))
            return _SensitiveBatch(statements)

        # Updates that do not touch protected columns need no row binding.
        # This also permits safe maintenance updates that intentionally affect
        # multiple rows and therefore have no WHERE clause.
        update_head = re.match(
            r"\s*UPDATE(?:\s+OR\s+\w+)?\s+" + re.escape(table) + r"\s+SET\b",
            sql, re.IGNORECASE,
        )
        if update_head:
            set_end = _sql_find_top_level_keyword(sql, "WHERE")
            set_clause = sql[update_head.end():set_end] if set_end is not None else sql[update_head.end():]
            assignment_columns = []
            for assignment in _sql_split_top_level(set_clause):
                parsed_assignment = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=", assignment)
                if not parsed_assignment:
                    break
                assignment_columns.append(parsed_assignment.group(1).lower())
            if assignment_columns and not any(
                column in _SENSITIVE_COLUMNS[table] for column in assignment_columns
            ):
                return parameters

        raise ValueError(f"Unsupported write shape for sensitive table {table}; refusing plaintext write")

    @property
    def assessments(self):
        """Return the organization-isolated assessment persistence service."""
        from .assessment_store import AssessmentStore
        return AssessmentStore(self)

    def _conn(self):
        c = sqlite3.connect(
            self.path, timeout=10.0, isolation_level=None, factory=_SensitiveConnection
        )
        c._store = self
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute("PRAGMA secure_delete=ON")
        c.row_factory = sqlite3.Row
        c.create_function("whaxon_decrypt", -1, self._sql_decrypt)
        return c

    @staticmethod
    def _provider_effect_event(c, job_id, effect_state, source, detail=None, *, at=None):
        """Append an immutable provider-effect transition for operators.

        This ledger is deliberately observational. It never authorizes a
        provider call and therefore cannot turn recovery into replay.
        """
        if not isinstance(job_id, str) or not job_id:
            raise ValueError("provider effect job identity is required")
        if not isinstance(effect_state, str) or not effect_state:
            raise ValueError("provider effect state is required")
        if not isinstance(source, str) or not source:
            raise ValueError("provider effect event source is required")
        c.execute(
            "INSERT INTO engine_v2_provider_effect_events "
            "(job_id,effect_state,source,detail_json,at) VALUES (?,?,?,?,?)",
            (job_id, effect_state, source, json.dumps(detail or {}, sort_keys=True),
             time.time() if at is None else at),
        )

    def list_provider_effect_reconciliation(
        self, *, plan_id=None, include_resolved=False, limit=128,
    ):
        """Return the complete provider-effect ledger for operator review.

        Unlike the startup classifier, this includes missing job rows, active
        effects and previously manual-reconciled effects. It is read-only and
        never invokes or retries a provider.
        """
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 1024:
            raise ValueError("limit must be between 1 and 1024")
        c = self._conn()
        try:
            query = (
                "SELECT e.job_id, e.capability_id, e.provider_id, e.provider_version, "
                "e.manifest_fingerprint, e.effect_state, e.effect_started_at, "
                "e.effect_finished_at, e.effect_error, e.recovery_state, "
                "e.last_reconciled_at, a.status AS attempt_status, t.plan_id, "
                "t.task_key, t.target, j.status AS job_status, j.exit_code, "
                "j.finished_at AS job_finished_at "
                "FROM engine_v2_execution_jobs e "
                "LEFT JOIN task_attempts a ON a.id=e.job_id "
                "LEFT JOIN workflow_tasks t ON t.id=a.task_id "
                "LEFT JOIN jobs j ON j.id=e.job_id "
                "WHERE 1=1 "
            )
            args = []
            if plan_id is not None:
                query += "AND t.plan_id=? "
                args.append(plan_id)
            if not include_resolved:
                query += "AND e.recovery_state <> 'reconciled' "
            query += "ORDER BY COALESCE(e.last_reconciled_at,e.marked_at), e.job_id LIMIT ?"
            args.append(limit)
            rows = c.execute(query, tuple(args)).fetchall()
            return [dict(row) for row in rows]
        finally:
            c.close()
    def mark_engine_v2_execution_job(self, job_id: str, manifest=None) -> None:
        """Persist V2 ownership and the resolved manifest before provider effects."""
        if not isinstance(job_id, str) or not job_id:
            raise ValueError("valid V2 job identity required")
        binding = None
        if manifest is not None:
            document = manifest.to_dict() if callable(getattr(manifest, "to_dict", None)) else manifest
            if not isinstance(document, dict):
                raise TypeError("provider manifest binding must be an object")
            required = ("capability_id", "provider_id", "provider_version")
            if any(not isinstance(document.get(key), str) or not document[key] for key in required):
                raise ValueError("provider manifest binding is incomplete")
            encoded = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            fingerprint = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
            declared = getattr(manifest, "fingerprint", fingerprint)
            if declared != fingerprint:
                raise ValueError("provider manifest fingerprint is inconsistent")
            binding = (
                document["capability_id"], document["provider_id"],
                document["provider_version"], fingerprint, encoded,
            )
        with self._lock:
            conn = self._conn()
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    "INSERT OR IGNORE INTO engine_v2_execution_jobs "
                    "(job_id, marked_at, effect_state, recovery_state) VALUES (?, ?, 'intent_recorded', 'pending')",
                    (job_id, time.time()),
                )
                if binding is not None:
                    cap, provider, version, fingerprint, encoded = binding
                    registered = conn.execute(
                        "SELECT fingerprint, manifest_json FROM capability_manifests "
                        "WHERE capability_id=? AND provider_id=? AND provider_version=?",
                        (cap, provider, version),
                    ).fetchone()
                    if (
                        registered is None
                        or registered["fingerprint"] != fingerprint
                        or registered["manifest_json"] != encoded
                    ):
                        raise ValueError("provider manifest is not the registered immutable binding")
                    existing = conn.execute(
                        "SELECT capability_id, provider_id, provider_version, manifest_fingerprint "
                        "FROM engine_v2_execution_jobs WHERE job_id=?", (job_id,),
                    ).fetchone()
                    current = tuple(existing[key] for key in (
                        "capability_id", "provider_id", "provider_version",
                        "manifest_fingerprint",
                    ))
                    expected = (cap, provider, version, fingerprint)
                    if current == (None, None, None, None):
                        conn.execute(
                            "UPDATE engine_v2_execution_jobs SET capability_id=?, provider_id=?, "
                            "provider_version=?, manifest_fingerprint=? WHERE job_id=? "
                            "AND capability_id IS NULL AND provider_id IS NULL "
                            "AND provider_version IS NULL AND manifest_fingerprint IS NULL",
                            (*expected, job_id),
                        )
                    elif current != expected:
                        raise ValueError("V2 provider manifest binding is immutable")
                self._provider_effect_event(
                    conn, job_id, "intent_recorded", "store.mark_engine_v2_execution_job",
                    {"capability_id": binding[0] if binding else None},
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def is_engine_v2_execution_job(self, job_id: str) -> bool:
        """Read durable origin even across multiple findings and restarts."""
        if not isinstance(job_id, str) or not job_id:
            return False
        conn = self._conn()
        try:
            return conn.execute(
                "SELECT 1 FROM engine_v2_execution_jobs WHERE job_id=?",
                (job_id,),
            ).fetchone() is not None
        finally:
            conn.close()

    def reconcile_provider_effects(self, *, plan_id=None, limit=128):
        """Reconcile durable provider effects after crashes or lost acknowledgements.

        This method never replays a provider. It classifies the persisted
        provider job, seals already-complete effects as reconciled, and marks
        missing/failed/in-flight effects for explicit operator reconciliation.
        The workflow recovery API remains the only path that can promote a
        verified observational result to a workflow outcome.
        """
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 1024:
            raise ValueError("limit must be between 1 and 1024")
        now = time.time()
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                query = (
                    "SELECT e.job_id, e.effect_state, j.status AS job_status, "
                    "j.error, t.plan_id, a.status AS attempt_status "
                    "FROM engine_v2_execution_jobs e "
                    "LEFT JOIN jobs j ON j.id=e.job_id "
                    "LEFT JOIN task_attempts a ON a.id=e.job_id "
                    "LEFT JOIN workflow_tasks t ON t.id=a.task_id "
                    """WHERE (
                    e.recovery_state='pending'
                    OR (
                        e.recovery_state='in_flight'
                        AND (j.status IS NULL OR j.status NOT IN ('running','pending','starting'))
                    )
                    OR (
                        e.recovery_state='recoverable'
                        AND e.last_reconciled_at IS NULL
                    )
                ) """
                )
                args = []
                if plan_id is not None:
                    query += "AND t.plan_id=? "
                    args.append(plan_id)
                query += "ORDER BY e.marked_at, e.job_id LIMIT ?"
                args.append(limit)
                rows = c.execute(query, tuple(args)).fetchall()
                result = []
                recovery_candidates = []
                for row in rows:
                    if row["job_status"] == "finished":
                        state, recovery = "completed", "recoverable"
                    elif row["job_status"] == "failed":
                        state, recovery = "outcome_unknown", "manual_reconciliation"
                    elif row["job_status"] in ("running", "pending", "starting"):
                        state, recovery = "in_flight", "in_flight"
                    else:
                        state, recovery = "outcome_unknown", "manual_reconciliation"
                    c.execute(
                        "UPDATE engine_v2_execution_jobs SET effect_state=?, "
                        "effect_error=COALESCE(?, effect_error), recovery_state=?, "
                        "last_reconciled_at=? WHERE job_id=?",
                        (state, row["error"], recovery, now, row["job_id"]),
                    )
                    self._provider_effect_event(
                        c, row["job_id"], state, "store.reconcile_provider_effects",
                        {"job_status": row["job_status"], "recovery_state": recovery},
                        at=now,
                    )
                    result.append({
                        "provider_execution_id": row["job_id"],
                        "plan_id": row["plan_id"],
                        "job_status": row["job_status"],
                        "attempt_status": row["attempt_status"],
                        "effect_state": state,
                        "recovery_state": recovery,
                    })
                    if (
                        recovery == "recoverable"
                        and row["attempt_status"] == "uncertain"
                        and row["plan_id"]
                    ):
                        recovery_candidates.append((row["plan_id"], row["job_id"]))
                c.execute("COMMIT")
                # Promote only providers covered by the existing strict
                # result-only recovery contract. Other effects remain visible
                # as recoverable/manual and cannot be replayed or guessed.
                for candidate_plan, candidate_attempt in recovery_candidates:
                    try:
                        recovered = self.recover_workflow_attempt_from_provider_job(
                            candidate_plan, candidate_attempt,
                        )
                    except Exception as exc:
                        # A failed strict recovery is itself a durable decision:
                        # quarantine the candidate for operator reconciliation so
                        # a restart cannot repeatedly attempt the same promotion.
                        c.execute("BEGIN IMMEDIATE")
                        try:
                            c.execute(
                                "UPDATE engine_v2_execution_jobs SET "
                                "recovery_state='manual_reconciliation', "
                                "last_reconciled_at=? WHERE job_id=?",
                                (time.time(), candidate_attempt),
                            )
                            self._provider_effect_event(
                                c, candidate_attempt, "outcome_unknown",
                                "store.reconcile_provider_effects",
                                {"reason": "automatic_recovery_failed"},
                            )
                            c.execute("COMMIT")
                        except Exception:
                            if c.in_transaction:
                                c.execute("ROLLBACK")
                            raise
                        recovered = {
                            "automatic_recovery": False,
                            "recovery_error": type(exc).__name__,
                        }
                    for item in result:
                        if item["provider_execution_id"] == candidate_attempt:
                            item["automatic_recovery"] = recovered.get(
                                "task_status",
                            ) in {"succeeded", "failed"}
                            item["recovery_result"] = recovered
                            if not recovered.get("automatic_recovery"):
                                item["recovery_state"] = "manual_reconciliation"
                return result
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def workflow_plan_for_execution_job(self, job_id: str) -> str | None:
        """Return the unique plan owning sealed evidence for an execution job.

        The Automator may only bridge to V2 after a persisted
        evidence-seal -> attempt -> task -> plan chain exists. Missing or
        ambiguous provenance returns ``None`` so the caller fails closed.
        """
        if not isinstance(job_id, str) or not job_id.strip():
            return None
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT DISTINCT p.id "
                "FROM workflow_evidence_seals s "
                "JOIN task_attempts a ON a.id=s.attempt_id "
                "JOIN workflow_tasks t ON t.id=a.task_id "
                "JOIN workflow_plans p ON p.id=t.plan_id "
                "WHERE s.job_id=? ORDER BY p.id LIMIT 2",
                (job_id,),
            ).fetchall()
            return rows[0][0] if len(rows) == 1 else None
        finally:
            conn.close()

    def create(self, job_id):
        with self._lock:
            c = self._conn()
            try: c.execute("INSERT OR IGNORE INTO jobs (id, started_at) VALUES (?, ?)", (job_id, time.time()))
            finally: c.close()
    def set_started(self, job_id, tool, target, lease_token=None):
        with self._lock:
            c = self._conn()
            try:
                now = time.time()
                if lease_token:
                    cur = c.execute(
                        "UPDATE jobs SET status='running', tool=?, target=?, started_at=?, heartbeat_at=? "
                        "WHERE id=? AND status='running' AND lease_token=?",
                        (tool, target, now, now, job_id, lease_token),
                    )
                else:
                    cur = c.execute(
                        "UPDATE jobs SET status='running', tool=?, target=?, started_at=? WHERE id=?",
                        (tool, target, now, job_id),
                    )
                if cur.rowcount == 1:
                    c.execute(
                        "UPDATE engine_v2_execution_jobs SET effect_state='running', "
                        "effect_started_at=COALESCE(effect_started_at, ?), "
                        "recovery_state='in_flight' WHERE job_id=?",
                        (now, job_id),
                    )
                    self._provider_effect_event(
                        c, job_id, "running", "store.set_started",
                        {"tool": tool, "target": target}, at=now,
                    )
                return cur.rowcount == 1
            finally:
                c.close()

    def create_pending(self, job_id, tool, target):
        """Queue a job durably; it remains pending until atomically leased."""
        with self._lock:
            c = self._conn()
            try:
                c.execute(
                    "INSERT OR IGNORE INTO jobs (id, tool, target, status) VALUES (?, ?, ?, 'pending')",
                    (job_id, tool, target),
                )
            finally:
                c.close()

    def list_pending(self):
        c = self._conn()
        try:
            rows = c.execute(
                "SELECT id, tool, target FROM jobs WHERE status='pending' ORDER BY started_at"
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            c.close()

    def claim_pending(self, *, exclude_ids=None, include_ids=None, worker_id=None):
        """Atomically lease one pending job and return its fencing token."""
        import secrets

        excluded = tuple(exclude_ids or ())
        included = None if include_ids is None else tuple(dict.fromkeys(include_ids))
        owner = str(worker_id or "worker")
        token = secrets.token_urlsafe(32)
        now = time.time()
        if included == ():
            return None
        with self._lock:
            c = self._conn()
            try:
                where = "status='pending'"
                params = []
                if included is not None:
                    placeholders = ",".join("?" for _ in included)
                    where += f" AND id IN ({placeholders})"
                    params.extend(included)
                if excluded:
                    placeholders = ",".join("?" for _ in excluded)
                    where += f" AND id NOT IN ({placeholders})"
                    params.extend(excluded)
                c.execute("BEGIN IMMEDIATE")
                try:
                    candidate = c.execute(
                        "SELECT id FROM jobs WHERE " + where
                        + " ORDER BY started_at, id LIMIT 1",
                        tuple(params),
                    ).fetchone()
                    if candidate is None:
                        c.execute("COMMIT")
                        return None
                    job_id = candidate["id"]
                    updated = c.execute(
                        "UPDATE jobs SET status='running', started_at=?, lease_owner=?, "
                        "lease_token=?, heartbeat_at=? WHERE id=? AND status='pending'",
                        (now, owner, token, now, job_id),
                    )
                    if updated.rowcount != 1:
                        c.execute("ROLLBACK")
                        return None
                    row = c.execute(
                        "SELECT id, tool, target, lease_owner, lease_token, heartbeat_at "
                        "FROM jobs WHERE id=?",
                        (job_id,),
                    ).fetchone()
                    c.execute("COMMIT")
                    return dict(row) if row else None
                except Exception:
                    if c.in_transaction:
                        c.execute("ROLLBACK")
                    raise
            finally:
                c.close()

    def heartbeat_job(self, job_id, lease_token):
        """Renew a worker lease; false means ownership has been lost."""
        with self._lock:
            c = self._conn()
            try:
                cur = c.execute(
                    "UPDATE jobs SET heartbeat_at=? WHERE id=? AND status='running' AND lease_token=?",
                    (time.time(), job_id, lease_token),
                )
                return cur.rowcount == 1
            finally:
                c.close()

    def owns_lease(self, job_id, lease_token):
        if not lease_token:
            return True
        c = self._conn()
        try:
            return c.execute(
                "SELECT 1 FROM jobs WHERE id=? AND status IN ('running', 'finished') AND lease_token=?",
                (job_id, lease_token),
            ).fetchone() is not None
        finally:
            c.close()

    def release_lease(self, job_id, lease_token):
        """Release a terminal job lease after its event callbacks have persisted."""
        if not lease_token:
            return False
        with self._lock:
            c = self._conn()
            try:
                cur = c.execute(
                    "UPDATE jobs SET lease_owner=NULL, lease_token=NULL, heartbeat_at=NULL "
                    "WHERE id=? AND status IN ('finished', 'failed') AND lease_token=?",
                    (job_id, lease_token),
                )
                return cur.rowcount == 1
            finally:
                c.close()

    def reconcile_stale(self, older_than_s=120.0):
        """Fail expired running jobs without replaying uncertain side effects."""
        cutoff = time.time() - older_than_s
        now = time.time()
        with self._lock:
            c = self._conn()
            try:
                cur = c.execute(
                    "UPDATE jobs SET status='failed', "
                    "error=?, "
                    "finished_at=?, lease_owner=NULL, lease_token=NULL, heartbeat_at=NULL "
                    "WHERE status='running' AND COALESCE(heartbeat_at, started_at) < ?",
                    ("worker lease expired; execution outcome requires reconciliation", now, cutoff),
                )
                return cur.rowcount
            finally:
                c.close()

    def append_line(self, job_id, stream, text):
        with self._lock:
            c = self._conn()
            try:
                row = c.execute("SELECT COALESCE(MAX(seq), -1) + 1 AS n FROM lines WHERE job_id=?", (job_id,)).fetchone()
                c.execute("INSERT INTO lines VALUES (?, ?, ?, ?)", (job_id, row["n"], stream, text))
            finally: c.close()
    def append_finding(self, job_id, f, seq):
        if hasattr(f, "to_dict"):
            f = f.to_dict()
        if f.get("source") == "har":
            f = dict(f)
            f["data"], f["raw_line"] = redact_har_finding(
                f.get("data", {}), f.get("raw_line", ""),
            )
        enrichment = {
            "remediation": f.get("remediation", ""),
            "impact": f.get("impact", ""),
            "cvss": f.get("cvss"),
            "cwe": f.get("cwe", ""),
            "references": f.get("references", []),
            "lookup_hint": f.get("lookup_hint", ""),
            # Keep the canonical request context alongside enrichment so it
            # survives the SQLite round trip without a destructive schema migration.
            "request_context": f.get("request_context") or {},
        }
        with self._lock:
            c = self._conn()
            try:
                c.execute(
                    "INSERT INTO findings (job_id, seq, kind, severity, source, data_json, raw_line, enrichment_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (job_id, seq, f.get("kind",""), f.get("severity","info"), f.get("source",""), json.dumps(f.get("data",{})), f.get("raw_line",""), json.dumps(enrichment))
                )
            finally: c.close()

    def update_legacy_verification_if_unowned(
        self, job_id, seq, status, by="engine", reason="",
    ) -> Literal["updated", "v2_owned", "not_found"]:
        """Atomically update a legacy finding only while V2 does not own its job."""
        if status not in ("verified", "refuted"):
            raise ValueError("legacy verification status must be verified or refuted")
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                if c.execute(
                    "SELECT 1 FROM engine_v2_execution_jobs WHERE job_id=?",
                    (job_id,),
                ).fetchone() is not None:
                    c.commit()
                    return "v2_owned"
                if c.execute(
                    "SELECT 1 FROM findings WHERE job_id=? AND seq=?",
                    (job_id, seq),
                ).fetchone() is None:
                    c.commit()
                    return "not_found"
                updated = c.execute(
                    "UPDATE findings SET verification_status=?, verified_by=?, "
                    "verification_reason=? WHERE job_id=? AND seq=?",
                    (status, by, reason, job_id, seq),
                )
                if updated.rowcount != 1:
                    c.commit()
                    return "not_found"
                c.commit()
                return "updated"
            except Exception:
                if c.in_transaction:
                    c.rollback()
                raise
            finally:
                c.close()

    def update_verification(self, job_id, seq, status, by="engine", reason=""):
        with self._lock:
            c = self._conn()
            try:
                c.execute(
                    "UPDATE findings SET verification_status=?, verified_by=?, verification_reason=? WHERE job_id=? AND seq=?",
                    (status, by, reason, job_id, seq),
                )
            finally: c.close()

    def set_proof(self, job_id, seq, proof):
        """Save a reproducible proof (e.g., curl command) into the finding's enrichment."""
        with self._lock:
            c = self._conn()
            try:
                row = c.execute(
                    "SELECT enrichment_json FROM findings WHERE job_id=? AND seq=?",
                    (job_id, seq)
                ).fetchone()
                if not row:
                    return
                enrichment = json.loads(row["enrichment_json"] or "{}")
                enrichment["proof"] = proof
                c.execute(
                    "UPDATE findings SET enrichment_json=? WHERE job_id=? AND seq=?",
                    (json.dumps(enrichment), job_id, seq)
                )
            finally:
                c.close()

    def record_coverage(self, job_id, tool_id, target, kind, detail, phase=""):
        with self._lock:
            c = self._conn()
            try:
                n = c.execute("SELECT COUNT(*) FROM coverage WHERE job_id=?", (job_id,)).fetchone()[0]
                c.execute(
                    "INSERT INTO coverage (job_id, seq, tool_id, target, kind, detail, phase, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (job_id, n, tool_id, target, kind, detail, phase, time.time()),
                )
            finally: c.close()

    def list_coverage(self, job_id):
        c = self._conn()
        try:
            rows = c.execute(
                "SELECT seq, tool_id, target, kind, detail, phase FROM coverage WHERE job_id=? ORDER BY seq",
                (job_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally: c.close()

    def set_finished(self, job_id, exit_code, duration_s, lease_token=None):
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                finished_at = time.time()
                if lease_token:
                    cur = c.execute(
                        "UPDATE jobs SET status='finished', exit_code=?, duration_s=?, finished_at=? "
                        "WHERE id=? AND status='running' AND lease_token=?",
                        (exit_code, duration_s, finished_at, job_id, lease_token),
                    )
                else:
                    cur = c.execute(
                        "UPDATE jobs SET status='finished', exit_code=?, duration_s=?, finished_at=? WHERE id=?",
                        (exit_code, duration_s, finished_at, job_id),
                    )
                if cur.rowcount != 1:
                    c.commit()
                    return False

                c.execute(
                    "UPDATE engine_v2_execution_jobs SET effect_state='completed', "
                    "effect_finished_at=?, effect_error=NULL, recovery_state='pending' "
                    "WHERE job_id=?",
                    (finished_at, job_id),
                )
                self._provider_effect_event(
                    c, job_id, "completed", "store.set_finished",
                    {"exit_code": exit_code}, at=finished_at,
                )

                # Provider output sealing is a separate post-parse step.
                # ToolRunner emits JobFinished before its findings events.
                c.commit()
                return True
            except Exception:
                c.rollback()
                raise
            finally:
                c.close()

    def seal_engine_v2_provider_result(self, job_id: str) -> bool:
        """Seal the complete parsed provider result after its output is persisted."""
        if not isinstance(job_id, str) or not job_id:
            raise ValueError("valid V2 job identity required")
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                if c.execute(
                    "SELECT 1 FROM task_attempts WHERE id=?", (job_id,),
                ).fetchone() is None:
                    # Direct provider calls have no workflow attempt to recover.
                    # Ownership still fences legacy follow-up, but no workflow
                    # completion snapshot is needed.
                    c.commit()
                    return True
                binding = c.execute(
                    "SELECT j.status, t.target, t.capability_id, t.task_key, t.impact, "
                    "t.permissions_json, p.digest AS plan_digest, p.plan_json, "
                    "v.capability_id AS bound_capability_id, v.provider_id, "
                    "v.provider_version, v.manifest_fingerprint, m.fingerprint, "
                    "m.manifest_json FROM jobs j "
                    "JOIN engine_v2_execution_jobs v ON v.job_id=j.id "
                    "JOIN task_attempts a ON a.id=j.id "
                    "JOIN workflow_tasks t ON t.id=a.task_id "
                    "JOIN workflow_plans p ON p.id=t.plan_id "
                    "LEFT JOIN capability_manifests m ON "
                    "m.capability_id=v.capability_id AND m.provider_id=v.provider_id "
                    "AND m.provider_version=v.provider_version WHERE j.id=?",
                    (job_id,),
                ).fetchone()
                if (
                    binding is None or binding["status"] != "finished"
                    or binding["bound_capability_id"] != binding["capability_id"]
                    or binding["fingerprint"] is None
                    or binding["fingerprint"] != binding["manifest_fingerprint"]
                ):
                    c.commit()
                    return False
                try:
                    manifest = json.loads(binding["manifest_json"])
                    plan_document = json.loads(binding["plan_json"])
                    if (
                        not isinstance(manifest, dict)
                        or not isinstance(manifest.get("permissions"), list)
                        or any(not isinstance(item, str) for item in manifest["permissions"])
                    ):
                        manifest = None
                    manifest_fingerprint = hashlib.sha256(
                        json.dumps(
                            manifest, sort_keys=True, separators=(",", ":"),
                            ensure_ascii=False,
                        ).encode("utf-8"),
                    ).hexdigest()
                    provider_bindings = plan_document.get("metadata", {}).get(
                        "provider_bindings", {},
                    )
                    planned_binding = provider_bindings.get(binding["task_key"])
                    planned_binding_matches = (
                        not provider_bindings or (
                            isinstance(planned_binding, dict)
                            and planned_binding.get("provider_id") == binding["provider_id"]
                            and planned_binding.get("provider_version")
                            == binding["provider_version"]
                            and planned_binding.get("manifest_fingerprint")
                            == binding["manifest_fingerprint"]
                        )
                    )
                    task_permissions = json.loads(binding["permissions_json"])
                except (TypeError, ValueError, AttributeError):
                    manifest = None
                    manifest_fingerprint = None
                    planned_binding_matches = False
                    task_permissions = None
                if (
                    manifest is None or not planned_binding_matches
                    or manifest_fingerprint != binding["manifest_fingerprint"]
                    or manifest.get("impact") != binding["impact"]
                    or not isinstance(task_permissions, list)
                    or any(not isinstance(item, str) for item in task_permissions)
                    or sorted(manifest["permissions"]) != sorted(task_permissions)
                ):
                    c.commit()
                    return False
                digest = _workflow_evidence_digest(
                    c, attempt_id=job_id, job_id=job_id,
                    target=binding["target"],
                    capability_id=binding["capability_id"],
                    plan_digest=binding["plan_digest"],
                )
                if digest is None:
                    c.commit()
                    return False
                existing = c.execute(
                    "SELECT job_id, digest, version FROM engine_v2_provider_result_seals "
                    "WHERE attempt_id=?", (job_id,),
                ).fetchone()
                if existing is not None:
                    if (
                        existing["job_id"] != job_id
                        or existing["version"] != 1
                        or not hmac.compare_digest(existing["digest"], digest)
                    ):
                        raise ValueError("provider output changed after its completion seal")
                    c.commit()
                    return True
                c.execute(
                    "INSERT INTO engine_v2_provider_result_seals "
                    "(attempt_id, job_id, digest, version, sealed_at) "
                    "VALUES (?, ?, ?, 1, ?)",
                    (job_id, job_id, digest, time.time()),
                )
                c.execute(
                    "UPDATE engine_v2_execution_jobs SET effect_state='completed_verified', "
                    "effect_finished_at=COALESCE(effect_finished_at, ?), "
                    "recovery_state='reconciled', last_reconciled_at=? WHERE job_id=?",
                    (time.time(), time.time(), job_id),
                )
                c.commit()
                return True
            except Exception:
                if c.in_transaction:
                    c.rollback()
                raise
            finally:
                c.close()

    def set_failed(self, job_id, error, lease_token=None):
        with self._lock:
            c = self._conn()
            try:
                if lease_token:
                    cur = c.execute(
                        "UPDATE jobs SET status='failed', error=?, finished_at=?, "
                        "lease_owner=NULL, lease_token=NULL, heartbeat_at=NULL "
                        "WHERE id=? AND status='running' AND lease_token=?",
                        (error, time.time(), job_id, lease_token),
                    )
                else:
                    cur = c.execute(
                        "UPDATE jobs SET status='failed', error=?, finished_at=? WHERE id=?",
                        (error, time.time(), job_id),
                    )
                if cur.rowcount == 1:
                    c.execute(
                        "UPDATE engine_v2_execution_jobs SET effect_state='outcome_unknown', "
                        "effect_finished_at=?, effect_error=?, recovery_state='manual_reconciliation' "
                        "WHERE job_id=?",
                        (time.time(), str(error or ""), job_id),
                    )
                    self._provider_effect_event(
                        c, job_id, "outcome_unknown", "store.set_failed",
                        {"error": str(error or "")},
                    )
                return cur.rowcount == 1
            finally:
                c.close()
    def add_evidence(self, job_id, kind, name, path=None, note=None, sha256=None, size_bytes=None):
        if not isinstance(job_id, str) or not job_id.strip():
            raise ValueError("evidence job id is required")
        if not isinstance(kind, str) or not kind.strip():
            raise ValueError("evidence kind is required")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("evidence name is required")
        if path is not None and not isinstance(path, str):
            raise TypeError("evidence path must be a string when supplied")
        if note is not None and not isinstance(note, str):
            raise TypeError("evidence note must be a string when supplied")
        if sha256 is not None and (not isinstance(sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", sha256)):
            raise ValueError("evidence sha256 must be 64 lowercase hexadecimal characters")
        if size_bytes is not None and (not isinstance(size_bytes, int) or isinstance(size_bytes, bool) or size_bytes < 0):
            raise ValueError("evidence size_bytes must be a non-negative integer")
        with self._lock:
            c = self._conn()
            try:
                if c.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone() is None:
                    raise KeyError(f"unknown evidence job: {job_id}")
                row = c.execute(
                    "SELECT COALESCE(MAX(seq), -1) + 1 AS n FROM evidence WHERE job_id=?",
                    (job_id,)
                ).fetchone()
                seq = row["n"]
                c.execute(
                    "INSERT INTO evidence (job_id, seq, kind, name, path, note, sha256, size_bytes, added_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (job_id, seq, kind, name, path, note, sha256, size_bytes, time.time()),
                )
                return seq
            finally:
                c.close()

    def list_evidence(self, job_id):
        c = self._conn()
        try:
            rows = c.execute(
                "SELECT seq, kind, name, path, note, sha256, size_bytes, added_at FROM evidence "
                "WHERE job_id=? ORDER BY seq", (job_id,)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            c.close()

    def remove_evidence(self, job_id, seq):
        with self._lock:
            c = self._conn()
            try:
                # A seal covers the complete evidence set. Removing one row would
                # silently invalidate that provenance, so require the caller to
                # create a new terminal record instead of mutating sealed history.
                if c.execute(
                    "SELECT 1 FROM workflow_evidence_seals WHERE job_id=? "
                    "UNION ALL SELECT 1 FROM workflow_partial_evidence_seals WHERE job_id=? LIMIT 1",
                    (job_id, job_id),
                ).fetchone() is not None:
                    raise ValueError("sealed job evidence cannot be removed")
                cur = c.execute("DELETE FROM evidence WHERE job_id=? AND seq=?", (job_id, seq))
                return cur.rowcount > 0
            finally:
                c.close()

    # ---- msf sessions ----

    @staticmethod
    def session_durable_identity(session_id, host, session_type, info=None, transport=None):
        """Return a stable session identity independent of a transient adapter ID."""
        details = info if isinstance(info, dict) else {}
        transport = str(transport or details.get("transport") or "session").strip().lower()
        host_key = str(host or "").strip().lower().rstrip(".")
        stable_external = (
            details.get("session_uuid") or details.get("uuid")
            or details.get("session_guid") or details.get("connection_id")
        )
        # Metasploit numeric IDs are process/session-local. Prefer an adapter
        # UUID, otherwise bind the identity to the transport/peer/type. The
        # fallback remains stable across reconnects and deliberately does not
        # claim that two simultaneous indistinguishable sessions are distinct.
        # A provider-supplied UUID is strong. Without one, include the adapter
        # session key instead of collapsing two concurrent sessions with the
        # same peer/type into one durable row. The fallback is explicitly
        # weak: it is stable for reconnects through the same adapter key, but
        # cannot claim cross-adapter continuity without an external UUID.
        identity_source = stable_external or (
            f"adapter:{session_id}|{transport}|{host_key}|{session_type}"
        )
        digest = hashlib.sha256(str(identity_source).encode("utf-8")).hexdigest()
        return f"whaxon-session:{transport}:{digest}"

    @staticmethod
    def session_identity_confidence(info=None):
        details = info if isinstance(info, dict) else {}
        return "strong" if any(
            details.get(key) for key in ("session_uuid", "uuid", "session_guid", "connection_id")
        ) else "weak"

    def _record_session_event(self, c, session_id, durable_identity, from_state,
                              to_state, reason, detail=None, now=None):
        c.execute(
            "INSERT INTO session_events "
            "(session_id, durable_identity, from_state, to_state, reason, detail_json, at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (str(session_id), durable_identity, from_state, to_state, reason,
             json.dumps(detail or {}, sort_keys=True, separators=(",", ":")),
             time.time() if now is None else now),
        )

    def upsert_session(self, session_id, host, session_type, info=None, *, transport=None):
        import json as _json
        with self._lock:
            c = self._conn()
            try:
                now = time.time()
                details = info if isinstance(info, dict) else {}
                durable_identity = self.session_durable_identity(
                    session_id, host, session_type, details, transport,
                )
                identity_confidence = self.session_identity_confidence(details)
                existing = c.execute(
                    "SELECT id, status, durable_identity, generation FROM sessions WHERE id=?",
                    (session_id,),
                ).fetchone()
                if existing:
                    previous = existing["status"]
                    c.execute(
                        "UPDATE sessions SET host=?, type=?, info_json=?, last_seen=?, "
                        "status='open', durable_identity=?, transport=?, "
                        "identity_confidence=?, "
                        "generation=generation+CASE WHEN status='closed' THEN 1 ELSE 0 END, "
                        "reconnect_count=reconnect_count+CASE WHEN status='closed' THEN 1 ELSE 0 END, "
                        "last_error=NULL, closed_at=NULL WHERE id=?",
                        (host, session_type, _json.dumps(details), now,
                         durable_identity, transport or details.get("transport"),
                         identity_confidence, session_id),
                    )
                    if previous != "open":
                        self._record_session_event(
                            c, session_id, durable_identity, previous, "open",
                            "session_reconnected", {"generation_incremented": True}, now,
                        )
                else:
                    c.execute(
                        "INSERT INTO sessions "
                        "(id, host, type, info_json, opened_at, last_seen, status, "
                        "durable_identity, transport, identity_confidence) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (session_id, host, session_type, _json.dumps(details), now, now,
                         "open", durable_identity, transport or details.get("transport"),
                         identity_confidence),
                    )
                    self._record_session_event(
                        c, session_id, durable_identity, None, "open",
                        "session_opened", {"generation": 1}, now,
                    )
            finally:
                c.close()

    def touch_session(self, session_id, info=None):
        """Refresh session telemetry without changing its original identity."""
        with self._lock:
            c = self._conn()
            try:
                cur = c.execute(
                    "UPDATE sessions SET info_json=?, last_seen=?, last_error=NULL "
                    "WHERE id=? AND status='open'",
                    (json.dumps(info or {}), time.time(), str(session_id)),
                )
                return cur.rowcount == 1
            finally:
                c.close()

    def close_session(self, session_id):
        with self._lock:
            c = self._conn()
            try:
                now = time.time()
                row = c.execute(
                    "SELECT durable_identity, status FROM sessions WHERE id=?", (session_id,)
                ).fetchone()
                if row is not None:
                    c.execute(
                        "UPDATE sessions SET status='closed', last_seen=?, closed_at=? WHERE id=?",
                        (now, now, session_id),
                    )
                    if row["status"] != "closed":
                        self._record_session_event(
                            c, session_id, row["durable_identity"], row["status"],
                            "closed", "session_closed", {}, now,
                        )
            finally:
                c.close()

    def transition_session(self, session_id, state, *, reason, error=None, detail=None):
        """Persist a reconnect/cancellation/recovery state transition."""
        allowed = {"open", "reconnecting", "cancel_requested", "closed", "failed"}
        if state not in allowed:
            raise ValueError(f"unsupported session state: {state}")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("session transition reason is required")
        now = time.time()
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                row = c.execute(
                    "SELECT durable_identity, status FROM sessions WHERE id=?", (session_id,)
                ).fetchone()
                if row is None:
                    raise ValueError("unknown session")
                c.execute(
                    "UPDATE sessions SET status=?, last_error=?, last_seen=?, "
                    "closed_at=CASE WHEN ?='closed' THEN ? ELSE closed_at END WHERE id=?",
                    (state, error, now, state, now, session_id),
                )
                self._record_session_event(
                    c, session_id, row["durable_identity"], row["status"], state,
                    reason, detail, now,
                )
                c.execute("COMMIT")
                return self.get_session(session_id)
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def reconnect_session(self, session_id, *, info=None, reason="session_reconnected"):
        """Reopen an existing durable session without changing its identity."""
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                row = c.execute(
                    "SELECT durable_identity, status FROM sessions WHERE id=?", (session_id,)
                ).fetchone()
                if row is None:
                    raise ValueError("unknown session")
                now = time.time()
                c.execute(
                    "UPDATE sessions SET status='open', info_json=?, last_seen=?, "
                    "reconnect_count=reconnect_count+1, generation=generation+1, "
                    "last_error=NULL, closed_at=NULL WHERE id=?",
                    (json.dumps(info or {}, sort_keys=True), now, session_id),
                )
                self._record_session_event(
                    c, session_id, row["durable_identity"], row["status"], "open",
                    reason, {"reconnect": True}, now,
                )
                c.execute("COMMIT")
                return self.get_session(session_id)
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def request_session_cancellation(self, session_id, *, reason="operator_requested"):
        return self.transition_session(
            session_id, "cancel_requested", reason=reason,
        )

    def list_session_events(self, durable_identity, *, limit=100):
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        c = self._conn()
        try:
            rows = c.execute(
                "SELECT id, session_id, durable_identity, from_state, to_state, reason, "
                "detail_json, at FROM session_events WHERE durable_identity=? "
                "ORDER BY id LIMIT ?", (durable_identity, limit),
            ).fetchall()
            return [{**dict(row), "detail": json.loads(row["detail_json"] or "{}")} for row in rows]
        finally:
            c.close()

    def get_session(self, session_id):
        """Return one persisted session, including its authorization context."""
        import json as _json
        c = self._conn()
        try:
            row = c.execute(
                "SELECT id, host, type, info_json, opened_at, last_seen, status, "
                "durable_identity, transport, generation, reconnect_count, identity_confidence, last_error, closed_at "
                "FROM sessions WHERE id=?",
                (str(session_id),),
            ).fetchone()
            if row is None:
                return None
            try:
                info = _json.loads(row["info_json"] or "{}")
            except (TypeError, ValueError):
                info = {}
            return {
                "id": row["id"], "host": row["host"], "type": row["type"],
                "info": info, "opened_at": row["opened_at"],
                "last_seen": row["last_seen"], "status": row["status"],
                "durable_identity": row["durable_identity"],
                "transport": row["transport"], "generation": row["generation"],
                "reconnect_count": row["reconnect_count"],
                "identity_confidence": row["identity_confidence"],
                "last_error": row["last_error"], "closed_at": row["closed_at"],
            }
        finally:
            c.close()

    def list_sessions(self, include_closed=False):
        import json as _json
        c = self._conn()
        try:
            if include_closed:
                rows = c.execute(
                    "SELECT id, host, type, info_json, opened_at, last_seen, status, "
                    "durable_identity, transport, generation, reconnect_count, identity_confidence, last_error, closed_at "
                    "FROM sessions ORDER BY opened_at DESC"
                ).fetchall()
            else:
                rows = c.execute(
                    "SELECT id, host, type, info_json, opened_at, last_seen, status, "
                    "durable_identity, transport, generation, reconnect_count, identity_confidence, last_error, closed_at "
                    "FROM sessions WHERE status='open' ORDER BY opened_at DESC"
                ).fetchall()
            out = []
            for r in rows:
                try:
                    info = _json.loads(r["info_json"] or "{}")
                except Exception:
                    info = {}
                out.append({
                    "id": r["id"], "host": r["host"], "type": r["type"],
                    "info": info, "opened_at": r["opened_at"],
                    "last_seen": r["last_seen"], "status": r["status"],
                    "durable_identity": r["durable_identity"],
                    "transport": r["transport"], "generation": r["generation"],
                    "reconnect_count": r["reconnect_count"],
                    "identity_confidence": r["identity_confidence"],
                    "last_error": r["last_error"], "closed_at": r["closed_at"],
                })
            return out
        finally:
            c.close()

    def get(self, job_id):
        c = self._conn()
        try:
            j = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not j: return None
            lines = c.execute("SELECT stream, text FROM lines WHERE job_id=? ORDER BY seq", (job_id,)).fetchall()
            return {
                "id": j["id"],
                "tool": j["tool"],
                "target": j["target"],
                "status": j["status"],
                "exit_code": j["exit_code"],
                "error": j["error"],
                "duration_s": j["duration_s"],
                "started_at": j["started_at"],
                "finished_at": j["finished_at"],
                "lease_owner": j["lease_owner"],
                "heartbeat_at": j["heartbeat_at"],
                "lines": [{"stream": ln["stream"], "text": ln["text"]} for ln in lines],
            }
        finally: c.close()
    def get_findings(self, job_id):
        c = self._conn()
        try:
            if not c.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone(): return None
            rows = c.execute(
                "SELECT seq, kind, severity, source, data_json, raw_line, enrichment_json, verification_status, verified_by, verification_reason "
                "FROM findings WHERE job_id=? ORDER BY seq", (job_id,)
            ).fetchall()
            out = []
            for r in rows:
                enrichment = {}
                try:
                    enrichment = json.loads(r["enrichment_json"] or "{}")
                except (json.JSONDecodeError, TypeError):
                    pass
                data = json.loads(r["data_json"])
                raw_line = r["raw_line"]
                if r["source"] == "har":
                    data, raw_line = redact_har_finding(data, raw_line)
                out.append({
                    "seq": r["seq"],
                    "verification_status": r["verification_status"],
                    "verified_by": r["verified_by"],
                    "verification_reason": r["verification_reason"],
                    "kind": r["kind"],
                    "severity": r["severity"],
                    "source": r["source"],
                    "data": data,
                    "raw_line": raw_line,
                    "remediation": enrichment.get("remediation", ""),
                    "impact": enrichment.get("impact", ""),
                    "cvss": enrichment.get("cvss"),
                    "cwe": enrichment.get("cwe", ""),
                    "references": enrichment.get("references", []),
                    "lookup_hint": enrichment.get("lookup_hint", ""),
                    "proof": enrichment.get("proof", ""),
                    "request_context": enrichment.get("request_context") or {},
                })
            return out
        finally: c.close()
    def active_jobs(self):
        """Return currently running jobs for live operational controls."""
        c = self._conn()
        try:
            rows = c.execute(
                "SELECT id, tool, target, status, started_at, "
                "EXISTS(SELECT 1 FROM engine_v2_execution_jobs v2 "
                "WHERE v2.job_id=jobs.id) AS engine_v2_owned FROM jobs "
                "WHERE status='running' ORDER BY started_at DESC"
            ).fetchall()
            return [
                {**dict(row), "engine_v2_owned": bool(row["engine_v2_owned"])}
                for row in rows
            ]
        finally:
            c.close()

    def history_page(self, limit=50, offset=0, *, include_findings=True):
        """Return one snapshot-consistent bounded history/findings page."""
        if type(limit) is not int or limit < 1:
            raise ValueError("history limit must be a positive integer")
        if type(offset) is not int or offset < 0:
            raise ValueError("history offset must be a nonnegative integer")
        c = self._conn()
        try:
            c.execute("BEGIN")
            total = c.execute(
                "SELECT COUNT(*) FROM jobs WHERE status IN ('finished','failed','cancelled','timed_out')",
            ).fetchone()[0]
            total_findings = (
                c.execute(
                    "SELECT COUNT(*) FROM findings f JOIN jobs j ON j.id=f.job_id "
                    "WHERE j.status IN ('finished','failed','cancelled','timed_out')",
                ).fetchone()[0]
                if include_findings else None
            )
            rows = c.execute(
                "SELECT id, tool, target, status, exit_code, error, duration_s, started_at, finished_at, lease_owner "
                "FROM jobs WHERE status IN ('finished','failed','cancelled','timed_out') "
                "ORDER BY started_at DESC, id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
            out = []
            for r in rows:
                line_count = c.execute(
                    "SELECT COUNT(*) AS n FROM lines WHERE job_id=?", (r["id"],)
                ).fetchone()["n"]
                findings_count = c.execute(
                    "SELECT COUNT(*) AS n FROM findings WHERE job_id=?", (r["id"],)
                ).fetchone()["n"]
                job = {
                    "id": r["id"],
                    "tool": r["tool"],
                    "target": r["target"],
                    "status": r["status"],
                    "exit_code": r["exit_code"],
                    "error": r["error"],
                    "duration_s": r["duration_s"],
                    "started_at": r["started_at"],
                    "finished_at": r["finished_at"],
                    "lease_owner": r["lease_owner"],
                    "line_count": line_count,
                    "findings_count": findings_count,
                }
                finding_rows = c.execute(
                    "SELECT seq, kind, severity, source, data_json, raw_line, "
                    "enrichment_json, verification_status, verified_by, verification_reason "
                    "FROM findings WHERE job_id=? ORDER BY seq", (r["id"],),
                ).fetchall() if include_findings else []
                findings = []
                for finding in finding_rows:
                    enrichment = {}
                    try:
                        enrichment = json.loads(finding["enrichment_json"] or "{}")
                    except (json.JSONDecodeError, TypeError):
                        pass
                    finding_data = json.loads(finding["data_json"])
                    finding_raw_line = finding["raw_line"]
                    if finding["source"] == "har":
                        finding_data, finding_raw_line = redact_har_finding(
                            finding_data, finding_raw_line,
                        )
                    findings.append({
                        "seq": finding["seq"],
                        "verification_status": finding["verification_status"],
                        "verified_by": finding["verified_by"],
                        "verification_reason": finding["verification_reason"],
                        "kind": finding["kind"],
                        "severity": finding["severity"],
                        "source": finding["source"],
                        "data": finding_data,
                        "raw_line": finding_raw_line,
                        "remediation": enrichment.get("remediation", ""),
                        "impact": enrichment.get("impact", ""),
                        "cvss": enrichment.get("cvss"),
                        "cwe": enrichment.get("cwe", ""),
                        "references": enrichment.get("references", []),
                        "lookup_hint": enrichment.get("lookup_hint", ""),
                        "proof": enrichment.get("proof", ""),
                        "request_context": enrichment.get("request_context") or {},
                    })
                out.append({"job": job, "findings": findings})
            c.commit()
            returned_findings = sum(
                len(item["findings"]) if include_findings else item["job"]["findings_count"]
                for item in out
            )
            return out, total, total_findings, returned_findings
        finally: c.close()

    def history(self, limit=50, offset=0):
        return [
            entry["job"]
            for entry in self.history_page(
                limit, offset, include_findings=False,
            )[0]
        ]

    def findings_by_target(self, limit: int = 50) -> list[dict]:
        """Group findings by target, deduped by (kind, signature)."""
        with self._lock:
            c = self._conn()
            try:
                # Get all jobs with their targets
                job_rows = c.execute(
                    "SELECT id, tool, target, status, exit_code, started_at "
                    "FROM jobs WHERE target != '' "
                    "ORDER BY started_at DESC LIMIT ?",
                    (limit * 5,),
                ).fetchall()

                targets: dict = {}
                seen: dict = {}  # (target, kind, sig) -> index in targets[target]["findings"]

                from .scope import _normalize_target
                for j in job_rows:
                    # Group by host, not raw target: 172.17.0.3 and
                    # 172.17.0.3:80 are the same target to a pentester.
                    target = _normalize_target(j["target"])[0] or j["target"]
                    if target not in targets:
                        targets[target] = {
                            "target": target,
                            "job_count": 0,
                            "finding_count": 0,
                            "findings": [],
                            "jobs": [],
                        }
                    t = targets[target]
                    t["jobs"].append({
                        "id": j["id"],
                        "tool": j["tool"],
                        "status": j["status"],
                        "exit_code": j["exit_code"],
                        "started_at": j["started_at"],
                    })
                    t["job_count"] += 1

                    # Pull findings for this job
                    f_rows = c.execute(
                        "SELECT kind, severity, source, data_json, raw_line, enrichment_json, "
                        "verification_status, verified_by, verification_reason "
                        "FROM findings WHERE job_id=? ORDER BY seq",
                        (j["id"],),
                    ).fetchall()
                    for f in f_rows:
                        import json as _json
                        try:
                            data = _json.loads(f["data_json"] or "{}")
                        except Exception:
                            data = {}
                        try:
                            enrich = _json.loads(f["enrichment_json"] or "{}")
                        except Exception:
                            enrich = {}

                        raw_line = f["raw_line"]
                        if f["source"] == "har":
                            data, raw_line = redact_har_finding(data, raw_line)
                        sig = _signature_for(f["kind"], data)
                        # Preserve source provenance for path discoveries:
                        # two tools may report the same path with conflicting
                        # status/size values. _signature_for includes the observed
                        # status and size, while source prevents same-shaped but
                        # independently produced observations from collapsing.
                        key = (
                            target, f["kind"], sig,
                            f["source"] if f["kind"] == "found_path" else "",
                        )
                        if key in seen:
                            idx = seen[key]
                            t["findings"][idx]["count"] += 1
                            t["finding_count"] += 1
                            continue

                        t["findings"].append({
                            "kind": f["kind"],
                            "severity": f["severity"],
                            "source": f["source"],
                            "signature": sig,
                            "count": 1,
                            "data": data,
                            "raw_line": raw_line,
                            "remediation": enrich.get("remediation", ""),
                            "impact": enrich.get("impact", ""),
                            "cvss": enrich.get("cvss"),
                            "cwe": enrich.get("cwe", ""),
                            "verification_status": f["verification_status"] or "candidate",
                            "verified_by": f["verified_by"] or "engine",
                            "verification_reason": f["verification_reason"] or "",
                        })
                        seen[key] = len(t["findings"]) - 1
                        t["finding_count"] += 1

                # Sort by most recent job
                result = sorted(
                    [t for t in targets.values() if t["finding_count"] > 0],
                    key=lambda x: x["jobs"][0]["started_at"] if x["jobs"] else 0,
                    reverse=True,
                )
                return result[:limit]
            finally:
                c.close()

    def save_capability_manifest(self, manifest):
        import hashlib
        encoded = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        key = (manifest["capability_id"], manifest["provider_id"], manifest["provider_version"])
        fingerprint = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        with self._lock:
            c = self._conn()
            try:
                row = c.execute(
                    "SELECT fingerprint, manifest_json FROM capability_manifests "
                    "WHERE capability_id=? AND provider_id=? AND provider_version=?",
                    key,
                ).fetchone()
                if row is not None:
                    try:
                        existing_manifest = json.loads(row["manifest_json"])
                    except (TypeError, ValueError, json.JSONDecodeError):
                        existing_manifest = None
                    if existing_manifest != manifest:
                        raise ValueError("provider manifest version is immutable")
                    if (
                        row["fingerprint"] != fingerprint
                        or row["manifest_json"] != encoded
                    ):
                        # Normalize rows created before provider fingerprints used
                        # the same UTF-8 canonical form as CapabilityManifest.
                        c.execute(
                            "UPDATE capability_manifests SET fingerprint=?, manifest_json=? "
                            "WHERE capability_id=? AND provider_id=? AND provider_version=?",
                            (fingerprint, encoded, *key),
                        )
                    return False
                try:
                    c.execute(
                        "INSERT INTO capability_manifests (capability_id, provider_id, provider_version, fingerprint, manifest_json, registered_at) VALUES (?, ?, ?, ?, ?, ?)",
                        (*key, fingerprint, encoded, time.time()),
                    )
                    return True
                except sqlite3.IntegrityError:
                    row = c.execute(
                        "SELECT fingerprint, manifest_json FROM capability_manifests "
                        "WHERE capability_id=? AND provider_id=? AND provider_version=?",
                        key,
                    ).fetchone()
                    if row is not None:
                        try:
                            existing_manifest = json.loads(row["manifest_json"])
                        except (TypeError, ValueError, json.JSONDecodeError):
                            existing_manifest = None
                        if existing_manifest != manifest:
                            raise ValueError("provider manifest version is immutable") from None
                        return False
                    raise
            finally:
                c.close()

    def list_capability_manifests(self, capability_id=None):
        c = self._conn()
        try:
            if capability_id is None:
                rows = c.execute(
                    "SELECT manifest_json FROM capability_manifests ORDER BY capability_id, provider_id, provider_version"
                ).fetchall()
            else:
                rows = c.execute(
                    "SELECT manifest_json FROM capability_manifests WHERE capability_id=? ORDER BY provider_id, provider_version",
                    (capability_id,),
                ).fetchall()
            return [json.loads(row["manifest_json"]) for row in rows]
        finally:
            c.close()

    # --- Engine v2 mission and workflow persistence ----------------------

    def create_mission(self, mission_id, objective, metadata=None):
        """Persist a mission objective; repeated identical creation is idempotent."""
        if not mission_id or not str(mission_id).strip() or not objective or not str(objective).strip():
            raise ValueError("mission id and objective are required")
        now = time.time()
        encoded = json.dumps(metadata or {}, sort_keys=True)
        with self._lock:
            c = self._conn()
            try:
                c.execute(
                    "INSERT OR IGNORE INTO missions "
                    "(id, objective, metadata_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                    (mission_id, objective, encoded, now, now),
                )
                row = c.execute("SELECT objective, metadata_json FROM missions WHERE id=?", (mission_id,)).fetchone()
                if row["objective"] != objective or row["metadata_json"] != encoded:
                    raise ValueError("mission id already exists with different content")
                return self.get_mission(mission_id)
            finally:
                c.close()

    def get_mission(self, mission_id):
        c = self._conn()
        try:
            row = c.execute("SELECT * FROM missions WHERE id=?", (mission_id,)).fetchone()
            if row is None:
                return None
            value = dict(row)
            value["metadata"] = json.loads(value.pop("metadata_json") or "{}")
            return value
        finally:
            c.close()

    def update_mission_metadata(self, mission_id, updates=None, *, remove_keys=()):
        """Atomically merge/remove keys in a mission's metadata JSON object."""
        if not isinstance(mission_id, str) or not mission_id.strip():
            raise ValueError("mission_id is required")
        if updates is not None and not isinstance(updates, dict):
            raise TypeError("mission metadata updates must be a mapping")
        now = time.time()
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                row = c.execute(
                    "SELECT metadata_json FROM missions WHERE id=?",
                    (mission_id,),
                ).fetchone()
                if row is None:
                    raise ValueError(f"unknown mission: {mission_id}")
                metadata = json.loads(row["metadata_json"] or "{}")
                if not isinstance(metadata, dict):
                    metadata = {}
                for key in remove_keys or ():
                    metadata.pop(key, None)
                if updates:
                    metadata.update(updates)
                encoded = json.dumps(metadata, sort_keys=True)
                c.execute(
                    "UPDATE missions SET metadata_json=?, updated_at=? WHERE id=?",
                    (encoded, now, mission_id),
                )
                c.commit()
            except Exception:
                c.rollback()
                raise
            finally:
                c.close()
        return self.get_mission(mission_id)

    def save_workflow_plan(self, plan_id, plan):
        """Persist an immutable validated plan with plan-local task identifiers."""
        import uuid

        from .workflow import WorkflowPlan
        if isinstance(plan, dict):
            plan = WorkflowPlan.from_dict(plan)
        if not isinstance(plan, WorkflowPlan):
            raise TypeError("plan must be a WorkflowPlan or its dictionary representation")
        if not plan_id or not str(plan_id).strip():
            raise ValueError("plan_id is required")
        encoded = json.dumps(plan.to_dict(), sort_keys=True, separators=(",", ":"))
        task_refs = {
            task.id: uuid.uuid5(uuid.NAMESPACE_URL, f"whaxon:{plan_id}:{task.id}").hex
            for task in plan.tasks
        }
        now = time.time()
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                if c.execute("SELECT 1 FROM missions WHERE id=?", (plan.mission_id,)).fetchone() is None:
                    raise ValueError(f"unknown mission: {plan.mission_id}")
                existing = c.execute(
                    "SELECT digest FROM workflow_plans WHERE id=?", (plan_id,)
                ).fetchone()
                if existing:
                    if existing["digest"] != plan.digest:
                        raise ValueError("workflow plan ids are immutable; create a new plan id")
                    c.execute("COMMIT")
                    return False
                c.execute(
                    "INSERT INTO workflow_plans "
                    "(id, mission_id, schema_version, digest, plan_json, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (plan_id, plan.mission_id, plan.schema_version, plan.digest, encoded, now),
                )
                for task in plan.tasks:
                    c.execute(
                        "INSERT INTO workflow_tasks "
                        "(id, task_key, plan_id, capability_id, target, inputs_json, depends_on_json, "
                        "permissions_json, impact, timeout_s, idempotency_key, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            task_refs[task.id], task.id, plan_id, task.capability_id, task.target,
                            json.dumps(task.inputs, sort_keys=True),
                            json.dumps([task_refs[dep] for dep in task.depends_on]),
                            json.dumps(task.permissions), task.impact, task.timeout_s,
                            task.idempotency_key, now, now,
                        ),
                    )
                c.execute("COMMIT")
                return True
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def grant_workflow_approval(
        self, plan_id, task_key, approval_id, actor, *, expires_at,
        policy_version="policy.v1", rationale="",
    ):
        """Persist attributable consent and rationale bound to the immutable task and plan.

        Recording consent does not grant execution permission. Scope and provider
        policy are independently checked at each dispatch boundary.
        """
        import math
        from dataclasses import asdict

        from .workflow import ApprovalBinding, WorkflowPlan

        for name, item in (
            ("approval_id", approval_id), ("actor", actor),
            ("policy_version", policy_version), ("task_key", task_key),
        ):
            if not isinstance(item, str) or not item.strip():
                raise ValueError(f"{name} must be a nonempty string")
        if not isinstance(rationale, str) or len(rationale) > 2000 or any(ord(char) < 32 for char in rationale):
            raise ValueError("approval rationale must be text up to 2000 characters")
        if (
            isinstance(expires_at, bool) or not isinstance(expires_at, (int, float))
            or not math.isfinite(expires_at) or expires_at <= time.time()
        ):
            raise ValueError("approval expiry must be finite and in the future")
        now = time.time()
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN EXCLUSIVE")
                epoch_row = c.execute(
                    "SELECT auth_epoch, revocation_in_flight FROM workflow_auth_epochs WHERE plan_id=?",
                    (plan_id,),
                ).fetchone()
                if epoch_row is not None and epoch_row["revocation_in_flight"] != 0:
                    raise ValueError("approval revocation in flight")
                if epoch_row is None:
                    c.execute(
                        "INSERT INTO workflow_auth_epochs (plan_id, auth_epoch, revocation_in_flight, updated_at) "
                        "VALUES (?, 1, 0, ?)",
                        (plan_id, now),
                    )
                row = c.execute(
                    "SELECT p.plan_json, p.digest, p.status FROM workflow_plans p "
                    "WHERE p.id=?", (plan_id,),
                ).fetchone()
                if row is None:
                    raise ValueError(f"unknown workflow plan: {plan_id}")
                if row["status"] == "cancel_requested":
                    raise ValueError("workflow cancellation requested")
                plan = WorkflowPlan.from_dict(json.loads(row["plan_json"]))
                matching = [task for task in plan.tasks if task.id == task_key]
                if not matching:
                    raise ValueError(f"unknown workflow task: {task_key}")
                task = matching[0]
                binding = ApprovalBinding(
                    plan_digest=row["digest"], task_id=task_key,
                    target=task.target, input_digest=ApprovalBinding.digest_inputs(task.inputs),
                    policy_version=policy_version, expires_at=float(expires_at),
                    permissions=task.permissions, impact=task.impact,
                )
                binding_payload = asdict(binding)
                binding_payload["rationale"] = rationale.strip()
                encoded = json.dumps(binding_payload, sort_keys=True)
                existing = c.execute(
                    "SELECT plan_id, task_key, actor, policy_version, binding_json, revoked_at "
                    "FROM workflow_approvals WHERE approval_id=?", (approval_id,),
                ).fetchone()
                if existing:
                    if (
                        existing["plan_id"] != plan_id
                        or existing["task_key"] != task_key
                        or existing["actor"] != actor
                        or existing["policy_version"] != policy_version
                        or existing["binding_json"] != encoded
                        or existing["revoked_at"] is not None
                    ):
                        raise ValueError("approval id is immutable or has been revoked")
                    c.execute("COMMIT")
                    return False
                c.execute(
                    "INSERT INTO workflow_approvals "
                    "(approval_id, plan_id, task_key, actor, policy_version, binding_json, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (approval_id, plan_id, task_key, actor, policy_version, encoded, now),
                )
                c.execute(
                    "INSERT INTO workflow_events "
                    "(plan_id, task_ref, event_type, detail_json, at) "
                    "VALUES (?, (SELECT id FROM workflow_tasks WHERE plan_id=? AND task_key=?), "
                    "'approval_granted', ?, ?)",
                    (plan_id, plan_id, task_key,
                     json.dumps({"approval_id": approval_id, "actor": actor, "rationale": rationale.strip()}), now),
                )
                c.execute("COMMIT")
                return True
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def get_workflow_auth_epoch(self, plan_id: str) -> dict:
        """Return the current auth epoch metadata for a workflow plan."""
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN EXCLUSIVE")
                row = c.execute(
                    "SELECT auth_epoch, revocation_in_flight, updated_at "
                    "FROM workflow_auth_epochs WHERE plan_id=?",
                    (plan_id,),
                ).fetchone()
                if row is None:
                    now = time.time()
                    c.execute(
                        "INSERT INTO workflow_auth_epochs (plan_id, auth_epoch, revocation_in_flight, updated_at) "
                        "VALUES (?, 1, 0, ?)",
                        (plan_id, now),
                    )
                    c.execute("COMMIT")
                    return {"auth_epoch": 1, "revocation_in_flight": 0, "updated_at": now}
                c.execute("COMMIT")
                return {
                    "auth_epoch": row["auth_epoch"],
                    "revocation_in_flight": row["revocation_in_flight"],
                    "updated_at": row["updated_at"],
                }
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def verify_workflow_auth_epoch(self, plan_id: str, expected_epoch: int | None = None) -> bool:
        """Verify under exclusive transaction that no revocation is in flight and epoch matches.

        Fails closed (returns False) if plan is unknown, cancelled, revocation is in flight,
        or epoch mismatched.
        """
        if not isinstance(plan_id, str) or not plan_id:
            return False
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN EXCLUSIVE")
                plan = c.execute("SELECT status FROM workflow_plans WHERE id=?", (plan_id,)).fetchone()
                if plan is None or plan["status"] == "cancel_requested":
                    c.execute("COMMIT")
                    return False

                row = c.execute(
                    "SELECT auth_epoch, revocation_in_flight FROM workflow_auth_epochs WHERE plan_id=?",
                    (plan_id,),
                ).fetchone()
                if row is None:
                    current_epoch = 1
                    revocation_in_flight = 0
                else:
                    current_epoch = row["auth_epoch"]
                    revocation_in_flight = row["revocation_in_flight"]

                if revocation_in_flight != 0:
                    c.execute("COMMIT")
                    return False
                if expected_epoch is not None and expected_epoch != current_epoch:
                    c.execute("COMMIT")
                    return False
                c.execute("COMMIT")
                return True
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                return False
            finally:
                c.close()

    def revoke_workflow_approval(self, plan_id, approval_id, *, actor):
        """Durably revoke a consent record; revocation is non-reversible."""
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("revoking actor is required")
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN EXCLUSIVE")
                now = time.time()
                if c.execute(
                    "SELECT 1 FROM workflow_plans WHERE id=?", (plan_id,)
                ).fetchone() is None:
                    raise ValueError(f"unknown workflow plan: {plan_id}")
                c.execute(
                    "INSERT INTO workflow_auth_epochs (plan_id, auth_epoch, revocation_in_flight, updated_at) "
                    "VALUES (?, 1, 1, ?) ON CONFLICT(plan_id) DO UPDATE SET "
                    "revocation_in_flight=1, updated_at=excluded.updated_at",
                    (plan_id, now),
                )
                approval = c.execute(
                    "SELECT task_key FROM workflow_approvals WHERE plan_id=? AND approval_id=?",
                    (plan_id, approval_id),
                ).fetchone()
                if approval is None:
                    c.execute(
                        "UPDATE workflow_auth_epochs SET revocation_in_flight=0, updated_at=? "
                        "WHERE plan_id=?",
                        (now, plan_id),
                    )
                    c.execute("COMMIT")
                    raise ValueError(f"unknown workflow approval: {approval_id}")
                active_task = c.execute(
                    "SELECT task.id FROM workflow_tasks AS task "
                    "JOIN workflow_events AS dispatched "
                    "ON dispatched.plan_id=task.plan_id "
                    "AND dispatched.task_ref=task.id "
                    "AND dispatched.attempt_id=task.active_attempt_id "
                    "AND dispatched.event_type='dispatch_started' "
                    "WHERE task.plan_id=? AND task.task_key=? "
                    "AND task.status='running' LIMIT 1",
                    (plan_id, approval["task_key"]),
                ).fetchone()
                changed = c.execute(
                    "UPDATE workflow_approvals SET revoked_at=? "
                    "WHERE plan_id=? AND approval_id=? AND revoked_at IS NULL",
                    (now, plan_id, approval_id),
                )
                if changed.rowcount:
                    c.execute(
                        "INSERT INTO workflow_events "
                        "(plan_id, task_ref, event_type, detail_json, at) "
                        "VALUES (?, (SELECT id FROM workflow_tasks "
                        "WHERE plan_id=? AND task_key=?), 'approval_revoked', ?, ?)",
                        (plan_id, plan_id, approval["task_key"],
                         json.dumps({"approval_id": approval_id, "actor": actor}), now),
                    )
                    if active_task is not None:
                        # Approval revocation during a running effect stops the
                        # whole plan atomically. All scheduler workers observe
                        # the durable barrier; queued siblings cannot start.
                        c.execute(
                            "UPDATE workflow_plans SET status='cancel_requested' "
                            "WHERE id=? AND status!='cancel_requested'",
                            (plan_id,),
                        )
                        c.execute(
                            "INSERT INTO workflow_events "
                            "(plan_id, event_type, detail_json, at) "
                            "VALUES (?, 'cancellation_requested', ?, ?)",
                            (plan_id, json.dumps({
                                "reason": "approval_revoked",
                                "approval_id": approval_id,
                                "task_id": active_task["id"],
                            }), now),
                        )
                        pending = c.execute(
                            "SELECT id FROM workflow_tasks WHERE plan_id=? "
                            "AND status IN ('pending','failed')",
                            (plan_id,),
                        ).fetchall()
                        c.execute(
                            "UPDATE workflow_tasks SET status='cancelled', "
                            "error=?, updated_at=? WHERE plan_id=? "
                            "AND status IN ('pending','failed')",
                            ("approval revoked while workflow was executing", now, plan_id),
                        )
                        for task in pending:
                            c.execute(
                                "INSERT INTO workflow_events "
                                "(plan_id, task_ref, event_type, at) "
                                "VALUES (?, ?, 'task_cancelled', ?)",
                                (plan_id, task["id"], now),
                            )
                    c.execute(
                        "UPDATE workflow_auth_epochs SET auth_epoch=auth_epoch+1, "
                        "revocation_in_flight=0, updated_at=? WHERE plan_id=?",
                        (now, plan_id),
                    )
                else:
                    c.execute(
                        "UPDATE workflow_auth_epochs SET revocation_in_flight=0, updated_at=? "
                        "WHERE plan_id=?",
                        (now, plan_id),
                    )
                c.execute("COMMIT")
                return changed.rowcount > 0
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def list_workflow_approvals(self, plan_id):
        """List consent metadata without exposing bound task inputs."""
        c = self._conn()
        try:
            if c.execute("SELECT 1 FROM workflow_plans WHERE id=?", (plan_id,)).fetchone() is None:
                raise ValueError(f"unknown workflow plan: {plan_id}")
            rows = c.execute(
                "SELECT approval_id, task_key, actor, policy_version, "
                "created_at, revoked_at, binding_json FROM workflow_approvals "
                "WHERE plan_id=? ORDER BY created_at, approval_id", (plan_id,),
            ).fetchall()
            return [{
                "approval_id": row["approval_id"], "task_key": row["task_key"],
                "actor": row["actor"], "policy_version": row["policy_version"],
                "created_at": row["created_at"], "revoked_at": row["revoked_at"],
                "expires_at": json.loads(row["binding_json"])["expires_at"],
                "rationale": json.loads(row["binding_json"]).get("rationale", ""),
            } for row in rows]
        finally:
            c.close()

    def list_workflow_approval_candidates(self, *, limit=100):
        """Return bounded pending tasks requiring operator consent.

        Candidates include moderate+ impact tasks and lower-impact tasks whose
        permission or exactly bound provider manifest declares a network effect.
        Pending tasks are scanned in stable keyset batches up to a fixed budget.
        Older candidates beyond that budget may wait until earlier rows change.
        """
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("approval queue limit must be between 1 and 1000")
        from .capabilities import requires_network_approval

        page_size = _APPROVAL_CANDIDATE_PAGE_SIZE
        scan_budget = _APPROVAL_CANDIDATE_SCAN_BUDGET
        c = self._conn()

        def manifest_has_network_effect(manifest_row) -> bool:
            if manifest_row is None:
                return True
            try:
                manifest = json.loads(manifest_row["manifest_json"])
            except (TypeError, ValueError):
                return True
            if not isinstance(manifest, dict):
                return True
            side_effects = manifest.get("side_effects")
            if not isinstance(side_effects, list):
                return True
            return requires_network_approval((), side_effects)

        def has_network_effect(row) -> bool:
            if row["impact"] in ("moderate", "high", "critical"):
                return True
            try:
                permissions = json.loads(row["permissions_json"])
            except (TypeError, ValueError):
                return True
            if not isinstance(permissions, list) or any(
                not isinstance(item, str) for item in permissions
            ):
                return True
            if requires_network_approval(permissions, ()):
                return True

            try:
                plan = json.loads(row["plan_json"])
            except (TypeError, ValueError):
                return True
            if not isinstance(plan, dict):
                return True
            metadata = plan.get("metadata")
            if not isinstance(metadata, dict):
                return True

            if "provider_bindings" not in metadata:
                bindings = None
            else:
                bindings = metadata["provider_bindings"]
                if not isinstance(bindings, dict):
                    return True

            if bindings is None or row["task_key"] not in bindings:
                # A historical/unpinned task may still run through the one
                # trusted provider. Inspect every persisted provider manifest
                # for this capability rather than silently treating it as local.
                manifest_rows = c.execute(
                    "SELECT manifest_json FROM capability_manifests "
                    "WHERE capability_id=?",
                    (row["capability_id"],),
                ).fetchall()
                if not manifest_rows:
                    return True
                return any(manifest_has_network_effect(item) for item in manifest_rows)

            binding = bindings[row["task_key"]]
            if not isinstance(binding, dict):
                return True
            provider_id = binding.get("provider_id")
            fingerprint = binding.get("manifest_fingerprint")
            if (
                not isinstance(provider_id, str) or not provider_id
                or not isinstance(fingerprint, str) or not fingerprint
            ):
                return True
            manifest_row = c.execute(
                "SELECT manifest_json FROM capability_manifests "
                "WHERE capability_id=? AND provider_id=? AND fingerprint=?",
                (row["capability_id"], provider_id, fingerprint),
            ).fetchone()
            return manifest_has_network_effect(manifest_row)

        try:
            candidates = []
            cursor = None
            scanned = 0
            while len(candidates) < limit and scanned < scan_budget:
                cursor_clause = ""
                parameters = []
                if cursor is not None:
                    created_at, plan_id, task_key = cursor
                    cursor_clause = (
                        "AND (t.created_at < ? OR "
                        "(t.created_at = ? AND (t.plan_id > ? OR "
                        "(t.plan_id = ? AND t.task_key > ?)))) "
                    )
                    parameters.extend((
                        created_at, created_at, plan_id, plan_id, task_key,
                    ))
                page_limit = min(page_size, scan_budget - scanned)
                parameters.append(page_limit)
                rows = c.execute(
                    "SELECT t.plan_id, t.task_key, t.capability_id, t.target, t.impact, "
                    "t.permissions_json, t.status AS task_status, p.status AS plan_status, "
                    "p.digest, p.plan_json, m.id AS mission_id, m.objective, t.created_at "
                    "FROM workflow_tasks t "
                    "JOIN workflow_plans p ON p.id=t.plan_id "
                    "JOIN missions m ON m.id=p.mission_id "
                    "WHERE t.status IN ('pending','blocked') "
                    "AND p.status!='cancel_requested' "
                    f"{cursor_clause}"
                    "ORDER BY t.created_at DESC, t.plan_id, t.task_key LIMIT ?",
                    tuple(parameters),
                ).fetchall()
                if not rows:
                    break
                scanned += len(rows)
                for row in rows:
                    cursor = (row["created_at"], row["plan_id"], row["task_key"])
                    if not has_network_effect(row):
                        continue
                    candidate = dict(row)
                    candidate.pop("permissions_json", None)
                    candidate.pop("plan_json", None)
                    candidate.pop("created_at", None)
                    candidates.append(candidate)
                    if len(candidates) >= limit:
                        break
                if len(rows) < page_limit:
                    break
            return candidates
        finally:
            c.close()

    def has_valid_workflow_approval(
        self, plan_id, task_key, *, policy_version="policy.v1", _connection=None,
    ):
        """Validate unrevoked, unexpired consent against current canonical plan."""
        from .workflow import ApprovalBinding, WorkflowPlan

        c = _connection if _connection is not None else self._conn()
        own_conn = _connection is None
        try:
            if own_conn:
                c.execute("BEGIN IMMEDIATE")
            epoch_row = c.execute(
                "SELECT revocation_in_flight FROM workflow_auth_epochs WHERE plan_id=?",
                (plan_id,),
            ).fetchone()
            if epoch_row is not None and epoch_row["revocation_in_flight"] != 0:
                if own_conn and c.in_transaction:
                    c.execute("COMMIT")
                return False
            row = c.execute(
                "SELECT digest, plan_json, status FROM workflow_plans WHERE id=?", (plan_id,),
            ).fetchone()
            if row is None or row["status"] == "cancel_requested":
                if own_conn and c.in_transaction:
                    c.execute("COMMIT")
                return False
            try:
                plan = WorkflowPlan.from_dict(json.loads(row["plan_json"]))
            except (json.JSONDecodeError, TypeError, ValueError, KeyError, OverflowError):
                if own_conn and c.in_transaction:
                    c.execute("COMMIT")
                return False
            task = next((task for task in plan.tasks if task.id == task_key), None)
            if task is None:
                if own_conn and c.in_transaction:
                    c.execute("COMMIT")
                return False
            approvals = c.execute(
                "SELECT approval_id, plan_id, task_key, actor, policy_version, "
                "binding_json, created_at, revoked_at FROM workflow_approvals "
                "WHERE plan_id=? AND task_key=? AND policy_version=? AND revoked_at IS NULL",
                (plan_id, task_key, policy_version),
            ).fetchall()
            for approval in approvals:
                try:
                    value = json.loads(approval["binding_json"])
                    if not isinstance(value, dict):
                        continue
                    permissions = value.get("permissions", [])
                    if (
                        not isinstance(permissions, list)
                        or any(not isinstance(item, str) for item in permissions)
                    ):
                        continue
                    value["permissions"] = tuple(permissions)
                    value.pop("rationale", None)
                    binding = ApprovalBinding(**value)
                    if binding.is_valid(
                        plan_digest=row["digest"], task=task,
                        policy_version=policy_version, now=time.time(),
                    ):
                        if own_conn and c.in_transaction:
                            c.execute("COMMIT")
                        return True
                except (json.JSONDecodeError, TypeError, ValueError, KeyError, OverflowError):
                    # Corrupt or stale persisted consent is never authorization.
                    continue
            if own_conn and c.in_transaction:
                c.execute("COMMIT")
            return False
        except Exception:
            if own_conn and c.in_transaction:
                c.execute("ROLLBACK")
            return False
        finally:
            if own_conn:
                c.close()

    def set_mission_rate_limit(self, mission_id, *, min_spacing_s):
        """Enforce durable spacing across every plan sharing a mission."""
        import math

        if (
            isinstance(min_spacing_s, bool)
            or not isinstance(min_spacing_s, (int, float))
            or not math.isfinite(min_spacing_s)
            or min_spacing_s <= 0
        ):
            raise ValueError("mission min_spacing_s must be finite and positive")
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                if c.execute("SELECT 1 FROM missions WHERE id=?", (mission_id,)).fetchone() is None:
                    raise ValueError(f"unknown mission: {mission_id}")
                old = c.execute(
                    "SELECT min_spacing_s FROM mission_rate_limits WHERE mission_id=?",
                    (mission_id,),
                ).fetchone()
                if old is not None and min_spacing_s < old["min_spacing_s"]:
                    raise ValueError("mission rate limit cannot be relaxed")
                if old is None or min_spacing_s != old["min_spacing_s"]:
                    c.execute(
                        "INSERT INTO mission_rate_limits (mission_id, min_spacing_s) "
                        "VALUES (?, ?) ON CONFLICT(mission_id) DO UPDATE SET "
                        "min_spacing_s=excluded.min_spacing_s",
                        (mission_id, min_spacing_s),
                    )
                    self._audit_mission_execution_change(
                        c, mission_id, "mission_rate_limit_set",
                        {"min_spacing_s": min_spacing_s},
                    )
                c.execute("COMMIT")
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def get_mission_rate_limit(self, mission_id):
        """Expose the effective durable mission rate policy to all interfaces."""
        c = self._conn()
        try:
            if c.execute("SELECT 1 FROM missions WHERE id=?", (mission_id,)).fetchone() is None:
                raise ValueError(f"unknown mission: {mission_id}")
            row = c.execute(
                "SELECT min_spacing_s, last_claimed_at FROM mission_rate_limits "
                "WHERE mission_id=?", (mission_id,),
            ).fetchone()
            return {
                "mission_id": mission_id,
                "min_spacing_s": row["min_spacing_s"] if row else None,
                "last_claimed_at": row["last_claimed_at"] if row else None,
                "enforced": row is not None,
            }
        finally:
            c.close()

    def set_workflow_rate_limit(self, plan_id, *, min_spacing_s):
        """Persist the minimum spacing between claims, without loosening bounds."""
        import math

        if (
            isinstance(min_spacing_s, bool) or not isinstance(min_spacing_s, (int, float))
            or not math.isfinite(min_spacing_s) or min_spacing_s <= 0
        ):
            raise ValueError("min_spacing_s must be finite and positive")
        now = time.time()
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                if c.execute("SELECT 1 FROM workflow_plans WHERE id=?", (plan_id,)).fetchone() is None:
                    raise ValueError(f"unknown workflow plan: {plan_id}")
                old = c.execute(
                    "SELECT min_spacing_s FROM workflow_rate_limits WHERE plan_id=?", (plan_id,),
                ).fetchone()
                if old is not None and min_spacing_s < old["min_spacing_s"]:
                    raise ValueError("workflow rate limit cannot be relaxed")
                if old is None or old["min_spacing_s"] != min_spacing_s:
                    c.execute(
                        "INSERT INTO workflow_rate_limits (plan_id, min_spacing_s) VALUES (?, ?) "
                        "ON CONFLICT(plan_id) DO UPDATE SET min_spacing_s=excluded.min_spacing_s",
                        (plan_id, min_spacing_s),
                    )
                    c.execute(
                        "INSERT INTO workflow_events "
                        "(plan_id, event_type, detail_json, at) VALUES (?, 'rate_limit_set', ?, ?)",
                        (plan_id, json.dumps({"min_spacing_s": min_spacing_s}), now),
                    )
                c.execute("COMMIT")
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def set_workflow_deadline(self, plan_id, *, deadline_at):
        """Set a persistent absolute cutoff for new dispatch claims; only tighten."""
        import math

        if (
            isinstance(deadline_at, bool)
            or not isinstance(deadline_at, (int, float))
            or not math.isfinite(deadline_at) or deadline_at <= 0
        ):
            raise ValueError("deadline_at must be a finite positive unix timestamp")
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                if c.execute("SELECT 1 FROM workflow_plans WHERE id=?", (plan_id,)).fetchone() is None:
                    raise ValueError(f"unknown workflow plan: {plan_id}")
                old = c.execute(
                    "SELECT deadline_at FROM workflow_deadlines WHERE plan_id=?", (plan_id,),
                ).fetchone()
                if old is not None and deadline_at > old["deadline_at"]:
                    raise ValueError("workflow deadline cannot be extended")
                if old is None or deadline_at != old["deadline_at"]:
                    c.execute(
                        "INSERT INTO workflow_deadlines (plan_id, deadline_at) VALUES (?, ?) "
                        "ON CONFLICT(plan_id) DO UPDATE SET deadline_at=excluded.deadline_at",
                        (plan_id, deadline_at),
                    )
                    c.execute(
                        "INSERT INTO workflow_events "
                        "(plan_id, event_type, detail_json, at) VALUES (?, 'deadline_set', ?, ?)",
                        (plan_id, json.dumps({"deadline_at": deadline_at}), time.time()),
                    )
                c.execute("COMMIT")
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def get_workflow_deadline(self, plan_id, *, _connection=None):
        owns_connection = _connection is None
        c = _connection if _connection is not None else self._conn()
        try:
            if c.execute("SELECT 1 FROM workflow_plans WHERE id=?", (plan_id,)).fetchone() is None:
                raise ValueError(f"unknown workflow plan: {plan_id}")
            row = c.execute(
                "SELECT deadline_at FROM workflow_deadlines WHERE plan_id=?", (plan_id,),
            ).fetchone()
            return row["deadline_at"] if row else None
        finally:
            if owns_connection:
                c.close()

    def set_workflow_limits(self, plan_id, *, max_total_attempts, max_concurrency):
        """Set conservative backend-enforced limits; never relax active limits."""
        if (
            isinstance(max_total_attempts, bool) or not isinstance(max_total_attempts, int)
            or isinstance(max_concurrency, bool) or not isinstance(max_concurrency, int)
            or max_total_attempts < 1 or max_concurrency < 1
        ):
            raise ValueError("workflow limits must be positive integers")
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                if c.execute("SELECT 1 FROM workflow_plans WHERE id=?", (plan_id,)).fetchone() is None:
                    raise ValueError(f"unknown workflow plan: {plan_id}")
                old = c.execute(
                    "SELECT max_total_attempts, max_concurrency FROM workflow_limits "
                    "WHERE plan_id=?", (plan_id,),
                ).fetchone()
                if old is not None and (
                    max_total_attempts > old["max_total_attempts"]
                    or max_concurrency > old["max_concurrency"]
                ):
                    raise ValueError("workflow limits cannot be relaxed after configuration")
                c.execute(
                    "INSERT INTO workflow_limits "
                    "(plan_id, max_total_attempts, max_concurrency) VALUES (?, ?, ?) "
                    "ON CONFLICT(plan_id) DO UPDATE SET "
                    "max_total_attempts=excluded.max_total_attempts, "
                    "max_concurrency=excluded.max_concurrency",
                    (plan_id, max_total_attempts, max_concurrency),
                )
                if old is None or (
                    max_total_attempts != old["max_total_attempts"]
                    or max_concurrency != old["max_concurrency"]
                ):
                    c.execute(
                        "INSERT INTO workflow_events "
                        "(plan_id, event_type, detail_json, at) "
                        "VALUES (?, 'limits_configured', ?, ?)",
                        (plan_id, json.dumps({
                            "max_total_attempts": max_total_attempts,
                            "max_concurrency": max_concurrency,
                        }), time.time()),
                    )
                c.execute("COMMIT")
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def get_workflow_plan(self, plan_id, *, _connection=None):
        owns_connection = _connection is None
        c = _connection if _connection is not None else self._conn()
        try:
            row = c.execute("SELECT * FROM workflow_plans WHERE id=?", (plan_id,)).fetchone()
            if row is None:
                return None
            value = dict(row)
            value["plan"] = json.loads(value.pop("plan_json"))
            return value
        finally:
            if owns_connection:
                c.close()

    def verify_workflow_plan_integrity(self, plan_id):
        """Verify the immutable DAG snapshot against persisted executable rows.

        The execution paths use the same check in their write transaction.
        """
        c = self._conn()
        try:
            return self._verify_workflow_plan_integrity_tx(c, plan_id)
        finally:
            c.close()

    def _verify_workflow_plan_integrity_tx(self, c, plan_id):
        import uuid

        from .workflow import WorkflowPlan

        row = c.execute(
            "SELECT mission_id, schema_version, digest, plan_json FROM workflow_plans "
            "WHERE id=?", (plan_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"unknown workflow plan: {plan_id}")
        try:
            plan = WorkflowPlan.from_dict(json.loads(row["plan_json"]))
            if (
                plan.digest != row["digest"]
                or plan.mission_id != row["mission_id"]
                or plan.schema_version != row["schema_version"]
            ):
                raise ValueError("immutable plan header mismatch")
            expected_refs = {
                task.id: uuid.uuid5(uuid.NAMESPACE_URL, f"whaxon:{plan_id}:{task.id}").hex
                for task in plan.tasks
            }
            rows = c.execute(
                "SELECT id, task_key, capability_id, target, inputs_json, depends_on_json, "
                "permissions_json, impact, timeout_s, idempotency_key "
                "FROM workflow_tasks WHERE plan_id=?", (plan_id,),
            ).fetchall()
            if len(rows) != len(plan.tasks):
                raise ValueError("plan task count mismatch")
            actual = {task["task_key"]: task for task in rows}
            if len(actual) != len(rows) or set(actual) != set(expected_refs):
                raise ValueError("plan task references mismatch")
            for task in plan.tasks:
                stored = actual[task.id]
                if (
                    stored["id"] != expected_refs[task.id]
                    or stored["capability_id"] != task.capability_id
                    or stored["target"] != task.target
                    or json.loads(stored["inputs_json"]) != json.loads(
                        json.dumps(task.inputs)
                    )
                    or json.loads(stored["depends_on_json"]) != [
                        expected_refs[dependency] for dependency in task.depends_on
                    ]
                    or json.loads(stored["permissions_json"]) != list(task.permissions)
                    or stored["impact"] != task.impact
                    or stored["timeout_s"] != task.timeout_s
                    or stored["idempotency_key"] != task.idempotency_key
                ):
                    raise ValueError(f"immutable task mismatch: {task.id}")
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            raise ValueError(f"workflow integrity verification failed: {exc}") from exc
        return {"plan_id": plan_id, "valid": True, "digest": row["digest"],
                "task_count": len(plan.tasks)}

    def list_workflow_tasks(self, plan_id, *, _connection=None):
        owns_connection = _connection is None
        c = _connection if _connection is not None else self._conn()
        try:
            rows = c.execute(
                "SELECT id AS task_ref, task_key AS id, plan_id, capability_id, target, "
                "inputs_json, depends_on_json, permissions_json, impact, timeout_s, "
                "idempotency_key, status, result_json, error, active_attempt_id, "
                "created_at, updated_at FROM workflow_tasks WHERE plan_id=? ORDER BY rowid",
                (plan_id,),
            ).fetchall()
            task_keys = {
                row["task_ref"]: row["id"] for row in rows
            }
            result = []
            for row in rows:
                value = dict(row)
                for column, key in (
                    ("inputs_json", "inputs"), ("depends_on_json", "depends_on"),
                    ("permissions_json", "permissions"), ("result_json", "result"),
                ):
                    raw = value.pop(column)
                    value[key] = json.loads(raw) if raw else (None if key == "result" else [])
                if key == "result":
                    value["depends_on"] = [
                        task_keys.get(task_ref, task_ref)
                        for task_ref in value["depends_on"]
                    ]
                result.append(value)
            return result
        finally:
            if owns_connection:
                c.close()

    def workflow_attempt_context(self, attempt_id):
        """Return the exact active attempt's immutable plan/task binding."""
        if not isinstance(attempt_id, str) or not attempt_id:
            return None
        c = self._conn()
        try:
            row = c.execute(
                # ``task_id`` is the public, plan-local workflow identity used
                # by the scheduler task object and every provider boundary.
                # Keep the database UUID only as the join key; exposing it
                # here makes a valid attempt look like it belongs to a
                # different task when a provider asks Core to derive policy.
                "SELECT a.id AS attempt_id, p.id AS plan_id, t.task_key AS task_id, "
                "t.task_key, t.capability_id, t.target "
                "FROM task_attempts a "
                "JOIN workflow_tasks t ON t.id=a.task_id "
                "JOIN workflow_plans p ON p.id=t.plan_id "
                "WHERE a.id=? AND a.status='running' "
                "AND t.status='running' AND t.active_attempt_id=a.id",
                (attempt_id,),
            ).fetchone()
            return dict(row) if row is not None else None
        finally:
            c.close()

    def workflow_attempt_evidence_context(self, attempt_id):
        """Return only a success-sealed result or separately sealed terminal partial evidence."""
        if not isinstance(attempt_id, str) or not attempt_id:
            return None
        c = self._conn()
        try:
            success = c.execute(
                "SELECT a.id AS attempt_id, t.id AS task_id, t.task_key, p.id AS plan_id, "
                "t.capability_id, t.target, e.job_id, e.provider_id, e.provider_version, "
                "e.manifest_fingerprint, a.status AS outcome_status "
                "FROM task_attempts a JOIN workflow_tasks t ON t.id=a.task_id "
                "JOIN workflow_plans p ON p.id=t.plan_id "
                "JOIN engine_v2_provider_result_seals s ON s.attempt_id=a.id "
                "JOIN engine_v2_execution_jobs e ON e.job_id=s.job_id "
                "AND e.capability_id=t.capability_id "
                "WHERE a.id=? AND a.status='succeeded' AND t.status='succeeded'",
                (attempt_id,),
            ).fetchone()
            if success is not None:
                result = dict(success)
                result.update({"seal_status": "success", "partial_artifact_id": None, "partial_envelope_sha256": None})
                return result
            partial = c.execute(
                "SELECT a.id AS attempt_id, t.id AS task_id, t.task_key, p.id AS plan_id, "
                "t.capability_id, t.target, e.job_id, e.provider_id, e.provider_version, "
                "e.manifest_fingerprint, a.status AS outcome_status, "
                "ps.artifact_id AS partial_artifact_id, ps.envelope_sha256 AS partial_envelope_sha256, "
                "ps.context_digest AS partial_context_digest, ps.seal_status, ev.path AS partial_artifact_path "
                "FROM task_attempts a JOIN workflow_tasks t ON t.id=a.task_id "
                "JOIN workflow_plans p ON p.id=t.plan_id "
                "JOIN workflow_partial_evidence_seals ps ON ps.attempt_id=a.id "
                "JOIN engine_v2_execution_jobs e ON e.job_id=ps.job_id "
                "AND e.capability_id=t.capability_id "
                "JOIN jobs j ON j.id=ps.job_id AND j.status='failed' "
                "JOIN evidence ev ON ev.job_id=ps.job_id AND ev.kind='sensitive_evidence' "
                "AND ev.name=ps.artifact_id AND ev.path IS NOT NULL "
                "WHERE a.id=? AND a.status IN ('failed','cancelled','uncertain','timed_out','overflowed') "
                "AND t.status IN ('failed','cancelled','uncertain','blocked')",
                (attempt_id,),
            ).fetchone()
            if partial is None:
                return None
            result = dict(partial)
            if result.get("seal_status") != "partial_terminal":
                return None
            required = ("attempt_id", "job_id", "plan_id", "task_id", "task_key", "target",
                        "capability_id", "provider_id", "provider_version", "manifest_fingerprint")
            context = {key: result.get(key) for key in required}
            digest = hashlib.sha256(
                json.dumps(context, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
            ).hexdigest()
            if digest != result.get("partial_context_digest"):
                return None
            return result
        finally:
            c.close()

    def record_terminal_partial_evidence_seal(self, attempt_id, job_id, artifact_ref, context):
        """Bind encrypted partial evidence to a failed provider job and active exact attempt."""
        from .sensitive_vault import SensitiveVaultError
        if not isinstance(artifact_ref, dict) or not isinstance(context, dict):
            raise TypeError("artifact_ref and context must be mappings")
        required = ("attempt_id", "job_id", "plan_id", "task_id", "task_key", "target",
                    "capability_id", "provider_id", "provider_version", "manifest_fingerprint")
        if any(not isinstance(context.get(key), str) or not context[key] for key in required):
            raise ValueError("partial evidence context is incomplete")
        if context["attempt_id"] != attempt_id or context["job_id"] != job_id:
            raise SensitiveVaultError("partial evidence context does not match attempt/job")
        artifact_id = artifact_ref.get("artifact_id")
        envelope_sha256 = artifact_ref.get("envelope_sha256")
        artifact_path = artifact_ref.get("path")
        if not all(isinstance(value, str) and value for value in (artifact_id, envelope_sha256, artifact_path)):
            raise ValueError("partial evidence artifact reference is incomplete")
        canonical_context = {key: context[key] for key in required}
        context_blob = json.dumps(canonical_context, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        context_digest = hashlib.sha256(context_blob.encode("utf-8")).hexdigest()
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                active = self.workflow_attempt_context(attempt_id)
                if not active or any(active.get(key) != context.get(key) for key in (
                    "attempt_id", "plan_id", "task_id", "task_key", "target", "capability_id"
                )):
                    raise SensitiveVaultError("attempt/task plan binding changed before partial seal")
                binding = c.execute(
                    "SELECT e.provider_id, e.provider_version, e.manifest_fingerprint, j.status "
                    "FROM engine_v2_execution_jobs e JOIN jobs j ON j.id=e.job_id "
                    "WHERE e.job_id=? AND e.capability_id=?",
                    (job_id, context["capability_id"]),
                ).fetchone()
                if binding is None or binding["status"] != "failed":
                    raise SensitiveVaultError("partial evidence requires a failed provider evidence job")
                for key in ("provider_id", "provider_version", "manifest_fingerprint"):
                    if binding[key] != context[key]:
                        raise SensitiveVaultError("partial evidence provider binding changed")
                evidence = c.execute(
                    "SELECT path FROM evidence WHERE job_id=? AND kind='sensitive_evidence' AND name=?",
                    (job_id, artifact_id),
                ).fetchone()
                if evidence is None or evidence["path"] != artifact_path:
                    raise SensitiveVaultError("partial artifact reference is not persisted as job evidence")
                c.execute(
                    "INSERT OR REPLACE INTO workflow_partial_evidence_seals "
                    "(attempt_id,job_id,artifact_id,envelope_sha256,context_digest,seal_status,sealed_at) "
                    "VALUES(?,?,?,?,?,'partial_terminal',?)",
                    (attempt_id, job_id, artifact_id, envelope_sha256, context_digest, time.time()),
                )
                c.execute("COMMIT")
                return True
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()
    def record_workflow_event(self, plan_id, event_type, detail):
        """Append one plan-scoped event after validating its canonical payload."""
        if not isinstance(plan_id, str) or not plan_id:
            raise ValueError("valid workflow plan identity required")
        if not isinstance(event_type, str) or not event_type.strip() or len(event_type) > 160:
            raise ValueError("valid workflow event type required")
        if not isinstance(detail, dict):
            raise TypeError("workflow event detail must be a mapping")
        detail_json = json.dumps(detail, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        if len(detail_json.encode("utf-8")) > 65536:
            raise ValueError("workflow event detail exceeds 64 KiB")
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                if c.execute("SELECT 1 FROM workflow_plans WHERE id=?", (plan_id,)).fetchone() is None:
                    raise ValueError("workflow plan does not exist")
                c.execute(
                    "INSERT INTO workflow_events (plan_id, event_type, detail_json, at) "
                    "VALUES (?, ?, ?, ?)",
                    (plan_id, event_type.strip(), detail_json, time.time()),
                )
                event_id = c.execute("SELECT last_insert_rowid()").fetchone()[0]
                c.execute("COMMIT")
                return int(event_id)
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def workflow_attempt_owned(self, attempt_id):
        """Read ownership fencing state before invoking any provider."""
        c = self._conn()
        try:
            row = c.execute(
                "SELECT 1 FROM task_attempts a "
                "JOIN workflow_tasks t ON t.id=a.task_id "
                "WHERE a.id=? AND a.status='running' "
                "AND t.status='running' AND t.active_attempt_id=a.id",
                (attempt_id,),
            ).fetchone()
            return row is not None
        finally:
            c.close()

    def heartbeat_workflow_attempt(self, attempt_id):
        """Renew a running workflow-attempt lease; false means ownership was lost."""
        with self._lock:
            c = self._conn()
            try:
                cur = c.execute(
                    "UPDATE task_attempts SET heartbeat_at=? "
                    "WHERE id=? AND status='running' AND EXISTS ("
                    "SELECT 1 FROM workflow_tasks t WHERE t.id=task_attempts.task_id "
                    "AND t.status='running' AND t.active_attempt_id=task_attempts.id)",
                    (time.time(), attempt_id),
                )
                return cur.rowcount == 1
            finally:
                c.close()

    def reconcile_workflow_attempts(self, stale_after_s=None, *, limit=128):
        """Mark one bounded page of orphaned attempts uncertain.

        Callers that need a complete startup sweep must repeat until this
        returns zero. Each page uses its own short write transaction so a
        large stale backlog does not monopolize SQLite for one transaction.
        """
        if type(limit) is not int or not 1 <= limit <= 1024:
            raise ValueError("limit must be an integer in [1, 1024]")
        now = time.time()
        if stale_after_s is not None:
            if isinstance(stale_after_s, bool):
                raise ValueError("stale_after_s must be finite and positive")
            try:
                stale_after_s = float(stale_after_s)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("stale_after_s must be finite and positive") from exc
            if not math.isfinite(stale_after_s) or stale_after_s <= 0:
                raise ValueError("stale_after_s must be finite and positive")
            stale_before = now - stale_after_s
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                if stale_after_s is None:
                    rows = c.execute(
                        "SELECT id, task_id FROM task_attempts "
                        "WHERE status='running' ORDER BY started_at, id LIMIT ?",
                        (limit,),
                    ).fetchall()
                else:
                    rows = c.execute(
                        "SELECT id, task_id FROM task_attempts "
                        "WHERE status='running' "
                        "AND COALESCE(heartbeat_at, started_at) < ? "
                        "ORDER BY started_at, id LIMIT ?",
                        (stale_before, limit),
                    ).fetchall()
                for row in rows:
                    error = "worker stopped before recording an outcome; reconcile before retry"
                    c.execute(
                        "UPDATE task_attempts SET status='uncertain', finished_at=?, error=? "
                        "WHERE id=? AND status='running'",
                        (now, error, row["id"]),
                    )
                    c.execute(
                        "UPDATE engine_v2_execution_jobs SET effect_state='outcome_unknown', "
                        "effect_error=?, recovery_state='manual_reconciliation', "
                        "last_reconciled_at=? WHERE job_id=?",
                        (error, now, row["id"]),
                    )
                    self._provider_effect_event(
                        c, row["id"], "outcome_unknown", "store.reconcile_workflow_attempts",
                        {"reason": "stale_worker_lease"}, at=now,
                    )
                    c.execute(
                        "UPDATE workflow_tasks SET status='uncertain', error=?, "
                        "active_attempt_id=NULL, updated_at=? "
                        "WHERE id=? AND status='running' "
                        "AND (active_attempt_id=? OR active_attempt_id IS NULL)",
                        (error, now, row["task_id"], row["id"]),
                    )
                    c.execute(
                        "UPDATE engine_v2_execution_jobs SET effect_state='outcome_unknown', "
                        "effect_error=?, recovery_state='manual_reconciliation', "
                        "last_reconciled_at=? WHERE job_id=?",
                        (error, now, row["id"]),
                    )
                    self._provider_effect_event(
                        c, row["id"], "outcome_unknown", "store.reconcile_workflow_plan",
                        {"reason": "expired_lease"}, at=now,
                    )
                    plan_row = c.execute(
                        "SELECT plan_id FROM workflow_tasks WHERE id=?", (row["task_id"],)
                    ).fetchone()
                    c.execute(
                        "INSERT INTO workflow_events "
                        "(plan_id, task_ref, attempt_id, event_type, detail_json, at) "
                        "VALUES (?, ?, ?, 'task_uncertain', ?, ?)",
                        (plan_row["plan_id"], row["task_id"], row["id"],
                         json.dumps({"reason": "stale_worker_lease"}), now),
                    )
                c.execute("COMMIT")
                return len(rows)
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def get_workflow_event_cursor(self, plan_id, consumer_id):
        """Read a durable consumer checkpoint without consuming any event."""
        if not isinstance(consumer_id, str) or not 1 <= len(consumer_id) <= 128:
            raise ValueError("consumer_id must be a nonempty identifier up to 128 chars")
        c = self._conn()
        try:
            if c.execute("SELECT 1 FROM workflow_plans WHERE id=?", (plan_id,)).fetchone() is None:
                raise ValueError(f"unknown workflow plan: {plan_id}")
            row = c.execute(
                "SELECT last_event_id FROM workflow_event_cursors "
                "WHERE plan_id=? AND consumer_id=?", (plan_id, consumer_id),
            ).fetchone()
            return row["last_event_id"] if row else 0
        finally:
            c.close()

    def acknowledge_workflow_events(self, plan_id, consumer_id, event_id):
        """Monotone, transactionally persisted checkpoint of a real plan event.

        Consumers must process the event first, then explicitly acknowledge.
        This does not guarantee exactly-once external message delivery.
        """
        if not isinstance(consumer_id, str) or not 1 <= len(consumer_id) <= 128:
            raise ValueError("consumer_id must be a nonempty identifier up to 128 chars")
        if isinstance(event_id, bool) or not isinstance(event_id, int) or event_id < 1:
            raise ValueError("event_id must be a positive integer")
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                if c.execute("SELECT 1 FROM workflow_plans WHERE id=?", (plan_id,)).fetchone() is None:
                    raise ValueError(f"unknown workflow plan: {plan_id}")
                if c.execute(
                    "SELECT 1 FROM workflow_events WHERE plan_id=? AND id=?",
                    (plan_id, event_id),
                ).fetchone() is None:
                    raise ValueError("event does not exist in this workflow")
                old = c.execute(
                    "SELECT last_event_id FROM workflow_event_cursors "
                    "WHERE plan_id=? AND consumer_id=?", (plan_id, consumer_id),
                ).fetchone()
                last_event_id = old["last_event_id"] if old is not None else 0
                if event_id < last_event_id:
                    raise ValueError("workflow event cursor cannot move backwards")
                if event_id > last_event_id:
                    next_event = c.execute(
                        "SELECT id FROM workflow_events WHERE plan_id=? AND id>? "
                        "ORDER BY id LIMIT 1",
                        (plan_id, last_event_id),
                    ).fetchone()
                    if next_event is None or event_id != next_event["id"]:
                        raise ValueError(
                            "workflow event cursor cannot skip unacknowledged events"
                        )
                c.execute(
                    "INSERT INTO workflow_event_cursors "
                    "(plan_id, consumer_id, last_event_id, updated_at) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(plan_id, consumer_id) DO UPDATE SET "
                    "last_event_id=excluded.last_event_id, updated_at=excluded.updated_at",
                    (plan_id, consumer_id, event_id, time.time()),
                )
                c.execute("COMMIT")
                return event_id
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def list_unacknowledged_workflow_events(self, plan_id, consumer_id, limit=100):
        """Deliver durable event pages starting at the consumer's last checkpoint."""
        after_id = self.get_workflow_event_cursor(plan_id, consumer_id)
        return self.list_workflow_events(plan_id, after_id=after_id, limit=limit)

    def list_workflow_events(self, plan_id, after_id=0, limit=100):
        """Bounded, ordered, persisted Engine V2 lifecycle event feed."""
        if isinstance(after_id, bool) or not isinstance(after_id, int) or after_id < 0:
            raise ValueError("after_id must be a non-negative integer")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        c = self._conn()
        try:
            if c.execute("SELECT 1 FROM workflow_plans WHERE id=?", (plan_id,)).fetchone() is None:
                raise ValueError(f"unknown workflow plan: {plan_id}")
            rows = c.execute(
                "SELECT * FROM workflow_events WHERE plan_id=? AND id>? ORDER BY id LIMIT ?",
                (plan_id, after_id, limit),
            ).fetchall()
            return [{**dict(row), "detail": json.loads(row["detail_json"])} for row in rows]
        finally:
            c.close()

    def record_workflow_revocation_termination(self, plan_id, approval_id, report):
        """Persist the observed process-stop result after durable approval revocation."""
        if not isinstance(approval_id, str) or not approval_id.strip():
            raise ValueError("approval_id is required")
        if not isinstance(report, dict):
            raise TypeError("termination report must be an object")
        detail = json.dumps({
            "approval_id": approval_id,
            "termination": report,
        }, sort_keys=True, separators=(",", ":"), allow_nan=False)
        with self._lock:
            conn = self._conn()
            try:
                conn.execute("BEGIN IMMEDIATE")
                if conn.execute(
                    "SELECT 1 FROM workflow_plans WHERE id=?", (plan_id,),
                ).fetchone() is None:
                    raise ValueError(f"unknown workflow plan: {plan_id}")
                conn.execute(
                    "INSERT INTO workflow_events (plan_id, event_type, detail_json, at) "
                    "VALUES (?, 'approval_revocation_termination', ?, ?)",
                    (plan_id, detail, time.time()),
                )
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    def count_workflow_task_attempts(self, plan_id):
        """Unpaginated database aggregation for scheduler correctness."""
        c = self._conn()
        try:
            if c.execute("SELECT 1 FROM workflow_plans WHERE id=?", (plan_id,)).fetchone() is None:
                raise ValueError(f"unknown workflow plan: {plan_id}")
            rows = c.execute(
                "SELECT t.task_key, COUNT(*) AS n "
                "FROM task_attempts a JOIN workflow_tasks t ON t.id=a.task_id "
                "WHERE t.plan_id=? GROUP BY t.task_key",
                (plan_id,),
            ).fetchall()
            return {row["task_key"]: row["n"] for row in rows}
        finally:
            c.close()

    def list_workflow_attempts(self, plan_id, *, after_started=0.0, limit=100):
        """Inspect persisted attempts across restarts without exposing inputs or secrets."""
        import math

        if isinstance(after_started, bool) or not isinstance(after_started, (float, int)):
            raise ValueError("after_started must be a finite nonnegative number")
        if not math.isfinite(after_started) or after_started < 0:
            raise ValueError("after_started must be a finite nonnegative number")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        c = self._conn()
        try:
            if c.execute("SELECT 1 FROM workflow_plans WHERE id=?", (plan_id,)).fetchone() is None:
                raise ValueError(f"unknown workflow plan: {plan_id}")
            rows = c.execute(
                "SELECT a.id, t.task_key, a.attempt_no, a.status, a.worker_id, "
                "a.started_at, a.heartbeat_at, a.finished_at, a.error "
                "FROM task_attempts a JOIN workflow_tasks t ON t.id=a.task_id "
                "WHERE t.plan_id=? AND a.started_at>? "
                "ORDER BY a.started_at, a.id LIMIT ?",
                (plan_id, after_started, limit),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            c.close()

    def list_missions(self, *, limit=100, after_created=0.0):
        """Stable bounded mission discovery for headless clients."""
        import math

        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        if (
            isinstance(after_created, bool)
            or not isinstance(after_created, (int, float))
            or not math.isfinite(after_created) or after_created < 0
        ):
            raise ValueError("after_created must be finite and nonnegative")
        c = self._conn()
        try:
            rows = c.execute(
                "SELECT id, objective, status, created_at, updated_at "
                "FROM missions WHERE created_at>? ORDER BY created_at, id LIMIT ?",
                (after_created, limit),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            c.close()

    def list_workflow_mission_plans(self, mission_id, *, limit=None):
        """List immutable plans and durable status for one existing mission.

        Callers that need a bounded reconciliation view may supply a positive
        limit. Existing list callers retain the complete result by default.
        """
        if limit is not None and (
            isinstance(limit, bool) or not isinstance(limit, int)
            or not 1 <= limit <= 1000
        ):
            raise ValueError("mission plan limit must be between 1 and 1000")
        c = self._conn()
        try:
            if c.execute("SELECT 1 FROM missions WHERE id=?", (mission_id,)).fetchone() is None:
                raise ValueError(f"unknown mission: {mission_id}")
            query = (
                "SELECT id, digest, schema_version, status, created_at "
                "FROM workflow_plans WHERE mission_id=? ORDER BY created_at, id"
            )
            parameters = (mission_id,)
            if limit is not None:
                query += " LIMIT ?"
                parameters = (mission_id, limit)
            rows = c.execute(query, parameters).fetchall()
            return [dict(row) for row in rows]
        finally:
            c.close()

    def _close_reconciled_workflow_requests_tx(
        self, c, plan_id, *, now=None, reason="provider_effect_reconciled",
        error="operator reconciliation recorded; no automatic replay",
    ):
        """Close resolved run intents inside the caller's SQLite transaction."""
        at = time.time() if now is None else now
        if c.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='workflow_run_requests'",
        ).fetchone() is None:
            return 0
        plan = c.execute(
            "SELECT digest FROM workflow_plans WHERE id=?", (plan_id,),
        ).fetchone()
        if plan is None:
            raise ValueError(f"unknown workflow plan: {plan_id}")
        unresolved = c.execute(
            "SELECT COUNT(*) FROM task_attempts a "
            "JOIN workflow_tasks t ON t.id=a.task_id "
            "LEFT JOIN workflow_attempt_reconciliations r ON r.attempt_id=a.id "
            "WHERE t.plan_id=? AND (a.status='running' OR "
            "(a.status='uncertain' AND "
            "(r.attempt_id IS NULL OR r.disposition='unresolved')))",
            (plan_id,),
        ).fetchone()[0]
        if unresolved:
            return 0
        pending = c.execute(
            "SELECT id FROM workflow_run_requests "
            "WHERE plan_id=? AND plan_digest=? AND status='uncertain' "
            "ORDER BY submitted_at, id",
            (plan_id, plan["digest"]),
        ).fetchall()
        closed = 0
        for row in pending:
            cursor = c.execute(
                "UPDATE workflow_run_requests SET status='incomplete',"
                "completed_at=?,owner=NULL,lease_token=NULL,"
                "error=? "
                "WHERE id=? AND status='uncertain'",
                (at, error, row["id"]),
            )
            if cursor.rowcount != 1:
                continue
            c.execute(
                "INSERT INTO workflow_events "
                "(plan_id,event_type,detail_json,at) VALUES (?,?,?,?)",
                (plan_id, "workflow_run_reconciled", json.dumps({
                    "request_id": row["id"],
                    "from_status": "uncertain",
                    "to_status": "incomplete",
                    "reason": reason,
                    "automatic_replay": False,
                }, sort_keys=True), at),
            )
            closed += 1
        return closed

    def recover_workflow_attempt_from_provider_job(self, plan_id, attempt_id):
        """Finish a lost workflow acknowledgement from a complete durable V2 job.

        Recovery requires an exact dispatch identity and a V2-owned, terminal
        same-tool, same-target job. Exit code zero recovers as succeeded; a
        nonzero exit recovers as failed. Catalog capabilities use their
        ``tool.*`` suffix; first-party providers persist their exact capability
        ID as the job tool. It never invokes a provider. Cancelled plans and
        attempts with an operator reconciliation remain fenced.
        """
        now = time.time()
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                self._verify_workflow_plan_integrity_tx(c, plan_id)
                row = c.execute(
                    "SELECT a.id, a.status AS attempt_status, t.id AS task_ref, "
                    "t.task_key, t.status AS task_status, t.active_attempt_id, "
                    "t.target, t.capability_id, t.impact, "
                    "t.permissions_json, p.digest AS plan_digest, p.plan_json, "
                    "p.status AS plan_status FROM task_attempts a "
                    "JOIN workflow_tasks t ON t.id=a.task_id "
                    "JOIN workflow_plans p ON p.id=t.plan_id "
                    "WHERE t.plan_id=? AND a.id=?",
                    (plan_id, attempt_id),
                ).fetchone()
                if row is None:
                    raise ValueError("unknown workflow attempt for this plan")
                if row["attempt_status"] != "uncertain" or row["task_status"] != "uncertain":
                    raise ValueError("only uncertain workflow attempts can be recovered")
                if row["plan_status"] == "cancel_requested":
                    raise ValueError("cancelled workflows cannot recover provider results")
                if row["active_attempt_id"] is not None:
                    raise ValueError("workflow attempt still has an active lease")
                capability_id = row["capability_id"]
                if not isinstance(capability_id, str) or not capability_id:
                    raise ValueError("workflow capability identity is invalid")
                identity_is_known = provider_capability_identity_is_known(
                    capability_id,
                )
                if not identity_is_known:
                    raise ValueError(
                        "provider capability identity is unknown; manual reconciliation required",
                    )
                if not provider_supports_result_only_recovery(capability_id):
                    raise ValueError(
                        "provider effects require manual reconciliation",
                    )
                tool_id = provider_tool_id_for_capability(capability_id)
                dispatch_events = c.execute(
                    "SELECT detail_json FROM workflow_events WHERE plan_id=? "
                    "AND attempt_id=? AND event_type='dispatch_started'",
                    (plan_id, attempt_id),
                ).fetchall()
                if len(dispatch_events) != 1:
                    raise ValueError("workflow attempt has no unique durable dispatch identity")
                try:
                    dispatch_detail = json.loads(dispatch_events[0]["detail_json"] or "{}")
                except (TypeError, ValueError):
                    dispatch_detail = None
                if not isinstance(dispatch_detail, dict) or dispatch_detail.get(
                    "provider_execution_id"
                ) != attempt_id:
                    raise ValueError("workflow dispatch identity does not match the attempt")
                if c.execute(
                    "SELECT 1 FROM workflow_attempt_reconciliations WHERE attempt_id=?",
                    (attempt_id,),
                ).fetchone() is not None:
                    raise ValueError("operator-reconciled attempts cannot be provider-recovered")
                job = c.execute(
                    "SELECT j.id, j.tool, j.target, j.status, j.exit_code, j.duration_s "
                    "FROM jobs j JOIN engine_v2_execution_jobs v2 ON v2.job_id=j.id "
                    "WHERE j.id=?",
                    (attempt_id,),
                ).fetchone()
                if (
                    job is None or job["tool"] != tool_id
                    or job["target"] != row["target"]
                    or job["status"] != "finished"
                    or not isinstance(job["exit_code"], int)
                    or isinstance(job["exit_code"], bool)
                ):
                    raise ValueError("no matching successful durable provider job is available")
                provider_binding = c.execute(
                    "SELECT v.capability_id, v.provider_id, v.provider_version, "
                    "v.manifest_fingerprint, m.fingerprint, m.manifest_json "
                    "FROM engine_v2_execution_jobs v LEFT JOIN capability_manifests m "
                    "ON m.capability_id=v.capability_id AND m.provider_id=v.provider_id "
                    "AND m.provider_version=v.provider_version WHERE v.job_id=?",
                    (attempt_id,),
                ).fetchone()
                if (
                    provider_binding is None
                    or provider_binding["capability_id"] != capability_id
                    or not provider_binding["provider_id"]
                    or not provider_binding["provider_version"]
                    or provider_binding["fingerprint"] is None
                    or provider_binding["fingerprint"]
                    != provider_binding["manifest_fingerprint"]
                ):
                    raise ValueError("provider manifest binding is missing or changed")
                try:
                    manifest = json.loads(provider_binding["manifest_json"])
                    if not isinstance(manifest, dict):
                        raise ValueError("provider manifest is not an object")
                    plan_document = json.loads(row["plan_json"])
                    task_permissions = json.loads(row["permissions_json"])
                    manifest_fingerprint = hashlib.sha256(
                        json.dumps(
                            manifest, sort_keys=True, separators=(",", ":"),
                            ensure_ascii=False,
                        ).encode("utf-8"),
                    ).hexdigest()
                    provider_bindings = plan_document.get("metadata", {}).get(
                        "provider_bindings", {},
                    )
                    planned_binding = provider_bindings.get(row["task_key"])
                    planned_binding_matches = (
                        isinstance(provider_bindings, dict)
                        and isinstance(planned_binding, dict)
                        and planned_binding.get("provider_id")
                        == provider_binding["provider_id"]
                        and planned_binding.get("provider_version")
                        == provider_binding["provider_version"]
                        and planned_binding.get("manifest_fingerprint")
                        == provider_binding["manifest_fingerprint"]
                    )
                except (TypeError, ValueError, AttributeError):
                    manifest = None
                    task_permissions = None
                    manifest_fingerprint = None
                    planned_binding_matches = False
                allowed_side_effects = {
                    "dns_queries", "resolver_logs", "https_requests",
                    "network_traffic", "target_service_logs",
                    "tls_connection", "certificate_metadata",
                }
                if (
                    not planned_binding_matches or manifest is None
                    or manifest.get("capability_id") != capability_id
                    or manifest.get("provider_id") != provider_binding["provider_id"]
                    or manifest.get("provider_version") != provider_binding["provider_version"]
                    or manifest_fingerprint != provider_binding["manifest_fingerprint"]
                    or manifest.get("impact") != row["impact"]
                    or manifest.get("impact") != "moderate"
                    or not isinstance(task_permissions, list)
                    or any(not isinstance(item, str) for item in task_permissions)
                    or not isinstance(manifest.get("permissions"), list)
                    or any(not isinstance(item, str) for item in manifest["permissions"])
                    or sorted(manifest["permissions"]) != sorted(task_permissions)
                    or not isinstance(manifest.get("side_effects"), list)
                    or any(not isinstance(item, str) for item in manifest["side_effects"])
                    or not set(manifest["side_effects"]).issubset(allowed_side_effects)
                    or not manifest["side_effects"]
                ):
                    raise ValueError("provider manifest effects require manual reconciliation")
                if c.execute(
                    "SELECT 1 FROM evidence WHERE job_id=? AND path IS NOT NULL AND path<>''",
                    (attempt_id,),
                ).fetchone() is not None:
                    raise ValueError("file-backed provider evidence requires manual reconciliation")
                if not _recovery_findings_are_well_formed(c, attempt_id):
                    raise ValueError("durable provider findings are malformed")
                findings = [dict(item) for item in c.execute(
                    "SELECT seq, kind, severity, source, data_json, raw_line, "
                    "enrichment_json, verification_status, verified_by, verification_reason "
                    "FROM findings WHERE job_id=? ORDER BY seq",
                    (attempt_id,),
                ).fetchall()]
                evidence_digest = _workflow_evidence_digest(
                    c, attempt_id=attempt_id, job_id=attempt_id,
                    target=row["target"], capability_id=capability_id,
                    plan_digest=row["plan_digest"],
                )
                if evidence_digest is None:
                    raise ValueError("durable provider evidence failed identity validation")
                provider_seal = c.execute(
                    "SELECT job_id, digest, version FROM engine_v2_provider_result_seals "
                    "WHERE attempt_id=?",
                    (attempt_id,),
                ).fetchone()
                if (
                    provider_seal is None
                    or provider_seal["job_id"] != attempt_id
                    or provider_seal["version"] != 1
                    or not hmac.compare_digest(provider_seal["digest"], evidence_digest)
                ):
                    raise ValueError(
                        "durable provider result changed after completion or has no completion seal",
                    )
                if c.execute(
                    "SELECT 1 FROM workflow_evidence_seals WHERE attempt_id=?",
                    (attempt_id,),
                ).fetchone() is not None:
                    raise ValueError("workflow attempt already has an evidence seal")
                recovered_status = "succeeded" if job["exit_code"] == 0 else "failed"
                recovery_error = (
                    "" if recovered_status == "succeeded"
                    else f"provider job finished with exit code {job['exit_code']}"
                )
                result = {
                    "job_id": attempt_id, "tool_id": tool_id,
                    "target": row["target"], "exit_code": job["exit_code"],
                    "duration_s": job["duration_s"], "findings": findings,
                    "provider_id": provider_binding["provider_id"],
                    "provider_version": provider_binding["provider_version"],
                    "manifest_fingerprint": provider_binding["manifest_fingerprint"],
                    "recovered_from_durable_provider_job": True,
                    "provider_effect_state": (
                        "completed" if recovered_status == "succeeded"
                        else "completed_with_nonzero_exit"
                    ),
                }
                encoded = json.dumps(result, sort_keys=True)
                updated = c.execute(
                    "UPDATE task_attempts SET status=?, finished_at=?, "
                    "result_json=?, error=? WHERE id=? AND status='uncertain'",
                    (recovered_status, now, encoded, recovery_error, attempt_id),
                )
                if updated.rowcount != 1:
                    raise ValueError("workflow attempt changed during provider recovery")
                updated = c.execute(
                    "UPDATE workflow_tasks SET status=?, result_json=?, error=?, "
                    "active_attempt_id=NULL, updated_at=? WHERE id=? AND status='uncertain' "
                    "AND active_attempt_id IS NULL",
                    (recovered_status, encoded, recovery_error, now, row["task_ref"]),
                )
                if updated.rowcount != 1:
                    raise ValueError("workflow task changed during provider recovery")
                c.execute(
                    "INSERT INTO workflow_evidence_seals "
                    "(attempt_id, job_id, digest, version, sealed_at) VALUES (?,?,?,1,?)",
                    (attempt_id, attempt_id, evidence_digest, now),
                )
                c.execute(
                    "UPDATE engine_v2_execution_jobs SET effect_state=?, "
                    "recovery_state='reconciled', last_reconciled_at=? WHERE job_id=?",
                    (
                        "completed_verified" if recovered_status == "succeeded"
                        else "completed_with_nonzero_exit", now, attempt_id,
                    ),
                )
                self._provider_effect_event(
                    c, attempt_id,
                    "completed_verified" if recovered_status == "succeeded"
                    else "completed_with_nonzero_exit",
                    "store.recover_workflow_attempt_from_provider_job",
                    {"plan_id": plan_id, "automatic_replay": False}, at=now,
                )
                c.execute(
                    "INSERT INTO workflow_events "
                    "(plan_id,task_ref,attempt_id,event_type,detail_json,at) "
                    "VALUES (?,?,?,'workflow_attempt_recovered',?,?)",
                    (plan_id, row["task_ref"], attempt_id, json.dumps({
                        "from_status": "uncertain", "to_status": recovered_status,
                        "provider_execution_id": attempt_id,
                        "provider_exit_code": job["exit_code"],
                        "evidence_digest": evidence_digest,
                        "automatic_replay": False,
                    }, sort_keys=True), now),
                )
                requests_closed = self._close_reconciled_workflow_requests_tx(
                    c, plan_id, now=now,
                    reason="durable_provider_result_recovered",
                    error="durable provider result recovered; new run required",
                )
                c.execute("COMMIT")
                return {
                    "plan_id": plan_id, "attempt_id": attempt_id,
                    "task_key": row["task_key"], "task_status": recovered_status,
                    "provider_execution_id": attempt_id,
                    "provider_exit_code": job["exit_code"],
                    "evidence_digest": evidence_digest,
                    "automatic_replay": False,
                    "run_requests_closed": requests_closed,
                }
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def record_workflow_attempt_reconciliation(
        self, plan_id, attempt_id, *, disposition, actor, evidence_ref, note,
    ):
        """Record an operator-reported outcome and reference; never replay.

        The reference is not independently verified. Actor is a caller-supplied
        label, not an authenticated-principal claim.
        no_effect_verified makes the task retryable only after a separate run
        request; effect_observed blocks it because observation is not a WHAXON
        verification result. unresolved leaves the task uncertain.
        """
        choices = {"no_effect_verified", "effect_observed", "unresolved"}
        if disposition not in choices:
            raise ValueError("unsupported reconciliation disposition")
        values = {"actor": actor, "evidence_ref": evidence_ref, "note": note}
        limits = {"actor": 128, "evidence_ref": 2048, "note": 4000}
        for key, value in values.items():
            if (not isinstance(value, str) or value != value.strip()
                    or not value or len(value) > limits[key]
                    or any(ord(char) < 32 and char not in "\\n\\t" for char in value)):
                raise ValueError(f"{key} must be normalized non-empty text within its limit")
        now = time.time()
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                self._verify_workflow_plan_integrity_tx(c, plan_id)
                attempt = c.execute(
                    "SELECT a.id, a.status AS attempt_status, t.id AS task_ref, "
                    "t.status AS task_status, t.task_key FROM task_attempts a "
                    "JOIN workflow_tasks t ON t.id=a.task_id "
                    "WHERE t.plan_id=? AND a.id=?",
                    (plan_id, attempt_id),
                ).fetchone()
                if attempt is None:
                    raise ValueError("unknown workflow attempt for this plan")
                existing = c.execute(
                    "SELECT disposition, actor, evidence_ref, note, recorded_at "
                    "FROM workflow_attempt_reconciliations WHERE attempt_id=?",
                    (attempt_id,),
                ).fetchone()
                if existing is not None:
                    if (
                        existing["disposition"] == disposition
                        and existing["actor"] == actor
                        and existing["evidence_ref"] == evidence_ref
                        and existing["note"] == note
                    ):
                        run_requests_closed = (
                            self._close_reconciled_workflow_requests_tx(
                                c, plan_id,
                            )
                        )
                        c.execute("COMMIT")
                        return {
                            "plan_id": plan_id, "attempt_id": attempt_id,
                            "disposition": disposition, "actor_claimed": actor,
                            "evidence_ref": evidence_ref, "note": note,
                            "recorded_at": existing["recorded_at"],
                            "task_status": attempt["task_status"],
                            "task_retryable": disposition == "no_effect_verified",
                            "automatic_replay": False, "idempotent": True,
                            "run_requests_closed": run_requests_closed,
                        }
                    raise ValueError("workflow attempt already has a different reconciliation")
                if attempt["attempt_status"] != "uncertain" or attempt["task_status"] != "uncertain":
                    raise ValueError("only uncertain workflow attempts can be reconciled")
                if disposition == "no_effect_verified":
                    task_status = "failed"
                    task_error = (
                        "operator recorded no external effect; retry requires a separate run request"
                    )
                elif disposition == "effect_observed":
                    task_status = "blocked"
                    task_error = (
                        "external effect observed; WHAXON outcome remains unverified"
                    )
                else:
                    task_status = "uncertain"
                    task_error = "external effect remains unresolved"
                c.execute(
                    "INSERT INTO workflow_attempt_reconciliations "
                    "(attempt_id,plan_id,disposition,actor,evidence_ref,note,recorded_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (attempt_id, plan_id, disposition, actor, evidence_ref, note, now),
                )
                if disposition != "unresolved":
                    cursor = c.execute(
                        "UPDATE workflow_tasks SET status=?,error=?,active_attempt_id=NULL,"
                        "updated_at=? WHERE id=? AND status='uncertain'",
                        (task_status, task_error, now, attempt["task_ref"]),
                    )
                    if cursor.rowcount != 1:
                        raise ValueError("workflow task changed during reconciliation")
                c.execute(
                    "UPDATE engine_v2_execution_jobs SET recovery_state=?, "
                    "effect_state=?, last_reconciled_at=? WHERE job_id=?",
                    (
                        "reconciled" if disposition != "unresolved" else "manual_reconciliation",
                        "no_effect_verified" if disposition == "no_effect_verified"
                        else "effect_observed" if disposition == "effect_observed"
                        else "outcome_unknown",
                        now, attempt_id,
                    ),
                )
                self._provider_effect_event(
                    c, attempt_id,
                    "no_effect_verified" if disposition == "no_effect_verified"
                    else "effect_observed" if disposition == "effect_observed"
                    else "outcome_unknown",
                    "store.record_workflow_attempt_reconciliation",
                    {"plan_id": plan_id, "disposition": disposition,
                     "automatic_replay": False}, at=now,
                )
                c.execute(
                    "INSERT INTO workflow_events "
                    "(plan_id,task_ref,attempt_id,event_type,detail_json,at) "
                    "VALUES (?,?,?,'workflow_attempt_reconciled',?,?)",
                    (plan_id, attempt["task_ref"], attempt_id,
                     json.dumps({
                         "disposition": disposition, "actor_claimed": actor,
                         "evidence_ref": evidence_ref, "note": note,
                     }, sort_keys=True), now),
                )
                run_requests_closed = self._close_reconciled_workflow_requests_tx(
                    c, plan_id, now=now,
                )
                c.execute("COMMIT")
                return {
                    "plan_id": plan_id, "attempt_id": attempt_id,
                    "disposition": disposition, "actor_claimed": actor,
                    "evidence_ref": evidence_ref, "note": note,
                    "recorded_at": now, "task_status": task_status,
                    "task_retryable": disposition == "no_effect_verified",
                    "automatic_replay": False, "idempotent": False,
                    "run_requests_closed": run_requests_closed,
                }
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def get_workflow_dispatch_reconciliation(self, plan_id, *, _connection=None):
        """Separate uncertain attempts and expose any operator resolution record."""
        owns_connection = _connection is None
        c = _connection if _connection is not None else self._conn()
        try:
            if c.execute("SELECT 1 FROM workflow_plans WHERE id=?", (plan_id,)).fetchone() is None:
                raise ValueError(f"unknown workflow plan: {plan_id}")
            rows = c.execute(
                "SELECT a.id AS attempt_id, t.task_key, t.capability_id, t.target, a.status, "
                "EXISTS(SELECT 1 FROM workflow_events e "
                "WHERE e.plan_id=t.plan_id AND e.attempt_id=a.id "
                "AND e.event_type='dispatch_started') AS dispatch_recorded, "
                "dispatch.detail_json AS dispatch_detail, "
                "r.disposition, r.actor, r.evidence_ref, r.note, r.recorded_at "
                "FROM task_attempts a JOIN workflow_tasks t ON t.id=a.task_id "
                "LEFT JOIN workflow_attempt_reconciliations r ON r.attempt_id=a.id "
                "LEFT JOIN workflow_events dispatch ON dispatch.id=("
                "SELECT e.id FROM workflow_events e "
                "WHERE e.plan_id=t.plan_id AND e.attempt_id=a.id "
                "AND e.event_type='dispatch_started' LIMIT 1) "
                "WHERE t.plan_id=? AND a.status IN ('running', 'uncertain') "
                "ORDER BY a.started_at, a.id", (plan_id,),
            ).fetchall()
            results = []
            for row in rows:
                try:
                    dispatch_detail = json.loads(row["dispatch_detail"] or "{}")
                except (TypeError, ValueError):
                    dispatch_detail = {}
                provider_execution_id = (
                    dispatch_detail.get("provider_execution_id")
                    if isinstance(dispatch_detail, dict) else None
                )
                provider_job = None
                provider_job_identity_verified = False
                if isinstance(provider_execution_id, str):
                    job = c.execute(
                        "SELECT j.id AS job_id, j.tool, j.target, j.status, j.exit_code, "
                        "j.duration_s, (SELECT COUNT(*) FROM findings f "
                        "WHERE f.job_id=j.id) AS finding_count "
                        "FROM jobs j JOIN engine_v2_execution_jobs v2 "
                        "ON v2.job_id=j.id WHERE j.id=?",
                        (provider_execution_id,),
                    ).fetchone()
                    capability_id = row["capability_id"]
                    expected_tool = provider_tool_id_for_capability(capability_id)
                    identity_is_known = provider_capability_identity_is_known(
                        capability_id,
                    )
                    if (
                        job is not None
                        and job["target"] == row["target"]
                        and (
                            not identity_is_known
                            or job["tool"] == expected_tool
                        )
                    ):
                        provider_job = dict(job)
                        provider_job_identity_verified = (
                            identity_is_known and job["tool"] == expected_tool
                        )
                results.append({
                    "attempt_id": row["attempt_id"],
                    "task_key": row["task_key"], "status": row["status"],
                    "external_effect_possible": bool(row["dispatch_recorded"]),
                    "provider_execution_id": provider_execution_id,
                    "provider_job": provider_job,
                    "provider_job_identity_verified": provider_job_identity_verified,
                    "provider_job_identity_mismatch": bool(
                        provider_job is None
                        and isinstance(provider_execution_id, str)
                        and c.execute(
                            "SELECT 1 FROM jobs j JOIN engine_v2_execution_jobs v2 "
                            "ON v2.job_id=j.id WHERE j.id=?",
                            (provider_execution_id,),
                        ).fetchone() is not None
                    ),
                    "operator_resolution": (
                        {
                            "disposition": row["disposition"],
                            "actor_claimed": row["actor"],
                            "evidence_ref": row["evidence_ref"],
                            "note": row["note"],
                            "recorded_at": row["recorded_at"],
                        } if row["disposition"] else None
                    ),
                    "manual_reconciliation_required": (
                        (
                            row["status"] == "running"
                            and bool(row["dispatch_recorded"])
                        )
                        or (
                            row["status"] == "uncertain"
                            and row["disposition"] in (None, "unresolved")
                        )
                    ),
                })
            return results
        finally:
            if owns_connection:
                c.close()

    def get_workflow_audit_snapshot(self, plan_id):
        """Digest a consistent lifecycle snapshot for *external* anchoring.

        This read-only SHA-256 digest is NOT an immutable audit log or an
        independent trust anchor. An operator must preserve the returned
        digest outside the database and independently verify later snapshots.
        Values and raw event details are hashed, not returned to the caller.
        """
        version = "whaxon.workflow-audit-snapshot.v1"
        digest = hashlib.sha256()
        digest.update((version + "\n").encode("utf-8"))

        def record(kind, values):
            payload = json.dumps(
                [kind, list(values)], sort_keys=True,
                ensure_ascii=True, allow_nan=False, separators=(",", ":"),
            )
            digest.update(payload.encode("utf-8") + b"\n")

        c = self._conn()
        try:
            c.execute("BEGIN")
            plan = c.execute(
                "SELECT id, mission_id, digest, status, schema_version, plan_json "
                "FROM workflow_plans WHERE id=?", (plan_id,),
            ).fetchone()
            if plan is None:
                raise ValueError(f"unknown workflow plan: {plan_id}")
            record("plan", tuple(plan))
            counts = {}
            streams = (
                ("tasks", "SELECT id, task_key, capability_id, target, "
                 "inputs_json, depends_on_json, permissions_json, impact, "
                 "timeout_s, idempotency_key, status, active_attempt_id, "
                 "error, result_json FROM workflow_tasks "
                 "WHERE plan_id=? ORDER BY id"),
                ("attempts", "SELECT a.id, a.task_id, a.attempt_no, a.status, "
                 "a.worker_id, a.idempotency_key, a.started_at, "
                 "a.heartbeat_at, a.finished_at, a.result_json, a.error "
                 "FROM task_attempts a JOIN workflow_tasks t ON t.id=a.task_id "
                 "WHERE t.plan_id=? ORDER BY a.id"),
                ("events", "SELECT id, task_ref, attempt_id, event_type, "
                 "detail_json, at FROM workflow_events WHERE plan_id=? "
                 "ORDER BY id"),
            )
            for name, query in streams:
                cursor = c.execute(query, (plan_id,))
                count = 0
                for row in cursor:
                    record(name, tuple(row))
                    count += 1
                counts[name] = count
            return {
                "schema_version": version,
                "plan_id": plan_id,
                "plan_digest": plan["digest"],
                "algorithm": "sha256",
                "digest": digest.hexdigest(),
                "event_count": counts["events"],
                "task_count": counts["tasks"],
                "attempt_count": counts["attempts"],
                "independent_anchor_verified": False,
            }
        finally:
            c.close()

    def verify_workflow_audit_snapshot(self, plan_id, expected_digest):
        """Compare lifecycle state with a caller-held external snapshot digest."""
        if (
            not isinstance(expected_digest, str)
            or len(expected_digest) != 64
            or any(ch not in "0123456789abcdef" for ch in expected_digest)
        ):
            raise ValueError("expected_digest must be 64 lowercase hex characters")
        actual = self.get_workflow_audit_snapshot(plan_id)["digest"]
        return hmac.compare_digest(actual, expected_digest)

    def get_workflow_audit_integrity(self, plan_id, *, _connection=None):
        """Check that every persisted attempt has exactly one claim event.

        This is an internal consistency check, not a cryptographic trust anchor.
        """
        owns_connection = _connection is None
        c = _connection if _connection is not None else self._conn()
        try:
            if c.execute("SELECT 1 FROM workflow_plans WHERE id=?", (plan_id,)).fetchone() is None:
                raise ValueError(f"unknown workflow plan: {plan_id}")
            attempts = c.execute(
                "SELECT a.id, a.status, a.task_id, a.result_json FROM task_attempts a "
                "JOIN workflow_tasks t ON t.id=a.task_id WHERE t.plan_id=?",
                (plan_id,),
            ).fetchall()
            reconciliations = c.execute(
                "SELECT r.attempt_id, r.disposition, r.actor, r.evidence_ref, "
                "r.note, a.task_id FROM workflow_attempt_reconciliations r "
                "JOIN task_attempts a ON a.id=r.attempt_id WHERE r.plan_id=?",
                (plan_id,),
            ).fetchall()
            events = c.execute(
                "SELECT attempt_id, task_ref, event_type, detail_json FROM workflow_events "
                "WHERE plan_id=? AND attempt_id IS NOT NULL", (plan_id,),
            ).fetchall()
            has_run_request_queue = c.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' "
                "AND name='workflow_run_requests'"
            ).fetchone() is not None
            run_requests = []
            run_request_events = []
            if has_run_request_queue:
                run_requests = c.execute(
                    "SELECT id, status, error FROM workflow_run_requests WHERE plan_id=?",
                    (plan_id,),
                ).fetchall()
                run_request_events = c.execute(
                    "SELECT task_ref, attempt_id, detail_json FROM workflow_events WHERE plan_id=? "
                    "AND event_type='workflow_run_reconciled'",
                    (plan_id,),
                ).fetchall()
            run_request_by_id = {row["id"]: row for row in run_requests}
            run_reconciliation_errors = {
                "provider_effect_reconciled":
                    "operator reconciliation recorded; no automatic replay",
                "durable_provider_result_recovered":
                    "durable provider result recovered; new run required",
            }
            reconciled_request_ids = {
                row["id"] for row in run_requests
                if row["status"] == "incomplete"
                and row["error"] in set(run_reconciliation_errors.values())
            }
            run_reconciliation_event_counts = {}
            mismatched_run_reconciliations = set()
            unknown_run_reconciliations = set()
            for event in run_request_events:
                try:
                    detail = json.loads(event["detail_json"])
                except (TypeError, ValueError):
                    detail = None
                request_id = detail.get("request_id") if isinstance(detail, dict) else None
                if not isinstance(request_id, str) or request_id not in run_request_by_id:
                    unknown_run_reconciliations.add(
                        request_id if isinstance(request_id, str) else "<invalid>"
                    )
                    continue
                run_reconciliation_event_counts[request_id] = (
                    run_reconciliation_event_counts.get(request_id, 0) + 1
                )
                reason = detail.get("reason") if isinstance(detail, dict) else None
                expected_error = run_reconciliation_errors.get(reason)
                expected_detail = {
                    "request_id": request_id,
                    "from_status": "uncertain",
                    "to_status": "incomplete",
                    "reason": reason,
                    "automatic_replay": False,
                }
                request = run_request_by_id[request_id]
                if (
                    expected_error is None
                    or detail != expected_detail
                    or request["status"] != "incomplete"
                    or request["error"] != expected_error
                    or event["task_ref"] is not None
                    or event["attempt_id"] is not None
                ):
                    mismatched_run_reconciliations.add(request_id)
                else:
                    reconciled_request_ids.add(request_id)
            duplicate_run_reconciliations = sorted(
                request_id for request_id, count in run_reconciliation_event_counts.items()
                if count > 1
            )
            missing_or_duplicate_run_reconciliations = sorted(
                request_id for request_id in reconciled_request_ids
                if run_reconciliation_event_counts.get(request_id, 0) != 1
            )
            attempt_by_id = {row["id"]: row["status"] for row in attempts}
            attempt_rows_by_id = {row["id"]: row for row in attempts}
            reconciliation_by_id = {
                row["attempt_id"]: row for row in reconciliations
            }
            claims = {}
            terminal = {}
            terminal_kind = {}
            dispatch = {}
            mismatched_dispatch_identities = set()
            reconciliation_events = {}
            recovery_events = {}
            mismatched_recoveries = set()
            mismatched = set()
            mismatched_reconciliations = set()
            unknown = set()
            unknown_reconciliations = set()
            for event in events:
                attempt_id = event["attempt_id"]
                kind = event["event_type"]
                if attempt_id not in attempt_by_id:
                    unknown.add(attempt_id)
                    continue
                if kind == "task_claimed":
                    claims[attempt_id] = claims.get(attempt_id, 0) + 1
                if kind == "dispatch_started":
                    dispatch[attempt_id] = dispatch.get(attempt_id, 0) + 1
                    try:
                        detail = json.loads(event["detail_json"] or "{}")
                    except (TypeError, ValueError):
                        detail = None
                    if detail not in (
                        {},
                        {"provider_execution_id": attempt_id},
                    ):
                        mismatched_dispatch_identities.add(attempt_id)
                if kind == "workflow_attempt_reconciled":
                    reconciliation_events[attempt_id] = (
                        reconciliation_events.get(attempt_id, 0) + 1
                    )
                    expected = reconciliation_by_id.get(attempt_id)
                    if expected is None:
                        unknown_reconciliations.add(attempt_id)
                    else:
                        try:
                            detail = json.loads(event["detail_json"])
                        except (TypeError, ValueError):
                            detail = None
                        expected_detail = {
                            "disposition": expected["disposition"],
                            "actor_claimed": expected["actor"],
                            "evidence_ref": expected["evidence_ref"],
                            "note": expected["note"],
                        }
                        if (
                            detail != expected_detail
                            or event["task_ref"] != expected["task_id"]
                        ):
                            mismatched_reconciliations.add(attempt_id)
                if kind == "workflow_attempt_recovered":
                    recovery_events[attempt_id] = recovery_events.get(attempt_id, 0) + 1
                    attempt_row = attempt_rows_by_id[attempt_id]
                    try:
                        detail = json.loads(event["detail_json"] or "{}")
                        result = json.loads(attempt_row["result_json"] or "null")
                    except (TypeError, ValueError):
                        detail, result = None, None
                    task = c.execute(
                        "SELECT t.target, t.capability_id, p.digest FROM workflow_tasks t "
                        "JOIN workflow_plans p ON p.id=t.plan_id WHERE t.id=?",
                        (attempt_row["task_id"],),
                    ).fetchone()
                    current_digest = None
                    seal = c.execute(
                        "SELECT job_id, digest FROM workflow_evidence_seals "
                        "WHERE attempt_id=?", (attempt_id,),
                    ).fetchone()
                    if task is not None and isinstance(result, dict):
                        current_digest = _workflow_evidence_digest(
                            c, attempt_id=attempt_id, job_id=attempt_id,
                            target=task["target"], capability_id=task["capability_id"],
                            plan_digest=task["digest"],
                        )
                    expected_tool = (
                        provider_tool_id_for_capability(task["capability_id"])
                        if task is not None else None
                    )
                    provider_job = c.execute(
                        "SELECT j.tool, j.target, j.status, j.exit_code FROM jobs j "
                        "JOIN engine_v2_execution_jobs v2 ON v2.job_id=j.id WHERE j.id=?",
                        (attempt_id,),
                    ).fetchone()
                    provider_exit_code = (
                        provider_job["exit_code"] if provider_job is not None else None
                    )
                    recovered_status = (
                        "succeeded" if isinstance(provider_exit_code, int)
                        and not isinstance(provider_exit_code, bool)
                        and provider_exit_code == 0
                        else "failed" if isinstance(provider_exit_code, int)
                        and not isinstance(provider_exit_code, bool)
                        else None
                    )
                    expected_detail = {
                        "from_status": "uncertain", "to_status": recovered_status,
                        "provider_execution_id": attempt_id,
                        "provider_exit_code": provider_exit_code,
                        "evidence_digest": current_digest,
                        "automatic_replay": False,
                    }
                    legacy_success_detail = {
                        "from_status": "uncertain", "to_status": "succeeded",
                        "provider_execution_id": attempt_id,
                        "evidence_digest": current_digest,
                        "automatic_replay": False,
                    }
                    valid_detail = (
                        detail == expected_detail
                        or (recovered_status == "succeeded"
                            and detail == legacy_success_detail)
                    )
                    valid_effect_state = (
                        result.get("provider_effect_state") == (
                            "completed" if recovered_status == "succeeded"
                            else "completed_with_nonzero_exit"
                        )
                        or (recovered_status == "succeeded"
                            and "provider_effect_state" not in result)
                    ) if isinstance(result, dict) else False
                    if (
                        provider_job is None or provider_job["status"] != "finished"
                        or provider_job["tool"] != expected_tool
                        or provider_job["target"] != (task["target"] if task else None)
                        or recovered_status is None
                        or not valid_detail or current_digest is None
                        or attempt_row["status"] != recovered_status
                        or not isinstance(result, dict)
                        or result.get("job_id") != attempt_id
                        or result.get("tool_id") != expected_tool
                        or result.get("target") != (task["target"] if task else None)
                        or result.get("exit_code") != provider_exit_code
                        or not valid_effect_state
                        or result.get("recovered_from_durable_provider_job") is not True
                        or seal is None or seal["job_id"] != attempt_id
                        or seal["digest"] != current_digest
                        or event["task_ref"] != attempt_row["task_id"]
                    ):
                        mismatched_recoveries.add(attempt_id)
                if kind in (
                    "task_succeeded", "task_failed", "task_cancelled",
                    "task_blocked", "task_uncertain",
                ):
                    terminal[attempt_id] = terminal.get(attempt_id, 0) + 1
                    terminal_kind[attempt_id] = kind
            for attempt_id, kind in terminal_kind.items():
                if kind != "task_" + attempt_by_id[attempt_id] and not (
                    kind == "task_uncertain"
                    and attempt_by_id[attempt_id] in {"succeeded", "failed"}
                    and recovery_events.get(attempt_id, 0) == 1
                ):
                    mismatched.add(attempt_id)
            missing_claims = sorted(
                row["id"] for row in attempts if claims.get(row["id"], 0) != 1
            )
            missing_terminal = sorted(
                row["id"] for row in attempts
                if (terminal.get(row["id"], 0) != 1
                    if row["status"] != "running"
                    else terminal.get(row["id"], 0) != 0)
            )
            duplicate_dispatch = sorted(
                attempt_id for attempt_id, count in dispatch.items() if count > 1
            )
            missing_or_duplicate_reconciliations = sorted(
                attempt_id for attempt_id in reconciliation_by_id
                if reconciliation_events.get(attempt_id, 0) != 1
            )
            uncertain_terminal_ids = {
                event["attempt_id"] for event in events
                if event["event_type"] == "task_uncertain"
            }
            missing_or_duplicate_recoveries = sorted(
                row["id"] for row in attempts
                if (
                    recovery_events.get(row["id"], 0) != 1
                    if row["status"] in {"succeeded", "failed"}
                    and row["id"] in uncertain_terminal_ids
                    else recovery_events.get(row["id"], 0) != 0
                )
            )
            return {
                "plan_id": plan_id, "attempts": len(attempts),
                "missing_or_duplicate_claims": missing_claims,
                "missing_or_duplicate_terminal_events": missing_terminal,
                "mismatched_terminal_events": sorted(mismatched),
                "duplicate_dispatch_events": duplicate_dispatch,
                "mismatched_dispatch_identities":
                    sorted(mismatched_dispatch_identities),
                "unknown_attempt_events": sorted(unknown),
                "missing_or_duplicate_reconciliation_events":
                    missing_or_duplicate_reconciliations,
                "mismatched_reconciliation_events":
                    sorted(mismatched_reconciliations),
                "unknown_reconciliation_events":
                    sorted(unknown_reconciliations),
                "missing_or_duplicate_recovery_events": missing_or_duplicate_recoveries,
                "mismatched_recovery_events": sorted(mismatched_recoveries),
                "duplicate_run_request_reconciliation_events":
                    duplicate_run_reconciliations,
                "missing_or_duplicate_run_request_reconciliation_events":
                    missing_or_duplicate_run_reconciliations,
                "mismatched_run_request_reconciliation_events":
                    sorted(mismatched_run_reconciliations),
                "unknown_run_request_reconciliation_events":
                    sorted(unknown_run_reconciliations),
                "consistent": not (
                    missing_claims or missing_terminal or mismatched
                    or duplicate_dispatch or unknown
                    or mismatched_dispatch_identities
                    or missing_or_duplicate_reconciliations
                    or mismatched_reconciliations
                    or unknown_reconciliations
                    or missing_or_duplicate_recoveries
                    or mismatched_recoveries
                    or duplicate_run_reconciliations
                    or missing_or_duplicate_run_reconciliations
                    or mismatched_run_reconciliations
                    or unknown_run_reconciliations
                ),
            }
        finally:
            if owns_connection:
                c.close()

    def get_workflow_readiness(self, plan_id):
        """Fail-safe operational summary of outstanding reconciliation and controls."""
        c = self._conn()
        try:
            c.execute("BEGIN")
            return self._get_workflow_readiness_tx(c, plan_id)
        finally:
            c.close()

    def _get_workflow_readiness_tx(self, c, plan_id, *, progress=None):
        """Project readiness from the caller's SQLite read snapshot."""
        snapshot = progress or self._get_workflow_progress_tx(c, plan_id)
        reconciliation = self.get_workflow_dispatch_reconciliation(
            plan_id, _connection=c,
        )
        audit = self.get_workflow_audit_integrity(plan_id, _connection=c)
        deadline_row = c.execute(
            "SELECT deadline_at FROM workflow_deadlines WHERE plan_id=?",
            (plan_id,),
        ).fetchone()
        deadline = deadline_row["deadline_at"] if deadline_row else None
        blockers = []
        if not audit["consistent"]:
            blockers.append("workflow_audit_inconsistent")
        if snapshot["counts"].get("uncertain", 0):
            blockers.append("uncertain_task_outcomes")
        if any(item["manual_reconciliation_required"] for item in reconciliation):
            blockers.append("external_effect_reconciliation_required")
        if snapshot["cancellation_requested"]:
            blockers.append("cancellation_requested")
        if deadline is not None and time.time() >= deadline and not snapshot["complete"]:
            blockers.append("workflow_deadline_exceeded")
        if snapshot["attempt_budget_exhausted"] and not snapshot["complete"]:
            blockers.append("attempt_budget_exhausted")
        return {
            "plan_id": plan_id,
            "complete": snapshot["complete"],
            "all_succeeded": snapshot["complete"] and snapshot["total_tasks"] == (
                snapshot["counts"].get("succeeded", 0)
            ),
            "audit_consistent": audit["consistent"],
            "requires_manual_reconciliation": any(
                item["manual_reconciliation_required"] for item in reconciliation
            ),
            "blockers": sorted(set(blockers)),
            "ready_to_report_success": not blockers and snapshot["complete"]
            and snapshot["total_tasks"] == snapshot["counts"].get("succeeded", 0),
        }

    def get_workflow_evidence(self, plan_id, *, limit=100, _connection=None):
        """Link successful workflow attempts to their real persisted tool evidence.

        This is a read-only reporting boundary. Missing, contradictory or
        unfinished tool evidence is surfaced as incomplete, never synthesized.
        """
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        owns_connection = _connection is None
        c = _connection if _connection is not None else self._conn()
        try:
            if owns_connection:
                c.execute("BEGIN")
            plan = c.execute(
                "SELECT mission_id, digest FROM workflow_plans WHERE id=?", (plan_id,),
            ).fetchone()
            if plan is None:
                raise ValueError(f"unknown workflow plan: {plan_id}")
            attempt_count = c.execute(
                "SELECT COUNT(*) AS n FROM task_attempts a "
                "JOIN workflow_tasks t ON t.id=a.task_id WHERE t.plan_id=?",
                (plan_id,),
            ).fetchone()["n"]
            rows = c.execute(
                "SELECT t.task_key, t.target, t.capability_id, a.id AS attempt_id, "
                "a.attempt_no, a.status, a.result_json, a.error, "
                "(SELECT e.detail_json FROM workflow_events e "
                "WHERE e.plan_id=t.plan_id AND e.attempt_id=a.id "
                "AND e.event_type='dispatch_started' LIMIT 1) AS dispatch_detail "
                "FROM task_attempts a JOIN workflow_tasks t ON t.id=a.task_id "
                "WHERE t.plan_id=? ORDER BY a.started_at, a.id LIMIT ?",
                (plan_id, limit),
            ).fetchall()
            truncated = attempt_count > len(rows)
            evidence = []
            for row in rows:
                entry = {
                    "task_key": row["task_key"], "target": row["target"],
                    "capability_id": row["capability_id"],
                    "attempt_id": row["attempt_id"], "attempt_no": row["attempt_no"],
                    "attempt_status": row["status"],
                    "attempt_error_category": _workflow_attempt_error_category(
                        row["status"], row["error"],
                    ),
                    "job_id": None,
                    "coverage_outcomes": [],
                    "evidence_status": "unavailable", "integrity_status": "unsealed",
                    "finding_count": 0, "findings": [],
                }
                try:
                    result = json.loads(row["result_json"] or "null")
                except (TypeError, json.JSONDecodeError):
                    result = None
                try:
                    dispatch_detail = json.loads(row["dispatch_detail"] or "{}")
                except (TypeError, json.JSONDecodeError):
                    dispatch_detail = None
                provider_job_id = (
                    dispatch_detail.get("provider_execution_id")
                    if isinstance(dispatch_detail, dict) else None
                )
                result_job_id = (
                    result.get("job_id") if isinstance(result, dict) else None
                )
                if (
                    isinstance(provider_job_id, str) and provider_job_id
                    and (
                        not isinstance(result_job_id, str)
                        or result_job_id == provider_job_id
                    )
                ):
                    expected_tool_id = provider_tool_id_for_capability(
                        row["capability_id"],
                    )
                    coverage_rows = c.execute(
                        "SELECT tool_id, target, kind, phase FROM coverage "
                        "WHERE job_id=? ORDER BY seq", (provider_job_id,),
                    ).fetchall()
                    known_coverage_kinds = {
                        "scope_blocked", "binary_missing", "timeout",
                    }
                    for coverage in coverage_rows:
                        if (
                            coverage["tool_id"] != expected_tool_id
                            or coverage["target"] != row["target"]
                        ):
                            continue
                        entry["coverage_outcomes"].append({
                            "status": "skipped",
                            "kind": coverage["kind"]
                            if coverage["kind"] in known_coverage_kinds else "other",
                            "phase": "workflow"
                            if coverage["phase"] == "workflow" else "other",
                        })
                recovered_failure = (
                    row["status"] == "failed" and isinstance(result, dict)
                    and result.get("recovered_from_durable_provider_job") is True
                    and result.get("provider_effect_state") == "completed_with_nonzero_exit"
                )
                if row["status"] != "succeeded" and not recovered_failure:
                    entry["evidence_status"] = "not_successful"
                else:
                    job_id = result.get("job_id") if isinstance(result, dict) else None
                    if isinstance(job_id, str) and job_id:
                        job = c.execute(
                            "SELECT id, target, status, exit_code FROM jobs WHERE id=?",
                            (job_id,),
                        ).fetchone()
                        entry["job_id"] = job_id
                        if (
                            job is not None and job["target"] == row["target"]
                            and job["status"] == "finished"
                            and job["exit_code"] == result.get("exit_code", 0)
                            and (
                                (row["status"] == "succeeded" and job["exit_code"] == 0)
                                or (recovered_failure and job["exit_code"] != 0)
                            )
                        ):
                            if recovered_failure:
                                entry["provider_effect_state"] = "completed_with_nonzero_exit"
                                entry["provider_exit_code"] = job["exit_code"]
                            findings = c.execute(
                                "SELECT seq, kind, severity, source, raw_line, "
                                "verification_status, verification_reason, data_json "
                                "FROM findings WHERE job_id=? ORDER BY seq", (job_id,),
                            ).fetchall()
                            report_findings = []
                            for finding in findings:
                                item = dict(finding)
                                raw_data_json = item.pop("data_json", None)
                                try:
                                    finding_data = json.loads(raw_data_json or "{}")
                                except (TypeError, json.JSONDecodeError):
                                    finding_data = None
                                if isinstance(finding_data, dict):
                                    source_job_id = finding_data.get("source_job_id")
                                    source_seq = finding_data.get("source_finding_seq")
                                    if (
                                        isinstance(source_job_id, str) and source_job_id
                                        and type(source_seq) is int and source_seq >= 0
                                    ):
                                        item["source_observation"] = {
                                            "job_id": source_job_id,
                                            "finding_seq": source_seq,
                                        }
                                report_findings.append(item)
                            entry["findings"] = report_findings
                            entry["finding_count"] = len(findings)
                            entry["evidence_status"] = "recorded"
                            seal = c.execute(
                                "SELECT job_id, digest FROM workflow_evidence_seals "
                                "WHERE attempt_id=?", (row["attempt_id"],),
                            ).fetchone()
                            if seal is not None:
                                current = _workflow_evidence_digest(
                                    c, attempt_id=row["attempt_id"], job_id=job_id,
                                    target=row["target"], capability_id=row["capability_id"],
                                    plan_digest=plan["digest"],
                                )
                                entry["integrity_status"] = (
                                    "verified" if seal["job_id"] == job_id
                                    and current == seal["digest"] else "changed"
                                )
                                if entry["integrity_status"] == "changed":
                                    entry["evidence_status"] = "integrity_mismatch"
                                    entry["findings"] = []
                                    entry["finding_count"] = 0
                        else:
                            entry["evidence_status"] = "job_not_verified"
                evidence.append(entry)
            return {
                "plan_id": plan_id, "mission_id": plan["mission_id"],
                "plan_digest": plan["digest"],
                "attempt_count": attempt_count,
                "returned_attempt_count": len(evidence),
                "truncated": truncated,
                "attempts": evidence,
                "all_evidence_recorded": bool(evidence) and not truncated
                and len(evidence) == attempt_count and all(
                    item["evidence_status"] == "recorded" for item in evidence
                ),
                "all_evidence_integrity_verified": bool(evidence) and not truncated
                and len(evidence) == attempt_count and all(
                    item["integrity_status"] == "verified" for item in evidence
                ),
            }
        finally:
            if owns_connection:
                c.close()

    def get_workflow_report_snapshot(self, plan_id, *, limit=100):
        """Read every plan-report projection from one SQLite read snapshot."""
        c = self._conn()
        try:
            c.execute("BEGIN")
            evidence = self.get_workflow_evidence(
                plan_id, limit=limit, _connection=c,
            )
            progress = self._get_workflow_progress_tx(c, plan_id)
            readiness = self._get_workflow_readiness_tx(
                c, plan_id, progress=progress,
            )
            tasks = self.list_workflow_tasks(plan_id, _connection=c)
            plan = self.get_workflow_plan(plan_id, _connection=c)
            if plan is None:
                raise ValueError(f"unknown workflow plan: {plan_id}")
            return {
                "evidence": evidence,
                "progress": progress,
                "readiness": readiness,
                "tasks": tasks,
                "plan": plan["plan"],
            }
        finally:
            c.close()

    def has_valid_workflow_evidence_seal(self, job_id):
        """Require source findings to belong to an intact terminal V2 attempt."""
        c = self._conn()
        try:
            c.execute("BEGIN")
            rows = c.execute(
                "SELECT s.attempt_id, s.digest, a.status, a.result_json, "
                "t.target, t.capability_id, p.digest AS plan_digest "
                "FROM workflow_evidence_seals s "
                "JOIN task_attempts a ON a.id=s.attempt_id "
                "JOIN workflow_tasks t ON t.id=a.task_id "
                "JOIN workflow_plans p ON p.id=t.plan_id "
                "WHERE s.job_id=? AND a.status IN ('succeeded', 'failed')",
                (job_id,),
            ).fetchall()
            for row in rows:
                try:
                    result = json.loads(row["result_json"] or "null")
                except (TypeError, json.JSONDecodeError):
                    result = None
                if not isinstance(result, dict) or result.get("job_id") != job_id:
                    continue
                provider = c.execute(
                    "SELECT status, exit_code FROM jobs WHERE id=?", (job_id,),
                ).fetchone()
                if provider is None or provider["status"] != "finished":
                    continue
                if row["status"] == "succeeded":
                    outcome_matches = provider["exit_code"] == 0
                else:
                    outcome_matches = (
                        result.get("recovered_from_durable_provider_job") is True
                        and result.get("provider_effect_state") == "completed_with_nonzero_exit"
                        and isinstance(provider["exit_code"], int)
                        and not isinstance(provider["exit_code"], bool)
                        and provider["exit_code"] != 0
                        and result.get("exit_code") == provider["exit_code"]
                    )
                if not outcome_matches:
                    continue
                if _workflow_evidence_digest(
                    c, attempt_id=row["attempt_id"], job_id=job_id,
                    target=row["target"], capability_id=row["capability_id"],
                    plan_digest=row["plan_digest"],
                ) == row["digest"]:
                    return True
            return False
        finally:
            c.close()

    def get_workflow_evidence_seal_status(self, job_id):
        """Return seal metadata and tamper-evident validity for a job."""
        c = self._conn()
        try:
            c.execute("BEGIN")
            row = c.execute(
                "SELECT s.attempt_id, s.digest, s.sealed_at, a.status, a.result_json, "
                "t.target, t.capability_id, p.digest AS plan_digest "
                "FROM workflow_evidence_seals s "
                "JOIN task_attempts a ON a.id=s.attempt_id "
                "JOIN workflow_tasks t ON t.id=a.task_id "
                "JOIN workflow_plans p ON p.id=t.plan_id "
                "WHERE s.job_id=?",
                (job_id,),
            ).fetchone()
            if row is None:
                return {
                    "sealed": False,
                    "verified": False,
                    "status": "unsealed",
                    "expected_digest": None,
                    "calculated_digest": None,
                    "sealed_at": None,
                }
            expected_digest = row["digest"]
            current_digest = _workflow_evidence_digest(
                c, attempt_id=row["attempt_id"], job_id=job_id,
                target=row["target"], capability_id=row["capability_id"],
                plan_digest=row["plan_digest"],
            )
            is_valid = bool(current_digest and current_digest == expected_digest)
            status = "verified" if is_valid else "tampered"
            return {
                "sealed": True,
                "verified": is_valid,
                "status": status,
                "expected_digest": expected_digest,
                "calculated_digest": current_digest,
                "sealed_at": row["sealed_at"],
            }
        finally:
            c.close()

    def get_workflow_resource_summary(self, plan_id):
        """Durable, evidence-based utilization; no invented CPU or provider costs."""
        c = self._conn()
        try:
            if c.execute("SELECT 1 FROM workflow_plans WHERE id=?", (plan_id,)).fetchone() is None:
                raise ValueError(f"unknown workflow plan: {plan_id}")
            row = c.execute(
                "SELECT COUNT(*) AS attempts, "
                "COALESCE(SUM(CASE WHEN a.status='running' THEN 1 ELSE 0 END), 0) AS active, "
                "COALESCE(SUM(CASE WHEN a.finished_at IS NOT NULL "
                "THEN MAX(0, a.finished_at-a.started_at) ELSE 0 END), 0) AS elapsed_s "
                "FROM task_attempts a JOIN workflow_tasks t ON t.id=a.task_id "
                "WHERE t.plan_id=?", (plan_id,),
            ).fetchone()
            return {
                "plan_id": plan_id, "attempts": row["attempts"],
                "active_attempts": row["active"],
                "completed_attempt_wall_seconds": row["elapsed_s"],
                "cpu_seconds": None, "memory_peak_bytes": None, "cost_usd": None,
                "cost_accounting_available": False,
            }
        finally:
            c.close()

    def get_workflow_progress(self, plan_id):
        """Return a durable, consistent lifecycle snapshot from SQLite.

        A cancellation request does not imply that already dispatched actions
        have stopped. Those attempts remain visible in running or uncertain.
        """
        c = self._conn()
        try:
            c.execute("BEGIN")
            return self._get_workflow_progress_tx(c, plan_id)
        finally:
            c.close()

    @staticmethod
    def _get_workflow_progress_tx(c, plan_id):
        """Read workflow progress using a caller-owned SQLite transaction."""
        plan = c.execute(
            "SELECT mission_id, status FROM workflow_plans WHERE id=?", (plan_id,)
        ).fetchone()
        if plan is None:
            raise ValueError(f"unknown workflow plan: {plan_id}")
        rows = c.execute(
            "SELECT status, COUNT(*) AS n FROM workflow_tasks "
            "WHERE plan_id=? GROUP BY status", (plan_id,),
        ).fetchall()
        attempts = c.execute(
            "SELECT COUNT(*) AS n FROM task_attempts a "
            "JOIN workflow_tasks t ON t.id=a.task_id "
            "WHERE t.plan_id=?", (plan_id,),
        ).fetchone()["n"]
        usage = c.execute(
            "SELECT COUNT(*) AS total, "
            "COALESCE(SUM(CASE WHEN a.status='running' THEN 1 ELSE 0 END), 0) AS active "
            "FROM task_attempts a JOIN workflow_tasks t ON t.id=a.task_id "
            "WHERE t.plan_id=?", (plan_id,),
        ).fetchone()
        limits = c.execute(
            "SELECT max_total_attempts, max_concurrency FROM workflow_limits WHERE plan_id=?",
            (plan_id,),
        ).fetchone()
        budget = limits["max_total_attempts"] if limits else 100
        concurrency = limits["max_concurrency"] if limits else 4
        counts = {row["status"]: row["n"] for row in rows}
        total = sum(counts.values())
        # A failed task may still be retryable; without the caller's retry
        # policy persisted here it must never count as verified complete.
        terminal = sum(counts.get(status, 0) for status in (
            "succeeded", "blocked", "cancelled", "uncertain",
        ))
        return {
            "plan_id": plan_id,
            "mission_id": plan["mission_id"],
            "status": plan["status"],
            "cancellation_requested": plan["status"] == "cancel_requested",
            "total_tasks": total,
            "terminal_tasks": terminal,
            "attempts": attempts,
            "active_attempts": usage["active"],
            "remaining_attempt_budget": max(0, budget - usage["total"]),
            "max_total_attempts": budget,
            "max_concurrency": concurrency,
            "attempt_budget_exhausted": usage["total"] >= budget,
            "counts": counts,
            "complete": terminal == total,
        }

    def reconcile_workflow_plan(self, plan_id, *, stale_after_s=60.0):
        """Conservatively reconcile only expired attempts belonging to a plan.

        Active leases are not stolen; uncertain external effects are not replayed.
        """
        if not isinstance(stale_after_s, (int, float)) or not 0 < stale_after_s < float("inf"):
            raise ValueError("stale_after_s must be positive and finite")
        now = time.time()
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                if c.execute("SELECT 1 FROM workflow_plans WHERE id=?", (plan_id,)).fetchone() is None:
                    raise ValueError(f"unknown workflow plan: {plan_id}")
                rows = c.execute(
                    "SELECT a.id, a.task_id FROM task_attempts a "
                    "JOIN workflow_tasks t ON t.id=a.task_id "
                    "WHERE t.plan_id=? AND a.status='running' "
                    "AND COALESCE(a.heartbeat_at,a.started_at) < ?",
                    (plan_id, now - stale_after_s),
                ).fetchall()
                for row in rows:
                    error = "stale worker lease; external outcome uncertain"
                    c.execute(
                        "UPDATE task_attempts SET status='uncertain', finished_at=?, error=? "
                        "WHERE id=? AND status='running'", (now, error, row["id"]),
                    )
                    c.execute(
                        "UPDATE workflow_tasks SET status='uncertain', error=?, "
                        "active_attempt_id=NULL, updated_at=? "
                        "WHERE id=? AND status='running' AND active_attempt_id=?",
                        (error, now, row["task_id"], row["id"]),
                    )
                    c.execute(
                        "INSERT INTO workflow_events "
                        "(plan_id, task_ref, attempt_id, event_type, detail_json, at) "
                        "VALUES (?, ?, ?, 'task_uncertain', ?, ?)",
                        (plan_id, row["task_id"], row["id"],
                         json.dumps({"reason": "expired_lease"}), now),
                    )
                c.execute("COMMIT")
                return len(rows)
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    @staticmethod
    def _audit_mission_execution_change(c, mission_id, event_type, detail):
        """Record mission-wide policy changes in every affected plan's audit feed."""
        now = time.time()
        plans = c.execute(
            "SELECT id FROM workflow_plans WHERE mission_id=?", (mission_id,),
        ).fetchall()
        for plan in plans:
            c.execute(
                "INSERT INTO workflow_events (plan_id, event_type, detail_json, at) "
                "VALUES (?, ?, ?, ?)",
                (plan["id"], event_type, json.dumps(detail, sort_keys=True), now),
            )

    def set_mission_cost_limit(self, mission_id, *, max_cost_microusd):
        """Set a non-relaxable cap on accounted USD micros for future claims."""
        if (
            isinstance(max_cost_microusd, bool) or not isinstance(max_cost_microusd, int)
            or max_cost_microusd < 0
        ):
            raise ValueError("max_cost_microusd must be a nonnegative integer")
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                if c.execute("SELECT 1 FROM missions WHERE id=?", (mission_id,)).fetchone() is None:
                    raise ValueError(f"unknown mission: {mission_id}")
                old = c.execute(
                    "SELECT max_cost_microusd FROM mission_cost_limits WHERE mission_id=?",
                    (mission_id,),
                ).fetchone()
                if old is not None and max_cost_microusd > old["max_cost_microusd"]:
                    raise ValueError("mission cost cap cannot be relaxed")
                c.execute(
                    "INSERT INTO mission_cost_limits (mission_id, max_cost_microusd) VALUES (?, ?) "
                    "ON CONFLICT(mission_id) DO UPDATE SET max_cost_microusd=excluded.max_cost_microusd",
                    (mission_id, max_cost_microusd),
                )
                if old is None or old["max_cost_microusd"] != max_cost_microusd:
                    self._audit_mission_execution_change(
                        c, mission_id, "mission_cost_limit_set",
                        {"max_cost_microusd": max_cost_microusd},
                    )
                c.execute("COMMIT")
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def record_workflow_attempt_cost(self, attempt_id, *, cost_microusd, source):
        """Record provider-reported cost once, without guessing or overwriting it."""
        if (
            isinstance(cost_microusd, bool) or not isinstance(cost_microusd, int)
            or cost_microusd < 0
        ):
            raise ValueError("cost_microusd must be a nonnegative integer")
        if not isinstance(source, str) or not source.strip() or len(source.strip()) > 128:
            raise ValueError("source must identify the provider cost evidence")
        source = source.strip()
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                row = c.execute(
                    "SELECT t.plan_id, a.status FROM task_attempts a "
                    "JOIN workflow_tasks t ON t.id=a.task_id WHERE a.id=?", (attempt_id,),
                ).fetchone()
                if row is None:
                    raise ValueError("unknown workflow attempt")
                if row["status"] == "running":
                    raise ValueError("cannot finalize cost for running attempt")
                prior = c.execute(
                    "SELECT cost_microusd, source FROM workflow_attempt_costs WHERE attempt_id=?",
                    (attempt_id,),
                ).fetchone()
                if prior is not None:
                    if prior["cost_microusd"] != cost_microusd or prior["source"] != source:
                        raise ValueError("conflicting attempt cost; corrections require audit reconciliation")
                else:
                    c.execute(
                        "INSERT INTO workflow_attempt_costs "
                        "(attempt_id, cost_microusd, source, recorded_at) VALUES (?, ?, ?, ?)",
                        (attempt_id, cost_microusd, source, time.time()),
                    )
                    c.execute(
                        "INSERT INTO workflow_events "
                        "(plan_id, attempt_id, event_type, detail_json, at) "
                        "VALUES (?, ?, 'cost_recorded', ?, ?)",
                        (row["plan_id"], attempt_id, json.dumps({
                            "cost_microusd": cost_microusd, "source": source,
                        }), time.time()),
                    )
                c.execute("COMMIT")
                return cost_microusd
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def get_mission_cost_summary(self, mission_id):
        c = self._conn()
        try:
            if c.execute("SELECT 1 FROM missions WHERE id=?", (mission_id,)).fetchone() is None:
                raise ValueError(f"unknown mission: {mission_id}")
            cap = c.execute(
                "SELECT max_cost_microusd FROM mission_cost_limits WHERE mission_id=?",
                (mission_id,),
            ).fetchone()
            usage = c.execute(
                "SELECT COALESCE(SUM(cost.cost_microusd), 0) AS spent, COUNT(cost.attempt_id) AS reported "
                "FROM workflow_attempt_costs cost JOIN task_attempts a ON a.id=cost.attempt_id "
                "JOIN workflow_tasks t ON t.id=a.task_id "
                "JOIN workflow_plans p ON p.id=t.plan_id WHERE p.mission_id=?",
                (mission_id,),
            ).fetchone()
            unreported = c.execute(
                "SELECT COUNT(*) AS n FROM task_attempts a "
                "JOIN workflow_tasks t ON t.id=a.task_id "
                "JOIN workflow_plans p ON p.id=t.plan_id "
                "LEFT JOIN workflow_attempt_costs cost ON cost.attempt_id=a.id "
                "WHERE p.mission_id=? AND cost.attempt_id IS NULL", (mission_id,),
            ).fetchone()["n"]
            return {
                "mission_id": mission_id,
                "cap_microusd": cap["max_cost_microusd"] if cap else None,
                "accounted_cost_microusd": usage["spent"],
                "reported_attempts": usage["reported"],
                "unreported_attempts": unreported,
                "exhausted": cap is not None and usage["spent"] >= cap["max_cost_microusd"],
                "pre_dispatch_cost_reservations_available": False,
                "full_cost_coverage": unreported == 0,
            }
        finally:
            c.close()

    def _mission_cost_allows_claim(self, c, plan_id):
        cap = c.execute(
            "SELECT l.max_cost_microusd FROM mission_cost_limits l "
            "JOIN workflow_plans p ON p.mission_id=l.mission_id WHERE p.id=?", (plan_id,),
        ).fetchone()
        if cap is None:
            return True
        spent = c.execute(
            "SELECT COALESCE(SUM(cost.cost_microusd), 0) AS n "
            "FROM workflow_attempt_costs cost JOIN task_attempts a ON a.id=cost.attempt_id "
            "JOIN workflow_tasks t ON t.id=a.task_id "
            "JOIN workflow_plans p ON p.id=t.plan_id "
            "WHERE p.mission_id=(SELECT mission_id FROM workflow_plans WHERE id=?)",
            (plan_id,),
        ).fetchone()["n"]
        # Missing cost evidence means a hard upper bound cannot be guaranteed.
        # Fail closed until every completed attempt has an explicit cost report.
        missing = c.execute(
            "SELECT COUNT(*) AS n FROM task_attempts a "
            "JOIN workflow_tasks t ON t.id=a.task_id "
            "JOIN workflow_plans p ON p.id=t.plan_id "
            "LEFT JOIN workflow_attempt_costs cost ON cost.attempt_id=a.id "
            "WHERE p.mission_id=(SELECT mission_id FROM workflow_plans WHERE id=?) "
            "AND a.status!='running' AND cost.attempt_id IS NULL",
            (plan_id,),
        ).fetchone()["n"]
        return spent < cap["max_cost_microusd"] and missing == 0

    def set_mission_deadline(self, mission_id, *, deadline_at):
        """A durable, mission-scoped cutoff that cannot be extended."""
        import math

        if (
            isinstance(deadline_at, bool)
            or not isinstance(deadline_at, (int, float))
            or not math.isfinite(deadline_at) or deadline_at <= 0
        ):
            raise ValueError("mission deadline_at must be a finite positive unix timestamp")
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                if c.execute("SELECT 1 FROM missions WHERE id=?", (mission_id,)).fetchone() is None:
                    raise ValueError(f"unknown mission: {mission_id}")
                old = c.execute(
                    "SELECT deadline_at FROM mission_deadlines WHERE mission_id=?", (mission_id,),
                ).fetchone()
                if old is not None and deadline_at > old["deadline_at"]:
                    raise ValueError("mission deadline cannot be extended")
                c.execute(
                    "INSERT INTO mission_deadlines (mission_id, deadline_at) VALUES (?, ?) "
                    "ON CONFLICT(mission_id) DO UPDATE SET deadline_at=excluded.deadline_at",
                    (mission_id, deadline_at),
                )
                if old is None or old["deadline_at"] != deadline_at:
                    self._audit_mission_execution_change(
                        c, mission_id, "mission_deadline_set",
                        {"deadline_at": deadline_at},
                    )
                c.execute("COMMIT")
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def get_mission_deadline(self, mission_id):
        c = self._conn()
        try:
            if c.execute("SELECT 1 FROM missions WHERE id=?", (mission_id,)).fetchone() is None:
                raise ValueError(f"unknown mission: {mission_id}")
            row = c.execute(
                "SELECT deadline_at FROM mission_deadlines WHERE mission_id=?",
                (mission_id,),
            ).fetchone()
            return row["deadline_at"] if row else None
        finally:
            c.close()

    def _mission_deadline_allows_dispatch(self, c, plan_id, now):
        row = c.execute(
            "SELECT d.deadline_at FROM mission_deadlines d "
            "JOIN workflow_plans p ON p.mission_id=d.mission_id WHERE p.id=?",
            (plan_id,),
        ).fetchone()
        return row is None or now < row["deadline_at"]

    def set_mission_execution_limits(self, mission_id, *, max_total_attempts, max_concurrency):
        """Tighten cumulative and concurrent budgets across every plan of a mission."""
        if any(
            isinstance(value, bool) or not isinstance(value, int) or value < 1
            for value in (max_total_attempts, max_concurrency)
        ):
            raise ValueError("mission limits must be positive integers")
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                if c.execute("SELECT 1 FROM missions WHERE id=?", (mission_id,)).fetchone() is None:
                    raise ValueError(f"unknown mission: {mission_id}")
                old = c.execute(
                    "SELECT max_total_attempts, max_concurrency FROM mission_execution_limits "
                    "WHERE mission_id=?", (mission_id,),
                ).fetchone()
                if old is not None and (
                    max_total_attempts > old["max_total_attempts"]
                    or max_concurrency > old["max_concurrency"]
                ):
                    raise ValueError("mission limits cannot be relaxed")
                c.execute(
                    "INSERT INTO mission_execution_limits "
                    "(mission_id, max_total_attempts, max_concurrency) VALUES (?, ?, ?) "
                    "ON CONFLICT(mission_id) DO UPDATE SET "
                    "max_total_attempts=excluded.max_total_attempts, "
                    "max_concurrency=excluded.max_concurrency",
                    (mission_id, max_total_attempts, max_concurrency),
                )
                if old is None or (
                    old["max_total_attempts"] != max_total_attempts
                    or old["max_concurrency"] != max_concurrency
                ):
                    self._audit_mission_execution_change(
                        c, mission_id, "mission_execution_limits_set",
                        {"max_total_attempts": max_total_attempts,
                         "max_concurrency": max_concurrency},
                    )
                c.execute("COMMIT")
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def get_mission_execution_limits(self, mission_id):
        """Return configured mission caps and measured across-plan usage."""
        c = self._conn()
        try:
            if c.execute("SELECT 1 FROM missions WHERE id=?", (mission_id,)).fetchone() is None:
                raise ValueError(f"unknown mission: {mission_id}")
            limits = c.execute(
                "SELECT max_total_attempts, max_concurrency FROM mission_execution_limits "
                "WHERE mission_id=?", (mission_id,),
            ).fetchone()
            usage = c.execute(
                "SELECT COUNT(*) AS attempts, "
                "COALESCE(SUM(CASE WHEN a.status='running' THEN 1 ELSE 0 END), 0) AS active "
                "FROM task_attempts a JOIN workflow_tasks t ON t.id=a.task_id "
                "JOIN workflow_plans p ON p.id=t.plan_id WHERE p.mission_id=?",
                (mission_id,),
            ).fetchone()
            deadline = c.execute(
                "SELECT deadline_at FROM mission_deadlines WHERE mission_id=?", (mission_id,),
            ).fetchone()
            runtime = self._mission_runtime_usage(c, mission_id, now=time.time())
            return {
                "mission_id": mission_id,
                "deadline_at": deadline["deadline_at"] if deadline else None,
                "deadline_exceeded": bool(deadline and time.time() >= deadline["deadline_at"]),
                "max_total_attempts": limits["max_total_attempts"] if limits else None,
                "max_concurrency": limits["max_concurrency"] if limits else None,
                "max_runtime_s": runtime["max_runtime_s"],
                "runtime_s": runtime["runtime_s"],
                "runtime_budget_exhausted": runtime["runtime_budget_exhausted"],
                "attempts": usage["attempts"], "active_attempts": usage["active"],
                "enforced": limits is not None or runtime["max_runtime_s"] is not None,
            }
        finally:
            c.close()

    @staticmethod
    def _mission_runtime_usage(c, mission_id, *, now=None):
        """Measure elapsed attempt wall time across every plan in a mission."""
        now = time.time() if now is None else now
        row = c.execute(
            "SELECT COALESCE(SUM(CASE "
            "WHEN a.finished_at IS NOT NULL THEN MAX(0, a.finished_at-a.started_at) "
            "WHEN a.status='running' THEN MAX(0, ?-a.started_at) ELSE 0 END), 0) AS runtime_s "
            "FROM task_attempts a JOIN workflow_tasks t ON t.id=a.task_id "
            "JOIN workflow_plans p ON p.id=t.plan_id WHERE p.mission_id=?",
            (now, mission_id),
        ).fetchone()
        limit = c.execute(
            "SELECT max_runtime_s FROM mission_runtime_limits WHERE mission_id=?",
            (mission_id,),
        ).fetchone()
        runtime_s = float(row["runtime_s"] or 0.0)
        max_runtime_s = float(limit["max_runtime_s"]) if limit else None
        return {
            "runtime_s": runtime_s,
            "max_runtime_s": max_runtime_s,
            "runtime_budget_exhausted": max_runtime_s is not None and runtime_s >= max_runtime_s,
        }

    def set_mission_runtime_limit(self, mission_id, *, max_runtime_s):
        """Set a durable cumulative wall-time cap; later changes may only tighten it."""
        import math

        if (isinstance(max_runtime_s, bool) or not isinstance(max_runtime_s, (int, float))
                or not math.isfinite(max_runtime_s) or max_runtime_s <= 0):
            raise ValueError("mission max_runtime_s must be finite and positive")
        max_runtime_s = float(max_runtime_s)
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                if c.execute("SELECT 1 FROM missions WHERE id=?", (mission_id,)).fetchone() is None:
                    raise ValueError(f"unknown mission: {mission_id}")
                old = c.execute(
                    "SELECT max_runtime_s FROM mission_runtime_limits WHERE mission_id=?",
                    (mission_id,),
                ).fetchone()
                if old is not None and max_runtime_s > old["max_runtime_s"]:
                    raise ValueError("mission runtime limit cannot be relaxed")
                if old is None or max_runtime_s != old["max_runtime_s"]:
                    c.execute(
                        "INSERT INTO mission_runtime_limits (mission_id,max_runtime_s) "
                        "VALUES (?,?) ON CONFLICT(mission_id) DO UPDATE SET "
                        "max_runtime_s=excluded.max_runtime_s",
                        (mission_id, max_runtime_s),
                    )
                    self._audit_mission_execution_change(
                        c, mission_id, "mission_runtime_limit_set",
                        {"max_runtime_s": max_runtime_s},
                    )
                c.execute("COMMIT")
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def get_mission_runtime_limit(self, mission_id):
        """Return the cap and live measured usage for the mission."""
        c = self._conn()
        try:
            if c.execute("SELECT 1 FROM missions WHERE id=?", (mission_id,)).fetchone() is None:
                raise ValueError(f"unknown mission: {mission_id}")
            return {"mission_id": mission_id, **self._mission_runtime_usage(c, mission_id)}
        finally:
            c.close()

    def _mission_runtime_allows_claim(self, c, plan_id, *, now=None):
        mission = c.execute(
            "SELECT mission_id FROM workflow_plans WHERE id=?", (plan_id,),
        ).fetchone()
        if mission is None:
            return False
        usage = self._mission_runtime_usage(c, mission["mission_id"], now=now)
        return not usage["runtime_budget_exhausted"]

    def _mission_budget_available(self, c, plan_id):
        """Call inside BEGIN IMMEDIATE; serializes claims from different workers."""
        limits = c.execute(
            "SELECT l.max_total_attempts, l.max_concurrency FROM mission_execution_limits l "
            "JOIN workflow_plans p ON p.mission_id=l.mission_id WHERE p.id=?",
            (plan_id,),
        ).fetchone()
        if limits is None:
            return True
        usage = c.execute(
            "SELECT COUNT(*) AS attempts, "
            "COALESCE(SUM(CASE WHEN a.status='running' THEN 1 ELSE 0 END), 0) AS active "
            "FROM task_attempts a JOIN workflow_tasks t ON t.id=a.task_id "
            "JOIN workflow_plans p ON p.id=t.plan_id "
            "WHERE p.mission_id=(SELECT mission_id FROM workflow_plans WHERE id=?)",
            (plan_id,),
        ).fetchone()
        return (
            usage["attempts"] < limits["max_total_attempts"]
            and usage["active"] < limits["max_concurrency"]
        )

    def _execution_limits_allow_dispatch(self, c, plan_id):
        """Recheck tightened plan and mission caps after claim, before effects.

        The current running attempt is already counted, so equality is allowed.
        New claims use strict less-than comparisons instead.
        """
        limits = c.execute(
            "SELECT max_total_attempts, max_concurrency FROM workflow_limits "
            "WHERE plan_id=?", (plan_id,),
        ).fetchone()
        usage = c.execute(
            "SELECT COUNT(*) AS attempts, "
            "COALESCE(SUM(CASE WHEN a.status='running' THEN 1 ELSE 0 END), 0) AS active "
            "FROM task_attempts a JOIN workflow_tasks t ON t.id=a.task_id "
            "WHERE t.plan_id=?", (plan_id,),
        ).fetchone()
        if usage["attempts"] > (limits["max_total_attempts"] if limits else 100):
            return False
        if usage["active"] > (limits["max_concurrency"] if limits else 4):
            return False
        mission_limits = c.execute(
            "SELECT l.max_total_attempts, l.max_concurrency "
            "FROM mission_execution_limits l JOIN workflow_plans p "
            "ON p.mission_id=l.mission_id WHERE p.id=?", (plan_id,),
        ).fetchone()
        if mission_limits is not None:
            mission_usage = c.execute(
                "SELECT COUNT(*) AS attempts, "
                "COALESCE(SUM(CASE WHEN a.status='running' THEN 1 ELSE 0 END), 0) AS active "
                "FROM task_attempts a JOIN workflow_tasks t ON t.id=a.task_id "
                "JOIN workflow_plans p ON p.id=t.plan_id "
                "WHERE p.mission_id=(SELECT mission_id FROM workflow_plans WHERE id=?)",
                (plan_id,),
            ).fetchone()
            if (
                mission_usage["attempts"] > mission_limits["max_total_attempts"]
                or mission_usage["active"] > mission_limits["max_concurrency"]
            ):
                return False
        if not self._mission_runtime_allows_claim(c, plan_id):
            return False
        return self._mission_cost_allows_claim(c, plan_id)

    def get_workflow_limits(self, plan_id):
        """Return effective backend limits, including defaults for old plans."""
        c = self._conn()
        try:
            if c.execute("SELECT 1 FROM workflow_plans WHERE id=?", (plan_id,)).fetchone() is None:
                raise ValueError(f"unknown workflow plan: {plan_id}")
            row = c.execute(
                "SELECT max_total_attempts, max_concurrency FROM workflow_limits "
                "WHERE plan_id=?", (plan_id,),
            ).fetchone()
            return {
                "max_total_attempts": row["max_total_attempts"] if row else 100,
                "max_concurrency": row["max_concurrency"] if row else 4,
            }
        finally:
            c.close()

    def mark_workflow_dispatch_started(
        self, plan_id, attempt_id, *, provider_execution_id=None,
        approval_required=False,
    ):
        """Atomically record dispatch intent or reject a cancelled/stale attempt.

        The recorded event makes crash recovery distinguish pre-dispatch claims
        from attempts that may have produced external side effects. Required
        approval is rechecked here so revocation serializes before or after the
        dispatch commitment, never in an unprotected gap before it.
        """
        if type(approval_required) is not bool:
            raise ValueError("approval requirement must be boolean")
        now = time.time()
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                row = c.execute(
                    "SELECT a.task_id, t.task_key, a.status AS attempt_status, "
                    "t.status AS task_status, t.active_attempt_id, p.status AS plan_status "
                    "FROM task_attempts a "
                    "JOIN workflow_tasks t ON t.id=a.task_id "
                    "JOIN workflow_plans p ON p.id=t.plan_id "
                    "WHERE a.id=? AND t.plan_id=?", (attempt_id, plan_id),
                ).fetchone()
                self._verify_workflow_plan_integrity_tx(c, plan_id)
                if row is None or row["attempt_status"] != "running" or (
                    row["task_status"] != "running" or row["active_attempt_id"] != attempt_id
                ):
                    raise ValueError("stale workflow dispatch attempt")
                if row["plan_status"] == "cancel_requested":
                    c.execute("COMMIT")
                    return False
                if approval_required and not self.has_valid_workflow_approval(
                    plan_id, row["task_key"], _connection=c,
                ):
                    c.execute("COMMIT")
                    return False
                deadline = c.execute(
                    "SELECT deadline_at FROM workflow_deadlines WHERE plan_id=?", (plan_id,),
                ).fetchone()
                if (
                    (deadline is not None and now >= deadline["deadline_at"])
                    or not self._mission_deadline_allows_dispatch(c, plan_id, now)
                    or not self._execution_limits_allow_dispatch(c, plan_id)
                ):
                    c.execute("COMMIT")
                    return False
                previous = c.execute(
                    "SELECT 1 FROM workflow_events "
                    "WHERE plan_id=? AND attempt_id=? AND event_type='dispatch_started'",
                    (plan_id, attempt_id),
                ).fetchone()
                if previous is not None:
                    raise ValueError("workflow dispatch already recorded")
                detail = {}
                if provider_execution_id is not None:
                    if (
                        not isinstance(provider_execution_id, str)
                        or provider_execution_id != attempt_id
                    ):
                        raise ValueError("provider execution identity must match the attempt")
                    detail["provider_execution_id"] = provider_execution_id
                c.execute(
                    "INSERT INTO workflow_events "
                    "(plan_id, task_ref, attempt_id, event_type, detail_json, at) "
                    "VALUES (?, ?, ?, 'dispatch_started', ?, ?)",
                    (plan_id, row["task_id"], attempt_id,
                     json.dumps(detail, sort_keys=True), now),
                )
                c.execute("COMMIT")
                return True
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def workflow_cancellation_requested(self, plan_id):
        """Read the durable stop-intent barrier for an execution boundary."""
        c = self._conn()
        try:
            row = c.execute(
                "SELECT status FROM workflow_plans WHERE id=?", (plan_id,)
            ).fetchone()
            if row is None:
                raise ValueError(f"unknown workflow plan: {plan_id}")
            return row["status"] == "cancel_requested"
        finally:
            c.close()

    def workflow_execution_stop_reason(self, plan_id):
        """Return the durable plan/runtime reason that should stop dispatch."""
        c = self._conn()
        try:
            c.execute("BEGIN")
            epoch_row = c.execute(
                "SELECT revocation_in_flight FROM workflow_auth_epochs WHERE plan_id=?",
                (plan_id,),
            ).fetchone()
            if epoch_row is not None and epoch_row["revocation_in_flight"] != 0:
                c.execute("COMMIT")
                return "approval_revoked"
            plan = c.execute(
                "SELECT mission_id, status FROM workflow_plans WHERE id=?", (plan_id,),
            ).fetchone()
            if plan is None:
                raise ValueError(f"unknown workflow plan: {plan_id}")
            if plan["status"] == "cancel_requested":
                # Active approval revocation sets the same durable plan-wide
                # stop barrier as cancellation. Keep its cause observable to
                # every sibling worker even after the approved task becomes
                # uncertain during reconciliation.
                revoked_stop = c.execute(
                    "SELECT 1 FROM workflow_events AS event "
                    "JOIN workflow_tasks AS task ON task.id=event.task_ref "
                    "WHERE event.plan_id=? AND event.event_type='approval_revoked' "
                    "AND task.status IN ('running','uncertain') LIMIT 1",
                    (plan_id,),
                ).fetchone()
                c.execute("COMMIT")
                return "approval_revoked" if revoked_stop is not None else "plan_cancelled"
            now = time.time()
            mission_deadline = c.execute(
                "SELECT deadline_at FROM mission_deadlines WHERE mission_id=?",
                (plan["mission_id"],),
            ).fetchone()
            if mission_deadline is not None and now >= mission_deadline["deadline_at"]:
                c.execute("COMMIT")
                return "mission_deadline_exceeded"
            runtime = self._mission_runtime_usage(c, plan["mission_id"], now=now)
            c.execute("COMMIT")
            if runtime["runtime_budget_exhausted"]:
                return "mission_runtime_budget_exhausted"
            return None
        except Exception:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise
        finally:
            c.close()

    def get_active_attempt_ids_for_plan(self, plan_id: str) -> list[str]:
        """Return active attempt IDs, task IDs, and job IDs for running tasks in a plan."""
        from .provider_execution import provider_execution_job_id
        from .workflow import WorkflowPlan
        c = self._conn()
        try:
            rows = c.execute(
                "SELECT t.active_attempt_id, t.id, t.task_key, p.plan_json "
                "FROM workflow_tasks t "
                "JOIN workflow_plans p ON p.id=t.plan_id "
                "WHERE t.plan_id=? AND t.status='running'",
                (plan_id,),
            ).fetchall()
            ids = set()
            for row in rows:
                if row["active_attempt_id"]:
                    ids.add(row["active_attempt_id"])
                if row["id"]:
                    ids.add(row["id"])
                try:
                    plan = WorkflowPlan.from_dict(json.loads(row["plan_json"]))
                    for task in plan.tasks:
                        if task.id in (row["id"], row["task_key"]):
                            if row["active_attempt_id"]:
                                object.__setattr__(task, "_attempt_id", row["active_attempt_id"])
                            object.__setattr__(task, "_plan_id", plan_id)
                            job_id = provider_execution_job_id(task)
                            if job_id:
                                ids.add(job_id)
                except Exception:
                    pass
            return sorted(ids)
        finally:
            c.close()

    def request_workflow_cancellation(self, plan_id):
        """Persist stop intent and cancel unclaimed work atomically.

        Running attempts retain their leases and must be reconciled independently:
        a cancellation request does not prove an external provider has stopped.
        """
        now = time.time()
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                plan = c.execute(
                    "SELECT status FROM workflow_plans WHERE id=?", (plan_id,)
                ).fetchone()
                if plan is None:
                    raise ValueError(f"unknown workflow plan: {plan_id}")
                if plan["status"] != "cancel_requested":
                    c.execute(
                        "UPDATE workflow_plans SET status='cancel_requested' WHERE id=?",
                        (plan_id,),
                    )
                if plan["status"] != "cancel_requested":
                    c.execute(
                        "INSERT INTO workflow_events (plan_id, event_type, at) "
                        "VALUES (?, 'cancellation_requested', ?)",
                        (plan_id, now),
                    )
                cancelled = c.execute(
                    "SELECT id FROM workflow_tasks "
                    "WHERE plan_id=? AND status IN ('pending', 'failed')",
                    (plan_id,),
                ).fetchall()
                cur = c.execute(
                    "UPDATE workflow_tasks SET status='cancelled', "
                    "error=?, updated_at=? WHERE plan_id=? AND status IN ('pending', 'failed')",
                    ("workflow cancellation requested before dispatch", now, plan_id),
                )
                for task in cancelled:
                    c.execute(
                        "INSERT INTO workflow_events "
                        "(plan_id, task_ref, event_type, at) "
                        "VALUES (?, ?, 'task_cancelled', ?)",
                        (plan_id, task["id"], now),
                    )
                c.execute("COMMIT")
                return cur.rowcount
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def claim_ready_workflow_task(self, plan_id, worker_id, max_attempts=3):
        """Atomically claim a DAG node using plan-scoped task references."""
        import uuid
        if (
            isinstance(max_attempts, bool)
            or not isinstance(max_attempts, int)
            or max_attempts < 1
        ):
            raise ValueError("max_attempts must be a positive integer")
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                plan = c.execute(
                    "SELECT status FROM workflow_plans WHERE id=?", (plan_id,)
                ).fetchone()
                if plan is None or plan["status"] == "cancel_requested":
                    c.execute("COMMIT")
                    return None
                self._verify_workflow_plan_integrity_tx(c, plan_id)
                deadline = c.execute(
                    "SELECT deadline_at FROM workflow_deadlines WHERE plan_id=?", (plan_id,),
                ).fetchone()
                if (
                    (deadline is not None and time.time() >= deadline["deadline_at"])
                    or not self._mission_deadline_allows_dispatch(c, plan_id, time.time())
                ):
                    c.execute("COMMIT")
                    return None
                limit_row = c.execute(
                    "SELECT max_total_attempts, max_concurrency FROM workflow_limits "
                    "WHERE plan_id=?", (plan_id,),
                ).fetchone()
                max_total = limit_row["max_total_attempts"] if limit_row else 100
                max_parallel = limit_row["max_concurrency"] if limit_row else 4
                usage = c.execute(
                    "SELECT COUNT(*) AS attempts, "
                    "COALESCE(SUM(CASE WHEN a.status='running' THEN 1 ELSE 0 END), 0) AS active "
                    "FROM task_attempts a JOIN workflow_tasks t ON t.id=a.task_id "
                    "WHERE t.plan_id=?", (plan_id,),
                ).fetchone()
                if (
                    usage["attempts"] >= max_total
                    or usage["active"] >= max_parallel
                    or not self._mission_budget_available(c, plan_id)
                    or not self._mission_runtime_allows_claim(c, plan_id)
                    or not self._mission_cost_allows_claim(c, plan_id)
                ):
                    c.execute("COMMIT")
                    return None
                mission_rate = c.execute(
                    "SELECT r.min_spacing_s, r.last_claimed_at "
                    "FROM mission_rate_limits r JOIN workflow_plans p "
                    "ON p.mission_id=r.mission_id WHERE p.id=?", (plan_id,),
                ).fetchone()
                if mission_rate is not None and mission_rate["last_claimed_at"] is not None and (
                    time.time() < mission_rate["last_claimed_at"] + mission_rate["min_spacing_s"]
                ):
                    c.execute("COMMIT")
                    return None
                rate = c.execute(
                    "SELECT min_spacing_s, last_claimed_at FROM workflow_rate_limits "
                    "WHERE plan_id=?", (plan_id,),
                ).fetchone()
                if rate is not None and rate["last_claimed_at"] is not None and (
                    time.time() < rate["last_claimed_at"] + rate["min_spacing_s"]
                ):
                    c.execute("COMMIT")
                    return None
                candidates = c.execute(
                    "SELECT * FROM workflow_tasks WHERE plan_id=? AND status IN ('pending','failed') "
                    "ORDER BY created_at, task_key", (plan_id,),
                ).fetchall()
                for row in candidates:
                    count = c.execute(
                        "SELECT COUNT(*) AS n FROM task_attempts WHERE task_id=?", (row["id"],)
                    ).fetchone()["n"]
                    if count >= max_attempts:
                        continue
                    dependency_refs = json.loads(row["depends_on_json"] or "[]")
                    dependencies = []
                    if dependency_refs:
                        marks = ",".join("?" for _ in dependency_refs)
                        states = c.execute(
                            f"SELECT id, task_key, status FROM workflow_tasks WHERE id IN ({marks})",
                            tuple(dependency_refs),
                        ).fetchall()
                        if len(states) != len(dependency_refs):
                            continue
                        state_by_ref = {item["id"]: item for item in states}
                        failed_terminal = False
                        for dependency_ref in dependency_refs:
                            dependency = state_by_ref[dependency_ref]
                            if dependency["status"] in ("blocked", "cancelled", "uncertain"):
                                failed_terminal = True
                                break
                            if dependency["status"] == "failed":
                                dep_attempts = c.execute(
                                    "SELECT COUNT(*) AS n FROM task_attempts WHERE task_id=?",
                                    (dependency_ref,),
                                ).fetchone()["n"]
                                if dep_attempts >= max_attempts:
                                    failed_terminal = True
                                    break
                        if failed_terminal:
                            now = time.time()
                            c.execute(
                                "UPDATE workflow_tasks SET status='blocked', "
                                "error=?, updated_at=? WHERE id=?",
                                ("dependency did not complete successfully", now, row["id"]),
                            )
                            c.execute(
                                "INSERT INTO workflow_events "
                                "(plan_id, task_ref, event_type, detail_json, at) "
                                "VALUES (?, ?, 'task_blocked', ?, ?)",
                                (plan_id, row["id"],
                                 json.dumps({"reason": "dependency_not_successful"}), now),
                            )
                            continue
                        if any(state_by_ref[ref]["status"] != "succeeded" for ref in dependency_refs):
                            continue
                        dependencies = [state_by_ref[ref]["task_key"] for ref in dependency_refs]
                    attempt_no = count + 1
                    attempt_id = uuid.uuid4().hex
                    now = time.time()
                    cur = c.execute(
                        "UPDATE workflow_tasks SET status='running', active_attempt_id=?, "
                        "error=NULL, updated_at=? WHERE id=? AND status IN ('pending','failed')",
                        (attempt_id, now, row["id"]),
                    )
                    if cur.rowcount != 1:
                        continue
                    c.execute(
                        "INSERT INTO task_attempts "
                        "(id, task_id, attempt_no, status, worker_id, idempotency_key, started_at, heartbeat_at) "
                        "VALUES (?, ?, ?, 'running', ?, ?, ?, ?)",
                        (attempt_id, row["id"], attempt_no, worker_id, row["idempotency_key"], now, now),
                    )
                    c.execute(
                        "UPDATE workflow_rate_limits SET last_claimed_at=? WHERE plan_id=?",
                        (now, plan_id),
                    )
                    c.execute(
                        "UPDATE mission_rate_limits SET last_claimed_at=? WHERE mission_id="
                        "(SELECT mission_id FROM workflow_plans WHERE id=?)",
                        (now, plan_id),
                    )
                    c.execute(
                        "INSERT INTO workflow_events "
                        "(plan_id, task_ref, attempt_id, event_type, detail_json, at) "
                        "VALUES (?, ?, ?, 'task_claimed', ?, ?)",
                        (plan_id, row["id"], attempt_id,
                         json.dumps({"worker_id": worker_id, "attempt_no": attempt_no}), now),
                    )
                    value = dict(row)
                    value.update({
                        "attempt_id": attempt_id, "attempt_no": attempt_no,
                        "worker_id": worker_id, "status": "running",
                        "task_ref": row["id"], "id": row["task_key"],
                        "inputs": json.loads(row["inputs_json"] or "{}"),
                        "depends_on": dependencies,
                        "permissions": json.loads(row["permissions_json"] or "[]"),
                    })
                    c.execute("COMMIT")
                    return value
                c.execute("COMMIT")
                return None
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def start_task_attempt(
        self, attempt_id, task_id, attempt_no, worker_id="", idempotency_key="", plan_id=None,
    ):
        """Create one fenced attempt; task_id may be plan-local when unambiguous."""
        now = time.time()
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                if plan_id is None:
                    matches = c.execute(
                        "SELECT id FROM workflow_tasks WHERE id=? OR task_key=? LIMIT 2",
                        (task_id, task_id),
                    ).fetchall()
                    if len(matches) > 1:
                        raise ValueError("task id is ambiguous; supply plan_id")
                    task_ref = matches[0]["id"] if matches else None
                else:
                    match = c.execute(
                        "SELECT id FROM workflow_tasks WHERE plan_id=? AND (id=? OR task_key=?)",
                        (plan_id, task_id, task_id),
                    ).fetchone()
                    task_ref = match["id"] if match else None
                if task_ref is None:
                    raise ValueError(f"unknown workflow task: {task_id}")
                plan_row = c.execute(
                    "SELECT t.plan_id, p.status FROM workflow_tasks t "
                    "JOIN workflow_plans p ON p.id=t.plan_id WHERE t.id=?",
                    (task_ref,),
                ).fetchone()
                if plan_row["status"] == "cancel_requested":
                    raise ValueError("workflow cancellation requested")
                deadline = c.execute(
                    "SELECT deadline_at FROM workflow_deadlines WHERE plan_id=?",
                    (plan_row["plan_id"],),
                ).fetchone()
                if deadline is not None and time.time() >= deadline["deadline_at"]:
                    raise ValueError("workflow deadline exceeded")
                if not self._mission_deadline_allows_dispatch(c, plan_row["plan_id"], now):
                    raise ValueError("mission deadline exceeded")
                effective_plan = plan_row["plan_id"]
                self._verify_workflow_plan_integrity_tx(c, effective_plan)
                limits = c.execute(
                    "SELECT max_total_attempts, max_concurrency FROM workflow_limits "
                    "WHERE plan_id=?", (effective_plan,),
                ).fetchone()
                usage = c.execute(
                    "SELECT COUNT(*) AS attempts, "
                    "COALESCE(SUM(CASE WHEN a.status='running' THEN 1 ELSE 0 END), 0) AS active "
                    "FROM task_attempts a JOIN workflow_tasks t ON t.id=a.task_id "
                    "WHERE t.plan_id=?", (effective_plan,),
                ).fetchone()
                if usage["attempts"] >= (limits["max_total_attempts"] if limits else 100):
                    raise ValueError("workflow total attempt budget exhausted")
                if usage["active"] >= (limits["max_concurrency"] if limits else 4):
                    raise ValueError("workflow concurrency budget exhausted")
                if not self._mission_budget_available(c, effective_plan):
                    raise ValueError("mission execution budget exhausted")
                if not self._mission_runtime_allows_claim(c, effective_plan, now=now):
                    raise ValueError("mission runtime budget exhausted")
                if not self._mission_cost_allows_claim(c, effective_plan):
                    raise ValueError("mission cost budget blocked or reporting incomplete")
                task = c.execute(
                    "SELECT status, idempotency_key FROM workflow_tasks WHERE id=?", (task_ref,)
                ).fetchone()
                if task["status"] in ("succeeded", "cancelled", "blocked", "uncertain"):
                    raise ValueError(f"task is terminal: {task_id}")
                if task["status"] == "running":
                    raise ValueError(f"task already has an active attempt: {task_id}")
                if task["status"] not in ("pending", "failed"):
                    raise ValueError(f"task is not claimable: {task_id}")
                if task["idempotency_key"] and idempotency_key != task["idempotency_key"]:
                    raise ValueError("task attempt idempotency key mismatch")
                dependencies_row = c.execute(
                    "SELECT depends_on_json FROM workflow_tasks WHERE id=?", (task_ref,),
                ).fetchone()
                dependency_refs = json.loads(dependencies_row["depends_on_json"] or "[]")
                if dependency_refs:
                    marks = ",".join("?" for _ in dependency_refs)
                    dep_rows = c.execute(
                        f"SELECT id, status FROM workflow_tasks WHERE id IN ({marks})",
                        tuple(dependency_refs),
                    ).fetchall()
                    if len(dep_rows) != len(dependency_refs) or any(
                        item["status"] != "succeeded" for item in dep_rows
                    ):
                        raise ValueError("workflow dependencies are not succeeded")
                mission_rate = c.execute(
                    "SELECT r.min_spacing_s, r.last_claimed_at "
                    "FROM mission_rate_limits r JOIN workflow_plans p "
                    "ON p.mission_id=r.mission_id WHERE p.id=?", (effective_plan,),
                ).fetchone()
                if mission_rate is not None and mission_rate["last_claimed_at"] is not None and (
                    now < mission_rate["last_claimed_at"] + mission_rate["min_spacing_s"]
                ):
                    raise ValueError("mission rate budget exhausted")
                rate = c.execute(
                    "SELECT min_spacing_s, last_claimed_at FROM workflow_rate_limits "
                    "WHERE plan_id=?", (effective_plan,),
                ).fetchone()
                if rate is not None and rate["last_claimed_at"] is not None and (
                    now < rate["last_claimed_at"] + rate["min_spacing_s"]
                ):
                    raise ValueError("workflow rate budget exhausted")
                previous = c.execute(
                    "SELECT COALESCE(MAX(attempt_no), 0) AS n FROM task_attempts WHERE task_id=?",
                    (task_ref,),
                ).fetchone()["n"]
                if isinstance(attempt_no, bool) or not isinstance(attempt_no, int) or attempt_no != previous + 1:
                    raise ValueError("attempt number must be the next positive sequence")
                c.execute(
                    "INSERT INTO task_attempts "
                    "(id, task_id, attempt_no, status, worker_id, idempotency_key, started_at) "
                    "VALUES (?, ?, ?, 'running', ?, ?, ?)",
                    (attempt_id, task_ref, int(attempt_no), worker_id, idempotency_key, now),
                )
                cur = c.execute(
                    "UPDATE workflow_tasks SET status='running', active_attempt_id=?, "
                    "error=NULL, updated_at=? WHERE id=? AND status IN ('pending','failed')",
                    (attempt_id, now, task_ref),
                )
                if cur.rowcount != 1:
                    raise ValueError(f"task is already claimed: {task_id}")
                c.execute(
                    "UPDATE workflow_rate_limits SET last_claimed_at=? WHERE plan_id=?",
                    (now, effective_plan),
                )
                c.execute(
                    "UPDATE mission_rate_limits SET last_claimed_at=? WHERE mission_id="
                    "(SELECT mission_id FROM workflow_plans WHERE id=?)",
                    (now, effective_plan),
                )
                c.execute(
                    "INSERT INTO workflow_events "
                    "(plan_id, task_ref, attempt_id, event_type, detail_json, at) "
                    "VALUES (?, ?, ?, 'task_claimed', ?, ?)",
                    (effective_plan, task_ref, attempt_id,
                     json.dumps({"worker_id": worker_id, "attempt_no": attempt_no}), now),
                )
                c.execute("COMMIT")
                return True
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    def get_workflow_attempt_status(self, attempt_id):
        """Read the committed result, including cancellation-race fencing."""
        c = self._conn()
        try:
            row = c.execute(
                "SELECT status FROM task_attempts WHERE id=?", (attempt_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"unknown task attempt: {attempt_id}")
            return row["status"]
        finally:
            c.close()

    def finish_task_attempt(self, attempt_id, status, result=None, error=""):
        """Record an attempt outcome and update its task in one transaction."""
        if status not in ("succeeded", "failed", "cancelled", "uncertain", "blocked"):
            raise ValueError(f"invalid terminal attempt status: {status}")
        now = time.time()
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                row = c.execute(
                    "SELECT a.task_id, a.status, p.id AS plan_id, "
                    "p.status AS plan_status, p.mission_id AS mission_id "
                    "FROM task_attempts a JOIN workflow_tasks t ON t.id=a.task_id "
                    "JOIN workflow_plans p ON p.id=t.plan_id WHERE a.id=?",
                    (attempt_id,),
                ).fetchone()
                if row is None:
                    raise ValueError(f"unknown task attempt: {attempt_id}")
                if row["status"] != "running":
                    raise ValueError("task attempt is already terminal")
                # Revalidate the immutable DAG at the terminal commit boundary.
                # A provider may have produced effects while persisted task
                # bindings were changed; such an outcome cannot be certified.
                try:
                    self._verify_workflow_plan_integrity_tx(c, row["plan_id"])
                except ValueError:
                    status = "uncertain"
                    result = None
                    error = (
                        "workflow plan integrity failed during provider execution; "
                        "reconcile external effects"
                    )
                # The plan cancellation barrier and outcome must serialize in
                # one write transaction. An external effect cannot be certified
                # successful after cancellation was durably recorded.
                if row["plan_status"] == "cancel_requested" and status in ("succeeded", "failed"):
                    status = "uncertain"
                    result = None
                    error = "provider outcome after cancellation requires reconciliation"
                # A mission deadline is an absolute execution cutoff, not
                # merely a claim-time check. A provider that returns between
                # stop-watcher polls cannot certify a late success.
                if status == "succeeded":
                    mission_deadline = c.execute(
                        "SELECT deadline_at FROM mission_deadlines WHERE mission_id=?",
                        (row["mission_id"],),
                    ).fetchone()
                    if mission_deadline is not None and now >= mission_deadline["deadline_at"]:
                        status = "uncertain"
                        result = None
                        error = (
                            "mission deadline expired during provider "
                            "execution; reconcile external effects"
                        )
                # The async runtime watcher polls, so a provider can
                # return between polls after the mission cap is exhausted.
                # Fence success inside the same transaction as terminalization.
                # External effects remain uncertain rather than becoming
                # certified success or a retryable failure.
                if status == "succeeded" and self._mission_runtime_usage(
                    c, row["mission_id"], now=now,
                )["runtime_budget_exhausted"]:
                    status = "uncertain"
                    result = None
                    error = (
                        "mission runtime budget exhausted during provider "
                        "execution; reconcile external effects"
                    )
                if status == "succeeded" and c.execute(
                    "SELECT 1 FROM engine_v2_execution_jobs WHERE job_id=?",
                    (attempt_id,),
                ).fetchone() is not None:
                    seal_is_current = False
                    task_binding = c.execute(
                        "SELECT t.target, t.capability_id, t.task_key, t.impact, "
                        "t.permissions_json, p.digest AS plan_digest, p.plan_json "
                        "FROM workflow_tasks t JOIN workflow_plans p ON p.id=t.plan_id "
                        "WHERE t.id=?", (row["task_id"],),
                    ).fetchone()
                    if isinstance(result, dict) and task_binding is not None:
                        job_id = result.get("job_id")
                        provider = c.execute(
                            "SELECT v.capability_id, v.provider_id, v.provider_version, "
                            "v.manifest_fingerprint, m.fingerprint, m.manifest_json "
                            "FROM engine_v2_execution_jobs v LEFT JOIN capability_manifests m "
                            "ON m.capability_id=v.capability_id AND m.provider_id=v.provider_id "
                            "AND m.provider_version=v.provider_version WHERE v.job_id=?",
                            (attempt_id,),
                        ).fetchone()
                        completion = c.execute(
                            "SELECT job_id, digest, version FROM engine_v2_provider_result_seals "
                            "WHERE attempt_id=?", (attempt_id,),
                        ).fetchone()
                        durable_job = c.execute(
                            "SELECT tool, target, status, exit_code FROM jobs WHERE id=?",
                            (attempt_id,),
                        ).fetchone()
                        expected_tool_id = provider_tool_id_for_capability(
                            task_binding["capability_id"],
                        )
                        result_exit_code = result.get("exit_code")
                        digest_now = (
                            _workflow_evidence_digest(
                                c, attempt_id=attempt_id, job_id=attempt_id,
                                target=task_binding["target"],
                                capability_id=task_binding["capability_id"],
                                plan_digest=task_binding["plan_digest"],
                            )
                            if job_id == attempt_id else None
                        )
                        try:
                            manifest = json.loads(provider["manifest_json"]) if (
                                provider is not None and provider["manifest_json"]
                            ) else None
                            if not isinstance(manifest, dict):
                                manifest = None
                            plan_document = json.loads(task_binding["plan_json"])
                            task_permissions = json.loads(task_binding["permissions_json"])
                            manifest_fingerprint = hashlib.sha256(
                                json.dumps(
                                    manifest, sort_keys=True, separators=(",", ":"),
                                    ensure_ascii=False,
                                ).encode("utf-8"),
                            ).hexdigest()
                            provider_bindings = plan_document.get("metadata", {}).get(
                                "provider_bindings", {},
                            )
                            planned_binding = provider_bindings.get(task_binding["task_key"])
                            planned_binding_matches = (
                                not provider_bindings or (
                                    isinstance(planned_binding, dict)
                                    and planned_binding.get("provider_id") == provider["provider_id"]
                                    and planned_binding.get("provider_version")
                                    == provider["provider_version"]
                                    and planned_binding.get("manifest_fingerprint")
                                    == provider["manifest_fingerprint"]
                                )
                            )
                        except (TypeError, ValueError, AttributeError):
                            manifest = None
                            task_permissions = None
                            manifest_fingerprint = None
                            planned_binding_matches = False
                        seal_is_current = bool(
                            provider is not None
                            and provider["capability_id"] == task_binding["capability_id"]
                            and provider["fingerprint"] == provider["manifest_fingerprint"]
                            and manifest is not None
                            and manifest_fingerprint == provider["manifest_fingerprint"]
                            and isinstance(task_permissions, list)
                            and all(isinstance(item, str) for item in task_permissions)
                            and isinstance(manifest.get("permissions"), list)
                            and all(isinstance(item, str) for item in manifest["permissions"])
                            and manifest.get("impact") == task_binding["impact"]
                            and sorted(manifest["permissions"]) == sorted(task_permissions)
                            and planned_binding_matches
                            and result.get("provider_id") == provider["provider_id"]
                            and result.get("provider_version") == provider["provider_version"]
                            and result.get("manifest_fingerprint")
                            == provider["manifest_fingerprint"]
                            and durable_job is not None
                            and durable_job["status"] == "finished"
                            and durable_job["exit_code"] == 0
                            and durable_job["tool"] == expected_tool_id
                            and durable_job["target"] == task_binding["target"]
                            and isinstance(result_exit_code, int)
                            and not isinstance(result_exit_code, bool)
                            and result_exit_code == 0
                            and result.get("tool_id") == expected_tool_id
                            and result.get("target") == task_binding["target"]
                            and completion is not None
                            and completion["job_id"] == attempt_id
                            and completion["version"] == 1
                            and digest_now is not None
                            and hmac.compare_digest(completion["digest"], digest_now)
                        )
                    if not seal_is_current:
                        status = "uncertain"
                        result = None
                        error = (
                            "provider completion snapshot or manifest binding changed; "
                            "reconcile external effects"
                        )
                encoded = json.dumps(result, sort_keys=True) if result is not None else None
                c.execute(
                    "UPDATE task_attempts SET status=?, finished_at=?, result_json=?, error=? WHERE id=?",
                    (status, now, encoded, error, attempt_id),
                )
                cur = c.execute(
                    "UPDATE workflow_tasks SET status=?, result_json=?, error=?, "
                    "active_attempt_id=NULL, updated_at=? "
                    "WHERE id=? AND status='running' AND active_attempt_id=?",
                    (status, encoded, error, now, row["task_id"], attempt_id),
                )
                if cur.rowcount != 1:
                    raise ValueError("stale task attempt cannot update the workflow task")
                plan_row = c.execute(
                    "SELECT plan_id FROM workflow_tasks WHERE id=?", (row["task_id"],)
                ).fetchone()
                c.execute(
                    "INSERT INTO workflow_events "
                    "(plan_id, task_ref, attempt_id, event_type, detail_json, at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (plan_row["plan_id"], row["task_id"], attempt_id,
                     "task_" + status, json.dumps({"error": error}), now),
                )
                # Seal matching provider evidence inside the terminal-outcome transaction.
                # Missing, in-progress or cross-target jobs remain unsealed.
                if status == "succeeded" and isinstance(result, dict):
                    job_id = result.get("job_id")
                    task = c.execute(
                        "SELECT t.target, t.capability_id, p.digest FROM workflow_tasks t "
                        "JOIN workflow_plans p ON p.id=t.plan_id WHERE t.id=?",
                        (row["task_id"],),
                    ).fetchone()
                    provider_job = (
                        c.execute(
                            "SELECT exit_code FROM jobs WHERE id=?", (job_id,),
                        ).fetchone()
                        if isinstance(job_id, str) and bool(job_id) else None
                    )
                    result_exit_code = result.get("exit_code", 0)
                    if (
                        provider_job is not None and provider_job["exit_code"] == 0
                        and isinstance(result_exit_code, int)
                        and not isinstance(result_exit_code, bool)
                        and result_exit_code == 0
                        and result.get("target") == task["target"]
                        and result.get("tool_id") == provider_tool_id_for_capability(
                            task["capability_id"],
                        )
                    ):
                        digest = _workflow_evidence_digest(
                            c, attempt_id=attempt_id, job_id=job_id,
                            target=task["target"], capability_id=task["capability_id"],
                            plan_digest=task["digest"],
                        )
                        if digest is not None:
                            c.execute(
                                "INSERT INTO workflow_evidence_seals "
                                "(attempt_id, job_id, digest, version, sealed_at) "
                                "VALUES (?, ?, ?, 1, ?)",
                                (attempt_id, job_id, digest, now),
                            )
                c.execute("COMMIT")
                return True
            except Exception:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    # --- AI runs ---------------------------------------------------------

    def create_ai_run(self, run_id, goal, provider="null", phase="recon", owner="local"):
        with self._lock:
            c = self._conn()
            try: c.execute("INSERT OR IGNORE INTO ai_runs (id, goal, provider, status, started_at, phase, owner) VALUES (?, ?, ?, 'running', ?, ?, ?)", (run_id, goal, provider, time.time(), phase, owner))
            finally: c.close()

    def append_ai_run_step(self, run_id, seq, action_json, result_json):
        with self._lock:
            c = self._conn()
            try: c.execute("INSERT OR REPLACE INTO ai_run_steps (run_id, seq, action_json, result_json, created_at) VALUES (?, ?, ?, ?, ?)", (run_id, seq, json.dumps(action_json), json.dumps(result_json), time.time()))
            finally: c.close()

    def set_ai_run_phase(self, run_id, phase, history_entry=None):
        with self._lock:
            c = self._conn()
            try:
                row = c.execute("SELECT phase_history FROM ai_runs WHERE id=?", (run_id,)).fetchone()
                history = json.loads(row["phase_history"]) if row and row["phase_history"] else []
                if history_entry is None:
                    history_entry = {"phase": phase, "at": time.time()}
                history.append(history_entry)
                c.execute("UPDATE ai_runs SET phase=?, phase_history=? WHERE id=?", (phase, json.dumps(history), run_id))
            finally: c.close()

    def set_ai_run_waiting(self, run_id, question_json):
        with self._lock:
            c = self._conn()
            try:
                c.execute(
                    "UPDATE ai_runs SET status='waiting', pending_question=? WHERE id=?",
                    (question_json, run_id),
                )
            finally: c.close()

    def add_approval(self, run_id, seq, user, answer, note=""):
        """Record an answer and clear the run's waiting state.

        An approval answers the pending question, so the run is no
        longer waiting on it. Resume moves the run forward; if the
        loop pauses again, set_ai_run_waiting re-sets 'waiting'.
        """
        with self._lock:
            c = self._conn()
            try:
                c.execute("INSERT OR REPLACE INTO approvals (run_id, seq, user, answer, note, at) VALUES (?, ?, ?, ?, ?, ?)", (run_id, int(seq), user, answer, note, time.time()))
                c.execute("UPDATE ai_runs SET status=?, pending_question=? WHERE id=? AND status=?", ("running", "", run_id, "waiting"))
            finally: c.close()

    def list_approvals(self, run_id):
        c = self._conn()
        try:
            rows = c.execute("SELECT run_id, seq, user, answer, note, at FROM approvals WHERE run_id=? ORDER BY seq", (run_id,)).fetchall()
            return [dict(r) for r in rows]
        finally: c.close()

    def last_approval(self, run_id):
        """Return the latest approval row for a run, or None."""
        c = self._conn()
        try:
            row = c.execute(
                "SELECT run_id, seq, user, answer, note, at "
                "FROM approvals WHERE run_id=? ORDER BY seq DESC LIMIT 1",
                (run_id,),
            ).fetchone()
            return dict(row) if row else None
        finally:
            c.close()

    def list_pending_runs(self, owner=None):
        c = self._conn()
        try:
            base = "SELECT id, goal, owner, phase, pending_question, started_at FROM ai_runs WHERE status='waiting'"
            rows = c.execute(base + " ORDER BY started_at DESC").fetchall()
            if owner:
                rows = [row for row in rows if row["owner"] == owner]
            out = []
            for r in rows:
                d = dict(r)
                pq = d.get("pending_question")
                if isinstance(pq, str) and pq:
                    try:
                        d["pending_question"] = json.loads(pq)
                    except (ValueError, TypeError):
                        d["pending_question"] = None
                out.append(d)
            return out
        finally: c.close()

    def set_ai_run_usage(self, run_id, tokens_in, tokens_out, cost_usd=None):
        with self._lock:
            c = self._conn()
            try:
                c.execute(
                    "UPDATE ai_runs SET tokens_in=?, tokens_out=?, cost_usd=? WHERE id=?",
                    (int(tokens_in), int(tokens_out), cost_usd, run_id),
                )
            finally: c.close()

    def set_ai_run_consecutive_failures(self, run_id, count):
        with self._lock:
            c = self._conn()
            try:
                c.execute(
                    "UPDATE ai_runs SET consecutive_failures=? WHERE id=?",
                    (int(count), run_id),
                )
            finally: c.close()

    def set_ai_run_finished(self, run_id, status="done", error=""):
        with self._lock:
            c = self._conn()
            try: c.execute("UPDATE ai_runs SET status=?, finished_at=?, error=? WHERE id=?", (status, time.time(), error, run_id))
            finally: c.close()

    def get_ai_run(self, run_id):
        c = self._conn()
        try:
            row = c.execute("SELECT * FROM ai_runs WHERE id=?", (run_id,)).fetchone()
            if row is None: return None
            out = dict(row)
            steps = c.execute("SELECT seq, action_json, result_json, created_at FROM ai_run_steps WHERE run_id=? ORDER BY seq", (run_id,)).fetchall()
            out["steps"] = [{"seq": r["seq"], "action": json.loads(r["action_json"]), "result": json.loads(r["result_json"]), "created_at": r["created_at"]} for r in steps]
            return out
        finally: c.close()

    def list_ai_runs(self, limit=50):
        c = self._conn()
        try:
            rows = c.execute("SELECT id, goal, provider, status, started_at, finished_at, error, phase FROM ai_runs ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]
        finally: c.close()

    def lines_since(self, job_id, since_seq=0):
        c = self._conn()
        try:
            rows = c.execute("SELECT seq, stream, text FROM lines WHERE job_id=? AND seq>=? ORDER BY seq", (job_id, since_seq)).fetchall()
            return [{"seq": r["seq"], "stream": r["stream"], "text": r["text"]} for r in rows]
        finally: c.close()

    def get_provider_preferences(self):
        c = self._conn()
        try:
            rows = c.execute(
                "SELECT capability_id, provider_id FROM v2_provider_preferences ORDER BY capability_id"
            ).fetchall()
            return {row["capability_id"]: row["provider_id"] for row in rows}
        finally:
            c.close()

    def set_provider_preference(self, capability_id, provider_id):
        if not isinstance(capability_id, str) or not capability_id or len(capability_id) > 256:
            raise ValueError("capability_id must be a non-empty string of at most 256 characters")
        if not isinstance(provider_id, str) or not provider_id or len(provider_id) > 256:
            raise ValueError("provider_id must be a non-empty string of at most 256 characters")
        with self._lock:
            c = self._conn()
            try:
                c.execute(
                    "INSERT INTO v2_provider_preferences (capability_id, provider_id, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(capability_id) DO UPDATE SET provider_id=excluded.provider_id, updated_at=excluded.updated_at",
                    (capability_id, provider_id, time.time()),
                )
            finally:
                c.close()

    def delete_provider_preference(self, capability_id):
        if not isinstance(capability_id, str) or not capability_id or len(capability_id) > 256:
            raise ValueError("capability_id must be a non-empty string of at most 256 characters")
        with self._lock:
            c = self._conn()
            try:
                c.execute("DELETE FROM v2_provider_preferences WHERE capability_id=?", (capability_id,))
            finally:
                c.close()
