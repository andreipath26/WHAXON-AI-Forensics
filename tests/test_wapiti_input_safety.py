"""Wapiti inputs that can expose secrets or select host paths fail closed."""

import pytest

from whaxon.adapters.wapiti import build_wapiti_args, build_wapiti_getcookie_args


@pytest.mark.parametrize("name,value", [
    ("browser_login", True),
    ("auth_password", "secret"),
    ("credentials", "user%secret"),
    ("form_password", "secret"),
    ("cookie_value", "sid=secret"),
    ("jwt", "eyJ.secret.sig"),
    ("header", ["Authorization: Bearer secret"]),
    ("proxy", "http://user:pass@proxy.example:8080"),
    ("swagger", "/etc/passwd"),
    ("form_script", "/tmp/login.py"),
    ("cookie_file", "/tmp/cookies.txt"),
    ("side_file", "/tmp/test.side"),
    ("store_session", "/tmp/session.db"),
    ("store_config", "/tmp/config"),
    ("log", "/tmp/wapiti.log"),
    ("wapp_dir", "/tmp/wapp"),
    ("wapp_url", "https://example.invalid/db.json"),
])
def test_wapiti_secret_and_caller_path_inputs_are_explicitly_gated(name, value):
    with pytest.raises(ValueError, match="WHAXON-managed secret/artifact references"):
        build_wapiti_args({"operation": "scan", "options": {name: value}})


@pytest.mark.parametrize("name,value", [
    ("auth_password", "secret"),
    ("credentials", "user%secret"),
    ("form_data", "password=secret"),
    ("proxy", "http://user:pass@proxy.example"),
    ("header", ["Cookie: sid=secret"]),
])
def test_wapiti_getcookie_secret_inputs_are_explicitly_gated(name, value):
    with pytest.raises(ValueError, match="WHAXON-managed secret/artifact references"):
        build_wapiti_getcookie_args({name: value})


def test_safe_wapiti_options_remain_available_and_module_selection_is_unrestricted():
    args = build_wapiti_args({
        "operation": "scan",
        "options": {"modules": "all", "level": 1, "depth": 3},
    })
    assert "-m all" in args
    assert "-l 1" in args
    assert "-d 3" in args


def test_update_remains_bound_to_server_controlled_target_and_data_dir():
    args = build_wapiti_args(
        {"operation": "update"}, target="https://approved.example/",
        updater_dir="/var/lib/whaxon/wapiti",
    )
    assert "--wapp-url https://approved.example/" in args
    assert "--wapp-dir /var/lib/whaxon/wapiti" in args
