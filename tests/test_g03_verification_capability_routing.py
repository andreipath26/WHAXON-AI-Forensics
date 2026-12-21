"""G03 guard: proposal routing must match the registered verifier contract."""
from whaxon.core.providers import FindingVerificationProvider


def test_every_supported_finding_kind_has_one_verify_and_retest_capability():
    kinds = set().union(*FindingVerificationProvider._KINDS.values())
    for kind in kinds:
        verify = FindingVerificationProvider.capability_for_finding("verify", kind)
        retest = FindingVerificationProvider.capability_for_finding("retest", kind)
        assert verify is not None
        assert retest is not None
        assert kind in FindingVerificationProvider._KINDS[verify]
        assert kind in FindingVerificationProvider._KINDS[retest]


def test_unsupported_or_malformed_finding_routing_fails_closed():
    assert FindingVerificationProvider.capability_for_finding("verify", "unknown") is None
    assert FindingVerificationProvider.capability_for_finding("retest", "unknown") is None
    assert FindingVerificationProvider.capability_for_finding("execute", "sqli") is None
    assert FindingVerificationProvider.capability_for_finding("verify", 1) is None
