import tempfile
import sqlite3
import unittest
import stat
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path

from sovereign_core.film_library import FilmLibrary, FilmLibraryError


class FilmLibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_indexes_in_place_and_skips_unchanged_assets(self):
        project = self.base / "Mmutla"
        project.mkdir()
        (project / "scene01.py").write_text("print('scene')", encoding="utf-8")
        (project / "voice.wav").write_bytes(b"audio")
        lib = FilmLibrary(self.base / "workspace" / "film-library.sqlite3")
        root = lib.add_root(project, "Mmutla Matshwara Tsela!")
        self.assertEqual(lib.scan(root["id"])["indexed_or_updated"], 2)
        self.assertEqual(lib.scan(root["id"])["indexed_or_updated"], 0)
        self.assertEqual(lib.summary(root["id"])["assets"], 2)
        self.assertTrue((project / "scene01.py").exists())

    def test_search_and_duplicate_detection(self):
        project = self.base / "Film"
        project.mkdir()
        (project / "audio-a.wav").write_bytes(b"same")
        (project / "audio-b.wav").write_bytes(b"same")
        lib = FilmLibrary(self.base / "index.db")
        root = lib.add_root(project)
        lib.scan(root["id"])
        self.assertEqual(len(lib.list_assets(root["id"], "audio")), 2)
        self.assertEqual(lib.duplicate_groups(root["id"])[0]["copies"], 2)

    def test_skips_cache_directories(self):
        project = self.base / "Film"
        project.mkdir()
        cache = project / "__pycache__"
        cache.mkdir()
        (cache / "junk.py").write_text("ignored", encoding="utf-8")
        lib = FilmLibrary(self.base / "index.db")
        root = lib.add_root(project)
        lib.scan(root["id"])
        self.assertEqual(lib.list_assets(root["id"]), [])

    def test_detects_windows_reparse_points(self):
        metadata = SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400)
        with patch.object(Path, "lstat", return_value=metadata):
            self.assertTrue(FilmLibrary._is_reparse_point(Path("junction")))

    def test_regular_directory_is_not_a_reparse_point(self):
        metadata = SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0)
        with patch.object(Path, "lstat", return_value=metadata):
            self.assertFalse(FilmLibrary._is_reparse_point(Path("ordinary")))


    def test_revoke_root_removes_catalogue_only_and_prevents_future_scan(self):
        project = self.base / "Film"
        project.mkdir()
        source = project / "scene.py"
        source.write_text("original", encoding="utf-8")
        lib = FilmLibrary(self.base / "index.db")
        root = lib.add_root(project)
        lib.scan(root["id"])
        self.assertTrue(lib.remove_root(root["id"]))
        self.assertEqual(lib.roots(), [])
        self.assertEqual(source.read_text(encoding="utf-8"), "original")
        with self.assertRaises(FilmLibraryError):
            lib.scan(root["id"])

    def test_rejects_reparse_point_in_ancestor_of_root(self):
        blocked = self.base / "junction-parent"
        project = blocked / "Film"
        project.mkdir(parents=True)
        original = FilmLibrary._is_reparse_point
        with patch.object(
            FilmLibrary,
            "_is_reparse_point",
            side_effect=lambda path: Path(path).name == "junction-parent" or original(path),
        ):
            with self.assertRaises(FilmLibraryError):
                FilmLibrary._valid_root(project)

    def test_rejects_missing_root(self):
        lib = FilmLibrary(self.base / "index.db")
        with self.assertRaises((FilmLibraryError, FileNotFoundError)):
            lib.add_root(self.base / "missing")

    def test_partial_scan_error_does_not_mark_unvisited_assets_missing(self):
        project = self.base / "Film"
        project.mkdir()
        asset = project / "scene.py"
        asset.write_text("scene", encoding="utf-8")
        lib = FilmLibrary(self.base / "index.db")
        root = lib.add_root(project)
        lib.scan(root["id"], hash_files=False)

        def incomplete_walk(_root, followlinks=False, onerror=None):
            if onerror:
                onerror(PermissionError("simulated inaccessible folder"))
            yield str(project), [], []

        with patch("sovereign_core.film_library.os.walk", side_effect=incomplete_walk):
            result = lib.scan(root["id"], hash_files=False)
        self.assertEqual(result["errors"], 1)
        self.assertEqual(result["missing"], 0)
        self.assertEqual(lib.summary(root["id"])["missing"], 0)

    def test_scan_uses_one_catalogue_connection_for_all_assets(self):
        project = self.base / "Film"
        project.mkdir()
        for index in range(30):
            (project / f"scene-{index:02d}.py").write_text("scene", encoding="utf-8")
        lib = FilmLibrary(self.base / "index.db")
        root = lib.add_root(project)
        original_connect = sqlite3.connect
        calls = []

        def counted_connect(*args, **kwargs):
            calls.append(args[0])
            return original_connect(*args, **kwargs)

        with patch("sovereign_core.film_library.sqlite3.connect", side_effect=counted_connect):
            result = lib.scan(root["id"], hash_files=False)
        self.assertEqual(result["indexed_or_updated"], 30)
        # One connection reads the root record and one handles the complete scan,
        # rather than opening and committing a new connection for every file.
        self.assertEqual(len(calls), 2)

    def test_scan_reads_existing_catalogue_once_not_once_per_asset(self):
        project = self.base / "Film"
        project.mkdir()
        for index in range(40):
            (project / f"scene-{index:02d}.py").write_text("scene", encoding="utf-8")
        lib = FilmLibrary(self.base / "index.db")
        root = lib.add_root(project)
        original_connect = sqlite3.connect
        statements = []

        def traced_connect(*args, **kwargs):
            connection = original_connect(*args, **kwargs)
            connection.set_trace_callback(statements.append)
            return connection

        with patch("sovereign_core.film_library.sqlite3.connect", side_effect=traced_connect):
            result = lib.scan(root["id"], hash_files=False)

        catalogue_lookups = [
            statement for statement in statements
            if statement.startswith("SELECT id,size_bytes,mtime_ns,state,sha256,relative_path FROM film_assets")
        ]
        self.assertEqual(result["indexed_or_updated"], 40)
        self.assertEqual(len(catalogue_lookups), 1)

    def test_later_checksum_scan_hashes_unchanged_metadata(self):
        project = self.base / "Film"
        project.mkdir()
        (project / "scene.py").write_text("scene", encoding="utf-8")
        lib = FilmLibrary(self.base / "index.db")
        root = lib.add_root(project)
        lib.scan(root["id"], hash_files=False)
        lib.scan(root["id"], hash_files=True)
        assets = lib.list_assets(root["id"])
        self.assertTrue(assets[0]["sha256"])


if __name__ == "__main__":
    unittest.main()
