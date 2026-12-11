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