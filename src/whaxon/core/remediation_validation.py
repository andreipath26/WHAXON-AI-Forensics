"""Bounded, offline validation of a remediation proposal against a snapshot.

This module is deliberately narrower than remediation application.  It compares
the proposal's declarative diffs with an operator-provided, frozen view of the
subject and returns a fail-closed :class:`ValidationResult`.  It never opens a
file, starts a process, contacts a network, or mutates either input.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from whaxon.core.remediation import RemediationProposal, ValidationResult

MAX_DIFFS = 128
MAX_POINTER_DEPTH = 32
MAX_SNAPSHOT_NODES = 4096


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _digest(snapshot_id: str, subject_id: str, values: Mapping[str, Any], context: Mapping[str, Any]) -> str:
    return hashlib.sha256(_canonical({
        "snapshot_id": snapshot_id,
        "subject_id": subject_id,
        "values": values,
        "context": context,
    }).encode("utf-8")).hexdigest()


def _freeze(value: Any, *, budget: list[int]) -> Any:
    """Copy JSON-like data into immutable containers within a node budget."""
    budget[0] += 1
    if budget[0] > MAX_SNAPSHOT_NODES:
        raise ValueError("snapshot exceeds the bounded node limit")
    if isinstance(value, Mapping):
        return MappingProxyType({str(key): _freeze(item, budget=budget) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item, budget=budget) for item in value)
    if isinstance(value, tuple):
        return tuple(_freeze(item, budget=budget) for item in value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError("snapshot values must be JSON-like")


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    return value


@dataclass(frozen=True)
class ImmutableRemediationSnapshot:
    """A caller-owned snapshot copied into immutable JSON-like values.

    ``digest`` is optional for construction, but when supplied it must match
    the content digest calculated by this module.  The snapshot is a reference
    point only; it is not a live target, filesystem path, or executable state.
    """

    snapshot_id: str
    subject_id: str
    values: Mapping[str, Any]
    context: Mapping[str, Any]
    digest: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.snapshot_id, str) or not self.snapshot_id.strip():
            raise ValueError("snapshot_id must be a non-empty string")
        if not isinstance(self.subject_id, str) or not self.subject_id.strip():
            raise ValueError("subject_id must be a non-empty string")
        if not isinstance(self.values, Mapping) or not isinstance(self.context, Mapping):
            raise TypeError("snapshot values and context must be mappings")
        budget = [0]
        frozen_values = _freeze(self.values, budget=budget)
        frozen_context = _freeze(self.context, budget=budget)
        object.__setattr__(self, "values", frozen_values)
        object.__setattr__(self, "context", frozen_context)
        expected = _digest(self.snapshot_id, self.subject_id, _plain(frozen_values), _plain(frozen_context))
        if self.digest is not None and self.digest != expected:
            raise ValueError("snapshot digest does not match snapshot content")
        object.__setattr__(self, "digest", expected)

    def to_dict(self) -> dict[str, Any]:
        return {
            "snapshot_id": self.snapshot_id,
            "subject_id": self.subject_id,
            "values": _plain(self.values),
            "context": _plain(self.context),
            "digest": self.digest,
        }


def _snapshot(value: ImmutableRemediationSnapshot | Mapping[str, Any]) -> ImmutableRemediationSnapshot:
    if isinstance(value, ImmutableRemediationSnapshot):
        return value
    if not isinstance(value, Mapping):
        raise TypeError("snapshot must be an ImmutableRemediationSnapshot or mapping")
    values = value.get("values")
    context = value.get("context")
    if not isinstance(values, Mapping) or not isinstance(context, Mapping):
        raise ValueError("snapshot requires mapping values and context")
    snapshot_id = value.get("snapshot_id")
    subject_id = value.get("subject_id")
    if not isinstance(snapshot_id, str) or not isinstance(subject_id, str):
        raise ValueError("snapshot_id and subject_id must be strings")
    digest = value.get("digest")
    if digest is not None and not isinstance(digest, str):
        raise ValueError("snapshot digest must be a string")
    return ImmutableRemediationSnapshot(
        snapshot_id=snapshot_id, subject_id=subject_id,
        values=values, context=context, digest=digest,
    )


def _pointer(value: Mapping[str, Any], path: str) -> tuple[bool, Any]:
    if not isinstance(path, str) or not path.startswith("/"):
        raise ValueError("diff paths must be absolute JSON pointers")
    parts = path[1:].split("/")
    if len(parts) > MAX_POINTER_DEPTH:
        raise ValueError("diff path exceeds the bounded depth limit")
    current: Any = value
    for raw_part in parts:
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if not isinstance(current, Mapping):
            return False, None
        if part not in current:
            return False, None
        current = current[part]
    return True, current


def _context_value(value: Any) -> tuple[bool, Any]:
    """Return a scalar context value, rejecting absent or ambiguous values."""
    if value is None or value == "":
        return False, None
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        if len(value) != 1:
            return False, None
        return _context_value(value[0])
    if isinstance(value, Mapping):
        return False, None
    return True, value


def validate_remediation_against_snapshot(
    proposal: RemediationProposal,
    snapshot: ImmutableRemediationSnapshot | Mapping[str, Any],
    *,
    supported_kinds: set[str] | frozenset[str] | None = None,
) -> ValidationResult:
    """Compare a proposal to one immutable snapshot without external effects.

    ``uncertain`` means the operator did not supply enough unambiguous context
    to make a safe comparison.  ``invalid`` means the supplied context or a
    ``before`` value contradicts the snapshot.  ``unsupported`` means this
    bounded validator cannot interpret the requested remediation kind or
    operation.  Only a complete, exact comparison returns ``valid``.
    """
    if not isinstance(proposal, RemediationProposal):
        raise TypeError("proposal must be a RemediationProposal")
    if supported_kinds is not None and proposal.request.remediation_kind not in supported_kinds:
        return ValidationResult("unsupported", reason="remediation kind is not supported by the offline validator")
    if len(proposal.diffs) > MAX_DIFFS:
        return ValidationResult("unsupported", reason="proposal exceeds the bounded diff limit")
    try:
        frozen = _snapshot(snapshot)
    except (TypeError, ValueError) as exc:
        return ValidationResult("uncertain", reason=f"snapshot context is missing or unusable: {exc}")

    if frozen.subject_id != proposal.request.subject_id:
        return ValidationResult("invalid", checks=("snapshot_identity",), reason="snapshot subject does not match proposal subject")

    constraints = proposal.request.constraints
    required = constraints.get("required_context", ())
    if isinstance(required, str):
        required = (required,)
    if not isinstance(required, Sequence) or isinstance(required, (bytes, bytearray)):
        return ValidationResult("uncertain", checks=("snapshot_identity",), reason="required_context is ambiguous")
    context_keys = tuple(dict.fromkeys(("subject_id", *required, *(
        key for key in constraints if key in {"target_id", "asset_id", "environment", "resource"}
    ))))
    for key in context_keys:
        expected = proposal.request.subject_id if key == "subject_id" else constraints.get(key)
        actual = frozen.subject_id if key == "subject_id" else frozen.context.get(key)
        if key != "subject_id" and expected is None:
            if key in required:
                return ValidationResult("uncertain", reason=f"proposal context is missing: {key}")
            continue
        actual_ok, actual_value = _context_value(actual)
        if not actual_ok:
            return ValidationResult("uncertain", reason=f"snapshot context is missing or ambiguous: {key}")
        if expected is not None and actual_value != expected:
            return ValidationResult("invalid", checks=("snapshot_identity",), reason=f"snapshot context does not match: {key}")

    checks = ["snapshot_identity", "context"]
    for diff in proposal.diffs:
        try:
            present, actual = _pointer(frozen.values, diff.path)
        except ValueError as exc:
            return ValidationResult("unsupported", checks=tuple(checks), reason=str(exc))
        if diff.operation == "add":
            if present:
                return ValidationResult("invalid", checks=tuple(checks), reason=f"add path already exists: {diff.path}")
        elif diff.operation in {"replace", "remove"}:
            if not present:
                return ValidationResult("uncertain", checks=tuple(checks), reason=f"snapshot lacks diff path: {diff.path}")
            if diff.before != _plain(actual):
                return ValidationResult("invalid", checks=tuple(checks), reason=f"before value does not match snapshot: {diff.path}")
        else:
            return ValidationResult("unsupported", checks=tuple(checks), reason=f"unsupported diff operation: {diff.operation}")
    checks.append("diffs")
    return ValidationResult("valid", checks=tuple(checks))


# Short alias for callers that already use the proposal-validation vocabulary.
validate_remediation_proposal_against_snapshot = validate_remediation_against_snapshot
