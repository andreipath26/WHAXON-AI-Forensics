"""E5 service-mode deployment must use the durable foreground worker."""
import shlex
from pathlib import Path

from whaxon.interfaces.cli.workflow_cmd import _parser

ROOT = Path(__file__).resolve().parents[1]


def _unit(filename):
    """Parse a systemd unit file, joining repeated keys (like Environment) with spaces."""
    sections: dict[str, dict[str, str]] = {}
    current: dict[str, str] | None = None
    raw_lines = (ROOT / filename).read_text(encoding="utf-8").splitlines()
    joined: list[str] = []
    for line in raw_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";")):
            continue
        if joined and joined[-1].endswith("\\"):
            joined[-1] = joined[-1][:-1].rstrip() + " " + stripped
        else:
            joined.append(stripped)
    for line in joined:
        if line.startswith("[") and line.endswith("]"):
            current = sections.setdefault(line[1:-1], {})
            continue
        if "=" in line and current is not None:
            key, val = line.split("=", 1)
            key, val = key.strip(), val.strip()
            if key in current:
                current[key] = f"{current[key]} {val}"
            else:
                current[key] = val
    return sections


def test_systemd_worker_shares_web_identity_and_persistent_state():
    web_unit = _unit("whaxon.service")
    worker_unit = _unit("whaxon-workflow-worker.service")
    web = web_unit["Service"]
    worker = worker_unit["Service"]
    for key in (
        "User", "Group", "WorkingDirectory", "EnvironmentFile",
        "StateDirectoryMode",
    ):
        assert worker[key] == web[key], key
    assert "WHAXON_DATA=/var/lib/whaxon/data" in worker["Environment"].split()
    assert "WHAXON_DATA=/var/lib/whaxon/data" in web["Environment"].split()
    web_paths = set(web["ReadWritePaths"].split())
    worker_paths = set(worker["ReadWritePaths"].split())
    assert {"/var/lib/whaxon/data", "/var/lib/whaxon/keys"} <= web_paths
    assert web_paths <= worker_paths
    assert "/run/whaxon-core" in worker_paths
    assert "whaxon/data" in web["StateDirectory"].split()
    assert {"whaxon/data", "whaxon/keys"} <= set(worker["StateDirectory"].split())
    assert worker["StateDirectoryMode"] == "0700"
    assert set(worker_unit["Unit"]["RequiresMountsFor"].split()) == {"/var/lib/whaxon/data", "/var/lib/whaxon/keys"}
    assert set(web_unit["Unit"]["RequiresMountsFor"].split()) == {"/var/lib/whaxon/data", "/var/lib/whaxon/keys"}
    assert worker["Type"] == "simple"
    assert worker["Restart"] == "on-failure"
    assert worker["NoNewPrivileges"] == "true"
    assert worker["ProtectSystem"] == "strict"
    assert worker["ProtectHome"] == "true"
    assert worker["UMask"] == "0077"
    assert worker["KillSignal"] == "SIGTERM"


def test_systemd_worker_invokes_supported_foreground_cli_not_api_thread():
    worker = _unit("whaxon-workflow-worker.service")["Service"]
    args = shlex.split(worker["ExecStart"])
    assert args[0] == "/opt/whaxon/.venv/bin/whaxon"
    assert args[1] == "workflow"
    assert "plan" in args and "serve-requests" in args
    parsed = _parser().parse_args(args[2:])
    assert parsed.plan_command == "serve-requests"
    assert parsed.poll_interval == 1
    assert parsed.max_runs_per_batch == 20
    assert "--daemon" not in args
    assert "gunicorn" not in args
    assert "0.0.0.0" not in worker["ExecStart"]


def test_web_unit_does_not_start_a_second_unfenced_worker():
    web = _unit("whaxon.service")["Service"]
    worker = _unit("whaxon-workflow-worker.service")["Service"]
    assert "gunicorn" in web["ExecStart"]
    assert "serve-requests" not in web["ExecStart"]
    assert "gunicorn" not in worker["ExecStart"]
    assert "WHAXON_DATA=/var/lib/whaxon/data" in worker["Environment"]


def test_both_service_units_are_in_release_artifact_manifests():
    import tomllib

    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    sdist = config["tool"]["hatch"]["build"]["targets"]["sdist"]["include"]
    wheel = config["tool"]["hatch"]["build"]["targets"]["wheel"]["force-include"]
    for unit in ("whaxon.service", "whaxon-workflow-worker.service"):
        assert unit in sdist
        assert wheel[unit] == f"whaxon/data/systemd/{unit}"
        assert (ROOT / unit).is_file()


def test_systemd_units_require_operator_activated_supervision():
    web = _unit("whaxon.service")["Service"]
    worker = _unit("whaxon-workflow-worker.service")["Service"]
    # The systemd worker is independently installed/enabled by the operator.
    # Neither the web entry point nor a wheel install automatically starts
    # an unsupervised worker or bypasses the durable queue.
    assert "serve-requests" not in web["ExecStart"]
    assert worker["ExecStart"].endswith(
        "plan serve-requests --poll-interval 1 --max-runs-per-batch 20"
    )
    assert worker["Restart"] == "on-failure"

def test_e5_web_unit_delegates_v2_work_to_supervised_worker():
    web = _unit("whaxon.service")["Service"]
    worker = _unit("whaxon-workflow-worker.service")["Service"]
    assert "WHAXON_V2_EXTERNAL_WORKER=1" in web["Environment"]
    assert "WHAXON_V2_EXTERNAL_WORKER=1" not in worker["Environment"]


def test_core_uid_runtime_directory_is_owned_by_application_services():
    web = _unit("whaxon.service")["Service"]
    worker = _unit("whaxon-workflow-worker.service")["Service"]
    assert "whaxon-core" in web["RuntimeDirectory"].split()
    assert "whaxon-core" not in worker["RuntimeDirectory"].split()
    assert "whaxon-scanner" in worker["RuntimeDirectory"].split()
    for service in (web, worker):
        assert service["RuntimeDirectoryMode"] == "0750"
        assert service["RuntimeDirectoryPreserve"] == "restart"
    assert "/run/whaxon-core" in worker["ReadWritePaths"].split()

    confinement = _unit("whaxon-network-confinement.service")["Service"]
    assert "whaxon-core" not in confinement.get("ReadWritePaths", "").split()


def test_systemd_services_use_the_shared_operator_sensitive_key():
    for filename in ("whaxon.service", "whaxon-workflow-worker.service"):
        service = _unit(filename)["Service"]
        assert (
            "WHAXON_SENSITIVE_VAULT_KEY_FILE=/var/lib/whaxon/keys/sensitive-vault.key"
            in service["Environment"].split()
        )
