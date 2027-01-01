"""Regression checks for the native-feeling desktop shell and shared brand asset."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "sovereign_os_ultimate.py"
MASTER_MARK = ROOT / "clients" / "web" / "public" / "sovereign-os-mark.svg"


class DesktopShellTests(unittest.TestCase):
    def test_master_so_mark_is_shared_with_desktop(self):
        self.assertTrue(MASTER_MARK.is_file(), "The single approved SO SVG must exist.")
        svg = MASTER_MARK.read_text(encoding="utf-8")
        self.assertIn("<svg", svg.lower())
        source = DESKTOP.read_text(encoding="utf-8")
        self.assertIn('BASE_DIR / "clients" / "web" / "public"', source)
        self.assertIn('"/sovereign-assets"', source)
        self.assertIn('src="/sovereign-assets/sovereign-os-mark.svg"', source)

    def test_native_window_geometry_is_bounded_by_current_display(self):
        source = DESKTOP.read_text(encoding="utf-8")
        self.assertIn("GetSystemMetrics(0)", source)
        self.assertIn("GetSystemMetrics(1)", source)
        self.assertIn("window_x = max(0, (screen_width - window_width) // 2)", source)
        self.assertIn("window_y = max(0, (screen_height - window_height) // 2)", source)
        self.assertIn("min_size=(min(960, window_width), min(600, window_height))", source)

    def test_desktop_starts_local_api_with_shared_router(self):
        source = DESKTOP.read_text(encoding="utf-8")
        self.assertIn("def start_embedded_api(", source)
        self.assertIn("db_path=WORKSPACE_DB, router=MODEL_ROUTER, token=token,", source)
        self.assertIn("enable_mission_worker=True", source)
        self.assertIn("enable_desktop_bridge=native_mode", source)

    def test_desktop_builds_and_serves_production_web_bundle(self):
        source = DESKTOP.read_text(encoding="utf-8")
        launcher = source.split("def start_web_client():", 1)[1].split(
            "def start_embedded_api(", 1
        )[0]
        self.assertIn('"run", "build"', launcher)
        self.assertIn('str(vite_entry), "preview"', launcher)
        self.assertIn('"--strictPort"', launcher)
        self.assertIn("process.terminate()", launcher)
        self.assertIn("process.wait(timeout=8)", launcher)
        self.assertIn("web-build.log", launcher)
        self.assertIn("vite-preview.log", launcher)
        self.assertNotIn('"run", "dev"', launcher)
        self.assertIn('"/@vite/client" not in page', launcher)

    def test_external_film_folder_approval_uses_native_picker_bridge(self):
        source = DESKTOP.read_text(encoding="utf-8")
        self.assertIn("class SovereignDesktopBridge", source)
        self.assertIn("def select_film_folder(", source)
        self.assertIn("create_file_dialog(webview.FOLDER_DIALOG", source)
        self.assertIn("create_confirmation_dialog(", source)
        self.assertIn('"X-Sovereign-Desktop-Bridge": self._bridge_token', source)
        self.assertIn("js_api=desktop_bridge", source)
        routes = (ROOT / "sovereign_core" / "film_library_routes.py").read_text(encoding="utf-8")
        self.assertIn("desktop_bridge_token", routes)
        self.assertIn("FilmLibrary._valid_root(payload.selected_path)", routes)

    def test_desktop_has_os_command_surface(self):
        source = DESKTOP.read_text(encoding="utf-8")
        self.assertIn("sovereign-desktop-dock", source)
        self.assertIn("sovereign-command-palette", source)
        self.assertIn("desktop-command", source)
        self.assertIn("window.sovereignDesktopClock", source)


if __name__ == "__main__":
    unittest.main()
