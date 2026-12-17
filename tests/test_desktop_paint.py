import tempfile
import unittest
from pathlib import Path

from sovereign_core.paint_canvas import render_workspace_illustration


class WorkspaceIllustrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "workspace-a"
        self.root.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def test_workspace_illustration_creates_verified_bmp_inside_workspace(self):
        result = render_workspace_illustration(self.root, {
            "filename": "mission-artifact.bmp",
            "width": 320,
            "height": 240,
            "background": "#10243A",
            "shapes": [{
                "type": "circle", "cx": 200, "cy": 100,
                "radius": 35, "fill": "#F2C078",
            }],
        })
        target = (self.root / result["path"]).resolve()
        self.assertTrue(target.is_file())
        self.assertTrue(target.resolve().is_relative_to(self.root.resolve()))
        data = target.read_bytes()
        self.assertEqual(data[:2], b"BM")
        self.assertEqual(result["created"], True)
        self.assertEqual(len(result["sha256"]), 64)


if __name__ == "__main__":
    unittest.main()
