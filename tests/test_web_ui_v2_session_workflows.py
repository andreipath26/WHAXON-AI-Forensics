"""Browser coverage for fixed Metasploit operations in the canonical V2 Run UI."""
from __future__ import annotations

import json


def test_v2_run_selects_live_compatible_session_and_saves_unapproved_plan(page, live_server):
    calls = {"scope": [], "missions": [], "proposals": [], "runs": []}
    missions = []
    saved = {}

    def capabilities(route):
        schema = {
            "type": "object",
            "properties": {
                "session_id": {"type": "string", "pattern": "^[0-9]{1,10}$"},
            },
            "required": ["session_id"],
            "additionalProperties": False,
        }
        route.fulfill(status=200, content_type="application/json", body=json.dumps([{
            "capability_id": "session.msf.hashdump",
            "provider_id": "whaxon.session.msf",
            "provider_version": "v2-msf-session.1",
            "impact": "critical",
            "permissions": ["session.credential_access"],
            "side_effects": ["remote_credential_access", "target_service_logs"],
            "input_schema": schema,
        }]))

    def providers(route):
        route.fulfill(status=200, content_type="application/json", body=json.dumps([{
            "capability_id": "session.msf.hashdump",
            "provider_id": "whaxon.session.msf",
            "provider_version": "v2-msf-session.1",
            "manifest_fingerprint": "msf-hashdump-test-fingerprint",
            "selected_for_execution": True,
            "executable": True,
            "readiness": "registered",
        }]))

    def session_list(route):
        route.fulfill(status=200, content_type="application/json", body=json.dumps({
            "stored": [],
            "live": {
                "7": {"target_host": "10.10.10.20", "type": "meterpreter", "info": "Windows x64"},
                "8": {"target_host": "10.10.10.21", "type": "shell", "info": "Windows command shell"},
            },
            "live_count": 2,
        }))

    def scope(route):
        payload = route.request.post_data_json
        calls["scope"].append(payload)
        route.fulfill(status=200, content_type="application/json", body='{"allowed":true}')

    def mission_api(route):
        path = route.request.url.split("?", 1)[0].rstrip("/")
        if path.endswith("/plans"):
            route.fulfill(status=200, content_type="application/json", body=json.dumps([
                {"id": plan["id"], "digest": "plan-digest", "status": "proposed"}
                for plan in saved.values()
            ]))
        elif route.request.method == "GET":
            route.fulfill(status=200, content_type="application/json", body=json.dumps(missions))
        else:
            payload = route.request.post_data_json
            calls["missions"].append(payload)
            missions.append({"id": payload["id"], "objective": payload["objective"], "status": "active"})
            route.fulfill(status=201, content_type="application/json", body='{"created":true}')

    def proposals(route):
        payload = route.request.post_data_json
        calls["proposals"].append(payload)
        plan = {
            "id": payload["id"],
            "mission_id": payload["mission_id"],
            "tasks": [{
                "id": "task-1",
                "capability_id": payload["capability_id"],
                "target": payload["target"],
                "impact": "critical",
                "inputs": payload["inputs"],
            }],
        }
        saved[payload["id"]] = plan
        route.fulfill(status=201, content_type="application/json", body='{"status":"proposed","created":true}')

    def workflow_api(route):
        url = route.request.url.split("?", 1)[0].rstrip("/")
        if route.request.method == "POST" and url.endswith("/run"):
            calls["runs"].append(url)
            route.fulfill(status=202, content_type="application/json", body='{"run_request_id":"unexpected"}')
        elif url.endswith("/approvals") or url.endswith("/attempts"):
            route.fulfill(status=200, content_type="application/json", body="[]")
        else:
            plan_id = url.rsplit("/", 1)[-1]
            plan = saved[plan_id]
            tasks = [dict(task, task_key=task["id"], status="proposed") for task in plan["tasks"]]
            route.fulfill(status=200, content_type="application/json", body=json.dumps({"plan": plan, "tasks": tasks}))

    page.route("**/api/v2/capabilities", capabilities)
    page.route("**/api/v2/providers", providers)
    page.route("**/api/msf/sessions", session_list)
    page.route("**/api/v2/scope/check", scope)
    page.route("**/api/v2/missions**", mission_api)
    page.route("**/api/v2/workflow-proposals", proposals)
    page.route("**/api/v2/workflows**", workflow_api)

    page.goto(f"{live_server}/ui-v2/run")
    page.locator("#v2-capability-select").select_option("session.msf.hashdump")
    session_select = page.locator("#v2-input-session_id")
    page.wait_for_function(
        "() => [...document.querySelector('#v2-input-session_id').options].some(o => o.value === '7')",
        timeout=8000,
    )
    assert session_select.locator("option[value='8']").count() == 0
    session_select.select_option("7")
    assert page.locator("#run-target-input").input_value() == "10.10.10.20"

    page.locator("#v2-mission-objective").fill("Collect approved local hash evidence")
    page.get_by_role("button", name="Create Mission & Plan").click()
    page.get_by_text("review and explicitly approve the task before submitting it").wait_for()

    assert calls["scope"] == [{
        "target": "10.10.10.20",
        "capability_id": "session.msf.hashdump",
    }]
    assert calls["missions"]
    assert len(calls["proposals"]) == 1
    assert calls["proposals"][0]["kind"] == "capability"
    assert calls["proposals"][0]["capability_id"] == "session.msf.hashdump"
    assert calls["proposals"][0]["target"] == "10.10.10.20"
    assert calls["proposals"][0]["inputs"] == {"session_id": "7"}
    assert calls["proposals"][0]["save"] is True
    assert calls["runs"] == []


def test_v2_run_disables_session_plan_when_live_session_inventory_is_unavailable(page, live_server):
    def capabilities(route):
        route.fulfill(status=200, content_type="application/json", body=json.dumps([{
            "capability_id": "session.msf.getuid",
            "provider_id": "whaxon.session.msf",
            "provider_version": "v2-msf-session.1",
            "impact": "high",
            "permissions": ["session.inspect"],
            "side_effects": ["remote_session_query", "target_service_logs"],
            "input_schema": {
                "type": "object",
                "properties": {"session_id": {"type": "string", "pattern": "^[0-9]{1,10}$"}},
                "required": ["session_id"],
                "additionalProperties": False,
            },
        }]))

    def providers(route):
        route.fulfill(status=200, content_type="application/json", body=json.dumps([{
            "capability_id": "session.msf.getuid",
            "provider_id": "whaxon.session.msf",
            "provider_version": "v2-msf-session.1",
            "manifest_fingerprint": "msf-getuid-test-fingerprint",
            "selected_for_execution": True,
            "executable": True,
        }]))

    page.route("**/api/v2/capabilities", capabilities)
    page.route("**/api/v2/providers", providers)
    page.route("**/api/msf/sessions", lambda route: route.fulfill(status=503, body="unavailable"))

    page.goto(f"{live_server}/ui-v2/run")
    page.locator("#v2-capability-select").select_option("session.msf.getuid")
    session_select = page.locator("#v2-input-session_id")
    page.get_by_text("Live Metasploit sessions could not be loaded. Session-based plan creation is unavailable.").wait_for()

    assert session_select.is_disabled()
    assert session_select.locator("option").count() == 1
