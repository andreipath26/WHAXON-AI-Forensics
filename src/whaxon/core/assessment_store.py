"""Assessment-scoped persistence over WHAXON's existing JobStore connection.

The repository stores references to existing mission/job/finding/evidence rows;
it does not copy or reinterpret execution records. Every read/write requires a
principal and checks organization membership before returning assessment data.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import sqlite3
import time
from contextlib import nullcontext
from dataclasses import asdict, is_dataclass
from typing import Any, cast
from uuid import uuid4

from .assessment_records import (
    Assessment,
    AssessmentOutcome,
    Asset,
    GraphRecord,
    Organization,
    RecordRelation,
)
from .schema_migrations import Migration, apply_migrations
from .target_identity import normalize_target

SCHEMA_MIGRATIONS = (
    Migration(
        1,
        "assessment graph and evidence foundations",
        """
        CREATE TABLE organizations (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, scope_json TEXT NOT NULL DEFAULT '{}',
            metadata_json TEXT NOT NULL DEFAULT '{}', created_at REAL NOT NULL, updated_at REAL NOT NULL
        );
        CREATE TABLE organization_scope_events (
            id TEXT PRIMARY KEY, organization_id TEXT NOT NULL, actor_id TEXT NOT NULL,
            scope_json TEXT NOT NULL, changed_at REAL NOT NULL
        );
        CREATE TABLE organization_memberships (
            organization_id TEXT NOT NULL, principal_id TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('owner','admin','member','viewer')),
            created_at REAL NOT NULL, updated_at REAL NOT NULL,
            PRIMARY KEY (organization_id, principal_id)
        );
        CREATE TABLE assessments (
            id TEXT PRIMARY KEY, organization_id TEXT NOT NULL,
            mission_id TEXT, name TEXT NOT NULL, objective TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'draft',
            owner_id TEXT NOT NULL, scope_json TEXT NOT NULL DEFAULT '{}',
            metadata_json TEXT NOT NULL DEFAULT '{}', created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE INDEX idx_assessments_org_status ON assessments(organization_id,status,updated_at DESC);
        CREATE TABLE assessment_events (
            id TEXT PRIMARY KEY, organization_id TEXT NOT NULL, assessment_id TEXT NOT NULL,
            event_type TEXT NOT NULL, actor_id TEXT NOT NULL,
            payload_json TEXT NOT NULL DEFAULT '{}', occurred_at REAL NOT NULL
        );
        CREATE INDEX idx_assessment_events_history ON assessment_events(assessment_id,occurred_at);
        CREATE TABLE assets (
            id TEXT PRIMARY KEY, organization_id TEXT NOT NULL,
            canonical_target TEXT NOT NULL, target_kind TEXT NOT NULL,
            asset_type TEXT NOT NULL, identity_digest TEXT NOT NULL,
            display_name TEXT NOT NULL DEFAULT '', lifecycle_status TEXT NOT NULL DEFAULT 'active',
            ownership_json TEXT NOT NULL DEFAULT '{}', context_json TEXT NOT NULL DEFAULT '{}',
            fingerprint_json TEXT NOT NULL DEFAULT '{}', revision INTEGER NOT NULL DEFAULT 1,
            created_at REAL NOT NULL, updated_at REAL NOT NULL,
            UNIQUE(organization_id, identity_digest)
        );
        CREATE INDEX idx_assets_org_type ON assets(organization_id,asset_type,lifecycle_status);
        CREATE TABLE assessment_assets (
            assessment_id TEXT NOT NULL, asset_id TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'in_scope', added_by TEXT NOT NULL,
            added_at REAL NOT NULL, removed_at REAL,
            manual INTEGER NOT NULL DEFAULT 1 CHECK(manual IN (0,1)),
            PRIMARY KEY (assessment_id, asset_id)
        );
        CREATE INDEX idx_assessment_assets_asset ON assessment_assets(asset_id,assessment_id);
        CREATE TABLE assessment_asset_events (
            id TEXT PRIMARY KEY, organization_id TEXT NOT NULL, assessment_id TEXT NOT NULL,
            asset_id TEXT NOT NULL, event_type TEXT NOT NULL, actor_id TEXT NOT NULL,
            revision INTEGER NOT NULL, snapshot_json TEXT NOT NULL,
            provenance_json TEXT NOT NULL DEFAULT '{}', occurred_at REAL NOT NULL
        );
        CREATE INDEX idx_asset_events_history ON assessment_asset_events(assessment_id,asset_id,occurred_at);
        CREATE TABLE assessment_records (
            id TEXT PRIMARY KEY, organization_id TEXT NOT NULL, assessment_id TEXT NOT NULL,
            record_type TEXT NOT NULL, schema_version TEXT NOT NULL,
            label TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
            data_json TEXT NOT NULL DEFAULT '{}', provenance_json TEXT NOT NULL DEFAULT '{}',
            confidence REAL, relevance REAL, revision INTEGER NOT NULL DEFAULT 1,
            supersedes_id TEXT, created_by TEXT NOT NULL, created_at REAL NOT NULL,
            updated_at REAL NOT NULL, withdrawn_at REAL, withdrawal_reason TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX idx_assessment_records_type ON assessment_records(assessment_id,record_type,status,updated_at DESC);
        CREATE TABLE assessment_relations (
            id TEXT PRIMARY KEY, organization_id TEXT NOT NULL, assessment_id TEXT NOT NULL,
            source_id TEXT NOT NULL, relation_type TEXT NOT NULL, target_id TEXT NOT NULL,
            provenance_json TEXT NOT NULL DEFAULT '{}', created_by TEXT NOT NULL,
            created_at REAL NOT NULL, UNIQUE(assessment_id,source_id,relation_type,target_id)
        );
        CREATE INDEX idx_assessment_relations_target ON assessment_relations(assessment_id,target_id,relation_type);
        CREATE TABLE assessment_evidence_refs (
            id TEXT PRIMARY KEY, organization_id TEXT NOT NULL, assessment_id TEXT NOT NULL,
            asset_id TEXT, source_type TEXT NOT NULL,
            job_id TEXT NOT NULL, source_seq INTEGER NOT NULL,
            relation_type TEXT NOT NULL DEFAULT 'context', note TEXT NOT NULL DEFAULT '',
            acquired_at REAL NOT NULL, artifact_sha256 TEXT
        );
        CREATE INDEX idx_assessment_evidence_assessment ON assessment_evidence_refs(assessment_id,asset_id,acquired_at);
        CREATE INDEX idx_assessment_evidence_source ON assessment_evidence_refs(job_id,source_seq,source_type);
        CREATE TABLE assessment_outcomes (
            id TEXT PRIMARY KEY, organization_id TEXT NOT NULL, assessment_id TEXT NOT NULL,
            outcome TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '', unresolved INTEGER NOT NULL DEFAULT 0,
            reason TEXT NOT NULL DEFAULT '', source_record_ids_json TEXT NOT NULL DEFAULT '[]',
            recorded_by TEXT NOT NULL, recorded_at REAL NOT NULL, resolved_by TEXT,
            resolved_at REAL, resolution_note TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX idx_assessment_outcomes_unresolved ON assessment_outcomes(assessment_id,unresolved,recorded_at);
        CREATE TABLE assessment_outcome_events (
            id TEXT PRIMARY KEY, organization_id TEXT NOT NULL, assessment_id TEXT NOT NULL,
            outcome_id TEXT NOT NULL, event_type TEXT NOT NULL, actor_id TEXT NOT NULL,
            payload_json TEXT NOT NULL DEFAULT '{}', occurred_at REAL NOT NULL
        );
        CREATE TABLE assessment_templates (
            id TEXT PRIMARY KEY, organization_id TEXT, name TEXT NOT NULL,
            category TEXT NOT NULL, version INTEGER NOT NULL, description TEXT NOT NULL DEFAULT '',
            template_json TEXT NOT NULL, created_by TEXT NOT NULL, created_at REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'active', UNIQUE(organization_id,name,version)
        );
        CREATE TABLE inventory_syncs (
            id TEXT PRIMARY KEY, organization_id TEXT NOT NULL, assessment_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            source_version TEXT NOT NULL, snapshot_digest TEXT NOT NULL, complete INTEGER NOT NULL,
            added_count INTEGER NOT NULL, updated_count INTEGER NOT NULL,
            unchanged_count INTEGER NOT NULL, removed_count INTEGER NOT NULL,
            source_metadata_json TEXT NOT NULL DEFAULT '{}', imported_by TEXT NOT NULL,
            imported_at REAL NOT NULL
        );
        CREATE INDEX idx_inventory_sync_history ON inventory_syncs(assessment_id,source_id,imported_at DESC);
        CREATE TABLE inventory_asset_sources (
            assessment_id TEXT NOT NULL, source_id TEXT NOT NULL, asset_id TEXT NOT NULL,
            active INTEGER NOT NULL CHECK(active IN (0,1)),
            first_seen REAL NOT NULL, last_seen REAL NOT NULL,
            PRIMARY KEY (assessment_id,source_id,asset_id)
        );
        CREATE INDEX idx_inventory_asset_sources_asset ON inventory_asset_sources(assessment_id,asset_id,active);
        CREATE TABLE assessment_lessons (
            revision_id TEXT PRIMARY KEY, organization_id TEXT NOT NULL,
            assessment_id TEXT NOT NULL, lesson_id TEXT NOT NULL, version INTEGER NOT NULL,
            review_state TEXT NOT NULL, outcome TEXT NOT NULL, record_json TEXT NOT NULL,
            created_by TEXT NOT NULL, created_at REAL NOT NULL,
            UNIQUE(assessment_id,lesson_id,version)
        );
        CREATE INDEX idx_lessons_reviewed ON assessment_lessons(assessment_id,review_state,outcome,created_at DESC);
        CREATE TABLE assessment_lesson_events (
            id TEXT PRIMARY KEY, organization_id TEXT NOT NULL, assessment_id TEXT NOT NULL,
            lesson_id TEXT NOT NULL, revision_id TEXT NOT NULL, event_type TEXT NOT NULL,
            actor_id TEXT NOT NULL, payload_json TEXT NOT NULL DEFAULT '{}', occurred_at REAL NOT NULL
        );
        CREATE TABLE assessment_lesson_evaluations (
            id TEXT PRIMARY KEY, organization_id TEXT NOT NULL, assessment_id TEXT NOT NULL,
            lesson_id TEXT NOT NULL, revision_id TEXT NOT NULL, evaluation_mode TEXT NOT NULL,
            usefulness TEXT NOT NULL, relevance_score REAL, notes TEXT NOT NULL DEFAULT '',
            evaluated_by TEXT NOT NULL, evaluated_at REAL NOT NULL
        );
        CREATE INDEX idx_lesson_evaluations ON assessment_lesson_evaluations(assessment_id,lesson_id,evaluated_at);
        CREATE TABLE assessment_snapshots (
            id TEXT PRIMARY KEY, organization_id TEXT NOT NULL, assessment_id TEXT NOT NULL,
            schema_version TEXT NOT NULL, document_json TEXT NOT NULL, digest TEXT NOT NULL,
            created_by TEXT NOT NULL, created_at REAL NOT NULL
        );
        CREATE INDEX idx_assessment_snapshots ON assessment_snapshots(assessment_id,created_at DESC);
        CREATE TABLE assessment_query_metrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT, organization_id TEXT NOT NULL, operation TEXT NOT NULL,
            elapsed_ms REAL NOT NULL, row_count INTEGER NOT NULL, recorded_at REAL NOT NULL
        );
        CREATE INDEX idx_assessment_query_metrics ON assessment_query_metrics(operation,recorded_at DESC);
        """,
    ),
    Migration(
        2,
        "explicit assessment source bindings and link timestamps",
        """
        CREATE TABLE assessment_source_bindings (
            assessment_id TEXT NOT NULL, organization_id TEXT NOT NULL,
            job_id TEXT NOT NULL, binding_kind TEXT NOT NULL
                CHECK(binding_kind='explicit_import'),
            bound_by TEXT NOT NULL, bound_at REAL NOT NULL,
            PRIMARY KEY (assessment_id, job_id)
        );
        CREATE INDEX idx_assessment_source_bindings_org
            ON assessment_source_bindings(organization_id,assessment_id);
        ALTER TABLE assessment_evidence_refs ADD COLUMN source_added_at REAL;
        ALTER TABLE assessment_evidence_refs
            ADD COLUMN linked_at REAL NOT NULL DEFAULT 0;
        UPDATE assessment_evidence_refs SET linked_at=acquired_at WHERE linked_at=0;
        """,
    ),
    Migration(
        3,
        "assessment execution job bindings",
        """
        CREATE TABLE assessment_execution_bindings (
            binding_id TEXT PRIMARY KEY,
            job_lookup_key TEXT NOT NULL UNIQUE,
            assessment_lookup_key TEXT NOT NULL,
            job_id TEXT NOT NULL,
            assessment_id TEXT NOT NULL,
            organization_id TEXT NOT NULL,
            mission_id TEXT NOT NULL,
            run_request_id TEXT NOT NULL,
            binding_kind TEXT NOT NULL CHECK(binding_kind='assessment_execution'),
            bound_by TEXT NOT NULL,
            bound_at REAL NOT NULL
        );
        CREATE INDEX idx_assessment_execution_bindings_assessment
            ON assessment_execution_bindings(assessment_lookup_key,job_lookup_key);
        """,
    ),
)
CURRENT_SCHEMA_VERSION = SCHEMA_MIGRATIONS[-1].version


def migrate_assessment_schema(connection) -> int:
    """Apply the additive assessment migration to a caller-owned JobStore connection."""
    return apply_migrations(connection, SCHEMA_MIGRATIONS)


def _json(value: Any) -> str:
    if is_dataclass(value):
        value = asdict(cast(Any, value))
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _source_row_digest(source_type: str, row) -> str:
    """Hash the complete available source row, without claiming external custody."""
    source_row = {
        key: {"sqlite_blob_hex": value.hex()} if isinstance(value, bytes) else value
        for key, value in dict(row).items()
    }
    return _digest(_json({"source_type": source_type, "source_row": source_row}))


def _assessment_record_digest(row) -> str:
    """Digest the stable, content-bearing fields of a persisted assessment record."""
    return _digest(_json({
        "id": row["id"], "record_type": row["record_type"],
        "schema_version": row["schema_version"], "label": row["label"],
        "status": row["status"], "data": json.loads(row["data_json"]),
        "provenance": json.loads(row["provenance_json"]),
        "revision": row["revision"], "supersedes_id": row["supersedes_id"],
    }))


def _unit_interval(value: object, label: str) -> float | None:
    if value is None:
        return None
    if (
        isinstance(value, bool) or not isinstance(value, (int, float))
        or not math.isfinite(float(value)) or not 0 <= float(value) <= 1
    ):
        raise ValueError(f"{label} must be a finite number from 0 to 1")
    return float(value)


def _json_object(value: object, label: str) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise TypeError(f"{label} must be an object")
    # Validate serializability before any transaction writes begin.
    _json(value)
    return value


def _required_text(value: object, label: str, *, max_length: int = 256) -> str:
    """Validate a persisted text identity before opening a transaction."""
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or len(value) > max_length
        or any(ord(char) < 32 or ord(char) == 127 for char in value)
    ):
        raise ValueError(f"{label} must be a stable, non-empty text value")
    return value


class AssessmentStore:
    """Organization-isolated assessment, asset, evidence and learning service."""

    def __init__(self, job_store):
        if not callable(getattr(job_store, "_conn", None)):
            raise TypeError("AssessmentStore requires a JobStore")
        self.job_store = job_store
        connection = self._conn()
        try:
            migrate_assessment_schema(connection)
        finally:
            connection.close()
        self._migrate_source_binding_lookup()

    def _migrate_source_binding_lookup(self):
        """Re-key legacy source bindings to an opaque row ID and keyed job index."""
        connection = self._conn()
        raw = sqlite3.Connection.cursor(connection)
        try:
            raw.execute("BEGIN IMMEDIATE")
            columns = {row[1] for row in raw.execute(
                "PRAGMA table_info(assessment_source_bindings)"
            ).fetchall()}
            if "binding_id" in columns:
                connection.commit()
                return
            names = ("assessment_id", "organization_id", "job_id",
                     "binding_kind", "bound_by", "bound_at")
            rows = raw.execute(
                "SELECT assessment_id,organization_id,job_id,binding_kind,bound_by,bound_at "
                "FROM assessment_source_bindings"
            ).fetchall()
            vault = None
            if rows and callable(getattr(self.job_store, "_sensitive_vault", None)):
                vault = self.job_store._sensitive_vault()

            def plaintext(value, column, old_identity):
                if not isinstance(value, str) or not value.startswith("whaxon:encrypted-column:"):
                    return value
                if vault is None:
                    raise RuntimeError("sensitive vault is required to migrate encrypted source bindings")
                envelope = json.loads(base64.b64decode(
                    value[len("whaxon:encrypted-column:"):], validate=True,
                ))
                context = envelope.get("context", {})
                if (context.get("table") != "assessment_source_bindings"
                        or context.get("column") != column
                        or context.get("row_id") != old_identity):
                    raise RuntimeError("legacy source binding encryption identity mismatch")
                return vault.open_column(
                    value, table="assessment_source_bindings", column=column,
                    row_id=old_identity,
                )

            raw.execute(
                "CREATE TABLE assessment_source_bindings__v4 ("
                "binding_id TEXT PRIMARY KEY, assessment_id TEXT NOT NULL, "
                "organization_id TEXT NOT NULL, job_lookup_key TEXT NOT NULL, "
                "job_id TEXT NOT NULL, binding_kind TEXT NOT NULL "
                "CHECK(binding_kind='explicit_import'), bound_by TEXT NOT NULL, "
                "bound_at REAL NOT NULL, UNIQUE(assessment_id,job_lookup_key))"
            )
            for values in rows:
                row = dict(zip(names, values, strict=True))
                if (isinstance(row["job_id"], str)
                        and row["job_id"].startswith("whaxon:encrypted-column:")):
                    job_envelope = json.loads(base64.b64decode(
                        row["job_id"][len("whaxon:encrypted-column:"):], validate=True,
                    ))
                    old_id = job_envelope["context"]["row_id"]
                else:
                    old_id = json.dumps(
                        {"assessment_id": row["assessment_id"], "job_id": row["job_id"]},
                        sort_keys=True, separators=(",", ":"), default=str,
                    )
                job_id = plaintext(row["job_id"], "job_id", old_id)
                expected_old_id = json.dumps(
                    {"assessment_id": row["assessment_id"], "job_id": job_id},
                    sort_keys=True, separators=(",", ":"), default=str,
                )
                if old_id != expected_old_id:
                    raise RuntimeError("legacy source binding row identity mismatch")
                bound_by = plaintext(row["bound_by"], "bound_by", old_id)
                binding_id = _id("assessment-source-binding")
                new_id = json.dumps(
                    {"binding_id": binding_id}, sort_keys=True, separators=(",", ":"),
                )
                if vault is not None:
                    job_value = vault.seal_column(
                        job_id, table="assessment_source_bindings",
                        column="job_id", row_id=new_id,
                    )
                    actor_value = vault.seal_column(
                        bound_by, table="assessment_source_bindings",
                        column="bound_by", row_id=new_id,
                    )
                    lookup = vault.lookup_token("assessment_source_bindings:job_id", job_id)
                else:
                    job_value, actor_value = job_id, bound_by
                    lookup = self._lookup_token("assessment_source_bindings:job_id", job_id)
                raw.execute(
                    "INSERT INTO assessment_source_bindings__v4 "
                    "(binding_id,assessment_id,organization_id,job_lookup_key,job_id,"
                    "binding_kind,bound_by,bound_at) VALUES (?,?,?,?,?,?,?,?)",
                    (binding_id, row["assessment_id"], row["organization_id"], lookup,
                     job_value, row["binding_kind"], actor_value, row["bound_at"]),
                )
            if raw.execute(
                "SELECT count(*) FROM assessment_source_bindings__v4"
            ).fetchone()[0] != len(rows):
                raise RuntimeError("source binding migration row-count verification failed")
            raw.execute("DROP TABLE assessment_source_bindings")
            raw.execute(
                "ALTER TABLE assessment_source_bindings__v4 RENAME TO assessment_source_bindings"
            )
            raw.execute(
                "CREATE INDEX idx_assessment_source_bindings_org "
                "ON assessment_source_bindings(organization_id,assessment_id)"
            )
            raw.execute("COMMIT")
        except Exception:
            if connection.in_transaction:
                raw.execute("ROLLBACK")
            raise
        finally:
            raw.close()
            connection.close()

    def _lookup_token(self, namespace: str, value: str) -> str:
        return self.job_store.sensitive_lookup_token(namespace, value)

    def _conn(self):
        connection = self.job_store._conn()
        connection.create_function(
            "whaxon_casefold", 1,
            lambda value: str(value or "").casefold(), deterministic=True,
        )
        return connection

    @staticmethod
    def _membership(connection, organization_id: str, principal_id: str, write=False):
        if not organization_id or not principal_id:
            raise PermissionError("organization and principal identity are required")
        row = connection.execute(
            "SELECT role FROM organization_memberships WHERE organization_id=? AND principal_id=?",
            (organization_id, principal_id),
        ).fetchone()
        if row is None:
            raise PermissionError("principal is not a member of this organization")
        if write and row["role"] not in ("owner", "admin", "member"):
            raise PermissionError("organization membership is read-only")
        return row["role"]

    def create_organization(self, organization: Organization, owner_principal_id: str) -> dict:
        if not isinstance(organization, Organization) or not owner_principal_id:
            raise ValueError("organization and owner principal are required")
        now = time.time()
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "INSERT INTO organizations (id,name,scope_json,metadata_json,created_at,updated_at) VALUES (?,?,?,?,?,?)",
                (organization.id, organization.name, "{}", "{}", now, now),
            )
            connection.execute(
                "INSERT INTO organization_memberships "
                "(organization_id,principal_id,role,created_at,updated_at) VALUES (?,?,?,?,?)",
                (organization.id, owner_principal_id, "owner", now, now),
            )
            connection.commit()
            return organization.to_dict()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def get_organization_scope(self, organization_id: str, principal_id: str) -> dict:
        connection = self._conn()
        try:
            self._membership(connection, organization_id, principal_id)
            row = connection.execute(
                "SELECT scope_json FROM organizations WHERE id=?", (organization_id,)
            ).fetchone()
            if row is None:
                raise KeyError(organization_id)
            return json.loads(row["scope_json"])
        finally:
            connection.close()

    def update_organization_scope(
        self, organization_id: str, principal_id: str, *, scope: dict,
    ) -> None:
        if not isinstance(scope, dict):
            raise TypeError("organization scope must be an object")
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            role = self._membership(connection, organization_id, principal_id)
            if role not in ("owner", "admin"):
                raise PermissionError("only organization owners or admins may update scope")
            now = time.time()
            connection.execute(
                "UPDATE organizations SET scope_json=?,updated_at=? WHERE id=?",
                (_json(scope), now, organization_id),
            )
            connection.execute(
                "INSERT INTO organization_scope_events(id,organization_id,actor_id,scope_json,changed_at) "
                "VALUES (?,?,?,?,?)",
                (_id("scope-event"), organization_id, principal_id, _json(scope), now),
            )
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def add_member(self, organization_id: str, principal_id: str, role: str, *, actor_id: str) -> None:
        if role not in {"admin", "member", "viewer"}:
            raise ValueError("membership role must be admin, member, or viewer")
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            actor_role = self._membership(connection, organization_id, actor_id)
            if actor_role not in ("owner", "admin"):
                raise PermissionError("only organization owners or admins may manage memberships")
            now = time.time()
            connection.execute(
                "INSERT INTO organization_memberships "
                "(organization_id,principal_id,role,created_at,updated_at) VALUES (?,?,?,?,?) "
                "ON CONFLICT(organization_id,principal_id) DO UPDATE SET role=excluded.role,updated_at=excluded.updated_at",
                (organization_id, principal_id, role, now, now),
            )
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def create_assessment(
        self, assessment: Assessment, principal_id: str, *, objective: str = "",
        category: str = "", scope: dict | None = None, metadata: dict | None = None,
        mission_id: str | None = None,
    ) -> dict:
        if not isinstance(assessment, Assessment):
            raise TypeError("assessment must be an Assessment record")
        if assessment.status != "draft":
            raise ValueError("assessments must be created in draft status")
        scope = _json_object(scope, "assessment scope")
        metadata = _json_object(metadata, "assessment metadata")
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            self._membership(connection, assessment.organization_id, principal_id, write=True)
            if mission_id and connection.execute(
                "SELECT 1 FROM missions WHERE id=?", (mission_id,)
            ).fetchone() is None:
                raise ValueError("mission does not exist")
            now = time.time()
            connection.execute(
                "INSERT INTO assessments "
                "(id,organization_id,mission_id,name,objective,category,status,owner_id,scope_json,metadata_json,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (assessment.id, assessment.organization_id, mission_id, assessment.name,
                 objective, category, assessment.status, principal_id, _json(scope),
                 _json(metadata), now, now),
            )
            assessment_node_id = f"assessment-node:{assessment.id}"
            connection.execute(
                "INSERT INTO assessment_records "
                "(id,organization_id,assessment_id,record_type,schema_version,label,status,data_json,"
                "provenance_json,created_by,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (assessment_node_id, assessment.organization_id, assessment.id, "assessment",
                 assessment.schema_version, assessment.name, assessment.status,
                 _json({"mission_id": mission_id, "category": category}),
                 _json({"origin": "assessment_record"}), principal_id, now, now),
            )
            if objective.strip():
                goal_id = f"goal-node:{assessment.id}"
                connection.execute(
                    "INSERT INTO assessment_records "
                    "(id,organization_id,assessment_id,record_type,schema_version,label,status,data_json,"
                    "provenance_json,created_by,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (goal_id, assessment.organization_id, assessment.id, "goal",
                     "whaxon.goal.v1", objective, "active", _json({"objective": objective}),
                     _json({"origin": "assessment_objective"}), principal_id, now, now),
                )
                connection.execute(
                    "INSERT INTO assessment_relations "
                    "(id,organization_id,assessment_id,source_id,relation_type,target_id,provenance_json,created_by,created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (_id("relation"), assessment.organization_id, assessment.id,
                     assessment_node_id, "depends_on", goal_id,
                     _json({"origin": "assessment_objective"}), principal_id, now),
                )
            connection.commit()
            return {
                "id": assessment.id, "organization_id": assessment.organization_id,
                "mission_id": mission_id, "name": assessment.name, "objective": objective,
                "category": category, "status": assessment.status, "owner_id": principal_id,
                "scope": scope, "metadata": metadata,
                "created_at": now, "updated_at": now,
            }
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def get_assessment(self, assessment_id: str, principal_id: str) -> dict | None:
        connection = self._conn()
        started = time.perf_counter()
        try:
            row = connection.execute(
                "SELECT a.* FROM assessments a JOIN organization_memberships m "
                "ON m.organization_id=a.organization_id WHERE a.id=? AND m.principal_id=?",
                (assessment_id, principal_id),
            ).fetchone()
            result = None if row is None else {
                "id": row["id"], "organization_id": row["organization_id"],
                "mission_id": row["mission_id"], "name": row["name"],
                "objective": row["objective"], "category": row["category"],
                "status": row["status"], "owner_id": row["owner_id"],
                "scope": json.loads(row["scope_json"]),
                "metadata": json.loads(row["metadata_json"]),
                "created_at": row["created_at"], "updated_at": row["updated_at"],
            }
            if result is not None:
                self._metric(connection, "get_assessment", started, 1, result["organization_id"])
            return result
        finally:
            connection.close()

    def update_assessment_metadata(
        self, assessment_id: str, principal_id: str, *, metadata: dict,
        category: str | None = None, name: str | None = None,
    ) -> None:
        if not isinstance(metadata, dict):
            raise TypeError("assessment metadata must be an object")
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT organization_id,name,category,status,mission_id FROM assessments WHERE id=?",
                (assessment_id,),
            ).fetchone()
            if row is None:
                raise KeyError(assessment_id)
            self._membership(connection, row["organization_id"], principal_id, write=True)
            assignments = ["metadata_json=?", "updated_at=?"]
            params: list[Any] = [_json(metadata), time.time()]
            if category is not None:
                assignments.append("category=?"); params.append(category)
            if name is not None:
                assignments.append("name=?"); params.append(name)
            params.append(assessment_id)
            connection.execute(
                f"UPDATE assessments SET {','.join(assignments)} WHERE id=?", params
            )
            updated_name = row["name"] if name is None else name
            updated_category = row["category"] if category is None else category
            now = time.time()
            connection.execute(
                "UPDATE assessment_records SET label=?,data_json=?,updated_at=? WHERE id=?",
                (updated_name,
                 _json({"mission_id": row["mission_id"], "category": updated_category}),
                 now, f"assessment-node:{assessment_id}"),
            )
            connection.execute(
                "INSERT INTO assessment_events "
                "(id,organization_id,assessment_id,event_type,actor_id,payload_json,occurred_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (_id("assessment-event"), row["organization_id"], assessment_id,
                 "metadata_changed", principal_id,
                 _json({"name": updated_name, "category": updated_category,
                        "metadata": metadata}), now),
            )
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def _asset_node_id(assessment_id: str, asset_id: str) -> str:
        return f"asset-node:{assessment_id}:{asset_id}"

    def update_assessment_status(
        self, assessment_id: str, principal_id: str, *, status: str, note: str = "",
    ) -> None:
        transitions = {
            "draft": {"active", "cancelled", "archived"},
            "active": {"completed", "cancelled", "archived"},
            "completed": {"archived"},
            "cancelled": {"archived"},
            "archived": set(),
        }
        allowed = set(transitions)
        if status not in allowed:
            raise ValueError("unsupported assessment status")
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT organization_id,status FROM assessments WHERE id=?", (assessment_id,)
            ).fetchone()
            if row is None:
                raise KeyError(assessment_id)
            self._membership(connection, row["organization_id"], principal_id, write=True)
            if status == row["status"]:
                connection.commit()
                return
            if status not in transitions[row["status"]]:
                raise ValueError(f"invalid assessment status transition: {row['status']} -> {status}")
            now = time.time()
            connection.execute(
                "UPDATE assessments SET status=?,updated_at=? WHERE id=?",
                (status, now, assessment_id),
            )
            connection.execute(
                "UPDATE assessment_records SET status=?,updated_at=? WHERE id=?",
                (status, now, f"assessment-node:{assessment_id}"),
            )
            connection.execute(
                "INSERT INTO assessment_events "
                "(id,organization_id,assessment_id,event_type,actor_id,payload_json,occurred_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (_id("assessment-event"), row["organization_id"], assessment_id,
                 "status_changed", principal_id,
                 _json({"from": row["status"], "to": status, "note": note}), now),
            )
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def add_assessment_record(
        self, assessment_id: str, principal_id: str, *, record_id: str,
        record_type: str, label: str, data: dict | None = None,
        provenance: dict | None = None, status: str = "active",
        confidence: float | None = None, relevance: float | None = None,
        schema_version: str = "whaxon.assessment-record.v1",
        supersedes_id: str | None = None,
    ) -> None:
        """Persist a typed graph node (goal, hypothesis, fact, evidence, lesson, or knowledge)."""
        record_id = _required_text(record_id, "record id")
        label = _required_text(label, "record label", max_length=1024)
        schema_version = _required_text(schema_version, "record schema version")
        if not isinstance(record_type, str) or record_type not in {"goal", "hypothesis", "fact", "evidence", "lesson",
                               "knowledge", "observation", "finding", "context"}:
            raise ValueError("unsupported assessment record type")
        if status not in {"active", "pending", "accepted", "rejected", "stale", "withdrawn", "inconclusive"}:
            raise ValueError("unsupported graph record status")
        _required_text(assessment_id, "assessment id")
        _required_text(principal_id, "principal id")
        if supersedes_id is not None:
            supersedes_id = _required_text(supersedes_id, "supersedes id")
        confidence = _unit_interval(confidence, "confidence")
        relevance = _unit_interval(relevance, "relevance")
        data = _json_object(data, "record data")
        provenance = _json_object(provenance, "record provenance")
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT organization_id FROM assessments WHERE id=?", (assessment_id,)
            ).fetchone()
            if row is None:
                raise KeyError(assessment_id)
            self._membership(connection, row["organization_id"], principal_id, write=True)
            if supersedes_id is not None:
                if supersedes_id == record_id or connection.execute(
                    "SELECT 1 FROM assessment_records WHERE id=? AND organization_id=? "
                    "AND assessment_id=?",
                    (supersedes_id, row["organization_id"], assessment_id),
                ).fetchone() is None:
                    raise ValueError("supersedes_id must reference a record in this assessment")
            now = time.time()
            connection.execute(
                "INSERT INTO assessment_records "
                "(id,organization_id,assessment_id,record_type,schema_version,label,status,"
                "data_json,provenance_json,confidence,relevance,revision,supersedes_id,created_by,"
                "created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (record_id, row["organization_id"], assessment_id, record_type, schema_version,
                 label, status, _json(data), _json(provenance), confidence,
                 relevance, 1, supersedes_id, principal_id, now, now),
            )
            connection.execute(
                "INSERT INTO assessment_events "
                "(id,organization_id,assessment_id,event_type,actor_id,payload_json,occurred_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (_id("assessment-event"), row["organization_id"], assessment_id,
                 f"{record_type}_recorded", principal_id,
                 _json({"record_id": record_id, "status": status}), now),
            )
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def save_authorized_assessment_plan(
        self, assessment_id: str, principal_id: str, plan: Any,
    ) -> dict:
        """Persist the operator-bound assessment plan as an auditable context record.

        The plan is intentionally stored through the existing assessment record
        boundary so it inherits organization membership checks, revision history,
        and the event journal. Re-saving the same plan ID creates a new revision
        instead of overwriting history.
        """
        serializer = getattr(plan, "to_dict", None)
        if not callable(serializer):
            raise TypeError("plan must provide to_dict()")
        document = serializer()
        if not isinstance(document, dict):
            raise TypeError("serialized plan must be an object")
        record_id = f"authorized-plan:{assessment_id}"
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT organization_id FROM assessments WHERE id=?", (assessment_id,)
            ).fetchone()
            if row is None:
                raise KeyError(assessment_id)
            self._membership(connection, row["organization_id"], principal_id, write=True)
            now = time.time()
            existing = connection.execute(
                "SELECT revision,created_at FROM assessment_records WHERE id=? AND assessment_id=?",
                (record_id, assessment_id),
            ).fetchone()
            revision = int(existing["revision"]) + 1 if existing else 1
            created_at = float(existing["created_at"]) if existing else now
            if existing:
                connection.execute(
                    "UPDATE assessment_records SET data_json=?,provenance_json=?,revision=?,"
                    "updated_at=?,created_by=?,status='active' WHERE id=?",
                    (_json(document), _json({"origin": "authorized_assessment_plan"}),
                     revision, now, principal_id, record_id),
                )
            else:
                connection.execute(
                    "INSERT INTO assessment_records "
                    "(id,organization_id,assessment_id,record_type,schema_version,label,status,"
                    "data_json,provenance_json,revision,created_by,created_at,updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (record_id, row["organization_id"], assessment_id, "context",
                     "whaxon.authorized-assessment-plan.v1", "Authorized assessment plan",
                     "active", _json(document), _json({"origin": "authorized_assessment_plan"}),
                     revision, principal_id, created_at, now),
                )
            connection.execute(
                "INSERT INTO assessment_events "
                "(id,organization_id,assessment_id,event_type,actor_id,payload_json,occurred_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (_id("assessment-event"), row["organization_id"], assessment_id,
                 "authorized_assessment_plan_saved", principal_id,
                 _json({"record_id": record_id, "revision": revision}), now),
            )
            connection.commit()
            return {"record_id": record_id, "revision": revision, "data": document}
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def get_authorized_assessment_plan(
        self, assessment_id: str, principal_id: str,
    ) -> dict | None:
        """Load the latest authorized plan after enforcing organization membership."""
        connection = self._conn()
        try:
            assessment = connection.execute(
                "SELECT organization_id FROM assessments WHERE id=?", (assessment_id,)
            ).fetchone()
            if assessment is None:
                return None
            self._membership(connection, assessment["organization_id"], principal_id)
            row = connection.execute(
                "SELECT data_json,revision,created_at,updated_at FROM assessment_records "
                "WHERE id=? AND assessment_id=? AND record_type='context' AND status='active'",
                (f"authorized-plan:{assessment_id}", assessment_id),
            ).fetchone()
            if row is None:
                return None
            return {
                "record_id": f"authorized-plan:{assessment_id}",
                "revision": row["revision"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "data": json.loads(row["data_json"]),
            }
        finally:
            connection.close()

    def list_assessment_records(
        self, assessment_id: str, principal_id: str, *,
        record_type: str | None = None, status: str | None = None,
        limit: int = 500,
    ) -> list[dict]:
        if type(limit) is not int or not 1 <= limit <= 5000:
            raise ValueError("record limit must be from 1 through 5000")
        connection = self._conn()
        started = time.perf_counter()
        try:
            assessment = connection.execute(
                "SELECT organization_id FROM assessments WHERE id=?", (assessment_id,)
            ).fetchone()
            if assessment is None:
                return []
            self._membership(connection, assessment["organization_id"], principal_id)
            sql = (
                "SELECT id,record_type,schema_version,label,status,data_json,provenance_json,"
                "confidence,relevance,revision,supersedes_id,created_by,created_at,updated_at "
                "FROM assessment_records WHERE assessment_id=?"
            )
            params: list[Any] = [assessment_id]
            if record_type:
                sql += " AND record_type=?"; params.append(record_type)
            if status:
                sql += " AND status=?"; params.append(status)
            sql += " ORDER BY updated_at DESC,id LIMIT ?"; params.append(limit)
            rows = connection.execute(sql, params).fetchall()
            result = [{
                "id": row["id"], "record_type": row["record_type"],
                "schema_version": row["schema_version"], "label": row["label"],
                "status": row["status"], "data": json.loads(row["data_json"]),
                "provenance": json.loads(row["provenance_json"]),
                "confidence": row["confidence"], "relevance": row["relevance"],
                "revision": row["revision"], "supersedes_id": row["supersedes_id"],
                "created_by": row["created_by"], "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            } for row in rows]
            self._metric(connection, "list_assessment_records", started, len(result), assessment["organization_id"])
            return result
        finally:
            connection.close()

    def _upsert_asset(
        self, connection, asset: Asset, principal_id: str, *, ownership: dict | None,
        context: dict | None, fingerprint: dict | None, provenance: dict | None,
        inventory_source_id: str | None = None,
    ) -> tuple[str, bool, bool]:
        if not isinstance(asset, Asset):
            raise TypeError("asset must be an Asset record")
        for value, label in (
            (ownership, "asset ownership"), (context, "asset context"),
            (fingerprint, "asset fingerprint"),
        ):
            if value is not None and not isinstance(value, dict):
                raise TypeError(f"{label} must be an object")
        provenance = _json_object(provenance, "asset provenance")
        row = connection.execute(
            "SELECT organization_id FROM assessments WHERE id=?", (asset.assessment_id,)
        ).fetchone()
        if row is None or row["organization_id"] != asset.organization_id:
            raise ValueError("asset must belong to an assessment in its organization")
        self._membership(connection, asset.organization_id, principal_id, write=True)
        canonical, parsed_kind = normalize_target(asset.target)
        if not canonical or parsed_kind not in {"host", "ip", "url"}:
            raise ValueError("asset target failed canonical identity validation")
        target_kind = asset.target_kind
        # URL vs hostname is an observation form. Once normalized, both refer
        # to the same host asset; type carries the host/service distinction.
        identity_digest = _digest(f"{asset.organization_id}\0{canonical}\0{asset.asset_type}")
        now = time.time()
        existing = connection.execute(
            "SELECT * FROM assets WHERE organization_id=? AND identity_digest=?",
            (asset.organization_id, identity_digest),
        ).fetchone()
        if existing:
            asset_id = existing["id"]
            membership = connection.execute(
                "SELECT removed_at FROM assessment_assets WHERE assessment_id=? AND asset_id=?",
                (asset.assessment_id, asset_id),
            ).fetchone()
            reactivated = membership is not None and membership["removed_at"] is not None
            if membership is None:
                connection.execute(
                    "INSERT INTO assessment_assets "
                    "(assessment_id,asset_id,role,added_by,added_at,manual) VALUES (?,?,?,?,?,?)",
                    (asset.assessment_id, asset_id, "in_scope", principal_id, now,
                     0 if inventory_source_id else 1),
                )
            elif reactivated:
                connection.execute(
                    "UPDATE assessment_assets SET role='in_scope',added_by=?,added_at=?,"
                    "removed_at=NULL,manual=? WHERE assessment_id=? AND asset_id=?",
                    (principal_id, now, 0 if inventory_source_id else 1,
                     asset.assessment_id, asset_id),
                )
            elif inventory_source_id is None:
                connection.execute(
                    "UPDATE assessment_assets SET manual=1 WHERE assessment_id=? AND asset_id=?",
                    (asset.assessment_id, asset_id),
                )
            asset_node_id = self._asset_node_id(asset.assessment_id, asset_id)
            current = connection.execute(
                "SELECT canonical_target,target_kind,asset_type,display_name FROM assets WHERE id=?",
                (asset_id,),
            ).fetchone()
            connection.execute(
                "INSERT OR IGNORE INTO assessment_records "
                "(id,organization_id,assessment_id,record_type,schema_version,label,status,data_json,"
                "provenance_json,created_by,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (asset_node_id, asset.organization_id, asset.assessment_id, "asset",
                 "whaxon.asset-node.v1", asset.display_name or current["canonical_target"], "active",
                 _json({"asset_id": asset_id, "canonical_target": current["canonical_target"],
                        "target_kind": asset.target_kind, "asset_type": current["asset_type"]}),
                 _json(provenance or {}), principal_id, now, now),
            )
            new_values = (
                asset.display_name or existing["display_name"] or current["canonical_target"],
                _json(ownership) if ownership is not None else existing["ownership_json"],
                _json(context) if context is not None else existing["context_json"],
                _json(fingerprint) if fingerprint is not None else existing["fingerprint_json"],
            )
            old_values = (
                existing["display_name"], existing["ownership_json"],
                existing["context_json"], existing["fingerprint_json"],
            )
            changed = tuple(new_values) != tuple(old_values)
            revision = existing["revision"] + int(changed)
            event_type = "relinked" if reactivated else ("updated" if changed else "linked")
            if changed:
                connection.execute(
                    "UPDATE assets SET display_name=?,ownership_json=?,context_json=?,"
                    "fingerprint_json=?,revision=?,updated_at=? WHERE id=?",
                    (*new_values, revision, now, asset_id),
                )
            connection.execute(
                "UPDATE assessment_records SET label=?,data_json=?,provenance_json=?,"
                "revision=?,updated_at=? WHERE id=?",
                (new_values[0], _json({"asset_id": asset_id,
                  "canonical_target": current["canonical_target"],
                  "target_kind": asset.target_kind, "asset_type": current["asset_type"],
                  "ownership": json.loads(new_values[1]),
                  "context": json.loads(new_values[2]),
                  "fingerprint": json.loads(new_values[3])}),
                 _json(provenance or {}), revision, now, asset_node_id),
            )
            if membership is None or reactivated or changed:
                connection.execute(
                    "INSERT INTO assessment_asset_events "
                    "(id,organization_id,assessment_id,asset_id,event_type,actor_id,revision,"
                    "snapshot_json,provenance_json,occurred_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (_id("asset-event"), asset.organization_id, asset.assessment_id, asset_id,
                     event_type, principal_id, revision,
                     _json({"id": asset_id, "canonical_target": current["canonical_target"],
                            "target_kind": asset.target_kind, "asset_type": current["asset_type"],
                            "display_name": new_values[0],
                            "ownership": json.loads(new_values[1]),
                            "context": json.loads(new_values[2]),
                            "fingerprint": json.loads(new_values[3])}),
                     _json(provenance or {}), now),
                )
            return asset_id, False, changed
        ownership = ownership or {}
        context = context or {}
        fingerprint = fingerprint or {}
        connection.execute(
            "INSERT INTO assets "
            "(id,organization_id,canonical_target,target_kind,asset_type,identity_digest,display_name,"
            "ownership_json,context_json,fingerprint_json,revision,created_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (asset.id, asset.organization_id, canonical, target_kind, asset.asset_type,
             identity_digest, asset.display_name, _json(ownership), _json(context),
             _json(fingerprint), 1, now, now),
        )
        connection.execute(
            "INSERT INTO assessment_assets (assessment_id,asset_id,role,added_by,added_at,manual) VALUES (?,?,?,?,?,?)",
            (asset.assessment_id, asset.id, "in_scope", principal_id, now,
             0 if inventory_source_id else 1),
        )
        asset_node_id = self._asset_node_id(asset.assessment_id, asset.id)
        node_data = {
            "asset_id": asset.id, "canonical_target": canonical,
            "target_kind": target_kind, "asset_type": asset.asset_type,
            "ownership": ownership, "context": context,
            "fingerprint": fingerprint,
        }
        connection.execute(
            "INSERT OR IGNORE INTO assessment_records "
            "(id,organization_id,assessment_id,record_type,schema_version,label,status,data_json,"
            "provenance_json,created_by,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (asset_node_id, asset.organization_id, asset.assessment_id, "asset",
             "whaxon.asset-node.v1", asset.display_name or canonical, "active",
             _json(node_data), _json(provenance or {}), principal_id, now, now),
        )
        snapshot = {
            "id": asset.id, "organization_id": asset.organization_id,
            "assessment_id": asset.assessment_id, "canonical_target": canonical,
            "target_kind": target_kind, "asset_type": asset.asset_type,
            "display_name": asset.display_name, "ownership": ownership,
            "context": context, "fingerprint": fingerprint, "revision": 1,
        }
        connection.execute(
            "INSERT INTO assessment_asset_events "
            "(id,organization_id,assessment_id,asset_id,event_type,actor_id,revision,snapshot_json,provenance_json,occurred_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (_id("asset-event"), asset.organization_id, asset.assessment_id, asset.id,
             "created", principal_id, 1, _json(snapshot), _json(provenance), now),
        )
        return asset.id, True, False

    def add_asset(
        self, asset: Asset, principal_id: str, *, ownership: dict | None = None,
        context: dict | None = None, fingerprint: dict | None = None,
        provenance: dict | None = None,
    ) -> str:
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            asset_id, _, _ = self._upsert_asset(
                connection, asset, principal_id, ownership=ownership,
                context=context, fingerprint=fingerprint,
                provenance=provenance,
            )
            connection.commit()
            return asset_id
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def list_assets(
        self, assessment_id: str, principal_id: str, *, asset_type: str | None = None,
        lifecycle_status: str | None = None, query: str | None = None, limit: int = 500,
    ) -> list[dict]:
        if type(limit) is not int or not 1 <= limit <= 5000:
            raise ValueError("asset result limit must be from 1 through 5000")
        if query is not None and not isinstance(query, str):
            raise TypeError("asset search query must be text")
        connection = self._conn()
        started = time.perf_counter()
        try:
            assessment = connection.execute(
                "SELECT organization_id FROM assessments WHERE id=?", (assessment_id,)
            ).fetchone()
            if assessment is None:
                return []
            self._membership(connection, assessment["organization_id"], principal_id)
            where = ["aa.assessment_id=?", "aa.removed_at IS NULL"]
            params: list[Any] = [assessment_id]
            if asset_type is not None:
                where.append("a.asset_type=?")
                params.append(asset_type)
            if lifecycle_status is not None:
                where.append("a.lifecycle_status=?")
                params.append(lifecycle_status)
            if query:
                where.append(
                    "(instr(whaxon_casefold(a.canonical_target),whaxon_casefold(?))>0 "
                    "OR instr(whaxon_casefold(a.display_name),whaxon_casefold(?))>0)"
                )
                params.extend((query, query))
            params.append(limit)
            rows = connection.execute(
                "SELECT a.* FROM assessment_assets aa JOIN assets a ON a.id=aa.asset_id "
                f"WHERE {' AND '.join(where)} ORDER BY a.canonical_target,a.identity_digest LIMIT ?",
                params,
            ).fetchall()
            result = [{
                "id": row["id"], "organization_id": row["organization_id"],
                "canonical_target": row["canonical_target"], "target_kind": row["target_kind"],
                "asset_type": row["asset_type"], "display_name": row["display_name"],
                "lifecycle_status": row["lifecycle_status"],
                "ownership": json.loads(row["ownership_json"]),
                "context": json.loads(row["context_json"]),
                "fingerprint": json.loads(row["fingerprint_json"]),
                "revision": row["revision"], "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            } for row in rows]
            self._metric(connection, "list_assets", started, len(result), assessment["organization_id"])
            return result
        finally:
            connection.close()

    def add_record(
        self, record: GraphRecord, principal_id: str, *, label: str,
        data: dict | None = None, provenance: dict | None = None,
        confidence: float | None = None, relevance: float | None = None,
        status: str = "active",
    ) -> None:
        if not isinstance(record, GraphRecord):
            raise TypeError("graph record must be a GraphRecord")
        if not isinstance(label, str) or not label.strip():
            raise ValueError("graph record and label are required")
        if status not in {"active", "pending", "accepted", "rejected", "stale", "withdrawn", "inconclusive"}:
            raise ValueError("unsupported graph record status")
        confidence = _unit_interval(confidence, "confidence")
        relevance = _unit_interval(relevance, "relevance")
        data = _json_object(data, "record data")
        provenance = _json_object(
            provenance if provenance is not None else {
                "source_record_ids": list(record.source_record_ids),
            },
            "record provenance",
        )
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT organization_id FROM assessments WHERE id=?", (record.assessment_id,)
            ).fetchone()
            if row is None or row["organization_id"] != record.organization_id:
                raise ValueError("graph record assessment identity mismatch")
            self._membership(connection, record.organization_id, principal_id, write=True)
            source_ids = provenance.get("source_record_ids", ())
            if not isinstance(source_ids, (list, tuple)) or any(
                not isinstance(source_id, str) or not source_id.strip()
                for source_id in source_ids
            ):
                raise ValueError("record provenance source_record_ids must be non-empty strings")
            for source_id in source_ids:
                if connection.execute(
                    "SELECT 1 FROM assessment_records WHERE id=? AND organization_id=? "
                    "AND assessment_id=? UNION ALL SELECT 1 FROM assessment_evidence_refs "
                    "WHERE id=? AND organization_id=? AND assessment_id=? LIMIT 1",
                    (source_id, record.organization_id, record.assessment_id,
                     source_id, record.organization_id, record.assessment_id),
                ).fetchone() is None:
                    raise ValueError(f"record provenance source is missing: {source_id}")
            now = time.time()
            connection.execute(
                "INSERT INTO assessment_records "
                "(id,organization_id,assessment_id,record_type,schema_version,label,status,data_json,"
                "provenance_json,confidence,relevance,created_by,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (record.id, record.organization_id, record.assessment_id,
                 record.record_type, record.schema_version, label, status,
                 _json(data), _json(provenance), confidence, relevance, principal_id, now, now),
            )
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def add_relation(self, relation: RecordRelation, principal_id: str, *, provenance: dict | None = None) -> None:
        allowed = {"supports", "contradicts", "context", "derived_from", "depends_on", "related_to"}
        if not isinstance(relation, RecordRelation) or relation.relation_type not in allowed:
            raise ValueError("relation must use a supported evidence graph predicate")
        provenance = _json_object(provenance, "relation provenance")
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            self._membership(connection, relation.organization_id, principal_id, write=True)
            for record_id in (relation.source_id, relation.target_id):
                if connection.execute(
                    "SELECT 1 FROM assessment_records WHERE id=? AND organization_id=? AND assessment_id=?",
                    (record_id, relation.organization_id, relation.assessment_id),
                ).fetchone() is None:
                    raise ValueError("relation endpoint is missing or belongs to another assessment")
            connection.execute(
                "INSERT INTO assessment_relations "
                "(id,organization_id,assessment_id,source_id,relation_type,target_id,provenance_json,created_by,created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (relation.id, relation.organization_id, relation.assessment_id,
                 relation.source_id, relation.relation_type, relation.target_id,
                 _json(provenance), principal_id, time.time()),
            )
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def bind_execution_job(
        self, context: dict, job_id: str, *, tool_id: str, lease_token: str | None = None,
    ) -> dict:
        """Atomically bind a new Engine V2 job to its authorized assessment run.

        The context is persisted by the trusted workflow queue and is never
        accepted from an API request body. This records assessment execution
        context; it does not authenticate ownership of the external target.
        """
        required = ("assessment_id", "organization_id", "mission_id", "principal_id", "run_request_id")
        if not isinstance(context, dict) or any(
            not isinstance(context.get(key), str) or not context[key].strip()
            for key in required
        ):
            raise PermissionError("complete persisted assessment execution context is required")
        if not isinstance(job_id, str) or not job_id.strip():
            raise ValueError("job_id is required")
        if not isinstance(tool_id, str) or not tool_id.strip():
            raise ValueError("tool_id is required")
        job_lookup_key = self._lookup_token("assessment_execution_bindings:job_id", job_id)
        assessment_lookup_key = self._lookup_token(
            "assessment_execution_bindings:assessment_id", context["assessment_id"],
        )
        lock = getattr(self.job_store, "_lock", None) or nullcontext()
        with lock:
            connection = self._conn()
            try:
                connection.execute("BEGIN IMMEDIATE")
                assessment = connection.execute(
                    "SELECT organization_id,mission_id FROM assessments WHERE id=?",
                    (context["assessment_id"],),
                ).fetchone()
                if assessment is None or (
                    assessment["organization_id"] != context["organization_id"]
                    or assessment["mission_id"] != context["mission_id"]
                ):
                    raise PermissionError("assessment execution context no longer matches the persisted assessment")
                mapped = connection.execute(
                    "SELECT id,organization_id FROM assessments WHERE mission_id=?",
                    (context["mission_id"],),
                ).fetchall()
                if len(mapped) != 1 or mapped[0]["id"] != context["assessment_id"]:
                    raise PermissionError("mission does not resolve to exactly one assessment")
                self._membership(
                    connection, context["organization_id"], context["principal_id"], write=True,
                )
                request = connection.execute(
                    "SELECT plan_id,plan_digest,status,execution_context_json "
                    "FROM workflow_run_requests WHERE id=?",
                    (context["run_request_id"],),
                ).fetchone()
                expected_context = {
                    key: context[key] for key in (
                        "assessment_id", "organization_id", "mission_id", "principal_id",
                    )
                }
                try:
                    persisted_context = (
                        json.loads(request["execution_context_json"])
                        if request is not None and request["execution_context_json"] else None
                    )
                except (TypeError, ValueError):
                    persisted_context = None
                plan = None if request is None else connection.execute(
                    "SELECT mission_id,digest FROM workflow_plans WHERE id=?",
                    (request["plan_id"],),
                ).fetchone()
                if (
                    request is None or request["status"] != "running"
                    or persisted_context != expected_context
                    or plan is None or plan["digest"] != request["plan_digest"]
                    or plan["mission_id"] != context["mission_id"]
                ):
                    raise PermissionError("assessment execution context is not bound to a running durable request")
                if connection.execute(
                    "SELECT 1 FROM engine_v2_execution_jobs WHERE job_id=?",
                    (job_id,),
                ).fetchone() is None:
                    raise PermissionError("job is not marked as a supervised Engine V2 execution")
                existing = connection.execute(
                    "SELECT * FROM assessment_execution_bindings WHERE job_lookup_key=?",
                    (job_lookup_key,),
                ).fetchone()
                if existing is not None:
                    import hmac
                    if not hmac.compare_digest(existing["job_id"], job_id):
                        raise PermissionError("assessment execution lookup did not match the stored job")
                    if (
                        existing["assessment_id"] == context["assessment_id"]
                        and existing["organization_id"] == context["organization_id"]
                        and existing["mission_id"] == context["mission_id"]
                        and existing["run_request_id"] == context["run_request_id"]
                        and existing["bound_by"] == context["principal_id"]
                    ):
                        connection.commit()
                        return dict(existing)
                    raise PermissionError("job is already bound to another assessment execution")
                # A pre-existing job is historical or manually imported. Only a
                # job first observed at this trusted preflight can be auto-bound.
                if connection.execute(
                    "SELECT 1 FROM jobs WHERE id=?", (job_id,),
                ).fetchone() is not None:
                    raise PermissionError("pre-existing jobs require an explicit owner/admin import")
                now = time.time()
                binding_id = _id("assessment-execution-binding")
                binding = {
                    "binding_id": binding_id,
                    "job_lookup_key": job_lookup_key,
                    "assessment_lookup_key": assessment_lookup_key,
                    "job_id": job_id,
                    "assessment_id": context["assessment_id"],
                    "organization_id": context["organization_id"],
                    "mission_id": context["mission_id"],
                    "run_request_id": context["run_request_id"],
                    "bound_by": context["principal_id"],
                    "bound_at": now,
                    "binding_kind": "assessment_execution",
                }
                connection.execute(
                    "INSERT INTO assessment_execution_bindings "
                    "(binding_id,job_lookup_key,assessment_lookup_key,job_id,assessment_id,"
                    "organization_id,mission_id,run_request_id,binding_kind,bound_by,bound_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    tuple(binding[key] for key in (
                        "binding_id", "job_lookup_key", "assessment_lookup_key", "job_id",
                        "assessment_id", "organization_id", "mission_id", "run_request_id",
                        "binding_kind", "bound_by", "bound_at",
                    )),
                )
                connection.execute("INSERT INTO jobs (id) VALUES (?)", (job_id,))
                connection.execute(
                    "INSERT INTO assessment_events "
                    "(id,organization_id,assessment_id,event_type,actor_id,payload_json,occurred_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (_id("assessment-event"), context["organization_id"],
                     context["assessment_id"], "assessment_execution_job_bound",
                     context["principal_id"], _json({
                         "job_id": job_id,
                         "tool_id": tool_id,
                         "mission_id": context["mission_id"],
                         "run_request_id": context["run_request_id"],
                         "binding_kind": "assessment_execution",
                         "lease_token_present": bool(lease_token),
                         "external_ownership_authenticated": False,
                     }), now),
                )
                connection.commit()
                return binding
            except Exception:
                if connection.in_transaction:
                    connection.rollback()
                raise
            finally:
                connection.close()

    def bind_job_source(
        self, assessment_id: str, job_id: str, actor_id: str,
    ) -> dict:
        """Record an owner/admin's explicit import of an existing local job.

        actor_id is checked against this service's membership table. That is
        an application-level authorization check, not external identity or
        job ownership authentication.
        """
        if not isinstance(assessment_id, str) or not assessment_id.strip():
            raise ValueError("assessment_id is required")
        if not isinstance(job_id, str) or not job_id.strip():
            raise ValueError("job_id is required")
        if not isinstance(actor_id, str) or not actor_id.strip():
            raise ValueError("actor_id is required")
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            assessment = connection.execute(
                "SELECT organization_id FROM assessments WHERE id=?",
                (assessment_id,),
            ).fetchone()
            if assessment is None:
                raise KeyError(assessment_id)
            organization_id = assessment["organization_id"]
            role = self._membership(connection, organization_id, actor_id)
            if role not in ("owner", "admin"):
                raise PermissionError("only organization owners or admins may bind imported job sources")
            if connection.execute(
                "SELECT 1 FROM jobs WHERE id=?", (job_id,),
            ).fetchone() is None:
                raise ValueError("job source does not exist")
            job_lookup_key = self._lookup_token(
                "assessment_execution_bindings:job_id", job_id,
            )
            execution_owner = connection.execute(
                "SELECT * FROM assessment_execution_bindings WHERE job_lookup_key=?",
                (job_lookup_key,),
            ).fetchone()
            if execution_owner is not None:
                raise PermissionError("assessment-execution jobs cannot be imported as legacy sources")
            job_lookup_key = self._lookup_token(
                "assessment_source_bindings:job_id", job_id,
            )
            existing = connection.execute(
                "SELECT assessment_id,organization_id,job_id,binding_kind,bound_by,bound_at "
                "FROM assessment_source_bindings WHERE assessment_id=? AND job_lookup_key=?",
                (assessment_id, job_lookup_key),
            ).fetchone()
            if existing is not None:
                connection.commit()
                return dict(existing)

            now = time.time()
            binding = {
                "assessment_id": assessment_id,
                "organization_id": organization_id,
                "job_id": job_id,
                "binding_kind": "explicit_import",
                "bound_by": actor_id,
                "bound_at": now,
            }
            connection.execute(
                "INSERT INTO assessment_source_bindings "
                "(binding_id,assessment_id,organization_id,job_lookup_key,job_id,"
                "binding_kind,bound_by,bound_at) VALUES (?,?,?,?,?,?,?,?)",
                (_id("assessment-source-binding"), assessment_id, organization_id,
                 job_lookup_key, job_id, "explicit_import", actor_id, now),
            )
            connection.execute(
                "INSERT INTO assessment_events "
                "(id,organization_id,assessment_id,event_type,actor_id,payload_json,occurred_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (_id("assessment-event"), organization_id, assessment_id,
                 "source_job_bound", actor_id,
                 _json({
                     "job_id": job_id,
                     "binding_kind": "explicit_import",
                     "external_ownership_authenticated": False,
                 }), now),
            )
            connection.commit()
            return binding
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def link_finding(
        self, assessment_id: str, job_id: str, finding_seq: int,
        principal_id: str, *, asset_id: str | None = None,
        relation_type: str = "context", note: str = "",
    ) -> str:
        return self._link_existing_record(
            assessment_id, job_id, finding_seq, "finding", principal_id,
            asset_id=asset_id, relation_type=relation_type, note=note,
        )

    def link_evidence(
        self, assessment_id: str, job_id: str, evidence_seq: int,
        principal_id: str, *, asset_id: str | None = None,
        relation_type: str = "context", note: str = "",
        artifact_bytes: bytes | None = None,
    ) -> str:
        if artifact_bytes is not None and not isinstance(artifact_bytes, bytes):
            raise TypeError("artifact_bytes must be bytes when supplied")
        artifact_sha256 = (
            hashlib.sha256(artifact_bytes).hexdigest()
            if artifact_bytes is not None else None
        )
        return self._link_existing_record(
            assessment_id, job_id, evidence_seq, "evidence", principal_id,
            asset_id=asset_id, relation_type=relation_type, note=note,
            artifact_sha256=artifact_sha256,
        )

    def _link_existing_record(
        self, assessment_id, job_id, source_seq, source_type, principal_id,
        *, asset_id, relation_type, note, artifact_sha256=None,
    ) -> str:
        if type(source_seq) is not int or source_seq < 0:
            raise ValueError("source sequence must be a nonnegative integer")
        if relation_type not in {"supports", "contradicts", "context"}:
            raise ValueError("unsupported evidence relation type")
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            assessment = connection.execute(
                "SELECT organization_id FROM assessments WHERE id=?", (assessment_id,)
            ).fetchone()
            if assessment is None:
                raise KeyError(assessment_id)
            organization_id = assessment["organization_id"]
            self._membership(connection, organization_id, principal_id, write=True)
            assessment_lookup_key = self._lookup_token(
                "assessment_execution_bindings:assessment_id", assessment_id,
            )
            job_lookup_key = self._lookup_token(
                "assessment_execution_bindings:job_id", job_id,
            )
            binding = connection.execute(
                "SELECT 1 FROM assessment_source_bindings "
                "WHERE assessment_id=? AND organization_id=? AND job_lookup_key=? "
                "AND binding_kind='explicit_import' "
                "UNION ALL "
                "SELECT 1 FROM assessment_execution_bindings "
                "WHERE assessment_lookup_key=? AND job_lookup_key=? LIMIT 1",
                (assessment_id, organization_id,
                 self._lookup_token("assessment_source_bindings:job_id", job_id),
                 assessment_lookup_key, job_lookup_key),
            ).fetchone()
            if binding is None:
                raise PermissionError(
                    "job source must be bound to this assessment before linking records"
                )
            if source_type not in {"finding", "evidence"}:
                raise ValueError("unsupported source type")
            table = "findings" if source_type == "finding" else "evidence"
            source_data = connection.execute(
                f"SELECT * FROM {table} WHERE job_id=? AND seq=?",
                (job_id, source_seq),
            ).fetchone()
            if source_data is None:
                raise ValueError(f"{source_type} source record does not exist")
            if asset_id is not None and connection.execute(
                "SELECT 1 FROM assessment_assets WHERE assessment_id=? AND asset_id=? AND removed_at IS NULL",
                (assessment_id, asset_id),
            ).fetchone() is None:
                raise ValueError("asset is not part of this assessment")
            source_digest = _source_row_digest(source_type, source_data)
            source_added_at = source_data["added_at"] if source_type == "evidence" else None
            linked_at = time.time()
            ref_id = _id("evidence-ref")
            connection.execute(
                "INSERT INTO assessment_evidence_refs "
                "(id,organization_id,assessment_id,asset_id,source_type,job_id,source_seq,relation_type,note,acquired_at,artifact_sha256,source_added_at,linked_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (ref_id, organization_id, assessment_id, asset_id, source_type,
                 job_id, source_seq, relation_type, note,
                 source_added_at if source_added_at is not None else linked_at,
                 artifact_sha256, source_added_at, linked_at),
            )
            now = time.time()
            connection.execute(
                "INSERT INTO assessment_records "
                "(id,organization_id,assessment_id,record_type,schema_version,label,status,data_json,"
                "provenance_json,created_by,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (ref_id, organization_id, assessment_id,
                 "finding_observation" if source_type == "finding" else "evidence_reference",
                 "whaxon.evidence-ref.v1", f"{source_type} {job_id}:{source_seq}",
                 "active", _json({"source_type": source_type, "job_id": job_id,
                                  "source_seq": source_seq, "source_digest": source_digest}),
                 _json({"source_id": job_id, "source_seq": source_seq,
                        "artifact_sha256": artifact_sha256}), principal_id, now, now),
            )
            if asset_id:
                connection.execute(
                    "INSERT INTO assessment_relations "
                    "(id,organization_id,assessment_id,source_id,relation_type,target_id,provenance_json,created_by,created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (_id("relation"), organization_id, assessment_id,
                     self._asset_node_id(assessment_id, asset_id), relation_type, ref_id,
                     _json({"job_id": job_id, "source_seq": source_seq, "source_digest": source_digest}),
                     principal_id, now),
                )
            connection.commit()
            return ref_id
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def record_outcome(
        self, outcome: AssessmentOutcome, principal_id: str, *,
        unresolved: bool = False, reason: str = "",
    ) -> None:
        if not isinstance(outcome, AssessmentOutcome):
            raise TypeError("outcome must be an AssessmentOutcome")
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT organization_id FROM assessments WHERE id=?", (outcome.assessment_id,)
            ).fetchone()
            if row is None or row["organization_id"] != outcome.organization_id:
                raise ValueError("outcome assessment identity mismatch")
            self._membership(connection, outcome.organization_id, principal_id, write=True)
            for source_id in outcome.source_record_ids:
                if connection.execute(
                    "SELECT 1 FROM assessment_records WHERE id=? AND organization_id=? AND assessment_id=?",
                    (source_id, outcome.organization_id, outcome.assessment_id),
                ).fetchone() is None and connection.execute(
                    "SELECT 1 FROM assessment_evidence_refs WHERE id=? AND organization_id=? AND assessment_id=?",
                    (source_id, outcome.organization_id, outcome.assessment_id),
                ).fetchone() is None:
                    raise ValueError(f"outcome source record is missing: {source_id}")
            connection.execute(
                "INSERT INTO assessment_outcomes "
                "(id,organization_id,assessment_id,outcome,summary,unresolved,reason,source_record_ids_json,recorded_by,recorded_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (outcome.id, outcome.organization_id, outcome.assessment_id,
                 outcome.outcome, outcome.summary, int(unresolved), reason,
                 _json(list(outcome.source_record_ids)), principal_id, outcome.recorded_at),
            )
            connection.execute(
                "INSERT INTO assessment_outcome_events "
                "(id,organization_id,assessment_id,outcome_id,event_type,actor_id,payload_json,occurred_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (_id("outcome-event"), outcome.organization_id, outcome.assessment_id,
                 outcome.id, "recorded", principal_id,
                 _json({"outcome": outcome.outcome, "unresolved": unresolved,
                        "source_record_ids": list(outcome.source_record_ids)}),
                 time.time()),
            )
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def list_unresolved_outcomes(self, assessment_id: str, principal_id: str) -> list[dict]:
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT organization_id FROM assessments WHERE id=?", (assessment_id,)
            ).fetchone()
            if row is None:
                return []
            self._membership(connection, row["organization_id"], principal_id)
            rows = connection.execute(
                "SELECT id,outcome,summary,reason,source_record_ids_json,recorded_by,recorded_at "
                "FROM assessment_outcomes WHERE assessment_id=? AND unresolved=1 ORDER BY recorded_at",
                (assessment_id,),
            ).fetchall()
            return [{
                "id": r["id"], "outcome": r["outcome"], "summary": r["summary"],
                "reason": r["reason"], "source_record_ids": json.loads(r["source_record_ids_json"]),
                "recorded_by": r["recorded_by"], "recorded_at": r["recorded_at"],
            } for r in rows]
        finally:
            connection.close()

    def resolve_outcome(self, outcome_id: str, principal_id: str, *, note: str) -> None:
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT organization_id FROM assessment_outcomes WHERE id=?", (outcome_id,)
            ).fetchone()
            if row is None:
                raise KeyError(outcome_id)
            self._membership(connection, row["organization_id"], principal_id, write=True)
            cursor = connection.execute(
                "UPDATE assessment_outcomes SET unresolved=0,resolved_by=?,resolved_at=?,resolution_note=? "
                "WHERE id=? AND unresolved=1",
                (principal_id, time.time(), note, outcome_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("outcome is already resolved")
            row = connection.execute(
                "SELECT assessment_id,organization_id FROM assessment_outcomes WHERE id=?", (outcome_id,)
            ).fetchone()
            connection.execute(
                "INSERT INTO assessment_outcome_events "
                "(id,organization_id,assessment_id,outcome_id,event_type,actor_id,payload_json,occurred_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (_id("outcome-event"), row["organization_id"],
                 row["assessment_id"], outcome_id, "resolved", principal_id,
                 _json({"resolution_note": note}), time.time()),
            )
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def asset_history(self, assessment_id: str, asset_id: str, principal_id: str) -> list[dict]:
        connection = self._conn()
        try:
            row = connection.execute(
                "SELECT organization_id FROM assessments WHERE id=?", (assessment_id,)
            ).fetchone()
            if row is None:
                return []
            self._membership(connection, row["organization_id"], principal_id)
            events = connection.execute(
                "SELECT event_type,actor_id,revision,snapshot_json,provenance_json,occurred_at "
                "FROM assessment_asset_events WHERE assessment_id=? AND asset_id=? ORDER BY occurred_at,id",
                (assessment_id, asset_id),
            ).fetchall()
            return [{
                "event_type": e["event_type"], "actor_id": e["actor_id"],
                "revision": e["revision"], "snapshot": json.loads(e["snapshot_json"]),
                "provenance": json.loads(e["provenance_json"]), "occurred_at": e["occurred_at"],
            } for e in events]
        finally:
            connection.close()

    def _metric(
        self, connection, operation: str, started: float, row_count: int,
        organization_id: str,
    ) -> None:
        connection.execute(
            "INSERT INTO assessment_query_metrics(organization_id,operation,elapsed_ms,row_count,recorded_at) "
            "VALUES (?,?,?,?,?)",
            (organization_id, operation, max(0.0, (time.perf_counter() - started) * 1000),
             row_count, time.time()),
        )

    def query_metrics(
        self, organization_id: str, principal_id: str, *, limit: int = 100,
    ) -> list[dict]:
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("metrics limit must be from 1 through 1000")
        connection = self._conn()
        try:
            role = self._membership(connection, organization_id, principal_id)
            if role not in ("owner", "admin"):
                raise PermissionError("organization administrator access required")
            rows = connection.execute(
                "SELECT operation,elapsed_ms,row_count,recorded_at FROM assessment_query_metrics "
                "WHERE organization_id=? ORDER BY id DESC LIMIT ?", (organization_id, limit),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            connection.close()

    def update_asset(
        self, assessment_id: str, asset_id: str, principal_id: str, *,
        display_name: str | None = None, lifecycle_status: str | None = None,
        ownership: dict | None = None, context: dict | None = None,
        fingerprint: dict | None = None, provenance: dict | None = None,
    ) -> int:
        allowed_status = {"active", "inactive", "retired", "unknown"}
        if lifecycle_status is not None and lifecycle_status not in allowed_status:
            raise ValueError("unsupported asset lifecycle status")
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT a.* FROM assessment_assets aa JOIN assets a ON a.id=aa.asset_id "
                "WHERE aa.assessment_id=? AND aa.asset_id=? AND aa.removed_at IS NULL",
                (assessment_id, asset_id),
            ).fetchone()
            if row is None:
                raise KeyError(asset_id)
            self._membership(connection, row["organization_id"], principal_id, write=True)
            revision = row["revision"] + 1
            new_display = row["display_name"] if display_name is None else display_name
            new_status = row["lifecycle_status"] if lifecycle_status is None else lifecycle_status
            new_ownership = json.loads(row["ownership_json"]) if ownership is None else ownership
            new_context = json.loads(row["context_json"]) if context is None else context
            new_fingerprint = json.loads(row["fingerprint_json"]) if fingerprint is None else fingerprint
            if any(not isinstance(value, dict) for value in (new_ownership, new_context, new_fingerprint)):
                raise TypeError("asset ownership, context, and fingerprint values must be objects")
            now = time.time()
            connection.execute(
                "UPDATE assets SET display_name=?,lifecycle_status=?,ownership_json=?,context_json=?,"
                "fingerprint_json=?,revision=?,updated_at=? WHERE id=?",
                (new_display, new_status, _json(new_ownership), _json(new_context),
                 _json(new_fingerprint), revision, now, asset_id),
            )
            snapshot = {
                "id": asset_id, "organization_id": row["organization_id"],
                "assessment_id": assessment_id, "canonical_target": row["canonical_target"],
                "target_kind": row["target_kind"], "asset_type": row["asset_type"],
                "display_name": new_display, "lifecycle_status": new_status,
                "ownership": new_ownership, "context": new_context,
                "fingerprint": new_fingerprint, "revision": revision,
            }
            connection.execute(
                "INSERT INTO assessment_asset_events "
                "(id,organization_id,assessment_id,asset_id,event_type,actor_id,revision,"
                "snapshot_json,provenance_json,occurred_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (_id("asset-event"), row["organization_id"], assessment_id, asset_id,
                 "updated", principal_id, revision, _json(snapshot),
                 _json(provenance or {}), now),
            )
            connection.execute(
                "UPDATE assessment_records SET label=?,data_json=?,revision=?,updated_at=? WHERE id=?",
                (new_display, _json({
                    "asset_id": asset_id, "canonical_target": row["canonical_target"],
                    "target_kind": row["target_kind"], "asset_type": row["asset_type"],
                    "lifecycle_status": new_status, "ownership": new_ownership,
                    "context": new_context, "fingerprint": new_fingerprint,
                }), revision, now, self._asset_node_id(assessment_id, asset_id)),
            )
            connection.commit()
            return revision
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def asset_context(self, assessment_id: str, asset_id: str, principal_id: str) -> dict:
        connection = self._conn()
        started = time.perf_counter()
        try:
            assessment = connection.execute(
                "SELECT organization_id FROM assessments WHERE id=?", (assessment_id,)
            ).fetchone()
            if assessment is None:
                raise KeyError(assessment_id)
            self._membership(connection, assessment["organization_id"], principal_id)
            asset_row = connection.execute(
                "SELECT a.* FROM assets a JOIN assessment_assets aa ON aa.asset_id=a.id "
                "WHERE aa.assessment_id=? AND aa.asset_id=? AND aa.removed_at IS NULL",
                (assessment_id, asset_id),
            ).fetchone()
            if asset_row is None:
                raise KeyError(asset_id)
            records = connection.execute(
                "SELECT id,record_type,label,status,data_json,provenance_json,confidence,relevance,updated_at "
                "FROM assessment_records WHERE assessment_id=? AND id IN ("
                "SELECT source_id FROM assessment_relations WHERE target_id=? UNION "
                "SELECT target_id FROM assessment_relations WHERE source_id=?) ORDER BY updated_at DESC",
                (assessment_id, self._asset_node_id(assessment_id, asset_id),
                 self._asset_node_id(assessment_id, asset_id)),
            ).fetchall()
            refs = connection.execute(
                "SELECT id,source_type,job_id,source_seq,relation_type,note,acquired_at,source_added_at,linked_at,artifact_sha256 "
                "FROM assessment_evidence_refs WHERE assessment_id=? AND asset_id=? ORDER BY acquired_at DESC",
                (assessment_id, asset_id),
            ).fetchall()
            result = {
                "asset": {
                    "id": asset_row["id"], "canonical_target": asset_row["canonical_target"],
                    "target_kind": asset_row["target_kind"], "asset_type": asset_row["asset_type"],
                    "display_name": asset_row["display_name"], "lifecycle_status": asset_row["lifecycle_status"],
                    "ownership": json.loads(asset_row["ownership_json"]),
                    "context": json.loads(asset_row["context_json"]),
                    "fingerprint": json.loads(asset_row["fingerprint_json"]),
                    "revision": asset_row["revision"],
                },
                "records": [{
                    "id": r["id"], "record_type": r["record_type"], "label": r["label"],
                    "status": r["status"], "data": json.loads(r["data_json"]),
                    "provenance": json.loads(r["provenance_json"]),
                    "confidence": r["confidence"], "relevance": r["relevance"],
                    "updated_at": r["updated_at"],
                } for r in records],
                "evidence_refs": [dict(row) for row in refs],
            }
            self._metric(connection, "asset_context", started, len(records) + len(refs), assessment["organization_id"])
            return result
        finally:
            connection.close()

    def create_template(
        self, organization_id: str, principal_id: str, *, name: str,
        category: str, version: int, description: str, template: dict,
        template_id: str | None = None,
    ) -> str:
        if type(version) is not int or version < 1:
            raise ValueError("template version must be a positive integer")
        if not isinstance(template, dict):
            raise TypeError("template must be a JSON object")
        connection = self._conn()
        try:
            self._membership(connection, organization_id, principal_id, write=True)
            template_id = template_id or _id("template")
            connection.execute(
                "INSERT INTO assessment_templates "
                "(id,organization_id,name,category,version,description,template_json,created_by,created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (template_id, organization_id, name, category, version, description,
                 _json(template), principal_id, time.time()),
            )
            return template_id
        finally:
            connection.close()

    def instantiate_template(
        self, template_id: str, assessment: Assessment, principal_id: str, *,
        objective: str = "", scope: dict | None = None, metadata: dict | None = None,
    ) -> dict:
        if not isinstance(assessment, Assessment):
            raise TypeError("assessment must be an Assessment record")
        if assessment.status != "draft":
            raise ValueError("assessments must be created in draft status")
        if scope is not None and not isinstance(scope, dict):
            raise TypeError("assessment scope must be an object")
        if metadata is not None and not isinstance(metadata, dict):
            raise TypeError("assessment metadata must be an object")
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            template = connection.execute(
                "SELECT organization_id,name,category,version,template_json,status FROM assessment_templates WHERE id=?",
                (template_id,),
            ).fetchone()
            if template is None or template["status"] != "active":
                raise KeyError(template_id)
            if template["organization_id"] != assessment.organization_id:
                raise PermissionError("template is outside the assessment organization")
            self._membership(connection, assessment.organization_id, principal_id, write=True)
            template_data = json.loads(template["template_json"])
            if not isinstance(template_data, dict):
                raise ValueError("template content must be an object")
            assets = template_data.get("assets", [])
            records = template_data.get("records", [])
            relations = template_data.get("relations", [])
            if not all(isinstance(value, list) for value in (assets, records, relations)):
                raise ValueError("template assets, records, and relations must be arrays")
            objective_value = objective or template_data.get("objective", "")
            if not isinstance(objective_value, str):
                raise ValueError("template objective must be text")
            scope_value = scope if scope is not None else template_data.get("scope", {})
            if not isinstance(scope_value, dict):
                raise ValueError("template scope must be an object")
            combined = dict(template_data.get("metadata") or {})
            combined.update(metadata or {})
            template_digest = _digest(_json(template_data))
            combined["template_instance"] = {
                "template_id": template_id, "version": template["version"],
                "digest": template_digest,
            }
            now = time.time()
            connection.execute(
                "INSERT INTO assessments "
                "(id,organization_id,mission_id,name,objective,category,status,owner_id,scope_json,metadata_json,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (assessment.id, assessment.organization_id, None, assessment.name, objective_value,
                 template["category"], "draft", principal_id, _json(scope_value), _json(combined), now, now),
            )
            assessment_node_id = f"assessment-node:{assessment.id}"
            connection.execute(
                "INSERT INTO assessment_records "
                "(id,organization_id,assessment_id,record_type,schema_version,label,status,data_json,"
                "provenance_json,created_by,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (assessment_node_id, assessment.organization_id, assessment.id, "assessment",
                 assessment.schema_version, assessment.name, "draft",
                 _json({"mission_id": None, "category": template["category"]}),
                 _json({"origin": "assessment_template", "template_id": template_id,
                        "template_version": template["version"], "template_digest": template_digest}),
                 principal_id, now, now),
            )
            key_map = {"assessment": assessment_node_id}
            if objective_value.strip():
                goal_id = f"goal-node:{assessment.id}"
                connection.execute(
                    "INSERT INTO assessment_records "
                    "(id,organization_id,assessment_id,record_type,schema_version,label,status,data_json,"
                    "provenance_json,created_by,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (goal_id, assessment.organization_id, assessment.id, "goal", "whaxon.goal.v1",
                     objective_value, "active", _json({"objective": objective_value}),
                     _json({"origin": "assessment_template_objective", "template_id": template_id}),
                     principal_id, now, now),
                )
                key_map["objective"] = goal_id
                connection.execute(
                    "INSERT INTO assessment_relations "
                    "(id,organization_id,assessment_id,source_id,relation_type,target_id,provenance_json,created_by,created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (_id("relation"), assessment.organization_id, assessment.id, assessment_node_id,
                     "depends_on", goal_id, _json({"origin": "assessment_template_objective",
                                                   "template_id": template_id}), principal_id, now),
                )
            for item in assets:
                if not isinstance(item, dict) or not isinstance(item.get("key"), str) or not item["key"].strip():
                    raise ValueError("template assets require a stable key")
                key = item["key"]
                if key in key_map or not isinstance(item.get("target"), str):
                    raise ValueError("template asset keys must be unique and include a target")
                asset = Asset(
                    id=_id("asset"), organization_id=assessment.organization_id,
                    assessment_id=assessment.id, target=item["target"],
                    asset_type=item.get("asset_type", "unknown"),
                    display_name=item.get("display_name", ""), target_kind=item.get("target_kind"),
                )
                asset_id, _, _ = self._upsert_asset(
                    connection, asset, principal_id,
                    ownership=item.get("ownership", {}), context=item.get("context", {}),
                    fingerprint=item.get("fingerprint", {}),
                    provenance={"origin": "assessment_template", "template_id": template_id,
                               "template_version": template["version"], "template_key": key},
                )
                key_map[key] = self._asset_node_id(assessment.id, asset_id)
            for item in records:
                if not isinstance(item, dict) or not isinstance(item.get("key"), str) or not item["key"].strip():
                    raise ValueError("template records require a stable key")
                key = item["key"]
                if key in key_map:
                    raise ValueError("template record keys must be unique")
                record_id = _id("record")
                record_type = item.get("record_type")
                label = item.get("label")
                data = item.get("data", {})
                provenance = item.get("provenance", {})
                if not isinstance(record_type, str) or not record_type.strip() or not isinstance(label, str):
                    raise ValueError("template records require record_type and label")
                if not isinstance(data, dict) or not isinstance(provenance, dict):
                    raise ValueError("template record data and provenance must be objects")
                connection.execute(
                    "INSERT INTO assessment_records "
                    "(id,organization_id,assessment_id,record_type,schema_version,label,status,data_json,"
                    "provenance_json,confidence,relevance,created_by,created_at,updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (record_id, assessment.organization_id, assessment.id, record_type,
                     item.get("schema_version", "whaxon.assessment-record.v1"), label,
                     item.get("status", "active"), _json(data),
                     _json({**provenance, "template_id": template_id,
                            "template_version": template["version"], "template_key": key}),
                     item.get("confidence"), item.get("relevance"), principal_id, now, now),
                )
                key_map[key] = record_id
            for item in relations:
                if not isinstance(item, dict):
                    raise ValueError("template relations must be objects")
                source_key = item.get("source_key")
                target_key = item.get("target_key")
                relation_type = item.get("relation_type")
                if source_key not in key_map or target_key not in key_map or not isinstance(relation_type, str):
                    raise ValueError("template relation endpoints must reference instantiated records")
                connection.execute(
                    "INSERT INTO assessment_relations "
                    "(id,organization_id,assessment_id,source_id,relation_type,target_id,provenance_json,created_by,created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (_id("relation"), assessment.organization_id, assessment.id, key_map[source_key],
                     relation_type, key_map[target_key],
                     _json({"origin": "assessment_template", "template_id": template_id,
                            "template_version": template["version"], **(item.get("provenance") or {})}),
                     principal_id, now),
                )
            connection.execute(
                "INSERT INTO assessment_events "
                "(id,organization_id,assessment_id,event_type,actor_id,payload_json,occurred_at) VALUES (?,?,?,?,?,?,?)",
                (_id("assessment-event"), assessment.organization_id, assessment.id,
                 "created_from_template", principal_id,
                 _json({"template_id": template_id, "template_version": template["version"],
                        "template_digest": template_digest, "record_count": len(records),
                        "asset_count": len(assets), "relation_count": len(relations)}), now),
            )
            connection.commit()
            return {"id": assessment.id, "organization_id": assessment.organization_id,
                    "name": assessment.name, "objective": objective_value,
                    "category": template["category"], "status": "draft", "owner_id": principal_id,
                    "scope": scope_value, "metadata": combined, "template_id": template_id,
                    "template_version": template["version"], "template_digest": template_digest,
                    "created_at": now, "updated_at": now}
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def sync_inventory_snapshot(
        self, assessment_id: str, source_id: str, source_version: str,
        assets: list[Asset], principal_id: str, *, complete: bool = False,
        source_metadata: dict | None = None,
    ) -> dict:
        if not isinstance(assets, list) or any(not isinstance(item, Asset) for item in assets):
            raise TypeError("assets must be a list of typed Asset records")
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError("inventory source_id is required")
        if not isinstance(source_version, str) or not source_version.strip():
            raise ValueError("inventory source_version is required")
        if type(complete) is not bool:
            raise TypeError("complete must be a boolean")
        source_metadata = _json_object(source_metadata, "inventory source metadata")
        assessment = self.get_assessment(assessment_id, principal_id)
        if assessment is None:
            raise KeyError(assessment_id)
        if any(
            asset.assessment_id != assessment_id
            or asset.organization_id != assessment["organization_id"]
            for asset in assets
        ):
            raise ValueError("inventory snapshot asset identity does not match assessment")
        normalized = sorted(
            [{"target": a.target, "target_kind": a.target_kind,
              "asset_type": a.asset_type, "display_name": a.display_name}
             for a in assets],
            key=lambda item: (item["target"], item["target_kind"], item["asset_type"]),
        )
        # Completeness changes lifecycle semantics even when the asset set is
        # identical, so it is part of snapshot identity.
        digest = _digest(_json({
            "assets": normalized, "complete": complete,
            "source_version": source_version,
            "source_metadata": source_metadata,
        }))
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            self._membership(connection, assessment["organization_id"], principal_id, write=True)
            previous = connection.execute(
                "SELECT id,snapshot_digest,complete,added_count,updated_count,unchanged_count,removed_count "
                "FROM inventory_syncs WHERE assessment_id=? AND source_id=? "
                "ORDER BY imported_at DESC,id DESC LIMIT 1",
                (assessment_id, source_id),
            ).fetchone()
            if previous and previous["snapshot_digest"] == digest and bool(previous["complete"]) == complete:
                connection.commit()
                return {"sync_id": previous["id"], "digest": digest, "duplicate": True,
                        "added": previous["added_count"], "updated": previous["updated_count"],
                        "unchanged": previous["unchanged_count"], "removed": previous["removed_count"]}
            prior_ids = {
                row["asset_id"] for row in connection.execute(
                    "SELECT asset_id FROM inventory_asset_sources "
                    "WHERE assessment_id=? AND source_id=? AND active=1",
                    (assessment_id, source_id),
                ).fetchall()
            }
            present_ids = set()
            added = unchanged = updated = 0
            for asset in assets:
                asset_id, created, was_updated = self._upsert_asset(
                    connection, asset, principal_id, ownership=None, context=None,
                    fingerprint=None, provenance={"source_id": source_id, "source_version": source_version},
                    inventory_source_id=source_id,
                )
                present_ids.add(asset_id)
                now = time.time()
                connection.execute(
                    "INSERT INTO inventory_asset_sources "
                    "(assessment_id,source_id,asset_id,active,first_seen,last_seen) "
                    "VALUES (?,?,?,1,?,?) ON CONFLICT(assessment_id,source_id,asset_id) "
                    "DO UPDATE SET active=1,last_seen=excluded.last_seen",
                    (assessment_id, source_id, asset_id, now, now),
                )
                if created:
                    added += 1
                elif was_updated:
                    updated += 1
                else:
                    unchanged += 1
            removed_ids = prior_ids - present_ids if complete else set()
            for asset_id in removed_ids:
                connection.execute(
                    "UPDATE inventory_asset_sources SET active=0,last_seen=? "
                    "WHERE assessment_id=? AND source_id=? AND asset_id=?",
                    (time.time(), assessment_id, source_id, asset_id),
                )
                still_source_managed = connection.execute(
                    "SELECT 1 FROM inventory_asset_sources WHERE assessment_id=? AND asset_id=? AND active=1 LIMIT 1",
                    (assessment_id, asset_id),
                ).fetchone()
                membership = connection.execute(
                    "SELECT manual FROM assessment_assets WHERE assessment_id=? AND asset_id=?",
                    (assessment_id, asset_id),
                ).fetchone()
                if membership is not None and not membership["manual"] and still_source_managed is None:
                    removed_at = time.time()
                    cursor = connection.execute(
                        "UPDATE assessment_assets SET removed_at=? "
                        "WHERE assessment_id=? AND asset_id=? AND removed_at IS NULL",
                        (removed_at, assessment_id, asset_id),
                    )
                    if cursor.rowcount:
                        asset_row = connection.execute(
                            "SELECT * FROM assets WHERE id=? AND organization_id=?",
                            (asset_id, assessment["organization_id"]),
                        ).fetchone()
                        if asset_row is not None:
                            connection.execute(
                                "INSERT INTO assessment_asset_events "
                                "(id,organization_id,assessment_id,asset_id,event_type,actor_id,revision,"
                                "snapshot_json,provenance_json,occurred_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                (_id("asset-event"), assessment["organization_id"], assessment_id,
                                 asset_id, "removed", principal_id, asset_row["revision"],
                                 _json({
                                     "id": asset_id,
                                     "organization_id": assessment["organization_id"],
                                     "assessment_id": assessment_id,
                                     "canonical_target": asset_row["canonical_target"],
                                     "target_kind": asset_row["target_kind"],
                                     "asset_type": asset_row["asset_type"],
                                     "display_name": asset_row["display_name"],
                                     "lifecycle_status": asset_row["lifecycle_status"],
                                     "ownership": json.loads(asset_row["ownership_json"]),
                                     "context": json.loads(asset_row["context_json"]),
                                     "fingerprint": json.loads(asset_row["fingerprint_json"]),
                                     "revision": asset_row["revision"],
                                     "removed_at": removed_at,
                                 }),
                                 _json({"source_id": source_id, "source_version": source_version,
                                        "snapshot_digest": digest,
                                        "reason": "complete_inventory_snapshot_absent"}),
                                 removed_at),
                            )
            sync_id = _id("inventory-sync")
            connection.execute(
                "INSERT INTO inventory_syncs "
                "(id,organization_id,assessment_id,source_id,source_version,snapshot_digest,complete,added_count,updated_count,"
                "unchanged_count,removed_count,source_metadata_json,imported_by,imported_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (sync_id, assessment["organization_id"], assessment_id, source_id, source_version,
                 digest, int(complete), added, updated, unchanged, len(removed_ids),
                 _json(source_metadata), principal_id, time.time()),
            )
            connection.commit()
            return {"sync_id": sync_id, "digest": digest, "duplicate": False,
                    "added": added, "updated": updated, "unchanged": unchanged,
                    "removed": len(removed_ids)}
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def store_lesson(self, lesson, principal_id: str) -> str:
        from .lesson_records import LessonRecord

        if not isinstance(lesson, LessonRecord):
            raise TypeError("lesson must be a LessonRecord")
        if lesson.created_by != principal_id:
            raise PermissionError("lesson creator must match the authenticated principal")
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            assessment = connection.execute(
                "SELECT organization_id FROM assessments WHERE id=?", (lesson.assessment_id,)
            ).fetchone()
            if assessment is None:
                raise KeyError(lesson.assessment_id)
            organization_id = assessment["organization_id"]
            self._membership(connection, organization_id, principal_id, write=True)
            for reference in lesson.source_refs:
                source_record = connection.execute(
                    "SELECT * FROM assessment_records WHERE id=? AND assessment_id=? AND organization_id=?",
                    (reference.record_id, lesson.assessment_id, organization_id),
                ).fetchone()
                evidence_ref = connection.execute(
                    "SELECT 1 FROM assessment_evidence_refs WHERE id=? AND assessment_id=? AND organization_id=?",
                    (reference.record_id, lesson.assessment_id, organization_id),
                ).fetchone()
                if source_record is None:
                    raise ValueError(f"lesson source reference is missing: {reference.record_id}")
                if source_record["record_type"] != reference.record_type:
                    raise ValueError(f"lesson source type does not match: {reference.record_id}")
                is_evidence_record = source_record["record_type"] in {
                    "finding_observation", "evidence_reference",
                }
                if bool(evidence_ref) != is_evidence_record:
                    raise ValueError(f"lesson source evidence binding is inconsistent: {reference.record_id}")
                if _assessment_record_digest(source_record) != reference.record_digest:
                    raise ValueError(f"lesson source digest does not match: {reference.record_id}")
            latest = connection.execute(
                "SELECT version,revision_id FROM assessment_lessons "
                "WHERE assessment_id=? AND lesson_id=? ORDER BY version DESC LIMIT 1",
                (lesson.assessment_id, lesson.lesson_id),
            ).fetchone()
            if lesson.version == 1:
                if latest is not None or lesson.supersedes_revision_id is not None:
                    raise ValueError("first lesson revision cannot supersede an existing revision")
            elif (latest is None or latest["version"] != lesson.version - 1
                  or latest["revision_id"] != lesson.supersedes_revision_id):
                raise ValueError("lesson revision must supersede the immediately preceding revision")
            payload = lesson.to_dict()
            connection.execute(
                "INSERT INTO assessment_lessons "
                "(revision_id,organization_id,assessment_id,lesson_id,version,review_state,outcome,record_json,created_by,created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (lesson.revision_id, organization_id, lesson.assessment_id,
                 lesson.lesson_id, lesson.version, lesson.review_state, lesson.outcome,
                 _json(payload), lesson.created_by, time.time()),
            )
            connection.execute(
                "INSERT INTO assessment_lesson_events "
                "(id,organization_id,assessment_id,lesson_id,revision_id,event_type,actor_id,payload_json,occurred_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (_id("lesson-event"), organization_id, lesson.assessment_id, lesson.lesson_id,
                 lesson.revision_id, "created", principal_id, _json({"review_state": lesson.review_state}),
                 time.time()),
            )
            connection.commit()
            return lesson.revision_id
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def planning_lessons_for_mission(
        self, mission_id: str, principal_id: str, target: str,
        capability_ids: tuple[str, ...] | list[str], *, limit: int = 6,
    ) -> list[dict]:
        """Build bounded, read-only lesson context for one authorized mission target."""
        for value, label in ((mission_id, "mission_id"), (principal_id, "principal_id"),
                             (target, "target")):
            if not isinstance(value, str) or not value.strip() or value != value.strip():
                raise ValueError(f"{label} must be normalized non-empty text")
        if (
            not isinstance(capability_ids, (tuple, list))
            or len(capability_ids) > 32
            or any(not isinstance(value, str) or not value.strip() for value in capability_ids)
        ):
            raise ValueError("capability_ids must contain at most 32 non-empty strings")
        if type(limit) is not int or not 1 <= limit <= 12:
            raise ValueError("lesson context limit must be from 1 through 12")
        canonical_target, _ = normalize_target(target)
        connection = self._conn()
        try:
            assessments = connection.execute(
                "SELECT a.id FROM assessments a "
                "JOIN organization_memberships m ON m.organization_id=a.organization_id "
                "WHERE a.mission_id=? AND m.principal_id=? ORDER BY a.id LIMIT 2",
                (mission_id, principal_id),
            ).fetchall()
            if not assessments:
                return []
            if len(assessments) != 1:
                raise ValueError("mission has multiple authorized assessments; lesson context is ambiguous")
            assessment_id = assessments[0]["id"]
            asset = connection.execute(
                "SELECT a.id,a.asset_type FROM assessment_assets aa "
                "JOIN assets a ON a.id=aa.asset_id "
                "WHERE aa.assessment_id=? AND aa.removed_at IS NULL AND aa.role='in_scope' "
                "AND a.lifecycle_status='active' AND a.canonical_target=? "
                "ORDER BY a.id LIMIT 1",
                (assessment_id, canonical_target),
            ).fetchone()
            if asset is None:
                return []

            selected: dict[str, dict] = {}
            for capability_id in sorted(set(capability_ids)):
                lessons = self.retrieve_lessons(
                    assessment_id, principal_id, target_id=asset["id"],
                    asset_kind=asset["asset_type"], capability_id=capability_id,
                )
                for lesson in lessons:
                    item = selected.get(lesson.revision_id)
                    if item is None:
                        refs = [reference.to_dict() for reference in lesson.source_refs[:4]]
                        selected[lesson.revision_id] = {
                            "lesson_id": lesson.lesson_id,
                            "revision_id": lesson.revision_id,
                            "outcome": lesson.outcome,
                            "statement": lesson.statement[:1000],
                            "statement_truncated": len(lesson.statement) > 1000,
                            "confidence_score": lesson.confidence_inputs.score,
                            "matched_capability_ids": [capability_id],
                            "source_refs": refs,
                            "source_refs_truncated": len(lesson.source_refs) > len(refs),
                        }
                    elif capability_id not in item["matched_capability_ids"]:
                        item["matched_capability_ids"].append(capability_id)
            return sorted(
                selected.values(),
                key=lambda item: (-item["confidence_score"], item["lesson_id"], item["revision_id"]),
            )[:limit]
        finally:
            connection.close()

    def retrieve_lessons(
        self, assessment_id: str, principal_id: str, *,
        target_id: str, asset_kind: str, capability_id: str,
    ):
        """Return deterministic, accepted lessons applicable to one assessment context."""
        from .lesson_records import (
            Applicability,
            ConfidenceInputs,
            LessonRecord,
            SourceRecordRef,
            eligible_lessons,
        )

        for value, label in ((target_id, "target_id"), (asset_kind, "asset_kind"),
                             (capability_id, "capability_id")):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{label} must be non-empty text")
        connection = self._conn()
        try:
            assessment = connection.execute(
                "SELECT organization_id FROM assessments WHERE id=?", (assessment_id,),
            ).fetchone()
            if assessment is None:
                raise KeyError(assessment_id)
            self._membership(connection, assessment["organization_id"], principal_id)
            rows = connection.execute(
                "SELECT record_json FROM assessment_lessons WHERE assessment_id=? "
                "ORDER BY lesson_id,version",
                (assessment_id,),
            ).fetchall()
            lessons = []
            for row in rows:
                document = json.loads(row["record_json"])
                lessons.append(LessonRecord(
                    lesson_id=document["lesson_id"], assessment_id=document["assessment_id"],
                    outcome=document["outcome"], statement=document["statement"],
                    applicability=Applicability(**document["applicability"]),
                    confidence_inputs=ConfidenceInputs(**{
                        key: document["confidence_inputs"][key]
                        for key in ("evidence_quality", "target_similarity", "applicability",
                                    "reviewer_reliability", "age_days")
                    }),
                    source_refs=tuple(SourceRecordRef(**reference)
                                      for reference in document["source_refs"]),
                    created_at=document["created_at"], created_by=document["created_by"],
                    version=document["version"],
                    supersedes_revision_id=document["supersedes_revision_id"],
                    review_state=document["review_state"], reviewer=document.get("reviewer"),
                    reviewed_at=document.get("reviewed_at"), review_note=document.get("review_note", ""),
                    withdrawn_by=document.get("withdrawn_by"), withdrawn_at=document.get("withdrawn_at"),
                    withdrawal_reason=document.get("withdrawal_reason", ""),
                ))
            return eligible_lessons(
                lessons, assessment_id=assessment_id, target_id=target_id,
                asset_kind=asset_kind, capability_id=capability_id,
            )
        finally:
            connection.close()

    def review_lesson(
        self, assessment_id: str, revision_id: str, principal_id: str, *,
        decision: str, note: str = "",
    ) -> None:
        if decision not in {"accepted", "rejected"}:
            raise ValueError("decision must be accepted or rejected")
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT organization_id,lesson_id,review_state,record_json FROM assessment_lessons "
                "WHERE assessment_id=? AND revision_id=?",
                (assessment_id, revision_id),
            ).fetchone()
            if row is None:
                raise KeyError(revision_id)
            self._membership(connection, row["organization_id"], principal_id, write=True)
            if row["review_state"] != "pending":
                raise ValueError("only pending lessons can be reviewed")
            now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            document = json.loads(row["record_json"])
            document.update({"review_state": decision, "reviewer": principal_id,
                             "reviewed_at": now, "review_note": note})
            connection.execute(
                "UPDATE assessment_lessons SET review_state=?,record_json=? WHERE revision_id=?",
                (decision, _json(document), revision_id),
            )
            connection.execute(
                "INSERT INTO assessment_lesson_events "
                "(id,organization_id,assessment_id,lesson_id,revision_id,event_type,actor_id,payload_json,occurred_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (_id("lesson-event"), row["organization_id"], assessment_id, row["lesson_id"],
                 revision_id, "reviewed", principal_id, _json({"decision": decision, "note": note}),
                 time.time()),
            )
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def withdraw_lesson(
        self, assessment_id: str, revision_id: str, principal_id: str, *, reason: str,
    ) -> None:
        if not reason.strip():
            raise ValueError("withdrawal reason is required")
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT organization_id,lesson_id,review_state,record_json FROM assessment_lessons "
                "WHERE assessment_id=? AND revision_id=?",
                (assessment_id, revision_id),
            ).fetchone()
            if row is None:
                raise KeyError(revision_id)
            self._membership(connection, row["organization_id"], principal_id, write=True)
            if row["review_state"] == "withdrawn":
                raise ValueError("lesson revision is already withdrawn")
            now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            document = json.loads(row["record_json"])
            document.update({"review_state": "withdrawn", "withdrawn_by": principal_id,
                             "withdrawn_at": now, "withdrawal_reason": reason})
            connection.execute(
                "UPDATE assessment_lessons SET review_state='withdrawn',record_json=? WHERE revision_id=?",
                (_json(document), revision_id),
            )
            connection.execute(
                "INSERT INTO assessment_lesson_events "
                "(id,organization_id,assessment_id,lesson_id,revision_id,event_type,actor_id,payload_json,occurred_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (_id("lesson-event"), row["organization_id"], assessment_id, row["lesson_id"],
                 revision_id, "withdrawn", principal_id, _json({"reason": reason}), time.time()),
            )
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def evaluate_lesson_shadow(self, evaluation, principal_id: str) -> None:
        from .lesson_records import ShadowEvaluation

        if not isinstance(evaluation, ShadowEvaluation):
            raise TypeError("evaluation must be a ShadowEvaluation")
        connection = self._conn()
        try:
            row = connection.execute(
                "SELECT organization_id FROM assessment_lessons WHERE assessment_id=? AND revision_id=?",
                (evaluation.assessment_id, evaluation.lesson_revision_id),
            ).fetchone()
            if row is None:
                raise KeyError(evaluation.lesson_revision_id)
            self._membership(connection, row["organization_id"], principal_id, write=True)
            connection.execute(
                "INSERT INTO assessment_lesson_evaluations "
                "(id,organization_id,assessment_id,lesson_id,revision_id,evaluation_mode,usefulness,"
                "relevance_score,notes,evaluated_by,evaluated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (evaluation.evaluation_id, row["organization_id"], evaluation.assessment_id,
                 connection.execute(
                     "SELECT lesson_id FROM assessment_lessons WHERE revision_id=?",
                     (evaluation.lesson_revision_id,),
                 ).fetchone()["lesson_id"],
                 evaluation.lesson_revision_id, "shadow", evaluation.usefulness,
                 evaluation.relevance, evaluation.rationale, principal_id, time.time()),
            )
        finally:
            connection.close()

    def lesson_usefulness(self, assessment_id: str, principal_id: str) -> dict:
        connection = self._conn()
        try:
            row = connection.execute(
                "SELECT organization_id FROM assessments WHERE id=?", (assessment_id,)
            ).fetchone()
            if row is None:
                raise KeyError(assessment_id)
            self._membership(connection, row["organization_id"], principal_id)
            evaluations = connection.execute(
                "SELECT usefulness,relevance_score FROM assessment_lesson_evaluations "
                "WHERE assessment_id=? AND evaluation_mode='shadow'",
                (assessment_id,),
            ).fetchall()
            # Aggregate the recorded metrics directly; the domain helper accepts typed rows.
            total = len(evaluations)
            useful = sum(item["usefulness"] == "useful" for item in evaluations)
            not_useful = sum(item["usefulness"] == "not_useful" for item in evaluations)
            inconclusive = sum(item["usefulness"] == "inconclusive" for item in evaluations)
            decided = useful + not_useful
            return {
                "evaluation_count": total, "useful_count": useful,
                "not_useful_count": not_useful, "inconclusive_count": inconclusive,
                "decided_count": decided,
                "usefulness_rate": round(useful / decided, 6) if decided else 0.0,
                "mean_relevance": round(
                    sum(item["relevance_score"] for item in evaluations) / total, 6,
                ) if total else 0.0,
                "execution_effect": "none",
            }
        finally:
            connection.close()

    def create_snapshot(self, assessment_id: str, principal_id: str) -> dict:
        connection = self._conn()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM assessments WHERE id=?", (assessment_id,),
            ).fetchone()
            if row is None:
                raise KeyError(assessment_id)
            organization_id = row["organization_id"]
            self._membership(connection, organization_id, principal_id)
            assets = connection.execute(
                "SELECT aa.assessment_id,aa.asset_id,aa.role,aa.added_by,aa.added_at,aa.removed_at,aa.manual,"
                "a.organization_id,a.canonical_target,a.target_kind,a.asset_type,a.identity_digest,a.display_name,"
                "a.lifecycle_status,a.ownership_json,a.context_json,a.fingerprint_json,a.revision,a.created_at,a.updated_at "
                "FROM assessment_assets aa JOIN assets a ON a.id=aa.asset_id "
                "WHERE aa.assessment_id=? ORDER BY a.id",
                (assessment_id,),
            ).fetchall()
            def rows_as_dict(table: str, order: str = "id") -> list[dict]:
                return [dict(item) for item in connection.execute(
                    f"SELECT * FROM {table} WHERE assessment_id=? ORDER BY {order}",
                    (assessment_id,),
                ).fetchall()]

            document = {
                "schema_version": "whaxon.assessment-snapshot.v1",
                "assessment": {
                    "id": assessment_id, "organization_id": organization_id,
                    "name": row["name"], "objective": row["objective"],
                    "category": row["category"], "status": row["status"],
                    "scope": json.loads(row["scope_json"]),
                    "metadata": json.loads(row["metadata_json"]),
                    "mission_id": row["mission_id"], "owner_id": row["owner_id"],
                    "created_at": row["created_at"], "updated_at": row["updated_at"],
                },
                "assets": [dict(item) for item in assets],
                "asset_events": rows_as_dict("assessment_asset_events", "occurred_at,id"),
                "records": rows_as_dict("assessment_records"),
                "relations": rows_as_dict("assessment_relations"),
                "evidence_refs": rows_as_dict("assessment_evidence_refs", "acquired_at,id"),
                "outcomes": rows_as_dict("assessment_outcomes", "recorded_at,id"),
                "outcome_events": rows_as_dict("assessment_outcome_events", "occurred_at,id"),
                "events": rows_as_dict("assessment_events", "occurred_at,id"),
                "lessons": rows_as_dict("assessment_lessons", "lesson_id,version"),
                "lesson_events": rows_as_dict("assessment_lesson_events", "occurred_at,id"),
                "lesson_evaluations": rows_as_dict("assessment_lesson_evaluations", "evaluated_at,id"),
                "inventory_syncs": rows_as_dict("inventory_syncs", "imported_at,id"),
                "inventory_asset_sources": rows_as_dict("inventory_asset_sources", "source_id,asset_id"),
            }
            encoded = _json(document)
            digest = _digest(encoded)
            snapshot_id = _id("assessment-snapshot")
            connection.execute(
                "INSERT INTO assessment_snapshots "
                "(id,organization_id,assessment_id,schema_version,document_json,digest,created_by,created_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (snapshot_id, organization_id, assessment_id,
                 "whaxon.assessment-snapshot.v1", encoded, digest, principal_id, time.time()),
            )
            connection.commit()
            return {"id": snapshot_id, "digest": digest, "document": document}
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def verify_snapshot(document: dict, digest: str) -> bool:
        """Verify digest and the minimum assessment snapshot shape before restore."""
        if not isinstance(document, dict) or not isinstance(digest, str):
            return False
        if document.get("schema_version") != "whaxon.assessment-snapshot.v1":
            return False
        assessment = document.get("assessment")
        if not isinstance(assessment, dict):
            return False
        for key in ("id", "organization_id", "name", "owner_id"):
            value = assessment.get(key)
            if not isinstance(value, str) or not value.strip():
                return False
        for key in (
            "assets", "asset_events", "records", "relations", "evidence_refs",
            "outcomes", "outcome_events", "events", "lessons", "lesson_events",
            "lesson_evaluations", "inventory_syncs", "inventory_asset_sources",
        ):
            if not isinstance(document.get(key), list):
                return False
        try:
            expected = hashlib.sha256(_json(document).encode("utf-8")).hexdigest()
        except (TypeError, ValueError):
            return False
        return hmac.compare_digest(expected, digest)
