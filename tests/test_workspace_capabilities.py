"""Workspace action-centre and specialist prompt contract tests."""
import unittest

from sovereign_core.specialists import specialist_prompt
from sovereign_core.workspace_capabilities import get_workspace_capabilities


class WorkspaceCapabilityProfileTests(unittest.TestCase):
    WORKSPACES = (
        "General",
        "Nikolai Creative Studio",
        "Yard Truths",
        "SmartFlow BW",
        "Opportunity Finder",
        "Social Lead Hunter",
        "Hustle Pack BW",
        "SovereignOS",
    )

    def test_every_workspace_has_distinct_action_centre_and_guided_workflows(self):
        profiles = {
            name: get_workspace_capabilities(name, "test purpose")
            for name in self.WORKSPACES
        }
        self.assertEqual(set(profiles), set(self.WORKSPACES))
        for name, profile in profiles.items():
            with self.subTest(workspace=name):
                self.assertEqual(profile["workspace_name"], name)
                self.assertGreaterEqual(len(profile["capabilities"]), 4)
                self.assertGreaterEqual(len(profile["tool_families"]), 3)
                self.assertGreaterEqual(len(profile["actions"]), 4)
                self.assertEqual(
                    {action["mode"] for action in profile["actions"]},
                    {"chat", "mission"},
                )
                self.assertTrue(all(action["prompt"].strip() for action in profile["actions"]))
                mission_prompts = [
                    action["prompt"] for action in profile["actions"]
                    if action["mode"] == "mission"
                ]
                self.assertTrue(mission_prompts)
                self.assertTrue(all("workspace.create_document" in prompt for prompt in mission_prompts))
                self.assertIn("approval_required", profile["execution_contract"]["external_side_effects"])
                self.assertEqual(
                    profile["execution_contract"]["scope"],
                    "active_workspace_only",
                )
                self.assertEqual(
                    profile["execution_contract"]["external_side_effects"],
                    "approval_required",
                )
        sovereign = profiles["SovereignOS"]
        self.assertTrue(any("Python syntax" in item for item in sovereign["capabilities"]))
        self.assertTrue(any("unittest execution" in item for item in sovereign["tool_families"]))
        directives = {item["assistant_directive"] for item in profiles.values()}
        self.assertEqual(len(directives), len(self.WORKSPACES))
        tool_maps = {tuple(item["tool_families"]) for item in profiles.values()}
        self.assertEqual(len(tool_maps), len(self.WORKSPACES))

    def test_yard_truths_uses_ncs_publishing_destination_without_separate_facebook_page(self):
        profile = get_workspace_capabilities("Yard Truths")
        tool_families = " ".join(profile["tool_families"])
        action_prompts = " ".join(action["prompt"] for action in profile["actions"])
        self.assertIn("Nikolai Creative Studio Blogger setup", tool_families)
        self.assertIn("Nikolai Creative Studio Page", tool_families)
        self.assertIn("no separate Yard Truths Page exists", tool_families)
        self.assertIn("there is no separate Yard Truths Facebook Page", action_prompts)
        self.assertIn("official Yard Truths logo", action_prompts)

    def test_profile_data_is_defensively_copied(self):
        first = get_workspace_capabilities("Yard Truths")
        first["actions"][0]["prompt"] = "tampered"
        second = get_workspace_capabilities("Yard Truths")
        self.assertNotEqual(second["actions"][0]["prompt"], "tampered")

    def test_unknown_workspace_uses_project_neutral_general_profile(self):
        profile = get_workspace_capabilities("My New Workspace", "My own work")
        self.assertEqual(profile["workspace_name"], "My New Workspace")
        self.assertIn("project-neutral", profile["assistant_directive"])
        self.assertEqual(profile["summary"], "My own work")

    def test_specialist_prompt_includes_workspace_operating_rules(self):
        specialist = {
            "title": "Researcher",
            "mission": "Investigate evidence and uncertainty.",
        }
        yard_prompt = specialist_prompt(specialist, "Yard Truths")
        opportunity_prompt = specialist_prompt(specialist, "Opportunity Finder")
        self.assertIn("right of reply", yard_prompt)
        self.assertIn("never invent sources", yard_prompt.lower())
        self.assertIn("never invent demand", opportunity_prompt)
        self.assertNotEqual(yard_prompt, opportunity_prompt)


if __name__ == "__main__":
    unittest.main()
