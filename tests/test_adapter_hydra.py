"""Hydra adapter: parses credential-attack success lines."""
from whaxon.adapters.hydra import HydraAdapter


def test_parses_success_line():
    lines = [
        ("stdout", "[80][http-post-form] host: 172.17.0.3   login: admin   password: password"),
    ]
    out = HydraAdapter().parse(lines, ctx={"target": "172.17.0.3"})
    assert len(out) == 1
    f = out[0]
    assert f.kind == "credential_check_success"
    assert f.severity == "high"
    assert f.data["username"] == "admin"
    assert f.data["secret_value"] == "redacted"
    assert "password: password" not in f.raw_line
    assert f.data["port"] == 80


def test_dedupes_repeated_line():
    line = ("stdout", "[80][http-post-form] host: 1.2.3.4   login: a   password: b")
    out = HydraAdapter().parse([line, line], ctx={})
    assert len(out) == 1


def test_ignores_non_success_lines():
    lines = [
        ("stdout", "[DATA] max 16 tasks per 1s"),
        ("stdout", "[STATUS] 12 tries, 11 failed"),
        ("stdout", "[80][http-post-form] host: 1.2.3.4   login: a   password: b"),
    ]
    out = HydraAdapter().parse(lines, ctx={})
    assert len(out) == 1




def test_parses_real_output_with_misc_segment():
    line = (
        "stdout",
        "[80][http-post-form] host: 172.17.0.3   misc: /login.php:username=^USER^&password=^PASS^&Login=Login:F=Login failed   login: admin   password: admin",
    )
    out = HydraAdapter().parse([line], ctx={})
    assert len(out) == 1
    assert out[0].data["username"] == "admin"
    assert out[0].data["secret_value"] == "redacted"
    assert "password: admin" not in out[0].raw_line


def test_parses_oracle_sid_success_line():
    line = ("stdout", "[1521][oracle-sid] host: 10.1.1.7   login: ORCL")
    findings = HydraAdapter().parse([line], ctx={})

    assert len(findings) == 1
    finding = findings[0]
    assert finding.kind == "oracle_sid_valid"
    assert finding.data["sid"] == "ORCL"
    assert finding.data["validated"] is True


def test_parses_proxy_url_enumeration_as_unverified_candidate():
    line = (
        "stdout",
        "[3128][http-proxy-urlenum] host: proxy.example   "
        "url: https://target.example/admin?token=abc&view=full",
    )
    findings = HydraAdapter().parse([line], ctx={})

    assert len(findings) == 1
    finding = findings[0]
    assert finding.kind == "proxy_url_enum_candidate"
    assert finding.data["requested_url"] == "https://target.example/admin?token=%5BREDACTED%5D&view=full"
    assert "token=abc" not in finding.raw_line
    assert finding.data["result"] == "reported_by_hydra"
    assert finding.data["http_status"] is None


def test_proxy_urlenum_redacts_url_userinfo_and_encoded_sensitive_query_keys():
    line = (
        "stdout",
        "[3128][http-proxy-urlenum] host: proxy.example   "
        "url: https://alice:p%40ss@target.example:8443/admin"
        "?%74oken=secret-token&AUTHORIZATION=Bearer-secret&view=full",
    )
    findings = HydraAdapter().parse([line], ctx={})

    assert len(findings) == 1
    finding = findings[0]
    expected = (
        "https://[REDACTED]@target.example:8443/admin"
        "?token=%5BREDACTED%5D&AUTHORIZATION=%5BREDACTED%5D&view=full"
    )
    assert finding.data["requested_url"] == expected
    assert "alice" not in finding.data["requested_url"]
    assert "p%40ss" not in finding.data["requested_url"]
    assert "secret-token" not in finding.data["requested_url"]
    assert "Bearer-secret" not in finding.data["requested_url"]
    assert "alice" not in finding.raw_line
    assert "secret-token" not in finding.raw_line
