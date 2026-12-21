"""G02 guards for the headless CLI and Engine V2 provider API contracts."""
from __future__ import annotations

import json

from whaxon.core import Core
from whaxon.interfaces.cli.workflow_cmd import main as workflow_main
from whaxon.interfaces.web.server import AsyncRunner, JobRegistry, create_app


def _api_client(data_dir):
    core = Core(data_dir=data_dir)
    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    app.config["TESTING"] = True
    return app.test_client()


def _cli_json(data_dir, command, capsys):
    assert workflow_main(["--data-dir", str(data_dir), command]) == 0
    return json.loads(capsys.readouterr().out)


def test_g02_cli_and_api_expose_identical_capability_provider_contracts(
    tmp_path, capsys,
):
    """Every read-only capability surface must be backed by the same Core result."""
    api = _api_client(tmp_path / "api")
    cli_data = tmp_path / "cli"

    capabilities = api.get("/api/v2/capabilities")
    providers = api.get("/api/v2/providers")
    audit = api.get("/api/v2/providers/portfolio-audit")
    assert capabilities.status_code == providers.status_code == audit.status_code == 200

    assert _cli_json(cli_data, "capabilities", capsys) == capabilities.get_json()
    assert _cli_json(cli_data, "providers", capsys) == providers.get_json()
    assert _cli_json(cli_data, "portfolio-audit", capsys) == audit.get_json()


def test_g02_provider_inventory_rows_are_typed_and_have_truthful_selection_fields(
    tmp_path, capsys,
):
    """The parity payload remains machine-checkable for every provider row."""
    client = _api_client(tmp_path)
    rows = client.get("/api/v2/providers").get_json()
    assert isinstance(rows, list)
    for row in rows:
        assert isinstance(row, dict)
        assert isinstance(row["capability_id"], str) and row["capability_id"]
        assert row["provider_id"] is None or (
            isinstance(row["provider_id"], str) and row["provider_id"]
        )
        assert isinstance(row["executable"], bool)
        assert isinstance(row["selected_for_execution"], bool)
        assert isinstance(row["readiness"], str)
        if "qualification_status" in row:
            assert isinstance(row["qualification_status"], str)
        # Selection records the deterministic provider binding; it does not
        # upgrade an uninstalled or unqualified provider into an executable.
        if not row["executable"] and "qualification_status" in row:
            assert row["qualification_status"] == "not_qualified"

    cli_rows = _cli_json(tmp_path, "providers", capsys)
    assert cli_rows == rows
