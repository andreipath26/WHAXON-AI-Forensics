Warning: truncated output (original token count: 48070)
Total output lines: 4394

"""Minimal Flask server for WHAXON. Stage 1: JSON API only."""
from __future__ import annotations

import asyncio
import os
import queue
import re
import stat
import tempfile
import threading
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, render_template, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from pydantic import ValidationError

from whaxon.core import Core
from whaxon.core.events import (
    JobFailed,
    JobFindings,
    JobFinished,
    JobOutput,
    JobStarted,
)
from whaxon.interfaces.web.api_contracts import (
    AIWorkflowProposalRequest,
    DeadlineRequest,
    ExecutionLimitsRequest,
    MissionCostLimitRequest,
    MissionOperationModeUpdateRequest,
    MissionRuntimeLimitRequest,
    OperationModeUpdateRequest,
    RateLimitRequest,
    SupervisedAISessionAdvanceRequest,
    SupervisedAISessionStartRequest,
    SupervisedAISessionStopRequest,
    WorkflowApprovalGrantRequest,
    WorkflowAttemptReconciliationRequest,
    WorkflowAuditVerifyRequest,
    WorkflowEventAcknowledgement,
    WorkflowEventAcknowledgementResult,
    WorkflowFindingProposalRequest,
    WorkflowFollowupsRequest,
    WorkflowMissionCreateRequest,
    WorkflowPlanCreateRequest,
    WorkflowPlanReconciliationRequest,
    WorkflowProviderResultRecoveryRequest,
    WorkflowRunAccepted,
    WorkflowRunRequest,
    WorkflowToolProposalRequest,
)


# One authoritative route-to-template mapping for the production UI V2 surface.
# Keeping this table in the server (rather than duplicating it in each template
# or navigation fragment) makes stale/duplicate source variants detectable by
# tests and prevents a route from silently falling back to a legacy page.
UI_V2_CANONICAL_TEMPLATES: dict[str, str] = {
    "/ui-v2": "ui_v2_dashboard.html",
    "/ui-v2/dashboard": "ui_v2_dashboard.html",
    "/ui-v2/run": "ui_v2_run.html",
    "/ui-v2/findings": "ui_v2_findings.html",
    "/ui-v2/scope": "ui_v2_scope.html",
    "/ui-v2/report": "ui_v2_report.html",
    "/ui-v2/reports": "ui_v2_reports.html",
    "/ui-v2/history": "ui_v2_history.html",
    "/ui-v2/diagnostics": "ui_v2_diagnostics.html",
    "/ui-v2/evidence": "ui_v2_evidence.html",
    "/ui-v2/ai": "ui_v2_ai.html",
    "/ui-v2/retest": "ui_v2_retest.html",
    "/ui-v2/chains": "ui_v2_chains.html",
    "/ui-v2/adapters": "ui_v2_adapters.html",
    "/ui-v2/settings": "ui_v2_settings.html",
    "/ui-v2/audit": "ui_v2_audit.html",
    "/ui-v2/monitoring": "ui_v2_monitoring.html",
    "/ui-v2/bas": "ui_v2_bas.html",
    "/ui-v2/bug-bounty": "ui_v2_bug_bounty.html",
    "/ui-v2/compliance": "ui_v2_compliance.html",
    "/ui-v2/ptaas": "ui_v2_ptaas.html",
    "/ui-v2/threat-intel": "ui_v2_threat_intel.html",
    "/ui-v2/approvals": "ui_v2_approvals.html",
}


def _render_canonical_ui_v2(route: str):
    """Render only a route registered in the authoritative V2 mapping."""
    try:
        template = UI_V2_CANONICAL_TEMPLATES[route]
    except KeyError as exc:
        raise RuntimeError(f"unregistered canonical UI V2 route: {route}") from exc
    return render_template(template)


def _v2_worker_externally_supervised() -> bool:
    """Do not drain durable V2 work from web when a service worker is active."""
    return os.environ.get("WHAXON_V2_EXTERNAL_WORKER", "").strip() == "1"


def _check_execution_scope(scope, target):
    """Use the scope manager's DNS-safe execution gate when available."""
    checker = getattr(scope, "check_for_execution", None)
    return checker(target) if callable(checker) else scope.check(target)


def _request_actor() -> str:
    """Resolve audit identity from the authenticated request, never its body."""
    if request.remote_addr in ("127.0.0.1", "::1"):
        return "local"
    auth = request.authorization
    return auth.username if auth and auth.username else "authenticated-operator"


def _legacy_msf_execution_enabled() -> bool:
    """Legacy Metasploit command dispatch is retired in every configuration."""
    return False


def _redact_sensitive_settings(value: Any) -> Any:
    """Return a JSON-safe settings view without disclosing secret values."""
    if isinstance(value, dict):
        redacted = {}
        for key, item in value.items():
            if re.search(
                r"secret|token|password|passwd|passphrase|credential|private.?key|api.?key|authorization|bearer|access.?key|client.?secret|cookie|session.?key",
                str(key),
                re.IGNORECASE,
            ):
                redacted[key] = "[REDACTED]"
            else:
                redacted[key] = _redact_sensitive_settings(item)
        return redacted
    if isinstance(value, (list, tuple)):
        return [_redact_sensitive_settings(item) for item in value]
    return value


class JobRegistry:
    """SSE-only wrapper. Persistence lives in core.store; this class
    keeps the per-worker subscribe queues for Server-Sent Events."""

    def __init__(self, core: Core) -> None:
        self.core = core
        self.store = core.store
        self._subs: dict[str, list] = {}
        self._lock = threading.RLock()
        self._wire_sse_bridge()

    def _wire_sse_bridge(self) -> None:
        """Bridge core events into SSE subscriber queues. Persistence
        is handled by Core._wire_store, so we only notify subscribers here."""
        def _on_started(e):
            self._notify(e.job_id, {"type": "status", "status": "running",
                                     "tool": e.tool_id, "target": e.target})
        def _on_output(e):
            self._notify(e.job_id, {"type": "line", "stream": e.stream, "text": e.line})
        def _on_finished(e):
            self._notify(e.job_id, {"type": "finished", "exit_code": e.exit_code,
                                     "duration_s": e.duration_s})
            self._notify(e.job_id, None)
        def _on_failed(e):
            self._notify(e.job_id, {"type": "failed", "error": e.error})
            self._notify(e.job_id, None)
        self.core.bus.subscribe(JobStarted, _on_started)
        self.core.bus.subscribe(JobOutput, _on_output)
        self.core.bus.subscribe(JobFinished, _on_finished)
        self.core.bus.subscribe(JobFailed, _on_failed)

    def ensure(self, job_id: str) -> None:
        self.store.create(job_id)

    def get(self, job_id: str):
        return self.store.get(job_id)

    def get_findings(self, job_id: str):
        return self.store.get_findings(job_id)

    def history(self, limit: int = 50):
        return self.store.history(limit)

    def subscribe(self, job_id: str):
        import queue as _q
        q: _q.Queue = _q.Queue()
        with self._lock:
            self._subs.setdefault(job_id, []).append(q)
        return q

    def unsubscribe(self, job_id: str, q) -> None:
        with self._lock:
            subs = self._subs.get(job_id, [])
            if q in subs:
                subs.remove(q)

    def _notify(self, job_id: str, message) -> None:
        with self._lock:
            subs = list(self._subs.get(job_id, []))
        for q in subs:
            q.put_nowait(message)


class AsyncRunner:
    """Run tools in background threads. Avoids asyncio subprocess issues on
    non-main-thread loops (Python 3.13). Publishes events to the core bus
    using the bus's own thread-safety."""

    def __init__(self, core: Core) -> None:
        self.core = core

    def submit(self, coro_factory) -> None:
        """Accept a zero-arg callable that runs the job and returns a job_id."""
        t = threading.Thread(target=self._wrap, args=(coro_factory,), daemon=True)
        t.start()

    def _wrap(self, coro_factory) -> None:
        import traceback
        try:
            coro_factory()
        except Exception:
            traceback.print_exc()


_RUN_LOOPS: dict[str, asyncio.AbstractEventLoop] = {}
_PROCS_LOCK = threading.Lock()


def _cancel_job_blocking(core: Core, job_id: str) -> bool:
    """Cancel through the job's owning event loop to clean up its process tree."""
    import asyncio

    with _PROCS_LOCK:
        loop = _RUN_LOOPS.get(job_id)
    proc = core.runner._procs.get(job_id)
    if loop is None or proc is None:
        return False
    if not getattr(loop, "is_running", lambda: False)():
        return False
    future = asyncio.run_coroutine_threadsafe(core.runner.cancel(job_id), loop)
    try:
        future.result(timeout=5)
        return True
    except Exception:
        return False



import base64 as _b64
import hashlib as _hashlib

try:
    import bcrypt as _bcrypt
except ImportError:
    _bcrypt = None
import os as _os


def _get_credentials() -> tuple[str, str] | None:
    user = _os.environ.get("WHAXON_AUTH_USER", "").strip()
    pw_hash = _os.environ.get("WHAXON_AUTH_PASS_HASH", "").strip()
    if not user or not pw_hash:
        return None
    return user, pw_hash


def _hash_pw(pw: str) -> str:
    """Hash a password. Uses bcrypt if available, otherwise SHA-256."""
    if _bcrypt is not None:
        return _bcrypt.hashpw(pw.encode("utf-8"), _bcrypt.gensalt(rounds=12)).decode("utf-8")
    return _hashlib.sha256(pw.encode("utf-8")).hexdigest()


def _remote_auth_ready(user: str, password: str, password_hash: str) -> bool:
    """Require non-default credentials and bcrypt for network-facing deployments."""
    if not user or user == "whaxon":
        return False
    if password_hash:
        if _bcrypt is None:
            return False
        parts = password_hash.split("$")
        if len(parts) != 4:
            return False
        if parts[1] not in {"2a", "2b", "2y"}:
            return False
        if not parts[2].isdigit() or int(parts[2]) < 12:
            return False
        return len(password_hash) == 60
    return bool(password and password != "whaxon" and _bcrypt is not None)


def _check_auth(header: str | None) -> bool:
    creds = _get_credentials()
    # Missing credentials must never disable authentication implicitly.
    if creds is None:
        return False
    if not header or not header.startswith("Basic "):
        return False
    try:
        decoded = _b64.b64decode(header[6:]).decode("utf-8")
        user, _, pw = decoded.partition(":")
    except Exception:
        return False
    want_user, want_hash = creds
    if user != want_user:
        return False
    # bcrypt hashes start with $2b$ / $2a$ / $2y$
    if want_hash.startswith("$2"):
        if _bcrypt is None:
            return False
        try:
            return _bcrypt.checkpw(pw.encode("utf-8"), want_hash.encode("utf-8"))
        except Exception:
            return False
    # Legacy SHA-256 fallback
    return _hashlib.sha256(pw.encode("utf-8")).hexdigest() == want_hash



_FAIL_COUNTS: dict[str, tuple[int, float]] = {}
_TOO_MANY_FAILURES = 5
_TOO_MANY_WINDOW_S = 60.0


def _too_many_requests():
    from flask import Response
    return Response(
        "Too many failed authentication attempts.",
        429,
        {"Retry-After": str(int(_TOO_MANY_WINDOW_S))},
    )


def _record_auth_failure(peer: str) -> None:
    import time
    now = time.time()
    count, first = _FAIL_COUNTS.get(peer, (0, now))
    if now - first > _TOO_MANY_WINDOW_S:
        count, first = 0, now
    _FAIL_COUNTS[peer] = (count + 1, first)


def _auth_failures_exceeded(peer: str) -> bool:
    import time
    now = time.time()
    count, first = _FAIL_COUNTS.get(peer, (0, now))
    if now - first > _TOO_MANY_WINDOW_S:
        return False
    return count >= _TOO_MANY_FAILURES


def _unauthorized():
    from flask import Response
    return Response(
        "Authentication required.",
        401,
        {"WWW-Authenticate": "Basic realm=\"WHAXON\""},
    )



def _evidence_dir(core, job_id):
    """Return a job-specific evidence directory contained inside data/evidence."""
    import re

    if not isinstance(job_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", job_id):
        raise ValueError("invalid job id for evidence storage")
    data_root = Path(core.data_dir).resolve()
    evidence_root = data_root / "evidence"
    evidence_root.mkdir(parents=True, exist_ok=True)
    evidence_root = evidence_root.resolve()
    if not evidence_root.is_relative_to(data_root):
        raise ValueError("evidence directory resolves outside the data directory")
    job_dir = evidence_root / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    job_dir = job_dir.resolve()
    if not job_dir.is_relative_to(evidence_root):
        raise ValueError("job evidence directory resolves outside the evidence directory")
    return job_dir


def _resolve_evidence_path(core, relative_path):
    """Resolve an evidence path without traversing symlinks.

    Evidence paths are metadata and therefore untrusted.  Check every path
    component with lstat rather than relying on ``Path.resolve`` alone: a
    symlink introduced after resolution must never redirect a download or a
    deletion outside the evidence tree.
    """
    if not isinstance(relative_path, str) or not relative_path:
        raise ValueError("evidence path is missing")
    data_root = Path(core.data_dir).resolve()
    candidate = Path(relative_path)
    if candidate.is_absolute() or any(part in ("", ".", "..") for part in candidate.parts):
        raise ValueError("evidence path must be a relative, normalized path")
    full_path = data_root.joinpath(*candidate.parts)
    current = data_root
    for part in candidate.parts:
        current = current / part
        try:
            mode = current.lstat().st_mode
        except FileNotFoundError:
            raise ValueError("evidence file is missing") from None
        if stat.S_ISLNK(mode):
            raise ValueError("symlinked evidence path is not supported")
    if not full_path.is_relative_to(data_root):
        raise ValueError("evidence path resolves outside the data directory")
    return full_path


def _unlink_evidence_path(path: Path) -> None:
    """Unlink an evidence entry through a no-following parent directory fd."""
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    parent_fd = os.open(path.parent, flags)
    try:
        os.unlink(path.name, dir_fd=parent_fd)
    finally:
        os.close(parent_fd)

def _default_rate_limits(*, host: str, auth_disabled: bool, test_override: bool) -> list[str]:
    """Use a high global cap only for an explicitly isolated loopback test server.

    Route-specific limits remain attached to their individual endpoints. The
    production default is always 200 requests per minute.
    """
    import ipaddress

    try:
        loopback = ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        loopback = host.lower() == "localhost"
    if test_override and auth_disabled and loopback:
        return ["10000 per minute"]
    return ["200 per minute"]


def create_app(core: Core, registry: JobRegistry, runner: AsyncRunner) -> Flask:
    import os as _os
    _host = _os.environ.get("WHAXON_HOST", "127.0.0.1")
    if _host not in ("127.0.0.1", "::1", "localhost"):
        import sys as _sys
        print(f"  [!] WHAXON_HOST={_host} — server is exposed on a network.\n"
              f"      Basic auth is enforced for non-loopback requests.\n"
              f"      Change WHAXON_AUTH_USER / WHAXON_AUTH_PASS before exposing.",
              file=_sys.stderr)

    app = Flask(__name__)
    # Only trust forwarded client metadata when an operator explicitly enables
    # it for a known reverse proxy. This lets Origin validation work correctly
    # behind HTTPS without trusting spoofable headers on direct deployments.
    if _os.environ.get("WHAXON_TRUST_PROXY", "").strip().lower() in {"1", "true", "yes"}:
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
    try:
        max_upload_mb = int(_os.environ.get("WHAXON_MAX_UPLOAD_MB", "25"))
    except ValueError:
        max_upload_mb = 25
    if not 1 <= max_upload_mb <= 1024:
        max_upload_mb = 25
    app.config["MAX_CONTENT_LENGTH"] = max_upload_mb * 1024 * 1024
    default_rate_limits = _default_rate_limits(
        host=_host,
        auth_disabled=_os.environ.get("WHAXON_AUTH_DISABLED", "").strip().lower()
        in {"1", "true", "yes"},
        test_override=_os.environ.get("WHAXON_TEST_RATE_LIMITS", "").strip().lower()
        in {"1", "true", "yes"},
    )
    app.config["WHAXON_DEFAULT_RATE_LIMITS"] = tuple(default_rate_limits)
    limiter = Limiter(
        key_func=get_remote_address,
        app=app,
        default_limits=default_rate_limits,
        storage_uri="memory://",
    )
    app.config["RATELIMIT_STORAGE_URI"] = "memory://"

    @app.before_request
    def _auth_gate():
        """Protect state-changing routes from cross-origin browser requests.

        Loopback is a useful local-development trust boundary, but browsers can
        be induced by an unrelated website to send requests to localhost. Check
        the Host header to resist DNS-rebinding and validate browser Origin /
        Fetch Metadata before applying the local-peer authentication shortcut.
        """
        import ipaddress as _ipaddress
        from urllib.parse import urlsplit as _urlsplit

        configured_host = _os.environ.get("WHAXON_HOST", "127.0.0.1")
        try:
            loopback_listener = _ipaddress.ip_address(configured_host.strip("[]")).is_loopback
        except ValueError:
            loopback_listener = configured_host.lower() == "localhost"

        # Also apply the host check to loopback clients when the server is
        # bound to 0.0.0.0/::; otherwise a local browser can reach that listener
        # through an attacker-controlled DNS-rebinding hostname.
        if loopback_listener or request.remote_addr in ("127.0.0.1", "::1"):
            request_host = request.host
            if request_host.startswith("[") and "]" in request_host:
                request_hostname = request_host[1:request_host.index("]")]
            elif request_host.count(":") == 1:
                request_hostname = request_host.rsplit(":", 1)[0]
            else:
                request_hostname = request_host
            allowed_hosts = {"localhost", "127.0.0.1", "::1"}
            allowed_hosts.update(
                item.strip().lower().rstrip(".")
                for item in _os.environ.get("WHAXON_ALLOWED_HOSTS", "").split(",")
                if item.strip()
            )
            if request_hostname.lower().rstrip(".") not in allowed_hosts:
                return {"error": "invalid Host for local request"}, 403

        fetch_site = request.headers.get("Sec-Fetch-Site", "").lower()
        if fetch_site in {"cross-site", "same-site"}:
            return {"error": "cross-origin browser request rejected"}, 403
        origin = request.headers.get("Origin")
        if origin:
            supplied = _urlsplit(origin)
            current = _urlsplit(request.host_url)
            if (
                supplied.scheme.lower() != current.scheme.lower()
                or (supplied.hostname or "").lower() != (current.hostname or "").lower()
                or supplied.port != current.port
            ):
                return {"error": "cross-origin browser request rejected"}, 403

        if request.remote_addr in ("127.0.0.1", "::1"):
            return None
        if _auth_failures_exceeded(request.remote_addr):
            return _too_many_requests()
        if not _check_auth(request.headers.get("Authorization")):
            _record_auth_failure(request.remote_addr)
            return _unauthorized()

    @app.errorhandler(413)
    def upload_too_large(_error):
        return {"error": f"request exceeds the configured {max_upload_mb} MiB limit"}, 413

    @app.get("/favicon.ico")
    def favicon():
        return "", 204

    @app.get("/api/health")
    def health_probe():
        """Core readiness is independent of optional Metasploit availability."""
        from tempfile import NamedTemporaryFile

        checks = {}
        try:
            conn = core.store._conn()
            try:
                conn.execute("SELECT 1").fetchone()
            finally:
                conn.close()
            checks["database"] = "ready"
        except Exception:
            checks["database"] = "unavailable"
        try:
            data_dir = Path(core.data_dir)
            with NamedTemporaryFile(prefix=".healthz-", dir=data_dir) as probe:
                probe.write(b"1")
                probe.flush()
            checks["data"] = "writable"
        except OSError:
            checks["data"] = "unavailable"
        try:
            checks["msf"] = "up" if core.msf.is_up() else "down"
        except Exception:
            checks["msf"] = "unavailable"

        ready = checks["database"] == "ready" and checks["data"] == "writable"
        if _v2_worker_externally_supervised():
            try:
                checks["v2_worker"] = (
                    "ready" if core.workflow_requests.worker_is_ready()
                    else "unavailable"
                )
            except Exception:
                checks["v2_worker"] = "unavailable"
            ready = ready and checks["v2_worker"] == "ready"
        optional_degraded = ["msf"] if checks["msf"] != "up" else []
        return jsonify({
            "status": "ok" if ready else "degraded",
            "core_ready": ready,
            "optional_degraded": optional_degraded,
            "checks": checks,
        }), (200 if ready else 503)

    @app.get("/api/health/simple")
    def health_simple():
        """Do not advertise a healthy service when durable state is unavailable.

        The lightweight endpoint shares the full probe's authoritative
        database/data-dir readiness decision. Optional tools are not gates.
        """
        full_response, status = health_probe()
        return jsonify({
            "ok": status == 200,
            "tools": len(core.catalog.list()),
            "core_ready": full_response.get_json()["core_ready"],
        }), status

    # Engine V2 read-only API. All operations use the same Core contracts
    # consumed by the CLI; inherited application auth/rate gates apply.
    @app.get("/api/v2/capabilities")
    def workflow_v2_capabilities():
        return jsonify([item.to_dict() for item in core.capabilities.list()])

    @app.get("/api/v2/providers")
    def workflow_v2_providers():
        return jsonify(core.capability_inventory())

    @app.post("/api/v2/providers/select")
    @limiter.limit("30 per minute")
    def workflow_v2_provider_select():
        payload = request.get_json(silent=True)
        if (
            not isinstance(payload, dict)
            or set(payload) != {"capability_id", "provider_id"}
            or any(not isinstance(payload.get(key), str) or not payload[key].strip()
                   for key in ("capability_id", "provider_id"))
        ):
            return jsonify({"error": "capability_id and provider_id are required"}), 400
        try:
            selection = core.select_provider(
                payload["capability_id"], payload["provider_id"],
            )
        except (ValueError, KeyError) as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(selection)

    @app.get("/api/v2/providers/portfolio-audit")
    def workflow_v2_portfolio_audit():
        return jsonify(core.capability_portfolio_audit())

    @app.post("/api/v2/ai/proposals")
    @limiter.limit("10 per minute")
    def workflow_v2_ai_proposal():
        """Compile one bounded AI action into a reviewable V2 workflow plan."""
        from whaxon.core.ai_bridge import propose_v2_workflow_plan
        from whaxon.core.workflow import WorkflowPlan

        payload = request.get_json(silent=True)
        required = ("mission_id", "id", "goal", "target")
        if not isinstance(payload, dict) or any(
            not isinstance(payload.get(key), str) or not payload[key].strip()
            for key in required
        ):
            return jsonify({
                "error": "mission_id, id, goal and target strings are required",
                "execution_submitted": False,
            }), 400
        if len(payload["goal"]) > 10000 or len(payload["target"]) > 2048:
            return jsonify({
                "error": "goal or target exceeds allowed limits",
                "execution_submitted": False,
            }), 400
        save = payload.get("save", False)
        if type(save) is not bool:
            return jsonify({"error": "save must be a boolean"}), 400
        try:
            ai_request = AIWorkflowProposalRequest.model_validate(payload)
        except ValidationError as exc:
            errors = exc.errors()
            bounded_history = any(
                error.get("loc") == ("history",)
                and error.get("type") in {"too_long", "value_error"}
                for error in errors
            )
            if bounded_history:
                message = "AI proposal history exceeds allowed limits"
            elif any(
                error.get("loc") == ("step",)
                and error.get("type") == "less_than_equal"
                for error in errors
            ):
                message = "AI proposal step must follow the supplied history"
            elif any(
                error.get("loc") == ("step",) for error in errors
            ):
                message = "step must be a positive integer"
            else:
                message = "AI proposal history must be an array of objects"
            return jsonify({"error": message}), 400
        try:
            proposal = propose_v2_workflow_plan(
                core,
                mission_id=ai_request.mission_id,
                plan_id=ai_request.id,
                goal=ai_request.goal,
                target=ai_request.target,
                history=ai_request.history,
                step=ai_request.step,
                principal_id=_request_actor(),
            )
            created = False
            if ai_request.save and proposal.get("status") == "proposed":
                created = core.save_workflow_plan(
                    ai_request.id, WorkflowPlan.from_dict(proposal["plan"]),
                )
            return jsonify({
                **proposal,
                "execution_submitted": bool(proposal.get("execution_submitted", False)),
                "approval_granted": bool(proposal.get("approval_granted", False)),
                "created": bool(created),
            }), 200
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            message = str(exc)
            return jsonify({"error": message}), (
                404 if message.startswith("unknown mission:") else 400
            )

    @app.post("/api/v2/workflow-proposals")
    @limiter.limit("20 per minute")
    def workflow_v2_workflow_proposal():
        """Prepare a typed provider/evidence plan for review and approval."""
        from whaxon.core.nemesis_provider import propose_nemesis_workflow_plan
        from whaxon.core.session_v2 import propose_session_command_workflow_plan
        from whaxon.core.workflow import WorkflowPlan
        from whaxon.core.workflow_proposals import (
            propose_capability_workflow_plan,
            propose_finding_verification_plan,
            propose_tool_workflow_plan,
        )

        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "JSON object required"}), 400
        kind = payload.get("kind")
        save = payload.get("save", False)
        if type(save) is not bool:
            return jsonify({"error": "save must be a boolean"}), 400

        proposal_fn = None
        proposal_args = {}
        plan_id = ""
        if kind == "tool":
            try:
                tool_request = WorkflowToolProposalRequest.model_validate(payload)
            except ValidationError:
                return jsonify({
                    "error": "tool proposal requires mission_id, id, tool and target",
                }), 400
            if any(not value.strip() for value in (
                tool_request.mission_id, tool_request.id,
                tool_request.tool, tool_request.target,
            )):
                return jsonify({
                    "error": "tool proposal requires mission_id, id, tool and target",
                }), 400
            if len(tool_request.target) > 2048:
                return jsonify({"error": "target exceeds allowed limits"}), 400
            plan_id = tool_request.id
            proposal_fn = propose_tool_workflow_plan
            proposal_args = {
                "mission_id": tool_request.mission_id,
                "plan_id": tool_request.id,
                "tool_id": tool_request.tool,
                "target": tool_request.target,
            }
        elif kind == "verification":
            try:
                finding_request = WorkflowFindingProposalRequest.model_validate(payload)
            except ValidationError:
                return jsonify({
                    "error": "verification proposal requires mission_id, id, source_job_id, non-negative finding_seq and mode",
                }), 400
            if any(not value.strip() for value in (
                finding_request.mission_id, finding_request.id,
                finding_request.source_job_id, finding_request.mode,
            )) or finding_request.finding_seq < 0:
                return jsonify({
                    "error": "verification proposal requires mission_id, id, source_job_id, non-negative finding_seq and mode",
                }), 400
            if finding_request.mode not in {"verify", "retest"}:
                return jsonify({"error": "mode must be verify or retest"}), 400
            plan_id = finding_request.id
            proposal_fn = propose_finding_verification_plan
            proposal_args = {
                "mission_id": finding_request.mission_id,
                "plan_id": finding_request.id,
                "source_job_id": finding_request.source_job_id,
                "finding_seq": finding_request.finding_seq,
                "mode": finding_request.mode,
            }
        elif kind == "capability":
            required = ("mission_id", "id", "target", "capability_id")
            if any(not isinstance(payload.get(key), str) or not payload[key].strip()
                   for key in required):
                return jsonify({
                    "error": "capability proposal requires mission_id, id, target and capability_id",
                }), 400
            if len(payload["target"]) > 2048:
                return jsonify({"error": "target exceeds allowed limits"}), 400
            inputs = payload.get("inputs", {})
            if not isinstance(inputs, dict):
                return jsonify({"error": "inputs must be a JSON object"}), 400
            if set(payload) - {"kind", "save", *required, "inputs"}:
                return jsonify({"error": "unexpected capability property"}), 400
            plan_id = payload["id"]
            proposal_fn = propose_capability_workflow_plan
            proposal_args = {
                "mission_id": payload["mission_id"], "plan_id": payload["id"],
                "target": payload["target"], "capability_id": payload["capability_id"],
                "inputs": inputs,
            }
        elif kind == "session_command":
            required = ("mission_id", "id", "target", "transport", "username", "command")
            if any(not isinstance(payload.get(key), str) or not payload[key].strip()
                   for key in required):
                return jsonify({
                    "error": "session_command requires mission_id, id, target, transport, username and command",
                }), 400
            if len(payload["target"]) > 2048 or len(payload["command"]) > 8192:
                return jsonify({"error": "target or command exceeds allowed limits"}), 400
            port = payload.get("port")
            if port is not None and (type(port) is not int or not 1 <= port <= 65535):
                return jsonify({"error": "port must be an integer from 1 to 65535"}), 400
            rpc_port_min = payload.get("rpc_port_min")
            rpc_port_max = payload.get("rpc_port_max")
            if payload.get("transport") == "wmi":
                if (type(rpc_port_min) is not int or type(rpc_port_max) is not int
                        or not 1 <= rpc_port_min <= rpc_port_max <= 65535
                        or rpc_port_max - rpc_port_min + 1 > 16384):
                    return jsonify({
                        "error": "WMI requires an explicit RPC port range of at most 16384 ports",
                    }), 400
            elif rpc_port_min is not None or rpc_port_max is not None:
                return jsonify({"error": "RPC port ranges are only valid for WMI"}), 400
            if set(payload) - {
                "kind", "save", *required, "port", "rpc_port_min", "rpc_port_max",
            }:
                return jsonify({"error": "unexpected session_command property"}), 400
            plan_id = payload["id"]
            proposal_fn = propose_session_command_workflow_plan
            proposal_args = {
                "mission_id": payload["mission_id"], "plan_id": payload["id"],
                "target": payload["target"], "transport": payload["transport"],
                "username": payload["username"], "command": payload["command"],
                "port": port, "rpc_port_min": rpc_port_min,
                "rpc_port_max": rpc_port_max,
            }
        elif kind == "nemesis":
            required = ("mission_id", "id", "target", "protocol")
            if any(not isinstance(payload.get(key), str) or not payload[key].strip()
                   for key in required):
                return jsonify({
                    "error": "nemesis requires mission_id, id, target and protocol",
                }), 400
            if len(payload["target"]) > 64:
                return jsonify({"error": "target exceeds allowed limits"}), 400
            port = payload.get("destination_port")
            if port is not None and (type(port) is not int or not 1 <= port <= 65535):
                return jsonify({"error": "destination_port must be an integer from 1 to 65535"}), 400
            if set(payload) - {"kind", "save", *required, "destination_port"}:
                return jsonify({"error": "unexpected nemesis property"}), 400
            plan_id = payload["id"]
            proposal_fn = propose_nemesis_workflow_plan
            proposal_args = {
                "mission_id": payload["mission_id"], "plan_id": payload["id"],
                "target": payload["target"], "protocol": payload["protocol"],
                "destination_port": port,
            }
        else:
            return jsonify({
                "error": "kind must be tool, verification, capability, session_command or nemesis",
            }), 400

        try:
            proposal = proposal_fn(core, **proposal_args)
            created = False
            if save and proposal.get("status") == "proposed":
                created = core.save_workflow_plan(
                    plan_id, WorkflowPlan.from_dict(proposal["plan"]),
                )
            return jsonify({
                **proposal,
                "created": bool(created),
                "execution_submitted": False,
                "approval_granted": False,
            }), 200
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            message = str(exc)
            return jsonify({"error": message}), (
                404 if message.startswith("unknown mission:") else 400
            )

    @app.post("/api/v2/workflows/<plan_id>/followups")
    @limiter.limit("10 per minute")
    def workflow_v2_followups(plan_id):
        """Compile reviewable follow-ups from verified persisted evidence only.

        Persistence is optional. Neither an empty nor a saved proposal grants
        approval, submits a run request, or starts any external operation.
        """
        payload = request.get_json(silent=True)
        if payload is None:
            payload = {}
        if not isinstance(payload, dict):
            return jsonify({
                "error": "max_tasks and save are the only supported fields",
            }), 400
        try:
            followup_request = WorkflowFollowupsRequest.model_validate(payload)
        except ValidationError as exc:
            if any(error["type"] == "extra_forbidden" for error in exc.errors()):
                return jsonify({
                    "error": "max_tasks and save are the only supported fields",
                }), 400
            fields = {error["loc"][0] for error in exc.errors() if error.get("loc")}
            if "max_tasks" in fields:
                return jsonify({"error": "max_tasks must be an integer in 1..100"}), 400
            return jsonify({"error": "save must be a boolean"}), 400
        max_tasks = followup_request.max_tasks
        save = followup_request.save
        try:
            proposal = core.propose_workflow_followups(plan_id, max_tasks=max_tasks)
            created = False
            if save and proposal.plan is not None and proposal.plan_id is not None:
                created = core.save_workflow_plan(proposal.plan_id, proposal.plan)
            return jsonify({
                **proposal.to_dict(), "created": bool(created),
                "execution_started": False, "approval_granted": False,
            }), 200
        except ValueError as exc:
            return jsonify({"error": str(exc)}), (
                404 if "unknown source workflow plan" in str(exc) else 409
            )

    @app.route("/api/v2/operation-mode", methods=["GET", "POST"])
    def workflow_v2_operation_mode():
        """Read or persist the global human-in-the-loop operation mode."""
        if request.method == "POST":
            payload = request.get_json(silent=True)
            try:
                mode_request = OperationModeUpdateRequest.model_validate(payload)
            except ValidationError:
                return jsonify({
                    "error": "mode must be one of manual, assisted, supervised",
                    "approval_granted": False,
                    "execution_submitted": False,
                }), 400
            try:
                updated = core.set_operation_mode(mode_request.mode)
            except (ValueError, TypeError) as exc:
                return jsonify({"error": str(exc)}), 400
            return jsonify({
                **updated,
                "catalog": core.operation_mode_catalog()["modes"],
            }), 200
        return jsonify({
            **core.get_operation_mode(),
            "catalog": core.operation_mode_catalog()["modes"],
        }), 200

    @app.route("/api/v2/missions", methods=["GET", "POST"])
    def workflow_v2_missions():
        if request.method == "POST":
            payload = request.get_json(silent=True)
            try:
                mission_request = WorkflowMissionCreateRequest.model_validate(payload)
            except ValidationError:
                return jsonify({"error": "id and objective strings required"}), 400
            try:
                metadata = (
                    {"operation_mode": mission_request.operation_mode}
                    if mission_request.operation_mode is not None
                    else None
                )
                created = (
                    core.create_mission(
                        mission_request.id,
                        mission_request.objective,
                        metadata=metadata,
                    )
                    if metadata is not None
                    else core.create_mission(
                        mission_request.id, mission_request.objective,
           …28070 tokens truncated…ict):
            return jsonify({"error": "request body must be a JSON object"}), 400
        dependency_ids = data.get("dependency_ids")
        if dependency_ids is not None and (
            not isinstance(dependency_ids, list)
            or len(dependency_ids) > 100
            or any(not isinstance(item, str) or not item or len(item) > 128
                   for item in dependency_ids)
        ):
            return jsonify({"error": "dependency_ids must be a list of valid dependency IDs"}), 400
        try:
            plan = build_remediation_plan(
                dependency_ids=dependency_ids,
                data_dir=Path(core.data_dir),
            )
        except Exception as exc:
            app.logger.exception("Dependency remediation planning failed")
            return jsonify({"error": f"dependency planning failed ({type(exc).__name__})"}), 500
        if plan["unknown_dependency_ids"]:
            return jsonify(plan), 400
        return jsonify(plan)

    @app.post("/api/dependencies/install")
    @limiter.limit("5 per minute")
    def api_dependencies_install():
        """Queue one allowlisted install after exact plan-ID approval."""
        from whaxon.core.dependency_jobs import start_install_operation

        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "request body must be a JSON object"}), 400
        dependency_id = data.get("dependency_id")
        approved_plan_id = data.get("approved_plan_id")
        if (
            not isinstance(dependency_id, str)
            or not dependency_id
            or len(dependency_id) > 128
            or not isinstance(approved_plan_id, str)
            or not re.fullmatch(r"plan-[a-f0-9]{16}", approved_plan_id)
        ):
            return jsonify({"error": "dependency_id and a valid approved_plan_id are required"}), 400
        try:
            operation = start_install_operation(
                dependency_id, approved_plan_id, Path(core.data_dir)
            )
        except ValueError as exc:
            return jsonify({"error": str(exc), "installation_started": False}), 409
        except RuntimeError as exc:
            return jsonify({"error": str(exc), "installation_started": False}), 409
        except OSError as exc:
            app.logger.exception("Dependency installation could not be queued")
            return jsonify({
                "error": f"installation could not be queued ({type(exc).__name__})",
                "installation_started": False,
            }), 500
        return jsonify(operation), 202

    @app.post("/api/dependencies/install-batch")
    @limiter.limit("5 per minute")
    def api_dependencies_install_batch():
        """Queue a profile batch only after exact plan-ID approval."""
        from whaxon.core.dependency_jobs import start_install_batch_operation

        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "request body must be a JSON object"}), 400
        dependency_ids = data.get("dependency_ids")
        approved_plan_id = data.get("approved_plan_id")
        if (
            not isinstance(dependency_ids, list)
            or not dependency_ids
            or len(dependency_ids) > 64
            or any(not isinstance(item, str) for item in dependency_ids)
            or not isinstance(approved_plan_id, str)
            or not re.fullmatch(r"plan-[a-f0-9]{16}", approved_plan_id)
        ):
            return jsonify({"error": "dependency_ids and a valid approved_plan_id are required"}), 400
        try:
            operation = start_install_batch_operation(
                dependency_ids, approved_plan_id, Path(core.data_dir)
            )
        except ValueError as exc:
            return jsonify({"error": str(exc), "installation_started": False}), 409
        except RuntimeError as exc:
            return jsonify({"error": str(exc), "installation_started": False}), 409
        except OSError as exc:
            app.logger.exception("Profile installation could not be queued")
            return jsonify({
                "error": f"profile installation could not be queued ({type(exc).__name__})",
                "installation_started": False,
            }), 500
        return jsonify(operation), 202

    @app.get("/api/dependencies/install/<operation_id>")
    def api_dependencies_install_status(operation_id: str):
        from whaxon.core.dependency_jobs import get_install_operation

        try:
            operation = get_install_operation(Path(core.data_dir), operation_id)
        except (ValueError, OSError, RuntimeError) as exc:
            return jsonify({"error": str(exc)}), 400
        if operation is None:
            return jsonify({"error": "dependency operation not found"}), 404
        return jsonify(operation)

    @app.post("/api/dependencies/install/<operation_id>/cancel")
    @limiter.limit("10 per minute")
    def api_dependencies_install_cancel(operation_id: str):
        from whaxon.core.dependency_jobs import cancel_install_operation

        try:
            operation = cancel_install_operation(Path(core.data_dir), operation_id)
        except (ValueError, OSError, RuntimeError) as exc:
            return jsonify({"error": str(exc)}), 400
        if operation is None:
            return jsonify({"error": "dependency operation not found"}), 404
        return jsonify(operation), 202

    @app.get("/api/settings")
    def api_settings_get():
        try:
            return jsonify(_redact_sensitive_settings(registry.core.settings.get()))
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.post("/api/settings")
    def api_settings_post():
        data = request.get_json(silent=True) or {}
        try:
            updated = registry.core.settings.save(data)
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        except Exception as e:
            return jsonify({"error": str(e)}), 500
        return jsonify(_redact_sensitive_settings(updated))

    @app.get("/api/pivot/graph")
    def api_pivot_graph():
        from whaxon.core import pivot as _pivot
        try:
            conn = registry.core.store._conn()
        except Exception:
            conn = None
        if conn is None:
            return jsonify({"edges": [], "count": 0})
        try:
            return jsonify(_pivot.graph(conn))
        finally:
            try: conn.close()
            except Exception: pass

    @app.get("/api/pivot/sessions/<session_id>/chain")
    def api_pivot_chain(session_id: str):
        from whaxon.core import pivot as _pivot
        conn = getattr(registry.core.store, "_conn", None)
        if conn is None:
            return jsonify({"session_id": session_id, "root_exploits": [], "descendants": []})
        return jsonify(_pivot.chain_for_session(conn, session_id))

    @app.get("/api/pivot/candidates")
    def api_pivot_candidates():
        """Ask each live session for its routing table; return subnets it can
        reach that the host probably cannot."""
        if not _legacy_msf_execution_enabled():
            return {
                "error": "Legacy Metasploit session inspection is disabled.",
                "legacy_execution_enabled": False,
                "approval_granted": False,
                "execution_submitted": False,
            }, 410
        from whaxon.core import autopivot as _ap
        results = []
        try:
            sessions = registry.core.msf.sessions()
        except Exception:
            sessions = {}
        for sid in sessions:
            session_error = _msf_session_scope_error(str(sid))
            if session_error:
                results.append({
                    "session_id": str(sid),
                    "candidates": [],
                    "error": "session authorization failed; no command was sent",
                })
                continue
            try:
                cands = _ap.detect(registry.core.msf, sid)
            except Exception as e:
                cands = [{"error": str(e)}]
            results.append({"session_id": str(sid), "candidates": cands})
        return jsonify({"sessions": results})

    @app.get("/api/ui-v2/findings")
    def api_ui_v2_findings():
        """Return a stable bounded page of persisted jobs/findings for V2 UI.

        Unlike the full report endpoint, this deliberately avoids report
        enrichment and pivot-chain generation so auxiliary pages remain
        responsive even when optional report enrichment is slow. Page metadata
        makes omitted older jobs and findings explicit to clients.
        """
        raw_limit = request.args.get("limit", "500")
        raw_offset = request.args.get("offset", "0")
        if (
            len(request.args.getlist("limit")) > 1
            or len(request.args.getlist("offset")) > 1
            or len(raw_limit) > 3 or len(raw_offset) > 10
            or not raw_limit.isascii() or not raw_limit.isdecimal()
            or not raw_offset.isascii() or not raw_offset.isdecimal()
        ):
            return jsonify({"error": "limit and offset must be decimal integers"}), 400
        limit = int(raw_limit)
        offset = int(raw_offset)
        if not 1 <= limit <= 500 or offset > 2_147_483_647:
            return jsonify({"error": "limit or offset is outside the supported range"}), 400
        try:
            entries, total_jobs, total_findings, returned_findings = (
                registry.core.store.history_page(limit=limit, offset=offset)
            )
            has_more = offset + len(entries) < total_jobs
            return jsonify({
                "jobs": entries,
                "page": {
                    "limit": limit,
                    "offset": offset,
                    "total_jobs": total_jobs,
                    "returned_jobs": len(entries),
                    "total_findings": total_findings,
                    "returned_findings": returned_findings,
                    "has_more": has_more,
                    "next_offset": offset + len(entries) if has_more else None,
                },
            })
        except Exception as exc:
            return jsonify({
                "error": "Unable to load live findings",
                "detail": str(exc),
            }), 500

    @app.post("/api/v2/findings/<job_id>/<int:seq>/triage")
    def api_v2_finding_triage(job_id: str, seq: int):
        data = request.get_json(silent=True) or {}
        status = str(data.get("status") or "").lower().strip()
        allowed = {"confirmed", "false_positive", "accepted_risk", "verified", "refuted", "candidate"}
        if status not in allowed:
            return jsonify({"error": f"status must be one of {sorted(allowed)}"}), 400
        # Audit attribution is derived strictly from the authenticated request actor
        actor = _request_actor()
        reason = str(data.get("reason") or "")[:5000]
        findings = registry.core.store.get_findings(job_id)
        if findings is None:
            return jsonify({"error": "unknown job"}), 404
        target_f = next((f for f in findings if f.get("seq") == seq), None)
        if target_f is None:
            return jsonify({"error": f"finding sequence {seq} not found in job {job_id}"}), 404
        registry.core.store.update_verification(job_id, seq, status, by=actor, reason=reason)
        return jsonify({
            "job_id": job_id,
            "seq": seq,
            "verification_status": status,
            "verified_by": actor,
            "by": actor,
            "reason": reason,
            "ok": True,
        })

    @app.post("/api/v2/findings/<job_id>/<int:seq>/verify-evidence")
    def api_v2_finding_verify_evidence(job_id: str, seq: int):
        import hashlib
        import json as _json
        import time as _time

        findings = registry.core.store.get_findings(job_id)
        if findings is None:
            return jsonify({"error": "unknown job"}), 404
        target_f = next((f for f in findings if f.get("seq") == seq), None)
        if target_f is None:
            return jsonify({"error": f"finding sequence {seq} not found in job {job_id}"}), 404
        canonical = _json.dumps(target_f, sort_keys=True, default=str)
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        seal_status = registry.core.store.get_workflow_evidence_seal_status(job_id)
        req_data = request.get_json(silent=True) or {}
        expected = req_data.get("expected_digest") or req_data.get("sha256") or req_data.get("digest")
        if expected:
            verified = (digest.lower() == expected.lower() or f"sha256:{digest.lower()}" == expected.lower())
        else:
            verified = bool(seal_status.get("verified"))
        return jsonify({
            "job_id": job_id,
            "seq": seq,
            "digest": digest,
            "sha256": digest,
            "expected_digest": expected or seal_status.get("expected_digest"),
            "verified": verified,
            "sealed": bool(seal_status.get("sealed")),
            "status": "verified" if verified else seal_status.get("status", "unsealed"),
            "verified_at": _time.time(),
        })

    @app.get("/api/v2/findings/<job_id>/<int:seq>/export")
    def api_v2_finding_export(job_id: str, seq: int):
        import hashlib
        import json as _json
        import time as _time

        from flask import Response

        findings = registry.core.store.get_findings(job_id)
        if findings is None:
            return jsonify({"error": "unknown job"}), 404
        target_f = next((f for f in findings if f.get("seq") == seq), None)
        if target_f is None:
            return jsonify({"error": f"finding sequence {seq} not found in job {job_id}"}), 404
        job = registry.core.store.get(job_id) or {}
        canonical = _json.dumps(target_f, sort_keys=True, default=str)
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        bundle = {
            "version": "whaxon.finding.bundle.v1",
            "job_id": job_id,
            "job_metadata": {
                "tool": job.get("tool"),
                "target": job.get("target"),
                "status": job.get("status"),
                "exit_code": job.get("exit_code"),
            },
            "finding": target_f,
            "sha256_evidence_digest": digest,
            "exported_at": _time.time(),
        }
        as_download = request.args.get("download") in ("1", "true")
        payload = _json.dumps(bundle, indent=2, sort_keys=True)
        if as_download:
            return Response(
                payload,
                mimetype="application/json",
                headers={"Content-Disposition": f"attachment; filename=finding-{job_id}-{seq}.json"},
            )
        return Response(payload, mimetype="application/json")

    @app.post("/api/v2/jobs/<job_id>/verify-integrity")
    def api_v2_job_verify_integrity(job_id: str):
        import hashlib
        import json as _json
        import time as _time

        job = registry.get(job_id)
        if job is None:
            return jsonify({"error": "unknown job"}), 404

        canonical_data = {
            "id": job.get("id"),
            "tool": job.get("tool"),
            "target": job.get("target"),
            "status": job.get("status"),
            "exit_code": job.get("exit_code"),
            "duration_s": job.get("duration_s"),
            "lines": [(ln.get("stream"), ln.get("text")) for ln in (job.get("lines") or [])],
        }
        canonical = _json.dumps(canonical_data, sort_keys=True, default=str)
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        seal_status = registry.core.store.get_workflow_evidence_seal_status(job_id)
        req_data = request.get_json(silent=True) or {}
        expected = req_data.get("expected_digest") or req_data.get("sha256") or req_data.get("digest")
        if expected:
            verified = (digest.lower() == expected.lower() or f"sha256:{digest.lower()}" == expected.lower())
        else:
            verified = bool(seal_status.get("verified"))
        return jsonify({
            "job_id": job_id,
            "sha256": digest,
            "lines_count": len(job.get("lines") or []),
            "expected_digest": expected or seal_status.get("expected_digest"),
            "sealed": bool(seal_status.get("sealed")),
            "verified": verified,
            "status": "verified" if verified else seal_status.get("status", "unsealed"),
            "verified_at": _time.time(),
        })

    @app.post("/api/v2/jobs/<job_id>/requeue")
    def api_v2_job_requeue(job_id: str):
        import asyncio
        import uuid
        job = registry.get(job_id)
        if job is None:
            return jsonify({"error": "unknown job"}), 404
        target = job.get("target") or ""
        scope_ok = _check_execution_scope(registry.core.scope, target)
        if not scope_ok:
            return jsonify({
                "error": f"Target '{target}' is not in active authorized scope",
                "in_scope": False,
            }), 403

        tool = job.get("tool") or ""
        new_job_id = f"job-{uuid.uuid4().hex[:12]}"
        registry.ensure(new_job_id)

        # Enqueue and trigger real tool execution through runner
        runner.submit(lambda: asyncio.run(registry.core.runner.run_tool(
            tool_id=tool,
            target=target,
            job_id=new_job_id,
        )))

        return jsonify({
            "status": "ok",
            "job_id": job_id,
            "new_job_id": new_job_id,
            "target": target,
            "tool": tool,
            "in_scope": True,
            "requeued": True,
            "execution_submitted": True,
            "message": f"Job {job_id} ({tool}) re-queued as {new_job_id} for execution against {target}",
        })

    @app.get("/api/report")
    def api_report():
        """Generate an engagement report.

        Query params:
          engagement=<name>   default: 'default'
          format=md|json      default: 'md'
        """
        from whaxon.core import report as _report
        eng = request.args.get("engagement") or "default"
        fmt = (request.args.get("format") or request.args.get("fmt") or "md").lower()
        # Keep the HTTP contract aligned with the report CLI.  Previously an
        # unknown format silently fell through to Markdown, which made a
        # caller believe it had received the requested representation while
        # actually receiving a different media type and payload.
        if fmt not in {"md", "json", "html", "htm", "pdf", "whaxon"}:
            return jsonify({"error": f"unsupported report format: {fmt}"}), 400
        jobs_filter = (request.args.get("jobs") or "").strip()
        wanted = {j.strip() for j in jobs_filter.split(",") if j.strip()} if jobs_filter else None
        data = _report._load(registry.core.store, eng, job_ids=wanted)
        # attach pivot chains filtered strictly to included jobs/targets
        chains = _report.attach_chains(registry.core.store)
        if wanted:
            job_targets = {e["job"].get("target") for e in data.get("jobs", []) if e.get("job")}
            data["chains"] = [
                c for c in chains
                if any(
                    step.get("job_id") in wanted or step.get("target") in job_targets
                    for step in c.get("steps", [])
                )
            ]
        else:
            data["chains"] = chains
        # Coverage is evidence of work that was not performed. Keep the same
        # persisted records in the API exports as the CLI report path.
        for entry in data.get("jobs", []):
            entry["coverage"] = registry.core.store.list_coverage(entry["job"]["id"])
        if fmt == "json":
            resp = jsonify(data)
            resp.headers["Content-Disposition"] = "attachment; filename=whaxon-report.json"
            return resp
        if fmt in ("html", "htm"):
            resp = app.response_class(_report.to_html(data), mimetype="text/html")
            resp.headers["Content-Disposition"] = "attachment; filename=whaxon-report.html"
            return resp
        md = _report.to_markdown(data, chains=data.get("chains", []))
        if fmt == "pdf":
            try:
                pdf = _report.to_pdf_bytes(data)
            except Exception as e:
                return {"error": f"pdf render failed: {e}"}, 500
            return app.response_class(pdf, mimetype="application/pdf",
                headers={"Content-Disposition": "attachment; filename=whaxon-report.pdf"})
        if fmt == "whaxon":
            import datetime as _dt
            import hashlib as _hashlib
            import json as _json
            canonical = _json.dumps(data, default=str, sort_keys=True)
            digest = _hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            from whaxon import __version__ as _whaxon_version
            envelope = {
                "format": "whaxon",
                "version": 1,
                "generated": data.get("generated") or _dt.datetime.now().isoformat(timespec="seconds"),
                "tool": "whaxon/" + _whaxon_version,
                "engagement": eng,
                "integrity": "sha256:" + digest,
                "integrity_note": "SHA-256 covers the payload for integrity checking only; the envelope is unsigned and has no external trust anchor, so it does not prove authenticity.",
                "payload": data,
            }
            out = _json.dumps(envelope, default=str, indent=2)
            resp = app.response_class(out, mimetype="application/json")
            resp.headers["Content-Disposition"] = "attachment; filename=whaxon-report.whaxon"
            return resp
        resp = app.response_class(md, mimetype="text/markdown")
        resp.headers["Content-Disposition"] = "attachment; filename=whaxon-report.md"
        return resp

    @app.post("/api/v2/reports/verify-manifest")
    def api_v2_reports_verify_manifest():
        """Cryptographically verify the SHA-256 evidence manifest seal for an engagement or report payload."""
        data = request.get_json(silent=True) or {}
        envelope = data.get("envelope") or data.get("report")
        import hashlib as _hl
        import json as _js
        if envelope and isinstance(envelope, dict) and "payload" in envelope and "integrity" in envelope:
            canonical = _js.dumps(envelope["payload"], default=str, sort_keys=True)
            digest = "sha256:" + _hl.sha256(canonical.encode("utf-8")).hexdigest()
            valid = digest == envelope["integrity"]
            return jsonify({
                "valid": valid,
                "calculated_digest": digest,
                "expected_digest": envelope.get("integrity"),
                "status": "verified" if valid else "tampered",
                "tampered": not valid,
            })

        engagement = data.get("engagement") or request.args.get("engagement") or "default"
        import datetime as _dt

        from whaxon.core import report as _report
        try:
            report_data = _report._load(registry.core.store, engagement)
            report_data["chains"] = _report.attach_chains(registry.core.store)
            canonical = _js.dumps(report_data, default=str, sort_keys=True)
            digest = "sha256:" + _hl.sha256(canonical.encode("utf-8")).hexdigest()
            jobs = report_data.get("jobs", [])
            valid_seals = 0
            for entry in jobs:
                jid = entry.get("job", {}).get("id")
                if jid and registry.core.store.has_valid_workflow_evidence_seal(jid):
                    valid_seals += 1

            expected = data.get("expected_digest") or data.get("manifest_hash")
            if expected:
                valid = bool(digest == expected)
            else:
                valid = bool(len(jobs) > 0 and valid_seals == len(jobs))

            status = "verified" if valid else ("unsealed" if valid_seals == 0 else "tampered")
            return jsonify({
                "valid": valid,
                "status": status,
                "engagement": engagement,
                "manifest_hash": digest,
                "expected_digest": expected,
                "job_count": len(jobs),
                "finding_count": report_data.get("finding_count", 0),
                "verified_seals": valid_seals,
                "unsealed_jobs": len(jobs) - valid_seals,
                "timestamp": report_data.get("generated") or _dt.datetime.now().isoformat(),
            })
        except Exception as exc:
            return jsonify({"error": str(exc), "valid": False}), 500

    @app.post("/api/v2/reports/generate")
    def api_v2_reports_generate():
        """Trigger compilation of a mission or engagement report deliverable."""
        data = request.get_json(silent=True) or {}
        engagement = data.get("engagement") or "default"
        mission_id = data.get("mission_id")
        plan_id = data.get("plan_id")
        fmt = (data.get("format") or "json").lower()
        if fmt not in ("json", "md", "html", "pdf", "whaxon"):
            return jsonify({"error": f"unsupported report format: {fmt}"}), 400

        import datetime as _dt
        import hashlib as _hl
        import json as _js

        from whaxon.core import report as _report

        if mission_id and not plan_id:
            try:
                mission_report = core.workflow_mission_report(mission_id)
                canonical = _js.dumps(mission_report, default=str, sort_keys=True)
                digest = "sha256:" + _hl.sha256(canonical.encode("utf-8")).hexdigest()
                download_url = f"/api/v2/missions/{mission_id}/report?format={fmt}"
                return jsonify({
                    "status": "generated",
                    "mission_id": mission_id,
                    "format": fmt,
                    "manifest_hash": digest,
                    "report": mission_report,
                    "download_url": download_url,
                    "generated_at": _dt.datetime.now().isoformat(timespec="seconds"),
                })
            except Exception as exc:
                return jsonify({"error": str(exc)}), 400

        try:
            report_data = _report._load(registry.core.store, engagement)
            report_data["chains"] = _report.attach_chains(registry.core.store)
            canonical = _js.dumps(report_data, default=str, sort_keys=True)
            digest = "sha256:" + _hl.sha256(canonical.encode("utf-8")).hexdigest()
            return jsonify({
                "status": "generated",
                "engagement": engagement,
                "format": fmt,
                "manifest_hash": digest,
                "finding_count": report_data.get("finding_count", 0),
                "job_count": report_data.get("job_count", 0),
                "download_url": f"/api/report?format={fmt}&engagement={engagement}",
                "generated_at": report_data.get("generated") or _dt.datetime.now().isoformat(timespec="seconds"),
            })
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @app.get("/api/loot")
    def api_loot():
        """Aggregate loot-kind findings across all jobs, deduped."""
        loot_kinds = {"env_var", "sysinfo", "platform", "ntlm_hash",
                      "service", "msf_session", "msf_loot", "msf_loot_file",
                      "sqlmap_database", "sqlmap_table", "sqlmap_row",
                      "nuclei_finding", "cve", "exploit_suggestion",
                      "network_iface", "system_section"}
        limit = int(request.args.get("limit", 500))
        seen = set()
        out = []
        for job in registry.history(limit=200):
            try:
                findings = registry.get_findings(job["id"]) or []
            except Exception:
                continue
            for f in findings:
                kind = f.get("kind")
                if kind not in loot_kinds:
                    continue
                # dedupe key: (kind, canonical payload)
                d = f.get("data") or {}
                key_parts = [kind]
                for k in ("name", "value", "user", "port", "proto",
                          "session_id", "path", "field", "platform"):
                    if k in d:
                        key_parts.append(str(d[k]))
                key = tuple(key_parts)
                if key in seen:
                    continue
                seen.add(key)
                out.append({**f, "_job_id": job["id"]})
                if len(out) >= limit:
                    break
            if len(out) >= limit:
                break
        return jsonify({"count": len(out), "loot": out})

    @app.get("/api/jobs/<job_id>")
    def get_job(job_id: str):
        job = registry.get(job_id)
        if job is None:
            return {"error": "unknown job"}, 404
        return jsonify(job)

    @app.get("/settings")
    def settings_page():
        from flask import render_template as _rt
        return _rt("settings.html")

    @app.get("/ui-v2/run")
    def ui_v2_run():
        """Canonical run and orchestration page backed by the live job API."""
        return _render_canonical_ui_v2("/ui-v2/run")

    @app.get("/ui-v2")
    @app.get("/ui-v2/dashboard")
    def ui_v2_home():
        """Canonical dashboard backed by live WHAXON state."""
        return _render_canonical_ui_v2("/ui-v2")

    @app.get("/ui-v2/findings")
    def ui_v2_findings():
        """Canonical findings design, wired to live report and validation APIs."""
        return _render_canonical_ui_v2("/ui-v2/findings")

    @app.get("/ui-v2/scope")
    def ui_v2_scope():
        """Canonical scope and targets page backed by the live ScopeManager."""
        return _render_canonical_ui_v2("/ui-v2/scope")

    @app.get("/ui-v2/report")
    def ui_v2_report():
        """Canonical report and PTES page backed by live report APIs."""
        return _render_canonical_ui_v2("/ui-v2/report")

    @app.get("/ui-v2/reports")
    def ui_v2_reports():
        """Canonical report page backed by the live report API."""
        return _render_canonical_ui_v2("/ui-v2/reports")

    @app.get("/ui-v2/history")
    def ui_v2_history():
        """Canonical job history page backed by recorded WHAXON jobs."""
        return _render_canonical_ui_v2("/ui-v2/history")

    @app.get("/ui-v2/diagnostics")
    def ui_v2_diagnostics():
        """Canonical diagnostics page backed by live health and tool APIs."""
        return _render_canonical_ui_v2("/ui-v2/diagnostics")

    @app.get("/ui-v2/evidence")
    def ui_v2_evidence():
        """Canonical evidence inspector backed by recorded job evidence."""
        return _render_canonical_ui_v2("/ui-v2/evidence")

    @app.get("/ui-v2/ai")
    def ui_v2_ai():
        """Canonical AI strategy gate backed by live AI run and scope APIs."""
        return _render_canonical_ui_v2("/ui-v2/ai")

    @app.get("/ui-v2/retest")
    def ui_v2_retest():
        """Canonical remediation retest page backed by verified findings."""
        return _render_canonical_ui_v2("/ui-v2/retest")

    @app.get("/ui-v2/chains")
    def ui_v2_chains():
        """Canonical attack-chain page backed by stored pivot graph data."""
        return _render_canonical_ui_v2("/ui-v2/chains")

    @app.get("/ui-v2/adapters")
    def ui_v2_adapters():
        """Canonical adapter manager backed by the live tool catalog."""
        return _render_canonical_ui_v2("/ui-v2/adapters")

    @app.get("/ui-v2/settings")
    def ui_v2_settings():
        """Read-only settings and API explorer with secret redaction."""
        return _render_canonical_ui_v2("/ui-v2/settings")

    @app.get("/ui-v2/audit")
    def ui_v2_audit():
        """Show recorded execution metadata without inventing cryptographic claims."""
        return _render_canonical_ui_v2("/ui-v2/audit")

    @app.get("/ui-v2/monitoring")
    def ui_v2_monitoring():
        return _render_canonical_ui_v2("/ui-v2/monitoring")

    @app.get("/ui-v2/bas")
    def ui_v2_bas():
        return _render_canonical_ui_v2("/ui-v2/bas")

    @app.get("/ui-v2/bug-bounty")
    def ui_v2_bug_bounty():
        return _render_canonical_ui_v2("/ui-v2/bug-bounty")

    @app.get("/ui-v2/compliance")
    def ui_v2_compliance():
        return _render_canonical_ui_v2("/ui-v2/compliance")

    @app.get("/ui-v2/ptaas")
    def ui_v2_ptaas():
        return _render_canonical_ui_v2("/ui-v2/ptaas")

    @app.get("/ui-v2/threat-intel")
    def ui_v2_threat_intel():
        return _render_canonical_ui_v2("/ui-v2/threat-intel")

    @app.get("/ui-v2/approvals")
    def ui_v2_approvals():
        return _render_canonical_ui_v2("/ui-v2/approvals")

    @app.get("/ui")
    def ui():
        return render_template("index.html")

    @app.post("/api/jobs/<job_id>/cancel")
    def cancel_job(job_id: str):
        if core.store.is_engine_v2_execution_job(job_id):
            return jsonify({
                "ok": False,
                "job_id": job_id,
                "error": "Engine V2 jobs must be cancelled through their durable workflow run request",
                "cancellation_endpoint": "/api/v2/workflow-runs/<request_id>/cancel",
            }), 409
        ok = _cancel_job_blocking(core, job_id)
        return {"ok": ok, "job_id": job_id}

    @app.get("/")
    def index():
        from flask import redirect
        return redirect("/ui-v2")

    return app


def create_app_factory(host: str | None = None, port: int | None = None):
    """Gunicorn entry point. Reads env vars, with optional explicit host/port.

    When host or port is provided, WHAXON_HOST/WHAXON_PORT are also set in
    os.environ so create_app's exposed-on-network warning fires correctly.
    """
    if host is None:
        host = os.environ.get("WHAXON_HOST", "127.0.0.1")
    if port is None:
        port = int(os.environ.get("WHAXON_PORT", "5001"))

    # Never synthesize the known demo credentials for a network-facing
    # listener. Loopback development remains convenient; remote deployments
    # must explicitly configure a non-default username and password.
    import ipaddress
    try:
        loopback = ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        loopback = host.lower() == "localhost"
    configured_user = os.environ.get("WHAXON_AUTH_USER", "").strip()
    configured_pass = os.environ.get("WHAXON_AUTH_PASS", "")
    configured_hash = os.environ.get("WHAXON_AUTH_PASS_HASH", "").strip()
    if not loopback and not _remote_auth_ready(
        configured_user, configured_pass, configured_hash
    ):
        raise RuntimeError(
            "Refusing to expose WHAXON on a non-loopback host without "
            "explicit non-default authentication credentials."
        )
    if not loopback:
        allow_insecure = os.environ.get("WHAXON_ALLOW_INSECURE_HTTP", "").strip().lower() in {"1", "true", "yes"}
        has_tls = bool(os.environ.get("WHAXON_TLS_CERT") and os.environ.get("WHAXON_TLS_KEY"))
        if not has_tls and not allow_insecure:
            raise RuntimeError(
                f"Refusing to expose WHAXON on non-loopback host '{host}' with unencrypted HTTP Basic Auth. "
                "Terminate TLS with a reverse proxy, configure TLS, or pass --allow-insecure-http "
                "(set WHAXON_ALLOW_INSECURE_HTTP=1) to explicitly allow plaintext HTTP."
            )
        if not has_tls and allow_insecure:
            import sys
            print(
                f"  [!] SECURITY WARNING: Binding Basic Auth to non-loopback host '{host}' without TLS encryption.\n"
                f"      Credentials and forensic evidence will be transmitted in plaintext across the network.\n"
                f"      Use a TLS reverse proxy or configure certificates before production deployment.",
                file=sys.stderr,
            )

    os.environ["WHAXON_HOST"] = host
    os.environ["WHAXON_PORT"] = str(port)
    os.environ.setdefault("WHAXON_AUTH_USER", "whaxon")
    if not os.environ.get("WHAXON_AUTH_PASS_HASH", "").strip():
        os.environ["WHAXON_AUTH_PASS_HASH"] = _hash_pw(
            os.environ.get("WHAXON_AUTH_PASS", "whaxon")
        )
    data_dir = Path(os.environ.get("WHAXON_DATA", "data"))
    core = Core(data_dir=data_dir)
    registry = JobRegistry(core)
    runner = AsyncRunner(core)
    app = create_app(core, registry, runner)
    # Recover queued (not running/uncertain) requests after service restart.
    if not _v2_worker_externally_supervised():
        runner.submit(lambda: asyncio.run(core.drain_workflow_run_requests()))
    return app


def main(args: list[str] | None = None) -> None:
    host = os.environ.get("WHAXON_HOST", "127.0.0.1")
    port = int(os.environ.get("WHAXON_PORT", "5001"))
    import ipaddress
    try:
        loopback = ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        loopback = host.lower() == "localhost"

    # Convenience defaults are permitted only for loopback development.
    # Validate remote credentials before creating a fallback hash; otherwise a
    # custom username with an omitted password could inherit the demo password.
    if not loopback:
        configured_user = os.environ.get("WHAXON_AUTH_USER", "").strip()
        configured_pass = os.environ.get("WHAXON_AUTH_PASS", "")
        configured_hash = os.environ.get("WHAXON_AUTH_PASS_HASH", "").strip()
        if not _remote_auth_ready(
            configured_user, configured_pass, configured_hash
        ):
            raise SystemExit(
                "Refusing network exposure without explicit non-default "
                "WHAXON_AUTH_USER and WHAXON_AUTH_PASS or WHAXON_AUTH_PASS_HASH."
            )
    else:
        os.environ.setdefault("WHAXON_AUTH_USER", "whaxon")

    # Hash the explicitly supplied password only after remote credentials have
    # passed validation. This keeps custom remote credentials usable without
    # ever manufacturing a known password for an exposed listener.
    if not os.environ.get("WHAXON_AUTH_PASS_HASH", "").strip():
        os.environ["WHAXON_AUTH_PASS_HASH"] = _hash_pw(
            os.environ.get("WHAXON_AUTH_PASS", "whaxon")
        )

    data_dir = Path(os.environ.get("WHAXON_DATA", "data"))

    core = Core(data_dir=data_dir)
    registry = JobRegistry(core)
    runner = AsyncRunner(core)

    app = create_app(core, registry, runner)
    if not _v2_worker_externally_supervised():
        runner.submit(lambda: asyncio.run(core.drain_workflow_run_requests()))
    auth_user = os.environ.get("WHAXON_AUTH_USER", "")
    auth_on = "enabled" if auth_user else "DISABLED"
    print()
    print("  WHAXON web interface")
    print(f"  → http://{host}:{port}/ui-v2")
    print(f"  → data directory: {data_dir}")
    print(f"  → authentication: {auth_on}" + (f" (user: {auth_user})" if auth_user else ""))
    print()
    auth_pass_effective = os.environ.get("WHAXON_AUTH_PASS", "whaxon")
    is_default_creds = (auth_user == "whaxon" and auth_pass_effective == "whaxon")
    is_loopback = host in ("127.0.0.1", "::1")
    if is_default_creds and not is_loopback:
        print()
        print("  ERROR: default credentials (whaxon/whaxon) on non-loopback host " + host + ".")
        print("  Set WHAXON_AUTH_USER and WHAXON_AUTH_PASS before exposing on a network.")
        print("  Refusing to start.")
        raise SystemExit(1)
    if is_default_creds:
        print("  NOTE: default credentials (whaxon/whaxon) in use. Safe on loopback only.")
        print("  Change WHAXON_AUTH_USER / WHAXON_AUTH_PASS before exposing on a network.")
        print()
    # Dev server. whaxon serve uses waitress via serve.py instead.
    app.run(host=host, port=port, debug=False, use_reloader=False)
