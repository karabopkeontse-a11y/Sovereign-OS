import struct
import tempfile
import unittest
from pathlib import Path

from sovereign_core.paint_canvas import render_workspace_illustration, validate_drawing_spec


class PaintCanvasRendererTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "workspace"
        self.root.mkdir()
        self.spec = {
            "filename": "mountain-sunrise.bmp",
            "width": 320,
            "height": 240,
            "background": "#10243A",
            "shapes": [
                {"type": "circle", "cx": 250, "cy": 65, "radius": 28, "fill": "#F2C078"},
                {"type": "polygon", "points": [[0, 240], [120, 90], [250, 240]], "fill": "#28617A"},
                {"type": "line", "x1": 0, "y1": 200, "x2": 319, "y2": 200,
                 "color": "#7AD4CE", "thickness": 3},
                {"type": "rect", "x": 20, "y": 20, "width": 40, "height": 30,
                 "stroke": "#FFFFFF", "stroke_width": 2},
            ],
        }

    def tearDown(self):
        self.temp.cleanup()

    def test_creates_verified_paint_editable_bmp(self):
        result = render_workspace_illustration(self.root, self.spec)
        target = self.root / result["path"]
        self.assertTrue(target.is_file())
        self.assertEqual(target.suffix, ".bmp")
        data = target.read_bytes()
        self.assertEqual(data[:2], b"BM")
        self.assertEqual(struct.unpack_from("<I", data, 2)[0], len(data))
        width, height, planes, bits = struct.unpack_from("<iiHH", data, 18)
        self.assertEqual((width, height, planes, bits), (320, 240, 1, 24))
        self.assertEqual(result["format"], "BMP")
        self.assertTrue(result["created"])

    def test_renderer_rejects_out_of_bounds_and_unsafe_shapes(self):
        invalid = dict(self.spec)
        invalid["shapes"] = [{"type": "line", "x1": 0, "y1": 0,
                              "x2": 9999, "y2": 10, "color": "#FFFFFF"}]
        with self.assertRaises(ValueError):
            validate_drawing_spec(invalid)
        invalid = dict(self.spec)
        invalid["shapes"] = [{"type": "shell", "command": "mspaint"}]
        with self.assertRaises(ValueError):
            validate_drawing_spec(invalid)

    def test_renderer_never_overwrites_an_existing_illustration(self):
        render_workspace_illustration(self.root, self.spec)
        with self.assertRaises(FileExistsError):
            render_workspace_illustration(self.root, self.spec)

    def test_paint_folder_symlink_cannot_escape_workspace(self):
        outside = Path(self.temp.name) / "outside"
        outside.mkdir()
        link = self.root / "paint"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Directory symlinks are unavailable in this environment")
        with self.assertRaisesRegex(ValueError, "symbolic link"):
            render_workspace_illustration(self.root, self.spec)
        self.assertEqual(list(outside.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
