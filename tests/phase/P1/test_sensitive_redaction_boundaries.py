"""P1 regression coverage for compact and camel-case secret names."""
from __future__ import annotations

import pytest

from whaxon.core.sensitive_redaction import is_sensitive_name, redact_headers


@pytest.mark.parametrize(
    "name",
    ["sessionid", "accessToken", "refreshToken", "clientSecret", "privateKey"],
)
def test_compact_and_camel_case_secret_names_are_sensitive(name):
    assert is_sensitive_name(name) is True


def test_redact_headers_covers_compact_secret_names_without_redacting_metadata():
    result = redact_headers({
        "sessionid": "sid-secret",
        "accessToken": "access-secret",
        "Content-Type": "application/json",
    })

    assert result["sessionid"] == "<redacted>"
    assert result["accessToken"] == "<redacted>"
    assert result["Content-Type"] == "application/json"

