from pathlib import Path

CI_WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "ci.yml"


def _g01_steps() -> tuple[str, str]:
    source = CI_WORKFLOW.read_text(encoding="utf-8")
    provisioning_start = source.index(
        "- name: Provision host-side scanner tools, confinement broker and transient-unit policy"
    )
    run_start = source.index(
        "- name: Run scope through retest with persisted seals and mission report",
        provisioning_start,
    )
    return source[provisioning_start:run_start], source[run_start:]


def test_g01_provisioning_waits_only_for_broker_owned_trust_anchor():
    provisioning, run_scope = _g01_steps()

    assert "test -S /run/whaxon-net/confinement.sock" in provisioning
    assert "test -s /run/whaxon-net/service.uid" in provisioning
    assert "sudo test -r /run/whaxon-core/core.uid" not in provisioning
    assert "sudo test -s /run/whaxon-core/core.uid" not in provisioning
    assert "sudo stat -c '%a %U %G' /run/whaxon-net/confinement.sock /run/whaxon-core/core.uid" not in provisioning
    assert "network confinement broker did not become ready with its UID trust anchor" in provisioning
    assert 'whaxon-network-confinement.log" >&2 || true' in provisioning
    assert 'ps -o pid,ppid,user,stat,cmd -p "$confinement_pid"' in provisioning

    # Core owns this trust anchor and starts in the following lab-chain process;
    # a missing Core socket or UID must still stop the chain closed.
    assert "test -S /run/whaxon-core/provider-auth.sock" in run_scope
    assert "test -s /run/whaxon-core/core.uid" in run_scope
    assert "Core authorization IPC did not become ready; refusing to run the lab" in run_scope
    assert 'lab_chain_log="$RUNNER_TEMP/whaxon-g01-lab-chain.log"' in run_scope
    assert 'echo "$lab_chain_pid" > "$RUNNER_TEMP/whaxon-g01-lab-chain.pid"' in run_scope
    assert 'sudo systemd-run --system --unit="$lab_chain_unit" --collect --wait --pipe' in run_scope
    assert "systemd-run --system --scope" not in run_scope
    assert 'lab_chain_unit="whaxon-g01-lab-chain.service"' in run_scope
    assert 'lab_chain_env="/run/whaxon-g01-lab-chain.env"' in run_scope
    assert "--uid=whaxon --gid=whaxon-egress" in run_scope
    assert '--property=EnvironmentFile="$lab_chain_env"' in run_scope
    assert "--property=KillMode=control-group" in run_scope
    assert 'sudo install -o root -g root -m 0600 /dev/null "$lab_chain_env"' in run_scope
    assert 'sudo tee "$lab_chain_env" >/dev/null <<EOF' in run_scope
    assert 'sudo chmod 0600 "$lab_chain_env"' in run_scope
    for variable in (
        "WHAXON_DATA", "WHAXON_SENSITIVE_VAULT_KEY_FILE",
        "WHAXON_SCANNER_RUNTIME_DIR", "WHAXON_MSF_HOST", "WHAXON_MSF_PORT",
        "WHAXON_MSF_USER", "WHAXON_MSF_PASS", "WHAXON_MSF_TIMEOUT",
        "WHAXON_MSF_SSL", "WHAXON_ENABLE_V2_LAB_INITIAL_ACCESS",
    ):
        assert f"{variable}=" in run_scope
    launch = run_scope[run_scope.index('sudo systemd-run --system --unit="$lab_chain_unit"'):]
    launch = launch[:launch.index("lab_chain_pid=$!")]
    assert "--setenv=WHAXON_MSF_PASS" not in launch
    assert "WHAXON_MSF_PASS=$WHAXON_MSF_PASS" in run_scope
    assert "--scope" not in launch
    assert 'wait "$lab_chain_pid"' in run_scope
    privilege_drop = run_scope.index('sudo systemd-run --system --unit="$lab_chain_unit"')
    assert run_scope.index('sudo install -d -o whaxon -g whaxon-egress -m 0700 "$WHAXON_DATA"') < privilege_drop
    assert run_scope.index('sudo chown whaxon:whaxon-egress "$G01_SENSITIVE_KEY_FILE"') < privilege_drop
    assert run_scope.index('sudo chmod 0400 "$G01_SENSITIVE_KEY_FILE"') < privilege_drop
    assert run_scope.index('sudo install -d -o whaxon -g whaxon-egress -m 0750 /opt/whaxon-g01-lab/artifacts') < privilege_drop
    assert run_scope.index('wait "$lab_chain_pid"') > privilege_drop
    assert run_scope.index('lab_chain_pid=$!') < run_scope.index(
        'test -S /run/whaxon-core/provider-auth.sock'
    )
    assert 'whaxon-g01-lab-chain.log' in run_scope
    assert 'journalctl --no-pager -u "$lab_chain_unit"' in run_scope
    assert "exit 1" in run_scope
