import struct
import tempfile
import unittest
from pathlib import Path

from sovereign_core.api import create_paint_test_image


class PaintCanvasTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "workspace-a"
        self.root.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def test_creates_valid_editable_bmp_inside_workspace(self):
        result = create_paint_test_image(self.root, launch=False)
        target = self.root / "paint" / result["file_name"]
        self.assertTrue(target.is_file())
        self.assertFalse(result["opened"])
        data = target.read_bytes()
        self.assertEqual(data[:2], b"BM")
        self.assertEqual(struct.unpack_from("<I", data, 2)[0], len(data))
        width, height, planes, bits_per_pixel = struct.unpack_from("<iiHH", data, 18)
        self.assertEqual((width, height, planes, bits_per_pixel), (800, 500, 1, 24))
        self.assertEqual(struct.unpack_from("<I", data, 10)[0], 54)

    def test_paint_folder_symlink_cannot_escape_workspace(self):
        outside = Path(self.temp.name) / "outside"
        outside.mkdir()
        link = self.root / "paint"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Directory symlinks are unavailable in this environment")
        with self.assertRaisesRegex(RuntimeError, "outside the active workspace"):
            create_paint_test_image(self.root, launch=False)
        self.assertEqual(list(outside.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
