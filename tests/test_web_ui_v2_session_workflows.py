"""Browser coverage for scoped Metasploit session workflow handoff."""
from __future__ import annotations

import json


def test_live_meterpreter_operations_create_only_unapproved_v2_plans(page, live_server):
    calls = []

    def sessions(route):
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({
                "stored": [],
                "live": {
                    "7": {
                        "target_host": "10.10.10.20",
                        "tunnel_peer": "10.10.10.20:4444",
                        "type": "meterpreter",
                        "info": "Windows x64",
                    },
                },
                "live_count": 1,
            }),
        )

    def proposal(route):
        payload = route.request.post_data_json
        calls.append(payload)
        route.fulfill(
            status=201,
            content_type="application/json",
            body=json.dumps({
                "status": "proposed",
                "created": True,
                "plan_id": "plan-session-7",
            }),
        )

    page.route("**/api/msf/sessions", sessions)
    page.route("**/api/v2/workflow-proposals", proposal)
    page.goto(live_server)

    assert page.get_by_role("button", name="Prepare sysinfo plan for session 7").is_visible()
    assert page.get_by_role("button", name="Prepare getuid plan for session 7").is_visible()
    assert page.get_by_role("button", name="Prepare hashdump plan for session 7").is_visible()

    page.get_by_role("button", name="Prepare hashdump plan for session 7").click()
    page.wait_for_url("**/ui-v2/run?plan_id=plan-session-7")

    assert len(calls) == 1
    assert calls[0]["kind"] == "capability"
    assert calls[0]["capability_id"] == "session.msf.hashdump"
    assert calls[0]["target"] == "10.10.10.20"
    assert calls[0]["inputs"] == {"session_id": "7"}
    assert calls[0]["save"] is True


def test_stored_session_has_no_v2_action_until_live_reconnect(page, live_server):
    def sessions(route):
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({
                "stored": [{
                    "id": "stale-2",
                    "status": "closed",
                    "info": {
                        "target_host": "10.10.10.21",
                        "type": "meterpreter",
                        "info": "Windows x64",
                    },
                }],
                "live": {},
                "live_count": 0,
            }),
        )

    page.route("**/api/msf/sessions", sessions)
    page.goto(live_server)

    assert page.get_by_text("Reconnect to a live session before proposing an operation.").is_visible()
    assert page.get_by_role("button", name="Prepare sysinfo plan").count() == 0
