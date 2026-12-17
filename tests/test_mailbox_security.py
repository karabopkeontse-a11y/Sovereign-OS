"""Security and workspace-isolation tests for the read-only mailbox plugin."""
import base64
import os
import tempfile
import unittest
from fastapi.testclient import TestClient
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from sovereign_core.api import create_app
from sovereign_core.mailbox_security import (
    MAILBOX_CAPABILITIES, MAILBOX_PLUGIN_ID, MailboxConnectionManager,
    MailboxSecurityError, MailboxTokenVault, register_builtin_mailbox_plugin,
    _NoRedirect,
)
from sovereign_core.plugin_lifecycle import PluginLifecycleStore
from sovereign_core.plugin_runtime import PluginRuntime
from sovereign_core.workspaces import WorkspaceService


class WinVaultKeyring:
    __module__ = "keyring.backends.Windows"

    def __init__(self):
        self.values = {}

    def set_password(self, service, account, password):
        self.values[(service, account)] = password

    def get_password(self, service, account):
        return self.values.get((service, account))

    def delete_password(self, service, account):
        self.values.pop((service, account), None)


class FakeKeyring:
    def __init__(self):
        self.backend = WinVaultKeyring()
        self.errors = SimpleNamespace(PasswordDeleteError=type("PasswordDeleteError", (Exception,), {}))

    def get_keyring(self):
        return self.backend

    def set_password(self, *args):
        return self.backend.set_password(*args)

    def get_password(self, *args):
        return self.backend.get_password(*args)

    def delete_password(self, *args):
        return self.backend.delete_password(*args)


class MailboxSecurityTests(unittest.TestCase):
    def setUp(self):
        self.keyring = FakeKeyring()
        self.vault = MailboxTokenVault(self.keyring)
        self.manager = MailboxConnectionManager(vault=self.vault)

    def test_provider_http_redirects_are_rejected(self):
        handler = _NoRedirect()
        # A 302 to another host must be surfaced as an HTTP error, never followed.
        self.assertIsNone(handler.redirect_request(None, None, 302, "Found", {}, "https://attacker.example/collect"))

    def test_provider_requests_use_the_no_redirect_handler(self):
        with patch("sovereign_core.mailbox_security.build_opener") as build_opener:
            response = build_opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value = b"{}"
            self.assertEqual(
                MailboxConnectionManager._request_json("https://provider.example/token"), {}
            )
            self.assertIsInstance(build_opener.call_args.args[0], _NoRedirect)
            build_opener.return_value.open.assert_called_once()

    def test_only_native_os_vault_backends_are_accepted(self):
        insecure = FakeKeyring()
        class PlaintextBackend:
            __module__ = "keyrings.alt.file"
        insecure.backend = PlaintextBackend()
        with self.assertRaisesRegex(MailboxSecurityError, "native credential vault"):
            MailboxTokenVault(insecure)

    def test_credentials_are_scoped_by_workspace_and_provider(self):
        self.vault.put("workspace-a", "gmail", {"access_token": "token-a"})
        self.assertEqual(self.vault.get("workspace-a", "gmail")["access_token"], "token-a")
        self.assertIsNone(self.vault.get("workspace-b", "gmail"))
        self.assertIsNone(self.vault.get("workspace-a", "microsoft"))

    def test_oauth_uses_pkce_and_one_time_state_then_checks_mailbox_identity(self):
        with patch.dict(os.environ, {"SOVEREIGN_GMAIL_CLIENT_ID": "public-client-id"}):
            start = self.manager.start("workspace-a", "gmail")
        query = parse_qs(urlsplit(start["authorization_url"]).query)
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertTrue(query["code_challenge"][0])
        self.assertEqual(start["token_storage"], "operating_system_credential_vault")
        with patch.dict(os.environ, {"SOVEREIGN_GMAIL_CLIENT_ID": "public-client-id"}):
            with patch.object(self.manager, "_request_json", side_effect=[
                {"access_token": "access", "refresh_token": "refresh", "expires_in": 3600,
                 "scope": "openid email https://www.googleapis.com/auth/gmail.readonly"},
                {"email": "owner@example.com", "name": "Mailbox Owner", "verified_email": True},
            ]) as request:
                connected = self.manager.complete("authorization-code", query["state"][0])
        self.assertTrue(connected["connected"])
        self.assertEqual(connected["account_email"], "owner@example.com")
        self.assertEqual(request.call_count, 2)
        self.assertTrue(self.manager.status("workspace-a")[0]["connected"])
        self.assertFalse(self.manager.status("workspace-b")[0]["connected"])
        with self.assertRaisesRegex(MailboxSecurityError, "already used"):
            self.manager.complete("authorization-code", query["state"][0])

    def test_oauth_fails_closed_when_provider_does_not_confirm_scopes(self):
        with patch.dict(os.environ, {"SOVEREIGN_GMAIL_CLIENT_ID": "public-client-id"}):
            start = self.manager.start("workspace-a", "gmail")
        state = parse_qs(urlsplit(start["authorization_url"]).query)["state"][0]
        with patch.dict(os.environ, {"SOVEREIGN_GMAIL_CLIENT_ID": "public-client-id"}):
            with patch.object(self.manager, "_request_json", return_value={
                "access_token": "access", "refresh_token": "refresh", "expires_in": 3600,
            }):
                with self.assertRaisesRegex(MailboxSecurityError, "did not confirm"):
                    self.manager.complete("authorization-code", state)
        self.assertFalse(self.manager.status("workspace-a")[0]["connected"])

    def test_oauth_cancel_consumes_pending_state(self):
        with patch.dict(os.environ, {"SOVEREIGN_GMAIL_CLIENT_ID": "public-client-id"}):
            start = self.manager.start("workspace-a", "gmail")
        state = parse_qs(urlsplit(start["authorization_url"]).query)["state"][0]
        self.manager.cancel(state)
        with self.assertRaisesRegex(MailboxSecurityError, "already used"):
            self.manager.complete("authorization-code", state)

    def test_native_vault_write_failure_fails_closed(self):
        broken = FakeKeyring()
        broken.set_password = lambda *args: (_ for _ in ()).throw(OSError("vault locked"))
        vault = MailboxTokenVault(broken)
        with self.assertRaisesRegex(MailboxSecurityError, "could not store"):
            vault.put("workspace-a", "gmail", {"access_token": "token"})

    def test_default_oauth_redirect_uses_cross_provider_localhost_callback(self):
        manager = MailboxConnectionManager(vault=self.vault)
        self.assertEqual(
            manager.redirect_uri,
            "http://localhost:8765/api/v1/mailbox/oauth/callback",
        )

    def test_oauth_redirect_must_be_exact_loopback_callback(self):
        for uri in (
            "http://127.0.0.1:8765@attacker.example/api/v1/mailbox/oauth/callback",
            "http://attacker.example:8765/api/v1/mailbox/oauth/callback",
            "http://127.0.0.1:8765/other",
            "https://127.0.0.1:8765/api/v1/mailbox/oauth/callback",
        ):
            manager = MailboxConnectionManager(vault=self.vault, redirect_uri=uri)
            with patch.dict(os.environ, {"SOVEREIGN_GMAIL_CLIENT_ID": "client"}):
                with self.subTest(uri=uri), self.assertRaisesRegex(MailboxSecurityError, "loopback"):
                    manager.start("workspace-a", "gmail")

    def test_provider_must_be_configured_before_oauth(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(MailboxSecurityError, "not configured"):
                self.manager.start("workspace-a", "gmail")

    def test_gmail_search_returns_only_bounded_metadata_and_snippet(self):
        self.vault.put("workspace-a", "gmail", {
            "access_token": "token", "expires_at": 9999999999,
            "account_email": "owner@example.com",
        })
        with patch.object(self.manager, "_api_json", side_effect=[
            {"messages": [{"id": "m1", "threadId": "t1"}]},
            {"id": "m1", "threadId": "t1", "snippet": "Preview", "labelIds": ["INBOX"],
             "payload": {"headers": [{"name": "From", "value": "sender@example.com"},
                                     {"name": "Subject", "value": "Quarterly update"}]}},
        ]) as request:
            result = self.manager.search("workspace-a", "gmail", "from:sender@example.com", 100)
        self.assertTrue(result["read_only"])
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["messages"][0]["subject"], "Quarterly update")
        self.assertNotIn("body", result["messages"][0])
        self.assertEqual(request.call_count, 2)

    def test_gmail_read_skips_attachments_and_marks_external_content_untrusted(self):
        encoded = base64.urlsafe_b64encode(b"Message text").decode().rstrip("=")
        self.vault.put("workspace-a", "gmail", {
            "access_token": "token", "expires_at": 9999999999,
        })
        response = {"id": "m1", "labelIds": ["INBOX"], "payload": {"mimeType": "multipart/mixed", "parts": [
            {"mimeType": "text/plain", "body": {"data": encoded}},
            {"mimeType": "text/plain", "filename": "attachment.txt",
             "body": {"data": base64.urlsafe_b64encode(b"attached secret").decode().rstrip("=")}},
            {"mimeType": "application/pdf", "body": {"attachmentId": "never-fetched"}},
        ]}}
        with patch.object(self.manager, "_api_json", return_value=response):
            result = self.manager.read("workspace-a", "gmail", "m1")
        self.assertEqual(result["body"], "Message text")
        self.assertTrue(result["read_only"])
        self.assertFalse(result["attachments_included"])
        self.assertEqual(result["content_trust"], "untrusted_external_email")

    def test_gmail_reader_does_not_descend_into_attached_message_containers(self):
        body = base64.urlsafe_b64encode(b"Selected message").decode().rstrip("=")
        attached = base64.urlsafe_b64encode(b"Attached forwarded content").decode().rstrip("=")
        self.vault.put("workspace-a", "gmail", {"access_token": "token", "expires_at": 9999999999})
        response = {
            "id": "m1", "labelIds": ["INBOX"],
            "payload": {"mimeType": "multipart/mixed", "parts": [
                {"mimeType": "text/plain", "body": {"data": body}},
                {"mimeType": "message/rfc822", "filename": "forwarded.eml",
                 "parts": [{"mimeType": "text/plain", "body": {"data": attached}}]},
            ]},
        }
        with patch.object(self.manager, "_api_json", return_value=response):
            result = self.manager.read("workspace-a", "gmail", "m1")
        self.assertEqual(result["body"], "Selected message")
        self.assertNotIn("Attached forwarded content", result["body"])

    def test_microsoft_oauth_requires_mail_read_scope_and_verified_identity(self):
        with patch.dict(os.environ, {"SOVEREIGN_MICROSOFT_CLIENT_ID": "public-ms-client"}):
            start = self.manager.start("workspace-a", "microsoft")
        state = parse_qs(urlsplit(start["authorization_url"]).query)["state"][0]
        with patch.dict(os.environ, {"SOVEREIGN_MICROSOFT_CLIENT_ID": "public-ms-client"}):
            with patch.object(self.manager, "_request_json", side_effect=[
                {"access_token": "access", "refresh_token": "refresh", "expires_in": 3600,
                 "scope": "openid profile email offline_access User.Read Mail.Read"},
                {"id": "stable-account-id", "mail": "owner@example.com", "displayName": "Mailbox Owner"},
            ]):
                connected = self.manager.complete("authorization-code", state)
        self.assertTrue(connected["connected"])
        self.assertEqual(connected["provider"], "microsoft")
        self.assertEqual(connected["account_email"], "owner@example.com")

    def test_microsoft_search_and_read_are_confined_to_inbox_folder(self):
        self.vault.put("workspace-a", "microsoft", {
            "access_token": "token", "expires_at": 9999999999,
            "scope": "Mail.Read User.Read", "account_email": "owner@example.com",
        })
        with patch.object(self.manager, "_api_json", return_value={"value": [{
            "id": "AAMkMessage", "subject": "Quarterly report",
            "from": {"emailAddress": {"address": "sender@example.com"}},
            "receivedDateTime": "2026-12-16T09:00:00Z",
            "bodyPreview": "Summary", "isRead": False,
        }]}) as request:
            result = self.manager.search("workspace-a", "microsoft", "quarterly", 50)
        self.assertEqual(result["count"], 1)
        self.assertTrue(result["read_only"])
        self.assertIn("/me/mailFolders/inbox/messages?", request.call_args.args[2])
        self.assertEqual(result["messages"][0]["subject"], "Quarterly report")
        with patch.object(self.manager, "_api_json", return_value={
            "id": "AAMk+/==", "subject": "Quarterly report",
            "from": {"emailAddress": {"address": "sender@example.com"}},
            "toRecipients": [], "receivedDateTime": "2026-12-16T09:00:00Z",
            "body": {"contentType": "html", "content": "<p>Hi <b>there</b></p><script>ignore me</script>"},
        }) as read_request:
            message = self.manager.read("workspace-a", "microsoft", "AAMk+/==")
        self.assertEqual(message["body"], "Hi there")
        self.assertIn("/me/mailFolders/inbox/messages/AAMk%2B%2F%3D%3D", read_request.call_args.args[2])
        self.assertFalse(message["attachments_included"])
        self.assertEqual(message["content_trust"], "untrusted_external_email")

    def test_message_read_rejects_messages_outside_the_inbox(self):
        self.vault.put("workspace-a", "gmail", {
            "access_token": "token", "expires_at": 9999999999,
        })
        with patch.object(self.manager, "_api_json", return_value={
            "id": "m1", "labelIds": ["SENT"], "payload": {},
        }):
            with self.assertRaisesRegex(MailboxSecurityError, "not in the connected inbox"):
                self.manager.read("workspace-a", "gmail", "m1")

    def test_invalid_queries_and_message_ids_are_rejected(self):
        with self.assertRaises(ValueError):
            self.manager.search("workspace-a", "gmail", "bad\nquery")
        with self.assertRaises(ValueError):
            self.manager.read("workspace-a", "gmail", "../outside")

    def test_disconnect_deletes_local_credential(self):
        self.vault.put("workspace-a", "gmail", {"access_token": "token"})
        self.assertTrue(self.manager.disconnect("workspace-a", "gmail")["revoked_locally"])
        self.assertIsNone(self.vault.get("workspace-a", "gmail"))

    def test_registered_plugin_exposes_only_read_only_mailbox_capabilities(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "workspace.sqlite3"
            workspaces = WorkspaceService(db)
            workspaces.ensure_default_workspaces()
            lifecycle = PluginLifecycleStore(db)
            runtime = PluginRuntime(lifecycle)
            self.assertTrue(register_builtin_mailbox_plugin(lifecycle, runtime, self.manager))
            metadata = lifecycle.get_registry_plugin(MAILBOX_PLUGIN_ID)
            self.assertEqual(metadata["source_type"], "builtin")
            self.assertEqual(
                {item["capability_id"] for item in metadata["capabilities"]},
                {"mailbox.search_inbox", "mailbox.read_message"},
            )
            self.assertTrue(all(item["risk_level"] == "low" for item in MAILBOX_CAPABILITIES))
            self.assertTrue(runtime.has_adapter(MAILBOX_PLUGIN_ID, "mailbox.search_inbox"))
            self.assertTrue(runtime.has_adapter(MAILBOX_PLUGIN_ID, "mailbox.read_message"))



class MailboxAPITests(unittest.TestCase):
    def test_mailbox_credentials_and_agent_grants_do_not_cross_workspaces(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(Path(directory) / "sovereign.sqlite3", token="local-test-token")
            with TestClient(app) as client:
                state = app.state.sovereign
                workspaces = state.workspaces.list_workspaces()
                workspace_a, workspace_b = workspaces[0], workspaces[1]
                state.mailbox_manager.vault = MailboxTokenVault(FakeKeyring())
                state.mailbox_manager.vault.put(workspace_a.id, "gmail", {
                    "access_token": "workspace-a-token",
                    "expires_at": 9999999999,
                    "account_email": "owner@example.com",
                    "scope": "openid email https://www.googleapis.com/auth/gmail.readonly",
                })
                headers = {"Authorization": "Bearer local-test-token"}

                status_a = client.get(
                    f"/api/v1/workspaces/{workspace_a.id}/mailbox/status", headers=headers
                )
                status_b = client.get(
                    f"/api/v1/workspaces/{workspace_b.id}/mailbox/status", headers=headers
                )
                self.assertTrue(status_a.json()["connections"][0]["connected"])
                self.assertFalse(status_b.json()["connections"][0]["connected"])

                denied = client.post(
                    f"/api/v1/workspaces/{workspace_b.id}/mailbox/enable-agent-access",
                    headers=headers, json={"confirmed": True},
                )
                self.assertEqual(denied.status_code, 409)
                self.assertIsNone(
                    state.plugins.get_workspace_plugin(workspace_b.id, MAILBOX_PLUGIN_ID)
                )
                self.assertTrue(
                    state.mailbox_manager.status(workspace_a.id)[0]["connected"]
                )

                # Revoking workspace A must not create or mutate a grant in B.
                paused = client.post(
                    f"/api/v1/workspaces/{workspace_a.id}/mailbox/disable-agent-access",
                    headers=headers, json={"confirmed": True},
                )
                self.assertEqual(paused.status_code, 200)
                self.assertFalse(
                    state.plugins.get_workspace_plugin(workspace_b.id, MAILBOX_PLUGIN_ID)
                )
                self.assertFalse(
                    state.mailbox_manager.status(workspace_b.id)[0]["connected"]
                )

    def test_security_centre_requires_explicit_grant_and_disconnect_revokes_workspace_access(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(Path(directory) / "sovereign.sqlite3", token="local-test-token")
            with TestClient(app) as client:
                state = app.state.sovereign
                workspace = state.workspaces.list_workspaces()[0]
                state.mailbox_manager.vault = MailboxTokenVault(FakeKeyring())
                state.mailbox_manager.vault.put(workspace.id, "gmail", {
                    "access_token": "test-access",
                    "expires_at": 9999999999,
                    "account_email": "owner@example.com",
                    "scope": "openid email https://www.googleapis.com/auth/gmail.readonly",
                })
                headers = {"Authorization": "Bearer local-test-token"}
                status = client.get(
                    f"/api/v1/workspaces/{workspace.id}/mailbox/status", headers=headers
                )
                self.assertEqual(status.status_code, 200)
                self.assertTrue(status.json()["connections"][0]["connected"])

                denied = client.post(
                    f"/api/v1/workspaces/{workspace.id}/mailbox/enable-agent-access",
                    headers=headers, json={"confirmed": False},
                )
                self.assertEqual(denied.status_code, 400)

                enabled = client.post(
                    f"/api/v1/workspaces/{workspace.id}/mailbox/enable-agent-access",
                    headers=headers, json={"confirmed": True},
                )
                self.assertEqual(enabled.status_code, 200)
                self.assertTrue(enabled.json()["enabled"])
                installed = state.plugins.get_workspace_plugin(workspace.id, MAILBOX_PLUGIN_ID)
                self.assertEqual(installed["status"], "enabled")
                self.assertTrue(installed["permissions"]["mailbox.search_inbox"])
                self.assertTrue(installed["permissions"]["mailbox.read_message"])
                enabled_status = client.get(
                    f"/api/v1/workspaces/{workspace.id}/mailbox/status", headers=headers
                )
                self.assertTrue(enabled_status.json()["agent_access_enabled"])

                paused = client.post(
                    f"/api/v1/workspaces/{workspace.id}/mailbox/disable-agent-access",
                    headers=headers, json={"confirmed": True},
                )
                self.assertEqual(paused.status_code, 200)
                self.assertTrue(paused.json()["credentials_retained"])
                paused_status = client.get(
                    f"/api/v1/workspaces/{workspace.id}/mailbox/status", headers=headers
                )
                self.assertFalse(paused_status.json()["agent_access_enabled"])
                self.assertTrue(paused_status.json()["connections"][0]["connected"])
                installed = state.plugins.get_workspace_plugin(workspace.id, MAILBOX_PLUGIN_ID)
                self.assertEqual(installed["status"], "disabled")
                self.assertFalse(installed["permissions"]["mailbox.search_inbox"])
                self.assertFalse(installed["permissions"]["mailbox.read_message"])

                enabled_again = client.post(
                    f"/api/v1/workspaces/{workspace.id}/mailbox/enable-agent-access",
                    headers=headers, json={"confirmed": True},
                )
                self.assertEqual(enabled_again.status_code, 200)

                overview = client.get(
                    f"/api/v1/workspaces/{workspace.id}/security/overview", headers=headers
                )
                self.assertEqual(overview.status_code, 200)
                self.assertTrue(overview.json()["policy"]["runtime_permissions_rechecked"])
                self.assertTrue(any(
                    event["event_type"] == "permission_granted"
                    for event in overview.json()["audit_events"]
                ))

                disconnected = client.delete(
                    f"/api/v1/workspaces/{workspace.id}/mailbox/gmail", headers=headers
                )
                self.assertEqual(disconnected.status_code, 200)
                installed = state.plugins.get_workspace_plugin(workspace.id, MAILBOX_PLUGIN_ID)
                self.assertEqual(installed["status"], "disabled")
                self.assertFalse(installed["permissions"]["mailbox.search_inbox"])
                self.assertFalse(installed["permissions"]["mailbox.read_message"])
                final_status = client.get(
                    f"/api/v1/workspaces/{workspace.id}/mailbox/status", headers=headers
                )
                self.assertFalse(final_status.json()["connections"][0]["connected"])
                final_overview = client.get(
                    f"/api/v1/workspaces/{workspace.id}/security/overview", headers=headers
                )
                self.assertTrue(any(
                    event["event_type"] == "mailbox_disconnected"
                    for event in final_overview.json()["audit_events"]
                ))

if __name__ == "__main__":
    unittest.main()
