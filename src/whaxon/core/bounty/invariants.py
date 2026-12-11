"""Declarative business-logic invariant engine (§26.2.2).

Evaluates dotted-path assertions (e.g. ``response.body.balance >= 0``) across
sequential HTTP steps using a safe AST-validated expression evaluator (no
``eval()``). Live execution is strictly gated by both the program policy
and Core's ScopeManager, and injects ``policy.identity.user_agent_suffix``.
"""
from __future__ import annotations

import ast
import http.client
import json
import operator
import re
import ssl
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

from whaxon.core.findings import Finding
from whaxon.core.program_policy import PolicyError, ProgramPolicy, resolve_for_host

_TEMPLATE_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.]+)\s*\}\}")
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})

_BIN_OPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}

_ARITH_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
}


class InvariantError(ValueError):
    """Raised when an invariant spec or assertion expression is invalid."""


class PolicyRateLimiter:
    """Simple per-run token/interval rate limiter honoring policy rate_limit."""

    def __init__(self, requests_per_second: float | int | None, burst: int | None = None) -> None:
        rps = float(requests_per_second or 0)
        self.interval = (1.0 / rps) if rps > 0 else 0.0
        self.burst = max(1, int(burst or 1))
        self._tokens = float(self.burst)
        self._last = time.monotonic()

    def wait(self) -> None:
        if self.interval <= 0:
            return
        now = time.monotonic()
        elapsed = now - self._last
        self._last = now
        self._tokens = min(float(self.burst), self._tokens + elapsed / self.interval)
        if self._tokens < 1.0:
            sleep_for = (1.0 - self._tokens) * self.interval
            time.sleep(sleep_for)
            self._tokens = 0.0
            self._last = time.monotonic()
        else:
            self._tokens -= 1.0


def _resolve_dotted(path: str, ctx: dict[str, Any]) -> Any:
    current: Any = ctx
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return None
    return current


def _extract_attr_chain(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _extract_attr_chain(node.value)
        return f"{prefix}.{node.attr}" if prefix else None
    return None


def _eval_ast(node: ast.AST, ctx: dict[str, Any]) -> Any:
    if isinstance(node, ast.Expression):
        return _eval_ast(node.body, ctx)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float, str, bool)) or node.value is None:
            return node.value
        raise InvariantError(f"unsupported constant: {node.value!r}")
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_eval_ast(elt, ctx) for elt in node.elts]
    if isinstance(node, (ast.Name, ast.Attribute)):
        chain = _extract_attr_chain(node)
        if chain is None:
            base = _eval_ast(node.value, ctx) if isinstance(node, ast.Attribute) else None
            if isinstance(base, dict) and isinstance(node, ast.Attribute):
                return base.get(node.attr)
            return None
        return _resolve_dotted(chain, ctx)
    if isinstance(node, ast.Subscript):
        container = _eval_ast(node.value, ctx)
        index = _eval_ast(node.slice, ctx)
        if isinstance(container, list) and isinstance(index, int) and not isinstance(index, bool):
            return container[index] if -len(container) <= index < len(container) else None
        if isinstance(container, dict):
            return container.get(index)
        return None
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Name) and node.func.id == "len" and len(node.args) == 1 and not node.keywords:
            target = _eval_ast(node.args[0], ctx)
            if isinstance(target, (list, dict, str, tuple, set)):
                return len(target)
            return 0 if target is None else None
        raise InvariantError("only len() calls are permitted in invariant assertions")
    if isinstance(node, ast.BinOp):
        arith_fn = _ARITH_OPS.get(type(node.op))
        if arith_fn is None:
            raise InvariantError(f"unsupported arithmetic operator: {type(node.op).__name__}")
        left = _eval_ast(node.left, ctx)
        right = _eval_ast(node.right, ctx)
        if isinstance(left, (int, float)) and not isinstance(left, bool) and isinstance(right, (int, float)) and not isinstance(right, bool):
            return arith_fn(left, right)
        raise InvariantError("arithmetic operators require numeric operands")
    if isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.Not):
            return not bool(_eval_ast(node.operand, ctx))
        if isinstance(node.op, ast.USub):
            val = _eval_ast(node.operand, ctx)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                return -val
            raise InvariantError("unary '-' requires a numeric operand")
        raise InvariantError(f"unsupported unary operator: {type(node.op).__name__}")
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            return all(bool(_eval_ast(v, ctx)) for v in node.values)
        if isinstance(node.op, ast.Or):
            return any(bool(_eval_ast(v, ctx)) for v in node.values)
        raise InvariantError(f"unsupported boolean operator: {type(node.op).__name__}")
    if isinstance(node, ast.Compare):
        left = _eval_ast(node.left, ctx)
        for op, comp in zip(node.ops, node.comparators, strict=True):
            right = _eval_ast(comp, ctx)
            if isinstance(op, (ast.In, ast.NotIn)):
                if right is None:
                    ok = isinstance(op, ast.NotIn)
                else:
                    try:
                        contained = left in right
                    except TypeError:
                        return False
                    ok = contained if isinstance(op, ast.In) else not contained
            else:
                fn = _BIN_OPS.get(type(op))
                if fn is None:
                    raise InvariantError(f"unsupported comparison: {type(op).__name__}")
                if left is None or right is None:
                    if type(op) is ast.Eq:
                        ok = left is right
                    elif type(op) is ast.NotEq:
                        ok = left is not right
                    else:
                        return False
                else:
                    try:
                        ok = bool(fn(left, right))
                    except TypeError:
                        return False
            if not ok:
                return False
            left = right
        return True
    raise InvariantError(f"unsupported expression node: {type(node).__name__}")


def evaluate_assertion(expression: str, context: dict[str, Any]) -> bool:
    """Safely evaluate a dotted-path comparison/boolean assertion without eval()."""
    if not isinstance(expression, str) or not expression.strip():
        raise InvariantError("assertion expression must be non-empty")
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError as exc:
        raise InvariantError(f"invalid assertion syntax: {exc}") from exc
    return bool(_eval_ast(tree, context))


def _render_template(text: str, vars_ctx: dict[str, Any]) -> str:
    def _sub(match: re.Match[str]) -> str:
        val = _resolve_dotted(match.group(1), vars_ctx)
        return "" if val is None else str(val)

    return _TEMPLATE_RE.sub(_sub, text)


def _json_path(obj: Any, expr: str) -> Any:
    cleaned = expr.lstrip("$").lstrip(".")
    if not cleaned:
        return obj
    return _resolve_dotted(cleaned, obj) if isinstance(obj, dict) else None


def _default_http_sender(
    *,
    target: str,
    method: str,
    path: str,
    headers: dict[str, str],
    body: str,
) -> dict[str, Any]:
    parsed = urlsplit(target)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    conn: http.client.HTTPConnection
    if parsed.scheme == "https":
        conn = http.client.HTTPSConnection(
            host, port, timeout=10, context=ssl.create_default_context(),
        )
    else:
        conn = http.client.HTTPConnection(host, port, timeout=10)
    try:
        conn.request(method, path, body=body.encode("utf-8") if body else None, headers=headers)
        resp = conn.getresponse()
        raw = resp.read(262_144).decode("utf-8", errors="replace")
        try:
            parsed_body: Any = json.loads(raw)
        except Exception:
            parsed_body = raw
        return {
            "status": resp.status,
            "headers": {k.lower(): v for k, v in resp.getheaders()},
            "body": parsed_body,
        }
    finally:
        conn.close()


def run_invariants(
    spec: dict[str, Any],
    *,
    policy: ProgramPolicy,
    scope_check=None,
    sender=None,
    recorded_responses: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Execute or replay an invariant sequence under strict policy + scope gates."""
    target = str(spec.get("target") or "").strip()
    if not target:
        raise InvariantError("invariant spec requires a target URL")
    parsed = urlsplit(target)
    host = (parsed.hostname or "").lower()
    if not host or not policy.matches(host):
        raise PolicyError(
            f"target '{target}' is outside program policy '{policy.slug}'"
        )
    if scope_check is not None:
        verdict = scope_check(target)
        allowed = bool(getattr(verdict, "allowed", False)) if not isinstance(verdict, tuple) else bool(verdict[0])
        if not allowed:
            raise PolicyError(f"target '{target}' is outside Core scope")

    principal_id = str(spec.get("session_principal") or "principal_a")
    variables: dict[str, Any] = dict(spec.get("variables") or {})
    variables["session_principal"] = {"identity": principal_id}

    identity_cfg = policy.data.get("identity") or {}
    ua_suffix = str(identity_cfg.get("user_agent_suffix") or "")
    user_agent = ("WHAXON-Invariant/1.0 " + ua_suffix).strip()
    policy_headers = {
        str(k): str(v)
        for k, v in (identity_cfg.get("headers") or {}).items()
        if str(k).strip()
    }
    rate_cfg = policy.data.get("rate_limit") or {}
    limiter = PolicyRateLimiter(
        rate_cfg.get("requests_per_second"),
        rate_cfg.get("burst"),
    )

    sequence = list(spec.get("sequence") or [])
    invariants = list(spec.get("invariants") or [])
    if not sequence:
        raise InvariantError("invariant spec requires a non-empty sequence")

    dispatch = sender or _default_http_sender
    step_results: dict[str, dict[str, Any]] = {}
    violations: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []

    for step in sequence:
        step_id = str(step.get("id") or "")
        req = dict(step.get("request") or {})
        method = str(req.get("method") or "GET").upper()
        path = _render_template(str(req.get("path") or "/"), variables)
        body = _render_template(str(req.get("body") or ""), variables)
        headers = {str(k): _render_template(str(v), variables) for k, v in (req.get("headers") or {}).items()}
        for hk, hv in policy_headers.items():
            headers.setdefault(hk, hv)
        headers.setdefault("User-Agent", user_agent)

        if recorded_responses is not None and step_id in recorded_responses:
            resp = dict(recorded_responses[step_id])
        else:
            limiter.wait()
            resp = dispatch(
                target=target, method=method, path=path, headers=headers, body=body,
            )

        status_code = resp.get("status")
        resp_headers_lc = {str(k).lower(): str(v) for k, v in (resp.get("headers") or {}).items()}
        if status_code in _REDIRECT_STATUSES and "location" in resp_headers_lc:
            redir_url = urljoin(target, resp_headers_lc["location"])
            redir_host = (urlsplit(redir_url).hostname or "").lower()
            if not redir_host or not policy.matches(redir_host):
                raise PolicyError(
                    f"redirect target '{redir_url}' is outside program policy '{policy.slug}'"
                )
            if scope_check is not None:
                verdict = scope_check(redir_url)
                allowed = bool(getattr(verdict, "allowed", False)) if not isinstance(verdict, tuple) else bool(verdict[0])
                if not allowed:
                    raise PolicyError(f"redirect target '{redir_url}' is outside Core scope")

        step_results[step_id] = resp
        for var_name, extractor in (step.get("capture") or {}).items():
            ext_str = str(extractor)
            if ext_str.startswith("$."):
                variables[var_name] = _json_path(resp.get("body"), ext_str)
            else:
                resp_headers = {str(k).lower(): v for k, v in (resp.get("headers") or {}).items()}
                variables[var_name] = resp_headers.get(ext_str.lower())

        for inv in invariants:
            if str(inv.get("check_after") or "") != step_id:
                continue
            inv_id = str(inv.get("id") or "")
            assertion = str(inv.get("assertion") or "")
            severity = str(inv.get("violation_severity") or "high").lower()
            ctx = {**variables, "response": resp}
            passed = evaluate_assertion(assertion, ctx)
            record = {
                "id": inv_id,
                "check_after": step_id,
                "assertion": assertion,
                "passed": passed,
                "violation_severity": severity,
            }
            checks.append(record)
            if not passed:
                violations.append(record)

    findings = [
        Finding(
            kind="invariant_violation",
            severity=v["violation_severity"],
            source="bounty-invariants",
            data={
                "invariant_id": v["id"],
                "check_after": v["check_after"],
                "assertion": v["assertion"],
                "target": target,
                "program_slug": policy.slug,
            },
            raw_line=f"invariant_violation: {v['id']} after {v['check_after']} ({v['assertion']})",
            impact=f"Business-logic invariant '{v['id']}' failed after step '{v['check_after']}'.",
        )
        for v in violations
    ]

    return {
        "program_slug": policy.slug,
        "target": target,
        "steps_executed": len(step_results),
        "checks_evaluated": len(checks),
        "violations_count": len(violations),
        "checks": checks,
        "violations": violations,
        "findings": [f.to_dict() for f in findings],
    }


def resolve_policy_for_spec(
    data_dir: str | Path, spec: dict[str, Any],
) -> ProgramPolicy:
    """Resolve and require a single matching program policy for an invariant spec."""
    target = str(spec.get("target") or "").strip()
    host = (urlsplit(target).hostname or "").lower()
    policy = resolve_for_host(data_dir, host)
    if policy is None:
        raise PolicyError(f"no program policy matches target '{target}'")
    return policy
