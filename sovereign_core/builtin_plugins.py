"""First-party, least-privilege adapters shipped with SovereignOS.

Only fixed application code is registered here. Registry metadata never selects
Python modules or imports third-party packages.
"""
from __future__ import annotations

from pathlib import Path
from uuid import uuid4

from .agent_tools import execute_workspace_tool, validate_tool_input, workspace_root
from .plugin_lifecycle import PluginLifecycleStore
from .plugin_runtime import PluginAdapter, PluginExecutionContext, PluginRuntime


PLUGIN_ID = "sovereign.workspace-files"
PLUGIN_NAME = "Sovereign Workspace Files"
PLUGIN_VERSION = "1.0.0"
READ_LIMIT_BYTES = 48_000

CAPABILITIES = [
    {
        "capability_id": "workspace.list_files",
        "version": "1",
        "execution_target": "local",
        "risk_level": "low",
        "contract": {
            "input": "object",
            "description": "List supported text files inside the active workspace agent folder.",
        },
    },
    {
        "capability_id": "workspace.read_file",
        "version": "1",
        "execution_target": "local",
        "risk_level": "low",
        "contract": {
            "input": "object",
            "required": ["path"],
            "description": "Read one supported text file inside the active workspace agent folder.",
            "max_output_bytes": READ_LIMIT_BYTES,
        },
    },
]


class WorkspaceFilesAdapter(PluginAdapter):
    """Bridge a fixed workspace tool to the trusted plugin runtime."""

    execution_targets = frozenset({"local"})

    def __init__(self, db_path: str | Path, tool_name: str):
        self.db_path = Path(db_path)
        self.tool_name = tool_name

    def execute(
        self, context: PluginExecutionContext, payload
    ) -> dict:
        arguments = validate_tool_input(self.tool_name, dict(payload))
        context.check_cancelled()
        root = workspace_root(self.db_path, context.workspace_id)
        result = execute_workspace_tool(self.tool_name, arguments, root)
        content = result.get("content")
        if isinstance(content, str) and len(content.encode("utf-8")) > READ_LIMIT_BYTES:
            raise ValueError(
                "Workspace file exceeds the plugin read limit of 48 KB."
            )
        return result


def register_builtin_workspace_plugin(
    lifecycle: PluginLifecycleStore,
    runtime: PluginRuntime,
    db_path: str | Path,
) -> bool:
    """Register fixed workspace-file adapters, without overwriting operator metadata.

    Returns True only when the reserved first-party metadata matches the adapter
    contract and the adapters have been registered in this runtime instance.
    """
    existing = lifecycle.get_registry_plugin(PLUGIN_ID)
    if existing is None:
        existing = lifecycle.register(
            plugin_id=PLUGIN_ID,
            name=PLUGIN_NAME,
            version=PLUGIN_VERSION,
            source_type="builtin",
            capabilities=CAPABILITIES,
            manifest={"publisher": "SovereignOS", "trust": "first_party"},
        )

    expected = {item["capability_id"]: item for item in CAPABILITIES}
    actual = {
        item["capability_id"]: item for item in existing.get("capabilities", [])
    }
    if (
        existing.get("source_type") != "builtin"
        or existing.get("version") != PLUGIN_VERSION
        or set(actual) != set(expected)
        or any(
            actual[key].get("version") != expected[key]["version"]
            or actual[key].get("execution_target") != "local"
            or actual[key].get("risk_level") != "low"
            for key in expected
        )
    ):
        return False

    for capability_id in expected:
        runtime.register_builtin(
            PLUGIN_ID,
            capability_id,
            WorkspaceFilesAdapter(db_path, capability_id),
        )
    return True


LOCAL_TOOLS_PLUGIN_ID = "sovereign.local-tool-discovery"
LOCAL_TOOLS_CAPABILITIES = [{
    "capability_id": "local_tools.inventory",
    "version": "1",
    "execution_target": "local",
    "risk_level": "low",
    "contract": {
        "input": "empty_object",
        "description": "Discover installed local application candidates without launching or enabling them.",
        "read_only": True,
        "max_results": 250,
    },
}]


class LocalToolDiscoveryAdapter(PluginAdapter):
    """Trusted read-only adapter exposing the local inventory to approved agents."""

    execution_targets = frozenset({"local"})

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        if dict(payload):
            raise ValueError("local_tools.inventory accepts an empty object only.")
        context.check_cancelled()
        from .local_tool_discovery import discover_local_tools
        return discover_local_tools()


def register_builtin_local_tool_plugin(
    lifecycle: PluginLifecycleStore,
    runtime: PluginRuntime,
) -> bool:
    """Register the discovery plugin and its fixed, first-party adapter."""
    existing = lifecycle.get_registry_plugin(LOCAL_TOOLS_PLUGIN_ID)
    if existing is None:
        existing = lifecycle.register(
            plugin_id=LOCAL_TOOLS_PLUGIN_ID,
            name="Sovereign Local Tool Discovery",
            version="1.0.0",
            source_type="builtin",
            capabilities=LOCAL_TOOLS_CAPABILITIES,
            manifest={"publisher": "SovereignOS", "trust": "first_party",
                      "execution": "inventory_only"},
        )
    capability_id = "local_tools.inventory"
    actual = {item["capability_id"]: item for item in existing.get("capabilities", [])}
    expected = LOCAL_TOOLS_CAPABILITIES[0]
    if (
        existing.get("source_type") != "builtin"
        or existing.get("version") != "1.0.0"
        or set(actual) != {capability_id}
        or actual[capability_id].get("execution_target") != "local"
        or actual[capability_id].get("risk_level") != "low"
        or actual[capability_id].get("version") != expected["version"]
    ):
        return False
    runtime.register_builtin(
        LOCAL_TOOLS_PLUGIN_ID, capability_id, LocalToolDiscoveryAdapter()
    )
    return True


BROWSER_PLUGIN_ID = "sovereign.browser"
BROWSER_CAPABILITIES = [{
    "capability_id": "browser.open_url",
    "version": "1",
    "execution_target": "local",
    "risk_level": "medium",
    "contract": {
        "input": "object",
        "required": ["url"],
        "description": "Open one user-approved HTTP or HTTPS URL in the local default browser. Does not read pages, click controls, submit forms or access browser credentials.",
        "max_url_length": 2048,
        "human_approval_required": True,
    },
}]


class BrowserOpenUrlAdapter(PluginAdapter):
    """Open a validated web URL in the user's local default browser."""

    execution_targets = frozenset({"local"})

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        import webbrowser
        from urllib.parse import urlsplit

        if not isinstance(payload, dict) or set(payload) != {"url"}:
            raise ValueError("browser.open_url requires exactly one url field.")
        url = payload.get("url")
        if not isinstance(url, str) or not url or len(url) > 2048:
            raise ValueError("URL must be a non-empty string no longer than 2048 characters.")
        if url != url.strip() or "\\" in url or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url):
            raise ValueError("URL contains whitespace padding or control characters.")
        try:
            parsed = urlsplit(url)
            hostname = parsed.hostname
            # Accessing port also validates malformed port syntax.
            _ = parsed.port
        except ValueError as exc:
            raise ValueError("URL is malformed.") from exc
        if (
            parsed.scheme.casefold() not in {"http", "https"}
            or not hostname
            or parsed.username is not None
            or parsed.password is not None
        ):
            raise ValueError("Only credential-free HTTP and HTTPS URLs are permitted.")
        context.check_cancelled()
        opened = bool(webbrowser.open_new_tab(url))
        if not opened:
            raise RuntimeError("The operating system did not confirm that a browser opened the URL.")
        return {
            "status": "opened",
            "url": url,
            "browser": "system_default",
            "scope": "one user-approved URL",
            "page_access": False,
        }


PAINT_PLUGIN_ID = "sovereign.paint"
PAINT_CAPABILITIES = [{
    "capability_id": "paint.open_workspace_image",
    "version": "1",
    "execution_target": "local",
    "risk_level": "medium",
    "contract": {
        "input": "object",
        "required": ["path"],
        "description": "Open one verified BMP image inside the active workspace paint folder in Microsoft Paint. Does not overwrite or modify the original image.",
        "human_approval_required": True,
        "workspace_confined": True,
    },
}]


class PaintOpenWorkspaceImageAdapter(PluginAdapter):
    """Launch Microsoft Paint with one verified, workspace-owned BMP image."""

    execution_targets = frozenset({"local"})

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        if not isinstance(payload, dict) or set(payload) != {"path"}:
            raise ValueError("paint.open_workspace_image requires exactly one path field.")
        relative_path = payload.get("path")
        if not isinstance(relative_path, str) or not relative_path:
            raise ValueError("Choose a workspace-relative image path.")
        context.check_cancelled()
        from .api import open_latest_paint_image
        root = workspace_root(self.db_path, context.workspace_id)
        source = open_latest_paint_image(
            root, launch=False, relative_path=relative_path
        )
        source_path = root / source["path"]
        if source_path.is_symlink() or not source_path.is_file():
            raise ValueError("The selected workspace image changed during validation.")
        image_bytes = source_path.read_bytes()
        editable_name = (
            source_path.stem + "-edit-" + uuid4().hex[:10] + ".bmp"
        )
        editable_path = source_path.parent / editable_name
        # Exclusive creation prevents overwriting an existing file or following
        # a pre-existing symlink. The validated source is never opened for write.
        with editable_path.open("xb") as output:
            output.write(image_bytes)
        editable_relative = editable_path.relative_to(root).as_posix()
        result = open_latest_paint_image(
            root, launch=True, relative_path=editable_relative
        )
        return {
            **result,
            "status": "opened",
            "application": "Microsoft Paint",
            "source_path": source["path"],
            "editable_copy_path": editable_relative,
            "original_preserved": True,
            "scope": "active workspace paint folder only",
        }


def register_builtin_paint_plugin(
    lifecycle: PluginLifecycleStore,
    runtime: PluginRuntime,
    db_path: str | Path,
) -> bool:
    """Register the fixed Paint adapter; each desktop launch requires approval."""
    existing = lifecycle.get_registry_plugin(PAINT_PLUGIN_ID)
    if existing is None:
        existing = lifecycle.register(
            plugin_id=PAINT_PLUGIN_ID,
            name="Sovereign Paint",
            version="1.0.0",
            source_type="builtin",
            capabilities=PAINT_CAPABILITIES,
            manifest={"publisher": "SovereignOS", "trust": "first_party",
                      "execution": "approved_workspace_image_open"},
        )
    capability_id = "paint.open_workspace_image"
    actual = {item["capability_id"]: item for item in existing.get("capabilities", [])}
    expected = PAINT_CAPABILITIES[0]
    if (
        existing.get("source_type") != "builtin"
        or existing.get("version") != "1.0.0"
        or set(actual) != {capability_id}
        or actual[capability_id].get("execution_target") != "local"
        or actual[capability_id].get("risk_level") != "medium"
        or actual[capability_id].get("version") != expected["version"]
    ):
        return False
    runtime.register_builtin(
        PAINT_PLUGIN_ID, capability_id, PaintOpenWorkspaceImageAdapter(db_path)
    )
    return True


def register_builtin_browser_plugin(
    lifecycle: PluginLifecycleStore,
    runtime: PluginRuntime,
) -> bool:
    """Register the fixed browser URL opener; every launch requires approval."""
    existing = lifecycle.get_registry_plugin(BROWSER_PLUGIN_ID)
    if existing is None:
        existing = lifecycle.register(
            plugin_id=BROWSER_PLUGIN_ID,
            name="Sovereign Browser",
            version="1.0.0",
            source_type="builtin",
            capabilities=BROWSER_CAPABILITIES,
            manifest={"publisher": "SovereignOS", "trust": "first_party",
                      "execution": "approved_url_opening"},
        )
    capability_id = "browser.open_url"
    actual = {item["capability_id"]: item for item in existing.get("capabilities", [])}
    expected = BROWSER_CAPABILITIES[0]
    if (
        existing.get("source_type") != "builtin"
        or existing.get("version") != "1.0.0"
        or set(actual) != {capability_id}
        or actual[capability_id].get("execution_target") != "local"
        or actual[capability_id].get("risk_level") != "medium"
        or actual[capability_id].get("version") != expected["version"]
    ):
        return False
    runtime.register_builtin(BROWSER_PLUGIN_ID, capability_id, BrowserOpenUrlAdapter())
    return True


DOCUMENTS_PLUGIN_ID = "sovereign.documents"
DOCUMENTS_CAPABILITIES = [{
    "capability_id": "documents.open_workspace_odt",
    "version": "1",
    "execution_target": "local",
    "risk_level": "medium",
    "contract": {
        "input": "object",
        "required": ["path"],
        "description": "Open one integrity-checked ODT document inside the active workspace in LibreOffice. Does not grant the editor access to other workspace files.",
        "human_approval_required": True,
        "workspace_confined": True,
    },
}]


class OpenWorkspaceOdtAdapter(PluginAdapter):
    """Open one verified workspace-owned ODT in LibreOffice."""

    execution_targets = frozenset({"local"})

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        if not isinstance(payload, dict) or set(payload) != {"path"}:
            raise ValueError("documents.open_workspace_odt requires exactly one path field.")
        relative_path = payload.get("path")
        if not isinstance(relative_path, str) or not relative_path:
            raise ValueError("Choose a workspace-relative ODT document path.")
        context.check_cancelled()
        from .api import open_workspace_document
        root = workspace_root(self.db_path, context.workspace_id)
        result = open_workspace_document(root, relative_path, launch=True)
        return {
            **result,
            "status": "opened",
            "application": "LibreOffice Writer",
            "scope": "one integrity-checked ODT in the active workspace",
            "workspace_file_access_granted": False,
        }


def register_builtin_documents_plugin(
    lifecycle: PluginLifecycleStore,
    runtime: PluginRuntime,
    db_path: str | Path,
) -> bool:
    """Register the fixed ODT opener; every document launch requires approval."""
    existing = lifecycle.get_registry_plugin(DOCUMENTS_PLUGIN_ID)
    if existing is None:
        existing = lifecycle.register(
            plugin_id=DOCUMENTS_PLUGIN_ID,
            name="Sovereign Documents",
            version="1.0.0",
            source_type="builtin",
            capabilities=DOCUMENTS_CAPABILITIES,
            manifest={"publisher": "SovereignOS", "trust": "first_party",
                      "execution": "approved_single_odt_open"},
        )
    capability_id = "documents.open_workspace_odt"
    actual = {item["capability_id"]: item for item in existing.get("capabilities", [])}
    expected = DOCUMENTS_CAPABILITIES[0]
    if (
        existing.get("source_type") != "builtin"
        or existing.get("version") != "1.0.0"
        or set(actual) != {capability_id}
        or actual[capability_id].get("execution_target") != "local"
        or actual[capability_id].get("risk_level") != "medium"
        or actual[capability_id].get("version") != expected["version"]
    ):
        return False
    runtime.register_builtin(
        DOCUMENTS_PLUGIN_ID, capability_id, OpenWorkspaceOdtAdapter(db_path)
    )
    return True
