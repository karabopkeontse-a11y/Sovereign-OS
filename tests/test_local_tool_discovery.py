from sovereign_core.local_tool_discovery import _classify, discover_local_tools


def test_classification_is_explicit_and_unknown_is_not_capable():
    tool_id, spec = _classify("mspaint.exe")
    assert tool_id == "paint"
    assert "open_image_for_manual_editing" in spec["capabilities"]
    unknown_id, unknown_spec = _classify("unfamiliar-tool.exe")
    assert unknown_id == "unknown"
    assert unknown_spec is None


def test_windows_display_names_classify_to_known_safe_candidates():
    assert _classify("Microsoft Paint")[0] == "paint"
    assert _classify("Google Chrome")[0] == "browser"
    assert "read_public_page_text_without_browser_credentials" in _classify("Google Chrome")[1]["capabilities"]
    assert _classify("Microsoft Word")[0] == "office"
    assert _classify("Visual Studio Code")[0] == "development"
    assert _classify("Unfamiliar App")[0] == "unknown"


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


def test_discovery_plugin_executes_only_after_workspace_grant(tmp_path):
    from sovereign_core.builtin_plugins import register_builtin_local_tool_plugin, LOCAL_TOOLS_PLUGIN_ID
    from sovereign_core.plugin_lifecycle import PluginLifecycleStore
    from sovereign_core.plugin_runtime import PluginRuntime
    from sovereign_core.workspaces import WorkspaceService

    db_path = tmp_path / "plugins.sqlite3"
    workspaces = WorkspaceService(db_path).ensure_default_workspaces()
    workspace = next(item for item in workspaces if item.name == "SovereignOS")
    lifecycle = PluginLifecycleStore(db_path)
    runtime = PluginRuntime(lifecycle)
    assert register_builtin_local_tool_plugin(lifecycle, runtime)
    lifecycle.install(workspace.id, LOCAL_TOOLS_PLUGIN_ID)
    lifecycle.set_permission(
        workspace.id, LOCAL_TOOLS_PLUGIN_ID, "local_tools.inventory", True,
        note="User-approved local inventory access",
    )
    lifecycle.set_enabled(workspace.id, LOCAL_TOOLS_PLUGIN_ID, True)
    result = runtime.invoke(
        workspace.id, LOCAL_TOOLS_PLUGIN_ID, "local_tools.inventory", {}
    )
    assert result["status"] == "inventory_only"
    assert result["policy"]["launched_anything"] is False



def test_discovery_plugin_uses_cached_inventory_provider(tmp_path):
    from sovereign_core.builtin_plugins import (
        register_builtin_local_tool_plugin, LOCAL_TOOLS_PLUGIN_ID,
    )
    from sovereign_core.plugin_lifecycle import PluginLifecycleStore
    from sovereign_core.plugin_runtime import PluginRuntime
    from sovereign_core.workspaces import WorkspaceService

    db_path = tmp_path / "cached-inventory.sqlite3"
    workspaces = WorkspaceService(db_path).ensure_default_workspaces()
    workspace = next(item for item in workspaces if item.name == "SovereignOS")
    lifecycle = PluginLifecycleStore(db_path)
    runtime = PluginRuntime(lifecycle)
    cached = {
        "status": "ready", "platform": "test", "count": 1,
        "tools": [{"id": "local.paint.1", "name": "Paint"}],
    }
    calls = []
    assert register_builtin_local_tool_plugin(
        lifecycle, runtime, inventory_provider=lambda: calls.append("cached") or cached
    )
    lifecycle.install(workspace.id, LOCAL_TOOLS_PLUGIN_ID)
    lifecycle.set_permission(workspace.id, LOCAL_TOOLS_PLUGIN_ID, "local_tools.inventory", True)
    lifecycle.set_enabled(workspace.id, LOCAL_TOOLS_PLUGIN_ID, True)

    result = runtime.invoke(workspace.id, LOCAL_TOOLS_PLUGIN_ID, "local_tools.inventory", {})
    assert result == cached
    assert calls == ["cached"]
