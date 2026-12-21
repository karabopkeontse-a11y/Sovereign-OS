"""Tests for the shipped first-party workspace file plugin."""
import os
import tempfile
import unittest
from pathlib import Path

from sovereign_core.builtin_plugins import PLUGIN_ID, register_builtin_workspace_plugin
from sovereign_core.plugin_lifecycle import PluginLifecycleStore
from sovereign_core.plugin_runtime import PluginRuntime
from sovereign_core.store import TaskStore
from sovereign_core.workspaces import WorkspaceService


class BuiltinWorkspacePluginTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "sovereign.sqlite3"
        self.workspaces = WorkspaceService(self.db_path)
        self.workspaces.ensure_default_workspaces()
        self.tasks = TaskStore(self.db_path)
        self.lifecycle = PluginLifecycleStore(self.db_path)
        self.runtime = PluginRuntime(self.lifecycle, approval_store=self.tasks)
        self.workspace = next(
            item for item in self.workspaces.list_workspaces()
            if item.name == "Nikolai Creative Studio"
        )
        self.other_workspace = next(
            item for item in self.workspaces.list_workspaces()
            if item.name == "SmartFlow BW"
        )
        self.assertTrue(
            register_builtin_workspace_plugin(
                self.lifecycle, self.runtime, self.db_path
            )
        )

    def tearDown(self):
        self.temp.cleanup()

    def enable_capability(self, capability_id):
        self.lifecycle.install(self.workspace.id, PLUGIN_ID)
        self.lifecycle.set_permission(
            self.workspace.id, PLUGIN_ID, capability_id, True
        )
        self.lifecycle.set_enabled(self.workspace.id, PLUGIN_ID, True)

    def test_first_party_plugin_is_registered_but_not_auto_installed(self):
        metadata = self.lifecycle.get_registry_plugin(PLUGIN_ID)
        self.assertEqual(metadata["source_type"], "builtin")
        self.assertEqual(
            {item["capability_id"] for item in metadata["capabilities"]},
            {"workspace.list_files", "workspace.read_file"},
        )
        self.assertIsNone(
            self.lifecycle.get_workspace_plugin(self.workspace.id, PLUGIN_ID)
        )

    def test_workspace_file_listing_and_read_are_scoped_and_permissioned(self):
        from sovereign_core.agent_tools import workspace_root

        root = workspace_root(self.db_path, self.workspace.id)
        (root / "brief.md").write_text("Private workspace brief", encoding="utf-8")
        self.enable_capability("workspace.list_files")
        listed = self.runtime.invoke(
            self.workspace.id, PLUGIN_ID, "workspace.list_files", {}
        )
        self.assertEqual(listed["files"], ["brief.md"])

        # Listing permission does not silently grant the separate read capability.
        with self.assertRaises(PermissionError):
            self.runtime.invoke(
                self.workspace.id, PLUGIN_ID, "workspace.read_file",
                {"path": "brief.md"},
            )

        self.lifecycle.set_permission(
            self.workspace.id, PLUGIN_ID, "workspace.read_file", True
        )
        read = self.runtime.invoke(
            self.workspace.id, PLUGIN_ID, "workspace.read_file",
            {"path": "brief.md"},
        )
        self.assertEqual(read["content"], "Private workspace brief")

        other_root = workspace_root(self.db_path, self.other_workspace.id)
        (other_root / "other.md").write_text("Other workspace", encoding="utf-8")
        other_files = [item.name for item in other_root.rglob("*.md")]
        self.assertEqual(other_files, ["other.md"])
        self.assertNotIn("brief.md", other_files)

    def test_adapter_rejects_path_traversal_and_oversized_plugin_reads(self):
        self.enable_capability("workspace.read_file")
        with self.assertRaises(ValueError):
            self.runtime.invoke(
                self.workspace.id, PLUGIN_ID, "workspace.read_file",
                {"path": "../outside.md"},
            )

        from sovereign_core.agent_tools import workspace_root
        root = workspace_root(self.db_path, self.workspace.id)
        (root / "large.md").write_text("x" * 48_001, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "48 KB"):
            self.runtime.invoke(
                self.workspace.id, PLUGIN_ID, "workspace.read_file",
                {"path": "large.md"},
            )

    def test_reserved_plugin_collision_does_not_activate_untrusted_metadata(self):
        temp = Path(self.temp.name) / "collision.sqlite3"
        workspaces = WorkspaceService(temp)
        workspaces.ensure_default_workspaces()
        tasks = TaskStore(temp)
        lifecycle = PluginLifecycleStore(temp)
        lifecycle.register(
            plugin_id=PLUGIN_ID,
            name="Operator Supplied Collision",
            version="9.9.9",
            source_type="external",
            capabilities=[{
                "capability_id": "workspace.read_file",
                "execution_target": "local",
                "risk_level": "low",
                "contract": {},
            }],
        )
        runtime = PluginRuntime(lifecycle, approval_store=tasks)
        self.assertFalse(
            register_builtin_workspace_plugin(lifecycle, runtime, temp)
        )
        self.assertEqual(
            lifecycle.get_registry_plugin(PLUGIN_ID)["name"],
            "Operator Supplied Collision",
        )
        self.assertFalse(runtime.has_adapter(PLUGIN_ID, "workspace.read_file"))


if __name__ == "__main__":
    unittest.main()


class BuiltinBrowserPluginTests(unittest.TestCase):
    def setUp(self):
        from sovereign_core.builtin_plugins import (
            BROWSER_PLUGIN_ID, register_builtin_browser_plugin,
        )
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "browser.sqlite3"
        self.workspaces = WorkspaceService(self.db_path)
        self.workspaces.ensure_default_workspaces()
        self.tasks = TaskStore(self.db_path)
        self.lifecycle = PluginLifecycleStore(self.db_path)
        self.runtime = PluginRuntime(self.lifecycle, approval_store=self.tasks)
        self.workspace = self.workspaces.list_workspaces()[0]
        self.plugin_id = BROWSER_PLUGIN_ID
        self.assertTrue(register_builtin_browser_plugin(self.lifecycle, self.runtime))

    def tearDown(self):
        self.temp.cleanup()

    def test_public_web_reader_is_separately_registered_and_workspace_granted(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import (
            BROWSER_READER_PLUGIN_ID, register_builtin_browser_reader_plugin,
        )
        from sovereign_core.plugin_runtime import PluginExecutionContext
        self.assertTrue(register_builtin_browser_reader_plugin(self.lifecycle, self.runtime))
        metadata = self.lifecycle.get_registry_plugin(BROWSER_READER_PLUGIN_ID)
        self.assertEqual(metadata["source_type"], "builtin")
        self.assertEqual(metadata["capabilities"][0]["risk_level"], "low")
        self.assertIsNone(
            self.lifecycle.get_workspace_plugin(self.workspace.id, BROWSER_READER_PLUGIN_ID)
        )
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=BROWSER_READER_PLUGIN_ID,
            capability_id="browser.read_public_page", actor="test", request_id="test",
            version="1", execution_target="local", risk_level="low", contract={},
        )
        expected = {
            "url": "https://example.com", "title": "Example",
            "text": "Public page", "truncated": False,
        }
        with patch("sovereign_core.safe_web_reader.fetch_public_page_text", return_value=expected) as reader:
            result = self.runtime._adapters[(BROWSER_READER_PLUGIN_ID, "browser.read_public_page")].execute(
                context, {"url": "https://example.com"}
            )
        reader.assert_called_once_with("https://example.com")
        self.assertEqual(result["content_trust"], "untrusted_external_web_content")
        self.assertFalse(result["cookies_sent"])
        self.assertFalse(result["scripts_executed"])

    def test_browser_plugin_is_first_party_medium_risk_and_not_auto_installed(self):
        metadata = self.lifecycle.get_registry_plugin(self.plugin_id)
        self.assertEqual(metadata["source_type"], "builtin")
        self.assertEqual(metadata["capabilities"][0]["capability_id"], "browser.open_url")
        self.assertEqual(metadata["capabilities"][0]["risk_level"], "medium")
        self.assertIsNone(self.lifecycle.get_workspace_plugin(self.workspace.id, self.plugin_id))

    def test_browser_url_validation_and_open_are_narrow(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import BrowserOpenUrlAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="browser.open_url", actor="test", request_id="test",
            version="1", execution_target="local", risk_level="medium",
            contract={},
        )
        adapter = BrowserOpenUrlAdapter()
        with patch("webbrowser.open_new_tab", return_value=True) as opened:
            result = adapter.execute(context, {"url": "https://example.com/path?q=1"})
        self.assertEqual(result["status"], "opened")
        self.assertFalse(result["page_access"])
        opened.assert_called_once_with("https://example.com/path?q=1")
        for url in (
            "javascript:alert(1)", "file:///C:/secret.txt",
            "https://user:password@example.com", "https://example.com\\n",
            "https://", "ftp://example.com",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                adapter.execute(context, {"url": url})
        with self.assertRaises(ValueError):
            adapter.execute(context, {"url": "https://example.com", "extra": "ignored"})


    def test_browser_read_only_mode_uses_safe_text_reader_without_launching_browser(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import BrowserOpenUrlAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="browser.open_url", actor="test", request_id="test",
            version="1", execution_target="local", risk_level="medium", contract={},
        )
        expected = {"url": "https://example.com", "title": "Example", "text": "Read-only page", "truncated": False}
        with patch("sovereign_core.safe_web_reader.fetch_public_page_text", return_value=expected) as reader, patch("webbrowser.open_new_tab") as opened:
            result = BrowserOpenUrlAdapter().execute(context, {"url": "https://example.com", "mode": "read_only"})
        reader.assert_called_once_with("https://example.com")
        opened.assert_not_called()
        self.assertTrue(result["read_only"])
        self.assertFalse(result["browser_credentials_accessed"])
        self.assertFalse(result["cookies_sent"])
        self.assertEqual(result["text"], "Read-only page")
        self.assertEqual(result["content_trust"], "untrusted_external_web_content")


    def test_browser_invocation_is_blocked_without_workspace_grant(self):
        with self.assertRaisesRegex(ValueError, "not installed"):
            self.runtime.invoke(
                self.workspace.id, self.plugin_id, "browser.open_url",
                {"url": "https://example.com"},
            )

    def test_browser_launch_creates_durable_approval_after_workspace_grant(self):
        from sovereign_core.plugin_runtime import PluginApprovalRequired
        self.lifecycle.install(self.workspace.id, self.plugin_id)
        self.lifecycle.set_permission(
            self.workspace.id, self.plugin_id, "browser.open_url", True,
            note="Workspace owner granted browser URL opening",
        )
        self.lifecycle.set_enabled(self.workspace.id, self.plugin_id, True)
        with self.assertRaises(PluginApprovalRequired) as raised:
            self.runtime.invoke(
                self.workspace.id, self.plugin_id, "browser.open_url",
                {"url": "https://example.com"},
            )
        self.assertTrue(raised.exception.approval_id)



class BuiltinPaintPluginTests(unittest.TestCase):
    def setUp(self):
        from sovereign_core.builtin_plugins import PAINT_PLUGIN_ID, register_builtin_paint_plugin
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "paint.sqlite3"
        self.workspaces = WorkspaceService(self.db_path)
        self.workspaces.ensure_default_workspaces()
        self.tasks = TaskStore(self.db_path)
        self.lifecycle = PluginLifecycleStore(self.db_path)
        self.runtime = PluginRuntime(self.lifecycle, approval_store=self.tasks)
        self.workspace = next(item for item in self.workspaces.list_workspaces()
                              if item.name == "Nikolai Creative Studio")
        self.plugin_id = PAINT_PLUGIN_ID
        self.assertTrue(register_builtin_paint_plugin(self.lifecycle, self.runtime, self.db_path))

    def tearDown(self):
        self.temp.cleanup()

    @unittest.skipUnless(os.name == "nt", "Windows Store Paint alias is Windows-only")
    def test_paint_adapter_resolves_windows_store_execution_alias(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import PaintOpenWorkspaceImageAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        from sovereign_core.agent_tools import workspace_root
        import struct

        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="paint.open_workspace_image", actor="test",
            request_id="store-alias-test", version="1", execution_target="local",
            risk_level="medium", contract={},
        )
        root = workspace_root(self.db_path, self.workspace.id)
        folder = root / "paint"
        folder.mkdir(parents=True, exist_ok=True)
        original = (
            struct.pack("<2sIHHI", b"BM", 58, 0, 0, 54)
            + struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 2835, 2835, 0, 0)
            + bytes(4)
        )
        (folder / "source.bmp").write_bytes(original)
        alias = Path(self.temp.name) / "Microsoft" / "WindowsApps" / "mspaint.exe"
        alias.parent.mkdir(parents=True)
        alias.write_bytes(b"test alias")
        with patch("shutil.which", return_value=None), patch.dict(
            os.environ, {"LOCALAPPDATA": self.temp.name, "WINDIR": self.temp.name}
        ), patch("subprocess.Popen", return_value=type("Process", (), {"pid": 456})()) as launch:
            result = PaintOpenWorkspaceImageAdapter(self.db_path).execute(
                context, {"path": "paint/source.bmp"}
            )
        self.assertEqual(result["status"], "launch_pending")
        self.assertFalse(result["window_verified"])
        self.assertEqual(launch.call_args.args[0][0], str(alias))
        self.assertFalse(launch.call_args.kwargs["shell"])

    def test_paint_plugin_is_first_party_medium_risk_and_not_auto_installed(self):
        metadata = self.lifecycle.get_registry_plugin(self.plugin_id)
        self.assertEqual(metadata["source_type"], "builtin")
        self.assertEqual(metadata["capabilities"][0]["capability_id"], "paint.open_workspace_image")
        self.assertEqual(metadata["capabilities"][0]["risk_level"], "medium")
        self.assertIsNone(self.lifecycle.get_workspace_plugin(self.workspace.id, self.plugin_id))

    def test_paint_adapter_creates_safe_editable_copy_and_preserves_original(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import PaintOpenWorkspaceImageAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        from sovereign_core.agent_tools import workspace_root
        import struct
        from types import MappingProxyType
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="paint.open_workspace_image", actor="test",
            request_id="test", version="1", execution_target="local",
            risk_level="medium", contract={},
        )
        root = workspace_root(self.db_path, self.workspace.id)
        paint_dir = root / "paint"
        paint_dir.mkdir(parents=True, exist_ok=True)
        source_file = paint_dir / "source.bmp"
        original = (
            struct.pack("<2sIHHI", b"BM", 58, 0, 0, 54)
            + struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 2835, 2835, 0, 0)
            + bytes(4)
        )
        source_file.write_bytes(original)
        with patch("shutil.which", return_value="C:/Windows/System32/mspaint.exe"):
            with patch("subprocess.Popen", return_value=type("Process", (), {"pid": 123})()) as launch:
                # PluginRuntime intentionally supplies an immutable MappingProxyType.
                result = PaintOpenWorkspaceImageAdapter(self.db_path).execute(
                    context, MappingProxyType({"path": "paint/source.bmp"}))
        self.assertEqual(result["status"], "launch_pending")
        self.assertFalse(result["window_verified"])
        self.assertEqual(result["application"], "Microsoft Paint")
        self.assertTrue(result["original_preserved"])
        self.assertEqual(source_file.read_bytes(), original)
        self.assertEqual((root / result["editable_copy_path"]).read_bytes(), original)
        self.assertTrue(result["editable_copy_path"].startswith("paint-edits/so-paint-"))
        self.assertFalse(launch.call_args.kwargs["shell"])
        with self.assertRaises(ValueError):
            PaintOpenWorkspaceImageAdapter(self.db_path).execute(
                context, {"path": "../outside.bmp"})

    def test_paint_adapter_accepts_nested_workspace_image_paths_without_manual_paint_folder(self):
        import struct
        from unittest.mock import patch
        from sovereign_core.agent_tools import workspace_root
        from sovereign_core.builtin_plugins import PaintOpenWorkspaceImageAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="paint.open_workspace_image", actor="test",
            request_id="nested-path", version="1", execution_target="local",
            risk_level="medium", contract={},
        )
        root = workspace_root(self.db_path, self.workspace.id)
        folder = root / "campaign assets" / "final exports"
        folder.mkdir(parents=True)
        source = folder / "paint-canva.bmp"
        original = (
            struct.pack("<2sIHHI", b"BM", 58, 0, 0, 54)
            + struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 2835, 2835, 0, 0)
            + bytes(4)
        )
        source.write_bytes(original)
        with patch("shutil.which", return_value="mspaint.exe"), patch(
            "subprocess.Popen", return_value=type("Process", (), {"pid": 987})()
        ):
            result = PaintOpenWorkspaceImageAdapter(self.db_path).execute(
                context, {"path": "campaign assets/final exports/paint-canva.bmp"}
            )
        self.assertEqual(result["source_path"], "campaign assets/final exports/paint-canva.bmp")
        self.assertTrue(result["editable_copy_path"].startswith("paint-edits/so-paint-"))
        self.assertEqual((root / result["editable_copy_path"]).read_bytes(), original)
        self.assertEqual(source.read_bytes(), original)

    def test_paint_adapter_accepts_png_and_jpeg_without_modifying_originals(self):
        import io
        from unittest.mock import patch
        from PIL import Image
        from sovereign_core.builtin_plugins import PaintOpenWorkspaceImageAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        from sovereign_core.agent_tools import workspace_root

        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="paint.open_workspace_image", actor="test",
            request_id="test", version="1", execution_target="local",
            risk_level="medium", contract={},
        )
        root = workspace_root(self.db_path, self.workspace.id)
        folder = root / "paint"
        folder.mkdir(parents=True, exist_ok=True)
        with patch("shutil.which", return_value="C:/Windows/System32/mspaint.exe"), patch(
            "subprocess.Popen", return_value=type("Process", (), {"pid": 123})()
        ):
            for name, image_format, reported_format in (
                ("photo.png", "PNG", "PNG"), ("photo.jpg", "JPEG", "JPG")
            ):
                with self.subTest(name=name):
                    buffer = io.BytesIO()
                    Image.new("RGB", (2, 3), (24, 80, 160)).save(buffer, format=image_format)
                    original = buffer.getvalue()
                    source = folder / name
                    source.write_bytes(original)
                    result = PaintOpenWorkspaceImageAdapter(self.db_path).execute(
                        context, {"path": "paint/" + name}
                    )
                    self.assertEqual(result["image_format"], reported_format)
                    self.assertFalse(result["converted_to_png"])
                    self.assertEqual(source.read_bytes(), original)
                    self.assertEqual((root / result["editable_copy_path"]).read_bytes(), original)

    def test_paint_adapter_supports_gif_tiff_and_converts_webp_to_png(self):
        import io
        from unittest.mock import patch
        from PIL import Image
        from sovereign_core.builtin_plugins import PaintOpenWorkspaceImageAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        from sovereign_core.agent_tools import workspace_root

        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="paint.open_workspace_image", actor="test",
            request_id="raster-formats", version="1", execution_target="local",
            risk_level="medium", contract={},
        )
        root = workspace_root(self.db_path, self.workspace.id)
        folder = root / "image formats"
        folder.mkdir(parents=True, exist_ok=True)
        with patch("shutil.which", return_value="C:/Windows/System32/mspaint.exe"), patch(
            "subprocess.Popen", return_value=type("Process", (), {"pid": 321})()
        ):
            for name, image_format, expected_copy_suffix, converted in (
                ("animated.gif", "GIF", ".gif", False),
                ("scan.tiff", "TIFF", ".tiff", False),
                ("graphic.webp", "WEBP", ".png", True),
            ):
                with self.subTest(name=name):
                    buffer = io.BytesIO()
                    Image.new("RGB", (4, 3), (90, 30, 150)).save(buffer, format=image_format)
                    original = buffer.getvalue()
                    source = folder / name
                    source.write_bytes(original)
                    result = PaintOpenWorkspaceImageAdapter(self.db_path).execute(
                        context, {"path": "image formats/" + name}
                    )
                    editable = root / result["editable_copy_path"]
                    self.assertEqual(result["image_format"], image_format)
                    self.assertEqual(result["converted_to_png"], converted)
                    self.assertEqual(editable.suffix, expected_copy_suffix)
                    self.assertEqual(source.read_bytes(), original)
                    with Image.open(editable) as opened:
                        self.assertEqual(opened.format, "PNG" if converted else image_format)

    def test_paint_adapter_converts_multiframe_gif_to_first_frame_png(self):
        import io
        from unittest.mock import patch
        from PIL import Image
        from sovereign_core.builtin_plugins import PaintOpenWorkspaceImageAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        from sovereign_core.agent_tools import workspace_root

        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="paint.open_workspace_image", actor="test",
            request_id="animated-image", version="1", execution_target="local",
            risk_level="medium", contract={},
        )
        root = workspace_root(self.db_path, self.workspace.id)
        folder = root / "animations"
        folder.mkdir(parents=True, exist_ok=True)
        source = folder / "two-frames.gif"
        frames = [Image.new("RGB", (3, 2), color) for color in ("red", "blue")]
        buffer = io.BytesIO()
        frames[0].save(buffer, format="GIF", save_all=True, append_images=frames[1:], duration=100, loop=0)
        original = buffer.getvalue()
        source.write_bytes(original)
        with patch("shutil.which", return_value="C:/Windows/System32/mspaint.exe"), patch(
            "subprocess.Popen", return_value=type("Process", (), {"pid": 456})()
        ):
            result = PaintOpenWorkspaceImageAdapter(self.db_path).execute(
                context, {"path": "animations/two-frames.gif"}
            )
        editable = root / result["editable_copy_path"]
        self.assertTrue(result["converted_to_png"])
        self.assertEqual(result["source_frame_count"], 2)
        self.assertEqual(editable.suffix, ".png")
        self.assertEqual(source.read_bytes(), original)
        with Image.open(editable) as opened:
            self.assertEqual(opened.format, "PNG")

    def test_paint_approved_mission_executes_and_consumes_approval(self):
        import json
        import struct
        from unittest.mock import patch
        from sovereign_core.agent_tools import workspace_root
        from sovereign_core.plugin_runtime import (
            PluginApprovalRequired, plugin_runtime_invocation_executor,
        )

        self.lifecycle.install(self.workspace.id, self.plugin_id)
        self.lifecycle.set_permission(
            self.workspace.id, self.plugin_id, "paint.open_workspace_image", True,
            note="Approved Paint execution test",
        )
        self.lifecycle.set_enabled(self.workspace.id, self.plugin_id, True)

        root = workspace_root(self.db_path, self.workspace.id)
        paint_dir = root / "paint"
        paint_dir.mkdir(parents=True, exist_ok=True)
        source = paint_dir / "mission-source.bmp"
        source.write_bytes(
            struct.pack("<2sIHHI", b"BM", 58, 0, 0, 54)
            + struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 2835, 2835, 0, 0)
            + bytes(4)
        )

        with self.assertRaises(PluginApprovalRequired) as raised:
            self.runtime.invoke(
                self.workspace.id, self.plugin_id, "paint.open_workspace_image",
                {"path": "paint/mission-source.bmp"},
            )
        approval_id = raised.exception.approval_id
        self.tasks.decide_plugin_approval_request(
            self.workspace.id, approval_id, "approved",
            decided_by="test_owner", note="Execute this exact Paint action",
        )
        mission = self.tasks.create_mission_job(
            self.workspace.id,
            "Paint: open approved workspace image",
            {
                "kind": "plugin_runtime_invocation",
                "plugin_id": self.plugin_id,
                "capability_id": "paint.open_workspace_image",
                "approval_id": approval_id,
                "payload": {"path": "paint/mission-source.bmp"},
            },
            idempotency_key="plugin-approval:" + approval_id,
            max_attempts=1,
        )

        class MissionContext:
            workspace_id = self.workspace.id
            mission_id = mission["id"]

            @staticmethod
            def check_cancelled():
                return None

        with patch(
            "sovereign_core.builtin_plugins.shutil.which",
            return_value="mspaint.exe",
        ), patch(
            "subprocess.Popen",
            return_value=type("Process", (), {"pid": 987})(),
        ):
            result = plugin_runtime_invocation_executor(self.runtime)(
                mission, MissionContext()
            )

        self.assertEqual(result["result"]["status"], "launch_pending")
        self.assertEqual(result["result"]["launch_status"], "process_started")
        self.assertFalse(result["result"]["window_verified"])
        self.assertIsNone(result["result"]["window_title"])
        self.assertTrue(result["result"]["original_preserved"])
        self.assertTrue((root / result["result"]["editable_copy_path"]).is_file())
        completed_approval = self.tasks.get_plugin_approval_request(
            self.workspace.id, approval_id
        )
        self.assertEqual(completed_approval["status"], "consumed")

    def test_paint_open_requires_workspace_grant_and_durable_approval(self):
        from sovereign_core.plugin_runtime import PluginApprovalRequired
        with self.assertRaisesRegex(ValueError, "not installed"):
            self.runtime.invoke(self.workspace.id, self.plugin_id,
                                "paint.open_workspace_image", {"path": "paint/source.bmp"})
        self.lifecycle.install(self.workspace.id, self.plugin_id)
        self.lifecycle.set_permission(self.workspace.id, self.plugin_id,
                                      "paint.open_workspace_image", True,
                                      note="Workspace owner approved Paint integration")
        self.lifecycle.set_enabled(self.workspace.id, self.plugin_id, True)
        with self.assertRaises(PluginApprovalRequired) as raised:
            self.runtime.invoke(self.workspace.id, self.plugin_id,
                                "paint.open_workspace_image", {"path": "paint/source.bmp"})
        self.assertTrue(raised.exception.approval_id)





class BuiltinEmailPluginTests(unittest.TestCase):
    def setUp(self):
        from sovereign_core.builtin_plugins import EMAIL_PLUGIN_ID, register_builtin_email_plugin
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "email.sqlite3"
        self.workspaces = WorkspaceService(self.db_path)
        self.workspaces.ensure_default_workspaces()
        self.tasks = TaskStore(self.db_path)
        self.lifecycle = PluginLifecycleStore(self.db_path)
        self.runtime = PluginRuntime(self.lifecycle, approval_store=self.tasks)
        self.workspace = self.workspaces.list_workspaces()[0]
        self.plugin_id = EMAIL_PLUGIN_ID
        self.assertTrue(register_builtin_email_plugin(self.lifecycle, self.runtime))

    def tearDown(self):
        self.temp.cleanup()

    def test_email_plugin_is_draft_only_and_requires_approval(self):
        from sovereign_core.plugin_runtime import PluginApprovalRequired
        self.lifecycle.install(self.workspace.id, self.plugin_id)
        self.lifecycle.set_permission(self.workspace.id, self.plugin_id, "email.compose_draft", True)
        self.lifecycle.set_enabled(self.workspace.id, self.plugin_id, True)
        with self.assertRaises(PluginApprovalRequired):
            self.runtime.invoke(self.workspace.id, self.plugin_id, "email.compose_draft", {
                "to": "person@example.com", "subject": "Hello", "body": "Draft only"
            })

    def test_email_adapter_opens_draft_without_sending(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import EmailComposeDraftAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="email.compose_draft", actor="test", request_id="test",
            version="1", execution_target="local", risk_level="medium", contract={},
        )
        with patch("webbrowser.open", return_value=True) as opened:
            result = EmailComposeDraftAdapter().execute(context, {
                "to": "Person <person@example.com>", "subject": "Hello", "body": "A draft\nWith a second line"
            })
        self.assertEqual(result["status"], "draft_opened")
        self.assertFalse(result["message_sent"])
        self.assertFalse(result["inbox_accessed"])
        self.assertFalse(result["credentials_accessed"])
        self.assertIn("mailto:person@example.com", opened.call_args.args[0])

    def test_email_adapter_rejects_invalid_and_oversized_payloads(self):
        from sovereign_core.builtin_plugins import EmailComposeDraftAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="email.compose_draft", actor="test", request_id="test",
            version="1", execution_target="local", risk_level="medium", contract={},
        )
        for payload in (
            {"to": "not-an-email", "subject": "Hi", "body": "Body"},
            {"to": "person@example.com", "subject": "Hi", "body": "x" * 4001},
            {"to": "person@example.com" + chr(13) + chr(10) + "Bcc:evil@example.com", "subject": "Hi", "body": "Body"},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                EmailComposeDraftAdapter().execute(context, payload)


class BuiltinDocumentsPluginTests(unittest.TestCase):
    def setUp(self):
        from sovereign_core.builtin_plugins import (
            DOCUMENTS_PLUGIN_ID, register_builtin_documents_plugin,
        )
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "documents.sqlite3"
        self.workspaces = WorkspaceService(self.db_path)
        self.workspaces.ensure_default_workspaces()
        self.tasks = TaskStore(self.db_path)
        self.lifecycle = PluginLifecycleStore(self.db_path)
        self.runtime = PluginRuntime(self.lifecycle, approval_store=self.tasks)
        self.workspace = next(item for item in self.workspaces.list_workspaces()
                              if item.name == "Nikolai Creative Studio")
        self.plugin_id = DOCUMENTS_PLUGIN_ID
        self.assertTrue(register_builtin_documents_plugin(
            self.lifecycle, self.runtime, self.db_path
        ))

    def tearDown(self):
        self.temp.cleanup()

    def test_document_helper_accepts_valid_macro_free_ooxml_formats(self):
        import zipfile
        import sovereign_core.api
        from sovereign_core.api import open_workspace_document
        root = self.temp.name
        documents = Path(root) / "documents"
        documents.mkdir(exist_ok=True)
        fixtures = {
            "report.docx": ("word/document.xml", b"<document/>"),
            "budget.xlsx": ("xl/workbook.xml", b"<workbook/>"),
            "slides.pptx": ("ppt/presentation.xml", b"<presentation/>"),
        }
        for filename, (member, payload) in fixtures.items():
            target = documents / filename
            with zipfile.ZipFile(target, "w") as archive:
                archive.writestr("[Content_Types].xml", b"<Types/>")
                archive.writestr(member, payload)
            with self.subTest(filename=filename):
                result = open_workspace_document(Path(root), "documents/" + filename, launch=False)
                self.assertFalse(result["opened"])
                self.assertEqual(result["format"], filename.rsplit(".", 1)[1].upper())

    def test_document_helper_rejects_macro_enabled_and_invalid_office_files(self):
        from sovereign_core.api import open_workspace_document
        with self.assertRaisesRegex(ValueError, "Supported formats"):
            open_workspace_document(Path(self.temp.name), "documents/macro.docm", launch=False)
        with self.assertRaisesRegex(ValueError, "Supported formats"):
            open_workspace_document(Path(self.temp.name), "documents/legacy.doc", launch=False)

    def test_document_helper_rejects_macro_payloads_and_archive_traversal(self):
        import zipfile
        from sovereign_core.api import open_workspace_document
        root = Path(self.temp.name)
        documents = root / "documents"
        documents.mkdir(exist_ok=True)
        macro = documents / "macro.docx"
        with zipfile.ZipFile(macro, "w") as archive:
            archive.writestr("[Content_Types].xml", b"<Types/>")
            archive.writestr("word/document.xml", b"<document/>")
            archive.writestr("word/vbaProject.bin", b"macro")
        with self.assertRaisesRegex(ValueError, "Macro-bearing"):
            open_workspace_document(root, "documents/macro.docx", launch=False)
        traversal = documents / "traversal.docx"
        with zipfile.ZipFile(traversal, "w") as archive:
            archive.writestr("[Content_Types].xml", b"<Types/>")
            archive.writestr("word/document.xml", b"<document/>")
            archive.writestr("../outside.txt", b"outside")
        with self.assertRaisesRegex(ValueError, "unsafe archive path"):
            open_workspace_document(root, "documents/traversal.docx", launch=False)


    def test_documents_plugin_is_first_party_medium_risk_and_not_auto_installed(self):
        metadata = self.lifecycle.get_registry_plugin(self.plugin_id)
        self.assertEqual(metadata["source_type"], "builtin")
        self.assertEqual(
            metadata["capabilities"][0]["capability_id"],
            "documents.open_workspace_odt",
        )
        self.assertEqual(metadata["capabilities"][0]["risk_level"], "medium")
        self.assertIsNone(self.lifecycle.get_workspace_plugin(
            self.workspace.id, self.plugin_id
        ))

    def test_document_adapter_uses_workspace_confined_integrity_checked_helper(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import OpenWorkspaceOdtAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="documents.open_workspace_odt", actor="test",
            request_id="test", version="1", execution_target="local",
            risk_level="medium", contract={},
        )
        expected = {"opened": True, "file_name": "brief.odt",
                    "path": "agent_workspace/brief.odt", "process_id": 123,
                    "application": "LibreOffice Writer", "window_verified": True}
        with patch("sovereign_core.api.open_workspace_document",
                   return_value=expected) as opener:
            result = OpenWorkspaceOdtAdapter(self.db_path).execute(
                context, {"path": "agent_workspace/brief.odt"}
            )
        self.assertEqual(result["status"], "opened")
        self.assertEqual(result["application"], "LibreOffice Writer")
        self.assertFalse(result["workspace_file_access_granted"])
        opener.assert_called_once()
        self.assertEqual(opener.call_args.args[1], "agent_workspace/brief.odt")
        for payload in (
            {"path": "../outside.odt"},
            {"path": "agent_workspace/secret.docx"},
            {"path": "agent_workspace/brief.odt", "extra": True},
        ):
            with self.subTest(payload=payload):
                with patch("sovereign_core.api.open_workspace_document",
                           side_effect=ValueError("invalid path")):
                    with self.assertRaises(ValueError):
                        OpenWorkspaceOdtAdapter(self.db_path).execute(
                            context, payload
                        )

    def test_document_open_requires_workspace_grant_and_durable_approval(self):
        from sovereign_core.plugin_runtime import PluginApprovalRequired
        with self.assertRaisesRegex(ValueError, "not installed"):
            self.runtime.invoke(
                self.workspace.id, self.plugin_id,
                "documents.open_workspace_odt",
                {"path": "agent_workspace/brief.odt"},
            )
        self.lifecycle.install(self.workspace.id, self.plugin_id)
        self.lifecycle.set_permission(
            self.workspace.id, self.plugin_id,
            "documents.open_workspace_odt", True,
            note="Workspace owner approved single ODT opening",
        )
        self.lifecycle.set_enabled(self.workspace.id, self.plugin_id, True)
        with self.assertRaises(PluginApprovalRequired) as raised:
            self.runtime.invoke(
                self.workspace.id, self.plugin_id,
                "documents.open_workspace_odt",
                {"path": "agent_workspace/brief.odt"},
            )
        self.assertTrue(raised.exception.approval_id)



class BuiltinImageEditorPluginTests(unittest.TestCase):
    def setUp(self):
        from sovereign_core.builtin_plugins import (
            register_builtin_gimp_plugin, register_builtin_krita_plugin,
            register_builtin_inkscape_plugin, register_builtin_photoshop_plugin,
        )
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "image-editors.sqlite3"
        self.workspaces = WorkspaceService(self.db_path)
        self.workspaces.ensure_default_workspaces()
        self.tasks = TaskStore(self.db_path)
        self.lifecycle = PluginLifecycleStore(self.db_path)
        self.runtime = PluginRuntime(self.lifecycle, approval_store=self.tasks)
        self.workspace = next(item for item in self.workspaces.list_workspaces()
                              if item.name == "Nikolai Creative Studio")
        self.assertTrue(register_builtin_gimp_plugin(
            self.lifecycle, self.runtime, self.db_path
        ))
        self.assertTrue(register_builtin_krita_plugin(
            self.lifecycle, self.runtime, self.db_path
        ))
        self.assertTrue(register_builtin_inkscape_plugin(
            self.lifecycle, self.runtime, self.db_path
        ))
        self.assertTrue(register_builtin_photoshop_plugin(
            self.lifecycle, self.runtime, self.db_path
        ))

    def tearDown(self):
        self.temp.cleanup()

    def test_image_editors_are_fixed_first_party_medium_risk_and_not_auto_installed(self):
        for plugin_id, capability_id in (
            ("sovereign.gimp", "gimp.open_workspace_image"),
            ("sovereign.krita", "krita.open_workspace_image"),
            ("sovereign.inkscape", "inkscape.open_workspace_image"),
            ("sovereign.photoshop", "photoshop.open_workspace_image"),
        ):
            with self.subTest(plugin_id=plugin_id):
                metadata = self.lifecycle.get_registry_plugin(plugin_id)
                self.assertEqual(metadata["source_type"], "builtin")
                self.assertEqual(metadata["capabilities"][0]["capability_id"], capability_id)
                self.assertEqual(metadata["capabilities"][0]["risk_level"], "medium")
                self.assertIsNone(self.lifecycle.get_workspace_plugin(
                    self.workspace.id, plugin_id
                ))

    def test_inkscape_and_photoshop_adapters_open_verified_workspace_copies(self):
        import struct
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import WorkspaceImageEditorAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        from sovereign_core.agent_tools import workspace_root
        root = workspace_root(self.db_path, self.workspace.id)
        folder = root / "paint"
        folder.mkdir(parents=True, exist_ok=True)
        original = folder / "sample.bmp"
        bmp_header = struct.pack("<2sIHHI", b"BM", 58, 0, 0, 54)
        dib_header = struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 2835, 2835, 0, 0)
        original_bytes = bmp_header + dib_header + bytes(4)
        original.write_bytes(original_bytes)
        for editor_id, plugin_id, capability_id, executable in (
            ("inkscape", "sovereign.inkscape", "inkscape.open_workspace_image", "C:/Program Files/Inkscape/bin/inkscape.exe"),
            ("photoshop", "sovereign.photoshop", "photoshop.open_workspace_image", "C:/Program Files/Adobe/Photoshop.exe"),
        ):
            with self.subTest(editor_id=editor_id):
                context = PluginExecutionContext(
                    workspace_id=self.workspace.id, plugin_id=plugin_id,
                    capability_id=capability_id, actor="test", request_id="test",
                    version="1", execution_target="local", risk_level="medium", contract={},
                )
                fake_process = type("Process", (), {"pid": 321})()
                with patch.object(WorkspaceImageEditorAdapter, "_executable", return_value=executable), patch(
                    "subprocess.Popen", return_value=fake_process
                ) as launch, patch(
                    "sovereign_core.builtin_plugins._wait_for_editor_document_window",
                    return_value="sample.bmp - " + editor_id,
                ):
                    result = WorkspaceImageEditorAdapter(self.db_path, editor_id).execute(
                        context, {"path": "paint/sample.bmp"}
                    )
                self.assertEqual(result["status"], "opened")
                self.assertTrue(result["window_verified"])
                self.assertTrue(result["original_preserved"])
                self.assertEqual(original.read_bytes(), original_bytes)
                self.assertTrue((root / result["editable_copy_path"]).is_file())
                self.assertFalse(launch.call_args.kwargs["shell"])

    def test_gimp_adapter_opens_only_verified_workspace_copy_and_preserves_original(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import WorkspaceImageEditorAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id="sovereign.gimp",
            capability_id="gimp.open_workspace_image", actor="test",
            request_id="test", version="1", execution_target="local",
            risk_level="medium", contract={},
        )
        from sovereign_core.agent_tools import workspace_root
        root = workspace_root(self.db_path, self.workspace.id)
        folder = root / "paint"
        folder.mkdir(parents=True, exist_ok=True)
        original = folder / "sample.bmp"
        import struct
        bmp_header = struct.pack("<2sIHHI", b"BM", 58, 0, 0, 54)
        dib_header = struct.pack(
            "<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 2835, 2835, 0, 0
        )
        original_bytes = bmp_header + dib_header + bytes(4)
        original.write_bytes(original_bytes)
        fake_process = type("Process", (), {"pid": 321})()
        with patch.object(WorkspaceImageEditorAdapter, "_executable",
                          return_value="C:/Program Files/GIMP/bin/gimp.exe"), patch(
            "subprocess.Popen", return_value=fake_process
        ) as launch, patch(
            "sovereign_core.builtin_plugins._wait_for_editor_document_window",
            return_value="sample.bmp - GIMP",
        ):
            result = WorkspaceImageEditorAdapter(
                self.db_path, "gimp"
            ).execute(context, {"path": "paint/sample.bmp"})
        self.assertEqual(result["status"], "opened")
        self.assertTrue(result["window_verified"])
        self.assertEqual(result["application"], "GIMP")
        self.assertTrue(result["original_preserved"])
        self.assertEqual(original.read_bytes(), original_bytes)
        self.assertTrue((root / result["editable_copy_path"]).is_file())
        launch.assert_called_once()
        self.assertFalse(launch.call_args.kwargs["shell"])
        with self.assertRaises(ValueError):
            WorkspaceImageEditorAdapter(self.db_path, "gimp").execute(
                context, {"path": "../outside.bmp"}
            )


    def test_gimp_adapter_accepts_png_and_jpeg_and_preserves_exact_original_bytes(self):
        import io
        from unittest.mock import patch
        from PIL import Image
        from sovereign_core.builtin_plugins import WorkspaceImageEditorAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        from sovereign_core.agent_tools import workspace_root
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id="sovereign.gimp",
            capability_id="gimp.open_workspace_image", actor="test",
            request_id="test", version="1", execution_target="local",
            risk_level="medium", contract={},
        )
        root = workspace_root(self.db_path, self.workspace.id)
        folder = root / "paint"
        folder.mkdir(parents=True, exist_ok=True)
        with patch.object(WorkspaceImageEditorAdapter, "_executable",
                          return_value="C:/Program Files/GIMP/bin/gimp.exe"):
            with patch("subprocess.Popen", return_value=type("Process", (), {"pid": 321})()):
                for filename, image_format, expected_format in (
                    ("photo.png", "PNG", "PNG"),
                    ("photo.jpg", "JPEG", "JPG"),
                ):
                    with self.subTest(filename=filename):
                        buffer = io.BytesIO()
                        Image.new("RGB", (2, 3), (24, 80, 160)).save(buffer, format=image_format)
                        payload_bytes = buffer.getvalue()
                        original = folder / filename
                        original.write_bytes(payload_bytes)
                        result = WorkspaceImageEditorAdapter(
                            self.db_path, "gimp"
                        ).execute(context, {"path": "paint/" + filename})
                        self.assertEqual(result["image_format"], expected_format)
                        self.assertTrue(result["original_preserved"])
                        self.assertFalse(result["converted_to_png"])
                        self.assertEqual(original.read_bytes(), payload_bytes)
                        self.assertEqual(
                            (root / result["editable_copy_path"]).read_bytes(), payload_bytes
                        )

    def test_image_editor_rejects_mismatched_extension_and_oversized_dimensions(self):
        from sovereign_core.builtin_plugins import _verified_workspace_editor_image
        from sovereign_core.agent_tools import workspace_root
        import struct
        import zlib
        root = workspace_root(self.db_path, self.workspace.id)
        folder = root / "paint"
        folder.mkdir(parents=True, exist_ok=True)
        fake_png = folder / "fake.png"
        fake_png.write_bytes(b"not a png file")
        with self.assertRaises(ValueError):
            _verified_workspace_editor_image(self.db_path, self.workspace.id, "paint/fake.png")
        png_header = (
            b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR"
            + struct.pack(">II", 20001, 1) + bytes([8, 2, 0, 0, 0])
        )
        oversized = png_header + struct.pack(">I", zlib.crc32(png_header[12:]) & 0xFFFFFFFF)
        (folder / "oversized.png").write_bytes(oversized)
        with self.assertRaises(ValueError):
            _verified_workspace_editor_image(
                self.db_path, self.workspace.id, "paint/oversized.png"
            )


    def test_image_editor_requires_workspace_install_permission_and_action_approval(self):
        from sovereign_core.plugin_runtime import PluginApprovalRequired
        plugin_id = "sovereign.krita"
        capability_id = "krita.open_workspace_image"
        with self.assertRaisesRegex(ValueError, "not installed"):
            self.runtime.invoke(
                self.workspace.id, plugin_id, capability_id,
                {"path": "paint/example.bmp"},
            )
        self.lifecycle.install(self.workspace.id, plugin_id)
        self.lifecycle.set_permission(
            self.workspace.id, plugin_id, capability_id, True,
            note="Workspace owner approved single-image editing",
        )
        self.lifecycle.set_enabled(self.workspace.id, plugin_id, True)
        with self.assertRaises(PluginApprovalRequired):
            self.runtime.invoke(
                self.workspace.id, plugin_id, capability_id,
                {"path": "paint/example.bmp"},
            )


class LocalApplicationPreflightTests(unittest.TestCase):
    def test_office_resolver_uses_matching_windows_app_when_libreoffice_is_absent(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import resolve_office_application

        with tempfile.TemporaryDirectory() as directory:
            word = Path(directory) / "WINWORD.EXE"
            word.write_bytes(b"test executable")

            def which(name):
                return str(word) if name == "winword" else None

            with patch.dict("os.environ", {
                "PROGRAMFILES": directory,
                "PROGRAMFILES(X86)": directory,
                "LOCALAPPDATA": directory,
            }), patch("sovereign_core.builtin_plugins.shutil.which", side_effect=which):
                application, executable = resolve_office_application(".docx", windows=True)
                unsupported_application, unsupported_executable = resolve_office_application(".xlsx", windows=True)
                libreoffice = Path(directory) / "LibreOffice" / "program" / "soffice.exe"
                libreoffice.parent.mkdir(parents=True)
                libreoffice.write_bytes(b"test executable")
                libreoffice_application, libreoffice_executable = resolve_office_application(".xlsx", windows=True)

        self.assertEqual(application, "Microsoft Word")
        self.assertEqual(executable, str(word))
        self.assertIsNone(unsupported_application)
        self.assertIsNone(unsupported_executable)
        self.assertEqual(libreoffice_application, "LibreOffice Calc")
        self.assertEqual(libreoffice_executable, str(libreoffice))

    def test_image_editor_preflight_distinguishes_missing_and_available_executable(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import WorkspaceImageEditorAdapter

        adapter = WorkspaceImageEditorAdapter(Path("unused.sqlite3"), "inkscape")
        with patch.object(adapter, "_executable", side_effect=FileNotFoundError("Inkscape was not found")):
            missing = adapter.health_check()
        self.assertFalse(missing["available"])
        self.assertEqual(missing["application"], "Inkscape")
        self.assertIn("not found", missing["reason"])

        with patch.object(adapter, "_executable", return_value="/usr/bin/inkscape"):
            available = adapter.health_check()
        self.assertTrue(available["available"])
        self.assertEqual(available["executable"], "/usr/bin/inkscape")
        self.assertEqual(available["reason"], "")
