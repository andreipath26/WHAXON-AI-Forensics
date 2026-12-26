from __future__ import annotations

import pytest

from whaxon.ai.provider_config import ProviderConfig
from whaxon.ai.provider_governor import ProviderGovernor
from whaxon.ai.provider_health import ProviderQuota


def test_provider_governor_selects_configured_healthy_provider() -> None:
    gov = ProviderGovernor(providers=("openai",))
    gov.register(
        ProviderConfig(provider="openai", model="gpt-test", api_key="secret"),
        quota=ProviderQuota(max_tokens=100),
    )
    decision = gov.select()
    assert decision.provider == "openai"
    assert decision.config["api_key_configured"] is True
    assert "secret" not in str(decision.config)


def test_provider_governor_classifies_failure_and_opens_circuit() -> None:
    gov = ProviderGovernor(providers=("openai",))
    gov.register(ProviderConfig(provider="openai", model="gpt-test"))
    assert gov.record_failure("openai", TimeoutError("timeout")) == "overload"
    assert gov.record_failure("openai", TimeoutError("timeout")) == "overload"
    assert gov.record_failure("openai", TimeoutError("timeout")) == "overload"
    with pytest.raises(Exception, match="no healthy"):
        gov.select()
