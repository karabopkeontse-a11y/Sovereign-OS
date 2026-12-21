import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

from sovereign_core.plugin_lifecycle import PluginLifecycleStore
from sovereign_core.plugin_runtime import PluginRuntime
from sovereign_core.publishing_integrations import (
    PLUGIN_ID, PublishingService, PublishingSecurityError,
    register_builtin_publishing_plugin,
)
from sovereign_core.workspaces import WorkspaceService


class FakeVault:
    def __init__(self):
        self.values = {}

    def put(self, workspace_id, provider, value):
        self.values[(workspace_id, provider)] = dict(value)

    def get(self, workspace_id, provider):
        value = self.values.get((workspace_id, provider))
        return dict(value) if value else None

    def delete(self, workspace_id, provider):
        self.values.pop((workspace_id, provider), None)


class PublishingIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "publishing.sqlite3"
        self.workspaces = WorkspaceService(self.db_path)
        self.workspaces.ensure_default_workspaces()
        self.lifecycle = PluginLifecycleStore(self.db_path)
        self.yard = next(w for w in self.workspaces.list_workspaces() if w.name == "Yard Truths")
        self.ncs = next(w for w in self.workspaces.list_workspaces() if w.name == "Nikolai Creative Studio")
        self.vault = FakeVault()
        self.service = PublishingService(self.lifecycle, self.vault)
        self.runtime = PluginRuntime(self.lifecycle, approval_checker=lambda context, payload: True)
        register_builtin_publishing_plugin(self.lifecycle, self.runtime, self.service)

    def tearDown(self):
        self.temp.cleanup()

    def _grant(self, workspace_id, capability):
        self.lifecycle.set_permission(workspace_id, PLUGIN_ID, capability, True)
        self.lifecycle.set_enabled(workspace_id, PLUGIN_ID, True)

    def test_wordpress_connection_keeps_password_out_of_plugin_config(self):
        identity = {"id": 7, "name": "Yard Editor"}
        with patch("sovereign_core.publishing_integrations._validate_public_site",
                   return_value="https://yard.example"), patch(
            "sovereign_core.publishing_integrations._json_request",
            return_value=identity,
        ):
            result = self.service.connect_wordpress(
                self.yard.id, "https://yard.example", "editor", "app-password-123456"
            )
        self.assertTrue(result["connected"])
        config = self.lifecycle.get_workspace_plugin_config(self.yard.id, PLUGIN_ID)
        self.assertEqual(config["wordpress"]["site_url"], "https://yard.example")
        self.assertNotIn("app_password", str(config))
        self.assertEqual(self.vault.get(self.yard.id, "wordpress")["app_password"],
                         "app-password-123456")
        self.assertIsNone(self.vault.get(self.ncs.id, "wordpress"))

    def test_wordpress_publish_requires_workspace_grant_and_verifies_remote_post(self):
        with patch("sovereign_core.publishing_integrations._validate_public_site",
                   return_value="https://yard.example"), patch(
            "sovereign_core.publishing_integrations._json_request",
            return_value={"id": 7, "name": "Yard Editor"},
        ):
            self.service.connect_wordpress(
                self.yard.id, "https://yard.example", "editor", "app-password-123456"
            )
        self._grant(self.yard.id, "publishing.post.publish")
        context = SimpleNamespace(workspace_id=self.yard.id,
                                  capability_id="publishing.post.publish",
                                  check_cancelled=lambda: None)
        with patch("sovereign_core.publishing_integrations._json_request",
                   return_value={"id": 101, "link": "https://yard.example/story", "status": "publish"}) as request:
            result = self.runtime.invoke(
                self.yard.id, PLUGIN_ID, "publishing.post.publish",
                {"provider": "wordpress", "title": "Verified story", "content": "Article body"},
            )
        self.assertTrue(result["verified"])
        self.assertEqual(result["post_id"], 101)
        self.assertEqual(result["status"], "publish")
        self.assertEqual(request.call_args.kwargs["payload"]["status"], "publish")

    def test_wordpress_draft_never_claims_published(self):
        with patch("sovereign_core.publishing_integrations._validate_public_site",
                   return_value="https://yard.example"), patch(
            "sovereign_core.publishing_integrations._json_request",
            return_value={"id": 7, "name": "Yard Editor"},
        ):
            self.service.connect_wordpress(
                self.yard.id, "https://yard.example", "editor", "app-password-123456"
            )
        self._grant(self.yard.id, "publishing.post.create_draft")
        with patch("sovereign_core.publishing_integrations._json_request",
                   return_value={"id": 102, "link": "https://yard.example/?p=102", "status": "draft"}) as request:
            result = self.runtime.invoke(
                self.yard.id, PLUGIN_ID, "publishing.post.create_draft",
                {"provider": "wordpress", "title": "Pending review", "content": "Draft body"},
            )
        self.assertEqual(result["status"], "draft")
        self.assertEqual(request.call_args.kwargs["payload"]["status"], "draft")

    def test_facebook_requires_page_identity_and_refuses_fake_private_draft(self):
        with patch("sovereign_core.publishing_integrations._json_request",
                   return_value={"id": "123456789", "name": "Yard Truths"}):
            result = self.service.connect_facebook(
                self.yard.id, "123456789", "x" * 40, "v24.0"
            )
        self.assertEqual(result["page_name"], "Yard Truths")
        context = SimpleNamespace(workspace_id=self.yard.id,
                                  capability_id="publishing.post.create_draft",
                                  check_cancelled=lambda: None)
        result = self.service.execute(context, {
            "provider": "facebook", "title": "Title", "content": "Text"
        })
        self.assertTrue(result["verified"])
        self.assertTrue(result["local_only"])
        self.assertEqual(result["status"], "draft")
        self.assertTrue((Path(self.temp.name) / "agent_workspace" / self.yard.id / result["path"]).is_file())

    def test_facebook_publish_uses_page_token_and_verifies_post_id(self):
        self.service.connect_facebook = lambda *args, **kwargs: (
            self.vault.put(self.yard.id, "facebook", {"page_access_token": "x" * 40})
            or self.lifecycle.install(self.yard.id, PLUGIN_ID)
            or {"connected": True}
        )
        self.service.connect_facebook(self.yard.id, "123456789", "x" * 40)
        self.lifecycle.update_config(self.yard.id, PLUGIN_ID, {
            "facebook": {"page_id": "123456789", "page_name": "Yard Truths", "graph_version": "v24.0"}
        })
        self._grant(self.yard.id, "publishing.post.publish")
        context = SimpleNamespace(workspace_id=self.yard.id,
                                  capability_id="publishing.post.publish",
                                  check_cancelled=lambda: None)
        with patch("sovereign_core.publishing_integrations.build_opener") as opener:
            class FakeResponse:
                def read(self, _limit):
                    return b'{"id":"123456789_555"}'
                def __enter__(self):
                    return self
                def __exit__(self, *args):
                    return False
            opener.return_value.open.return_value = FakeResponse()
            result = self.runtime.invoke(
                self.yard.id, PLUGIN_ID, "publishing.post.publish",
                {"provider": "facebook", "title": "Title", "content": "Approved Page post"},
            )
        self.assertTrue(result["verified"])
        self.assertEqual(result["post_id"], "123456789_555")

    def test_wordpress_featured_image_is_workspace_confined_and_attached(self):
        from sovereign_core.agent_tools import workspace_root
        root = workspace_root(self.db_path, self.yard.id)
        image = root / "media" / "cover.png"
        image.parent.mkdir(parents=True)
        image.write_bytes(b"\x89PNG\r\n\x1a\n" + b"test-data")
        payload = {
            "provider": "wordpress", "title": "Article with image",
            "content": "Article body", "featured_image_path": "media/cover.png",
        }
        self.service._validate_post("publishing.post.create_draft", payload)
        with patch.object(self.service, "_upload_wordpress_media",
                          return_value={"id": 88, "url": "https://yard.example/media/cover.png"}), patch(
            "sovereign_core.publishing_integrations._json_request",
            return_value={"id": 103, "link": "https://yard.example/story", "status": "draft"},
        ) as request:
            result = self.service._wordpress(
                self.yard.id,
                {"username": "editor", "app_password": "app-password-123456"},
                {"site_url": "https://yard.example"},
                "publishing.post.create_draft", payload,
            )
        self.assertEqual(result["featured_media_id"], 88)
        self.assertEqual(request.call_args.kwargs["payload"]["featured_media"], 88)
        for invalid in ("../outside.png", r"media\\cover.png", "/absolute.png"):
            with self.subTest(path=invalid):
                with self.assertRaises(ValueError):
                    self.service._validate_post("publishing.post.create_draft", {
                        **payload, "featured_image_path": invalid,
                    })

    def test_post_validator_rejects_unsupported_providers_and_unzoned_schedule(self):
        with self.assertRaisesRegex(ValueError, "Choose one connected"):
            self.service._validate_post("publishing.post.publish", {
                "provider": "instagram", "title": "Title", "content": "Body"
            })
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            self.service._validate_post("publishing.post.schedule", {
                "provider": "wordpress", "title": "Title", "content": "Body",
                "scheduled_at": "2027-01-01T09:00:00"
            })

    def test_disconnect_revokes_grants_and_disables_plugin(self):
        self.vault.put(self.yard.id, "wordpress", {"username": "editor", "app_password": "secret"})
        self.lifecycle.install(self.yard.id, PLUGIN_ID)
        self.lifecycle.set_permission(self.yard.id, PLUGIN_ID, "publishing.post.publish", True)
        self.lifecycle.set_enabled(self.yard.id, PLUGIN_ID, True)
        result = self.service.disconnect(self.yard.id, "wordpress")
        self.assertTrue(result["disconnected"])
        self.assertIsNone(self.vault.get(self.yard.id, "wordpress"))
        installation = self.lifecycle.get_workspace_plugin(self.yard.id, PLUGIN_ID)
        self.assertEqual(installation["status"], "disabled")
        self.assertFalse(installation["permissions"].get("publishing.post.publish", False))


if __name__ == "__main__":
    unittest.main()
