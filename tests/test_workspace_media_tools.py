import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sovereign_core.workspace_media_tools import execute_workspace_media_tool
from sovereign_core.agent_tools import verify_workspace_tool
from sovereign_core.plugin_lifecycle import PluginLifecycleStore
from sovereign_core.store import TaskStore
from sovereign_core.plugin_runtime import PluginRuntime
from sovereign_core.builtin_plugins import register_builtin_workspace_media_plugins


class WorkspaceMediaToolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "workspace"
        (self.root / "media").mkdir(parents=True)
        (self.root / "media" / "clip.mp4").write_bytes(b"video source bytes")
        self.check = lambda: None

    def tearDown(self):
        self.temp.cleanup()

    def test_vlc_and_ffmpeg_plugins_register_trusted_adapters(self):
        db_path = self.root / "plugins.sqlite3"
        TaskStore(db_path)
        lifecycle = PluginLifecycleStore(db_path)
        runtime = PluginRuntime(lifecycle)
        self.assertTrue(register_builtin_workspace_media_plugins(lifecycle, runtime, db_path))
        self.assertTrue(runtime.has_adapter("sovereign.vlc", "media.vlc.open_workspace_video"))
        self.assertTrue(runtime.has_adapter("sovereign.ffmpeg", "media.ffmpeg.convert_video"))
        vlc = lifecycle.get_registry_plugin("sovereign.vlc")
        ffmpeg = lifecycle.get_registry_plugin("sovereign.ffmpeg")
        self.assertEqual(vlc["capabilities"][0]["risk_level"], "medium")
        self.assertEqual(ffmpeg["capabilities"][0]["risk_level"], "high")

    def test_vlc_open_requires_verified_window(self):
        with patch("sovereign_core.workspace_media_tools.shutil.which", return_value="vlc"):
            with patch("sovereign_core.workspace_media_tools.subprocess.Popen") as launch:
                launch.return_value.pid = 123
                with patch("sovereign_core.builtin_plugins._wait_for_editor_document_window", return_value="clip - VLC"):
                    result = execute_workspace_media_tool(
                        "media.vlc.open_workspace_video", {"path": "media/clip.mp4"},
                        self.root, self.check,
                    )
        self.assertEqual(result["status"], "opened")
        self.assertTrue(result["window_verified"])
        self.assertIn("--no-metadata-network-access", launch.call_args.args[0])
        self.assertTrue(
            Path(launch.call_args.args[0][-1]).samefile(self.root / "media" / "clip.mp4")
        )
        passed, _criterion, _evidence = verify_workspace_tool(
            "media.vlc.open_workspace_video", {"path": "media/clip.mp4"}, result, self.root,
        )
        self.assertTrue(passed)

    def test_vlc_pending_window_is_not_reported_as_success(self):
        with patch("sovereign_core.workspace_media_tools.shutil.which", return_value="vlc"):
            with patch("sovereign_core.workspace_media_tools.subprocess.Popen") as launch:
                launch.return_value.pid = 123
                with patch("sovereign_core.builtin_plugins._wait_for_editor_document_window", return_value=None):
                    result = execute_workspace_media_tool(
                        "media.vlc.open_workspace_video", {"path": "media/clip.mp4"},
                        self.root, self.check,
                    )
        self.assertEqual(result["status"], "launch_pending")
        self.assertFalse(result["window_verified"])
        passed, _criterion, _evidence = verify_workspace_tool(
            "media.vlc.open_workspace_video", {"path": "media/clip.mp4"}, result, self.root,
        )
        self.assertFalse(passed)

    def test_ffmpeg_uses_fixed_local_only_preset_and_verifies_output(self):
        def fake_run(argv, cwd, check_cancelled, timeout):
            output = Path(argv[-1])
            output.write_bytes(b"0000ftypisomp4" + b"0" * 40)
            self.argv = argv
            return {"exit_code": 0, "output_tail": "", "duration_seconds": 1.2}
        with patch("sovereign_core.workspace_media_tools.shutil.which", return_value="ffmpeg"):
            with patch("sovereign_core.workspace_media_tools._run_bounded", side_effect=fake_run) as run:
                result = execute_workspace_media_tool(
                    "media.ffmpeg.convert_video", {"path": "media/clip.mp4"},
                    self.root, self.check,
                )
        argv = run.call_args.args[0]
        self.assertIn("-protocol_whitelist", argv)
        self.assertIn("file", argv)
        self.assertIn("-n", argv)
        self.assertEqual(result["status"], "converted")
        self.assertTrue(result["output_verified"])
        self.assertTrue((self.root / result["output_path"]).is_file())
        passed, _criterion, _evidence = verify_workspace_tool(
            "media.ffmpeg.convert_video", {"path": "media/clip.mp4"}, result, self.root,
        )
        self.assertTrue(passed)

    def test_ffmpeg_never_overwrites_existing_output(self):
        (self.root / "media" / "clip-720p.mp4").write_bytes(b"existing")
        with patch("sovereign_core.workspace_media_tools.shutil.which", return_value="ffmpeg"):
            with self.assertRaises(FileExistsError):
                execute_workspace_media_tool(
                    "media.ffmpeg.convert_video", {"path": "media/clip.mp4"},
                    self.root, self.check,
                )

    def test_media_tools_reject_paths_outside_workspace_media(self):
        for path in ("../outside.mp4", "projects/demo/clip.mp4", "media/../outside.mp4", "media/clip.exe"):
            with self.assertRaises(ValueError):
                execute_workspace_media_tool(
                    "media.vlc.open_workspace_video", {"path": path},
                    self.root, self.check,
                )


if __name__ == "__main__":
    unittest.main()
