"""Regression tests for workspace capability to registered-tool enforcement."""
import json
import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path

from sovereign_core.agent_execution import AgentStepExecutionError, execute_registered_step
from sovereign_core.agent_tools import TOOLS
from sovereign_core.capability_tool_registry import (
    TOOL_CAPABILITY_REQUIREMENTS, available_tools_for_workspace,
    capability_tool_availability, required_capability_for_tool,
)
from sovereign_core.store import TaskStore
from sovereign_core.workspace_capabilities import WorkspaceCapabilityStore, build_capability_profile


class CapabilityToolRegistryTests(unittest.TestCase):
    def test_registered_tools_have_explicit_capability_requirements(self):
        self.assertEqual(set(TOOL_CAPABILITY_REQUIREMENTS), set(TOOLS))
        self.assertEqual(required_capability_for_tool("workspace.list_files"), "knowledge_base")
        self.assertEqual(required_capability_for_tool("mailbox.search_inbox"), "connected_mailbox_read")
        self.assertEqual(required_capability_for_tool("browser.read_public_page"), "public_web_research")
        self.assertIsNone(required_capability_for_tool("shell.execute"))

    def test_native_creative_tools_are_core_workflows_not_plugin_dependencies(self):
        profile = build_capability_profile("General", "General workspace")
        creative = next(item for item in profile["capabilities"] if item["id"] == "creative_assets")
        self.assertEqual(creative["provisioning"], "core_workflow")
        self.assertTrue(capability_tool_availability(profile, "workspace.draw_illustration")[0])
        self.assertTrue(capability_tool_availability(profile, "workspace.pencil_sketch")[0])

    def test_duplicate_capability_entries_fail_closed(self):
        profile = build_capability_profile("General", "General workspace")
        knowledge = next(
            item for item in profile["capabilities"] if item["id"] == "knowledge_base"
        )
        profile["capabilities"].append(dict(knowledge, provisioning="core_workflow"))
        allowed, reason, capability_id = capability_tool_availability(
            profile, "workspace.list_files"
        )
        self.assertFalse(allowed)
        self.assertIn("duplicated", reason)
        self.assertEqual(capability_id, "knowledge_base")

    def test_missing_capability_is_denied_but_plugin_requirement_is_not_a_grant(self):
        profile = build_capability_profile("General", "General workspace")
        profile["capabilities"] = [
            item for item in profile["capabilities"]
            if item["id"] != "knowledge_base"
        ]
        allowed, reason, capability_id = capability_tool_availability(profile, "workspace.list_files")
        self.assertFalse(allowed)
        self.assertTrue("not provisioned" in reason or "missing or duplicated" in reason)
        self.assertEqual(capability_id, "knowledge_base")

        allowed, reason, capability_id = capability_tool_availability(
            profile, "mailbox.search_inbox"
        )
        self.assertTrue(allowed)
        self.assertEqual(capability_id, "connected_mailbox_read")

    def test_planner_allowlist_requires_capability_and_separate_workspace_grant(self):
        profile = build_capability_profile("General", "General workspace")
        grant_set = {"workspace.list_files", "mailbox.search_inbox"}
        allowed = available_tools_for_workspace(
            profile,
            ["workspace.list_files", "mailbox.search_inbox", "browser.read_public_page", "shell.execute"],
            lambda name: name in grant_set,
        )
        self.assertEqual(allowed, ["workspace.list_files", "mailbox.search_inbox"])
        grant_set.clear()
        self.assertEqual(
            available_tools_for_workspace(profile, ["workspace.list_files"], lambda _name: False),
            [],
        )

    def test_dispatch_rechecks_profile_before_executing_registered_tool(self):
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "capability.sqlite3"
            store = TaskStore(db_path)
            workspace = store.create_workspace("General", "General workspace")
            problem = store.create_problem(workspace.id, "Read files", "List workspace files")
            store.set_problem_status(problem.id, "diagnosing")
            store.set_problem_status(problem.id, "planned")
            step = store.add_plan_step(problem.id, 1, "List workspace files", "read_only")
            store.add_step_spec(step.id, "workspace.list_files", json.dumps({}), "List is returned.")

            profiles = WorkspaceCapabilityStore(db_path)
            profiles.provision(workspace.id, workspace.name, workspace.purpose or "")
            profile = profiles.get(workspace.id)
            profile["capabilities"] = [
                item for item in profile["capabilities"]
                if item["id"] != "knowledge_base"
            ]
            with closing(sqlite3.connect(db_path)) as db:
                try:
                    db.execute(
                        "UPDATE workspace_capability_profiles SET profile_json=? WHERE workspace_id=?",
                        (json.dumps(profile), workspace.id),
                    )
                    db.commit()
                except Exception:
                    db.rollback()
                    raise

            with self.assertRaises(AgentStepExecutionError) as raised:
                execute_registered_step(store, db_path, workspace.id, problem.id, step.id)
            self.assertEqual(raised.exception.status_code, 403)
            self.assertIn("knowledge_base", raised.exception.detail)
            self.assertEqual(store.get_step(step.id).status, "planned")


if __name__ == "__main__":
    unittest.main()
