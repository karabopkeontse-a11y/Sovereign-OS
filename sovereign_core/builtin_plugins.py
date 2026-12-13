"""First-party, least-privilege adapters shipped with SovereignOS.

Only fixed application code is registered here. Registry metadata never selects
Python modules or imports third-party packages.
"""
from __future__ import annotations

from pathlib import Path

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

    expected = {
        item["capability_id"]: item for item in CAPABILITIES
    }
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
