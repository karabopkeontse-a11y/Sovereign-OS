"""Tests for role-driven workspace capability provisioning."""
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from sovereign_core.workspaces import WorkspaceService
from sovereign_core.workspace_capabilities import CAPABILITY_PACKS
from sovereign_core.api import _workspace_operating_context


class WorkspaceCapabilityProvisioningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.service = WorkspaceService(Path(self.temp.name) / "sovereign.sqlite3")

    def tearDown(self):
        self.temp.cleanup()

    def test_every_specialist_role_includes_native_workspace_knowledge(self):
        for role, capabilities in CAPABILITY_PACKS.items():
            with self.subTest(role=role):
                by_id = {item["id"]: item for item in capabilities}
                self.assertIn("knowledge_base", by_id)
                self.assertEqual(by_id["knowledge_base"]["provisioning"], "core_workflow")
        creative = {item["id"]: item for item in CAPABILITY_PACKS["creative"]}
        self.assertEqual(creative["creative_assets"]["provisioning"], "core_workflow")

    def test_sales_role_overdelivers_complete_customer_to_cashflow_workflows(self):
        workspace = self.service.create_workspace(
            "Sales", "Find clients and grow revenue"
        )
        profile = self.service.capability_profile(workspace.id)
        ids = {item["id"] for item in profile["capabilities"]}
        self.assertEqual(profile["role"], "sales")
        self.assertTrue({
            "prospect_research", "lead_pipeline", "proposal_builder",
            "followup_management", "customer_onboarding", "payments_checkout",
            "revenue_reporting", "outbound_messaging", "task_management",
        }.issubset(ids))
        self.assertIn("proposal_to_payment", profile["workflows"])
        self.assertIn("verified_payment_before_fulfilment", profile["safeguards"])

    def test_engineering_role_includes_verified_release_and_recovery(self):
        workspace = self.service.create_workspace(
            "Engineering", "Build and ship production software"
        )
        profile = self.service.capability_profile(workspace.id)
        ids = {item["id"] for item in profile["capabilities"]}
        self.assertEqual(profile["role"], "engineering")
        self.assertIn("automated_testing", ids)
        self.assertIn("release_packaging", ids)
        self.assertIn("incident_to_recovery", profile["workflows"])
        self.assertIn("no_unapproved_production_deployments", profile["safeguards"])

    def test_role_prompt_can_supply_intent_beyond_workspace_name(self):
        workspace = self.service.create_workspace(
            "Project Alpha", "A team workspace",
            role_prompt="Operate as a customer support and client success centre",
        )
        self.assertEqual(self.service.capability_profile(workspace.id)["role"], "support")

    def test_plugin_requirements_and_approval_gates_are_not_misrepresented_as_enabled(self):
        workspace = self.service.create_workspace("Marketing", "Run campaigns")
        profile = self.service.capability_profile(workspace.id)
        states = {item["id"]: item["provisioning"] for item in profile["capabilities"]}
        self.assertEqual(states["paid_campaigns"], "approval_gated")
        self.assertEqual(states["campaign_analytics"], "plugin_required")

    def test_profile_persists_across_service_restart_and_is_workspace_scoped(self):
        sales = self.service.create_workspace("Sales", "Sell services")
        research = self.service.create_workspace("Research", "Investigate opportunities")
        saved = self.service.capability_profile(sales.id)
        reopened = WorkspaceService(Path(self.temp.name) / "sovereign.sqlite3")
        self.assertEqual(reopened.capability_profile(sales.id), saved)
        self.assertEqual(reopened.capability_profile(research.id)["role"], "research")
        self.assertNotEqual(
            reopened.capability_profile(sales.id)["capabilities"],
            reopened.capability_profile(research.id)["capabilities"],
        )

    def test_commercial_workspace_receives_complementary_sales_and_marketing_packs(self):
        workspace = self.service.create_workspace(
            "Hustle Pack BW",
            "Business tools, startup packs, document creation and marketing resources",
        )
        profile = self.service.capability_profile(workspace.id)
        ids = {item["id"] for item in profile["capabilities"]}
        self.assertEqual(profile["role"], "marketing")
        self.assertIn("sales", profile["secondary_roles"])
        self.assertTrue({
            "campaign_planning", "lead_pipeline", "proposal_builder",
            "payments_checkout", "revenue_reporting",
        }.issubset(ids))
        self.assertIn("proposal_to_payment", profile["workflows"])
        self.assertIn("campaign_measurement", profile["workflows"])

    def test_default_sovereign_workspaces_receive_intended_operating_roles(self):
        self.service.ensure_default_workspaces()
        roles = {
            workspace.name: self.service.capability_profile(workspace.id)["role"]
            for workspace in self.service.list_workspaces()
        }
        self.assertEqual(roles["Nikolai Creative Studio"], "creative")
        self.assertEqual(roles["Yard Truths"], "creative")
        self.assertEqual(roles["SmartFlow BW"], "engineering")
        self.assertEqual(roles["Opportunity Finder"], "research")
        self.assertEqual(roles["Social Lead Hunter"], "research")
        self.assertEqual(roles["Hustle Pack BW"], "marketing")
        self.assertEqual(roles["SovereignOS"], "engineering")

    def test_role_prompt_and_capability_blueprint_are_injected_into_model_context(self):
        workspace = self.service.create_workspace(
            "Client Success", "Serve local and international customers",
            role_prompt="Own customer onboarding, retention and revenue recovery.",
        )
        context = _workspace_operating_context(self.service, workspace)
        self.assertIn("Workspace operating role: support", context)
        self.assertIn("Own customer onboarding, retention and revenue recovery.", context)
        self.assertIn("Case ownership, escalation and resolution", context)
        self.assertIn("case_to_resolution", context)
        self.assertIn("plugin-required capabilities as unavailable", context)

    def test_workspace_rename_preserves_role_brief_and_updates_profile_identity(self):
        workspace = self.service.create_workspace(
            "Client Workspace", "Serve customers",
            role_prompt="Operate as a customer support and client success centre",
        )
        original_id = workspace.id
        renamed = self.service.update_workspace(
            workspace.id, "Customer Operations", "Serve customers internationally"
        )
        profile = self.service.capability_profile(renamed.id)
        self.assertEqual(renamed.id, original_id)
        self.assertEqual(profile["workspace_name"], "Customer Operations")
        self.assertEqual(
            profile["role_prompt"],
            "Operate as a customer support and client success centre",
        )
        self.assertEqual(profile["role"], "support")

    def test_explicit_empty_role_brief_clears_saved_brief(self):
        workspace = self.service.create_workspace(
            "Client Workspace", "Serve customers",
            role_prompt="Operate as a customer support and client success centre",
        )
        self.service.update_workspace(
            workspace.id, "Customer Operations", "Serve customers", role_prompt=""
        )
        profile = self.service.capability_profile(workspace.id)
        self.assertEqual(profile["role_prompt"], "")
        self.assertEqual(profile["role"], "operations")

    def test_archiving_and_restoring_keeps_workspace_capability_profile(self):
        workspace = self.service.create_workspace(
            "Research Desk", "Investigate opportunities",
            role_prompt="Operate as a research and evidence verification team",
        )
        # The store requires at least one active workspace to remain.
        self.service.create_workspace("General", "Personal assistant workspace")
        original_profile = self.service.capability_profile(workspace.id)

        self.service.archive_workspace(workspace.id)
        self.assertNotIn(workspace.id, {item.id for item in self.service.list_workspaces()})
        self.assertIn(workspace.id, {item["id"] for item in self.service.list_archived_workspaces()})

        restored = self.service.restore_workspace(workspace.id)
        self.assertEqual(restored.id, workspace.id)
        self.assertEqual(self.service.capability_profile(restored.id), original_profile)

    def test_metadata_edit_does_not_silently_reprovision_missing_or_corrupt_profile(self):
        workspace = self.service.create_workspace("Policy Integrity", "Preserve owner policy")
        with self.service.capabilities._connect() as db:
            db.execute(
                "UPDATE workspace_capability_profiles SET profile_json=? WHERE workspace_id=?",
                ("{invalid-json", workspace.id),
            )
        updated = self.service.update_workspace(
            workspace.id, "Policy Integrity Renamed", "Preserve owner policy"
        )
        self.assertEqual(updated.name, "Policy Integrity Renamed")
        self.assertIsNone(self.service.capabilities.get(workspace.id))

        # An explicit role brief is an intentional owner-directed reprovision.
        self.service.update_workspace(
            workspace.id, "Policy Integrity Renamed", "Preserve owner policy",
            role_prompt="Operate as a security engineering team",
        )
        repaired = self.service.capabilities.get(workspace.id)
        self.assertIsNotNone(repaired)
        self.assertEqual(repaired["role"], "security")

    def test_corrupt_or_non_object_persisted_profiles_fail_closed(self):
        workspace = self.service.create_workspace("Corrupt Profile", "Test policy integrity")
        with self.service.capabilities._connect() as db:
            db.execute(
                "UPDATE workspace_capability_profiles SET profile_json=? WHERE workspace_id=?",
                ("{invalid-json", workspace.id),
            )
        self.assertIsNone(self.service.capabilities.get(workspace.id))

        with self.service.capabilities._connect() as db:
            db.execute(
                "UPDATE workspace_capability_profiles SET profile_json=? WHERE workspace_id=?",
                ('{"capabilities":"not-a-list","workflows":[],"safeguards":[]}', workspace.id),
            )
        self.assertIsNone(self.service.capabilities.get(workspace.id))

        with self.service.capabilities._connect() as db:
            db.execute(
                "UPDATE workspace_capability_profiles SET profile_json=? WHERE workspace_id=?",
                ("[]", workspace.id),
            )
        self.assertIsNone(self.service.capabilities.get(workspace.id))

    def test_general_workspace_receives_core_capabilities(self):
        workspace = self.service.create_workspace("Personal", "Everyday planning")
        profile = self.service.capability_profile(workspace.id)
        self.assertEqual(profile["role"], "general")
        self.assertGreaterEqual(profile["provisioning_summary"]["core_workflow"], 5)


if __name__ == "__main__":
    unittest.main()
