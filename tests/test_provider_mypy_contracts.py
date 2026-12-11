"""Focused contracts for Hydra credential source identifiers."""

import pytest

from whaxon.core.providers import _hydra_source_specs


def test_hydra_source_specs_returns_canonical_string_ids():
    inputs = {
        "credential_mode": "user_list_password_list",
        "username_source_id": "users-01",
        "password_source_id": "passwords-01",
    }

    assert _hydra_source_specs(inputs) == (
        ("username_source_id", "users-01"),
        ("password_source_id", "passwords-01"),
    )


@pytest.mark.parametrize("source_id", [None, 42, "../outside", ""])
def test_hydra_source_specs_rejects_invalid_source_ids(source_id):
    with pytest.raises(ValueError, match="credential source ID is invalid"):
        _hydra_source_specs({
            "credential_mode": "single_user_password_list",
            "password_source_id": source_id,
        })
