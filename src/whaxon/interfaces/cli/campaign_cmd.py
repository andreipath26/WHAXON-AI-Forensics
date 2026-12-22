"""CLI adapter for bounded supervised bounty campaigns."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from whaxon.core.bounty.campaign import (
    CampaignError,
    approve_campaign,
    audit_campaign,
    complete_campaign,
    create_campaign,
    get_campaign,
    pause_campaign,
    propose_request,
    release_request,
    start_campaign,
    stop_campaign,
)


def _value(args: list[str], key: str, default=None):
    if key not in args:
        return default
    index = args.index(key)
    return args[index + 1] if index + 1 < len(args) else default


def main(data_dir: Path, args: list[str]) -> int:
    if not args:
        print("usage: whaxon bounty campaign <create|status|approve|start|pause|resume|stop|complete|audit|propose|release>", file=sys.stderr)
        return 2
    op = args[0]
    try:
        campaign_id = _value(args, "--campaign-id") or (args[1] if len(args) > 1 and not args[1].startswith("--") else None)
        actor = _value(args, "--actor", "operator")
        reason = _value(args, "--reason", "")
        if op == "create":
            permissions = [item.strip() for item in str(_value(args, "--permissions", "")).split(",") if item.strip()]
            result = create_campaign(
                data_dir,
                program_slug=_value(args, "--slug", ""),
                target=_value(args, "--target", ""),
                permissions=permissions,
                expires_at=_value(args, "--expires-at", ""),
                max_requests=int(_value(args, "--max-requests", 1)),
                max_concurrency=int(_value(args, "--max-concurrency", 1)),
                max_requests_per_second=float(_value(args, "--max-rps", 1.0)),
                max_cost_microusd=int(_value(args, "--max-cost-microusd", 0)),
                campaign_id=campaign_id,
                actor=actor,
            )
        elif not campaign_id:
            print("campaign id is required", file=sys.stderr)
            return 2
        elif op == "status": result = get_campaign(data_dir, campaign_id)
        elif op == "approve": result = approve_campaign(data_dir, campaign_id, actor=actor, reason=reason)
        elif op in {"start", "resume"}: result = start_campaign(data_dir, campaign_id, actor=actor)
        elif op == "pause": result = pause_campaign(data_dir, campaign_id, actor=actor, reason=reason)
        elif op == "stop": result = stop_campaign(data_dir, campaign_id, actor=actor, reason=reason or "emergency stop")
        elif op == "complete": result = complete_campaign(data_dir, campaign_id, actor=actor, reason=reason)
        elif op == "audit": result = audit_campaign(data_dir, campaign_id)
        elif op == "propose":
            result = propose_request(data_dir, campaign_id, request_id=_value(args, "--request-id", ""), permission=_value(args, "--permission", ""), estimated_cost_microusd=int(_value(args, "--cost-microusd", 0)), human_confirmed="--human-confirmed" in args, actor=actor)
        elif op == "release": result = release_request(data_dir, campaign_id, request_id=_value(args, "--request-id", ""), actor=actor)
        else:
            print(f"unknown campaign operation: {op}", file=sys.stderr)
            return 2
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    except (CampaignError, OSError, ValueError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 3
