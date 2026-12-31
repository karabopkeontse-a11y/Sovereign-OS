        self.lifecycle.install(self.other_workspace.id, self.plugin_id)
        other_installation = self.lifecycle.get_workspace_plugin(
            self.other_workspace.id, self.plugin_id
        )
        self.assertEqual(other_installation["status"], "disabled")
        self.assertFalse(
            other_installation["permissions"].get("local_tools.inventory", False)
        )
        with self.assertRaises(PermissionError):
            self.runtime.invoke(
                self.other_workspace.id, self.plugin_id, "local_tools.inventory", {}
            )
        self.assertEqual(self.inventory_calls, [])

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

    def test_browser_adapter_reports_host_and_reader_failures_without_false_success(self):
        from unittest.mock import patch
        from sovereign_core.builtin_plugins import BrowserOpenUrlAdapter
        from sovereign_core.plugin_runtime import PluginExecutionContext
        context = PluginExecutionContext(
            workspace_id=self.workspace.id, plugin_id=self.plugin_id,
            capability_id="browser.open_url", actor="test", request_id="failure-test",
            version="1", execution_target="local", risk_level="medium", contract={},
        )
        adapter = BrowserOpenUrlAdapter()
        with patch("webbrowser.open_new_tab", return_value=False) as opened:
            with self.assertRaisesRegex(RuntimeError, "did not confirm"):
                adapter.execute(context, {"url": "https://example.com"})
        opened.assert_called_once_with("https://example.com")

        with patch(
            "sovereign_core.safe_web_reader.fetch_public_page_text",
            side_effect=TimeoutError("reader timed out"),
        ) as reader, patch("webbrowser.open_new_tab") as browser:
            with self.assertRaisesRegex(TimeoutError, "reader timed out"):
                adapter.execute(
                    context, {"url": "https://example.com", "mode": "read_only"}
                )
        reader.assert_called_once_with("https://example.com")
        browser.assert_not_called()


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
        self.assertEqual(result["status"], "opened")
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
                    context, {"path": "paint/source.bmp"})
        self.assertEqual(result["status"], "opened")
        self.assertEqual(result["application"], "Microsoft Paint")
        self.assertTrue(result["original_preserved"])
        self.assertEqual(source_file.read_bytes(), original)
        self.assertEqual((root / result["editable_copy_path"]).read_bytes(), original)
        self.assertTrue(result["editable_copy_path"].startswith("paint/source-paint-edit-"))
        self.assertFalse(launch.call_args.kwargs["shell"])
        with self.assertRaises(ValueError):
            PaintOpenWorkspaceImageAdapter(self.db_path).execute(
                context, {"path": "../outside.bmp"})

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