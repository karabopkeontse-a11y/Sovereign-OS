"""REST API authentication, workspace isolation and IoT safety tests."""
import tempfile
import gc
import json
import sqlite3
import unittest
from pathlib import Path
try:
    import httpx  # noqa: F401
    from fastapi.testclient import TestClient
    from sovereign_core.api import create_app, open_workspace_document, open_latest_paint_image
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
        self.last_stream_messages = messages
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
        self.last_messages = messages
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

    def invoke(self, messages, **kwargs):
        index = kwargs.get("start_index", 0)
        candidate = self.candidates[index]
        class Reply:
            content = (
                "This specialist reviewed the workspace goal, identified the main constraints, "
                "and prepared a practical recommendation with evidence, risks and concrete next steps."
            )
        return Reply(), candidate.info, index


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
                '"description":"Create a complete ODT launch document in the active workspace and independently read it back.",'
                '"steps":[{"action":"Create the approved business launch document",'
                '"tool_name":"workspace.create_document",'
                '"arguments":{"filename":"business-launch-kit.odt",'
                '"content":"Business launch kit\\nTarget customer: local households.\\nOffer: weekly delivery."},'
                '"verification_criterion":"The ODT package is valid and saved in the active workspace documents folder."},'
                '{"action":"Read back the created document and verify its workspace file is present",'
                '"tool_name":"workspace.search_files",'
                '"arguments":{"query":"business-launch-kit.odt","limit":5,"expected_filename":"business-launch-kit.odt"},'
                '"verification_criterion":"The created ODT is discoverable by exact filename in the active workspace."}]}'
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
                       '"arguments":{"filename":"approved-draft.md","content":"# Local draft\\nCreated by the approved agent tool."},'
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
        self.client = TestClient(create_app(
            Path(self.temp.name)/"api.sqlite3",
            router=FakeRouter(), token="test-secret",
            enable_responsibility_worker=False,
        ))
        self.client.__enter__()
        self.headers = {"Authorization":"Bearer test-secret"}
    def tearDown(self):
        for client in self._extra_clients:
            client.close()
        self._extra_clients.clear()
        self.client.__exit__(None, None, None)
        self.client = None
        # TestClient/FastAPI and streaming response generators can retain
        # short-lived SQLite handles in reference cycles on Windows.
        gc.collect()
        self.temp.cleanup()
    def test_workspace_image_upload_is_authenticated_validated_and_workspace_scoped(self):
        import io
        from PIL import Image
        workspaces = self.client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace_id = workspaces[0]["id"]
        denied = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/images",
            headers={"X-File-Name": "upload.png", "Content-Type": "image/png"},
            content=b"not authenticated",
        )
        self.assertEqual(denied.status_code, 401)
        png_buffer = io.BytesIO()
        Image.new("RGB", (2, 3), (20, 80, 140)).save(png_buffer, format="PNG")
        png = png_buffer.getvalue()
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
        self.assertEqual(response.json()["source_format"], "PNG")

        # Other common image formats are decoded and normalised to PNG.
        jpeg_buffer = io.BytesIO()
        Image.new("RGB", (4, 5), (180, 60, 20)).save(jpeg_buffer, format="JPEG")
        converted = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/images",
            headers={**self.headers, "X-File-Name": "from-camera.jpeg", "Content-Type": "image/jpeg"},
            content=jpeg_buffer.getvalue(),
        )
        self.assertEqual(converted.status_code, 201, converted.text)
        self.assertEqual(converted.json()["path"], "paint/from-camera.png")
        self.assertEqual(converted.json()["source_format"], "JPEG")
        self.assertEqual(converted.json()["format"], "PNG")

        preview = self.client.get(
            f"/api/v1/workspaces/{workspace_id}/images/paint/upload.png",
            headers=self.headers,
        )
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.headers["content-type"], "image/png")
        self.assertTrue(preview.content.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(preview.headers["cache-control"], "private, no-store")
        media_preview = self.client.get(
            f"/api/v1/workspaces/{workspace_id}/media/paint/upload.png",
            headers=self.headers,
        )
        self.assertEqual(media_preview.status_code, 200, media_preview.text)
        self.assertEqual(media_preview.headers["content-type"], "image/png")
        self.assertEqual(media_preview.content, preview.content)

        webm = b"\x1aE\xdf\xa3" + b"bounded-test-container"
        video_upload = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/media",
            headers={**self.headers, "X-File-Name": "sample.webm", "Content-Type": "video/webm"},
            content=webm,
        )
        self.assertEqual(video_upload.status_code, 201, video_upload.text)
        self.assertEqual(video_upload.json()["path"], "media/sample.webm")
        video_preview = self.client.get(
            f"/api/v1/workspaces/{workspace_id}/media/media/sample.webm",
            headers=self.headers,
        )
        self.assertEqual(video_preview.status_code, 200, video_preview.text)
        self.assertEqual(video_preview.headers["content-type"], "video/webm")
        self.assertEqual(video_preview.content, webm)

        denied_media_preview = self.client.get(
            f"/api/v1/workspaces/{workspace_id}/media/paint/upload.png",
        )
        self.assertEqual(denied_media_preview.status_code, 401)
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
        self.assertEqual(invalid.status_code, 415)
        self.assertFalse((Path(self.temp.name) / "agent_workspace" / workspace_id / "paint" / "bad.png").exists())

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
        import struct
        from sovereign_core.agent_tools import workspace_root
        paint_dir = workspace_root(Path(self.temp.name) / "api.sqlite3", workspace_id) / "paint"
        paint_dir.mkdir(parents=True, exist_ok=True)
        (paint_dir / "source.bmp").write_bytes(
            struct.pack("<2sIHHI", b"BM", 58, 0, 0, 54)
            + struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 2835, 2835, 0, 0)
            + bytes(4)
        )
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
        invalid_request = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/plugins/{plugin_id}/request-approval",
            headers=self.headers,
            json={"capability_id": capability_id, "payload": {"path": "paint/missing.bmp"}},
        )
        self.assertEqual(invalid_request.status_code, 422, invalid_request.text)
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
        self.assertEqual(
            history.json()["runs"][0]["deliverable"]["path"],
            "deliverables/mission-" + run_id + ".md",
        )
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

    def test_orchestration_accepts_one_selected_agent(self):
        client = TestClient(create_app(
            Path(self.temp.name) / "single-agent.sqlite3",
            router=FakeCollaborationRouter(), token="test-secret",
        ))
        workspaces = client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace_id = next(item["id"] for item in workspaces
                            if item["name"] == "Nikolai Creative Studio")
        response = client.post(
            f"/api/v1/workspaces/{workspace_id}/orchestrate",
            headers={**self.headers, "Idempotency-Key": "single-agent-mission"},
            json={
                "message": "Explain the current workspace structure and recommend the next action.",
                "specialist_ids": ["specialist-0"],
                "max_agents": 1,
            },
        )
        self.assertEqual(response.status_code, 202, response.text)
        run_id = response.json()["run_id"]
        status = client.get(
            f"/api/v1/workspaces/{workspace_id}/agent-collaboration-runs/{run_id}",
            headers=self.headers,
        )
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["run"]["status"], "completed")
        self.assertEqual(len(status.json()["checkpoints"]), 4)
        self.assertTrue(status.json()["run"]["deliverable"]["path"].startswith("deliverables/"))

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
    def test_companion_listen_stance_reaches_model_prompt_and_invalid_stance_is_rejected(self):
        router = FakeRouter()
        client = TestClient(create_app(
            Path(self.temp.name) / "companion-stance.sqlite3",
            router=router, token="test-secret",
        ))
        self._extra_clients.append(client)
        headers = {"Authorization": "Bearer test-secret"}
        workspace = client.get("/api/v1/workspaces", headers=headers).json()["workspaces"][0]
        response = client.post(
            f"/api/v1/workspaces/{workspace['id']}/chat",
            headers=headers,
            json={"message": "I had a difficult day", "stance": "listen"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("user explicitly wants listening", router.last_messages[0].content)
        invalid = client.post(
            f"/api/v1/workspaces/{workspace['id']}/chat",
            headers=headers,
            json={"message": "Hello", "stance": "therapist"},
        )
        self.assertEqual(invalid.status_code, 422)

    def test_companion_stance_is_applied_to_streamed_chat(self):
        router = FakeRouter()
        client = TestClient(create_app(
            Path(self.temp.name) / "companion-stream-stance.sqlite3",
            router=router, token="test-secret",
        ))
        self._extra_clients.append(client)
        headers = {"Authorization": "Bearer test-secret"}
        workspace = client.get("/api/v1/workspaces", headers=headers).json()["workspaces"][0]
        response = client.post(
            f"/api/v1/workspaces/{workspace['id']}/chat/stream",
            headers=headers,
            json={"message": "Stay with me for a moment", "stance": "quiet"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("low-pressure company", router.last_stream_messages[0].content)

    def test_companion_uses_only_verified_memories_from_the_active_workspace(self):
        router = FakeRouter()
        client = TestClient(create_app(
            Path(self.temp.name) / "companion-verified-memory.sqlite3",
            enable_responsibility_worker=False,
            router=router, token="test-secret",
        ))
        self._extra_clients.append(client)
        client.__enter__()
        headers = {"Authorization": "Bearer test-secret"}
        workspaces = client.get("/api/v1/workspaces", headers=headers).json()["workspaces"]
        workspace, other_workspace = workspaces[0], workspaces[1]
        service = client.app.state.sovereign.workspaces
        service.remember(workspace["id"], "verified companion preference stays in this workspace",
                         kind="preference", verified=True, source="user verified")
        service.remember(workspace["id"], "unverified companion preference must stay out",
                         kind="preference", verified=False, source="unverified draft")
        service.remember(other_workspace["id"], "verified companion preference from another workspace",
                         kind="preference", verified=True, source="other workspace")
        response = client.post(
            f"/api/v1/workspaces/{workspace['id']}/chat",
            headers=headers,
            json={"message": "companion preference"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        prompt = router.last_messages[0].content
        self.assertIn("verified companion preference stays in this workspace", prompt)
        self.assertNotIn("unverified companion preference must stay out", prompt)
        self.assertNotIn("from another workspace", prompt)
        streamed = client.post(
            f"/api/v1/workspaces/{workspace['id']}/chat/stream",
            headers=headers,
            json={"message": "companion preference", "stance": "quiet"},
        )
        self.assertEqual(streamed.status_code, 200, streamed.text)
        stream_prompt = router.last_stream_messages[0].content
        self.assertIn("verified companion preference stays in this workspace", stream_prompt)
        self.assertNotIn("unverified companion preference must stay out", stream_prompt)
        self.assertNotIn("from another workspace", stream_prompt)

    def test_workspace_memory_vault_is_authenticated_scoped_and_user_controlled(self):
        client = TestClient(create_app(
            Path(self.temp.name) / "memory-vault-api.sqlite3",
            router=FakeRouter(), token="test-secret",
        ))
        self._extra_clients.append(client)
        client.__enter__()
        workspaces = client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace, other_workspace = workspaces[0], workspaces[1]
        base = f"/api/v1/workspaces/{workspace['id']}/memories"
        other_base = f"/api/v1/workspaces/{other_workspace['id']}/memories"

        self.assertEqual(client.get(base).status_code, 401)
        created = client.post(base, headers=self.headers, json={
            "content": "Prefers concise, evidence-led companion responses.",
            "kind": "preference",
        })
        self.assertEqual(created.status_code, 201, created.text)
        record = created.json()["memory"]
        self.assertFalse(record["verified"])
        self.assertEqual(record["source"], "user explicitly saved in Memory Vault")

        listed = client.get(base, headers=self.headers).json()["memories"]
        self.assertEqual([item["id"] for item in listed], [record["id"]])

        stale_verification = client.post(
            f"{base}/{record['id']}/verify", headers=self.headers,
            json={"expected_revision": record["revision"] + 1},
        )
        self.assertEqual(stale_verification.status_code, 409, stale_verification.text)
        still_unverified = client.get(base, headers=self.headers).json()["memories"][0]
        self.assertFalse(still_unverified["verified"])
        verified = client.post(
            f"{base}/{record['id']}/verify", headers=self.headers,
            json={"expected_revision": record["revision"]},
        )
        self.assertEqual(verified.status_code, 200, verified.text)
        self.assertTrue(verified.json()["memory"]["verified"])

        stale_correction = client.put(
            f"{base}/{record['id']}", headers=self.headers,
            json={"content": "Stale edit must not replace newer verified content.",
                  "kind": "preference", "expected_revision": record["revision"]},
        )
        self.assertEqual(stale_correction.status_code, 409, stale_correction.text)
        self.assertEqual(client.get(base, headers=self.headers).json()["memories"][0]["id"], record["id"])

        reviewed_revision = client.get(base, headers=self.headers).json()["memories"][0]["revision"]
        corrected = client.put(
            f"{base}/{record['id']}", headers=self.headers,
            json={"content": "Prefers concise, verified and evidence-led companion responses.",
                  "kind": "preference", "expected_revision": reviewed_revision},
        )
        self.assertEqual(corrected.status_code, 200, corrected.text)
        successor = corrected.json()["memory"]
        self.assertNotEqual(successor["id"], record["id"])
        self.assertEqual(successor["status"], "active")
        self.assertFalse(successor["verified"])
        history = client.get(
            f"{base}/{record['id']}/history", headers=self.headers,
        )
        self.assertEqual(history.status_code, 200)
        self.assertGreaterEqual(len(history.json()["revisions"]), 1)

        cross_scope = client.post(
            f"{other_base}/{record['id']}/verify", headers=self.headers,
        )
        self.assertEqual(cross_scope.status_code, 404)
        exported = client.get(base + "/export", headers=self.headers)
        self.assertEqual(exported.status_code, 200)
        self.assertIn(successor["content"], exported.text)

        deleted = client.delete(f"{base}/{successor['id']}", headers=self.headers)
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertTrue(deleted.json()["deleted"])
        missing = client.delete(f"{other_base}/{record['id']}", headers=self.headers)
        self.assertEqual(missing.status_code, 404)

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
            enable_responsibility_worker=False,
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
        body = result.json()
        self.assertEqual(router.candidate_indices, [0])
        self.assertEqual(body["runtime"], "local")
        self.assertEqual(body["provider"], "Test")
        self.assertEqual(body["model"], "fake")
        self.assertTrue(body["reply"])
        history = client.get(
            f"/api/v1/workspaces/{workspace['id']}/conversations/{body['conversation_id']}/messages",
            headers=self.headers,
        )
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual([item["role"] for item in history.json()["messages"]], ["user", "assistant"])
        self.assertEqual(history.json()["messages"][-1]["content"], body["reply"])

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
    def test_local_brain_status_is_authenticated_and_reports_setup_state(self):
        from unittest.mock import patch
        denied=self.client.get("/api/v1/local-brain/status")
        self.assertEqual(denied.status_code,401)
        with patch.dict("os.environ", {"LLAMACPP_MODEL": "", "LLAMACPP_API_KEY": ""}, clear=False):
            response=self.client.get("/api/v1/local-brain/status",headers=self.headers)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()["status"],"not_configured")
        self.assertFalse(response.json()["responding"])
        self.assertFalse(response.json()["configured"])

    def test_local_brain_status_reports_missing_runtime_as_unavailable(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import sovereign_core.api as api_module
        with TemporaryDirectory() as temp:
            root = Path(temp)
            scripts = root / "scripts"
            scripts.mkdir()
            for name in ("Start-SovereignOS-LocalBrain.ps1", "Stop-SovereignOS-LocalBrain.ps1",
                         "Start-SovereignOS-LocalModel.ps1"):
                (scripts / name).write_text("# test", encoding="utf-8")
            with patch.object(api_module, "PROJECT_ROOT", root), \
                 patch.dict("os.environ", {"LLAMACPP_MODEL": "Qwen3.5-0.8B-Q4_0", "LLAMACPP_API_KEY": "test-local-key"}, clear=False), \
                 patch("sovereign_core.api.local_endpoint_has_model", return_value=False):
                response = self.client.get("/api/v1/local-brain/status", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "unavailable")
        self.assertTrue(response.json()["management_installed"])
        self.assertFalse(response.json()["runtime_installed"])
        self.assertFalse(response.json()["installed"])
        self.assertIn("runtime is missing", response.json()["message"])

    def test_local_brain_start_reports_low_memory_without_claiming_ready(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        payload={"state":"deferred_low_memory","free_memory_mb":612,
                 "required_free_memory_mb":1792,
                 "message":"Local Brain was deferred to protect system memory."}
        completed=SimpleNamespace(returncode=0,stdout=json.dumps(payload),stderr="")
        with patch.dict("os.environ", {"LLAMACPP_MODEL":"Qwen3.5-0.8B-Q4_0", "LLAMACPP_API_KEY":"test-local-key"}, clear=False), \
             patch("sovereign_core.api.os.name", "nt"), \
             patch("sovereign_core.api.subprocess.run", return_value=completed), \
             patch("sovereign_core.api.urllib.request.urlopen", side_effect=OSError("not running")):
            response=self.client.post("/api/v1/local-brain/start",headers=self.headers,json={})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()["action"],"deferred_low_memory")
        self.assertEqual(response.json()["status"],"unavailable")
        self.assertEqual(response.json()["free_memory_mb"],612)
        self.assertFalse(response.json()["responding"])

    def test_local_brain_start_requires_health_and_reports_responding(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        payload={"state":"responding"}
        completed=SimpleNamespace(returncode=0,stdout=json.dumps(payload),stderr="")
        with patch.dict("os.environ", {"LLAMACPP_MODEL":"Qwen3.5-0.8B-Q4_0", "LLAMACPP_API_KEY":"test-local-key"}, clear=False), \
             patch("sovereign_core.api.os.name", "nt"), \
             patch("sovereign_core.api.subprocess.run", return_value=completed) as run, \
             patch("sovereign_core.api.local_endpoint_has_model", return_value=True):
            response=self.client.post("/api/v1/local-brain/start",headers=self.headers,json={})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()["action"],"responding")
        self.assertEqual(response.json()["status"],"responding")
        self.assertTrue(response.json()["responding"])
        self.assertEqual(run.call_count,1)
        self.assertIn("Start-SovereignOS-LocalBrain.ps1",run.call_args.args[0][-1])

    def test_local_brain_stop_refreshes_status_after_managed_process_stops(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from pathlib import Path
        runtime_root=Path(self.temp.name)/"runtime"/"llama.cpp"
        runtime_exe=runtime_root/"b13638"/"llama-server.exe"
        runtime_exe.parent.mkdir(parents=True)
        runtime_exe.write_bytes(b"test runtime placeholder")
        # Make manager-script availability deterministic for this status test.
        project_root=Path(self.temp.name)/"project"
        scripts=project_root/"scripts"
        scripts.mkdir(parents=True)
        for name in (
            "Start-SovereignOS-LocalBrain.ps1",
            "Stop-SovereignOS-LocalBrain.ps1",
            "Start-SovereignOS-LocalModel.ps1",
        ):
            (scripts/name).write_text("# test fixture\\n",encoding="utf-8")
        managed=runtime_root/"managed"
        managed.mkdir(parents=True)
        pid_file=managed/"server.pid"
        pid_file.write_text("4567",encoding="utf-8")
        completed=SimpleNamespace(returncode=0,stdout=json.dumps({"state":"stopped"}),stderr="")
        def stop_process(*args, **kwargs):
            pid_file.unlink(missing_ok=True)
            return completed
        with patch.dict("os.environ", {"LLAMACPP_MODEL":"Qwen3.5-0.8B-Q4_0", "LLAMACPP_API_KEY":"test-local-key"}, clear=False), \
             patch("sovereign_core.api.os.name", "nt"), \
             patch("sovereign_core.api.PROJECT_ROOT", project_root), \
             patch("sovereign_core.api.subprocess.run", side_effect=stop_process) as run, \
             patch("sovereign_core.api.urllib.request.urlopen", side_effect=OSError("connection refused")):
            response=self.client.post("/api/v1/local-brain/stop",headers=self.headers,json={})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()["action"],"stopped")
        self.assertEqual(response.json()["status"],"installed_stopped")
        self.assertFalse(response.json()["responding"])
        self.assertFalse(response.json()["managed"])
        self.assertFalse(pid_file.exists())
        self.assertEqual(run.call_count,1)

    def test_local_brain_setup_is_authenticated_and_never_starts_inference(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from pathlib import Path
        project_root=Path(self.temp.name)/"setup-project"
        scripts=project_root/"scripts"
        scripts.mkdir(parents=True)
        for name in (
            "Start-SovereignOS-LocalBrain.ps1",
            "Stop-SovereignOS-LocalBrain.ps1",
            "Start-SovereignOS-LocalModel.ps1",
            "Install-SovereignOS-LocalModel.ps1",
        ):
            (scripts/name).write_text("# test fixture\\n",encoding="utf-8")
        runtime_exe=Path(self.temp.name)/"runtime"/"llama.cpp"/"b13638"/"llama-server.exe"
        runtime_exe.parent.mkdir(parents=True)
        runtime_exe.write_bytes(b"verified runtime placeholder")
        completed=SimpleNamespace(returncode=0,stdout="runtime repaired",stderr="")
        with patch.dict("os.environ", {"LLAMACPP_MODEL":"Qwen3.5-0.8B-Q4_0", "LLAMACPP_API_KEY":"test-local-key"}, clear=False), \
             patch("sovereign_core.api.os.name", "nt"), \
             patch("sovereign_core.api.PROJECT_ROOT", project_root), \
             patch("sovereign_core.api.subprocess.run", return_value=completed) as run, \
             patch("sovereign_core.api.urllib.request.urlopen", side_effect=OSError("connection refused")):
            denied=self.client.post("/api/v1/local-brain/setup",json={})
            self.assertEqual(denied.status_code,401)
            response=self.client.post("/api/v1/local-brain/setup",headers=self.headers,json={})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()["action"],"setup_complete")
        self.assertEqual(response.json()["status"],"installed_stopped")
        self.assertTrue(response.json()["runtime_installed"])
        self.assertFalse(response.json()["responding"])
        self.assertIn("-RuntimeOnly",run.call_args.args[0][-1])
        self.assertEqual(run.call_count,1)
        self.assertTrue(runtime_exe.is_file())

    def test_model_health_comes_from_router_and_reports_hardware_aware_intelligence(self):
        data=self.client.get("/api/v1/models/health",headers=self.headers).json()
        self.assertEqual(data["providers"][0]["provider"],"Test")
        self.assertIn(data["hardware"]["resource_tier"],
                      {"constrained", "entry", "standard", "high_performance", "unknown"})
        self.assertIn("recommendations", data["intelligence"])
        self.assertFalse(data["intelligence"]["automatic_downloads_enabled"])
        self.assertFalse(data["intelligence"]["paid_services_enabled"])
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
                self.last_prompt = "\\n".join(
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
        detail = client.get(
            "/api/v1/workspaces/" + workspace["id"] + "/agent/tasks/" + task_id,
            headers=self.headers,
        )
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(len(detail.json()["deliverables"]), 1)
        self.assertEqual(detail.json()["deliverables"][0]["path"], "brief.md")
        self.assertTrue(detail.json()["deliverables"][0]["verified"])
        backup = root / executed.json()["tool_result"]["backup_path"]
        self.assertEqual(backup.read_text(encoding="utf-8"), "Original approved source.")

    def test_agent_planner_respects_responsibility_tool_allowlist_without_granting_permissions(self):
        db_path = Path(self.temp.name) / "responsibility-tool-allowlist.sqlite3"
        app = create_app(
            db_path, router=FakePaintPlanningRouter(), token="test-secret",
            enable_responsibility_worker=False,
        )
        client = TestClient(app)
        self._extra_clients.append(client)
        workspaces = client.get(
            "/api/v1/workspaces", headers=self.headers
        ).json()["workspaces"]
        workspace = next(w for w in workspaces if w["name"] == "SovereignOS")
        blocked = client.post(
            f"/api/v1/workspaces/{workspace['id']}/agent/plan",
            headers=self.headers,
            json={
                "goal": "Draw an original mountain sunrise illustration in Paint.",
                "allowed_tools": [],
                "allow_cloud_processing": False,
            },
        )
        self.assertEqual(blocked.status_code, 200, blocked.text)
        self.assertEqual(blocked.json()["planner"]["model"], "deterministic-local-v1")
        self.assertFalse(blocked.json()["execution_started"])

        class UnapprovedPublicReaderRouter(FakeRouter):
            def invoke(self, messages, **kwargs):
                class Reply:
                    content = (
                        '{"title":"Read an approved public report",'
                        '"description":"Read a public report and summarize its findings.",'
                        '"steps":[{"action":"Read the public report",'
                        '"tool_name":"browser.read_public_page",'
                        '"arguments":{"url":"https://example.com/report"},'
                        '"verification_criterion":"A bounded page result is returned."}]}'
                    )
                class Info:
                    provider = "Test"
                    model = "unapproved-public-reader"
                    runtime = "local"
                return Reply(), Info(), 0

        restricted_app = create_app(
            Path(self.temp.name) / "unapproved-tool.sqlite3",
            router=UnapprovedPublicReaderRouter(), token="test-secret",
            enable_responsibility_worker=False,
        )
        restricted_client = TestClient(restricted_app)
        restricted_client.__enter__()
        self._extra_clients.append(restricted_client)
        restricted_workspaces = restricted_client.get(
            "/api/v1/workspaces", headers=self.headers
        ).json()["workspaces"]
        restricted_workspace = next(
            w for w in restricted_workspaces if w["name"] == "Hustle Pack BW"
        )
        # The default Hustle Pack workspace may carry an explicit public-reader
        # grant. Revoke it so this assertion tests the no-grant boundary.
        from sovereign_core.plugin_lifecycle import PluginLifecycleStore
        plugins = PluginLifecycleStore(Path(self.temp.name) / "unapproved-tool.sqlite3")
        if not plugins.get_workspace_plugin(
            restricted_workspace["id"], "sovereign.browser.reader"
        ):
            plugins.install(
                restricted_workspace["id"], "sovereign.browser.reader"
            )
        plugins.set_permission(
            restricted_workspace["id"], "sovereign.browser.reader",
            "browser.read_public_page", False, note="Test ungranted tool rejection",
        )
        not_granted = restricted_client.post(
            f"/api/v1/workspaces/{restricted_workspace['id']}/agent/plan",
            headers=self.headers,
            json={
                "goal": "Read and summarize the public report at example.com.",
                "allowed_tools": ["browser.read_public_page"],
                "allow_cloud_processing": False,
            },
        )
        self.assertEqual(not_granted.status_code, 200, not_granted.text)
        self.assertEqual(not_granted.json()["planner"]["model"], "deterministic-local-v1")
        self.assertFalse(not_granted.json()["execution_started"])
        task_id = not_granted.json()["task"]["id"]
        detail = restricted_client.get(
            f"/api/v1/workspaces/{restricted_workspace['id']}/agent/tasks/{task_id}",
            headers=self.headers,
        )
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertTrue(all(not step.get("tool_specs") for step in detail.json()["steps"]))

    def test_agent_planner_creates_approved_paint_illustration_in_workspace(self):
        from sovereign_core.api import open_latest_paint_image

        db_path = Path(self.temp.name)/"paint-plan.sqlite3"
        app = create_app(db_path, router=FakePaintPlanningRouter(), token="test-secret")
        client = TestClient(app)
        workspaces = client.get(
            "/api/v1/workspaces", headers=self.headers
        ).json()["workspaces"]
        workspace = next(w for w in workspaces if w["name"] == "SovereignOS")
        created = client.post(
            "/api/v1/workspaces/"+workspace["id"]+"/agent/plan",
            headers=self.headers,
            json={"goal":"Draw an original mountain sunrise illustration in Paint."},
        )
        self.assertEqual(created.status_code, 200, created.text)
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

    def test_pa_commitment_capture_is_workspace_scoped_and_does_not_execute(self):
        client = self.client
        workspaces = client.get("/api/v1/workspaces", headers=self.headers).json()["workspaces"]
        workspace, other = workspaces[0], workspaces[1]
        base = f"/api/v1/workspaces/{workspace['id']}/agent/commitments"
        created = client.post(
            base, headers=self.headers,
            json={"title": "Call the supplier", "details": "Confirm the delivery date.", "priority": "high"},
        )
        self.assertEqual(created.status_code, 201, created.text)
        body = created.json()
        self.assertEqual(body["commitment"]["title"], "Call the supplier")
        self.assertEqual(body["commitment"]["priority"], "high")
        self.assertEqual(body["commitment"]["status"], "new")
        self.assertFalse(body["execution_started"])
        self.assertIn("No plan", body["note"])

        listed = client.get(
            f"/api/v1/workspaces/{workspace['id']}/agent/tasks", headers=self.headers
        )
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()["tasks"]), 1)
        self.assertEqual(listed.json()["tasks"][0]["task"]["id"], body["commitment"]["id"])
        other_tasks = client.get(
            f"/api/v1/workspaces/{other['id']}/agent/tasks", headers=self.headers
        )
        self.assertEqual(other_tasks.status_code, 200)
        self.assertEqual(other_tasks.json()["tasks"], [])

        invalid = client.post(
            base, headers=self.headers,
            json={"title": "Bad priority", "details": "Do not accept arbitrary priority.", "priority": "urgent"},
        )
        self.assertEqual(invalid.status_code, 422, invalid.text)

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

    def test_prompt_to_approved_mission_worker_to_verified_odt_deliverable(self):
        from sovereign_core.agent_execution import registered_agent_step_executor
        from sovereign_core.store import TaskStore
        from sovereign_core.worker import MissionWorkerSupervisor

        db_path = Path(self.temp.name) / "prompt-mission-deliverable.sqlite3"
        app = create_app(
            db_path, router=FakeDocumentPlanningRouter(), token="test-secret"
        )
        with TestClient(app) as client:
            workspaces = client.get(
                "/api/v1/workspaces", headers=self.headers
            ).json()["workspaces"]
            workspace = next(
                item for item in workspaces if item["name"] == "Hustle Pack BW"
            )
            planned = client.post(
                f"/api/v1/workspaces/{workspace['id']}/agent/plan",
                headers=self.headers,
                json={
                    "goal": "Create a business launch kit as an editable LibreOffice document."
                },
            )
            self.assertEqual(planned.status_code, 200, planned.text)
            task_id = planned.json()["task"]["id"]
            step = planned.json()["steps"][0]
            self.assertEqual(step["status"], "awaiting_approval")

            decision = client.post(
                f"/api/v1/workspaces/{workspace['id']}/agent/tasks/{task_id}/steps/{step['id']}/decision",
                headers=self.headers,
                json={"approved": True, "note": "Approve the requested launch deliverable."},
            )
            self.assertEqual(decision.status_code, 200, decision.text)
            self.assertFalse(decision.json()["execution_started"])

            queued = client.post(
                f"/api/v1/workspaces/{workspace['id']}/agent/tasks/{task_id}/steps/{step['id']}/enqueue",
                headers=self.headers,
                json={},
            )
            self.assertEqual(queued.status_code, 202, queued.text)
            mission_id = queued.json()["mission"]["id"]
            self.assertEqual(queued.json()["mission"]["status"], "queued")

            store = TaskStore(db_path)
            worker = MissionWorkerSupervisor(
                store,
                registered_agent_step_executor(store, db_path),
                worker_id="prompt-to-deliverable-test",
                retry_base_seconds=0,
                retry_max_seconds=0,
                payload_kind="registered_agent_step",
            )
            cycle = worker.run_once()
            # The worker completes the approved document creation and its
            # automatically queued, read-only filename verification step.
            self.assertEqual(cycle["claimed"], 2)

            mission = client.get(
                f"/api/v1/workspaces/{workspace['id']}/missions/{mission_id}",
                headers=self.headers,
            )
            self.assertEqual(mission.status_code, 200, mission.text)
            self.assertEqual(mission.json()["mission"]["status"], "completed")
            self.assertTrue(mission.json()["mission"]["result"]["verified"])

            detail = client.get(
                f"/api/v1/workspaces/{workspace['id']}/agent/tasks/{task_id}",
                headers=self.headers,
            )
            self.assertEqual(detail.status_code, 200, detail.text)
            self.assertEqual(detail.json()["task"]["status"], "completed")
            self.assertEqual(len(detail.json()["deliverables"]), 1)
            output = detail.json()["deliverables"][0]
            self.assertEqual(output["path"], "documents/business-launch-kit.odt")
            self.assertTrue(output["verified"])

            target = (
                Path(self.temp.name) / "agent_workspace" / workspace["id"]
                / "documents" / "business-launch-kit.odt"
            )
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
        self.assertFalse(result.json()["verified"])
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

    def test_workspace_management_api_create_update_archive_and_restore(self):
        denied = self.client.post(
            "/api/v1/workspaces", json={"name": "Unauthorised", "purpose": ""}
        )
        self.assertEqual(denied.status_code, 401)
        created = self.client.post(
            "/api/v1/workspaces", headers=self.headers,
            json={"name": "Desktop Acceptance", "purpose": "UI lifecycle test"}
        )
        self.assertEqual(created.status_code, 201, created.text)
        workspace = created.json()["workspace"]
        workspace_id = workspace["id"]
        updated = self.client.put(
            f"/api/v1/workspaces/{workspace_id}", headers=self.headers,
            json={"name": "Desktop Acceptance Renamed", "purpose": "Updated purpose"}
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["workspace"]["name"], "Desktop Acceptance Renamed")
        archived = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/archive", headers=self.headers
        )
        self.assertEqual(archived.status_code, 200, archived.text)
        active_ids = {
            item["id"] for item in self.client.get(
                "/api/v1/workspaces", headers=self.headers
            ).json()["workspaces"]
        }
        self.assertNotIn(workspace_id, active_ids)
        recovery = self.client.get(
            "/api/v1/workspaces/recovery", headers=self.headers
        )
        self.assertEqual(recovery.status_code, 200)
        self.assertEqual(recovery.json()["workspaces"][0]["id"], workspace_id)
        restored = self.client.post(
            f"/api/v1/workspaces/{workspace_id}/restore", headers=self.headers
        )
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(restored.json()["workspace"]["name"], "Desktop Acceptance Renamed")
        self.assertIn(
            workspace_id,
            {item["id"] for item in self.client.get(
                "/api/v1/workspaces", headers=self.headers
            ).json()["workspaces"]}
        )

    def test_workspace_api_rejects_archiving_unknown_workspace(self):
        missing = self.client.post(
            "/api/v1/workspaces/not-a-workspace/archive", headers=self.headers
        )
        self.assertEqual(missing.status_code, 404)


if __name__ == "__main__":
    unittest.main()

