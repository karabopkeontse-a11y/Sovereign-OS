import struct
import tempfile
import unittest
from pathlib import Path

from sovereign_core.paint_canvas import create_pencil_sketch, render_workspace_illustration, validate_drawing_spec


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
                {"type": "polygon", "points": [[0, 239], [120, 90], [250, 239]], "fill": "#28617A"},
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

    def test_offline_text_labels_render_and_validate_bounds(self):
        spec = dict(self.spec)
        spec["filename"] = "labelled.bmp"
        spec["shapes"] = [{"type": "text", "x": 12, "y": 14,
                           "text": "SOVEREIGN OS 2030", "color": "#FFFFFF"}]
        result = render_workspace_illustration(self.root, spec)
        data = (self.root / result["path"]).read_bytes()
        self.assertEqual(data[:2], b"BM")
        self.assertIn(bytes((255, 255, 255)), data[54:])
        invalid = dict(spec)
        invalid["shapes"] = [{"type": "text", "x": 0, "y": 0,
                              "text": "BAD <TEXT>", "color": "#FFFFFF"}]
        with self.assertRaisesRegex(ValueError, "supported ASCII"):
            validate_drawing_spec(invalid)
        invalid["shapes"] = [{"type": "text", "x": 300, "y": 220,
                              "text": "OVERFLOW", "color": "#FFFFFF", "scale": 8}]
        with self.assertRaisesRegex(ValueError, "outside the canvas"):
            validate_drawing_spec(invalid)

    def test_renderer_never_overwrites_an_existing_illustration(self):
        render_workspace_illustration(self.root, self.spec)
        with self.assertRaises(FileExistsError):
            render_workspace_illustration(self.root, self.spec)

    def test_pencil_sketch_creates_non_destructive_verified_bmp(self):
        source_spec = dict(self.spec)
        source_spec["filename"] = "source-photo.bmp"
        created = render_workspace_illustration(self.root, source_spec)
        source = self.root / created["path"]
        original = source.read_bytes()
        result = create_pencil_sketch(self.root, {
            "path": "paint/source-photo.bmp",
            "filename": "source-photo-pencil.bmp",
        })
        output = self.root / result["path"]
        self.assertTrue(output.is_file())
        self.assertEqual(output.read_bytes()[:2], b"BM")
        self.assertEqual(result["style"], "monochrome pencil edge sketch")
        self.assertTrue(result["original_preserved"])
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(result["sha256"], __import__("hashlib").sha256(output.read_bytes()).hexdigest())

    def test_pencil_sketch_rejects_path_escape_and_overwrite(self):
        with self.assertRaises(ValueError):
            create_pencil_sketch(self.root, {
                "path": "../outside.bmp", "filename": "unsafe.bmp",
            })
        source_spec = dict(self.spec)
        source_spec["filename"] = "source.bmp"
        render_workspace_illustration(self.root, source_spec)
        args = {"path": "paint/source.bmp", "filename": "pencil.bmp"}
        create_pencil_sketch(self.root, args)
        with self.assertRaises(FileExistsError):
            create_pencil_sketch(self.root, args)

    def test_renderer_refuses_existing_dangling_symlink_without_following_it(self):
        link = self.root / "paint" / self.spec["filename"]
        link.parent.mkdir()
        outside = Path(self.temp.name) / "outside.bmp"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("File symlinks are unavailable in this environment")
        with self.assertRaises(FileExistsError):
            render_workspace_illustration(self.root, self.spec)
        self.assertFalse(outside.exists())
        self.assertTrue(link.is_symlink())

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
