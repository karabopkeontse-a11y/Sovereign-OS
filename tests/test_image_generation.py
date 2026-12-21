import base64
import hashlib
import json
import struct
import tempfile
import unittest
import urllib.error
import zlib
from pathlib import Path

from sovereign_core.image_generation import (
    OpenAIImageGenerationAdapter,
    QwenImageGenerationAdapter,
    _validated_png,
    list_workspace_image_provenance,
    validate_image_request,
)


def _chunk(kind, data):
    return (
        struct.pack(">I", len(data)) + kind + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def _jpeg(width=2, height=3):
    sof_payload = (
        bytes([8]) + struct.pack(">HHB", height, width, 3)
        + bytes([1, 0x11, 0, 2, 0x11, 0, 3, 0x11, 0])
    )
    sof = bytes([0xFF, 0xC0]) + struct.pack(">H", len(sof_payload) + 2) + sof_payload
    sos_payload = bytes([3, 1, 0, 2, 0, 3, 0, 0, 63, 0])
    sos = bytes([0xFF, 0xDA]) + struct.pack(">H", len(sos_payload) + 2) + sos_payload
    return bytes([0xFF, 0xD8]) + sof + sos + bytes([0, 1, 2, 3, 0xFF, 0xD9])


def _png(width=2, height=3):
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(
            b"IDAT",
            zlib.compress(b"".join(
                b"\x00" + bytes(width * 3) for _ in range(height)
            )),
        )
        + _chunk(b"IEND", b"")
    )


class _Context:
    workspace_id = "workspace-a"

    def check_cancelled(self):
        return None


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit):
        return self.payload[:limit]


class ImageGenerationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "sovereign.sqlite"
        self.image = _png()
        self.calls = []

        def opener(request, timeout):
            self.calls.append((request, timeout))
            payload = json.dumps({
                "data": [{"b64_json": base64.b64encode(self.image).decode("ascii")}]
            }).encode("utf-8")
            return _Response(payload)

        self.opener = opener
        self.environment = {
            "OPENAI_API_KEY": "test-secret-never-return-this",
            "SOVEREIGN_OPENAI_IMAGE_GENERATION_ENABLED": "true",
            "SOVEREIGN_OPENAI_IMAGE_MODEL": "gpt-image-2.5-flare",
        }
        self.adapter = OpenAIImageGenerationAdapter(
            self.db_path, environ=self.environment, opener=self.opener
        )
        self.payload = {
            "filename": "concept.png",
            "prompt": "A small blue glass greenhouse under a starry sky",
            "confirm_cloud_processing": True,
        }

    def tearDown(self):
        self.temp.cleanup()

    def test_qwen_default_uses_public_space_without_token_or_paid_provider(self):
        responses = [
            _Response(json.dumps({"event_id": "event_12345678"}).encode()),
            _Response(
                b'event: complete\ndata: [{"url":"https://qwen-qwen-image-2512.hf.space/gradio_api/file=tmp/result.png","path":"/tmp/result.png"},42]\n\n'
            ),
            _Response(self.image),
        ]
        calls = []

        def opener(request, timeout):
            calls.append(request)
            return responses.pop(0)

        adapter = QwenImageGenerationAdapter(self.db_path, opener=opener, environ={})
        image, model = adapter._generate("A bright blue glass greenhouse")
        self.assertEqual(image, self.image)
        self.assertEqual(model, "Qwen-Image-2512")
        self.assertEqual(len(calls), 3)
        submitted = json.loads(calls[0].data.decode())
        self.assertEqual(submitted["data"][0], "A bright blue glass greenhouse")
        self.assertFalse(submitted["data"][6])  # Disable DashScope prompt enhancement.
        self.assertEqual(calls[0].full_url, adapter.SPACE_ORIGIN + "/gradio_api/call/infer")
        self.assertIn("/gradio_api/call/infer/event_12345678", calls[1].full_url)
        self.assertTrue(calls[2].full_url.startswith(adapter.SPACE_ORIGIN + "/gradio_api/file="))
        self.assertNotIn("Authorization", calls[0].headers)

    def test_qwen_execute_saves_verified_png_in_workspace(self):
        responses = [
            _Response(json.dumps({"event_id": "event_12345678"}).encode()),
            _Response(
                b'event: complete\ndata: [{"url":"https://qwen-qwen-image-2512.hf.space/gradio_api/file=tmp/result.png","path":"/tmp/result.png"},42]\n\n'
            ),
            _Response(self.image),
        ]
        adapter = QwenImageGenerationAdapter(
            self.db_path, opener=lambda request, timeout: responses.pop(0), environ={}
        )
        result = adapter.execute(_Context(), self.payload)
        target = (
            Path(self.temp.name) / "agent_workspace" / "workspace-a"
            / "paint" / "ai-generated" / "concept.png"
        )
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_bytes(), self.image)
        self.assertEqual(result["provider"], "Qwen")
        self.assertEqual(result["runtime"], "cloud")
        self.assertTrue(result["read_back_verified"])
        self.assertTrue(result["provenance_verified"])
        self.assertEqual(result["version_number"], 1)
        self.assertFalse(result["paid_provider_contacted"])

    def test_qwen_writes_verified_private_provenance_and_version_chain(self):
        responses = [
            _Response(json.dumps({"event_id": "event_12345678"}).encode()),
            _Response(
                b'event: complete\ndata: [{"url":"https://qwen-qwen-image-2512.hf.space/gradio_api/file=tmp/result.png","path":"/tmp/result.png"},42]\n\n'
            ),
            _Response(self.image),
        ]
        adapter = QwenImageGenerationAdapter(
            self.db_path, opener=lambda request, timeout: responses.pop(0), environ={}
        )
        first = adapter.execute(_Context(), self.payload)
        self.assertTrue(first["provenance_verified"])
        self.assertEqual(first["version_number"], 1)
        self.assertTrue(first["provenance_path"].endswith("concept.png.provenance.json"))
        root = Path(self.temp.name) / "agent_workspace" / "workspace-a"
        first_manifest = json.loads((root / first["provenance_path"]).read_text(encoding="utf-8"))
        self.assertEqual(first_manifest["path"], first["path"])
        self.assertEqual(first_manifest["prompt"], self.payload["prompt"])
        self.assertEqual(first_manifest["sha256"], first["sha256"])
        self.assertFalse(first_manifest["paid_provider_contacted"])

        second_payload = dict(self.payload, filename="concept-v2.png", version_of=first["path"])
        responses.extend([
            _Response(json.dumps({"event_id": "event_12345678"}).encode()),
            _Response(
                b'event: complete\ndata: [{"url":"https://qwen-qwen-image-2512.hf.space/gradio_api/file=tmp/result.png","path":"/tmp/result.png"},42]\n\n'
            ),
            _Response(self.image),
        ])
        second = adapter.execute(_Context(), second_payload)
        second_manifest = json.loads((root / second["provenance_path"]).read_text(encoding="utf-8"))
        self.assertEqual(second["asset_id"], first["asset_id"])
        self.assertEqual(second["version_number"], 2)
        self.assertEqual(second_manifest["parent_asset_path"], first["path"])
        self.assertEqual(second_manifest["parent_sha256"], first["sha256"])
        history = list_workspace_image_provenance(self.db_path, "workspace-a")
        self.assertEqual([item["version_number"] for item in history], [1, 2])
        self.assertTrue(all(item["integrity_verified"] for item in history))

    def test_version_parent_integrity_is_checked_before_provider_contact(self):
        responses = [
            _Response(json.dumps({"event_id": "event_12345678"}).encode()),
            _Response(
                b'event: complete\ndata: [{"url":"https://qwen-qwen-image-2512.hf.space/gradio_api/file=tmp/result.png","path":"/tmp/result.png"},42]\n\n'
            ),
            _Response(self.image),
        ]
        adapter = QwenImageGenerationAdapter(
            self.db_path, opener=lambda request, timeout: responses.pop(0), environ={}
        )
        first = adapter.execute(_Context(), self.payload)
        root = Path(self.temp.name) / "agent_workspace" / "workspace-a"
        (root / first["path"]).write_bytes(b"tampered")
        calls = []
        blocked = QwenImageGenerationAdapter(
            self.db_path, opener=lambda request, timeout: calls.append(request), environ={}
        )
        with self.assertRaisesRegex(ValueError, "failed provenance or integrity"):
            blocked.execute(_Context(), dict(self.payload, filename="concept-v2.png", version_of=first["path"]))
        self.assertEqual(calls, [])

    def test_version_parent_rejects_non_object_provenance_before_provider_contact(self):
        responses = [
            _Response(json.dumps({"event_id": "event_12345678"}).encode()),
            _Response(
                b'event: complete\\ndata: [{"url":"https://qwen-qwen-image-2512.hf.space/gradio_api/file=tmp/result.png","path":"/tmp/result.png"},42]\\n\\n'
            ),
            _Response(self.image),
        ]
        adapter = QwenImageGenerationAdapter(
            self.db_path, opener=lambda request, timeout: responses.pop(0), environ={}
        )
        first = adapter.execute(_Context(), self.payload)
        root = Path(self.temp.name) / "agent_workspace" / "workspace-a"
        manifest_path = root / (first["path"] + ".provenance.json")
        manifest_path.write_text("[]", encoding="utf-8")
        calls = []
        blocked = QwenImageGenerationAdapter(
            self.db_path, opener=lambda request, timeout: calls.append(request), environ={}
        )
        with self.assertRaisesRegex(ValueError, "failed provenance or integrity"):
            blocked.execute(
                _Context(),
                dict(self.payload, filename="concept-v2.png", version_of=first["path"]),
            )
        self.assertEqual(calls, [])
        self.assertFalse((root / "paint" / "ai-generated" / "concept-v2.png").exists())

    def test_pollinations_no_key_is_second_hosted_provider_and_saves_jpeg(self):
        image = _jpeg()
        calls = []
        def opener(request, timeout):
            calls.append(request)
            if "qwen-qwen-image-2512.hf.space" in request.full_url:
                raise OSError("Qwen unavailable")
            return _Response(image)
        adapter = QwenImageGenerationAdapter(self.db_path, opener=opener, environ={})
        result = adapter.execute(_Context(), self.payload)
        target = (
            Path(self.temp.name) / "agent_workspace" / "workspace-a"
            / "paint" / "ai-generated" / "concept.jpg"
        )
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_bytes(), image)
        self.assertEqual(result["provider"], "Pollinations")
        self.assertEqual(result["model"], "Sana (Pollinations Free API Classic)")
        self.assertEqual(result["format"], "JPEG")
        self.assertEqual(result["path"], "paint/ai-generated/concept.jpg")
        self.assertEqual(result["fallback_reason"], "qwen_unavailable")
        self.assertTrue(result["read_back_verified"])
        self.assertTrue(result["provenance_verified"])
        self.assertTrue((target.parent / (target.name + ".provenance.json")).is_file())
        self.assertFalse(result["paid_provider_contacted"])
        self.assertIn("image.pollinations.ai/prompt/", calls[1].full_url)
        self.assertNotIn("Authorization", calls[1].headers)

    def test_pollinations_jpeg_validator_rejects_bad_signature_and_dimensions(self):
        image = bytearray(_jpeg())
        image[0] = 0
        with self.assertRaises(ValueError):
            from sovereign_core.image_generation import _validated_jpeg
            _validated_jpeg(bytes(image))
        oversized = _jpeg(width=8192, height=8192)
        with self.assertRaises(ValueError):
            _validated_jpeg(oversized)

    def test_both_free_hosted_providers_failing_uses_local_paint_renderer_before_paid_provider(self):
        def unavailable(request, timeout):
            raise OSError("network unavailable")
        adapter = QwenImageGenerationAdapter(self.db_path, opener=unavailable, environ={})
        payload = dict(self.payload, local_fallback={
            "filename": "local-fallback.bmp",
            "width": 320,
            "height": 240,
            "background": "#10243A",
            "shapes": [
                {"type": "circle", "cx": 240, "cy": 70, "radius": 28, "fill": "#F2C078"},
                {"type": "polygon", "points": [[0, 239], [120, 90], [250, 239]], "fill": "#28617A"},
            ],
        })
        result = adapter.execute(_Context(), payload)
        target = Path(self.temp.name) / "agent_workspace" / "workspace-a" / "paint" / "local-fallback.bmp"
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_bytes()[:2], b"BM")
        self.assertEqual(result["provider"], "SovereignOS Paint Renderer")
        self.assertEqual(result["runtime"], "local")
        self.assertEqual(result["fallback_reason"], "free_hosted_providers_unavailable")
        self.assertTrue(result["provenance_verified"])
        self.assertEqual(result["version_number"], 1)
        self.assertFalse(result["paid_provider_contacted"])
        local_manifest = json.loads((
            Path(self.temp.name) / "agent_workspace" / "workspace-a"
            / result["provenance_path"]
        ).read_text(encoding="utf-8"))
        self.assertTrue(local_manifest["cloud_processing_confirmed"])
        self.assertEqual(result["next_manual_editors"], ["Microsoft Paint", "GIMP", "Krita"])

    def test_qwen_failure_without_local_fallback_fails_without_paid_generation(self):
        def unavailable(request, timeout):
            raise OSError("network unavailable")
        adapter = QwenImageGenerationAdapter(self.db_path, opener=unavailable, environ={})
        with self.assertRaisesRegex(RuntimeError, "no paid provider was contacted"):
            adapter.execute(_Context(), self.payload)
        root = Path(self.temp.name) / "agent_workspace" / "workspace-a"
        self.assertFalse((root / "paint" / "ai-generated" / "concept.png").exists())

    def test_local_fallback_drawing_spec_is_validated_before_provider_call(self):
        calls = []
        adapter = QwenImageGenerationAdapter(
            self.db_path, opener=lambda request, timeout: calls.append(request), environ={}
        )
        with self.assertRaises(ValueError):
            adapter.execute(_Context(), dict(self.payload, local_fallback={
                "filename": "../escape.bmp", "width": 320, "height": 240,
                "background": "#10243A", "shapes": [
                    {"type": "circle", "cx": 100, "cy": 100, "radius": 20, "fill": "#FFFFFF"}
                ],
            }))
        self.assertEqual(calls, [])

    def test_qwen_rejects_untrusted_result_host(self):
        responses = [
            _Response(json.dumps({"event_id": "event_12345678"}).encode()),
            _Response(
                b'event: complete\ndata: [{"url":"https://attacker.invalid/gradio_api/file=x","path":"/tmp/x"},42]\n\n'
            ),
        ]
        def opener(request, timeout):
            return responses.pop(0)
        adapter = QwenImageGenerationAdapter(self.db_path, opener=opener, environ={})
        with self.assertRaisesRegex(RuntimeError, "unsupported image result"):
            adapter._generate("A safe test prompt")

    def test_generation_saves_verified_png_only_inside_active_workspace(self):
        result = self.adapter.execute(_Context(), self.payload)
        target = (
            Path(self.temp.name) / "agent_workspace" / "workspace-a"
            / "paint" / "ai-generated" / "concept.png"
        )
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_bytes(), self.image)
        self.assertEqual(result["provider"], "OpenAI")
        self.assertEqual(result["runtime"], "cloud")
        self.assertEqual(result["path"], "paint/ai-generated/concept.png")
        self.assertEqual(result["width"], 2)
        self.assertEqual(result["height"], 3)
        self.assertEqual(result["sha256"], hashlib.sha256(self.image).hexdigest())
        self.assertTrue(result["read_back_verified"])
        self.assertTrue(result["provenance_verified"])
        self.assertEqual(result["version_number"], 1)
        self.assertTrue(result["cloud_processing_confirmed"])
        self.assertNotIn("test-secret-never-return-this", json.dumps(result))
        self.assertEqual(len(self.calls), 1)
        request, timeout = self.calls[0]
        self.assertEqual(request.full_url, "https://api.openai.com/v1/images/generations")
        self.assertEqual(timeout, 90.0)
        request_body = json.loads(request.data.decode("utf-8"))
        self.assertEqual(request_body["model"], "gpt-image-2.5-flare")
        self.assertEqual(request_body["n"], 1)
        self.assertEqual(request_body["output_format"], "png")

    def test_cloud_confirmation_is_mandatory_before_provider_call(self):
        payload = dict(self.payload, confirm_cloud_processing=False)
        with self.assertRaises(PermissionError):
            self.adapter.execute(_Context(), payload)
        self.assertEqual(self.calls, [])

    def test_provider_opt_in_is_mandatory(self):
        self.environment["SOVEREIGN_OPENAI_IMAGE_GENERATION_ENABLED"] = "false"
        with self.assertRaises(PermissionError):
            self.adapter.execute(_Context(), self.payload)
        self.assertEqual(self.calls, [])

    def test_missing_api_key_fails_closed(self):
        self.environment.pop("OPENAI_API_KEY")
        with self.assertRaisesRegex(RuntimeError, "OPENAI_API_KEY is missing"):
            self.adapter.execute(_Context(), self.payload)
        self.assertEqual(self.calls, [])

    def test_unapproved_model_identifier_is_rejected(self):
        self.environment["SOVEREIGN_OPENAI_IMAGE_MODEL"] = "https://attacker.invalid/model"
        with self.assertRaises(ValueError):
            self.adapter.execute(_Context(), self.payload)
        self.assertEqual(self.calls, [])

    def test_existing_target_is_rejected_before_billable_provider_call(self):
        target = (
            Path(self.temp.name) / "agent_workspace" / "workspace-a"
            / "paint" / "ai-generated" / "concept.png"
        )
        target.parent.mkdir(parents=True)
        target.write_bytes(b"keep-existing")
        with self.assertRaises(FileExistsError):
            self.adapter.execute(_Context(), self.payload)
        self.assertEqual(target.read_bytes(), b"keep-existing")
        self.assertEqual(self.calls, [])

    def test_version_parent_must_be_a_workspace_paint_image_with_verified_history(self):
        with self.assertRaises(ValueError):
            validate_image_request(dict(self.payload, version_of="../outside.png"))
        with self.assertRaises(ValueError):
            validate_image_request(dict(self.payload, version_of="C:/outside.png"))
        calls = []
        adapter = QwenImageGenerationAdapter(
            self.db_path, opener=lambda request, timeout: calls.append(request), environ={}
        )
        with self.assertRaisesRegex(ValueError, "does not exist in this workspace"):
            adapter.execute(_Context(), dict(self.payload, version_of="paint/missing.png"))
        self.assertEqual(calls, [])

    def test_prompt_and_filename_validation_reject_path_traversal(self):
        with self.assertRaises(ValueError):
            validate_image_request(dict(self.payload, filename="../outside.png"))
        with self.assertRaises(ValueError):
            validate_image_request(dict(self.payload, prompt="\x00bad"))

    def test_png_chunk_corruption_is_rejected(self):
        corrupt = bytearray(self.image)
        corrupt[20] ^= 0x01
        with self.assertRaises(ValueError):
            _validated_png(bytes(corrupt))

    def test_png_compressed_pixel_corruption_is_rejected_even_with_recomputed_crc(self):
        corrupt = bytearray(self.image)
        type_offset = corrupt.index(b"IDAT")
        length = struct.unpack_from(">I", corrupt, type_offset - 4)[0]
        data_offset = type_offset + 4
        crc_offset = data_offset + length
        corrupt[data_offset + 2] ^= 0x7F
        crc = zlib.crc32(bytes(corrupt[type_offset:crc_offset])) & 0xFFFFFFFF
        struct.pack_into(">I", corrupt, crc_offset, crc)
        with self.assertRaises(ValueError):
            _validated_png(bytes(corrupt))

    def test_provider_rate_limit_is_not_retried_or_exposed(self):
        calls = []

        def limited(request, timeout):
            calls.append(request)
            raise urllib.error.HTTPError(
                request.full_url, 429, "limited",
                {"Retry-After": "60"}, None
            )

        adapter = OpenAIImageGenerationAdapter(
            self.db_path, environ=self.environment, opener=limited
        )
        with self.assertRaisesRegex(RuntimeError, "no automatic retry"):
            adapter.execute(_Context(), self.payload)
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()


class ImageGenerationPluginRegistrationTests(unittest.TestCase):
    def test_cloud_plugin_is_not_auto_installed_and_requires_high_risk_approval(self):
        from sovereign_core.builtin_plugins import register_builtin_ai_image_generation_plugin
        from sovereign_core.image_generation import CAPABILITY_ID, PLUGIN_ID
        from sovereign_core.plugin_lifecycle import PluginLifecycleStore
        from sovereign_core.plugin_runtime import PluginApprovalRequired, PluginRuntime
        from sovereign_core.store import TaskStore
        from sovereign_core.workspaces import WorkspaceService

        with tempfile.TemporaryDirectory() as folder:
            db_path = Path(folder) / "sovereign.sqlite3"
            workspaces = WorkspaceService(db_path)
            workspaces.ensure_default_workspaces()
            workspace = workspaces.list_workspaces()[0]
            lifecycle = PluginLifecycleStore(db_path)
            tasks = TaskStore(db_path)
            runtime = PluginRuntime(lifecycle, approval_store=tasks)

            self.assertTrue(
                register_builtin_ai_image_generation_plugin(lifecycle, runtime, db_path)
            )
            metadata = lifecycle.get_registry_plugin(PLUGIN_ID)
            capability = metadata["capabilities"][0]
            self.assertEqual(capability["capability_id"], CAPABILITY_ID)
            self.assertEqual(capability["execution_target"], "cloud")
            self.assertEqual(capability["risk_level"], "high")
            self.assertIsNone(lifecycle.get_workspace_plugin(workspace.id, PLUGIN_ID))

            lifecycle.install(workspace.id, PLUGIN_ID)
            lifecycle.set_permission(workspace.id, PLUGIN_ID, CAPABILITY_ID, True)
            lifecycle.set_enabled(workspace.id, PLUGIN_ID, True)
            payload = {
                "filename": "approved.png",
                "prompt": "A test image",
                "confirm_cloud_processing": True,
            }
            with self.assertRaises(PluginApprovalRequired) as pending:
                runtime.invoke(workspace.id, PLUGIN_ID, CAPABILITY_ID, payload, actor="test")
            approval = tasks.get_plugin_approval_request(
                workspace.id, pending.exception.approval_id
            )
            self.assertEqual(approval["risk_level"], "high")
            self.assertEqual(approval["status"], "pending")
            description = json.loads(approval["contract_json"])["description"]
            self.assertIn("public no-key Qwen first", description)
            self.assertIn("local_fallback", description)
            self.assertIn("Paid generation is never an automatic fallback", description)
