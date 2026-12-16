from sovereign_core.local_tool_discovery import _classify, discover_local_tools


def test_classification_is_explicit_and_unknown_is_not_capable():
    tool_id, spec = _classify("mspaint.exe")
    assert tool_id == "paint"
    assert "open_image_for_manual_editing" in spec["capabilities"]
    unknown_id, unknown_spec = _classify("unfamiliar-tool.exe")
    assert unknown_id == "unknown"
    assert unknown_spec is None


def test_discovery_is_inventory_only_and_never_auto_grants():
    result = discover_local_tools()
    assert result["status"] == "inventory_only"
    assert result["policy"] == {
        "launched_anything": False,
        "granted_permissions": False,
        "loaded_plugin_code": False,
        "unknown_tools_enabled": False,
    }
    assert result["count"] == len(result["tools"])
    assert result["count"] <= 250
    for tool in result["tools"]:
        assert tool["requires_review"] is True
        assert tool["integration_state"] == "not_connected"
        if tool["trust_state"] == "unknown_unverified":
            assert tool["capabilities"] == []
