import tempfile
import unittest
from pathlib import Path

from sovereign_core.store import TaskStore


class CollaborationCloudConsentStoreTests(unittest.TestCase):
    def test_cloud_consent_is_durable_and_bound_to_idempotency_key(self):
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "consent.sqlite3"
            store = TaskStore(db_path)
            workspace = store.create_workspace("Consent Test", "Test durable cloud consent")
            leader = store.create_agent_identity(
                workspace.id, "leader", "Sovereign Lead"
            )
            run = store.create_agent_collaboration_run_with_discussion(
                workspace_id=workspace.id,
                leader_agent_id=leader["id"],
                task="Prepare a detailed project review",
                specialist_ids=["specialist-0", "specialist-1"],
                max_agents=2,
                request_key="cloud-consent-durable",
                allow_cloud_processing=True,
            )
            self.assertTrue(run["allow_cloud_processing"])
            reopened = TaskStore(db_path)
            saved = reopened.get_agent_collaboration_run(workspace.id, run["id"])
            self.assertTrue(saved["allow_cloud_processing"])
            self.assertEqual(saved["specialist_ids"], ["specialist-0", "specialist-1"])
            with self.assertRaisesRegex(ValueError, "different mission"):
                reopened.create_agent_collaboration_run_with_discussion(
                    workspace_id=workspace.id,
                    leader_agent_id=leader["id"],
                    task="Prepare a detailed project review",
                    specialist_ids=["specialist-0", "specialist-1"],
                    max_agents=2,
                    request_key="cloud-consent-durable",
                    allow_cloud_processing=False,
                )

    def test_cloud_processing_defaults_to_local_only(self):
        with tempfile.TemporaryDirectory() as directory:
            store = TaskStore(Path(directory) / "local-only.sqlite3")
            workspace = store.create_workspace("Local Test", "Local-only by default")
            leader = store.create_agent_identity(
                workspace.id, "leader", "Sovereign Lead"
            )
            run = store.create_agent_collaboration_run_with_discussion(
                workspace_id=workspace.id,
                leader_agent_id=leader["id"],
                task="Prepare a local-only project review",
                specialist_ids=["specialist-0", "specialist-1"],
                max_agents=2,
                request_key="local-only-default",
            )
            self.assertFalse(run["allow_cloud_processing"])


if __name__ == "__main__":
    unittest.main()
