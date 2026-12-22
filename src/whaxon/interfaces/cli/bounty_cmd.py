"""whaxon bounty — bug-bounty policy, differential analysis, invariants, workflow & reporting (§26).

The program gate lives here: a bounty operation must resolve to exactly one
valid program policy whose scope.in_scope contains the target, or it refuses.
Non-bounty `whaxon run` is unaffected.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from whaxon.core.bounty.diff import (
    create_session_pair_from_har,
    diff_session_pair,
    findings_from_diff_results,
    load_session_pair,
)
from whaxon.core.bounty.invariants import resolve_policy_for_spec, run_invariants
from whaxon.core.bounty.override_log import OverrideLogError, read_overrides, record_override
from whaxon.core.bounty.report import BountyReportError, generate_bounty_report
from whaxon.core.bounty.workflow import (
    build_workflow_graph,
    diff_workflow_graphs,
    load_har_entries,
)
from whaxon.core.bounty_parse import parse_program_text
from whaxon.core.program_policy import (
    PolicyError,
    list_policies,
    load_policy,
    resolve_for_host,
    save_policy,
    set_policy_activation,
)

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_POLICY = 3


def _programs_dir(data_dir: Path) -> Path:
    return data_dir / "programs"


def _cmd_policy_init(
    data_dir: Path, slug: str, from_clipboard: bool, *, platform: str = "yeswehack",
) -> int:
    if not slug:
        print(
            "usage: whaxon bounty policy init <slug> [--from-clipboard] [--platform yeswehack|hackerone|bugcrowd]",
            file=sys.stderr,
        )
        return EXIT_USAGE
    if not from_clipboard:
        print("only --from-clipboard is supported in v1", file=sys.stderr)
        return EXIT_USAGE
    text = sys.stdin.read()
    if not text.strip():
        print("no input on stdin", file=sys.stderr)
        return EXIT_USAGE
    try:
        policy = parse_program_text(text, platform=platform, slug=slug)
        policy["source"] = {
            "kind": "operator_pasted_text",
            "content_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "retrieved_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        save_policy(data_dir, policy)
    except (PolicyError, ValueError) as e:
        print(f"parsed policy is invalid: {e}", file=sys.stderr)
        return EXIT_POLICY
    out = _programs_dir(data_dir) / f"{slug}.json"
    print(f"wrote {out}")
    print("review it: the parser does not fill qualifying/non-qualifying lists,")
    print("out-of-scope text, or required report fields. Edit before use.")
    return EXIT_OK


def _cmd_policy_list(data_dir: Path) -> int:
    items = list_policies(data_dir)
    if not items:
        print("no program policies")
        return EXIT_OK
    for item in items:
        if item.get("valid"):
            print(
                f"{item['slug']}\t{item['platform']}\t"
                f"{item['in_scope_count']} scopes\tactivation={item['activation']}"
            )
        else:
            print(f"{item['slug']}\tINVALID: {item.get('error')}")
    return EXIT_OK


def _cmd_policy_validate(data_dir: Path, slug: str) -> int:
    try:
        p = load_policy(data_dir, slug)
    except PolicyError as e:
        print(f"invalid: {e}", file=sys.stderr)
        return EXIT_POLICY
    print(f"ok: {p.slug} ({p.platform}), {len(p.in_scope)} scopes")
    return EXIT_OK


def _cmd_policy_show(data_dir: Path, slug: str) -> int:
    try:
        p = load_policy(data_dir, slug)
    except PolicyError as e:
        print(f"invalid: {e}", file=sys.stderr)
        return EXIT_POLICY
    print(json.dumps(p.data, indent=2, sort_keys=True))
    return EXIT_OK


def _cmd_policy_activation(data_dir: Path, slug: str, *, active: bool) -> int:
    if not slug:
        print("usage: whaxon bounty policy <activate|deactivate> <slug>", file=sys.stderr)
        return EXIT_USAGE
    try:
        p = set_policy_activation(data_dir, slug, active=active)
    except PolicyError as e:
        print(f"refused: {e}", file=sys.stderr)
        return EXIT_POLICY
    state = (p.data.get("ai_policy") or {}).get("activation")
    print(json.dumps({"slug": p.slug, "activation": state, "execution_enabled": False}))
    return EXIT_OK


def _cmd_run(
    data_dir: Path,
    target: str,
    rest: list[str],
    *,
    propose_v2: bool = False,
    mission_id: str | None = None,
    plan_id: str | None = None,
) -> int:
    if not target:
        print(
            "usage: whaxon bounty run <target> [--propose-v2 [--mission-id ID]] -- <tool> [args]",
            file=sys.stderr,
        )
        return EXIT_USAGE
    try:
        policy = resolve_for_host(data_dir, target)
    except PolicyError as e:
        print(f"refused: {e}", file=sys.stderr)
        return EXIT_POLICY
    if policy is None:
        print(f"refused: no program policy matches {target}", file=sys.stderr)
        return EXIT_POLICY
    if not rest:
        print("usage: whaxon bounty run <target> -- <tool> [args]", file=sys.stderr)
        return EXIT_USAGE
    tool = rest[0]
    tools_cfg = policy.data.get("tools") or {}
    mode = str(tools_cfg.get("mode") or "").lower()
    allow = set(tools_cfg.get("allowlist") or [])
    deny = set(tools_cfg.get("denylist") or [])
    if mode == "allowlist" and tool not in allow:
        print(f"refused: {tool} is not on {policy.slug}'s allowlist", file=sys.stderr)
        return EXIT_POLICY
    if mode == "denylist" and tool in deny:
        print(f"refused: {tool} is on {policy.slug}'s denylist", file=sys.stderr)
        return EXIT_POLICY
    if mode not in {"allowlist", "denylist"}:
        print(f"refused: unsupported tool policy mode '{mode}'", file=sys.stderr)
        return EXIT_POLICY

    if not propose_v2:
        print(f"policy {policy.slug} permits {tool} on {target}")
        print("note: dispatch is not wired in v1; this command validates the gate only")
        return EXIT_OK

    from whaxon.core import Core
    from whaxon.core.workflow import WorkflowPlan
    from whaxon.core.workflow_proposals import propose_tool_workflow_plan

    core = Core(data_dir=data_dir)
    suffix = uuid.uuid4().hex[:10]
    resolved_mission = mission_id or f"bounty-{policy.slug}-{suffix}"
    resolved_plan = plan_id or f"bounty-plan-{suffix}"
    if core.store.get_mission(resolved_mission) is None:
        core.create_mission(
            resolved_mission,
            f"Bug bounty ({policy.slug}) assessment of {target}",
        )
    proposal = propose_tool_workflow_plan(
        core,
        mission_id=resolved_mission,
        plan_id=resolved_plan,
        tool_id=tool,
        target=target,
    )
    created = False
    if proposal.get("status") == "proposed" and isinstance(proposal.get("plan"), dict):
        created = bool(
            core.save_workflow_plan(
                resolved_plan, WorkflowPlan.from_dict(proposal["plan"]),
            )
        )
    print(json.dumps({
        **proposal,
        "program_slug": policy.slug,
        "created": created,
        "approval_granted": False,
        "execution_submitted": False,
    }, indent=2, sort_keys=True))
    return EXIT_OK if proposal.get("status") == "proposed" else EXIT_POLICY


def _cmd_override(data_dir: Path, args: list[str]) -> int:
    slug = ""
    kind = "tool_bypass"
    reason = ""
    tool = ""
    session_id = ""
    show_only = False
    i = 0
    while i < len(args):
        if args[i] == "--slug" and i + 1 < len(args):
            slug = args[i + 1]; i += 2
        elif args[i] == "--kind" and i + 1 < len(args):
            kind = args[i + 1]; i += 2
        elif args[i] == "--reason" and i + 1 < len(args):
            reason = args[i + 1]; i += 2
        elif args[i] == "--tool" and i + 1 < len(args):
            tool = args[i + 1]; i += 2
        elif args[i] == "--session-id" and i + 1 < len(args):
            session_id = args[i + 1]; i += 2
        elif args[i] == "--list":
            show_only = True; i += 1
        else:
            i += 1
    if not slug:
        print(
            "usage: whaxon bounty override --slug SLUG [--list | --reason TEXT --kind KIND [--tool TOOL]]",
            file=sys.stderr,
        )
        return EXIT_USAGE
    try:
        if show_only:
            print(json.dumps(read_overrides(data_dir, slug), indent=2, sort_keys=True))
            return EXIT_OK
        entry = record_override(
            data_dir,
            slug=slug,
            kind=kind,
            reason=reason,
            tool=tool or None,
            session_id=session_id or None,
        )
        print(json.dumps(entry, indent=2, sort_keys=True))
        return EXIT_OK
    except OverrideLogError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE


def _cmd_pair(data_dir: Path, args: list[str]) -> int:
    if len(args) < 2:
        print(
            "usage: whaxon bounty pair <har-a> <har-b> --slug SLUG [--pair-id ID] [--a-principal P] [--b-principal P]",
            file=sys.stderr,
        )
        return EXIT_USAGE
    har_a, har_b = args[0], args[1]
    slug = ""
    pair_id = None
    a_principal = "principal_a"
    b_principal = "principal_b"
    i = 2
    while i < len(args):
        if args[i] == "--slug" and i + 1 < len(args):
            slug = args[i + 1]; i += 2
        elif args[i] == "--pair-id" and i + 1 < len(args):
            pair_id = args[i + 1]; i += 2
        elif args[i] == "--a-principal" and i + 1 < len(args):
            a_principal = args[i + 1]; i += 2
        elif args[i] == "--b-principal" and i + 1 < len(args):
            b_principal = args[i + 1]; i += 2
        else:
            i += 1
    if not slug:
        print("--slug is required", file=sys.stderr)
        return EXIT_USAGE
    try:
        sp = create_session_pair_from_har(
            data_dir,
            program_slug=slug,
            har_a=har_a,
            har_b=har_b,
            a_principal=a_principal,
            b_principal=b_principal,
            pair_id=pair_id,
        )
    except (PolicyError, OSError, ValueError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_POLICY
    print(json.dumps({
        "pair_id": sp.pair_id,
        "program_slug": sp.program_slug,
        "target_host": sp.target_host,
        "paired_requests": len(sp.requests),
    }, indent=2, sort_keys=True))
    return EXIT_OK


def _cmd_diff(data_dir: Path, args: list[str]) -> int:
    if not args:
        print("usage: whaxon bounty diff <pair-id>", file=sys.stderr)
        return EXIT_USAGE
    pair_id = args[0]
    try:
        sp = load_session_pair(data_dir, pair_id)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_POLICY
    results = diff_session_pair(sp)
    findings = [f.to_dict() for f in findings_from_diff_results(results)]
    print(json.dumps({
        "pair_id": sp.pair_id,
        "program_slug": sp.program_slug,
        "results": [r.to_dict() for r in results],
        "findings": findings,
    }, indent=2, sort_keys=True))
    return EXIT_OK


def _cmd_workflow(args: list[str]) -> int:
    if not args:
        print("usage: whaxon bounty workflow <build|diff> ...", file=sys.stderr)
        return EXIT_USAGE
    op = args[0]
    if op == "build" and len(args) >= 2:
        entries = load_har_entries(args[1], session_id="session-a")
        print(json.dumps(build_workflow_graph(entries, session_id="session-a"), indent=2, sort_keys=True))
        return EXIT_OK
    if op == "diff" and len(args) >= 3:
        ga = build_workflow_graph(load_har_entries(args[1], session_id="session-a"), session_id="session-a")
        gb = build_workflow_graph(load_har_entries(args[2], session_id="session-b"), session_id="session-b")
        print(json.dumps(diff_workflow_graphs(ga, gb), indent=2, sort_keys=True))
        return EXIT_OK
    print("usage: whaxon bounty workflow <build <har> | diff <har-a> <har-b>>", file=sys.stderr)
    return EXIT_USAGE


def _cmd_invariants(data_dir: Path, args: list[str]) -> int:
    if len(args) < 2 or args[0] != "run":
        print("usage: whaxon bounty invariants run <spec.json>", file=sys.stderr)
        return EXIT_USAGE
    spec_path = Path(args[1])
    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        policy = resolve_policy_for_spec(data_dir, spec)
        from whaxon.core import Core

        core = Core(data_dir=data_dir)
        res = run_invariants(spec, policy=policy, scope_check=core.scope.check)
        print(json.dumps(res, indent=2, sort_keys=True))
        return EXIT_OK
    except (PolicyError, OSError, ValueError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_POLICY


def _cmd_report(data_dir: Path, args: list[str]) -> int:
    if not args:
        print(
            "usage: whaxon bounty report <finding.json|pair_id> --slug SLUG [--format yeswehack|hackerone|bugcrowd|md|json] [--force-submit]",
            file=sys.stderr,
        )
        return EXIT_USAGE
    target_ref = args[0]
    slug = ""
    fmt = "yeswehack"
    force_submit = False
    session_id = None
    i = 1
    while i < len(args):
        if args[i] == "--slug" and i + 1 < len(args):
            slug = args[i + 1]; i += 2
        elif args[i] == "--format" and i + 1 < len(args):
            fmt = args[i + 1]; i += 2
        elif args[i] == "--force-submit":
            force_submit = True; i += 1
        elif args[i] == "--session-id" and i + 1 < len(args):
            session_id = args[i + 1]; i += 2
        else:
            i += 1
    if not slug:
        print("--slug is required", file=sys.stderr)
        return EXIT_USAGE

    finding_obj: dict[str, Any]
    ref_path = Path(target_ref)
    try:
        if ref_path.exists():
            finding_obj = json.loads(ref_path.read_text(encoding="utf-8"))
            if not isinstance(finding_obj, dict):
                raise ValueError("finding document must be a JSON object")
        else:
            sp = load_session_pair(data_dir, target_ref)
            if sp.program_slug != slug:
                raise ValueError("session pair does not belong to the requested program")
            findings = findings_from_diff_results(diff_session_pair(sp))
            if not findings:
                print(f"no actionable findings in pair {target_ref}", file=sys.stderr)
                return EXIT_POLICY
            finding_obj = findings[0].to_dict()
    except (OSError, ValueError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_POLICY

    try:
        generated = generate_bounty_report(
            data_dir,
            slug=slug,
            finding=finding_obj,
            fmt=fmt,
            session_id=session_id,
            force_submit=force_submit,
        )
    except BountyReportError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_POLICY

    if fmt == "json":
        print(generated["json"])
    else:
        print(generated["markdown"])
    return EXIT_OK


def main(args: list[str]) -> int:
    data_dir = Path(os.environ.get("WHAXON_DATA", "data"))
    if "--data" in args:
        i = args.index("--data")
        data_dir = Path(args[i + 1])
        args = args[:i] + args[i + 2:]
    if not args:
        print(
            "usage: whaxon bounty <policy|run|override|pair|diff|workflow|invariants|report|campaign> ...",
            file=sys.stderr,
        )
        return EXIT_USAGE
    sub = args[0]
    if sub == "policy":
        if len(args) < 2:
            print(
                "usage: whaxon bounty policy <init|list|validate|show|activate|deactivate>",
                file=sys.stderr,
            )
            return EXIT_USAGE
        op = args[1]
        if op == "init":
            plat = "yeswehack"
            if "--platform" in args:
                pi = args.index("--platform")
                if pi + 1 < len(args):
                    plat = args[pi + 1]
            return _cmd_policy_init(
                data_dir,
                args[2] if len(args) > 2 else "",
                "--from-clipboard" in args,
                platform=plat,
            )
        if op == "list":
            return _cmd_policy_list(data_dir)
        if op == "validate":
            return _cmd_policy_validate(data_dir, args[2] if len(args) > 2 else "")
        if op == "show":
            return _cmd_policy_show(data_dir, args[2] if len(args) > 2 else "")
        if op == "activate":
            return _cmd_policy_activation(
                data_dir, args[2] if len(args) > 2 else "", active=True,
            )
        if op == "deactivate":
            return _cmd_policy_activation(
                data_dir, args[2] if len(args) > 2 else "", active=False,
            )
        print(f"unknown policy op: {op}", file=sys.stderr)
        return EXIT_USAGE
    if sub == "run":
        target = args[1] if len(args) > 1 else ""
        propose_v2 = "--propose-v2" in args
        mission_id = None
        plan_id = None
        if "--mission-id" in args:
            mi = args.index("--mission-id")
            if mi + 1 < len(args):
                mission_id = args[mi + 1]
        if "--plan-id" in args:
            pli = args.index("--plan-id")
            if pli + 1 < len(args):
                plan_id = args[pli + 1]
        rest = args[args.index("--") + 1:] if "--" in args else []
        return _cmd_run(
            data_dir,
            target,
            rest,
            propose_v2=propose_v2,
            mission_id=mission_id,
            plan_id=plan_id,
        )
    if sub == "override":
        return _cmd_override(data_dir, args[1:])
    if sub == "pair":
        return _cmd_pair(data_dir, args[1:])
    if sub == "diff":
        return _cmd_diff(data_dir, args[1:])
    if sub == "workflow":
        return _cmd_workflow(args[1:])
    if sub == "invariants":
        return _cmd_invariants(data_dir, args[1:])
    if sub == "report":
        return _cmd_report(data_dir, args[1:])
    if sub == "campaign":
        from whaxon.interfaces.cli.campaign_cmd import main as campaign_main
        return campaign_main(data_dir, args[1:])
    print(f"unknown bounty subcommand: {sub}", file=sys.stderr)
    return EXIT_USAGE
