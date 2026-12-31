from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "clients" / "web" / "index.html"
SCRIPT = ROOT / "clients" / "web" / "src" / "desktop-mode.js"
STYLE = ROOT / "clients" / "web" / "src" / "style.css"


class DesktopModeTests(unittest.TestCase):
    def test_desktop_script_is_loaded(self):
        self.assertIn('src="./src/desktop-mode.js"', INDEX.read_text(encoding="utf-8"))

    def test_shell_has_app_shortcuts_and_workspace_return(self):
        source = SCRIPT.read_text(encoding="utf-8")
        for marker in ("Command Centre", "Mission Control", "Film Library", "Return to workspace", "launch(view)"):
            self.assertIn(marker, source)

    def test_preferences_persist_and_reset(self):
        source = SCRIPT.read_text(encoding="utf-8")
        for marker in ("sovereign.desktop.preferences.v1", "localStorage.setItem", "Reset appearance", "so-scale", "so-wallpaper"):
            self.assertIn(marker, source)

    def test_small_screen_and_reduced_motion_support(self):
        source = STYLE.read_text(encoding="utf-8")
        self.assertIn("@media(max-width:640px)", source)
        self.assertIn("prefers-reduced-motion:reduce", source)


    def test_desktop_exposes_all_existing_workspace_views(self):
        source = SCRIPT.read_text(encoding="utf-8")
        for view in ("approvals", "image-studio", "call", "models", "iot", "settings"):
            self.assertIn(f'["{view}",', source)


if __name__ == "__main__":
    unittest.main()
