"""Hydra service declarations stay aligned with the upstream service catalog."""
from whaxon.core.providers import (
    _HYDRA_INPUT_SCHEMA,
    _HYDRA_MODULES,
    _validate_hydra_inputs,
)


def test_hydra_service_catalog_has_unique_documented_tls_telnet_alias():
    services = _HYDRA_INPUT_SCHEMA["properties"]["service"]["enum"]
    assert _HYDRA_MODULES.count("telnet") == 1
    assert _HYDRA_MODULES.count("telnets") == 1
    assert services.count("telnets") == 1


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
