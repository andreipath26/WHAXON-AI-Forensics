"""Hydra service declarations stay aligned with the upstream service catalog."""
import hashlib
import json
import shlex
from pathlib import Path

import pytest

from whaxon.core.providers import (
    _HYDRA_CREDENTIAL_SOURCE_ENV,
    _HYDRA_INPUT_SCHEMA,
    _HYDRA_MODULES,
    _hydra_prepare_credentials,
    _hydra_service_uses_tls,
    _validate_hydra_inputs,
    pin_hydra_credential_sources,
)


_UPSTREAM_DOCUMENTED_SERVICES = frozenset({
    "adam6500", "asterisk", "afp", "cisco", "cisco-enable", "cobaltstrike",
    "cvs", "firebird", "ftp", "ftps", "http-head", "http-get", "http-post",
    "https-head", "https-get", "https-post", "http-get-form", "http-post-form",
    "https-get-form", "https-post-form", "http-proxy", "http-proxy-urlenum",
    "icq", "imap", "imaps", "irc", "ldap2", "ldap2s", "ldap3",
    "ldap3-crammd5", "ldap3-digestmd5", "ldap3s", "ldap3-crammd5s",
    "ldap3-digestmd5s", "memcached", "mongodb", "mssql", "mysql", "ncp",
    "nntp", "oracle", "oracle-listener", "oracle-sid", "pcanywhere", "pcnfs",
    "pop3", "pop3s", "postgres", "radmin2", "rdp", "redis", "rexec", "rlogin",
    "rpcap", "rsh", "rtsp", "s7-300", "sapr3", "sip", "smb", "smb2", "smtp",
    "smtps", "smtp-enum", "snmp", "socks5", "ssh", "sshkey", "svn", "teamspeak",
    "telnet", "telnets", "vmauthd", "vnc", "xmpp",
})


def test_hydra_catalog_covers_upstream_documented_services_once():
    services = _HYDRA_INPUT_SCHEMA["properties"]["service"]["enum"]
    assert set(_HYDRA_MODULES) >= _UPSTREAM_DOCUMENTED_SERVICES
    assert set(_HYDRA_MODULES) == _UPSTREAM_DOCUMENTED_SERVICES | {"mysql5"}
    assert len(_HYDRA_MODULES) == len(set(_HYDRA_MODULES))
    assert len(services) == len(set(services))


def test_hydra_accepts_telnets_as_a_typed_service():
    values = _validate_hydra_inputs({
        "credential_mode": "catalog_wordlist",
        "username": "operator",
        "service": "telnets",
        "port": 992,
        "max_runtime_s": 30,
        "max_attempts": 10,
        "attempt_interval_s": 1,
    })

    assert values["service"] == "telnets"


def test_hydra_accepts_tls_ldap_variants_with_typed_dn_template():
    for service in ("ldap3-crammd5s", "ldap3-digestmd5s"):
        values = _validate_hydra_inputs({
            "credential_mode": "catalog_wordlist",
            "username": "operator",
            "service": service,
            "port": 636,
            "max_runtime_s": 30,
            "max_attempts": 10,
            "attempt_interval_s": 1,
            "module_options": {
                "ldap_dn_template": "uid=^USER^,ou=people,dc=example,dc=com",
            },
        })
        assert values["module_options"]["ldap_dn_template"].startswith("uid=")


def test_hydra_secure_service_aliases_enable_tls():
    for service in (
        "https-get",
        "ftps",
        "imaps",
        "pop3s",
        "smtps",
        "telnets",
        "ldap2s",
        "ldap3s",
        "ldap3-crammd5s",
        "ldap3-digestmd5s",
    ):
        assert _hydra_service_uses_tls(service)

    assert not _hydra_service_uses_tls("telnet")
    assert _hydra_service_uses_tls("telnet", force_tls=True)

def test_oracle_sid_list_uses_pinned_sid_candidates_without_password_retries(tmp_path, monkeypatch):
    source = tmp_path / "sid-candidates.txt"
    source.write_text(chr(10).join(("ORCL", "XE", "PROD")) + chr(10), encoding="utf-8")
    source.chmod(0o600)
    monkeypatch.setenv(
        _HYDRA_CREDENTIAL_SOURCE_ENV,
        json.dumps({
            "oracle_sid_names": {
                "kind": "username_file",
                "path": str(source),
            },
        }),
    )
    inputs = pin_hydra_credential_sources("tool.hydra", {
        "credential_mode": "oracle_sid_list",
        "sid_source_id": "oracle_sid_names",
        "service": "oracle-sid",
        "port": 1521,
        "max_runtime_s": 30,
        "max_attempts": 2,
        "attempt_interval_s": 1,
    })
    staging = tmp_path / "staging"
    staging.mkdir(mode=0o700)

    command, paths, evidence = _hydra_prepare_credentials(inputs, object(), staging)
    argv = shlex.split(command)

    assert argv[:2] == ["-L", paths[0]]
    assert argv[-3:] == ["-s", "1521", "oracle-sid"]
    assert "-P" not in argv
    assert "-f" not in argv
    assert Path(paths[0]).read_text(encoding="utf-8").splitlines() == ["ORCL", "XE"]
    assert evidence[0]["sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()

def test_proxy_urlenum_uses_only_pinned_urls_and_continues_the_list(tmp_path, monkeypatch):
    source = tmp_path / "proxy-urls.txt"
    source.write_text(
        chr(10).join((
            "http://192.0.2.10:80/health",
            "http://192.0.2.11:80/status",
        )) + chr(10),
        encoding="utf-8",
    )
    source.chmod(0o600)
    monkeypatch.setenv(
        _HYDRA_CREDENTIAL_SOURCE_ENV,
        json.dumps({
            "proxy_urls": {
                "kind": "url_file",
                "path": str(source),
            },
        }),
    )
    inputs = pin_hydra_credential_sources("tool.hydra", {
        "credential_mode": "proxy_url_list",
        "url_source_id": "proxy_urls",
        "service": "http-proxy-urlenum",
        "port": 3128,
        "max_runtime_s": 30,
        "max_attempts": 2,
        "attempt_interval_s": 1,
        "secondary_targets": [
            "http://192.0.2.10:80/health",
            "http://192.0.2.11:80/status",
        ],
    })
    staging = tmp_path / "staging"
    staging.mkdir(mode=0o700)

    command, paths, _evidence = _hydra_prepare_credentials(inputs, object(), staging)
    argv = shlex.split(command)

    assert argv[:2] == ["-L", paths[0]]
    assert argv[-3:] == ["-s", "3128", "http-proxy-urlenum"]
    assert "-f" not in argv
    assert Path(paths[0]).read_text(encoding="utf-8").splitlines() == [
        "http://192.0.2.10:80/health",
        "http://192.0.2.11:80/status",
    ]
    with pytest.raises(ValueError, match="exceeds max_attempts"):
        _validate_hydra_inputs({**inputs, "max_attempts": 1})


@pytest.mark.parametrize(
    ("service", "auth_type", "starttls", "expected"),
    [
        ("smtp", None, True, "TLS"),
        ("imap", None, True, "TLS"),
        ("pop3", None, True, "TLS"),
        ("smtp", "PLAIN", True, "TLS:PLAIN"),
        ("imap", "PLAIN", True, "TLS:PLAIN"),
        ("pop3", "PLAIN", True, "TLS:PLAIN"),
    ],
)
def test_starttls_is_passed_without_forcing_an_authentication_mechanism(
    tmp_path, monkeypatch, service, auth_type, starttls, expected,
):
    source = tmp_path / "passwords.txt"
    source.write_text("one-password\n", encoding="utf-8")
    source.chmod(0o600)
    monkeypatch.setenv(
        _HYDRA_CREDENTIAL_SOURCE_ENV,
        json.dumps({
            "passwords": {"kind": "password_file", "path": str(source)},
        }),
    )
    module_options = {"starttls": starttls}
    if auth_type is not None:
        module_options["auth_type"] = auth_type
    inputs = pin_hydra_credential_sources("tool.hydra", {
        "credential_mode": "single_user_password_list",
        "username": "operator",
        "password_source_id": "passwords",
        "service": service,
        "port": {"smtp": 25, "imap": 143, "pop3": 110}[service],
        "max_runtime_s": 30,
        "max_attempts": 1,
        "attempt_interval_s": 1,
        "module_options": module_options,
    })
    staging = tmp_path / "staging"
    staging.mkdir(mode=0o700)

    command, _paths, _evidence = _hydra_prepare_credentials(inputs, object(), staging)

    assert shlex.split(command)[-1] == expected
