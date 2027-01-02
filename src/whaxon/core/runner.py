"""Executes external tools, streams output through the event bus."""
from __future__ import annotations

import asyncio
import json
import os
import shlex
import signal
import time
import uuid
from collections.abc import Sequence
from pathlib import Path

from .events import (
    EventBus,
    JobFailed,
    JobFindings,
    JobFinished,
    JobOutput,
    JobStarted,
)
from .scope import OutOfScopeError, ScopeMatch
from whaxon.security_governor import SecurityGovernor


class _PinnedScopeDenied(RuntimeError):
    """RuntimeError subclass carrying scope metadata for deferred pinned denials."""

    def __init__(self, message: str, *, reason: str = "", matched_rule: str = "") -> None:
        super().__init__(message)
        self.reason = reason
        self.matched_rule = matched_rule




class _SessionProcessResult(str):
    """String-compatible output carrying the local transport process status."""

    exit_code: int
    cancelled: bool
    output_truncated: bool

    def __new__(cls, output: str, exit_code: int, *, cancelled: bool = False, output_truncated: bool = False):
        value = super().__new__(cls, output)
        value.exit_code = int(exit_code)
        value.cancelled = bool(cancelled)
        value.output_truncated = bool(output_truncated)
        return value

class _NullVulnDB:
    """A vulndb that has no records. Used when no vulndb is configured,
    so resolve() still annotates every finding with severity_source."""

    def lookup(self, cve_id):
        return None


class ToolRunner:
    def __init__(self, bus: EventBus, catalog=None, scope=None, route_resolver=None, vulndb=None, security_governor=None) -> None:
        self._bus = bus
        self._catalog = catalog
        self._scope = scope  # required by every network execution entry point
        self._route_resolver = route_resolver  # optional callable(target_host) -> Route | None
        self._vulndb = vulndb  # optional VulnDB, used to resolve severity from CVSS
        # All local and session execution paths share the same admission facade.
        self._security_governor = security_governor or SecurityGovernor(Path.cwd())
        self._session_lookup = None
        self._procs: dict[str, asyncio.subprocess.Process] = {}
        self._proc_loops: dict[str, asyncio.AbstractEventLoop] = {}
        self._lines_by_job: dict[str, list[tuple[str, str]]] = {}
        self._active_nemesis_jobs: set[str] = set()
        self._cancelled_jobs: set[str] = set()

    @staticmethod
    def _scheduler_attempt_ids(task_context: object, error_message: str) -> tuple[str, str, str]:
        """Return validated, scheduler-owned plan/task/attempt identifiers."""
        plan_id = getattr(task_context, "_plan_id", None)
        task_id = getattr(task_context, "id", None)
        attempt_id = getattr(task_context, "_attempt_id", None)
        if not isinstance(plan_id, str) or not plan_id:
            raise RuntimeError(error_message)
        if not isinstance(task_id, str) or not task_id:
            raise RuntimeError(error_message)
        if not isinstance(attempt_id, str) or not attempt_id:
            raise RuntimeError(error_message)
        return plan_id, task_id, attempt_id

    def create_provider_staging_dir(self, job_id: str, *, prefix: str = "provider") -> Path:
        """Create a private per-dispatch directory for generated credential files."""
        import re
        import tempfile

        if not isinstance(job_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", job_id):
            raise ValueError("invalid provider job id")
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", prefix):
            raise ValueError("invalid provider staging prefix")
        base = Path(os.environ.get("WHAXON_PROVIDER_STAGING_ROOT", "/dev/shm/whaxon-provider"))
        if base.is_symlink():
            raise RuntimeError("provider staging root is a symlink")
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(base, 0o700)
        root_stat = base.stat()
        if not base.is_dir() or root_stat.st_uid != os.getuid() or (root_stat.st_mode & 0o777) != 0o700:
            raise RuntimeError("provider staging root is not a private service-owned directory")
        mount_data = Path("/proc/self/mountinfo").read_text(encoding="ascii")
        mounts = []
        for line in mount_data.splitlines():
            fields = line.split()
            if len(fields) > 9 and fields[4] in (str(base), str(base.parent), "/dev/shm"):
                sep = fields.index("-")
                mounts.append(fields[sep + 1])
        if "tmpfs" not in mounts:
            raise RuntimeError("provider staging root must reside on tmpfs")
        path = Path(tempfile.mkdtemp(prefix=f"whaxon-{prefix}-", dir=str(base)))
        os.chmod(path, 0o700)
        return path

    def _resolve_findings(self, findings):
        """Run each finding through the severity resolver. Returns a list
        of dicts (the shape the store expects). Annotations are always set,
        including severity_source, even when no vulndb is configured."""
        from .severity import resolve
        db = self._vulndb if self._vulndb is not None else _NullVulnDB()
        out = []
        for f in findings:
            try:
                out.append(resolve(f, db))
            except Exception:
                out.append(f.to_dict() if hasattr(f, "to_dict") else f)
        return out

    def bind_catalog(self, catalog) -> None:
        """Wire the catalog after construction (Core does this)."""
        self._catalog = catalog

    def bind_session_lookup(self, lookup) -> None:
        """Bind persisted session metadata used for dispatch-time authorization."""
        self._session_lookup = lookup

    def _check_execution_scope(self, target: str) -> ScopeMatch:
        """Resolve authorization through the shared V2 execution scope gate.

        Compatibility with the legacy generic check method is deliberately
        excluded here: it does not bind DNS resolution to an execution
        destination. Missing services, storage failures, and malformed
        decisions all fail closed before side effects.
        """
        if self._scope is None:
            raise RuntimeError("execution authorization service is unavailable")
        checker = getattr(self._scope, "check_for_pinned_execution", None) or getattr(
            self._scope, "check_for_execution", None
        )
        if not callable(checker):
            raise RuntimeError("V2 execution authorization service is unavailable")
        decision = checker(target)
        if not isinstance(decision, ScopeMatch) or type(decision.allowed) is not bool:
            raise RuntimeError("V2 execution authorization returned an invalid decision")
        return decision

    @staticmethod
    def _session_host(value: object) -> str:
        """Extract a host from an MSF peer/host field without retaining its port."""
        host = str(value or "").strip()
        if host.startswith("[") and "]" in host:
            return host[1:host.index("]")]
        if host.count(":") == 1:
            name, port = host.rsplit(":", 1)
            if port.isdigit():
                return name
        return host

    @classmethod
    def _canonical_session_host(cls, value: object) -> str:
        """Normalize a persisted/live session host for identity comparison."""
        import ipaddress

        host = cls._session_host(value).lower().rstrip(".")
        try:
            return ipaddress.ip_address(host).compressed
        except ValueError:
            return host

    def _authorize_session_host(self, value: object, *, source: str) -> str:
        host = self._session_host(value)
        if not host:
            raise ValueError(f"cannot authorize Metasploit session: {source} host is missing")
        self._validate_session_command(command, transport="smb")
        match = self._check_execution_scope(host)
        if match.allowed is not True:
            raise OutOfScopeError(host, match.reason, match.matched_rule)
        return host

    def _authorize_pivot_route(
        self, target_host: str, route: object,
        *, expected_target_port: int | None = None,
    ):
        """Bind a pivot to an open, persisted session and its live peer identity."""
        route_host = self._session_host(getattr(route, "target_host", ""))
        local_port = getattr(route, "local_port", None)
        target_port = getattr(route, "target_port", None)
        via_session = getattr(route, "via_session", None)
        if self._canonical_session_host(route_host) != self._canonical_session_host(target_host):
            raise ValueError("pivot route target does not match the authorized target")
        if (
            not isinstance(local_port, int) or isinstance(local_port, bool)
            or not 1 <= local_port <= 65535
        ):
            raise ValueError("pivot route has an invalid local forwarding port")
        if (
            not isinstance(target_port, int) or isinstance(target_port, bool)
            or not 1 <= target_port <= 65535
        ):
            raise ValueError("pivot route has an invalid remote target port")
        if expected_target_port is not None and target_port != expected_target_port:
            raise ValueError("pivot route target port does not match requested target port")
        if not isinstance(via_session, str) or not via_session or self._session_lookup is None:
            raise RuntimeError("pivot route requires persisted session authorization context")
        stored_session = self._session_lookup(via_session)
        if not stored_session or stored_session.get("status") != "open":
            raise ValueError("pivot route session is not an open persisted session")
        stored_host = self._authorize_session_host(
            stored_session.get("host"), source="persisted pivot session",
        )
        live_host = self._authorize_session_host(
            getattr(route, "session_host", ""), source="live pivot session",
        )
        stored_identity = self._canonical_session_host(stored_host)
        live_identity = self._canonical_session_host(live_host)
        if stored_identity != live_identity:
            raise ValueError("pivot session identity changed since it was persisted")
        binding = (
            self._canonical_session_host(route_host), target_port, local_port,
            via_session, stored_identity, live_identity,
        )
        return binding, "127.0.0.1:" + str(local_port)

    def has_tool(self, tool_id: str) -> bool:
        """True if tool_id is in the bound catalog. False if no catalog."""
        if self._catalog is None:
            return False
        return self._catalog.get(tool_id) is not None

    def build_argv(
        self,
        tool_id: str,
        target: str,
        extra_args: str = "",
        outfile: Path | None = None,
    ) -> list[str]:
        """Look up the tool and produce argv from its args template.

        If the tool declares outfile_flag and outfile is given, the
        pair <flag> <outfile> is appended after the template args and
        before user extra_args (so user overrides win).
        """
        if self._catalog is None:
            raise RuntimeError("runner has no catalog bound")
        tool = self._catalog.get(tool_id)
        if tool is None:
            raise ValueError(f"unknown tool: {tool_id}")
        # SC-01: reject targets that could be parsed as argv flags or that
        # contain control characters. Even if scope enforcement lets the
        # target through (override path, session paths), the argv builder
        # must not construct an argument that changes the tool's behavior.
        if not target or target.startswith("-") or any(char.isspace() for char in target):
            raise ValueError(f"refusing to build argv for unsafe target: {target!r}")
        template = tool.args or "{target}"

        # The positional target is the single source of truth for scope
        # enforcement. Never let extra_args silently replace it with a second
        # destination (e.g. sqlmap -u https://out-of-scope.example).
        try:
            extra_tokens = shlex.split(extra_args) if extra_args and extra_args.strip() else []
        except ValueError as e:
            raise ValueError(f"bad extra args: {e}") from e
        target_override_flags = {
            "-u", "--url", "-h", "--host", "--target", "--target-url",
            "--targets", "--target-list", "--domain", "--domains",
            "--target-ip", "--target-host", "-il", "--input-list",
            "--input-file", "--targets-file", "-ir",
        }
        user_overrides_target = any(
            token.lower() in target_override_flags
            or token.lower().startswith((
                "--url=", "-u=", "--host=", "--target=", "--target-url=",
                "--targets=", "--target-list=", "--domain=", "--domains=",
                "--target-ip=", "--target-host=", "--input-list=", "--input-file=",
            ))
            or (
                token.lower().startswith(("-u", "-h", "-il", "-ir"))
                and token.lower() not in target_override_flags
            )
            for token in extra_tokens
        )
        if user_overrides_target:
            raise ValueError(
                "extra_args cannot specify alternate targets or target lists; pass the "
                "authorized target as the positional target argument"
            )

        # Some tools accept multiple positional targets, so checking only
        # explicit flags such as -u/--url is insufficient. Reject common
        # target-shaped values anywhere in extra_args before building argv.
        import ipaddress
        import re
        from urllib.parse import urlsplit

        def _looks_like_target_token(token: str) -> bool:
            value = token.strip()
            if not value:
                return False
            if value.startswith("-"):
                return False
            if "://" in value or value.startswith("//"):
                parsed = urlsplit(value)
                return bool(parsed.hostname)
            if "/" in value:
                # Some tools accept host/path or CIDR-like target values.
                # Inspect the authority portion, but do not treat ordinary
                # relative paths such as /admin as an alternate host.
                authority = value.split("/", 1)[0]
                if authority and _looks_like_target_token(authority):
                    return True
            try:
                ipaddress.ip_address(value.strip("[]"))
                return True
            except ValueError:
                pass
            try:
                ipaddress.ip_network(value, strict=False)
                return True
            except ValueError:
                pass
            host = value
            if host.count(":") == 1:
                possible_host, possible_port = host.rsplit(":", 1)
                if possible_port.isdigit():
                    host = possible_host
            if host.lower() == "localhost":
                return True
            if "." not in host:
                return False
            labels = host.rstrip(".").split(".")
            return all(
                label and len(label) <= 63
                and re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?", label)
                for label in labels
            )

        target_scan_tokens = extra_tokens
        if tool_id in {"wapiti", "wapiti_getcookie"}:
            # Typed Wapiti URL options remain behind the task's pinned network
            # namespace. The primary -u target stays fixed in the catalog.
            url_value_flags = {
                "--swagger", "-p", "--proxy", "--form-url", "-s", "--start",
                "-x", "--exclude", "--external-endpoint", "--internal-endpoint",
                "--endpoint", "--dns-endpoint", "--wapp-url",
            }
            filtered = []
            skip_url_value = False
            for token in extra_tokens:
                if skip_url_value:
                    skip_url_value = False
                    continue
                if token in url_value_flags:
                    skip_url_value = True
                    continue
                filtered.append(token)
            target_scan_tokens = filtered
        if tool_id == "hydra":
            # Hydra's required username/port values may resemble hostnames;
            # they are validated by the V2 provider schema before reaching here.
            target_scan_tokens = []
            skip_value = False
            for token in extra_tokens:
                if skip_value:
                    skip_value = False
                    continue
                if token in {"-l", "-s", "-t", "-W"}:
                    skip_value = True
                    continue
                target_scan_tokens.append(token)
        if any(_looks_like_target_token(token) for token in target_scan_tokens):
            raise ValueError(
                "extra_args cannot include a second target or target network; "
                "pass the authorized target as the positional target argument"
            )

        try:
            parts = shlex.split(template.format(target=target))
        except (KeyError, ValueError) as e:
            raise ValueError(f"bad args template for {tool_id}: {e}") from e

        if tool_id == "hydra":
            # Never inherit the legacy catalog password file. V2 credential
            # sources are explicitly staged and bound read-only per task.
            stripped = []
            skip = False
            for token in parts:
                if skip:
                    skip = False
                    continue
                if token == "-P":
                    skip = True
                    continue
                stripped.append(token)
            if skip:
                raise ValueError("Hydra catalog has an incomplete -P option")
            parts = stripped

        flag = getattr(tool, "outfile_flag", "") or ""
        if flag and outfile is not None:
            parts += [flag, str(outfile)]

        if tool_id == "hydra":
            # Hydra requires options first, followed by exactly one target,
            # one service, then any service-specific arguments. Its legacy
            # catalog template places target before these typed V2 inputs.
            if "-s" not in extra_tokens:
                raise ValueError("Hydra V2 requires a single explicit port")
            service_index = extra_tokens.index("-s") + 2
            if service_index >= len(extra_tokens):
                raise ValueError("Hydra V2 requires a service module")
            target_positions = [index for index, token in enumerate(parts) if token == target]
            if len(target_positions) != 1:
                raise ValueError("Hydra catalog template must contain exactly one target")
            fixed_options = parts[:target_positions[0]] + parts[target_positions[0] + 1:]
            service = extra_tokens[service_index]
            service_args = extra_tokens[service_index + 1:]
            argv = [
                tool.binary, *fixed_options, *extra_tokens[:service_index],
                target, service, *service_args,
            ]
            return argv
        argv = [tool.binary, *parts]
        if extra_tokens:
            argv.extend(extra_tokens)
        return argv

    async def run_tool(
        self,
        tool_id: str,
        target: str,
        job_id: str | None = None,
        extra_args: str = "",
        timeout_s: float | None = 300,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        allow_out_of_scope: bool = False,
        phase: str = "",
        lease_token: str | None = None,
        task_context=None,
        extra_readonly_paths: Sequence[str] = (),
        sensitive_output_handler=None,
        outfile_handler=None,
    ) -> str:
        """High-level: run a catalog tool against a target.

        V2 scope authorization is mandatory. A missing/unavailable service
        blocks execution. Out-of-scope targets raise OutOfScopeError unless an
        explicit, auditable override is provided.
        """
        match = self._check_execution_scope(target)
        hard_deny = match.overridable is False
        if not match.allowed and (hard_deny or not allow_out_of_scope):
            from .events import CoverageSkipped
            jid = job_id or uuid.uuid4().hex[:12]
            self._bus.publish(CoverageSkipped(
                job_id=jid, tool_id=tool_id, target=target,
                kind="scope_blocked", detail=match.reason or "out of scope",
                phase=phase,
            ))
            raise OutOfScopeError(
                target, match.reason, match.matched_rule,
                overridable=not hard_deny,
            )
        if not match.allowed and allow_out_of_scope:
            # Explicit overrides must be auditable. If the log cannot be
            # written, refuse the bypass rather than silently lose the trail.
            from .override_log import log_override
            scope_path = getattr(self._scope, "path", None)
            if scope_path is None or not log_override(
                scope_path.parent, tool_id, target
            ):
                raise RuntimeError(
                    "scope override could not be audited; refusing out-of-scope execution"
                )

        outfile: Path | None = None
        outdir: Path | None = None
        tool = self._catalog.get(tool_id) if self._catalog else None
        # Use a private, randomly named directory rather than a predictable
        # /tmp/whaxon-<job-id>.json path that another local user could pre-create
        # as a symlink and race against the external tool's file open.
        if tool is not None and getattr(tool, "outfile_flag", ""):  # type: ignore[arg-type]
            import tempfile
            outdir = Path(tempfile.mkdtemp(prefix="whaxon-"))
            outfile = outdir / "output.json"

        # Pivoting is a second authorization boundary: the original target
        # was scope-checked above, but the forwarding session must also be a
        # persisted, open, in-scope session before its local port is trusted.
        effective_target = target
        pivot_host = ""
        pivot_binding = None
        if (self._route_resolver is not None
                and tool is not None
                and getattr(tool, "pivot_capable", False)):
            from urllib.parse import urlsplit

            parsed_target = urlsplit(target if "://" in target else "//" + target)
            host_only = parsed_target.hostname or ""
            expected_target_port = parsed_target.port
            if expected_target_port is None:
                expected_target_port = {"http": 80, "https": 443}.get(
                    parsed_target.scheme.lower()
                )
            route = self._route_resolver(host_only)
            if route is not None:
                pivot_binding, effective_target = self._authorize_pivot_route(
                    host_only, route, expected_target_port=expected_target_port,
                )
                pivot_host = host_only

        # Re-authorize immediately before process creation. This catches an
        # engagement scope tightened while route discovery or argv preparation
        # was in progress; the initial check above remains the early gate.
        final_match = self._check_execution_scope(target)
        if final_match.allowed is not True:
            hard_deny = final_match.overridable is False
            if hard_deny or not allow_out_of_scope:
                from .events import CoverageSkipped
                jid = job_id or uuid.uuid4().hex[:12]
                self._bus.publish(CoverageSkipped(
                    job_id=jid, tool_id=tool_id, target=target,
                    kind="scope_blocked",
                    detail=final_match.reason or "out of scope",
                    phase=phase,
                ))
                raise OutOfScopeError(
                    target, final_match.reason, final_match.matched_rule,
                    overridable=not hard_deny,
                )
            from .override_log import log_override
            scope_path = getattr(self._scope, "path", None)
            if scope_path is None or not log_override(
                scope_path.parent, tool_id, target
            ):
                raise RuntimeError(
                    "scope override could not be audited; refusing out-of-scope execution"
                )

        argv = self.build_argv(tool_id, effective_target, extra_args=extra_args, outfile=outfile)
        # Validate the exact argv before any sandbox wrapper is added. This
        # covers every catalog subprocess and keeps shell control syntax out of
        # the process boundary even when a caller bypasses a provider helper.
        self._security_governor.validate_argv(argv)
        if pivot_binding is not None:
            # Route and session state can change while scope and argv checks
            # run. Re-read both immediately before process creation; a
            # changed or closed pivot never inherits the earlier approval.
            current_route = self._route_resolver(pivot_host)
            if current_route is None:
                raise ValueError("pivot route changed before process creation")
            current_binding, _ = self._authorize_pivot_route(
                pivot_host, current_route,
                expected_target_port=expected_target_port,
            )
            if current_binding != pivot_binding:
                raise ValueError("pivot route or session changed before process creation")
        pivot_witness = None
        if pivot_binding is not None:
            pivot_witness = json.dumps({
                "kind": "pivot_binding",
                "target_host": pivot_binding[0],
                "target_port": pivot_binding[1],
                "local_port": pivot_binding[2],
                "via_session": pivot_binding[3],
                "stored_session_host": pivot_binding[4],
                "live_session_host": pivot_binding[5],
            }, sort_keys=True, separators=(",", ":"))
        network_lease = None
        try:
            try:
                if task_context is not None and tool_id != "echo":
                    from .network_confinement import NetworkConfinementClient
                    plan_id, task_id, attempt_id = self._scheduler_attempt_ids(
                        task_context,
                        "V2 network execution requires scheduler-owned attempt context",
                    )
                    network_lease = NetworkConfinementClient().prepare(
                        plan_id=plan_id, task_id=task_id, attempt_id=attempt_id,
                    )
                return await self._run_process(
                    tool_id=tool_id,
                    job_id=job_id,
                    argv=argv,
                    target=target,  # original host — attribution stays with the target
                    cwd=cwd,
                    env=env,
                    timeout_s=timeout_s,
                    outfile=outfile,
                    phase=phase,
                    lease_token=lease_token,
                    network_lease=network_lease,
                    extra_readonly_paths=extra_readonly_paths,
                    sensitive_output_handler=sensitive_output_handler,
                    outfile_handler=outfile_handler,
                    effect_witness=pivot_witness,
                )

            except _PinnedScopeDenied as exc:
                from .events import CoverageSkipped
                jid = job_id or uuid.uuid4().hex[:12]
                self._bus.publish(CoverageSkipped(
                    job_id=jid, tool_id=tool_id, target=target,
                    kind="scope_blocked", detail=exc.reason or str(exc),
                    phase=phase,
                ))
                raise OutOfScopeError(
                    target, exc.reason or str(exc), exc.matched_rule,
                    overridable=False,
                ) from exc
        finally:
            try:
                if network_lease is not None:
                    from .network_confinement import NetworkConfinementClient
                    if not NetworkConfinementClient().release(network_lease.lease_id):
                        raise RuntimeError("per-task network confinement lease could not be released")
            finally:
                if outdir is not None:
                    import shutil
                    shutil.rmtree(outdir, ignore_errors=True)

    async def run_nemesis(
        self, *, target: str, job_id: str, packet_spec: dict | None = None,
        protocol: str | None = None, destination_port: int | None = None,
        timeout_s: float = 20.0, phase: str = "workflow",
        lease_token: str | None = None, task_context=None,
    ) -> str:
        """Run one reviewed, typed Nemesis packet under an IPv4 systemd boundary."""
        import base64
        import ipaddress
        import os
        import tempfile
        from pathlib import Path

        from ..adapters.nemesis import build_nemesis_argv, normalize_nemesis_packet_spec
        from .network_confinement import NetworkConfinementClient

        if not isinstance(job_id, str) or not job_id:
            raise ValueError("a durable V2 execution identity is required for Nemesis")
        try:
            canonical_target = str(ipaddress.IPv4Address(target))
        except (ipaddress.AddressValueError, TypeError) as exc:
            raise ValueError("Nemesis accepts only a literal IPv4 target") from exc
        if canonical_target != target:
            raise ValueError("Nemesis target must use canonical IPv4 notation")
        if self._scope is None or getattr(self._scope, "enabled", False) is not True:
            raise RuntimeError("Nemesis requires enabled WHAXON scope enforcement")
        checker = getattr(self._scope, "check_for_pinned_execution", None)
        if not callable(checker):
            raise RuntimeError("Nemesis requires pinned target scope authorization")
        decision = checker(target)
        if not getattr(decision, "allowed", False):
            raise OutOfScopeError(target, getattr(decision, "reason", "scope denied"))

        if packet_spec is None:
            packet_spec = {"protocol": protocol}
            if destination_port is not None:
                packet_spec["destination_port"] = destination_port
        spec = normalize_nemesis_packet_spec(packet_spec, target)
        if task_context is None or getattr(task_context, "target", None) != target:
            raise RuntimeError("Nemesis requires scheduler-owned plan-bound task context")
        context_inputs = getattr(task_context, "inputs", {})
        if isinstance(context_inputs, dict) and set(context_inputs) == {"packet_spec"}:
            context_inputs = context_inputs["packet_spec"]
        if normalize_nemesis_packet_spec(context_inputs, target) != spec:
            raise RuntimeError("Nemesis packet spec differs from approved task inputs")
        plan_id, task_id, attempt_id = self._scheduler_attempt_ids(
            task_context,
            "Nemesis requires a scheduler-owned active attempt identity",
        )
        confinement = NetworkConfinementClient()
        lease = confinement.prepare(plan_id=plan_id, task_id=task_id, attempt_id=attempt_id)
        task_dir = None
        try:
            runtime_dir = os.environ.get(
                "WHAXON_SCANNER_RUNTIME_DIR",
                os.environ.get("WHAXON_CORE_RUNTIME_DIR", ""),
            )
            runtime_path = Path(runtime_dir)
            try:
                st = runtime_path.stat()
            except OSError as exc:
                raise RuntimeError("Nemesis requires a protected shared runtime directory") from exc
            if (not runtime_path.is_dir() or st.st_uid != os.getuid()
                    or st.st_mode & 0o027):
                raise RuntimeError("Nemesis runtime directory has unsafe ownership or mode")
            task_dir = Path(tempfile.mkdtemp(prefix="whaxon-nemesis-", dir=runtime_dir))
            os.chmod(task_dir, 0o700)
            paths: dict[str, str] = {}
            for field, cap in (
                ("payload_b64", 65415),
                ("ip_options_b64", 40),
                ("tcp_options_b64", 40),
                ("icmp_original_ip_options_b64", 40),
            ):
                encoded = spec.get(field)
                if encoded is None:
                    continue
                raw = base64.b64decode(encoded, validate=True)
                if len(raw) > cap:
                    raise ValueError(f"{field} exceeds its {cap}-byte limit")
                file_path = task_dir / field.removesuffix("_b64")
                fd = os.open(file_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400)
                with os.fdopen(fd, "wb") as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.chmod(file_path, 0o400)
                paths[field] = str(file_path)
            self._active_nemesis_jobs.add(job_id)
            invocation_ids = []
            single_spec = dict(spec)
            single_spec["packet_count"] = 1
            single_argv = build_nemesis_argv(target=target, packet_spec=single_spec)
            self._security_governor.validate_argv(single_argv)
            for packet_index in range(spec["packet_count"]):
                if job_id in self._cancelled_jobs:
                    raise asyncio.CancelledError
                if packet_index:
                    remaining = float(spec["interval_s"])
                    while remaining > 0:
                        if job_id in self._cancelled_jobs:
                            raise asyncio.CancelledError
                        step = min(0.1, remaining)
                        await asyncio.sleep(step)
                        remaining -= step
                if job_id in self._cancelled_jobs:
                    raise asyncio.CancelledError
                if not confinement.consume(lease.lease_id, packet_count=1):
                    raise RuntimeError("Nemesis approval revoked or packet budget exhausted")
                invocation_id = (
                    job_id if spec["packet_count"] == 1
                    else f"{job_id}-nemesis-{packet_index + 1:05d}"
                )
                invocation_ids.append(invocation_id)
                await self._run_process(
                    tool_id="nemesis", job_id=invocation_id, argv=single_argv, target=target,
                    timeout_s=min(float(timeout_s), 20.0), phase=phase,
                    lease_token=lease_token, nemesis_packet_spec=single_spec,
                    nemesis_materialized_paths=paths, nemesis_network_lease=lease,
                    nemesis_task_context=task_context,
                )
            return job_id if len(invocation_ids) == 1 else ",".join(invocation_ids)
        finally:
            try:
                confinement.release(lease.lease_id)
            finally:
                if task_dir is not None:
                    import shutil
                    shutil.rmtree(task_dir, ignore_errors=True)
                self._cancelled_jobs.discard(job_id)
                self._active_nemesis_jobs.discard(job_id)


    def _run_msf_session(
        self, session_id: str, command: str, timeout_s: float,
        *, expected_host: str | None = None, client=None,
    ) -> str:
        """Run a command inside a Metasploit session."""
        from .msf import MSFClient, MSFUnavailableError
        client = client or MSFClient()
        if not client.is_up():
            raise MSFUnavailableError("Metasploit RPC is not reachable")
        sessions = client.sessions()
        if str(session_id) not in sessions:
            raise ValueError(
                f"session {session_id} not found (have: {sorted(sessions)})"
            )
        info = sessions[str(session_id)] or {}
        # Re-check the live RPC peer at dispatch; the stored host may be stale.
        live_host = info.get("target_host") or info.get("session_host") or info.get("tunnel_peer") or info.get("peer_host")
        authorized_live_host = self._authorize_session_host(live_host, source="live RPC")
        if expected_host is not None:
            if self._canonical_session_host(expected_host) != self._canonical_session_host(authorized_live_host):
                raise ValueError(
                    "Metasploit session identity changed since it was persisted; refusing dispatch"
                )
        actual_type = info.get("type") or ""
        required = getattr(self, '_required_session_type', "") or ""
        if required and actual_type and actual_type != required:
            raise ValueError(
                f"session {session_id} is type {actual_type!r}, tool requires {required!r}"
            )
        return client.session_exec(session_id, command, timeout=timeout_s)

    async def execute_session_transport(
        self,
        transport: str,
        session_id: str,
        operation: str,
        timeout_s: float,
        *,
        expected_host: str | None = None,
        client=None,
        tool_id: str | None = None,
        job_id: str | None = None,
        task_context=None,
    ):
        """Execute a typed session operation through the Engine V2 boundary.

        Session providers must use this boundary instead of invoking the
        private legacy transport helpers directly. The operation vocabulary
        is deliberately narrow: MSF receives a fixed session command, SMB
        receives either a fixed interactive command or one of the two typed
        secretsdump modes.
        """
        if transport == "msf":
            # MSF providers call this seam directly, so enforce the fixed
            # operation allowlist here instead of relying on run_in_session.
            self._validate_session_command(operation, transport="msf")
            return await asyncio.to_thread(
                self._run_msf_session,
                session_id,
                operation,
                timeout_s,
                expected_host=expected_host,
                client=client,
            )
        if transport == "smb":
            if operation in {"default_remote", "ntds_ntlm"}:
                return await self._run_secretsdump_session(
                    session_id, operation, timeout_s,
                )
            return await self._run_smb_session(session_id, operation, timeout_s)
        if transport in {"ssh", "wmi"}:
            if not tool_id or not job_id:
                raise ValueError(
                    f"{transport} session execution requires tool_id and job_id"
                )
            return await self.run_in_session(
                tool_id=tool_id,
                session_id=session_id,
                job_id=job_id,
                timeout_s=timeout_s,
                extra_args=operation,
                task_context=task_context,
            )
        raise ValueError(f"unsupported session transport: {transport}")

    async def execute_catalog_tool(self, *, task_context, **kwargs) -> str:
        """Dispatch one catalog tool through the typed Engine V2 boundary.

        Providers must use this seam instead of reaching the historical
        ``run_tool`` entry point directly. The scheduler-owned task is
        mandatory so the runner can enforce the exact attempt context before
        creating the external process.
        """
        from .workflow import WorkflowTask

        if not isinstance(task_context, WorkflowTask):
            raise RuntimeError(
                "catalog tool execution requires a scheduler-owned Engine V2 task"
            )
        kwargs["task_context"] = task_context
        return await self.run_tool(**kwargs)

    async def _run_smb_session(self, session_id: str, command: str,
                              timeout_s: float) -> _SessionProcessResult:
        """Run a command over SMB via impacket-smbclient.

        session_id format: smb:user@host[:port]. Credentials come from
        WHAXON_SMB_PASS (and optionally WHAXON_SMB_DOMAIN). Never embedded
        in the session id — that string lands in logs.
        """
        import asyncio as _asyncio
        import os as _os
        if not str(session_id).startswith("smb:"):
            raise ValueError(
                "smb session id must be smb:user@host[:port], got " + repr(session_id)
            )
        spec = str(session_id)[len("smb:"):]
        user_host = spec
        port = None
        if ":" in spec:
            head, _, tail = spec.rpartition(":")
            if tail.isdigit():
                user_host, port = head, tail
        host = user_host.split("@", 1)[-1]
        user = user_host.split("@", 1)[0] if "@" in user_host else ""
        domain = _os.environ.get("WHAXON_SMB_DOMAIN", "")
        if (
            user_host.count("@") != 1
            or not user
            or any(ch in user for ch in "/:@\r\n\0")
            or any(ch in host for ch in "/@\r\n\0")
            or any(ch in domain for ch in "/:@\r\n\0")
            or (port is not None and not 1 <= int(port) <= 65535)
            or any(ch in str(session_id) for ch in "\r\n\0")
            or any(ch in command for ch in "\r\n\0")
        ):
            return _SessionProcessResult("[error] invalid SMB session identity or command", 2)
        match = self._check_execution_scope(host)
        if match.allowed is not True:
            raise OutOfScopeError(host, match.reason, match.matched_rule)
        password = _os.environ.get("WHAXON_SMB_PASS", "")
        if not password:
            return _SessionProcessResult("[error] WHAXON_SMB_PASS not set", 2)
        if any(ch in password for ch in "\r\n\0"):
            return _SessionProcessResult("[error] SMB password must not contain newlines or NUL", 2)
        argv = ["impacket-smbclient"]
        prefix = (domain + "/") if domain else ""
        # Never put the password in argv: ps/procfs can expose it to other
        # local users. Impacket prompts when no password is supplied; its
        # non-TTY getpass fallback consumes the first stdin line.
        argv.append(prefix + user + "@" + host)
        if port:
            argv += ["-port", port]
        self._security_governor.validate_argv(argv)
        stdin_bytes = (password + "\n" + command + "\nexit\n").encode()
        try:
            proc = await _asyncio.create_subprocess_exec(
                *argv,
                stdin=_asyncio.subprocess.PIPE,
                stdout=_asyncio.subprocess.PIPE,
                stderr=_asyncio.subprocess.PIPE,
                env=self._sanitize_tool_environment(None),
                start_new_session=(_os.name == "posix"),
            )
            stdout, stderr = await _asyncio.wait_for(
                proc.communicate(stdin_bytes), timeout=timeout_s,
            )
        except TimeoutError:
            await self._kill_process_tree(proc)
            await proc.wait()
            return _SessionProcessResult("[error] smb timeout", 124)
        except FileNotFoundError:
            return _SessionProcessResult("[error] impacket-smbclient not found", 127)
        text = stdout.decode(errors="replace")
        err = stderr.decode(errors="replace")
        if err and not text:
            text = err
        if not text and proc.returncode:
            text = "[error] smb exit " + str(proc.returncode)
        return _SessionProcessResult(text, int(proc.returncode or 0))

    async def _run_secretsdump_session(
        self, session_id: str, mode: str, timeout_s: float,
    ) -> _SessionProcessResult:
        """Run a fixed secretsdump operation with the password supplied on stdin."""
        import asyncio as _asyncio
        import os as _os
        import re

        if mode not in {"default_remote", "ntds_ntlm"}:
            return _SessionProcessResult("[error] unsupported secretsdump mode", 2)
        if not str(session_id).startswith("smb:"):
            return _SessionProcessResult("[error] secretsdump requires an SMB identity", 2)
        spec = str(session_id)[len("smb:"):]
        user_host = spec
        port = 445
        if ":" in spec:
            head, _, tail = spec.rpartition(":")
            if tail.isdigit():
                user_host, port = head, int(tail)
        user = user_host.split("@", 1)[0] if "@" in user_host else ""
        host = user_host.split("@", 1)[-1]
        domain = _os.environ.get("WHAXON_SMB_DOMAIN", "")
        password = _os.environ.get("WHAXON_SMB_PASS", "")
        if (
            user_host.count("@") != 1
            or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", user)
            or not host
            or any(ch in host for ch in "/@\r\n\0")
            or (
                domain and (
                    len(domain) > 253
                    or not all(
                        re.fullmatch(
                            r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?",
                            label,
                        )
                        for label in domain.split(".")
                    )
                )
            )
            or port != 445
            or any(ch in password for ch in "\r\n\0")
        ):
            return _SessionProcessResult("[error] invalid secretsdump identity or credentials", 2)
        if not password:
            return _SessionProcessResult("[error] WHAXON_SMB_PASS not set", 2)

        target_for_scope = ("[" + host + "]:" if ":" in host else host + ":") + "445"
        match = self._check_execution_scope(target_for_scope)
        if match.allowed is not True:
            raise OutOfScopeError(target_for_scope, match.reason, match.matched_rule)
        domain_prefix = (domain + "/") if domain else ""
        argv = ["impacket-secretsdump"]
        if mode == "ntds_ntlm":
            argv.append("-just-dc-ntlm")
        argv.extend(["-port", "445", domain_prefix + user + "@" + host])
        self._security_governor.validate_argv(argv)
        argv = self._sandbox_tool_argv(argv, target_for_scope, tool_id="impacket")
        child_env = self._sanitize_tool_environment(None)
        proc = None
        overflow = _asyncio.Event()
        captured_bytes = 0
        output_limit = 1_000_000

        async def read_bounded(stream):
            nonlocal captured_bytes
            output = bytearray()
            while True:
                chunk = await stream.read(65536)
                if not chunk:
                    break
                remaining = max(0, output_limit - captured_bytes)
                if len(chunk) > remaining:
                    overflow.set()
                if remaining:
                    output.extend(chunk[:remaining])
                    captured_bytes += min(len(chunk), remaining)
            return bytes(output)

        async def terminate_on_overflow():
            await overflow.wait()
            if proc is not None and proc.returncode is None:
                await self._kill_process_tree(proc)

        overflow_task = None
        stdout_task = None
        stderr_task = None
        stdout = b""
        stderr = b""
        cancelled = False
        timed_out = False
        output_truncated = False
        generic_error = ""
        try:
            proc = await _asyncio.create_subprocess_exec(
                *argv,
                stdin=_asyncio.subprocess.PIPE,
                stdout=_asyncio.subprocess.PIPE,
                stderr=_asyncio.subprocess.PIPE,
                env=child_env,
                start_new_session=(_os.name == "posix"),
            )
            stdout_task = _asyncio.create_task(read_bounded(proc.stdout))
            stderr_task = _asyncio.create_task(read_bounded(proc.stderr))
            overflow_task = _asyncio.create_task(terminate_on_overflow())
            stdin = proc.stdin
            if stdin is None:
                raise RuntimeError("secretsdump subprocess stdin is unavailable")
            stdin.write((password + "\n").encode())
            await stdin.drain()
            stdin.close()
            await _asyncio.wait_for(proc.wait(), timeout=timeout_s)
            stdout, stderr = await _asyncio.gather(stdout_task, stderr_task)
        except TimeoutError:
            timed_out = True
            if proc is not None and proc.returncode is None:
                await self._kill_process_tree(proc)
                await proc.wait()
            if stdout_task is not None and stderr_task is not None:
                stdout, stderr = await _asyncio.gather(stdout_task, stderr_task)
        except _asyncio.CancelledError:
            cancelled = True
            if proc is not None and proc.returncode is None:
                await self._kill_process_tree(proc)
                await proc.wait()
            if stdout_task is not None and stderr_task is not None:
                stdout, stderr = await _asyncio.gather(stdout_task, stderr_task)
        except FileNotFoundError:
            return _SessionProcessResult("[error] impacket-secretsdump not found", 127)
        except Exception as exc:
            generic_error = f"[error] secretsdump transport failed ({type(exc).__name__})"
            if proc is not None and proc.returncode is None:
                await self._kill_process_tree(proc)
                await proc.wait()
            if stdout_task is not None and stderr_task is not None:
                results = await _asyncio.gather(stdout_task, stderr_task, return_exceptions=True)
                stdout = results[0] if isinstance(results[0], bytes) else b""
                stderr = results[1] if isinstance(results[1], bytes) else b""
        finally:
            if overflow_task is not None:
                overflow_task.cancel()
                await _asyncio.gather(overflow_task, return_exceptions=True)
            if proc is not None and proc.returncode is None:
                await self._kill_process_tree(proc)
                await proc.wait()
            readers = [
                task for task in (stdout_task, stderr_task)
                if task is not None and not task.done()
            ]
            if readers:
                await _asyncio.gather(*readers, return_exceptions=True)

        output_truncated = overflow.is_set()
        text = stdout.decode(errors="replace")
        err = stderr.decode(errors="replace")
        if err:
            text = (text + "\n" + err) if text else err
        if generic_error:
            text = generic_error + ("\n" + text if text else "")
        if output_truncated:
            text = "[error] secretsdump output limit exceeded\n" + text
        if timed_out:
            text = "[error] secretsdump timeout\n" + text
        return_code = (
            int(proc.returncode)
            if proc is not None and proc.returncode is not None
            else 1
        )
        if not text and return_code:
            text = "[error] impacket-secretsdump exited"
        code = (
            130 if cancelled else
            124 if timed_out else
            125 if output_truncated else
            1 if generic_error else
            return_code
        )
        return _SessionProcessResult(text, code, cancelled=cancelled, output_truncated=output_truncated)

    async def _run_wmi_session(self, session_id: str, command: str,
                              timeout_s: float, *, network_lease=None,
                              job_id: str) -> str:
        """Run a command over WMI via impacket-wmiexec.

        session_id format: wmi:user@host[:port]. Credentials come from
        WHAXON_WMI_PASS (falls back to WHAXON_SMB_PASS). Optional
        WHAXON_WMI_DOMAIN (falls back to WHAXON_SMB_DOMAIN).
        """
        import asyncio as _asyncio
        import os as _os
        if not str(session_id).startswith("wmi:"):
            raise ValueError(
                "wmi session id must be wmi:user@host[:port], got " + repr(session_id)
            )
        spec = str(session_id)[len("wmi:"):]
        user_host = spec
        port = None
        if ":" in spec:
            head, _, tail = spec.rpartition(":")
            if tail.isdigit():
                user_host, port = head, tail
        host = user_host.split("@", 1)[-1]
        user = user_host.split("@", 1)[0] if "@" in user_host else ""
        domain = _os.environ.get("WHAXON_WMI_DOMAIN") or _os.environ.get("WHAXON_SMB_DOMAIN", "")
        if (
            user_host.count("@") != 1
            or not user
            or any(ch in user for ch in "/:@\r\n\0")
            or any(ch in host for ch in "/@\r\n\0")
            or any(ch in domain for ch in "/:@\r\n\0")
            or (port is not None and not 1 <= int(port) <= 65535)
            or any(ch in str(session_id) for ch in "\r\n\0")
        ):
            return _SessionProcessResult("[error] invalid WMI session identity", 2)
        target_port = int(port or 445)
        target_for_scope = ("[" + host + "]:" + str(target_port)) if ":" in host else host + ":" + str(target_port)
        self._validate_session_command(command, transport="wmi")
        match = self._check_execution_scope(target_for_scope)
        if match.allowed is not True:
            raise OutOfScopeError(target_for_scope, match.reason, match.matched_rule)
        password = _os.environ.get("WHAXON_WMI_PASS") or _os.environ.get("WHAXON_SMB_PASS", "")
        if not password:
            return _SessionProcessResult("[error] WHAXON_WMI_PASS not set (and WHAXON_SMB_PASS empty)", 2)
        if any(ch in password for ch in "\r\n\0"):
            return _SessionProcessResult("[error] WMI password must not contain newlines or NUL", 2)
        argv = ["impacket-wmiexec"]
        prefix = (domain + "/") if domain else ""
        # Keep credentials out of argv; impacket prompts for a missing password.
        argv.append(prefix + user + "@" + host)
        argv.append(command)
        argv += ["-port", str(target_port)]
        self._security_governor.validate_argv(argv)
        # V2 WMI must run in the scheduler-authorized task slice. The
        # per-task nft/BPF boundary enforces 445, endpoint mapper 135, and the
        # exact approved dynamic RPC range from the immutable plan.
        if network_lease is None:
            raise RuntimeError("WMI execution requires an active per-task network lease")
        # Password remains on stdin, never argv or the audit.
        argv = self._sandbox_tool_argv(
            argv, target_for_scope, tool_id="wmi_exec",
            network_lease=network_lease,
        )
        child_env = self._sanitize_tool_environment(None)
        proc = None
        try:
            proc = await _asyncio.create_subprocess_exec(
                *argv,
                stdin=_asyncio.subprocess.PIPE,
                stdout=_asyncio.subprocess.PIPE,
                stderr=_asyncio.subprocess.PIPE,
                env=child_env,
                start_new_session=(_os.name == "posix"),
            )
            # Register the process group so revocation/cancellation can stop
            # this exact WMI child and its descendants while the lease is live.
            self._procs[job_id] = proc
            self._proc_loops[job_id] = _asyncio.get_running_loop()
            stdout, stderr = await _asyncio.wait_for(
                proc.communicate((password + "\n").encode()), timeout=timeout_s,
            )
        except _asyncio.CancelledError:
            if proc is not None and proc.returncode is None:
                await self._kill_process_tree(proc)
                await proc.wait()
            raise
        except TimeoutError:
            if proc is not None and proc.returncode is None:
                await self._kill_process_tree(proc)
                await proc.wait()
            return _SessionProcessResult("[error] wmi timeout", 124)
        except FileNotFoundError:
            return _SessionProcessResult("[error] impacket-wmiexec not found", 127)
        finally:
            if self._procs.get(job_id) is proc:
                self._procs.pop(job_id, None)
                self._proc_loops.pop(job_id, None)
        text = stdout.decode(errors="replace")
        err = stderr.decode(errors="replace")
        if err and not text:
            text = err
        if not text and proc.returncode:
            text = "[error] wmi exit " + str(proc.returncode)
        return _SessionProcessResult(text, int(proc.returncode or 0))

    async def _run_ssh_session(self, session_id: str, command: str,
                              timeout_s: float) -> str:
        """Run a command over SSH.

        session_id format: ssh:user@host[:port]. The host part is
        scope-checked before running — unlike MSF sessions, there is
        no prior establishment that would have checked it.
        """
        import asyncio as _asyncio
        if not str(session_id).startswith("ssh:"):
            raise ValueError(
                f"ssh session id must be ssh:user@host[:port], got {session_id!r}"
            )
        spec = str(session_id)[len("ssh:"):]
        user_host = spec
        port = None
        if ":" in spec:
            head, _, tail = spec.rpartition(":")
            if tail.isdigit():
                user_host, port = head, tail
        host = user_host.split("@", 1)[-1]
        target_port = int(port or 22)
        target_for_scope = ("[" + host + "]:" + str(target_port)) if ":" in host else host + ":" + str(target_port)
        self._validate_session_command(command, transport="ssh")
        match = self._check_execution_scope(target_for_scope)
        if match.allowed is not True:
            raise OutOfScopeError(target_for_scope, match.reason, match.matched_rule)
        argv = [
            "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
            "-o", "StrictHostKeyChecking=accept-new", "-o", "ForwardAgent=no",
            "-o", "ClearAllForwardings=yes", "-p", str(target_port),
            user_host, command,
        ]
        self._security_governor.validate_argv(argv)
        # SSH session commands use the same pinned systemd egress boundary as
        # catalog scanners; the per-task unit can reach only this approved host.
        argv = self._sandbox_tool_argv(argv, target_for_scope, tool_id="ssh_cmd")
        child_env = self._sanitize_tool_environment(None, extra_permitted={"SSH_AUTH_SOCK"})
        try:
            proc = await _asyncio.create_subprocess_exec(
                *argv,
                stdout=_asyncio.subprocess.PIPE,
                stderr=_asyncio.subprocess.PIPE,
                env=child_env,
                start_new_session=(os.name == "posix"),
            )
            stdout, stderr = await _asyncio.wait_for(
                proc.communicate(), timeout=timeout_s,
            )
        except TimeoutError:
            await self._kill_process_tree(proc)
            return _SessionProcessResult("[error] ssh timeout", 124)
        except FileNotFoundError:
            return _SessionProcessResult("[error] ssh binary not found", 127)
        text = stdout.decode(errors="replace")
        err = stderr.decode(errors="replace")
        if err and not text:
            text = err
        if not text and proc.returncode:
            text = "[error] ssh exit " + str(proc.returncode)
        return _SessionProcessResult(text, int(proc.returncode or 0))


    _FIXED_SESSION_COMMANDS = {
        "msf_sysinfo": "sysinfo",
        "msf_getuid": "getuid",
        "msf_hashdump": "hashdump",
        "ssh_cmd": None,
        "wmi_exec": None,
    }

    def _sanitize_output_line(self, tool_id: str, text: str) -> str:
        """Neutralize prompt-injection-looking output before it reaches consumers."""
        envelope = self._security_governor.sanitize_tool_output(
            tool_id, text, max_chars=16_384,
        )
        # Preserve ordinary scanner output for parsers/UI, but replace lines
        # that contain role/tool/instruction spoofing with the data-only frame.
        return envelope.sanitized_text if envelope.injection_signals else text

    def _validate_session_command(
        self,
        command: str,
        *,
        transport: str,
        approved_command: str | None = None,
        fixed_command: str | None = None,
    ) -> None:
        """Apply the shared session policy immediately before transport dispatch."""
        if fixed_command is not None and command != fixed_command:
            raise ValueError("session command differs from the fixed approved operation")
        if approved_command is not None and command != approved_command:
            raise ValueError("session command differs from the approved workflow input")
        if transport == "msf":
            allowed = ("sysinfo", "getuid", "hashdump")
        else:
            head = command.strip().split(maxsplit=1)[0] if command.strip() else ""
            allowed = (head,) if head else ()
        self._security_governor.validate_session(
            command, transport=transport, allowed_prefixes=allowed,
        )

    async def run_in_session(
        self,
        tool_id: str,
        session_id: str,
        job_id: str | None = None,
        timeout_s: float = 15.0,
        extra_args: str = "",
        task_context=None,
    ) -> str:
        """Run a session-scoped tool inside a Metasploit session.

        Does not spawn a subprocess. Writes the tool command to the
        session and collects the response via MSFClient.session_exec.
        Emits the same Job* events so the store cannot tell the
        difference at that layer.
        """
        if self._catalog is None:
            raise RuntimeError("runner has no catalog bound")
        tool = self._catalog.get(tool_id)
        if tool is None:
            raise ValueError(f"unknown tool: {tool_id}")
        transport = getattr(tool, "transport", "cli")
        if transport not in ("msf_session", "ssh", "smb", "wmi"):
            raise ValueError(
                f"tool {tool_id} is not session-scoped (transport={transport})"
            )
        raw_command = getattr(tool, "command", "")
        is_template = "{command}" in raw_command
        command = raw_command.replace("{command}", extra_args) if is_template else raw_command
        if not command and not is_template:
            raise ValueError(f"session tool {tool_id} has no command")

        # Public session dispatch is an Engine V2 execution seam.  The typed
        # session providers own admission, scope, approval, leases, and
        # evidence; a bare legacy call must not be able to reach a remote
        # transport.  Scheduler-owned identifiers are injected only after the
        # exact approved task is claimed.
        from .workflow import WorkflowTask

        if not isinstance(task_context, WorkflowTask):
            raise RuntimeError(
                "session transport execution requires a scheduler-owned Engine V2 task"
            )
        expected_capability = {
            "msf_session": None,
            "ssh": "session.ssh.",
            "smb": None,
            "wmi": "session.wmi.",
        }[transport]
        capability_id = task_context.capability_id
        if transport == "msf_session" and not capability_id.startswith("session.msf."):
            raise RuntimeError("Metasploit session execution requires a typed Engine V2 session capability")
        if transport == "smb" and not capability_id.startswith("session.smb."):
            raise RuntimeError("SMB session execution requires a typed Engine V2 session capability")
        if expected_capability is not None and not capability_id.startswith(expected_capability):
            raise RuntimeError(
                f"{transport.upper()} session execution requires {expected_capability}command capability"
            )
        self._scheduler_attempt_ids(
            task_context,
            "session transport execution requires an active workflow attempt",
        )
        approved_command = None
        if isinstance(getattr(task_context, "inputs", None), dict):
            candidate = task_context.inputs.get("command")
            if isinstance(candidate, str):
                approved_command = candidate
        fixed_command = {
            "msf_sysinfo": "sysinfo",
            "msf_getuid": "getuid",
            "msf_hashdump": "hashdump",
            "session.ssh.identity": "id",
            "session.ssh.system_info": "uname -a",
            "session.ssh.hostname": "hostname",
            "session.wmi.identity": "whoami",
            "session.wmi.system_info": "systeminfo",
            "session.wmi.hostname": "hostname",
        }.get(capability_id)
        self._validate_session_command(
            command,
            transport={"msf_session": "msf"}.get(transport, transport),
            approved_command=approved_command,
            fixed_command=fixed_command,
        )

        if job_id is None:
            job_id = uuid.uuid4().hex[:12]
        target_label = f"session:{session_id}"

        execution_code = 0
        output: str
        result: str | _SessionProcessResult
        if transport == "msf_session":
            if self._session_lookup is None:
                raise RuntimeError("Metasploit session dispatch requires persisted session authorization context")
            stored = self._session_lookup(str(session_id))
            if not stored or stored.get("status") != "open":
                raise ValueError(f"session {session_id} is not an open persisted session")
            stored_host = self._authorize_session_host(stored.get("host"), source="stored")
            self._required_session_type = getattr(tool, 'required_session_type', "") or ""
            output = self._run_msf_session(
                session_id, command, timeout_s, expected_host=stored_host,
            )
        elif transport == "smb":
            result = await self._run_smb_session(session_id, command, timeout_s)
            output = str(result)
            execution_code = int(getattr(result, "exit_code", 0))
        elif transport in ("wmi", "ssh"):
            # These process-backed transports return the actual local client
            # exit status. WMI additionally requires its exact scheduler task
            # context so the privileged service can derive and install the
            # plan-bound DCOM RPC port policy before process creation.
            if transport == "wmi":
                if task_context is None:
                    raise RuntimeError("V2 WMI execution requires scheduler-owned task context")
                plan_id, task_id, attempt_id = self._scheduler_attempt_ids(
                    task_context,
                    "V2 WMI execution requires exact plan/attempt identity",
                )
                from .network_confinement import NetworkConfinementClient
                network_client = NetworkConfinementClient()
                network_lease = network_client.prepare(
                    plan_id=plan_id, task_id=task_id, attempt_id=attempt_id,
                )
                try:
                    result = await self._run_wmi_session(
                        session_id, command, timeout_s, network_lease=network_lease,
                        job_id=job_id,
                    )
                finally:
                    if not network_client.release(network_lease.lease_id):
                        raise RuntimeError("WMI network confinement lease could not be released")
            else:
                result = await self._run_ssh_session(session_id, command, timeout_s)
            output = str(result)
            execution_code = int(getattr(result, "exit_code", 0))
        else:
            raise ValueError(f"unsupported session transport: {transport}")

        self._bus.publish(JobStarted(
            job_id=job_id, tool_id=tool_id, target=target_label,
        ))
        # Cap session output to avoid multi-megabyte findings.
        _MAX_LINES = 5000
        _MAX_BYTES = 1_000_000
        _raw = (output or "").splitlines()
        _capped: list[str] = []
        _bytes = 0
        for _ln in _raw:
            if len(_capped) >= _MAX_LINES or _bytes >= _MAX_BYTES:
                _capped.append("[runner] output truncated at " + str(len(_capped)) + " lines (" + str(_bytes) + " bytes)")
                break
            _capped.append(self._sanitize_output_line(tool_id, _ln))
            _bytes += len(_ln) + 1

        self._lines_by_job.setdefault(job_id, [])
        for line in _capped:
            self._lines_by_job[job_id].append(("stdout", line))
            self._bus.publish(JobOutput(
                job_id=job_id, stream="stdout", line=line,
            ))

        if execution_code == 0:
            self._bus.publish(JobFinished(
                job_id=job_id, exit_code=0, duration_s=0.0,
            ))
        else:
            self._bus.publish(JobFailed(
                job_id=job_id,
                error=f"session client exited with status {execution_code}",
            ))

        try:
            from whaxon.adapters.registry import get_adapter
            adapter = get_adapter(tool_id)
        except Exception:
            adapter = None
        if adapter is not None:
            ctx = {
                "job_id": job_id,
                "target": target_label,
                "session_id": str(session_id),
                "command": command,
            }
            try:
                findings = adapter.parse(
                    self._lines_by_job[job_id], ctx,
                )
            except Exception:
                findings = []
            if findings:
                resolved = self._resolve_findings(findings)
                self._bus.publish(JobFindings(
                    job_id=job_id, findings=tuple(resolved),
                ))
        return job_id

    @staticmethod
    def _sanitize_tool_environment(env: dict[str, str] | None, *, extra_permitted: set[str] | frozenset[str] = frozenset()) -> dict[str, str]:
        """Allow basic runtime settings while stripping proxy/token credentials."""
        permitted = {
            "PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR",
            "TEMP", "TMP", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT",
            "TERM", "COLORTERM", "NO_COLOR", "SSL_CERT_FILE", "SSL_CERT_DIR",
        } | set(extra_permitted)
        source = os.environ if env is None else env
        clean = {
            key: value for key, value in source.items()
            if key in permitted and isinstance(value, str) and "\0" not in value
        }
        clean.setdefault("PATH", os.defpath)
        return clean

    @staticmethod
    def _target_hostname(target: str) -> str:
        """Return a normalized DNS hostname for a target, or empty for IP literals."""
        import ipaddress
        from urllib.parse import urlsplit

        candidate = target if "://" in target else "//" + target
        try:
            host = urlsplit(candidate).hostname or ""
            ipaddress.ip_address(host.split("%", 1)[0])
            return ""
        except ValueError:
            return host.rstrip(".").encode("idna").decode("ascii").lower()

    @staticmethod
    def _cleanup_sandbox_hosts(argv: Sequence[str]) -> None:
        """Remove the private per-task hosts file after sandbox exit."""
        for argument in argv:
            prefix = "--property=BindReadOnlyPaths="
            source = (
                argument[len(prefix):].split(":", 1)[0]
                if argument.startswith(prefix)
                else argument
            )
            if Path(source).name.startswith("whaxon-hosts-"):
                try:
                    Path(source).unlink()
                except FileNotFoundError:
                    pass

    def _sandbox_nemesis_argv(
        self, argv: Sequence[str], target: str, *,
        packet_spec: dict, materialized_paths: dict[str, str], network_lease,
    ) -> list[str]:
        """Confine typed IPv4 packet generation to one approved target."""
        import ipaddress
        import pwd
        import shutil
        import uuid

        from ..adapters.nemesis import materialize_placeholders, validate_nemesis_argv

        if not network_lease or not getattr(network_lease, "namespace_path", ""):
            raise RuntimeError("Nemesis requires a provisioned per-task network namespace")
        validate_nemesis_argv(tuple(argv), target, packet_spec)
        materialized_argv = materialize_placeholders(list(argv), materialized_paths)
        validate_nemesis_argv(
            tuple(materialized_argv), target, packet_spec,
            materialized_paths=materialized_paths,
        )
        if packet_spec["layer"] == "l2":
            interface_name = getattr(network_lease, "interface_name", "")
            if not isinstance(interface_name, str) or not interface_name:
                raise RuntimeError("Nemesis L2 lease has no task-owned interface")
            try:
                device_index = materialized_argv.index("-d")
                materialized_argv[device_index + 1] = interface_name
            except (ValueError, IndexError) as exc:
                raise RuntimeError("Nemesis L2 argv has no valid interface selector") from exc
        if self._scope is None or getattr(self._scope, "enabled", False) is not True:
            raise RuntimeError("Nemesis requires enabled WHAX scope enforcement")
        resolver = getattr(self._scope, "resolve_for_execution", None)
        if not callable(resolver):
            raise RuntimeError("Nemesis requires pinned target scope resolution")
        resolution = resolver(target, port=packet_spec.get("destination_port") or 1)
        if not getattr(resolution, "allowed", False):
            match = getattr(resolution, "match", None)
            raise RuntimeError(getattr(match, "reason", "") or "Nemesis target denied by pinned scope")
        target_ip = ipaddress.IPv4Address(target)
        addresses = getattr(resolution, "addresses", ())
        pinned = {
            ipaddress.ip_address(str(address.sockaddr[0]).split("%", 1)[0])
            for address in addresses if getattr(address, "sockaddr", None)
        }
        if pinned != {target_ip}:
            raise RuntimeError("Nemesis scope did not resolve to exactly the authorized IPv4 target")
        systemd_run = shutil.which("systemd-run")
        if not systemd_run:
            raise RuntimeError("systemd-run is required for Nemesis capability and egress confinement")
        layer = packet_spec["layer"]
        command = [
            systemd_run, "--system", "--wait", "--collect", "--pipe", "--quiet",
            "--unit=whaxon-nemesis-" + uuid.uuid4().hex + ".service",
            f"--slice={network_lease.unit_name}",
            f"--property=NetworkNamespacePath={network_lease.namespace_path}",
            f"--property=RestrictAddressFamilies={'AF_PACKET' if layer == 'l2' else 'AF_INET'}",
            "--property=CapabilityBoundingSet=CAP_NET_RAW",
            "--property=AmbientCapabilities=CAP_NET_RAW",
            "--property=NoNewPrivileges=yes", "--property=PrivateTmp=yes",
            "--property=ProtectSystem=strict", "--property=ProtectHome=yes",
            "--property=RestrictSUIDSGID=yes",
        ]
        if layer == "l3":
            command.extend([
                "--property=IPAddressDeny=any",
                f"--property=IPAddressAllow={target_ip.compressed}/32",
            ])
        for file_path in materialized_paths.values():
            command.append(f"--property=BindReadOnlyPaths={file_path}")
        try:
            operator = pwd.getpwuid(os.getuid()).pw_name
            if os.getuid() == 0:
                operator = pwd.getpwnam("nobody").pw_name
        except KeyError as exc:
            raise RuntimeError("Nemesis sandbox requires a dedicated unprivileged account") from exc
        command.append(f"--property=User={operator}")
        command.extend(["--", *materialized_argv])
        return command

    def _sandbox_tool_argv(
        self, argv: Sequence[str], target: str, *, tool_id: str = "",
        network_lease=None, extra_readonly_paths: Sequence[str] = (),
    ) -> list[str]:
        """Launch a scanner with pinned hosts and a deny-by-default IP allowlist.

        DNS is deliberately unavailable inside the task scope. The only hostname
        mapping is the one approved by the V2 resolver before dispatch, preventing
        tools from issuing arbitrary DNS queries or escaping through rebinding.
        systemd IPAddressAllow is IP-based and cannot constrain ports; all ports
        on the task's explicitly authorized pinned IPs remain reachable.
        """
        import ipaddress
        import shutil
        import tempfile

        if self._scope is None or not isinstance(target, str) or not target.strip():
            raise RuntimeError("scanner egress policy requires an authorized target")
        resolver = getattr(self._scope, "resolve_for_execution", None)
        if not callable(resolver):
            raise RuntimeError("scope service cannot provide pinned network destinations")
        from urllib.parse import urlsplit

        from .port_filter import PortIsolationViolation, validate_execution_port_tuple

        try:
            target_port = validate_execution_port_tuple(target, argv)
        except PortIsolationViolation as exc:
            raise RuntimeError(f"port-level isolation violation: {exc}") from exc

        candidate = target if "://" in target else "//" + target
        try:
            parsed_target = urlsplit(candidate)
            target_host = parsed_target.hostname
        except ValueError as exc:
            raise RuntimeError("scanner target URL has an invalid port") from exc
        if not target_host:
            raise RuntimeError("scanner target has no authorized host")
        resolution = resolver(target_host, port=target_port)
        if not getattr(resolution, "allowed", False):
            match = getattr(resolution, "match", None)
            raise _PinnedScopeDenied(
                "scope denied scanner egress before process creation",
                reason=getattr(match, "reason", "") or "scope denied scanner egress before process creation",
                matched_rule=getattr(match, "matched_rule", "") or "",
            )
        if getattr(resolution, "port", None):
            try:
                validate_execution_port_tuple(target, argv, allowed_ports=[resolution.port])
            except PortIsolationViolation as exc:
                raise RuntimeError(f"port-level isolation violation: {exc}") from exc
        addresses = getattr(resolution, "addresses", ())
        if not addresses:
            raise RuntimeError("scope returned no pinned scanner destinations")

        systemd_run = shutil.which("systemd-run")
        if not systemd_run:
            raise FileNotFoundError("systemd-run is required for per-task scanner egress confinement")

        pinned_ips = set()
        for address in addresses:
            sockaddr = getattr(address, "sockaddr", None)
            if not isinstance(sockaddr, tuple) or not sockaddr:
                raise RuntimeError("scope returned malformed pinned socket address")
            ip_text = str(sockaddr[0]).split("%", 1)[0]
            pinned_ips.add(ipaddress.ip_address(ip_text))

        hostname = self._target_hostname(target)
        if hostname:
            hosts_lines = [
                f"{ip.compressed} {hostname}" for ip in sorted(
                    pinned_ips, key=lambda item: (item.version, int(item)),
                )
            ]
        else:
            hosts_lines = []
        runtime_dir = os.environ.get(
            "WHAXON_SCANNER_RUNTIME_DIR",
            os.environ.get("WHAXON_CORE_RUNTIME_DIR", ""),
        )
        runtime_path = Path(runtime_dir)
        try:
            runtime_stat = runtime_path.stat()
        except OSError as exc:
            raise RuntimeError("scanner scope requires a shared protected runtime directory") from exc
        if (
            not runtime_path.is_dir()
            or runtime_stat.st_uid != os.getuid()
            or runtime_stat.st_mode & 0o027
        ):
            raise RuntimeError("scanner scope runtime directory has unsafe ownership or mode")
        fd, hosts_path = tempfile.mkstemp(
            prefix="whaxon-hosts-", text=True, dir=runtime_dir,
        )
        try:
            with os.fdopen(fd, "w", encoding="ascii") as hosts_file:
                hosts_file.write("\n".join(hosts_lines) + ("\n" if hosts_lines else ""))
                hosts_file.flush()
                os.fsync(hosts_file.fileno())
            os.chmod(hosts_path, 0o400)
        except Exception:
            try:
                os.unlink(hosts_path)
            except OSError:
                pass
            raise

        command = [
            systemd_run, "--system", "--wait", "--collect", "--pipe",
            "--quiet", "--unit=whaxon-scan-" + uuid.uuid4().hex + ".service",
            *([f"--slice={network_lease.unit_name}"] if network_lease is not None else []),
            "--property=IPAddressDeny=any",
            "--property=RestrictAddressFamilies=AF_INET AF_INET6",
            "--property=InaccessiblePaths=-/run/whaxon-egress -/run/whaxon-core -/run/whaxon-scanner",
            f"--property=BindReadOnlyPaths={hosts_path}:/etc/hosts",
            "--property=BindReadOnlyPaths=/dev/null:/etc/resolv.conf",
            "--property=NoNewPrivileges=yes",
            "--property=CapabilityBoundingSet=",
        ]
        if os.getuid() != 0:
            import pwd
            try:
                user_spec = pwd.getpwuid(os.getuid()).pw_name
            except KeyError:
                user_spec = str(os.getuid())
            command.append(f"--property=User={user_spec}")
        command.extend(
            f"--property=IPAddressAllow={ip.compressed}/{32 if ip.version == 4 else 128}"
            for ip in sorted(pinned_ips, key=lambda item: (item.version, int(item)))
        )
        allowed_stage_root = Path(os.environ.get("WHAXON_PROVIDER_STAGING_ROOT", "/dev/shm/whaxon-provider")).resolve()
        for value in extra_readonly_paths:
            candidate_path = Path(value)
            if candidate_path.is_symlink() or not candidate_path.is_file():
                raise RuntimeError("provider readonly input must be a regular non-symlink file")
            resolved = candidate_path.resolve(strict=True)
            if resolved.parent.parent != allowed_stage_root or not resolved.parent.name.startswith("whaxon-"):
                raise RuntimeError("provider readonly input is outside its private staging directory")
            stat_result = resolved.stat()
            if stat_result.st_uid != os.getuid() or (stat_result.st_mode & 0o777) != 0o400:
                raise RuntimeError("provider readonly input must be service-owned mode 0400")
            command.append(f"--property=BindReadOnlyPaths={resolved}")
        command.extend(["--", *argv])
        return command

    async def _run_process(
        self,
        tool_id: str,
        job_id: str | None = None,
        argv: Sequence[str] = (),
        target: str = "",
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        timeout_s: float | None = None,
        outfile: Path | None = None,
        phase: str = "",
        lease_token: str | None = None,
        nemesis_packet_spec: dict | None = None,
        nemesis_materialized_paths: dict[str, str] | None = None,
        nemesis_network_lease=None,
        nemesis_task_context=None,
        network_lease=None,
        extra_readonly_paths: Sequence[str] = (),
        sensitive_output_handler=None,
        outfile_handler=None,
        effect_witness: str | None = None,
    ) -> str:
        if job_id is None:
            job_id = uuid.uuid4().hex[:12]
        self._bus.publish(JobStarted(job_id=job_id, tool_id=tool_id, target=target, lease_token=lease_token))
        if effect_witness:
            self._bus.publish(JobOutput(
                job_id=job_id,
                stream="metadata",
                line="[runner] " + effect_witness,
                lease_token=lease_token,
            ))
        start = time.monotonic()

        sandbox_argv: Sequence[str] = ()
        try:
            if tool_id == "nemesis":
                if nemesis_packet_spec is None or nemesis_materialized_paths is None:
                    raise RuntimeError("Nemesis requires its approved packet specification and private files")
                argv = self._sandbox_nemesis_argv(
                    argv, target, packet_spec=nemesis_packet_spec,
                    materialized_paths=nemesis_materialized_paths,
                    network_lease=nemesis_network_lease,
                )
            else:
                argv = self._sandbox_tool_argv(
                    argv, target, tool_id=tool_id, network_lease=network_lease,
                    extra_readonly_paths=extra_readonly_paths,
                )
            sandbox_argv = argv
            env = self._sanitize_tool_environment(env)
            proc = await asyncio.create_subprocess_exec(
                *argv,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(cwd) if cwd else None,
                env=env,
                # Isolate each tool so timeout/cancel can stop child processes too.
                start_new_session=(os.name == "posix"),
            )
        except FileNotFoundError as e:
            self._cleanup_sandbox_hosts(sandbox_argv)
            from .events import CoverageSkipped
            self._bus.publish(CoverageSkipped(
                job_id=job_id, tool_id=tool_id, target=target,
                kind="binary_missing", detail=str(e),
                phase=phase,
            ))
            self._bus.publish(JobFailed(job_id=job_id, error=f"tool not found: {e}", lease_token=lease_token))
            raise
        except BaseException:
            self._cleanup_sandbox_hosts(sandbox_argv)
            raise

        self._procs[job_id] = proc
        self._proc_loops[job_id] = asyncio.get_running_loop()

        self._lines_by_job.setdefault(job_id, [])

        max_output_lines = 5000
        max_output_bytes = 1_000_000
        max_line_bytes = 16_384
        captured = {"lines": 0, "bytes": 0, "truncated": False}
        sensitive_raw = {"stdout": bytearray(), "stderr": bytearray()}
        sensitive_truncated = False

        def emit_line(raw: bytes, name: str) -> None:
            if captured["truncated"]:
                return
            if (
                captured["lines"] >= max_output_lines
                or captured["bytes"] + len(raw) > max_output_bytes
            ):
                captured["truncated"] = True
                marker = (
                    f"[runner] output truncated at {captured['lines']} lines "
                    f"and {captured['bytes']} bytes"
                )
                self._lines_by_job[job_id].append((name, marker))
                self._bus.publish(JobOutput(job_id=job_id, stream=name, line=marker, lease_token=lease_token))
                return
            captured["lines"] += 1
            captured["bytes"] += len(raw)
            if len(raw) > max_line_bytes:
                raw = raw[:max_line_bytes] + b" ...[line truncated]"
            text = raw.decode(errors="replace").rstrip("\r")
            if tool_id == "hydra":
                # Hydra prints recovered passwords on success lines. Redact
                # before JobOutput or the durable line store sees the output.
                from ..adapters.hydra import redact_success_line
                text = redact_success_line(text)
            text = self._sanitize_output_line(tool_id, text)
            self._lines_by_job[job_id].append((name, text))
            self._bus.publish(JobOutput(job_id=job_id, stream=name, line=text, lease_token=lease_token))

        async def pump(stream: asyncio.StreamReader | None, name: str) -> None:
            nonlocal sensitive_truncated
            if stream is None:
                return
            buffer = bytearray()
            discarding_long_line = False
            while True:
                chunk = await stream.read(65536)
                if not chunk:
                    break
                if sensitive_output_handler is not None:
                    used = len(sensitive_raw["stdout"]) + len(sensitive_raw["stderr"])
                    remaining = max_output_bytes - used
                    if len(chunk) > remaining:
                        sensitive_truncated = True
                    if remaining > 0:
                        sensitive_raw[name].extend(chunk[:remaining])
                    continue
                if discarding_long_line:
                    newline = chunk.find(b"\n")
                    if newline < 0:
                        continue
                    chunk = chunk[newline + 1:]
                    discarding_long_line = False
                if not chunk:
                    continue
                buffer.extend(chunk)
                while True:
                    newline = buffer.find(b"\n")
                    if newline < 0:
                        break
                    raw = bytes(buffer[:newline])
                    del buffer[:newline + 1]
                    emit_line(raw, name)
                if len(buffer) > max_line_bytes:
                    emit_line(bytes(buffer[:max_line_bytes]) + b" ...[line truncated]", name)
                    buffer.clear()
                    discarding_long_line = True
            if buffer and not discarding_long_line:
                emit_line(bytes(buffer), name)

        try:
            await asyncio.wait_for(
                asyncio.gather(
                    pump(proc.stdout, "stdout"),
                    pump(proc.stderr, "stderr"),
                    proc.wait(),
                ),
                timeout=timeout_s,
            )
        except TimeoutError:
            await self._kill_process_tree(proc)
            await proc.wait()
            if sensitive_output_handler is not None:
                summary = sensitive_output_handler({"stdout": bytes(sensitive_raw["stdout"]), "stderr": bytes(sensitive_raw["stderr"]), "exit_code": 124, "cancelled": False, "output_truncated": sensitive_truncated})
                if asyncio.iscoroutine(summary): summary = await summary
                safe_line = str(summary)[:max_line_bytes]
                self._lines_by_job[job_id] = [("stdout", safe_line)]
                self._bus.publish(JobOutput(job_id=job_id, stream="stdout", line=safe_line, lease_token=lease_token))
            self._cleanup_sandbox_hosts(sandbox_argv)
            from .events import CoverageSkipped
            self._bus.publish(CoverageSkipped(
                job_id=job_id, tool_id=tool_id, target=target,
                kind="timeout", detail="exceeded timeout_s",
                phase=phase,
            ))
            self._bus.publish(JobFailed(job_id=job_id, error="timeout", lease_token=lease_token))
            self._procs.pop(job_id, None)
            self._proc_loops.pop(job_id, None)
            self._lines_by_job.pop(job_id, None)
            if tool_id == "nemesis":
                raise TimeoutError("Nemesis packet invocation timed out") from None
            return job_id
        except asyncio.CancelledError:
            # Scheduler/worker shutdown must not orphan a scanner process.
            # Killing the process cannot undo requests already sent, so the
            # workflow layer still records the dispatched attempt as uncertain.
            await self._kill_process_tree(proc)
            await proc.wait()
            if sensitive_output_handler is not None:
                summary = sensitive_output_handler({"stdout": bytes(sensitive_raw["stdout"]), "stderr": bytes(sensitive_raw["stderr"]), "exit_code": 130, "cancelled": True, "output_truncated": sensitive_truncated})
                if asyncio.iscoroutine(summary): summary = await summary
                safe_line = str(summary)[:max_line_bytes]
                self._lines_by_job[job_id] = [("stdout", safe_line)]
                self._bus.publish(JobOutput(job_id=job_id, stream="stdout", line=safe_line, lease_token=lease_token))
            self._cleanup_sandbox_hosts(sandbox_argv)
            from .events import CoverageSkipped
            self._bus.publish(CoverageSkipped(
                job_id=job_id, tool_id=tool_id, target=target,
                kind="cancelled", detail="runner task was cancelled",
                phase=phase,
            ))
            self._bus.publish(JobFailed(
                job_id=job_id, error="cancelled", lease_token=lease_token,
            ))
            self._procs.pop(job_id, None)
            self._proc_loops.pop(job_id, None)
            self._lines_by_job.pop(job_id, None)
            await asyncio.sleep(0)
            raise
        except BaseException:
            await self._kill_process_tree(proc)
            self._cleanup_sandbox_hosts(sandbox_argv)
            self._procs.pop(job_id, None)
            self._proc_loops.pop(job_id, None)
            self._lines_by_job.pop(job_id, None)
            raise

        self._cleanup_sandbox_hosts(sandbox_argv)
        self._procs.pop(job_id, None)
        self._proc_loops.pop(job_id, None)
        if sensitive_output_handler is not None:
            summary = sensitive_output_handler({
                "stdout": bytes(sensitive_raw["stdout"]),
                "stderr": bytes(sensitive_raw["stderr"]),
                "exit_code": proc.returncode,
                "cancelled": False,
                "output_truncated": sensitive_truncated,
            })
            if asyncio.iscoroutine(summary):
                summary = await summary
            safe_line = str(summary if isinstance(summary, (str, int, float)) else repr(summary))[:max_line_bytes]
            self._lines_by_job[job_id] = [("stdout", safe_line)]
            self._bus.publish(JobOutput(job_id=job_id, stream="stdout", line=safe_line, lease_token=lease_token))
        self._bus.publish(JobFinished(
            job_id=job_id,
            exit_code=proc.returncode or 0,
            duration_s=time.monotonic() - start,
            lease_token=lease_token,
        ))
        if outfile is not None and not outfile.exists():
            import sys as _sys
            print(
                f"[runner] {tool_id}: expected outfile not produced: {outfile}",
                file=_sys.stderr,
            )

        self._publish_findings(
            tool_id, job_id, self._lines_by_job.pop(job_id, []),
            argv=argv, target=target, outfile=outfile, lease_token=lease_token,
            nemesis_packet_spec=nemesis_packet_spec,
            nemesis_network_lease=nemesis_network_lease,
            exit_code=proc.returncode,
            outfile_handler=outfile_handler,
        )
        if tool_id == "nemesis" and proc.returncode:
            raise RuntimeError(f"Nemesis generator invocation failed with exit code {proc.returncode}")
        return job_id

    def _publish_findings(
        self,
        tool_id: str,
        job_id: str,
        lines: list[tuple[str, str]],
        *,
        argv: Sequence[str] = (),
        target: str = "",
        outfile: Path | None = None,
        lease_token: str | None = None,
        nemesis_packet_spec: dict | None = None,
        nemesis_network_lease=None,
        exit_code: int | None = None,
        outfile_handler=None,
    ) -> None:
        findings = []
        # Try adapter first (richer output)
        try:
            from ..adapters import get_adapter
            adapter = get_adapter(tool_id)
            if adapter is not None:
                findings = adapter.parse(lines, ctx={
                    "tool_id": tool_id,
                    "extra_args": " ".join(argv[1:]) if len(argv) > 1 else "",
                    "argv": list(argv),
                    "target": target,
                    "outfile": str(outfile) if outfile else "",
                    "nemesis_packet_spec": nemesis_packet_spec,
                    "nemesis_invocation_count": 1 if tool_id == "nemesis" else None,
                    "network_confinement_lease": (
                        getattr(nemesis_network_lease, "lease_id", None)
                    ),
                    "network_policy_digest": (
                        getattr(nemesis_network_lease, "policy_digest", None)
                    ),
                    "exit_code": exit_code,
                    "outfile_handler": outfile_handler if tool_id == "wapiti_getcookie" else None,
                })
        except Exception as e:
            import sys
            print(f"[runner] adapter error for {tool_id}: {e!r}", file=sys.stderr)
            findings = []
        # Fall back to the legacy parser registry
        if not findings:
            from .findings import parse_findings
            findings = parse_findings(tool_id, lines)
        if findings:
            resolved = self._resolve_findings(findings)
            self._bus.publish(JobFindings(
                job_id=job_id,
                findings=tuple(resolved),
                lease_token=lease_token,
            ))

    @staticmethod
    async def _kill_process_tree(proc: asyncio.subprocess.Process) -> None:
        """Stop the tool and any descendants started in its isolated process group."""
        pid = getattr(proc, "pid", None)
        if os.name == "posix" and type(pid) is int and pid > 1:
            # The process-group leader may already have exited while a child
            # still holds stdout/stderr open. Kill the group even in that case.
            # Never call killpg(0) (own process group) or killpg(1) (kill(-1),
            # which kills every process owned by the current user).
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except OSError:
                if proc.returncode is None:
                    proc.kill()
        elif proc.returncode is None:
            proc.kill()
        try:
            await proc.wait()
        except ProcessLookupError:
            pass

    async def cancel(self, job_id: str) -> None:
        if job_id in self._active_nemesis_jobs:
            self._cancelled_jobs.add(job_id)
        matching = [
            (key, proc) for key, proc in list(self._procs.items())
            if key == job_id or key.startswith(job_id + "-nemesis-")
        ]
        for _, proc in matching:
            await self._kill_process_tree(proc)

    @staticmethod
    async def _terminate_process_group_and_reap(
        proc: asyncio.subprocess.Process, *, grace_s: float = 0.5, kill_wait_s: float = 3.0,
    ) -> None:
        """TERM, then KILL, then await the isolated process group leader."""
        pid = getattr(proc, "pid", None)
        if os.name != "posix" or type(pid) is not int or pid <= 1:
            raise RuntimeError("isolated process-group termination is unavailable on this platform")

        def group_exists() -> bool:
            try:
                os.killpg(pid, 0)
                return True
            except ProcessLookupError:
                return False

        if group_exists():
            os.killpg(pid, signal.SIGTERM)
            deadline = asyncio.get_running_loop().time() + grace_s
            while group_exists() and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(0.05)
        if group_exists():
            os.killpg(pid, signal.SIGKILL)
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        await asyncio.wait_for(proc.wait(), timeout=kill_wait_s)
        deadline = asyncio.get_running_loop().time() + 1.0
        while group_exists() and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.05)
        if group_exists():
            raise RuntimeError(f"process group {pid} still exists after SIGKILL and leader reap")

    def terminate_job_process_tree(self, job_id: str, *, timeout_s: float = 5.0) -> dict:
        """Terminate and reap one exact job's process group, reporting any uncertainty."""
        proc = self._procs.get(job_id)
        loop = self._proc_loops.get(job_id)
        if proc is None:
            return {"job_id": job_id, "stopped": False, "error": "active process handle is unavailable"}
        if loop is None or loop.is_closed() or not loop.is_running():
            reason = "process event loop is not running; reaping cannot be confirmed"
            try:
                if os.name == "posix" and type(proc.pid) is int and proc.pid > 1:
                    os.killpg(proc.pid, signal.SIGKILL)
                elif proc.returncode is None:
                    proc.kill()
            except ProcessLookupError:
                reason = "process group was already absent; reaping cannot be confirmed"
            except OSError as exc:
                reason += f"; emergency kill failed: {type(exc).__name__}: {exc}"
            return {"job_id": job_id, "stopped": False, "pid": proc.pid, "error": reason}
        try:
            future = asyncio.run_coroutine_threadsafe(
                self._terminate_process_group_and_reap(proc), loop,
            )
            future.result(timeout=timeout_s)
            return {"job_id": job_id, "stopped": True, "pid": proc.pid, "reaped": True}
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}"
            try:
                if os.name == "posix" and type(proc.pid) is int and proc.pid > 1:
                    os.killpg(proc.pid, signal.SIGKILL)
                elif proc.returncode is None:
                    proc.kill()
            except ProcessLookupError:
                pass
            except OSError as kill_exc:
                reason += f"; emergency kill failed: {type(kill_exc).__name__}: {kill_exc}"
            return {"job_id": job_id, "stopped": False, "pid": proc.pid, "error": reason}

    def terminate_plan_processes(self, job_ids: Sequence[str]) -> dict:
        """Terminate exact attempt process groups; never imply success on uncertainty."""
        attempts = [self.terminate_job_process_tree(job_id) for job_id in job_ids]
        return {
            "stopped": all(item["stopped"] for item in attempts),
            "attempts": attempts,
        }


Runner = ToolRunner

