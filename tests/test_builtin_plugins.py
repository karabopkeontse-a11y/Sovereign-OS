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


class BuiltinAdapterPayloadContractTests(unittest.TestCase):
    def test_all_builtin_adapters_accept_the_runtime_mapping_contract(self):
        source = (Path(__file__).resolve().parents[1] / "sovereign_core" / "builtin_plugins.py").read_text(encoding="utf-8")
        self.assertIn("from collections.abc import Mapping", source)
        self.assertNotIn("isinstance(payload, dict)", source)
        self.assertGreaterEqual(source.count("isinstance(payload, Mapping)"), 5)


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
                result = PaintOpenWorkspaceImageAdapter(self.db_path).execute(
                    context, MappingProxyType({"path": "paint/source.bmp"}))
        self.assertEqual(result["status"], "launch_pending")
        self.assertEqual(result["application"], "Microsoft Paint")
        self.assertTrue(result["original_preserved"])
        self.assertEqual(source_file.read_bytes(), original)
        self.assertEqual((root / result["editable_copy_path"]).read_bytes(), original)
        self.assertTrue(result["editable_copy_path"].startswith("paint-edits/so-paint-source-"))
        self.assertFalse(launch.call_args.kwargs["shell"])
        with self.assertRaises(ValueError):
            PaintOpenWorkspaceImageAdapter(self.db_path).execute(
                context, {"path": "../outside.bmp"})


    def test_paint_cancellation_after_copy_removes_unlaunched_edit_copy(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import PaintOpenWorkspaceImageAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        from sovereign_core.agent_tools import workspace_root
        import struct

        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="paint.open_workspace_image", actor="test",
            request_id="cancel-test", version="1", execution_target="local",
            risk_level="medium", contract={},
        )
        root = workspace_root(self.db_path, self.workspace.id)
        folder = root / "paint"
        folder.mkdir(parents=True, exist_ok=True)
        original = struct.pack("<2sIHHI", b"BM", 58, 0, 0, 54) + struct.pack(
            "<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 2835, 2835, 0, 0
        ) + bytes(4)
        source = folder / "cancel.bmp"
        source.write_bytes(original)
        with patch("sovereign_core.plugin_runtime.PluginExecutionContext.check_cancelled", side_effect=[None, RuntimeError("cancelled")]):
            with patch("shutil.which", return_value="C:/Windows/System32/mspaint.exe"):
                with patch("subprocess.Popen") as launch:
                    with self.assertRaisesRegex(RuntimeError, "cancelled"):
                        PaintOpenWorkspaceImageAdapter(self.db_path).execute(
                            context, {"path": "paint/cancel.bmp"}
                        )
        launch.assert_not_called()
        self.assertEqual(source.read_bytes(), original)
        edit_dir = root / "paint-edits"
        self.assertFalse(edit_dir.exists() and any(edit_dir.iterdir()))

    def test_paint_reports_opened_only_after_matching_visible_window_is_verified(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import PaintOpenWorkspaceImageAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        from sovereign_core.agent_tools import workspace_root
        import struct

        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="paint.open_workspace_image", actor="test",
            request_id="visible-window-test", version="1", execution_target="local",
            risk_level="medium", contract={},
        )
        root = workspace_root(self.db_path, self.workspace.id)
        folder = root / "paint"
        folder.mkdir(parents=True, exist_ok=True)
        source = folder / "visible.bmp"
        source.write_bytes(
            struct.pack("<2sIHHI", b"BM", 58, 0, 0, 54)
            + struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 2835, 2835, 0, 0)
            + bytes(4)
        )

        class FakeProcess:
            pid = 456

        with patch("shutil.which", return_value="C:/Windows/System32/mspaint.exe"):
            with patch("subprocess.Popen", return_value=FakeProcess()):
                with patch("sovereign_core.builtin_plugins._PopenProcess", FakeProcess):
                    with patch(
                        "sovereign_core.builtin_plugins._wait_for_paint_image_window",
                        return_value="visible - Paint",
                    ) as verify:
                        result = PaintOpenWorkspaceImageAdapter(self.db_path).execute(
                            context, {"path": "paint/visible.bmp"}
                        )
        self.assertEqual(result["status"], "opened")
        self.assertTrue(result["window_verified"])
        self.assertEqual(result["window_title"], "visible - Paint")
        verify.assert_called_once_with(Path(result["editable_copy_path"]).stem)


    def test_paint_window_verification_error_does_not_fail_committed_launch(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import PaintOpenWorkspaceImageAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        from sovereign_core.agent_tools import workspace_root
        import struct

        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="paint.open_workspace_image", actor="test",
            request_id="verification-error-test", version="1",
            execution_target="local", risk_level="medium", contract={},
        )
        root = workspace_root(self.db_path, self.workspace.id)
        folder = root / "paint"
        folder.mkdir(parents=True, exist_ok=True)
        source = folder / "verification-error.bmp"
        original = (
            struct.pack("<2sIHHI", b"BM", 58, 0, 0, 54)
            + struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 2835, 2835, 0, 0)
            + bytes(4)
        )
        source.write_bytes(original)

        class FakeProcess:
            pid = 789

        with patch("shutil.which", return_value="C:/Windows/System32/mspaint.exe"):
            with patch("subprocess.Popen", return_value=FakeProcess()):
                with patch("sovereign_core.builtin_plugins._PopenProcess", FakeProcess):
                    with patch(
                        "sovereign_core.builtin_plugins._wait_for_paint_image_window",
                        side_effect=ValueError("window enumeration failed"),
                    ):
                        result = PaintOpenWorkspaceImageAdapter(self.db_path).execute(
                            context, {"path": "paint/verification-error.bmp"}
                        )

        self.assertEqual(result["status"], "launch_pending")
        self.assertFalse(result["window_verified"])
        self.assertEqual(source.read_bytes(), original)
        editable = root / result["editable_copy_path"]
        self.assertTrue(editable.is_file())
        self.assertEqual(editable.read_bytes(), original)


    def test_paint_adapter_accepts_png_and_jpeg_without_modifying_originals(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import PaintOpenWorkspaceImageAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        from sovereign_core.agent_tools import workspace_root
        import struct
        import zlib
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="paint.open_workspace_image", actor="test",
            request_id="test", version="1", execution_target="local",
            risk_level="medium", contract={},
        )
        root = workspace_root(self.db_path, self.workspace.id)
        folder = root / "paint"
        folder.mkdir(parents=True, exist_ok=True)
        png_header = (
            b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR"
            + struct.pack(">II", 2, 3) + bytes([8, 2, 0, 0, 0])
        )
        png_bytes = png_header + struct.pack(">I", zlib.crc32(png_header[12:]) & 0xFFFFFFFF)
        jpeg_bytes = (
            b"\xff\xd8\xff\xc0" + struct.pack(">H", 17)
            + bytes([8]) + struct.pack(">HH", 3, 2) + bytes([3, 1, 0x11, 0, 2, 0x11, 0, 3, 0x11, 0])
            + b"\xff\xd9"
        )
        with patch("shutil.which", return_value="C:/Windows/System32/mspaint.exe"):
            with patch("subprocess.Popen", return_value=type("Process", (), {"pid": 123})()):
                for name, content, image_format in (
                    ("photo.png", png_bytes, "PNG"), ("photo.jpg", jpeg_bytes, "JPG")
                ):
                    with self.subTest(name=name):
                        source = folder / name
                        source.write_bytes(content)
                        result = PaintOpenWorkspaceImageAdapter(self.db_path).execute(
                            context, {"path": "paint/" + name}
                        )
                        self.assertEqual(result["image_format"], image_format)
                        self.assertEqual(source.read_bytes(), content)
                        self.assertEqual((root / result["editable_copy_path"]).read_bytes(), content)

    def test_paint_open_requires_workspace_grant_and_durable_approval(self):
        from sovereign_core.plugin_runtime import PluginApprovalRequired
        from sovereign_core.agent_tools import workspace_root
        import struct
        root = workspace_root(self.db_path, self.workspace.id)
        paint_dir = root / "paint"
        paint_dir.mkdir(parents=True, exist_ok=True)
        source = paint_dir / "source.bmp"
        source.write_bytes(
            struct.pack("<2sIHHI", b"BM", 58, 0, 0, 54)
            + struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 2835, 2835, 0, 0)
            + bytes(4)
        )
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

    def test_invalid_paint_image_is_rejected_before_human_approval_is_created(self):
        self.lifecycle.install(self.workspace.id, self.plugin_id)
        self.lifecycle.set_permission(
            self.workspace.id, self.plugin_id, "paint.open_workspace_image", True,
            note="Owner granted Paint integration",
        )
        self.lifecycle.set_enabled(self.workspace.id, self.plugin_id, True)
        with self.assertRaisesRegex(ValueError, "only BMP, PNG or JPEG files"):
            self.runtime.invoke(
                self.workspace.id, self.plugin_id, "paint.open_workspace_image",
                {"path": "../outside.bmp"},
            )

    def test_approved_paint_mission_dispatches_runtime_mappingproxy_and_preserves_source(self):
        from unittest.mock import patch
        import struct
        from sovereign_core.agent_tools import workspace_root
        from sovereign_core.plugin_runtime import PluginApprovalRequired

        root = workspace_root(self.db_path, self.workspace.id)
        paint_dir = root / "paint"
        paint_dir.mkdir(parents=True, exist_ok=True)
        source = paint_dir / "approved.bmp"
        original = (
            struct.pack("<2sIHHI", b"BM", 58, 0, 0, 54)
            + struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 2835, 2835, 0, 0)
            + bytes(4)
        )
        source.write_bytes(original)
        self.lifecycle.install(self.workspace.id, self.plugin_id)
        self.lifecycle.set_permission(
            self.workspace.id, self.plugin_id, "paint.open_workspace_image", True,
            note="Owner granted Paint integration",
        )
        self.lifecycle.set_enabled(self.workspace.id, self.plugin_id, True)

        with self.assertRaises(PluginApprovalRequired) as pending:
            self.runtime.invoke(
                self.workspace.id, self.plugin_id, "paint.open_workspace_image",
                {"path": "paint/approved.bmp"},
            )
        approval_id = pending.exception.approval_id
        self.tasks.decide_plugin_approval_request(
            self.workspace.id, approval_id, "approved", "workspace_owner",
            "Approve this single Paint handoff",
        )
        with patch("shutil.which", return_value="C:/Windows/System32/mspaint.exe"), patch("subprocess.Popen", return_value=type("Process", (), {"pid": 789})()):
            result = self.runtime.invoke(
                self.workspace.id, self.plugin_id, "paint.open_workspace_image",
                {"path": "paint/approved.bmp"}, approval_request_id=approval_id,
            )
        self.assertEqual(result["status"], "launch_pending")
        self.assertTrue(result["editable_copy_path"].startswith("paint-edits/so-paint-approved-"))
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual((root / result["editable_copy_path"]).read_bytes(), original)
        final_approval = self.tasks.get_plugin_approval_request(self.workspace.id, approval_id)
        self.assertEqual(final_approval["status"], "consumed")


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


    def test_email_adapter_rechecks_cancellation_at_mail_client_handoff(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import EmailComposeDraftAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id="sovereign.email",
            capability_id="email.compose_draft", actor="test", request_id="cancel-test",
            version="1", execution_target="local", risk_level="medium", contract={},
        )
        with patch("sovereign_core.plugin_runtime.PluginExecutionContext.check_cancelled", side_effect=[None, RuntimeError("cancelled")]):
            with patch("webbrowser.open") as opened:
                with self.assertRaisesRegex(RuntimeError, "cancelled"):
                    EmailComposeDraftAdapter().execute(context, {
                        "to": "person@example.com", "subject": "Hello", "body": "Draft only"
                    })
        opened.assert_not_called()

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
                    "path": "agent_workspace/brief.odt", "process_id": 123}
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

    def test_document_cancellation_at_launch_boundary_prevents_external_open(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import OpenWorkspaceOdtAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="documents.open_workspace_odt", actor="test",
            request_id="cancel-test", version="1", execution_target="local",
            risk_level="medium", contract={},
        )
        with patch(
            "sovereign_core.plugin_runtime.PluginExecutionContext.check_cancelled",
            side_effect=[None, RuntimeError("cancelled")],
        ), patch("sovereign_core.api.open_workspace_document") as opener:
            with self.assertRaisesRegex(RuntimeError, "cancelled"):
                OpenWorkspaceOdtAdapter(self.db_path).execute(
                    context, {"path": "agent_workspace/brief.odt"}
                )
        opener.assert_not_called()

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

    def tearDown(self):
        self.temp.cleanup()

    def test_image_editors_are_fixed_first_party_medium_risk_and_not_auto_installed(self):
        for plugin_id, capability_id in (
            ("sovereign.gimp", "gimp.open_workspace_image"),
            ("sovereign.krita", "krita.open_workspace_image"),
        ):
            with self.subTest(plugin_id=plugin_id):
                metadata = self.lifecycle.get_registry_plugin(plugin_id)
                self.assertEqual(metadata["source_type"], "builtin")
                self.assertEqual(metadata["capabilities"][0]["capability_id"], capability_id)
                self.assertEqual(metadata["capabilities"][0]["risk_level"], "medium")
                self.assertIsNone(self.lifecycle.get_workspace_plugin(
                    self.workspace.id, plugin_id
                ))


    def test_image_editor_cancellation_after_copy_removes_unlaunched_edit_copy(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import WorkspaceImageEditorAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        from sovereign_core.agent_tools import workspace_root
        import struct

        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id="sovereign.gimp",
            capability_id="gimp.open_workspace_image", actor="test",
            request_id="cancel-test", version="1", execution_target="local",
            risk_level="medium", contract={},
        )
        root = workspace_root(self.db_path, self.workspace.id)
        folder = root / "paint"
        folder.mkdir(parents=True, exist_ok=True)
        original = struct.pack("<2sIHHI", b"BM", 58, 0, 0, 54) + struct.pack(
            "<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 2835, 2835, 0, 0
        ) + bytes(4)
        source = folder / "cancel.bmp"
        source.write_bytes(original)
        with patch.object(WorkspaceImageEditorAdapter, "_executable", return_value="gimp.exe"):
            with patch("sovereign_core.plugin_runtime.PluginExecutionContext.check_cancelled", side_effect=[None, RuntimeError("cancelled")]):
                with patch("subprocess.Popen") as launch:
                    with self.assertRaisesRegex(RuntimeError, "cancelled"):
                        WorkspaceImageEditorAdapter(self.db_path, "gimp").execute(
                            context, {"path": "paint/cancel.bmp"}
                        )
        launch.assert_not_called()
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(list(folder.glob("cancel-gimp-edit-*")), [])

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
                          return_value="C:/Program Files/GIMP/bin/gimp.exe"):
            with patch("subprocess.Popen", return_value=fake_process) as launch:
                result = WorkspaceImageEditorAdapter(
                    self.db_path, "gimp"
                ).execute(context, {"path": "paint/sample.bmp"})
        self.assertEqual(result["status"], "opened")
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
        from unittest.mock import patch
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
        import struct
        import zlib
        png_header = (
            b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR"
            + struct.pack(">II", 2, 3) + bytes([8, 2, 0, 0, 0])
        )
        png_bytes = png_header + struct.pack(">I", zlib.crc32(png_header[12:]) & 0xFFFFFFFF)
        jpeg_bytes = (
            b"\xff\xd8\xff\xc0" + struct.pack(">H", 17)
            + bytes([8]) + struct.pack(">HH", 3, 2) + bytes([3, 1, 0x11, 0, 2, 0x11, 0, 3, 0x11, 0])
            + b"\xff\xd9"
        )
        with patch.object(WorkspaceImageEditorAdapter, "_executable",
                          return_value="C:/Program Files/GIMP/bin/gimp.exe"):
            with patch("subprocess.Popen", return_value=type("Process", (), {"pid": 321})()):
                for filename, payload_bytes, expected_format in (
                    ("photo.png", png_bytes, "PNG"),
                    ("photo.jpg", jpeg_bytes, "JPG"),
                ):
                    with self.subTest(filename=filename):
                        original = folder / filename
                        original.write_bytes(payload_bytes)
                        result = WorkspaceImageEditorAdapter(
                            self.db_path, "gimp"
                        ).execute(context, {"path": "paint/" + filename})
                        self.assertEqual(result["image_format"], expected_format)
                        self.assertTrue(result["original_preserved"])
                        self.assertEqual(original.read_bytes(), payload_bytes)
                        self.assertEqual(
                            (root / result["editable_copy_path"]).read_bytes(),
                            payload_bytes,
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


class BuiltinEditorLaunchCleanupTests(unittest.TestCase):
    """Failed editor handoffs must not strand editable copies or alter sources."""

    def setUp(self):
        import struct
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "editor-cleanup.sqlite3"
        self.workspaces = WorkspaceService(self.db_path)
        self.workspaces.ensure_default_workspaces()
        self.workspace = next(
            item for item in self.workspaces.list_workspaces()
            if item.name == "Nikolai Creative Studio"
        )
        from sovereign_core.agent_tools import workspace_root
        from sovereign_core.plugin_runtime import PluginExecutionContext
        self.root = workspace_root(self.db_path, self.workspace.id)
        self.paint_dir = self.root / "paint"
        self.paint_dir.mkdir(parents=True, exist_ok=True)
        self.original = (
            struct.pack("<2sIHHI", b"BM", 58, 0, 0, 54)
            + struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 2835, 2835, 0, 0)
            + bytes(4)
        )
        (self.paint_dir / "source.bmp").write_bytes(self.original)
        self.context = PluginExecutionContext(
            workspace_id=self.workspace.id,
            plugin_id="sovereign.paint",
            capability_id="paint.open_workspace_image",
            actor="test", request_id="launch-cleanup-test",
            version="1", execution_target="local", risk_level="medium",
            contract={},
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_paint_popen_failure_removes_edit_copy_and_preserves_source(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import PaintOpenWorkspaceImageAdapter
        with patch("shutil.which", return_value="C:/Windows/System32/mspaint.exe"):
            with patch("subprocess.Popen", side_effect=OSError("launch denied")):
                with self.assertRaisesRegex(OSError, "launch denied"):
                    PaintOpenWorkspaceImageAdapter(self.db_path).execute(
                        self.context, {"path": "paint/source.bmp"}
                    )
        self.assertEqual((self.paint_dir / "source.bmp").read_bytes(), self.original)
        edit_dir = self.root / "paint-edits"
        self.assertFalse(edit_dir.exists() and any(edit_dir.iterdir()))

    def test_paint_missing_executable_removes_edit_copy_and_preserves_source(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import PaintOpenWorkspaceImageAdapter
        with patch("shutil.which", return_value=None), patch.dict(
            "os.environ",
            {"LOCALAPPDATA": self.temp.name, "WINDIR": self.temp.name},
        ):
            with self.assertRaises(FileNotFoundError):
                PaintOpenWorkspaceImageAdapter(self.db_path).execute(
                    self.context, {"path": "paint/source.bmp"}
                )
        self.assertEqual((self.paint_dir / "source.bmp").read_bytes(), self.original)
        edit_dir = self.root / "paint-edits"
        self.assertFalse(edit_dir.exists() and any(edit_dir.iterdir()))

    def test_gimp_popen_failure_removes_edit_copy_and_preserves_source(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import WorkspaceImageEditorAdapter
        context = type(self.context)(
            workspace_id=self.workspace.id, plugin_id="sovereign.gimp",
            capability_id="gimp.open_workspace_image", actor="test",
            request_id="gimp-launch-cleanup-test", version="1",
            execution_target="local", risk_level="medium", contract={},
        )
        with patch.object(
            WorkspaceImageEditorAdapter, "_executable", return_value="gimp.exe"
        ), patch("subprocess.Popen", side_effect=OSError("launch denied")):
            with self.assertRaisesRegex(OSError, "launch denied"):
                WorkspaceImageEditorAdapter(self.db_path, "gimp").execute(
                    context, {"path": "paint/source.bmp"}
                )
        self.assertEqual((self.paint_dir / "source.bmp").read_bytes(), self.original)
        self.assertEqual(list(self.paint_dir.glob("source-gimp-edit-*")), [])
