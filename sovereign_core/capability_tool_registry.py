"""Authoritative mapping between workspace capabilities and registered agent tools."""
from __future__ import annotations
from typing import Any, Callable, Iterable

TOOL_CAPABILITY_REQUIREMENTS: dict[str, str] = {
    "workspace.list_files": "knowledge_base",
    "workspace.search_files": "knowledge_base",
    "workspace.read_file": "knowledge_base",
    "workspace.create_note": "knowledge_base",
    "workspace.create_document": "knowledge_base",
    "workspace.update_note": "knowledge_base",
    "workspace.delete_note": "knowledge_base",
    "workspace.draw_illustration": "creative_assets",
    "workspace.pencil_sketch": "creative_assets",
    "mailbox.search_inbox": "connected_mailbox_read",
    "mailbox.read_message": "connected_mailbox_read",
    "browser.read_public_page": "public_web_research",
}

def required_capability_for_tool(tool_name: str) -> str | None:
    return TOOL_CAPABILITY_REQUIREMENTS.get(tool_name)

def capability_tool_availability(
    profile: dict[str, Any] | None, tool_name: str
) -> tuple[bool, str, str | None]:
    """Check profile membership; plugin grants and approvals remain separate."""
    capability_id = required_capability_for_tool(tool_name)
    if capability_id is None:
        return False, "No workspace capability is registered for this tool.", None
    if not isinstance(profile, dict):
        return False, "This workspace has no provisioned capability profile.", capability_id
    capabilities = profile.get("capabilities", [])
    if not isinstance(capabilities, list):
        return False, "The workspace capability profile is invalid.", capability_id
    matching = [
        item for item in capabilities
        if isinstance(item, dict) and item.get("id") == capability_id
    ]
    if len(matching) != 1:
        return False, "The required workspace capability is missing or duplicated: " + capability_id, capability_id
    capability = matching[0]
    provisioning = capability.get("provisioning")
    if provisioning == "approval_gated":
        return False, "This capability requires a separate explicit capability approval: " + capability_id, capability_id
    if provisioning not in {"core_workflow", "plugin_required"}:
        return False, "The workspace capability has an unsupported provisioning state.", capability_id
    return True, "", capability_id


def available_tools_for_workspace(
    profile: dict[str, Any] | None,
    registered_tool_names: Iterable[str],
    grant_checker: Callable[[str], bool],
) -> list[str]:
    """Return only registered tools provisioned and independently granted here."""
    available: list[str] = []
    for tool_name in registered_tool_names:
        provisioned, _reason, _capability_id = capability_tool_availability(profile, tool_name)
        if provisioned and grant_checker(tool_name):
            available.append(tool_name)
    return available
