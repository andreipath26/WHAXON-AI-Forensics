"""Built-in adapter loading must agree with the catalog and ingestion modules."""

from whaxon.adapters.registry import get_adapter, list_adapters


def test_builtin_sensitive_and_ingestion_adapters_are_registered():
    registered = set(list_adapters())
    for name in ("hashcat", "har", "impacket"):
        assert name in registered
        adapter = get_adapter(name)
        assert adapter is not None
        assert adapter.tool_id == name


def test_hashcat_adapter_never_executes_legacy_commands():
    adapter = get_adapter("hashcat")
    assert adapter is not None
    import pytest
    with pytest.raises(RuntimeError, match="approved Engine V2 workflow"):
        adapter.run_module("hashcat", "", {})


def test_semantic_catalog_operations_have_real_adapter_bindings():
    """A semantic operation cannot appear executable if its parser is missing."""
    from whaxon.core.provider_execution import SEMANTIC_OPERATION_TO_TOOL

    for capability_id, tool_id in SEMANTIC_OPERATION_TO_TOOL.items():
        adapter = get_adapter(tool_id)
        assert adapter is not None, (capability_id, tool_id)
        assert adapter.tool_id == tool_id
