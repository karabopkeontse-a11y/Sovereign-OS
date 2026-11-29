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

    def test_desktop_starts_local_api_with_shared_router(self):
        source = DESKTOP.read_text(encoding="utf-8")
        self.assertIn("def start_embedded_api()", source)
                self.assertIn("api_app = create_app(", source)
        self.assertIn("db_path=WORKSPACE_DB", source)
        self.assertIn("router=MODEL_ROUTER", source)
        self.assertIn("token=token", source)
        self.assertIn("enable_mission_worker=True", source)
        self.assertIn("start_embedded_api()", source)

    def test_desktop_has_os_command_surface(self):
        source = DESKTOP.read_text(encoding="utf-8")
        self.assertIn("sovereign-desktop-dock", source)
        self.assertIn("sovereign-command-palette", source)
        self.assertIn("desktop-command", source)
        self.assertIn("window.sovereignDesktopClock", source)


if __name__ == "__main__":
    unittest.main()
