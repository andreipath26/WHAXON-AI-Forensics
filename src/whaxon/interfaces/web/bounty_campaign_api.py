"""HTTP adapter for the bounded supervised bounty campaign lifecycle."""
from __future__ import annotations

from flask import jsonify, request

from whaxon.core.bounty.campaign import (
    CampaignError,
    approve_campaign,
    audit_campaign,
    complete_campaign,
    create_campaign,
    get_campaign,
    list_campaigns,
    pause_campaign,
    propose_request,
    release_request,
    start_campaign,
    stop_campaign,
)


def _payload() -> dict:
    value = request.get_json(silent=True)
    if not isinstance(value, dict):
        raise CampaignError("JSON object required")
    return value


def _actor() -> str:
    if request.remote_addr in ("127.0.0.1", "::1"):
        return "local"
    auth = request.authorization
    return auth.username if auth and auth.username else "authenticated-operator"


def register_bounty_campaign_routes(app, core) -> None:
    """Register campaign routes without altering existing bounty routes."""

    @app.get("/api/bounty/campaigns")
    def bounty_campaign_list():
        return jsonify({"items": list_campaigns(core.data_dir)})

    @app.post("/api/bounty/campaigns")
    def bounty_campaign_create():
        try:
            body = _payload()
            return jsonify(create_campaign(
                core.data_dir,
                program_slug=body.get("program_slug", ""),
                target=body.get("target", ""),
                permissions=body.get("permissions", []),
                expires_at=body.get("expires_at", ""),
                max_requests=body.get("max_requests", 1),
                max_concurrency=body.get("max_concurrency", 1),
                max_requests_per_second=body.get("max_requests_per_second", 1.0),
                max_cost_microusd=body.get("max_cost_microusd", 0),
                campaign_id=body.get("campaign_id"),
                actor=_actor(),
            )), 201
        except (CampaignError, TypeError, ValueError) as exc:
            return jsonify({"error": str(exc)}), 400

    @app.get("/api/bounty/campaigns/<campaign_id>")
    def bounty_campaign_get(campaign_id):
        try:
            return jsonify(get_campaign(core.data_dir, campaign_id))
        except CampaignError as exc:
            return jsonify({"error": str(exc)}), 404

    def transition(campaign_id, operation):
        try:
            body = request.get_json(silent=True) or {}
            if not isinstance(body, dict):
                raise CampaignError("JSON object required")
            kwargs = {"actor": _actor(), "reason": str(body.get("reason", ""))[:500]}
            result = operation(core.data_dir, campaign_id, **kwargs)
            return jsonify(result)
        except CampaignError as exc:
            return jsonify({"error": str(exc)}), 409

    @app.post("/api/bounty/campaigns/<campaign_id>/approve")
    def bounty_campaign_approve(campaign_id):
        return transition(campaign_id, approve_campaign)

    @app.post("/api/bounty/campaigns/<campaign_id>/start")
    def bounty_campaign_start(campaign_id):
        try:
            return jsonify(start_campaign(core.data_dir, campaign_id, actor=_actor()))
        except CampaignError as exc:
            return jsonify({"error": str(exc)}), 409

    @app.post("/api/bounty/campaigns/<campaign_id>/pause")
    def bounty_campaign_pause(campaign_id):
        return transition(campaign_id, pause_campaign)

    @app.post("/api/bounty/campaigns/<campaign_id>/resume")
    def bounty_campaign_resume(campaign_id):
        try:
            return jsonify(start_campaign(core.data_dir, campaign_id, actor=_actor()))
        except CampaignError as exc:
            return jsonify({"error": str(exc)}), 409

    @app.post("/api/bounty/campaigns/<campaign_id>/stop")
    def bounty_campaign_stop(campaign_id):
        return transition(campaign_id, stop_campaign)

    @app.post("/api/bounty/campaigns/<campaign_id>/complete")
    def bounty_campaign_complete(campaign_id):
        return transition(campaign_id, complete_campaign)

    @app.get("/api/bounty/campaigns/<campaign_id>/audit")
    def bounty_campaign_audit(campaign_id):
        try:
            return jsonify(audit_campaign(core.data_dir, campaign_id))
        except CampaignError as exc:
            return jsonify({"error": str(exc)}), 404

    @app.post("/api/bounty/campaigns/<campaign_id>/proposals")
    def bounty_campaign_propose(campaign_id):
        try:
            body = _payload()
            return jsonify(propose_request(
                core.data_dir,
                campaign_id,
                request_id=body.get("request_id", ""),
                permission=body.get("permission", ""),
                estimated_cost_microusd=body.get("estimated_cost_microusd", 0),
                human_confirmed=body.get("human_confirmed", False),
                actor=_actor(),
            )), 201
        except CampaignError as exc:
            return jsonify({"error": str(exc)}), 409

    @app.post("/api/bounty/campaigns/<campaign_id>/proposals/<request_id>/release")
    def bounty_campaign_release(campaign_id, request_id):
        try:
            return jsonify(release_request(core.data_dir, campaign_id, request_id=request_id, actor=_actor()))
        except CampaignError as exc:
            return jsonify({"error": str(exc)}), 409
