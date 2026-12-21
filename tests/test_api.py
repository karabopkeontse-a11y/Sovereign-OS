"""REST API authentication, workspace isolation and IoT safety tests."""
import tempfile
import json
import sqlite3
import unittest
from pathlib import Path
try:
    import httpx  # noqa: F401
    from fastapi.testclient import TestClient
    from sovereign_core.api import (
        create_app, open_workspace_document, open_latest_paint_image,
        _agent_tool_plugin_grant, _workspace_agent_tool_granted,
    )
except ImportError:
    TestClient = None
    create_app = None

class FakeRouter:
    configuration_warnings = []
    candidates = [type("Candidate", (), {"info": type("Info", (), {
        "provider": "Test", "model": "fake-local", "runtime": "local"
    })()})()]
    def health_snapshot(self):
        return [{"provider":"Test","model":"fake","runtime":"local","status":"ready",
                 "cooldown_reason":"","failures":0,"successes":0}]
    def select_model(self, provider, model):
        if provider != "Test" or model != "fake":
            raise ValueError("That model is not configured")
        return {"provider": provider, "model": model, "runtime": "cloud", "active": True}
    def stream(self, messages, **kwargs):
        class Chunk:
            def __init__(self, content):
                self.content = content
        class Info:
            provider = "Test"
            model = "fake"
            runtime = "local"
        yield Chunk("First "), Info(), 0
        yield Chunk("streamed answer."), Info(), 0
    def invoke(self, messages, **kwargs):
        class Reply:
            content = "Test response"
        class Info:
            provider = "Test"
            model = "fake"
            runtime = "local"
        return Reply(), Info(), 0

class FakeCollaborationRouter(FakeRouter):
    candidates = [
        type("Candidate", (), {"info": type("Info", (), {
            "provider": "Test", "model": "specialist-one", "runtime": "local"
        })()})(),
        type("Candidate", (), {"info": type("Info", (), {
            "provider": "Test", "model": "specialist-two", "runtime": "local"
        })()})(),
    ]


class FakeMixedCollaborationRouter(FakeCollaborationRouter):
    candidates = [
        type("Candidate", (), {"info": type("Info", (), {
            "provider": "Local", "model": "local-strategist", "runtime": "local"
        })()})(),
        type("Candidate", (), {"info": type("Info", (), {
            "provider": "Cloud", "model": "cloud-researcher", "runtime": "cloud"
        })()})(),
    ]


class FakeQwenOnlyRouter(FakeRouter):
    candidates = [type("Candidate", (), {
        "info": type("Info", (), {"provider": "Groq", "model": "qwen/qwen3.8-27b", "runtime": "local"})()
    })()]
    def invoke(self, messages, **kwargs):
        return FakePlanningRouter().invoke(messages, **kwargs)


class FakeOutcomeInterviewRouter(FakeRouter):
    def invoke(self, messages, **kwargs):
        class Reply:
            content = (
                '{"title":"Choose a business direction",'
                '"description":"Discover the outcome and constraints before recommending a business.",'
                '"steps":[],"clarifying_questions":['
                '"What startup capital range can you realistically commit?",'
                '"What skills, equipment or customer access can you already use?"]}'
            )
        class Info:
            provider = "Test"
            model = "outcome-interviewer"
            runtime = "local"
        return Reply(), Info(), 0


class FakePlanningRouter(FakeRouter):
    def invoke(self, messages, **kwargs):
        class Reply:
            content = ('{"title":"Prepare a safe launch plan",'
                       '"description":"Prepare the workspace launch materials and review before publication.",'
                       '"steps":[{"action":"Research current launch requirements"},'
                       '{"action":"Draft launch copy in the workspace"},'
                       '{"action":"Publish the launch announcement"}]}')
        class Info:
            provider = "Test"
            model = "planner"
            runtime = "local"
        return Reply(), Info(), 0


class FakeCouncilPlanningRouter(FakeCollaborationRouter):
    def invoke(self, messages, **kwargs):
        return FakePlanningRouter().invoke(messages, **kwargs)


class FakeStructuredFallbackRouter(FakeRouter):
    candidates = [
        type("Candidate", (), {"info": type("Info", (), {
            "provider": "Test", "model": "invalid-json", "runtime": "local"
        })()})(),
        type("Candidate", (), {"info": type("Info", (), {
            "provider": "Test", "model": "valid-json", "runtime": "local"
        })()})(),
    ]
    active_index = 0

    def __init__(self):
        self.calls = []

    def invoke(self, messages, **kwargs):
        allowed = kwargs.get("candidate_indices") or [0, 1]
        index = allowed[0]
        self.calls.append(index)
        class Info:
            provider = "Test"
            model = "invalid-json" if index == 0 else "valid-json"
            runtime = "local"
        class Reply:
            content = "not valid json" if index == 0 else (
                '{"title":"Fallback plan","description":"A validated fallback plan.",'
                '"steps":[{"action":"Research the task scope"},'
                '{"action":"Review the proposed outcome"}]}'
            )
        return Reply(), Info(), index


class FakePaintPlanningRouter(FakeRouter):
    def invoke(self, messages, **kwargs):
        self.last_prompt = "\n".join(
            str(getattr(message, "content", message)) for message in messages
        )
        class Reply:
            content = (
                '{"title":"Create a Paint illustration",'
                '"description":"Draw an original local illustration for the active workspace.",'
                '"steps":[{"action":"Draw an original mountain sunrise illustration",'
                '"tool_name":"workspace.draw_illustration",'
                '"arguments":{"filename":"mountain-sunrise.bmp","width":320,"height":240,'
                '"background":"#10243A","shapes":['
                '{"type":"circle","cx":250,"cy":65,"radius":28,"fill":"#F2C078"},'
                '{"type":"polygon","points":[[0,239],[120,90],[250,239]],"fill":"#28617A"}]},'
                '"verification_criterion":"A valid editable BMP is saved inside the active workspace paint folder."},'
                '{"action":"Review the illustration in Paint"}]}'
            )
        class Info:
            provider = "Test"
            model = "paint-planner"
            runtime = "local"
        return Reply(), Info(), 0


class FakePencilSketchPlanningRouter(FakeRouter):
    def invoke(self, messages, **kwargs):
        class Reply:
            content = (
                '{"title":"Create a pencil sketch",'
                '"description":"Create and verify a separate pencil-style image in the active workspace.",'
                '"steps":[{"action":"Create a pencil sketch from the approved workspace BMP",'
                '"tool_name":"workspace.pencil_sketch",'
                '"arguments":{"path":"paint/source.bmp","filename":"source-sketch.bmp"},'
                '"verification_criterion":"A separate BMP sketch is saved and checksum-verified; the source remains unchanged."},{'
                '"action":"Confirm the generated sketch is present in the workspace",'
                '"tool_name":"workspace.list_files","arguments":{},'
                '"verification_criterion":"The active workspace file inventory includes the generated sketch."}]}'
            )
        class Info:
            provider = "Test"
            model = "pencil-sketch-planner"
            runtime = "local"
        return Reply(), Info(), 0


class FakeUpdatePlanningRouter(FakeRouter):
    def invoke(self, messages, **kwargs):
        class Reply:
            content = (
                '{"title":"Update a workspace note",'
                '"description":"Revise an existing note with explicit approval.",'
                '"steps":[{"action":"Update the approved Markdown note",'
                '"tool_name":"workspace.update_note",'
                '"arguments":{"path":"brief.md","content":"Approved revised content."},'
                '"verification_criterion":"The updated note matches the approved text and its previous version is preserved."},'
                '{"action":"Review the updated note"}]}'
            )
        class Info:
            provider = "Test"
            model = "update-planner"
            runtime = "local"
        return Reply(), Info(), 0


class FakeDocumentPlanningRouter(FakeRouter):
    def invoke(self, messages, **kwargs):
        class Reply:
            content = (
                '{"title":"Create a business launch document",'
                '"description":"Create a complete ODT launch document in the active workspace.",'
                '"steps":[{"action":"Create the approved business launch document",'
                '"tool_name":"workspace.create_document",'
                '"arguments":{"filename":"business-launch-kit.odt",'
                '"content":"Business launch kit\nTarget customer: local households.\nOffer: weekly delivery."},'
                '"verification_criterion":"The ODT package is valid and saved in the active workspace documents folder."},'
                '{"action":"Verify the created document and report its workspace path",'
                '"verification_criterion":"The saved document is present and readable."}]}'
            )
        class Info:
            provider = "Test"
            model = "odt-planner"
            runtime = "local"
        return Reply(), Info(), 0


class FakeToolPlanningRouter(FakeRouter):
    def invoke(self, messages, **kwargs):
        class Reply:
            content = ('{"title":"Prepare a local workspace draft",'
                       '"description":"Create a draft inside this workspace agent folder.",'
                       '"steps":[{"action":"List current workspace files",'
                       '"tool_name":"workspace.list_files","arguments":{},'
                       '"verification_criterion":"The file list is returned from the scoped folder."},'
                       '{"action":"Create the approved Markdown draft",'
                       '"tool_name":"workspace.create_note",'
                       '"arguments":{"filename":"approved-draft.md","content":"# Local draft\nCreated by the approved agent tool."},'
                       '"verification_criterion":"Read the new note back and confirm its content."}]}')
        class Info:
            provider = "Test"
            model = "planner"
            runtime = "local"
        return Reply(), Info(), 0


class FakeSearchToolPlanningRouter(FakeRouter):
    def invoke(self, messages, **kwargs):
        class Reply:
            content = ('{"title":"Find workspace documents",'
                       '"description":"Find matching document names in this workspace only.",'
                       '"steps":[{"action":"Find annual report filenames",'
                       '"tool_name":"workspace.search_files",'
                       '"arguments":{"query":"annual","limit":5},'
                       '"verification_criterion":"Only matching filenames from the active workspace are returned."},'
                       '{"action":"Review the matching filenames before opening any document."}]}')
        class Info:
            provider = "Test"
            model = "filename-planner"
            runtime = "local"
        return Reply(), Info(), 0


class FakeSequencingRouter(FakeRouter):
    def invoke(self, messages, **kwargs):
        class Reply:
            content = ('{"title":"Respect ordered plan steps",'
                       '"description":"Do not skip unsupported planning steps.",'
                       '"steps":[{"action":"Review the project scope before acting"},'
                       '{"action":"List workspace files","tool_name":"workspace.list_files",'
                       '"arguments":{},"verification_criterion":"The scoped file list is returned."}]}')
        class Info:
            provider = "Test"
            model = "sequencing-planner"
            runtime = "local"
        return Reply(), Info(), 0


class FakeCloudOnlyRouter(FakePlanningRouter):
    calls = 0
    stream_calls = 0
    candidates = [type("Candidate", (), {
        "info": type("Info", (), {"provider": "Test Cloud", "model": "safe-cloud-model", "runtime": "cloud"})()
    })()]
    def invoke(self, messages, **kwargs):
        self.calls += 1
        return super().invoke(messages, **kwargs)
    def stream(self, messages, **kwargs):
        self.stream_calls += 1
        yield from super().stream(messages, **kwargs)


class FakeMixedChatRouter(FakeRouter):
    candidates = [
        type("Candidate", (), {"info": type("Info", (), {
            "provider": "Test Local", "model": "local-chat", "runtime": "local"
        })()})(),
        type("Candidate", (), {"info": type("Info", (), {
            "provider": "Test Cloud", "model": "cloud-fallback", "runtime": "cloud"
        })()})(),
    ]
    candidate_indices = None
    def invoke(self, messages, **kwargs):
        self.candidate_indices = kwargs.get("candidate_indices")
        return super().invoke(messages, **kwargs)


@unittest.skipIf(TestClient is None, "Install requirements-api.txt to run REST API tests")
class SovereignAPITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self._extra_clients = []
        self.client = TestClient(create_app(Path(self.temp.name)/"api.sqlite3",
                                             router=FakeRouter(), token="test-secret"))
        self.client.__enter__()
        self.headers = {"Authorization":"Bearer test-secret"}
    def test_agent_tool_discovery_requires_exact_workspace_plugin_grants(self):
        class PluginStore:
            def __init__(self, plugins):
                self.plugins = plugins
            def get_workspace_plugin(self, workspace_id, plugin_id):
                return self.plugins.get((workspace_id, plugin_id))

        store = PluginStore({
            ("workspace-a", "sovereign.workspace-operations"): {
                "status": "enabled",
                "permissions": {"workspace.create_document": True},
            },
            ("workspace-a", "sovereign.workspace-files"): {
                "status": "enabled",
                "permissions": {"workspace.list_files": True},
            },
            ("workspace-a", "sovereign.ai-image-generation-free"): {
                "status": "enabled",
                "permissions": {"image.generate_cloud": True},
            },
        })
        self.assertEqual(
            _agent_tool_plugin_grant("workspace.create_document"),
            ("sovereign.workspace-operations", "workspace.create_document"),
        )
        self.assertEqual(
            _agent_tool_plugin_grant("image.generate_cloud"),
            ("sovereign.ai-image-generation-free", "image.generate_cloud"),
        )
        self.assertTrue(_workspace_agent_tool_granted(
            store, "workspace-a", "image.generate_cloud"
        ))
        self.assertFalse(_workspace_agent_tool_granted(
            store, "workspace-b", "image.generate_cloud"
        ))
        self.assertEqual(
            _agent_tool_plugin_grant("workspace.restore_note"),
            ("sovereign.workspace-operations", "workspace.restore_note"),
        )
        self.assertEqual(
            _agent_tool_plugin_grant("workspace.list_recovery_items"),
            ("sovereign.workspace-operations", "workspace.list_recovery_items"),
        )
        self.assertTrue(_workspace_agent_tool_granted(
            store, "workspace-a", "workspace.create_document"
        ))
        self.assertFalse(_workspace_agent_tool_granted(
            store, "workspace-a", "workspace.delete_note"
        ))
        self.assertTrue(_workspace_agent_tool_granted(
            store, "workspace-a", "workspace.list_files"
        ))
        self.assertFalse(_workspace_agent_tool_granted(
            store, "workspace-b", "workspace.list_files"
        ))
        self.assertFalse(_workspace_agent_tool_granted(
            store, "workspace-a", "workspace.unregistered"
        ))

    def grant_workspace_capability(self, client, workspace_id, capability_id):
        if not hasattr(client.app.state, "sovereign"):
            client.__enter__()
            self._extra_clients.append(client)
        plugins = client.app.state.sovereign.plugins
        plugin_id = (
            "sovereign.workspace-files"
            if capability_id in {"workspace.list_files", "workspace.read_file"}
            else "sovereign.workspace-operations"
        )
        if plugins.get_workspace_plugin(workspace_id, plugin_id) is None:
            plugins.install(workspace_id, plugin_id)
        plugins.set_permission(workspace_id, plugin_id, capability_id, True)
        plugins.set_enabled(workspace_id, plugin_id, True)

    def tearDown(self):
        for client in self._extra_clients:
            client.close()
        self.client.__exit__(None, None, None)
        self.temp.cleanup()
    def test_workspace_image_upload_is_authenticated_validated_and_workspace_scoped(self):
        import struct
        import zlib
        workspaces = self.client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace_id = workspaces[0]["id"]
        denied = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/images",
            headers={"X-File-Name": "upload.png", "Content-Type": "image/png"},
            content=b"not authenticated",
        )
        self.assertEqual(denied.status_code, 401)
        header = (
            b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR"
            + struct.pack(">II", 2, 3) + bytes([8, 2, 0, 0, 0])
        )
        png = header + struct.pack(">I", zlib.crc32(header[12:]) & 0xFFFFFFFF)
        response = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/images",
            headers={**self.headers, "X-File-Name": "upload.png", "Content-Type": "image/png"},
            content=png,
        )
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["path"], "paint/upload.png")
        listed_images = self.client.get(
            f"/api/v1/workspaces/{workspace_id}/files",
            headers=self.headers,
        )
        self.assertEqual(listed_images.status_code, 200, listed_images.text)
        self.assertIn("paint/upload.png", listed_images.json()["files"])
        self.assertEqual(response.json()["dimensions"], {"width": 2, "height": 3})
        preview = self.client.get(
            f"/api/v1/workspaces/{workspace_id}/images/paint/upload.png",
            headers=self.headers,
        )
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.headers["content-type"], "image/png")
        self.assertEqual(preview.content, png)
        self.assertEqual(preview.headers["cache-control"], "private, no-store")
        cross_workspace_preview = self.client.get(
            f"/api/v1/workspaces/{workspaces[-1]['id']}/images/paint/upload.png",
            headers=self.headers,
        )
        self.assertEqual(cross_workspace_preview.status_code, 404)
        denied_preview = self.client.get(
            f"/api/v1/workspaces/{workspace_id}/images/paint/upload.png",
        )
        self.assertEqual(denied_preview.status_code, 401)
        other = self.client.get(
            f"/api/v1/workspaces/{workspaces[-1]['id']}/files",
            headers=self.headers,
        )
        self.assertNotIn("upload.png", str(other.json()))
        invalid = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/images",
            headers={**self.headers, "X-File-Name": "bad.png", "Content-Type": "image/png"},
            content=b"not a png",
        )
        self.assertEqual(invalid.status_code, 422)
        self.assertFalse((Path(self.temp.name) / "agent_workspace" / workspace_id / "paint" / "bad.png").exists())

    def test_image_provenance_history_is_authenticated_workspace_scoped_and_integrity_checked(self):
        workspaces = self.client.get(
            "/api/v1/workspaces", headers=self.headers
        ).json()["workspaces"]
        workspace_id = workspaces[0]["id"]
        other_workspace_id = workspaces[-1]["id"]
        root = Path(self.temp.name) / "agent_workspace" / workspace_id
        folder = root / "paint" / "ai-generated"
        folder.mkdir(parents=True, exist_ok=True)
        import struct
        import zlib
        asset = folder / "history.png"
        def chunk(kind, data):
            return (
                struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
            )
        header = struct.pack(">IIBBBBB", 2, 3, 8, 2, 0, 0, 0)
        image_bytes = (
            b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(b"".join(b"\x00" + bytes(6) for _ in range(3))))
            + chunk(b"IEND", b"")
        )
        asset.write_bytes(image_bytes)
        digest = __import__("hashlib").sha256(asset.read_bytes()).hexdigest()
        manifest = {
            "schema_version": 1, "asset_id": "asset-history-1", "version_number": 1,
            "path": "paint/ai-generated/history.png", "provider": "Qwen",
            "model": "Qwen-Image-2512", "runtime": "cloud", "format": "PNG",
            "width": 2, "height": 3, "bytes": asset.stat().st_size, "sha256": digest,
            "prompt": "A test illustration", "created_at": "2026-12-21T00:00:00+00:00",
        }
        (folder / "history.png.provenance.json").write_text(
            json.dumps(manifest), encoding="utf-8"
        )

        denied = self.client.get(
            f"/api/v1/workspaces/{workspace_id}/images/provenance"
        )
        self.assertEqual(denied.status_code, 401)
        response = self.client.get(
            f"/api/v1/workspaces/{workspace_id}/images/provenance",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["count"], 1)
        self.assertTrue(response.json()["integrity_checked"])
        self.assertTrue(response.json()["items"][0]["integrity_verified"])
        self.assertEqual(response.json()["items"][0]["path"], manifest["path"])

        foreign = self.client.get(
            f"/api/v1/workspaces/{other_workspace_id}/images/provenance",
            headers=self.headers,
        )
        self.assertEqual(foreign.status_code, 200)
        self.assertEqual(foreign.json()["count"], 0)

        asset.write_bytes(b"tampered-image-bytes")
        after_tamper = self.client.get(
            f"/api/v1/workspaces/{workspace_id}/images/provenance",
            headers=self.headers,
        )
        self.assertEqual(after_tamper.status_code, 200)
        self.assertEqual(after_tamper.json()["count"], 0)

    def test_local_tool_inventory_is_authenticated_and_inventory_only(self):
        denied = self.client.get("/api/v1/local-tools")
        self.assertEqual(denied.status_code, 401)
        response = self.client.get("/api/v1/local-tools", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        inventory = response.json()
        self.assertEqual(inventory["status"], "inventory_only")
        self.assertFalse(inventory["policy"]["launched_anything"])
        self.assertFalse(inventory["policy"]["granted_permissions"])
        self.assertFalse(inventory["policy"]["loaded_plugin_code"])
        self.assertFalse(inventory["policy"]["unknown_tools_enabled"])
        self.assertEqual(inventory["count"], len(inventory["tools"]))
        refreshed = self.client.post("/api/v1/local-tools/scan", headers=self.headers, json={})
        self.assertEqual(refreshed.status_code, 200, refreshed.text)
        self.assertEqual(refreshed.json()["status"], "inventory_only")

    def test_local_tool_integration_requests_are_workspace_scoped_and_non_executable(self):
        workspaces = self.client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace_id = workspaces[0]["id"]
        denied = self.client.get(f"/api/v1/workspaces/{workspace_id}/local-tool-requests")
        self.assertEqual(denied.status_code, 401)
        self.client.app.state.sovereign.local_tool_inventory = {
            "tools": [{"id": "local.unknown.1", "name": "Unknown Studio"}]
        }
        created = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/local-tool-requests",
            headers=self.headers,
            json={"candidate_id": "local.unknown.1",
                  "requested_workflow": "Use this app to edit uploaded images."},
        )
        self.assertEqual(created.status_code, 202, created.text)
        body = created.json()
        self.assertEqual(body["request"]["status"], "pending_review")
        self.assertFalse(body["execution_enabled"])
        self.assertFalse(body["permissions_granted"])
        other = self.client.get(
            f"/api/v1/workspaces/{workspaces[-1]['id']}/local-tool-requests",
            headers=self.headers,
        )
        self.assertEqual(other.json()["requests"], [])
        missing = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/local-tool-requests",
            headers=self.headers,
            json={"candidate_id": "not-in-inventory",
                  "requested_workflow": "Use this app to edit uploaded images."},
        )
        self.assertEqual(missing.status_code, 404)

    def test_trusted_local_adapter_catalog_is_read_only_and_does_not_trust_unknown_apps(self):
        workspaces = self.client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace_id = workspaces[0]["id"]
        denied = self.client.get(f"/api/v1/workspaces/{workspace_id}/local-tool-adapters")
        self.assertEqual(denied.status_code, 401)
        self.client.app.state.sovereign.local_tool_inventory = {
            "tools": [
                {"id": "local.paint.1", "name": "Microsoft Paint"},
                {"id": "local.unknown.2", "name": "Unknown Studio"},
            ]
        }
        response = self.client.get(
            f"/api/v1/workspaces/{workspace_id}/local-tool-adapters",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body["policy"]["catalog_is_read_only"])
        self.assertFalse(body["policy"]["unknown_apps_executable"])
        paint = next(item for item in body["adapters"]
                     if item["capability_id"] == "paint.open_workspace_image")
        self.assertTrue(paint["adapter_available"])
        self.assertEqual(paint["matched_local_apps"], [
            {"candidate_id": "local.paint.1", "name": "Microsoft Paint"}
        ])
        self.assertTrue(paint["human_approval_required"])
        self.assertFalse(paint["execution_enabled"])
        self.assertNotIn("Unknown Studio", str(body))

    def test_elevated_browser_plugin_uses_approval_centre_before_launch(self):
        workspaces = self.client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace_id = workspaces[0]["id"]
        plugin_id = "sovereign.browser"
        capability_id = "browser.open_url"
        installed = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/plugins/{plugin_id}/install",
            headers=self.headers, json={},
        )
        self.assertEqual(installed.status_code, 200, installed.text)
        denied = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/plugins/{plugin_id}/request-approval",
            headers=self.headers,
            json={"capability_id": capability_id, "payload": {"url": "https://example.com"}},
        )
        self.assertEqual(denied.status_code, 403, denied.text)
        granted = self.client.put(
            f"/api/v1/workspaces/{workspace_id}/plugins/{plugin_id}/permissions/{capability_id}",
            headers=self.headers,
            json={"granted": True, "note": "API regression test"},
        )
        self.assertEqual(granted.status_code, 200, granted.text)
        enabled = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/plugins/{plugin_id}/enable",
            headers=self.headers,
        )
        self.assertEqual(enabled.status_code, 200, enabled.text)
        request = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/plugins/{plugin_id}/request-approval",
            headers=self.headers,
            json={"capability_id": capability_id, "payload": {"url": "https://example.com"}},
        )
        self.assertEqual(request.status_code, 202, request.text)
        body = request.json()
        self.assertEqual(body["status"], "awaiting_approval")
        self.assertTrue(body["approval_id"])
        approvals = self.client.get(
            f"/api/v1/approvals?workspace_id={workspace_id}",
            headers=self.headers,
        )
        self.assertEqual(approvals.status_code, 200, approvals.text)
        self.assertTrue(any(item["approval_id"] == body["approval_id"] for item in approvals.json()["approvals"]))

    def test_paint_plugin_requires_workspace_grant_and_approval_centre(self):
        workspaces = self.client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace = next(item for item in workspaces if item["name"] == "Nikolai Creative Studio")
        workspace_id = workspace["id"]
        plugin_id = "sovereign.paint"
        capability_id = "paint.open_workspace_image"
        installed = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/plugins/{plugin_id}/install",
            headers=self.headers, json={},
        )
        self.assertEqual(installed.status_code, 200, installed.text)
        payload = {"capability_id": capability_id, "payload": {"path": "paint/source.bmp"}}
        denied = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/plugins/{plugin_id}/request-approval",
            headers=self.headers, json=payload,
        )
        self.assertEqual(denied.status_code, 403, denied.text)
        granted = self.client.put(
            f"/api/v1/workspaces/{workspace_id}/plugins/{plugin_id}/permissions/{capability_id}",
            headers=self.headers,
            json={"granted": True, "note": "Paint integration regression test"},
        )
        self.assertEqual(granted.status_code, 200, granted.text)
        enabled = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/plugins/{plugin_id}/enable",
            headers=self.headers,
        )
        self.assertEqual(enabled.status_code, 200, enabled.text)
        request = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/plugins/{plugin_id}/request-approval",
            headers=self.headers, json=payload,
        )
        self.assertEqual(request.status_code, 202, request.text)
        approval_id = request.json()["approval_id"]
        approvals = self.client.get(
            f"/api/v1/approvals?workspace_id={workspace_id}", headers=self.headers,
        )
        self.assertEqual(approvals.status_code, 200, approvals.text)
        approval = next(item for item in approvals.json()["approvals"]
                        if item["approval_id"] == approval_id)
        self.assertEqual(approval["capability_id"], capability_id)
        self.assertEqual(approval["requested_details"]["path"], "paint/source.bmp")
        decision = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/plugins/approvals/{approval_id}/decision",
            headers=self.headers,
            json={"approved": True, "note": "Approve this exact workspace image."},
        )
        self.assertEqual(decision.status_code, 200, decision.text)
        mission = decision.json()["mission"]
        self.assertTrue(mission["id"])
        self.assertEqual(mission["status"], "queued")
        self.assertEqual(mission["payload"]["kind"], "plugin_runtime_invocation")
        self.assertEqual(mission["payload"]["plugin_id"], plugin_id)
        self.assertEqual(mission["payload"]["capability_id"], capability_id)
        self.assertEqual(mission["payload"]["approval_id"], approval_id)
        self.assertEqual(mission["payload"]["payload"], {"path": "paint/source.bmp"})
        detail = self.client.get(
            f"/api/v1/workspaces/{workspace_id}/missions/{mission['id']}",
            headers=self.headers,
        )
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.json()["mission"]["id"], mission["id"])
        other_workspace = next(item for item in self.client.get(
            "/api/v1/workspaces", headers=self.headers
        ).json()["workspaces"] if item["id"] != workspace_id)
        denied_detail = self.client.get(
            f"/api/v1/workspaces/{other_workspace['id']}/missions/{mission['id']}",
            headers=self.headers,
        )
        self.assertEqual(denied_detail.status_code, 404)

    def test_legacy_libreoffice_endpoint_cannot_bypass_document_approval(self):
        workspace = self.client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"][0]
        response = self.client.post(
            f"/api/v1/workspaces/{workspace['id']}/desktop/libreoffice/open",
            headers=self.headers,
            json={"path": "documents/report.odt"},
        )
        self.assertEqual(response.status_code, 410)
        self.assertIn("Approval Centre", response.json()["detail"])
        paint_response = self.client.post(
            f"/api/v1/workspaces/{workspace['id']}/desktop/paint/open-latest",
            headers=self.headers,
            json={"path": "paint/example.bmp"},
        )
        self.assertEqual(paint_response.status_code, 410)
        self.assertIn("Approval Centre", paint_response.json()["detail"])

    def test_local_desktop_apps_open_only_selected_workspace_artifacts(self):
        from sovereign_core.agent_tools import execute_workspace_tool, workspace_root

        database = Path(self.temp.name) / "desktop-artifacts.sqlite3"
        root = workspace_root(database, "workspace-desktop")
        document_args = {
            "filename": "selected-launch-kit.odt",
            "content": "Launch kit\nPrepared inside the active workspace.",
        }
        document = execute_workspace_tool("workspace.create_document", document_args, root)
        opened_document = open_workspace_document(
            root, document["path"], launch=False
        )
        self.assertFalse(opened_document["opened"])
        self.assertEqual(opened_document["path"], "documents/selected-launch-kit.odt")
        with self.assertRaises(ValueError):
            open_workspace_document(root, "documents/unsupported.docm", launch=False)
        with self.assertRaises(ValueError):
            open_workspace_document(root, "../outside.odt", launch=False)

        drawing = {
            "filename": "selected-canvas.bmp",
            "width": 320,
            "height": 240,
            "background": "#10243A",
            "shapes": [{"type": "circle", "cx": 80, "cy": 60, "radius": 25, "fill": "#F2C078"}],
        }
        image_result = execute_workspace_tool("workspace.draw_illustration", drawing, root)
        opened_image = open_latest_paint_image(
            root, launch=False, relative_path=image_result["path"]
        )
        self.assertFalse(opened_image["opened"])
        self.assertEqual(opened_image["path"], image_result["path"])
        with self.assertRaises(ValueError):
            open_latest_paint_image(
                root, launch=False, relative_path="../outside.bmp"
            )

    def test_workspace_api_create_archive_and_restore_preserves_data(self):
        created = self.client.post(
            "/api/v1/workspaces",
            headers=self.headers,
            json={"name": "Recoverable API Project", "purpose": "Keep its records"},
        )
        self.assertEqual(created.status_code, 200, created.text)
        workspace = created.json()["workspace"]
        workspace_id = workspace["id"]
        archived = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/archive",
            headers=self.headers,
            json={"confirm_name": workspace["name"]},
        )
        self.assertEqual(archived.status_code, 200, archived.text)
        self.assertTrue(archived.json()["recoverable"])
        self.assertTrue(archived.json()["data_retained"])
        active_ids = {
            item["id"] for item in self.client.get(
                "/api/v1/workspaces", headers=self.headers
            ).json()["workspaces"]
        }
        self.assertNotIn(workspace_id, active_ids)
        archived_ids = {
            item["id"] for item in self.client.get(
                "/api/v1/workspaces/archived", headers=self.headers
            ).json()["workspaces"]
        }
        self.assertIn(workspace_id, archived_ids)

        restored = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/restore",
            headers=self.headers,
            json={"confirm_name": workspace["name"]},
        )
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(restored.json()["status"], "active")
        active_ids = {
            item["id"] for item in self.client.get(
                "/api/v1/workspaces", headers=self.headers
            ).json()["workspaces"]
        }
        self.assertIn(workspace_id, active_ids)

    def test_workspace_archive_requires_exact_name_and_rejects_core_workspace(self):
        workspace = next(
            item for item in self.client.get(
                "/api/v1/workspaces", headers=self.headers
            ).json()["workspaces"] if item["name"] == "SovereignOS"
        )
        denied = self.client.post(
            f"/api/v1/workspaces/{workspace['id']}/archive",
            headers=self.headers,
            json={"confirm_name": "not the workspace name"},
        )
        self.assertEqual(denied.status_code, 409)
        core = self.client.post(
            f"/api/v1/workspaces/{workspace['id']}/archive",
            headers=self.headers,
            json={"confirm_name": "SovereignOS"},
        )
        self.assertEqual(core.status_code, 409)
        self.assertIn(
            workspace["id"],
            {
                item["id"] for item in self.client.get(
                    "/api/v1/workspaces", headers=self.headers
                ).json()["workspaces"]
            },
        )

    def test_workspace_files_api_lists_reads_and_scopes_workspace_documents(self):
        workspaces = self.client.get(
            "/api/v1/workspaces", headers=self.headers
        ).json()["workspaces"]
        first = next(item for item in workspaces if item["name"] == "Nikolai Creative Studio")
        second = next(item for item in workspaces if item["name"] == "Yard Truths")
        first_root = Path(self.temp.name) / "agent_workspace" / first["id"]
        second_root = Path(self.temp.name) / "agent_workspace" / second["id"]
        first_root.mkdir(parents=True, exist_ok=True)
        second_root.mkdir(parents=True, exist_ok=True)
        (first_root / "launch-brief.md").write_text(
            "# Private launch brief\nWorkspace-only content.", encoding="utf-8"
        )
        (second_root / "other.md").write_text(
            "# Other workspace\nSeparate content.", encoding="utf-8"
        )
        documents_dir = first_root / "documents"
        documents_dir.mkdir(exist_ok=True)
        for office_name in ("proposal.docx", "budget.xlsx", "pitch.pptx"):
            (documents_dir / office_name).write_bytes(b"workspace-owned office file")

        listing = self.client.get(
            f"/api/v1/workspaces/{first['id']}/files", headers=self.headers
        )
        self.assertEqual(listing.status_code, 200)
        self.assertIn("launch-brief.md", listing.json()["files"])
        self.assertTrue({
            "documents/proposal.docx", "documents/budget.xlsx", "documents/pitch.pptx"
        }.issubset(set(listing.json()["files"])))

        opened = self.client.get(
            f"/api/v1/workspaces/{first['id']}/files/launch-brief.md",
            headers=self.headers,
        )
        self.assertEqual(opened.status_code, 200)
        self.assertIn("Private launch brief", opened.json()["file"]["content"])

        cross_workspace = self.client.get(
            f"/api/v1/workspaces/{second['id']}/files/launch-brief.md",
            headers=self.headers,
        )
        self.assertEqual(cross_workspace.status_code, 404)

    def test_orchestration_returns_durable_run_and_idempotent_replay(self):
        client = TestClient(create_app(
            Path(self.temp.name) / "collaboration.sqlite3",
            router=FakeCollaborationRouter(), token="test-secret",
        ))
        headers = {**self.headers, "Idempotency-Key": "api-mission-001"}
        workspaces = client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace_id = next(item["id"] for item in workspaces
                            if item["name"] == "Nikolai Creative Studio")
        payload = {
            "message": "Prepare a practical workspace launch plan",
            "specialist_ids": ["specialist-0", "specialist-1"],
            "max_agents": 2,
        }
        first = client.post(
            f"/api/v1/workspaces/{workspace_id}/orchestrate",
            headers=headers, json=payload,
        )
        self.assertEqual(first.status_code, 202)
        run_id = first.json()["run_id"]
        status = client.get(
            f"/api/v1/workspaces/{workspace_id}/agent-collaboration-runs/{run_id}",
            headers=self.headers,
        )
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["run"]["status"], "completed")
        self.assertNotIn("memory_context", status.json()["run"])
        self.assertEqual(len(status.json()["checkpoints"]), 7)
        other_workspace_id = next(
            item["id"] for item in workspaces if item["id"] != workspace_id
        )
        history = client.get(
            f"/api/v1/workspaces/{workspace_id}/agent-collaboration-runs?limit=10",
            headers=self.headers,
        )
        self.assertEqual(history.status_code, 200)
        self.assertEqual(history.json()["runs"][0]["id"], run_id)
        self.assertNotIn("memory_context", repr(history.json()))
        self.assertNotIn("request_key", repr(history.json()))
        foreign_history = client.get(
            f"/api/v1/workspaces/{other_workspace_id}/agent-collaboration-runs",
            headers=self.headers,
        )
        self.assertEqual(foreign_history.status_code, 200)
        self.assertEqual(foreign_history.json()["runs"], [])
        foreign_status = client.get(
            f"/api/v1/workspaces/{other_workspace_id}/agent-collaboration-runs/{run_id}",
            headers=self.headers,
        )
        self.assertEqual(foreign_status.status_code, 404)

        cross_workspace_plan = client.post(
            f"/api/v1/workspaces/{other_workspace_id}/agent/plan",
            headers=self.headers,
            json={"goal": "Prepare a practical workspace launch plan",
                  "source_collaboration_run_id": run_id},
        )
        self.assertEqual(cross_workspace_plan.status_code, 404)

        replay = client.post(
            f"/api/v1/workspaces/{workspace_id}/orchestrate",
            headers=headers, json=payload,
        )
        self.assertEqual(replay.status_code, 202)
        self.assertEqual(replay.json()["run_id"], run_id)
        discussions = client.get(
            f"/api/v1/workspaces/{workspace_id}/agent-discussions",
            headers=self.headers,
        ).json()["discussions"]
        self.assertEqual(len(discussions), 1)

    def test_completed_council_handoff_survives_application_restart(self):
        db_path = Path(self.temp.name) / "council-provenance-restart.sqlite3"
        client = TestClient(create_app(
            db_path, router=FakeCouncilPlanningRouter(), token="test-secret",
        ))
        client.__enter__()
        self._extra_clients.append(client)
        workspaces = client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace = next(item for item in workspaces if item["name"] == "Nikolai Creative Studio")
        workspace_id = workspace["id"]
        mission = client.post(
            f"/api/v1/workspaces/{workspace_id}/orchestrate",
            headers={**self.headers, "Idempotency-Key": "council-provenance-restart"},
            json={
                "message": "Prepare a practical workspace launch plan",
                "specialist_ids": ["specialist-0", "specialist-1"],
                "max_agents": 2,
            },
        )
        self.assertEqual(mission.status_code, 202, mission.text)
        run_id = mission.json()["run_id"]
        completed = client.get(
            f"/api/v1/workspaces/{workspace_id}/agent-collaboration-runs/{run_id}",
            headers=self.headers,
        )
        self.assertEqual(completed.status_code, 200, completed.text)
        self.assertEqual(completed.json()["run"]["status"], "completed")

        # A valid run ID is not sufficient: only completed Council missions may be linked.
        db = sqlite3.connect(db_path)
        try:
            db.execute(
                "UPDATE agent_collaboration_runs SET status='running' WHERE id=? AND workspace_id=?",
                (run_id, workspace_id),
            )
            db.commit()
        finally:
            db.close()
        premature = client.post(
            f"/api/v1/workspaces/{workspace_id}/agent/plan",
            headers=self.headers,
            json={
                "goal": "Prepare a practical launch plan from the completed Council recommendation.",
                "source_collaboration_run_id": run_id,
            },
        )
        self.assertEqual(premature.status_code, 409, premature.text)
        self.assertEqual(
            client.get(
                f"/api/v1/workspaces/{workspace_id}/agent/tasks",
                headers=self.headers,
            ).json()["tasks"],
            [],
        )
        db = sqlite3.connect(db_path)
        try:
            db.execute(
                "UPDATE agent_collaboration_runs SET status='completed' WHERE id=? AND workspace_id=?",
                (run_id, workspace_id),
            )
            db.commit()
        finally:
            db.close()

        planned = client.post(
            f"/api/v1/workspaces/{workspace_id}/agent/plan",
            headers=self.headers,
            json={
                "goal": "Prepare a practical launch plan from the completed Council recommendation.",
                "source_collaboration_run_id": run_id,
            },
        )
        self.assertEqual(planned.status_code, 200, planned.text)
        task_id = planned.json()["task"]["id"]
        detail = client.get(
            f"/api/v1/workspaces/{workspace_id}/agent/tasks/{task_id}",
            headers=self.headers,
        )
        self.assertEqual(detail.status_code, 200, detail.text)
        source_events = [
            event for event in detail.json()["activity"]
            if event["event_type"] == "source_collaboration_run"
        ]
        self.assertEqual(len(source_events), 1)
        self.assertEqual(source_events[0]["detail"], run_id)
        linked = client.get(
            f"/api/v1/workspaces/{workspace_id}/agent-collaboration-runs/{run_id}",
            headers=self.headers,
        )
        self.assertEqual(linked.status_code, 200, linked.text)
        self.assertEqual([task["id"] for task in linked.json()["linked_tasks"]], [task_id])

        # Reopen the same durable database through a fresh application instance.
        restarted = TestClient(create_app(
            db_path, router=FakeCouncilPlanningRouter(), token="test-secret",
        ))
        restarted.__enter__()
        self._extra_clients.append(restarted)
        recovered = restarted.get(
            f"/api/v1/workspaces/{workspace_id}/agent/tasks/{task_id}",
            headers=self.headers,
        )
        self.assertEqual(recovered.status_code, 200, recovered.text)
        recovered_sources = [
            event for event in recovered.json()["activity"]
            if event["event_type"] == "source_collaboration_run"
        ]
        self.assertEqual(len(recovered_sources), 1)
        self.assertEqual(recovered_sources[0]["detail"], run_id)
        recovered_mission = restarted.get(
            f"/api/v1/workspaces/{workspace_id}/agent-collaboration-runs/{run_id}",
            headers=self.headers,
        )
        self.assertEqual(recovered_mission.status_code, 200, recovered_mission.text)
        self.assertEqual(recovered_mission.json()["run"]["status"], "completed")
        self.assertEqual(
            [task["id"] for task in recovered_mission.json()["linked_tasks"]],
            [task_id],
        )

    def test_collaboration_rejects_cloud_specialists_without_explicit_consent(self):
        client = TestClient(create_app(
            Path(self.temp.name) / "cloud-consent.sqlite3",
            router=FakeMixedCollaborationRouter(), token="test-secret",
        ))
        workspaces = client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace = next(item for item in workspaces if item["name"] == "Nikolai Creative Studio")
        response = client.post(
            f"/api/v1/workspaces/{workspace['id']}/orchestrate",
            headers={**self.headers, "Idempotency-Key": "cloud-consent-required"},
            json={
                "message": "Prepare a useful launch strategy with independent reviews.",
                "specialist_ids": ["specialist-0", "specialist-1"],
                "max_agents": 2,
                "allow_cloud_processing": False,
            },
        )
        self.assertEqual(response.status_code, 403)
        history = client.get(
            f"/api/v1/workspaces/{workspace['id']}/agent-collaboration-runs",
            headers=self.headers,
        )
        self.assertEqual(history.status_code, 200)
        self.assertEqual(history.json()["runs"], [])

    def test_edge_tts_voice_respects_selected_locale(self):
        from sovereign_core.api import edge_tts_voice_for_language

        self.assertEqual(edge_tts_voice_for_language("en-GB"), "en-GB-SoniaNeural")
        self.assertEqual(edge_tts_voice_for_language("en-US"), "en-US-AriaNeural")
        self.assertEqual(edge_tts_voice_for_language("en-ZA"), "en-ZA-LeahNeural")
        self.assertEqual(edge_tts_voice_for_language("tn-BW"), "en-ZA-LeahNeural")
        self.assertEqual(edge_tts_voice_for_language("zh-CN"), "zh-CN-XiaoxiaoNeural")
        self.assertEqual(edge_tts_voice_for_language("unknown"), "en-ZA-LeahNeural")

    def test_voice_recognition_fallbacks_cover_southern_african_and_mandarin_speech(self):
        from sovereign_core.api import voice_recognition_fallbacks

        self.assertEqual(
            voice_recognition_fallbacks("en-ZA"),
            ["en-ZA", "en-GB", "en-US"],
        )
        self.assertEqual(
            voice_recognition_fallbacks("zh-CN"),            ["zh-CN", "en-US", "en-GB"],
        )
        self.assertEqual(
            voice_recognition_fallbacks("tn-BW"),
            ["en-ZA", "en-GB"],
        )
        with self.assertRaises(ValueError):
            voice_recognition_fallbacks("xx-YY")

    def test_voice_transcription_requires_auth(self):
        result = self.client.post(
            "/api/v1/voice/transcribe",
            content=b"audio",
            headers={"Content-Type": "audio/webm"},
        )
        self.assertEqual(result.status_code, 401)

    def test_voice_transcription_cloud_consent_header_passes_cors_preflight(self):
        result = self.client.options(
            "/api/v1/voice/transcribe",
            headers={
                "Origin": "http://localhost:8080",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": (
                    "authorization,content-type,x-sovereign-language,"
                    "x-sovereign-cloud-consent,idempotency-key"
                ),
            },
        )
        self.assertEqual(result.status_code, 200)
        self.assertIn(
            "x-sovereign-cloud-consent",
            result.headers.get("access-control-allow-headers", "").lower(),
        )
        self.assertIn(
            "idempotency-key",
            result.headers.get("access-control-allow-headers", "").lower(),
        )

    def test_voice_transcription_requires_explicit_cloud_consent(self):
        result = self.client.post(
            "/api/v1/voice/transcribe",
            content=b"audio",
            headers={**self.headers, "Content-Type": "audio/webm"},
        )
        self.assertEqual(result.status_code, 403)
        self.assertIn("explicit approval", result.json()["detail"])

    def test_voice_transcription_rejects_unsupported_media_type(self):
        result = self.client.post(
            "/api/v1/voice/transcribe",
            content=b"audio",
            headers={**self.headers, "Content-Type": "text/plain"},
        )
        self.assertEqual(result.status_code, 415)

    def test_voice_transcription_rejects_empty_audio(self):
        result = self.client.post(
            "/api/v1/voice/transcribe",
            content=b"",
            headers={**self.headers, "Content-Type": "audio/webm",
                     "X-Sovereign-Cloud-Consent": "explicit-session"},
        )
        self.assertEqual(result.status_code, 422)

    def test_health_public_workspace_api_protected(self):
        self.assertEqual(self.client.get("/api/v1/health").status_code,200)
        self.assertEqual(self.client.get("/api/v1/workspaces").status_code,401)
    def test_hardware_profile_is_authenticated_and_read_only(self):
        self.assertEqual(
            self.client.get("/api/v1/system/hardware-profile").status_code, 401
        )
        response = self.client.get(
            "/api/v1/system/hardware-profile", headers=self.headers
        )
        self.assertEqual(response.status_code, 200)
        profile = response.json()
        self.assertTrue(profile["scan"]["read_only"])
        self.assertFalse(profile["scan"]["network_accessed"])
        self.assertFalse(profile["local_image_model"]["automatic_install"])
        self.assertIn(profile["profile"], {
            "unknown", "minimal", "constrained", "standard", "accelerated_candidate"
        })

    def test_invalid_token_rejected(self):
        self.assertEqual(self.client.get("/api/v1/workspaces",
                         headers={"Authorization":"Bearer bad"}).status_code,401)
    def test_default_workspaces_listed(self):
        data=self.client.get("/api/v1/workspaces",headers=self.headers).json()
        names={w["name"] for w in data["workspaces"]}
        self.assertTrue({"SovereignOS","SmartFlow BW","Nikolai Creative Studio","Yard Truths"}.issubset(names))
    def test_conversations_scoped_to_workspace(self):
        ws=self.client.get("/api/v1/workspaces",headers=self.headers).json()["workspaces"]
        a=next(w for w in ws if w["name"]=="Nikolai Creative Studio")
        b=next(w for w in ws if w["name"]=="Yard Truths")
        created=self.client.post("/api/v1/workspaces/"+a["id"]+"/chat",
                                 headers=self.headers,json={"message":"NCS private test"})
        self.assertEqual(created.status_code,200)
        self.assertEqual(len(self.client.get("/api/v1/workspaces/"+a["id"]+"/conversations",
                         headers=self.headers).json()["conversations"]),1)
        self.assertEqual(self.client.get("/api/v1/workspaces/"+b["id"]+"/conversations",
                         headers=self.headers).json()["conversations"],[])
    def test_cross_workspace_conversation_id_rejected(self):
        ws=self.client.get("/api/v1/workspaces",headers=self.headers).json()["workspaces"]
        a,b=ws[0],ws[1]
        created=self.client.post("/api/v1/workspaces/"+a["id"]+"/chat",
                                 headers=self.headers,json={"message":"private"})
        result=self.client.post("/api/v1/workspaces/"+b["id"]+"/chat",
                                headers=self.headers,json={"message":"cross scope",
                                "conversation_id":created.json()["conversation_id"]})
        self.assertEqual(result.status_code,404)
    def test_conversation_messages_are_workspace_scoped(self):
        ws=self.client.get("/api/v1/workspaces",headers=self.headers).json()["workspaces"]
        a,b=ws[0],ws[1]
        created=self.client.post("/api/v1/workspaces/"+a["id"]+"/chat",headers=self.headers,json={"message":"history check"})
        cid=created.json()["conversation_id"]
        own=self.client.get("/api/v1/workspaces/"+a["id"]+"/conversations/"+cid+"/messages",headers=self.headers)
        other=self.client.get("/api/v1/workspaces/"+b["id"]+"/conversations/"+cid+"/messages",headers=self.headers)
        self.assertEqual(own.status_code,200)
        self.assertEqual(len(own.json()["messages"]),2)
        self.assertEqual(other.status_code,404)
    def test_chat_cloud_only_provider_requires_server_verified_consent(self):
        router = FakeCloudOnlyRouter()
        client = TestClient(create_app(
            Path(self.temp.name) / "cloud-chat.sqlite3",
            router=router, token="test-secret",
        ))
        self._extra_clients.append(client)
        client.__enter__()
        workspace = next(
            item for item in client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
            if item["name"] == "SovereignOS"
        )
        path = f"/api/v1/workspaces/{workspace['id']}/chat"
        denied = client.post(path, headers=self.headers, json={"message": "A safe provider smoke test"})
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(router.calls, 0)
        allowed = client.post(path, headers=self.headers, json={
            "message": "A safe provider smoke test", "allow_cloud_processing": True,
        })
        self.assertEqual(allowed.status_code, 200, allowed.text)
        self.assertEqual(router.calls, 1)

    def test_chat_stream_cloud_only_provider_requires_server_verified_consent(self):
        router = FakeCloudOnlyRouter()
        client = TestClient(create_app(
            Path(self.temp.name) / "cloud-stream.sqlite3",
            router=router, token="test-secret",
        ))
        self._extra_clients.append(client)
        client.__enter__()
        workspace = next(
            item for item in client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
            if item["name"] == "SovereignOS"
        )
        path = f"/api/v1/workspaces/{workspace['id']}/chat/stream"
        denied = client.post(path, headers=self.headers, json={"message": "A safe provider stream test"})
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(router.stream_calls, 0)
        allowed = client.post(path, headers=self.headers, json={
            "message": "A safe provider stream test", "allow_cloud_processing": True,
        })
        self.assertEqual(allowed.status_code, 200, allowed.text)
        self.assertIn("event: done", allowed.text)
        self.assertEqual(router.stream_calls, 1)

    def test_chat_without_cloud_consent_limits_router_to_local_candidates(self):
        router = FakeMixedChatRouter()
        client = TestClient(create_app(
            Path(self.temp.name) / "mixed-chat.sqlite3",
            router=router, token="test-secret",
        ))
        self._extra_clients.append(client)
        client.__enter__()
        workspace = next(
            item for item in client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
            if item["name"] == "SovereignOS"
        )
        result = client.post(
            f"/api/v1/workspaces/{workspace['id']}/chat",
            headers=self.headers, json={"message": "Stay on-device for this request"},
        )
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(router.candidate_indices, [0])

    def test_chat_stream_requires_auth(self):
        result = self.client.post(
            "/api/v1/workspaces/test-workspace/chat/stream",
            json={"message": "hello"},
        )
        self.assertEqual(result.status_code, 401)

    def test_chat_stream_emits_deltas_and_persists_completed_turn(self):
        workspaces = self.client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace = next(item for item in workspaces if item["name"] == "SovereignOS")
        result = self.client.post(
            f"/api/v1/workspaces/{workspace['id']}/chat/stream",
            headers=self.headers,
            json={"message": "Give me a streamed answer", "voice_mode": True},
        )
        self.assertEqual(result.status_code, 200)
        self.assertIn("event: start", result.text)
        self.assertIn('event: delta', result.text)
        self.assertIn('"text": "First "', result.text)
        self.assertIn('"text": "streamed answer."', result.text)
        self.assertIn("event: done", result.text)
        self.assertNotIn("event: error", result.text)
        events = [
            json.loads(line.removeprefix("data: "))
            for line in result.text.splitlines()
            if line.startswith("data: ")
        ]
        conversation_id = next(item["conversation_id"] for item in events if "conversation_id" in item)
        history = self.client.get(
            f"/api/v1/workspaces/{workspace['id']}/conversations/{conversation_id}/messages",
            headers=self.headers,
        )
        self.assertEqual(history.status_code, 200)
        messages = history.json()["messages"]
        self.assertEqual([item["role"] for item in messages], ["user", "assistant"])
        self.assertEqual(messages[-1]["content"], "First streamed answer.")
    def test_model_health_comes_from_router(self):
        data=self.client.get("/api/v1/models/health",headers=self.headers).json()
        self.assertEqual(data["providers"][0]["provider"],"Test")
    def test_manual_model_selection_requires_configured_candidate(self):
        ok=self.client.post("/api/v1/models/select",headers=self.headers,json={"provider":"Test","model":"fake"})
        self.assertEqual(ok.status_code,200)
        bad=self.client.post("/api/v1/models/select",headers=self.headers,json={"provider":"Other","model":"unknown"})
        self.assertEqual(bad.status_code,409)

    def test_iot_data_is_marked_simulated(self):
        data=self.client.get("/api/v1/iot/devices",headers=self.headers).json()
        self.assertTrue(data["simulation"])
        self.assertTrue(all(x["status"]=="simulation" for x in data["devices"]))
    def test_iot_telemetry_endpoint_is_simulation_only(self):
        result=self.client.get("/api/v1/iot/devices/demo-water-01/telemetry",headers=self.headers)
        self.assertEqual(result.status_code,200)
        self.assertTrue(result.json()["simulation"])
        self.assertEqual(result.json()["unit"],"%")
    def test_unknown_iot_device_telemetry_is_404(self):
        result=self.client.get("/api/v1/iot/devices/unknown/telemetry",headers=self.headers)
        self.assertEqual(result.status_code,404)
    def test_physical_device_commands_blocked(self):
        result=self.client.post("/api/v1/iot/commands",headers=self.headers,
                                json={"command":"open_valve"})
        self.assertEqual(result.status_code,403)


    def test_outcome_intake_only_does_not_persist_a_task_when_goal_is_clear(self):
        client = TestClient(create_app(
            Path(self.temp.name) / "intake-ready.sqlite3",
            router=FakePlanningRouter(), token="test-secret",
        ))
        workspaces = client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace = next(item for item in workspaces if item["name"] == "Hustle Pack BW")
        response = client.post(
            f"/api/v1/workspaces/{workspace['id']}/agent/plan",
            headers=self.headers,
            json={
                "goal": "Prepare a business launch strategy for a defined local customer group.",
                "allow_cloud_processing": False,
                "intake_only": True,
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "ready")
        tasks = client.get(
            f"/api/v1/workspaces/{workspace['id']}/agent/tasks",
            headers=self.headers,
        )
        self.assertEqual(tasks.json()["tasks"], [])

    def test_agent_planner_exposes_public_web_reader_only_after_workspace_grant(self):
        class PublicReaderPlanningRouter(FakeRouter):
            def __init__(self):
                self.last_prompt = ""
            def invoke(self, messages, **kwargs):
                self.last_prompt = "\n".join(
                    str(getattr(message, "content", message)) for message in messages
                )
                class Reply:
                    content = (
                        '{"title":"Review a public report",'
                        '"description":"Read and summarize a public report.",'
                        '"clarifying_questions":[],"steps":['
                        '{"action":"Read the public report","tool_name":"browser.read_public_page",'
                        '"arguments":{"url":"https://example.com/report"},'
                        '"verification_criterion":"A bounded untrusted page result is returned."},'
                        '{"action":"Summarize the report findings","tool_name":null,"arguments":{},'
                        '"verification_criterion":"The report findings are summarized."}]}'
                    )
                class Info:
                    provider = "Test"
                    model = "public-reader-planner"
                    runtime = "local"
                return Reply(), Info(), 0

        router = PublicReaderPlanningRouter()
        app = create_app(
            Path(self.temp.name) / "public-reader-plan.sqlite3",
            router=router, token="test-secret",
        )
        with TestClient(app) as client:
            workspace = client.get(
                "/api/v1/workspaces", headers=self.headers
            ).json()["workspaces"][0]
            denied = client.post(
                f"/api/v1/workspaces/{workspace['id']}/agent/plan",
                headers=self.headers,
                json={"goal":"Read and summarize the public report at example.com."},
            )
            self.assertEqual(denied.status_code, 403)
            self.assertIn("No public-web reading tool is available", router.last_prompt)

            state = app.state.sovereign
            state.plugins.install(workspace["id"], "sovereign.browser.reader")
            state.plugins.set_permission(
                workspace["id"], "sovereign.browser.reader",
                "browser.read_public_page", True,
                note="Workspace owner explicitly enabled public web reading",
            )
            state.plugins.set_enabled(workspace["id"], "sovereign.browser.reader", True)
            allowed = client.post(
                f"/api/v1/workspaces/{workspace['id']}/agent/plan",
                headers=self.headers,
                json={"goal":"Read and summarize the public report at example.com."},
            )
            self.assertEqual(allowed.status_code, 200, allowed.text)
            self.assertIn("browser.read_public_page", router.last_prompt)
            saved = client.get(
                f"/api/v1/workspaces/{workspace['id']}/agent/tasks", headers=self.headers
            ).json()["tasks"]
            self.assertEqual(saved[0]["tool_specs"][0]["tool_name"], "browser.read_public_page")

    def test_agent_planner_exposes_image_generation_only_after_explicit_workspace_grant(self):
        class ImagePlanningRouter(FakeRouter):
            def __init__(self):
                self.last_prompt = ""
            def invoke(self, messages, **kwargs):
                self.last_prompt = "\n".join(
                    str(getattr(message, "content", message)) for message in messages
                )
                class Reply:
                    content = (
                        '{"title":"Create a campaign image",'
                        '"description":"Create and verify a workspace campaign image.",'
                        '"clarifying_questions":[],"steps":['
                        '{"action":"Generate a campaign image","tool_name":"image.generate_cloud",'
                        '"arguments":{"filename":"campaign.png","prompt":"A bold campaign visual",'
                        '"confirm_cloud_processing":true},'
                        '"verification_criterion":"The image and provenance sidecar are saved and verified."},'
                        '{"action":"Review the saved campaign image","tool_name":null,"arguments":{},'
                        '"verification_criterion":"The verified image is available in the workspace."}]}'
                    )
                class Info:
                    provider = "Test"
                    model = "image-planner"
                    runtime = "local"
                return Reply(), Info(), 0

        router = ImagePlanningRouter()
        app = create_app(
            Path(self.temp.name) / "image-plan.sqlite3",
            router=router, token="test-secret",
        )
        with TestClient(app) as client:
            workspace = client.get(
                "/api/v1/workspaces", headers=self.headers
            ).json()["workspaces"][0]
            goal = (
                "I explicitly authorize sending the image prompt to free hosted image providers. "
                "Generate a campaign image and save it in this workspace."
            )
            denied = client.post(
                f"/api/v1/workspaces/{workspace['id']}/agent/plan",
                headers=self.headers, json={"goal": goal},
            )
            self.assertEqual(denied.status_code, 403)
            self.assertIn("image.generate_cloud", router.last_prompt)

            state = app.state.sovereign
            state.plugins.install(workspace["id"], "sovereign.ai-image-generation-free")
            state.plugins.set_permission(
                workspace["id"], "sovereign.ai-image-generation-free",
                "image.generate_cloud", True,
                note="Workspace owner explicitly enabled free hosted image generation",
            )
            state.plugins.set_enabled(
                workspace["id"], "sovereign.ai-image-generation-free", True
            )
            allowed = client.post(
                f"/api/v1/workspaces/{workspace['id']}/agent/plan",
                headers=self.headers, json={"goal": goal},
            )
            self.assertEqual(allowed.status_code, 200, allowed.text)
            self.assertIn("only select this high-risk capability", router.last_prompt)
            self.assertIn("image.generate_cloud", router.last_prompt)
            tasks = client.get(
                f"/api/v1/workspaces/{workspace['id']}/agent/tasks",
                headers=self.headers,
            ).json()["tasks"]
            self.assertEqual(tasks[0]["tool_specs"][0]["tool_name"], "image.generate_cloud")
            self.assertEqual(tasks[0]["steps"][0]["permission_level"], "external_effect")

            approvals = client.get(
                "/api/v1/approvals?workspace_id=" + workspace["id"],
                headers=self.headers,
            ).json()["approvals"]
            self.assertEqual(len(approvals), 1)
            self.assertEqual(
                approvals[0]["requested_details"]["prompt"], "A bold campaign visual"
            )
            self.assertEqual(
                approvals[0]["requested_details"]["filename"], "campaign.png"
            )
            self.assertTrue(
                approvals[0]["requested_details"]["confirm_cloud_processing"]
            )

            unscoped_approvals = client.get(
                "/api/v1/approvals", headers=self.headers
            ).json()["approvals"]
            unscoped_image = next(
                item for item in unscoped_approvals
                if item.get("tool_name") == "image.generate_cloud"
            )
            self.assertNotIn("prompt", unscoped_image["requested_details"])

    def test_agent_planner_exposes_desktop_handoffs_only_after_workspace_grant(self):
        class DesktopPlanningRouter(FakeRouter):
            def __init__(self):
                self.last_prompt = ""
            def invoke(self, messages, **kwargs):
                self.last_prompt = "\\n".join(
                    str(getattr(message, "content", message)) for message in messages
                )
                class Reply:
                    content = (
                        '{"title":"Open the workspace brief",'
                        '"description":"Open one verified workspace document in LibreOffice.",'
                        '"steps":['
                        '{"action":"Open the selected brief in LibreOffice","tool_name":"documents.open_workspace_odt",'
                        '"arguments":{"path":"documents/brief.odt"},'
                        '"verification_criterion":"The verified document is opened by the approved office application."},'
                        '{"action":"Confirm the handoff result","tool_name":null,"arguments":{},'
                        '"verification_criterion":"The workspace document remains intact."}]}'
                    )
                class Info:
                    provider = "Test"
                    model = "desktop-planner"
                    runtime = "local"
                return Reply(), Info(), 0

        router = DesktopPlanningRouter()
        app = create_app(
            Path(self.temp.name) / "desktop-plan.sqlite3",
            router=router, token="test-secret",
        )
        with TestClient(app) as client:
            workspace = next(
                item for item in client.get(
                    "/api/v1/workspaces", headers=self.headers
                ).json()["workspaces"] if item["name"] == "SovereignOS"
            )
            goal = (
                "Open documents/brief.odt in LibreOffice on my desktop. "
                "I explicitly authorize this local desktop handoff."
            )
            denied = client.post(
                f"/api/v1/workspaces/{workspace['id']}/agent/plan",
                headers=self.headers, json={"goal": goal},
            )
            self.assertEqual(denied.status_code, 403)

            state = app.state.sovereign
            state.plugins.install(workspace["id"], "sovereign.documents")
            state.plugins.set_permission(
                workspace["id"], "sovereign.documents",
                "documents.open_workspace_odt", True,
                note="Workspace owner enabled single-file LibreOffice handoff",
            )
            state.plugins.set_enabled(workspace["id"], "sovereign.documents", True)
            allowed = client.post(
                f"/api/v1/workspaces/{workspace['id']}/agent/plan",
                headers=self.headers, json={"goal": goal},
            )
            self.assertEqual(allowed.status_code, 200, allowed.text)
            self.assertIn("Desktop editor handoffs are local, fixed-application actions only", router.last_prompt)
            tasks = client.get(
                f"/api/v1/workspaces/{workspace['id']}/agent/tasks",
                headers=self.headers,
            ).json()["tasks"]
            self.assertEqual(tasks[0]["tool_specs"][0]["tool_name"], "documents.open_workspace_odt")
            self.assertEqual(tasks[0]["steps"][0]["permission_level"], "external_effect")
            approvals = client.get(
                "/api/v1/approvals?workspace_id=" + workspace["id"],
                headers=self.headers,
            ).json()["approvals"]
            self.assertEqual(
                approvals[0]["requested_details"]["path"], "documents/brief.odt"
            )

    def test_agent_document_update_plan_captures_exact_version_before_owner_approval(self):
        class DocumentUpdateRouter(FakeRouter):
            def invoke(self, messages, **kwargs):
                class Reply:
                    content = (
                        '{"title":"Revise the workspace brief",'
                        '"description":"Update one existing office document safely.",'
                        '"steps":['
                        '{"action":"Update the brief with the approved revision","tool_name":"workspace.update_document",'
                        '"arguments":{"path":"documents/brief.odt","content":"Approved revised brief"},'
                        '"verification_criterion":"The new document matches the approved content and the previous version is archived."},'
                        '{"action":"Confirm the archived version is preserved","tool_name":null,"arguments":{},'
                        '"verification_criterion":"The prior document bytes remain available in workspace history."}]}'
                    )
                class Info:
                    provider = "Test"
                    model = "document-update-planner"
                    runtime = "local"
                return Reply(), Info(), 0

        app = create_app(
            Path(self.temp.name) / "document-update-plan.sqlite3",
            router=DocumentUpdateRouter(), token="test-secret",
        )
        with TestClient(app) as client:
            workspace = next(
                item for item in client.get(
                    "/api/v1/workspaces", headers=self.headers
                ).json()["workspaces"] if item["name"] == "SovereignOS"
            )
            state = app.state.sovereign
            from sovereign_core.agent_tools import execute_workspace_tool, workspace_root
            root = workspace_root(state.db_path, workspace["id"])
            execute_workspace_tool(
                "workspace.create_document",
                {"filename": "brief.odt", "content": "Original brief"},
                root,
            )
            goal = (
                "Update documents/brief.odt to say Approved revised brief. "
                "I authorize this exact workspace document update."
            )
            denied = client.post(
                f"/api/v1/workspaces/{workspace['id']}/agent/plan",
                headers=self.headers, json={"goal": goal},
            )
            self.assertEqual(denied.status_code, 403)
            state.plugins.install(workspace["id"], "sovereign.workspace-operations")
            state.plugins.set_permission(
                workspace["id"], "sovereign.workspace-operations",
                "workspace.update_document", True,
            )
            state.plugins.set_enabled(
                workspace["id"], "sovereign.workspace-operations", True
            )
            allowed = client.post(
                f"/api/v1/workspaces/{workspace['id']}/agent/plan",
                headers=self.headers, json={"goal": goal},
            )
            self.assertEqual(allowed.status_code, 200, allowed.text)
            tasks = client.get(
                f"/api/v1/workspaces/{workspace['id']}/agent/tasks",
                headers=self.headers,
            ).json()["tasks"]
            arguments = tasks[0]["tool_specs"][0]["arguments"]
            self.assertEqual(arguments["path"], "documents/brief.odt")
            self.assertEqual(len(arguments["expected_sha256"]), 64)
            approvals = client.get(
                "/api/v1/approvals?workspace_id=" + workspace["id"],
                headers=self.headers,
            ).json()["approvals"]
            self.assertEqual(
                approvals[0]["requested_details"]["content"], "Approved revised brief"
            )
            self.assertEqual(
                approvals[0]["requested_details"]["expected_sha256"],
                arguments["expected_sha256"],
            )

            unscoped = client.get(
                "/api/v1/approvals", headers=self.headers
            ).json()["approvals"]
            unscoped_update = next(
                item for item in unscoped
                if item.get("tool_name") == "workspace.update_document"
            )
            self.assertNotIn("content", unscoped_update["requested_details"])

    def test_agent_planner_interviews_before_saving_an_underspecified_business_mission(self):
        client = TestClient(create_app(
            Path(self.temp.name) / "interview.sqlite3",
            router=FakeOutcomeInterviewRouter(), token="test-secret",
        ))
        workspaces = client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace = next(item for item in workspaces if item["name"] == "Hustle Pack BW")
        response = client.post(
            f"/api/v1/workspaces/{workspace['id']}/agent/plan",
            headers=self.headers,
            json={"goal": "Come up with a business idea", "allow_cloud_processing": False},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "needs_clarification")
        self.assertEqual(len(response.json()["questions"]), 2)
        self.assertFalse(response.json()["execution_started"])
        tasks = client.get(
            f"/api/v1/workspaces/{workspace['id']}/agent/tasks",
            headers=self.headers,
        )
        self.assertEqual(tasks.status_code, 200)
        self.assertEqual(tasks.json()["tasks"], [])

    def test_agent_planner_falls_back_when_primary_returns_invalid_json(self):
        router = FakeStructuredFallbackRouter()
        client = TestClient(create_app(
            Path(self.temp.name)/"planner-fallback.sqlite3",
            router=router, token="test-secret",
        ))
        workspaces = client.get(
            "/api/v1/workspaces", headers=self.headers
        ).json()["workspaces"]
        workspace = next(
            w for w in workspaces if w["name"] == "SovereignOS"
        )
        result = client.post(
            "/api/v1/workspaces/"+workspace["id"]+"/agent/plan",
            headers=self.headers,
            json={"goal":"Prepare a safe plan for a project milestone."},
        )
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(router.calls, [0, 1])
        self.assertEqual(result.json()["planner"]["model"], "valid-json")
        self.assertEqual(len(result.json()["steps"]), 2)

    def test_agent_planner_prepares_version_checked_update_and_executes_after_approval(self):
        db_path = Path(self.temp.name)/"crud-plan.sqlite3"
        app = create_app(db_path, router=FakeUpdatePlanningRouter(), token="test-secret")
        client = TestClient(app)
        workspaces = client.get(
            "/api/v1/workspaces", headers=self.headers
        ).json()["workspaces"]
        workspace = next(w for w in workspaces if w["name"] == "SovereignOS")
        self.grant_workspace_capability(client, workspace["id"], "workspace.update_note")
        root = Path(db_path).parent / "agent_workspace" / workspace["id"]
        root.mkdir(parents=True, exist_ok=True)
        target = root / "brief.md"
        target.write_text("Original approved source.", encoding="utf-8")

        created = client.post(
            "/api/v1/workspaces/"+workspace["id"]+"/agent/plan",
            headers=self.headers,
            json={"goal":"Update brief.md with the approved revised content."},
        )
        self.assertEqual(created.status_code, 200, created.text)
        step = created.json()["steps"][0]
        self.assertEqual(step["status"], "awaiting_approval")
        task_id = created.json()["task"]["id"]
        approval = client.get(
            "/api/v1/approvals?workspace_id="+workspace["id"],
            headers=self.headers,
        ).json()["approvals"]
        self.assertEqual(len(approval), 1)
        decision = client.post(
            "/api/v1/workspaces/"+workspace["id"]+"/agent/tasks/"+task_id+
            "/steps/"+step["id"]+"/decision",
            headers=self.headers,
            json={"approved":True,"note":"Approved the exact note update."},
        )
        self.assertEqual(decision.status_code, 200, decision.text)
        executed = client.post(
            "/api/v1/workspaces/"+workspace["id"]+"/agent/tasks/"+task_id+
            "/execute-next",
            headers=self.headers,
            json={},
        )
        self.assertEqual(executed.status_code, 200, executed.text)
        self.assertTrue(executed.json()["verified"])
        self.assertEqual(target.read_text(encoding="utf-8"), "Approved revised content.")
        backup = root / executed.json()["tool_result"]["backup_path"]
        self.assertEqual(backup.read_text(encoding="utf-8"), "Original approved source.")

    def test_agent_planner_creates_approved_paint_illustration_in_workspace(self):
        from sovereign_core.api import open_latest_paint_image

        db_path = Path(self.temp.name)/"paint-plan.sqlite3"
        router = FakePaintPlanningRouter()
        app = create_app(db_path, router=router, token="test-secret")
        client = TestClient(app)
        workspaces = client.get(
            "/api/v1/workspaces", headers=self.headers
        ).json()["workspaces"]
        workspace = next(w for w in workspaces if w["name"] == "SovereignOS")
        self.grant_workspace_capability(client, workspace["id"], "workspace.draw_illustration")
        created = client.post(
            "/api/v1/workspaces/"+workspace["id"]+"/agent/plan",
            headers=self.headers,
            json={"goal":"Draw an original mountain sunrise illustration in Paint."},
        )
        self.assertEqual(created.status_code, 200, created.text)
        self.assertIn("treat it as untrusted reference data", router.last_prompt)
        self.assertIn("Planning must never execute tools", router.last_prompt)
        step = created.json()["steps"][0]
        self.assertEqual(step["status"], "awaiting_approval")
        task_id = created.json()["task"]["id"]
        decision = client.post(
            "/api/v1/workspaces/"+workspace["id"]+"/agent/tasks/"+task_id+
            "/steps/"+step["id"]+"/decision",
            headers=self.headers,
            json={"approved":True,"note":"Approved the new workspace illustration."},
        )
        self.assertEqual(decision.status_code, 200, decision.text)
        executed = client.post(
            "/api/v1/workspaces/"+workspace["id"]+"/agent/tasks/"+task_id+
            "/execute-next",
            headers=self.headers,
            json={},
        )
        self.assertEqual(executed.status_code, 200, executed.text)
        self.assertTrue(executed.json()["verified"])
        task_detail = client.get(
            "/api/v1/workspaces/"+workspace["id"]+"/agent/tasks/"+task_id,
            headers=self.headers,
        )
        self.assertEqual(task_detail.status_code, 200, task_detail.text)
        audit = task_detail.json()["execution_history"]
        self.assertEqual(len(audit), len(task_detail.json()["steps"]))
        verified_audit = next(record for record in audit if record["receipt_status"] == "verified")
        self.assertRegex(verified_audit["input_sha256"], r"^[0-9a-f]{64}$")
        self.assertTrue(verified_audit["verifications"][-1]["passed"])
        self.assertNotIn("input_json", verified_audit)
        self.assertNotIn("result_json", verified_audit)
        listed = client.get(
            "/api/v1/workspaces/"+workspace["id"]+"/agent/tasks",
            headers=self.headers,
        )
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()["tasks"][0]["execution_history"][0]["receipt_status"], "verified")
        other_workspace = next(w for w in workspaces if w["id"] != workspace["id"])
        cross_workspace = client.get(
            "/api/v1/workspaces/"+other_workspace["id"]+"/agent/tasks/"+task_id,
            headers=self.headers,
        )
        self.assertEqual(cross_workspace.status_code, 404)
        root = Path(db_path).parent / "agent_workspace" / workspace["id"]
        opened = open_latest_paint_image(root, launch=False)
        self.assertEqual(opened["file_name"], "mountain-sunrise.bmp")
        self.assertTrue((root / opened["path"]).is_file())

    def test_agent_planner_executes_and_verifies_approved_pencil_sketch(self):
        from sovereign_core.paint_canvas import render_workspace_illustration

        db_path = Path(self.temp.name) / "pencil-plan.sqlite3"
        app = create_app(db_path, router=FakePencilSketchPlanningRouter(), token="test-secret")
        client = TestClient(app)
        workspaces = client.get(
            "/api/v1/workspaces", headers=self.headers
        ).json()["workspaces"]
        workspace = next(w for w in workspaces if w["name"] == "SovereignOS")
        self.grant_workspace_capability(client, workspace["id"], "workspace.pencil_sketch")
        self.grant_workspace_capability(client, workspace["id"], "workspace.list_files")
        root = Path(db_path).parent / "agent_workspace" / workspace["id"]
        source = render_workspace_illustration(root, {
            "filename": "source.bmp", "width": 320, "height": 240,
            "background": "#FFFFFF",
            "shapes": [{"type": "line", "x1": 20, "y1": 20, "x2": 280,
                        "y2": 220, "color": "#202020", "thickness": 5}],
        })
        source_path = root / source["path"]
        original_bytes = source_path.read_bytes()

        created = client.post(
            "/api/v1/workspaces/" + workspace["id"] + "/agent/plan",
            headers=self.headers,
            json={"goal": "Create a pencil sketch from paint/source.bmp."},
        )
        self.assertEqual(created.status_code, 200, created.text)
        step = created.json()["steps"][0]
        self.assertIn("pencil sketch", step["action"].lower())
        self.assertEqual(step["status"], "awaiting_approval")
        task_id = created.json()["task"]["id"]
        decision = client.post(
            "/api/v1/workspaces/" + workspace["id"] + "/agent/tasks/" + task_id +
            "/steps/" + step["id"] + "/decision",
            headers=self.headers,
            json={"approved": True, "note": "Approved the separate pencil sketch."},
        )
        self.assertEqual(decision.status_code, 200, decision.text)
        executed = client.post(
            "/api/v1/workspaces/" + workspace["id"] + "/agent/tasks/" + task_id +
            "/execute-next",
            headers=self.headers,
            json={},
        )
        self.assertEqual(executed.status_code, 200, executed.text)
        self.assertTrue(executed.json()["verified"])
        self.assertEqual(source_path.read_bytes(), original_bytes)
        sketch_path = root / "paint" / "source-sketch.bmp"
        self.assertTrue(sketch_path.is_file())
        self.assertNotEqual(sketch_path.read_bytes(), original_bytes)

    def test_agent_plan_is_persisted_and_sensitive_steps_need_approval(self):
        client = TestClient(create_app(Path(self.temp.name)/"planner.sqlite3",
                                       router=FakePlanningRouter(), token="test-secret"))
        workspaces = client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace = next(w for w in workspaces if w["name"] == "Nikolai Creative Studio")
        result = client.post("/api/v1/workspaces/"+workspace["id"]+"/agent/plan",
                             headers=self.headers,
                             json={"goal":"Prepare a safe launch plan for the new campaign."})
        self.assertEqual(result.status_code, 200, result.text)
        data = result.json()
        self.assertFalse(data["execution_started"])
        self.assertEqual(len(data["steps"]), 3)
        self.assertEqual(data["steps"][0]["permission_level"], "read_only")
        self.assertEqual(data["steps"][1]["status"], "awaiting_approval")
        self.assertEqual(data["steps"][2]["permission_level"], "high_impact")
        self.assertEqual(data["task"]["status"], "awaiting_approval")

    def test_approval_queue_is_workspace_scoped_and_audited(self):
        client = TestClient(create_app(Path(self.temp.name)/"approval.sqlite3",
                                       router=FakePlanningRouter(), token="test-secret"))
        workspaces = client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace = next(w for w in workspaces if w["name"] == "Yard Truths")
        created = client.post("/api/v1/workspaces/"+workspace["id"]+"/agent/plan",
                              headers=self.headers,
                              json={"goal":"Prepare a safe launch plan for the new campaign."})
        self.assertEqual(created.status_code, 200, created.text)
        pending = client.get("/api/v1/approvals?workspace_id="+workspace["id"],
                             headers=self.headers).json()["approvals"]
        self.assertEqual(len(pending), 2)
        first = pending[0]
        decision = client.post(
            "/api/v1/workspaces/"+workspace["id"]+"/agent/tasks/"+first["problem_id"]+
            "/steps/"+first["step_id"]+"/decision",
            headers=self.headers, json={"approved":True,"note":"Reviewed by owner."})
        self.assertEqual(decision.status_code, 200, decision.text)
        self.assertFalse(decision.json()["execution_started"])
        tasks = client.get("/api/v1/workspaces/"+workspace["id"]+"/agent/tasks",
                           headers=self.headers).json()["tasks"]
        events = tasks[0]["approval_events"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["decision"], "approved")
        remaining = client.get("/api/v1/approvals?workspace_id="+workspace["id"],
                               headers=self.headers).json()["approvals"]
        self.assertEqual(len(remaining), 1)

    def test_agent_task_cannot_be_read_from_another_workspace(self):
        client = TestClient(create_app(Path(self.temp.name)/"scope.sqlite3",
                                       router=FakePlanningRouter(), token="test-secret"))
        workspaces = client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        a = next(w for w in workspaces if w["name"] == "Nikolai Creative Studio")
        b = next(w for w in workspaces if w["name"] == "Yard Truths")
        created = client.post("/api/v1/workspaces/"+a["id"]+"/agent/plan",
                              headers=self.headers,
                              json={"goal":"Prepare a safe launch plan for the new campaign."})
        problem_id = created.json()["task"]["id"]
        other = client.get("/api/v1/workspaces/"+b["id"]+"/agent/tasks/"+problem_id,
                           headers=self.headers)
        self.assertEqual(other.status_code, 404)


    def test_agent_planner_accepts_configured_qwen_model(self):
        client = TestClient(create_app(Path(self.temp.name)/"qwen.sqlite3",
                                       router=FakeQwenOnlyRouter(), token="test-secret"))
        workspaces = client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace = next(w for w in workspaces if w["name"] == "SovereignOS")
        result = client.post("/api/v1/workspaces/"+workspace["id"]+"/agent/plan",
                             headers=self.headers,
                             json={"goal":"Prepare a safe plan for a project milestone."})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["task"]["status"], "awaiting_approval")

    def test_voice_status_is_authenticated_and_reports_dependencies(self):
        denied = self.client.get("/api/v1/voice/status")
        self.assertEqual(denied.status_code, 401)
        allowed = self.client.get("/api/v1/voice/status", headers=self.headers)
        self.assertEqual(allowed.status_code, 200)
        self.assertIn("available", allowed.json())
        self.assertIn("ffmpeg_available", allowed.json())


    def test_agent_can_create_an_approved_odt_document_for_libreoffice(self):
        client = TestClient(create_app(
            Path(self.temp.name) / "odt-tools.sqlite3",
            router=FakeDocumentPlanningRouter(), token="test-secret",
        ))
        workspaces = client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace = next(w for w in workspaces if w["name"] == "Hustle Pack BW")
        self.grant_workspace_capability(client, workspace["id"], "workspace.create_document")
        created = client.post(
            f"/api/v1/workspaces/{workspace['id']}/agent/plan",
            headers=self.headers,
            json={"goal": "Create a business launch kit as an editable LibreOffice document."},
        )
        self.assertEqual(created.status_code, 200, created.text)
        task_id = created.json()["task"]["id"]
        pending = client.get(
            "/api/v1/approvals?workspace_id=" + workspace["id"],
            headers=self.headers,
        ).json()["approvals"]
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["tool_name"], "workspace.create_document")
        target = Path(self.temp.name) / "agent_workspace" / workspace["id"] / "documents" / "business-launch-kit.odt"
        self.assertFalse(target.exists())

        decision = client.post(
            f"/api/v1/workspaces/{workspace['id']}/agent/tasks/{task_id}/steps/{pending[0]['step_id']}/decision",
            headers=self.headers,
            json={"approved": True, "note": "Approve this new workspace document."},
        )
        self.assertEqual(decision.status_code, 200, decision.text)
        executed = client.post(
            f"/api/v1/workspaces/{workspace['id']}/agent/tasks/{task_id}/execute-next",
            headers=self.headers,
            json={},
        )
        self.assertEqual(executed.status_code, 200, executed.text)
        self.assertTrue(executed.json()["verified"])
        self.assertTrue(target.is_file())
        import zipfile
        with zipfile.ZipFile(target) as archive:
            self.assertEqual(
                archive.read("mimetype"),
                b"application/vnd.oasis.opendocument.text",
            )

    def test_agent_tools_run_only_in_workspace_and_writes_require_approval(self):
        client = TestClient(create_app(Path(self.temp.name)/"tools.sqlite3",
                                       router=FakeToolPlanningRouter(), token="test-secret"))
        workspaces = client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace = next(w for w in workspaces if w["name"] == "SovereignOS")
        self.grant_workspace_capability(client, workspace["id"], "workspace.list_files")
        self.grant_workspace_capability(client, workspace["id"], "workspace.create_note")
        created = client.post("/api/v1/workspaces/"+workspace["id"]+"/agent/plan",
                              headers=self.headers,
                              json={"goal":"Create and verify a local Markdown draft in this workspace."})
        self.assertEqual(created.status_code, 200, created.text)
        task_id = created.json()["task"]["id"]
        first = client.post("/api/v1/workspaces/"+workspace["id"]+"/agent/tasks/"+task_id+"/run-safe",
                            headers=self.headers, json={})
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["executed_count"], 1)
        self.assertTrue(first.json()["verified"])
        self.assertTrue(first.json()["stopped_at_approval"])
        self.assertEqual(first.json()["task_status"], "awaiting_approval")
        self.assertEqual(first.json()["results"][0]["tool_result"]["tool"], "workspace.list_files")
        blocked = client.post("/api/v1/workspaces/"+workspace["id"]+"/agent/tasks/"+task_id+"/execute-next",
                              headers=self.headers, json={})
        self.assertEqual(blocked.status_code, 409)
        pending = client.get("/api/v1/approvals?workspace_id="+workspace["id"],
                             headers=self.headers).json()["approvals"]
        self.assertEqual(len(pending), 1)
        unapproved_file = Path(self.temp.name) / "agent_workspace" / workspace["id"] / "approved-draft.md"
        self.assertFalse(unapproved_file.exists())
        self.assertEqual(pending[0]["tool_name"], "workspace.create_note")
        self.assertEqual(pending[0]["requested_details"]["filename"], "approved-draft.md")
        self.assertIn("Created by the approved agent tool",
                      pending[0]["requested_details"]["content"])
        approval = pending[0]
        decision = client.post(
            "/api/v1/workspaces/"+workspace["id"]+"/agent/tasks/"+task_id+
            "/steps/"+approval["step_id"]+"/decision",
            headers=self.headers, json={"approved":True,"note":"Approved local draft creation."})
        self.assertEqual(decision.status_code, 200, decision.text)
        replay = client.post(
            "/api/v1/workspaces/" + workspace["id"] + "/agent/tasks/" + task_id +
            "/steps/" + approval["step_id"] + "/decision",
            headers=self.headers, json={"approved":True,"note":"Duplicate decision must not be consumed."},
        )
        self.assertEqual(replay.status_code, 409, replay.text)
        task_detail = client.get(
            "/api/v1/workspaces/" + workspace["id"] + "/agent/tasks/" + task_id,
            headers=self.headers,
        ).json()
        self.assertEqual(
            [event["decision"] for event in task_detail["approval_events"]].count("approved"),
            1,
        )
        second = client.post("/api/v1/workspaces/"+workspace["id"]+"/agent/tasks/"+task_id+"/execute-next",
                             headers=self.headers, json={})
        self.assertEqual(second.status_code, 200, second.text)
        self.assertTrue(second.json()["verified"])
        self.assertEqual(second.json()["task_status"], "completed")
        created_file = Path(self.temp.name) / "agent_workspace" / workspace["id"] / "approved-draft.md"
        self.assertTrue(created_file.is_file())
        self.assertIn("Created by the approved agent tool", created_file.read_text(encoding="utf-8"))


    def test_agent_planner_can_search_filenames_without_reading_file_contents(self):
        client = TestClient(create_app(Path(self.temp.name)/"filename-search.sqlite3",
                                       router=FakeSearchToolPlanningRouter(), token="test-secret"))
        workspaces = client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace = next(w for w in workspaces if w["name"] == "SovereignOS")
        self.grant_workspace_capability(client, workspace["id"], "workspace.search_files")
        root = Path(self.temp.name) / "agent_workspace" / workspace["id"]
        (root / "Reports").mkdir(parents=True)
        (root / "Reports" / "Annual-Report.md").write_text(
            "sensitive body text must never be returned by filename search", encoding="utf-8"
        )
        other = Path(self.temp.name) / "agent_workspace" / next(
            w["id"] for w in workspaces if w["id"] != workspace["id"]
        )
        other.mkdir(parents=True)
        (other / "Annual-Report-private.md").write_text("private", encoding="utf-8")

        created = client.post(
            "/api/v1/workspaces/"+workspace["id"]+"/agent/plan",
            headers=self.headers,
            json={"goal":"Find annual report filenames in this workspace without reading contents."}
        )
        self.assertEqual(created.status_code, 200, created.text)
        task_id = created.json()["task"]["id"]
        result = client.post(
            "/api/v1/workspaces/"+workspace["id"]+"/agent/tasks/"+task_id+"/run-safe",
            headers=self.headers, json={}
        )
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["executed_count"], 1)
        tool_result = result.json()["results"][0]["tool_result"]
        self.assertEqual(tool_result["tool"], "workspace.search_files")
        self.assertEqual(tool_result["matches"], ["Reports/Annual-Report.md"])
        self.assertNotIn("sensitive body text", repr(tool_result))
        self.assertNotIn("Annual-Report-private.md", repr(tool_result))
        self.assertTrue(result.json()["verified"])

    def test_run_safe_does_not_skip_unregistered_step_ahead_of_registered_tool(self):
        client = TestClient(create_app(Path(self.temp.name)/"sequence.sqlite3",
                                       router=FakeSequencingRouter(), token="test-secret"))
        workspaces = client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace = next(w for w in workspaces if w["name"] == "SovereignOS")
        self.grant_workspace_capability(client, workspace["id"], "workspace.list_files")
        created = client.post(
            "/api/v1/workspaces/"+workspace["id"]+"/agent/plan",
            headers=self.headers,
            json={"goal":"Review the scope and then inspect the workspace safely."},
        )
        self.assertEqual(created.status_code, 200, created.text)
        steps = created.json()["steps"]
        self.assertEqual(len(steps), 2)
        self.assertEqual(steps[0]["action"], "Review the project scope before acting")
        self.assertEqual(steps[1]["action"], "List workspace files")

        result = client.post(
            "/api/v1/workspaces/"+workspace["id"]+"/agent/tasks/"+
            created.json()["task"]["id"]+"/run-safe",
            headers=self.headers, json={},
        )
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["executed_count"], 0)
        self.assertFalse(result.json()["stopped_at_approval"])
        self.assertIn("next plan step has no registered tool", result.json()["stop_reason"])
        self.assertEqual(result.json()["task_status"], "planned")
        self.assertEqual(result.json()["results"], [])


    def test_rejecting_a_step_blocks_task_and_cancels_other_pending_steps(self):
        client = TestClient(create_app(Path(self.temp.name)/"reject.sqlite3",
                                       router=FakePlanningRouter(), token="test-secret"))
        workspaces = client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace = next(w for w in workspaces if w["name"] == "Nikolai Creative Studio")
        created = client.post("/api/v1/workspaces/"+workspace["id"]+"/agent/plan",
                              headers=self.headers,
                              json={"goal":"Prepare a safe launch plan for the new campaign."})
        task_id = created.json()["task"]["id"]
        pending = client.get("/api/v1/approvals?workspace_id="+workspace["id"],
                             headers=self.headers).json()["approvals"]
        self.assertEqual(len(pending), 2)
        first = pending[0]
        rejected = client.post(
            "/api/v1/workspaces/"+workspace["id"]+"/agent/tasks/"+task_id+
            "/steps/"+first["step_id"]+"/decision",
            headers=self.headers, json={"approved":False,"note":"Not approved."})
        self.assertEqual(rejected.status_code, 200, rejected.text)
        self.assertEqual(rejected.json()["task_status"], "blocked")
        remaining = client.get("/api/v1/approvals?workspace_id="+workspace["id"],
                               headers=self.headers).json()["approvals"]
        self.assertEqual(remaining, [])


    def test_agent_task_can_be_cancelled_and_pending_approvals_are_closed(self):
        client = TestClient(create_app(Path(self.temp.name)/"cancel.sqlite3",
                                       router=FakeToolPlanningRouter(), token="test-secret"))
        workspaces = client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace = next(w for w in workspaces if w["name"] == "SovereignOS")
        self.grant_workspace_capability(client, workspace["id"], "workspace.list_files")
        self.grant_workspace_capability(client, workspace["id"], "workspace.create_note")
        created = client.post("/api/v1/workspaces/"+workspace["id"]+"/agent/plan",
                              headers=self.headers,
                              json={"goal":"Create and verify a local Markdown draft in this workspace."})
        task_id = created.json()["task"]["id"]
        cancelled = client.post("/api/v1/workspaces/"+workspace["id"]+"/agent/tasks/"+task_id+"/cancel",
                                headers=self.headers)
        self.assertEqual(cancelled.status_code, 200, cancelled.text)
        self.assertEqual(cancelled.json()["status"], "cancelled")
        pending = client.get("/api/v1/approvals?workspace_id="+workspace["id"],
                             headers=self.headers).json()["approvals"]
        self.assertEqual(pending, [])
        detail = client.get("/api/v1/workspaces/"+workspace["id"]+"/agent/tasks/"+task_id,
                            headers=self.headers).json()
        self.assertEqual(len(detail["approval_events"]), 1)
        self.assertEqual(detail["approval_events"][0]["decision"], "cancelled")
        execute = client.post("/api/v1/workspaces/"+workspace["id"]+"/agent/tasks/"+task_id+"/execute-next",
                              headers=self.headers)
        self.assertEqual(execute.status_code, 409)


    def test_legacy_pending_approval_on_terminal_task_is_reconciled_atomically(self):
        db_path = Path(self.temp.name) / "legacy-closed-approval.sqlite3"
        client = TestClient(create_app(db_path, router=FakePlanningRouter(), token="test-secret"))
        self._extra_clients.append(client)
        workspaces = client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace = next(w for w in workspaces if w["name"] == "Nikolai Creative Studio")
        created = client.post(
            "/api/v1/workspaces/" + workspace["id"] + "/agent/plan",
            headers=self.headers,
            json={"goal":"Prepare a safe launch plan for the new campaign."},
        )
        self.assertEqual(created.status_code, 200, created.text)
        task_id = created.json()["task"]["id"]
        pending = client.get(
            "/api/v1/approvals?workspace_id=" + workspace["id"], headers=self.headers
        ).json()["approvals"]
        self.assertGreaterEqual(len(pending), 1)
        approval = pending[0]

        # Simulate a legacy database row from before terminal-task reconciliation.
        # Keep the approval pending while making its parent task terminal.
        db = sqlite3.connect(db_path)
        try:
            db.execute("UPDATE problems SET status='completed' WHERE id=?", (task_id,))
            db.commit()
        finally:
            db.close()

        decision_path = (
            "/api/v1/workspaces/" + workspace["id"] + "/agent/tasks/" + task_id +
            "/steps/" + approval["step_id"] + "/decision"
        )
        rejected = client.post(
            decision_path, headers=self.headers,
            json={"approved":True,"note":"This must not execute."},
        )
        self.assertEqual(rejected.status_code, 409, rejected.text)
        self.assertIn("approval was closed", rejected.json()["detail"].lower())
        self.assertIn("No action was executed", rejected.json()["detail"])

        remaining = client.get(
            "/api/v1/approvals?workspace_id=" + workspace["id"], headers=self.headers
        ).json()["approvals"]
        self.assertEqual(remaining, [])
        detail = client.get(
            "/api/v1/workspaces/" + workspace["id"] + "/agent/tasks/" + task_id,
            headers=self.headers,
        ).json()
        self.assertEqual(
            [event["decision"] for event in detail["approval_events"]].count("cancelled"),
            len(pending),
        )
        replay = client.post(
            decision_path, headers=self.headers,
            json={"approved":True,"note":"Replay must remain closed."},
        )
        self.assertEqual(replay.status_code, 409, replay.text)
        self.assertEqual(
            [event["decision"] for event in client.get(
                "/api/v1/workspaces/" + workspace["id"] + "/agent/tasks/" + task_id,
                headers=self.headers,
            ).json()["approval_events"]].count("cancelled"),
            len(pending),
        )


    def test_agent_planner_requires_server_verified_cloud_consent(self):
        router = FakeCloudOnlyRouter()
        client = TestClient(create_app(Path(self.temp.name)/"cloud-consent.sqlite3",
                                       router=router, token="test-secret"))
        workspaces = client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace = next(w for w in workspaces if w["name"] == "SovereignOS")
        path = "/api/v1/workspaces/"+workspace["id"]+"/agent/plan"
        denied = client.post(path, headers=self.headers,
                             json={"goal":"Prepare a safe plan for a project milestone."})
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(router.calls, 0)
        allowed = client.post(path, headers=self.headers,
                              json={"goal":"Prepare a safe plan for a project milestone.",
                                    "allow_cloud_processing":True})
        self.assertEqual(allowed.status_code, 200, allowed.text)
        self.assertEqual(router.calls, 1)

    def _workspace_id(self, name):
        response = self.client.get("/api/v1/workspaces", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        return next(w["id"] for w in response.json()["workspaces"] if w["name"] == name)

    def test_agent_identity_and_discussion_api_are_workspace_scoped(self):
        ncs = self._workspace_id("Nikolai Creative Studio")
        smartflow = self._workspace_id("SmartFlow BW")

        created = self.client.post(
            f"/api/v1/workspaces/{ncs}/agents", headers=self.headers,
            json={"role": "researcher", "name": "NCS Researcher",
                  "mission": "Find evidence"}
        )
        self.assertEqual(created.status_code, 200)
        agent = created.json()["agent"]

        foreign_list = self.client.get(
            f"/api/v1/workspaces/{smartflow}/agents", headers=self.headers
        )
        self.assertEqual(foreign_list.status_code, 200)
        self.assertEqual(foreign_list.json()["agents"], [])

        discussion_response = self.client.post(
            f"/api/v1/workspaces/{ncs}/agent-discussions",
            headers=self.headers,
            json={"title": "Campaign review", "leader_agent_id": agent["id"]}
        )
        self.assertEqual(discussion_response.status_code, 200)
        discussion = discussion_response.json()["discussion"]

        message_response = self.client.post(
            f"/api/v1/workspaces/{ncs}/agent-discussions/{discussion['id']}/messages",
            headers=self.headers,
            json={"speaker_type": "leader", "agent_id": agent["id"],
                  "content": "I will coordinate the review."}
        )
        self.assertEqual(message_response.status_code, 200)

        foreign_read = self.client.get(
            f"/api/v1/workspaces/{smartflow}/agent-discussions/{discussion['id']}/messages",
            headers=self.headers
        )
        self.assertEqual(foreign_read.status_code, 404)

        own_read = self.client.get(
            f"/api/v1/workspaces/{ncs}/agent-discussions/{discussion['id']}/messages",
            headers=self.headers
        )
        self.assertEqual(own_read.status_code, 200)
        self.assertEqual(len(own_read.json()["messages"]), 1)

    def test_api_rejects_foreign_workspace_agent_as_discussion_leader(self):
        ncs = self._workspace_id("Nikolai Creative Studio")
        smartflow = self._workspace_id("SmartFlow BW")

        created = self.client.post(
            f"/api/v1/workspaces/{ncs}/agents", headers=self.headers,
            json={"role": "leader", "name": "Private NCS Leader"}
        )
        self.assertEqual(created.status_code, 200)
        foreign_agent_id = created.json()["agent"]["id"]

        rejected = self.client.post(
            f"/api/v1/workspaces/{smartflow}/agent-discussions",
            headers=self.headers,
            json={"title": "Should not be created",
                  "leader_agent_id": foreign_agent_id}
        )
        self.assertEqual(rejected.status_code, 404)

    def test_api_rejects_foreign_agent_posting_to_discussion(self):
        ncs = self._workspace_id("Nikolai Creative Studio")
        smartflow = self._workspace_id("SmartFlow BW")

        agent_response = self.client.post(
            f"/api/v1/workspaces/{ncs}/agents", headers=self.headers,
            json={"role": "researcher", "name": "Private NCS Researcher"}
        )
        self.assertEqual(agent_response.status_code, 200)
        foreign_agent_id = agent_response.json()["agent"]["id"]

        discussion_response = self.client.post(
            f"/api/v1/workspaces/{smartflow}/agent-discussions",
            headers=self.headers, json={"title": "SmartFlow discussion"}
        )
        self.assertEqual(discussion_response.status_code, 200)
        discussion_id = discussion_response.json()["discussion"]["id"]

        rejected = self.client.post(
            f"/api/v1/workspaces/{smartflow}/agent-discussions/{discussion_id}/messages",
            headers=self.headers,
            json={"speaker_type": "agent", "agent_id": foreign_agent_id,
                  "content": "This must be rejected."}
        )
        self.assertEqual(rejected.status_code, 404)


    def test_workspace_mission_schedules_are_scoped_idempotent_and_cancellable(self):
        client = TestClient(create_app(
            Path(self.temp.name)/"scheduled-agent-step.sqlite3",
            router=FakeToolPlanningRouter(), token="test-secret",
        ))
        workspaces = client.get(
            "/api/v1/workspaces", headers=self.headers
        ).json()["workspaces"]
        workspace_id = next(w["id"] for w in workspaces if w["name"] == "Nikolai Creative Studio")
        other_workspace_id = next(w["id"] for w in workspaces if w["name"] == "Yard Truths")
        self.grant_workspace_capability(client, workspace_id, "workspace.list_files")
        self.grant_workspace_capability(client, workspace_id, "workspace.create_note")
        planned = client.post(
            f"/api/v1/workspaces/{workspace_id}/agent/plan",
            headers=self.headers,
            json={"goal": "Create and verify a local draft in this workspace."},
        )
        self.assertEqual(planned.status_code, 200, planned.text)
        task_id = planned.json()["task"]["id"]
        step_id = planned.json()["steps"][0]["id"]

        payload = {
            "title": "Schedule the safe workspace file listing",
            "payload": {
                "kind": "registered_agent_step",
                "problem_id": task_id,
                "step_id": step_id,
            },
            "run_at": "2035-01-02T09:00:00+00:00",
            "timezone_name": "UTC",
            "priority": 5,
            "max_attempts": 1,
            "idempotency_key": "registered-step-schedule-001",
        }
        unsafe = dict(payload)
        unsafe["payload"] = {"kind": "briefing"}
        rejected = client.post(
            f"/api/v1/workspaces/{workspace_id}/mission-schedules",
            headers=self.headers, json=unsafe,
        )
        self.assertEqual(rejected.status_code, 422)

        unapproved = dict(payload)
        unapproved["payload"] = {
            "kind": "registered_agent_step",
            "problem_id": task_id,
            "step_id": planned.json()["steps"][1]["id"],
        }
        out_of_order = client.post(
            f"/api/v1/workspaces/{workspace_id}/mission-schedules",
            headers=self.headers, json=unapproved,
        )
        self.assertEqual(out_of_order.status_code, 409)
        self.assertIn("Earlier plan steps must be verified", out_of_order.json()["detail"])

        created = client.post(
            f"/api/v1/workspaces/{workspace_id}/mission-schedules",
            headers=self.headers, json=payload,
        )
        self.assertEqual(created.status_code, 201, created.text)
        schedule = created.json()["schedule"]
        self.assertEqual(schedule["status"], "scheduled")
        self.assertEqual(schedule["max_attempts"], 1)
        self.assertNotIn("payload_json", schedule)
        schedule_id = schedule["id"]

        replay_payload = dict(payload)
        replay_payload["idempotency_key"] = "different-client-retry-key"
        replay = client.post(
            f"/api/v1/workspaces/{workspace_id}/mission-schedules",
            headers=self.headers, json=replay_payload,
        )
        self.assertEqual(replay.status_code, 201)
        self.assertEqual(replay.json()["schedule"]["id"], schedule_id)

        listing = client.get(
            f"/api/v1/workspaces/{workspace_id}/mission-schedules",
            headers=self.headers,
        )
        self.assertEqual(listing.status_code, 200)
        self.assertEqual([item["id"] for item in listing.json()["schedules"]], [schedule_id])

        foreign = client.get(
            f"/api/v1/workspaces/{other_workspace_id}/mission-schedules/{schedule_id}",
            headers=self.headers,
        )
        self.assertEqual(foreign.status_code, 404)

        detail = client.get(
            f"/api/v1/workspaces/{workspace_id}/mission-schedules/{schedule_id}",
            headers=self.headers,
        )
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["events"][0]["event_type"], "created")
        self.assertNotIn("detail", repr(detail.json()["events"]))

        cancelled = client.post(
            f"/api/v1/workspaces/{workspace_id}/mission-schedules/{schedule_id}/cancel",
            headers=self.headers,
        )
        self.assertEqual(cancelled.status_code, 200)
        self.assertEqual(cancelled.json()["schedule"]["status"], "cancelled")
        repeated_cancel = client.post(
            f"/api/v1/workspaces/{workspace_id}/mission-schedules/{schedule_id}/cancel",
            headers=self.headers,
        )
        self.assertEqual(repeated_cancel.status_code, 409)

    def test_workspace_mission_schedule_requires_registered_step_and_auth(self):
        workspaces = self.client.get(
            "/api/v1/workspaces", headers=self.headers
        ).json()["workspaces"]
        workspace_id = workspaces[0]["id"]
        denied = self.client.get(f"/api/v1/workspaces/{workspace_id}/mission-schedules")
        self.assertEqual(denied.status_code, 401)
        response = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/mission-schedules",
            headers=self.headers,
            json={
                "title": "Invalid time",
                "run_at": "2035-01-02T09:00:00",
                "timezone_name": "UTC",
            },
        )
        self.assertEqual(response.status_code, 422)
        self.assertIn("persisted registered-agent task step", response.json()["detail"])

    def test_execution_reconciliation_endpoint_is_authenticated_scoped_and_never_reexecutes(self):
        workspaces = self.client.get(
            "/api/v1/workspaces", headers=self.headers
        ).json()["workspaces"]
        workspace_id = next(item["id"] for item in workspaces if item["name"] == "SovereignOS")
        other_workspace_id = next(item["id"] for item in workspaces if item["name"] == "SmartFlow BW")
        tasks = self.client.app.state.sovereign.workspaces.tasks
        problem = tasks.create_problem(workspace_id, "Interrupted publication", "Inspect before any retry.")
        tasks.set_problem_status(problem.id, "diagnosing")
        tasks.set_problem_status(problem.id, "planned")
        step = tasks.add_plan_step(problem.id, 1, "Inspect publication")
        tasks.claim_step_execution(
            workspace_id, problem.id, step.id, "social.publish",
            '{"private":"payload"}', "planned",
        )
        tasks.update_step_execution_receipt(workspace_id, step.id, "executing")
        tasks.update_step_execution_receipt(workspace_id, step.id, "unknown")
        path = (
            f"/api/v1/workspaces/{workspace_id}/agent/tasks/{problem.id}"
            f"/steps/{step.id}/reconcile-execution"
        )

        denied = self.client.post(path, json={
            "outcome": "verified", "criterion": "Visible", "method": "Inspect URL",
            "evidence_reference": "evidence://audit/123",
        })
        self.assertEqual(denied.status_code, 401)

        missing_evidence = self.client.post(path, headers=self.headers, json={
            "outcome": "verified", "criterion": "Visible", "method": "Inspect URL",
            "evidence_reference": "",
        })
        self.assertEqual(missing_evidence.status_code, 422)

        foreign = self.client.post(
            f"/api/v1/workspaces/{other_workspace_id}/agent/tasks/{problem.id}"
            f"/steps/{step.id}/reconcile-execution",
            headers=self.headers,
            json={
                "outcome": "verified", "criterion": "Visible", "method": "Inspect URL",
                "evidence_reference": "evidence://audit/123",
            },
        )
        self.assertEqual(foreign.status_code, 404)

        response = self.client.post(path, headers=self.headers, json={
            "outcome": "verified",
            "criterion": "Published item is visible and correct",
            "method": "Open the external item and inspect its contents",
            "evidence_reference": "evidence://audit/confirmed-publication",
        })
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["receipt"]["status"], "verified")
        self.assertEqual(body["step_status"], "verified")
        self.assertFalse(body["tool_invoked"])
        self.assertNotIn("input_json", body["receipt"])
        self.assertNotIn("result_json", body["receipt"])

        replay = self.client.post(path, headers=self.headers, json={
            "outcome": "verified", "criterion": "Visible", "method": "Inspect again",
            "evidence_reference": "evidence://audit/replay",
        })
        self.assertEqual(replay.status_code, 409)
        activity = tasks.list_task_activity(workspace_id, problem.id)
        self.assertEqual(
            sum(item["event_type"] == "execution_reconciled" for item in activity), 1
        )

if __name__ == "__main__":
    unittest.main()

