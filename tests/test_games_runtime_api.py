"""Games Centre install, integrity and isolated launch regression tests."""
import hashlib
import json
import tempfile
import time
import unittest
import urllib.request
import zipfile
from pathlib import Path

try:
    from fastapi.testclient import TestClient
    from sovereign_core.api import create_app
except ImportError:
    TestClient = None
    create_app = None


class FakeRouter:
    configuration_warnings = []
    candidates = []

    def health_snapshot(self):
        return []


def build_game_package(root: Path, version="1.0.0", network=None, permissions=None):
    payloads = {
        "index.html": b"<!doctype html><title>Local Game Fixture</title><h1>Game running locally</h1>",
        "LICENSE-REVIEW-REQUIRED.txt": b"Internal evaluation only. No distribution rights are asserted.",
    }
    digest = lambda value: hashlib.sha256(value).hexdigest()
    manifest = {
        "manifest_version": 1,
        "game_id": "api.test-game",
        "version": version,
        "name": "Local Game Fixture",
        "category": "arcade",
        "description": "A local static game used to verify Games Centre installation and launch.",
        "publisher": {"name": "SovereignOS Test", "contact": ""},
        "entrypoint": "index.html",
        "engine": {"name": "custom-web", "version": "1.0", "rendering": "2d-canvas"},
        "platforms": ["windows", "web"],
        "minimum_hardware": {"ram_mb": 512, "cpu_class": "entry", "graphics": "software-2d"},
        "graphics_profiles": ["low"],
        "assets": [
            {"path": path, "sha256": digest(data),
             "licence": "Unlicensed-review-required",
             "origin": "Local API test fixture; review required"}
            for path, data in payloads.items()
        ],
        "save": {"schema_version": 1, "strategy": "serverless-local", "migration_supported": True},
        "input": {"keyboard": True, "touch": False, "gamepad": False},
        "permissions": [] if permissions is None else permissions,
        "network": {"mode": "offline_only", "hosts": []} if network is None else network,
        "licence": {"name": "Unlicensed—review required",
                    "text_file": "LICENSE-REVIEW-REQUIRED.txt", "commercial_use": False},
    }
    manifest_bytes = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    archive = root / ("game-" + version + ".sogame.zip")
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("game.manifest.json", manifest_bytes)
        for path, data in payloads.items():
            bundle.writestr(path, data)
    archive_bytes = archive.read_bytes()
    receipt = {
        "receipt_version": 1,
        "game_id": manifest["game_id"],
        "version": manifest["version"],
        "manifest_sha256": digest(manifest_bytes),
        "archive_sha256": digest(archive_bytes),
        "package_size_bytes": len(archive_bytes),
        "signature_status": "unsigned-review-required",
    }
    receipt_path = root / ("game-" + version + ".receipt.json")
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    return archive, receipt_path


@unittest.skipIf(TestClient is None or create_app is None, "API test dependencies are unavailable")
class GamesCentreRuntimeApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.app = create_app(self.root / "api.sqlite3", router=FakeRouter(), token="test-secret")
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.headers = {"Authorization": "Bearer test-secret"}
        self.archive, self.receipt = build_game_package(self.root)

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp.cleanup()

    def install(self, archive=None, receipt=None, allow_unsigned=True, headers=None):
        archive = archive or self.archive
        receipt = receipt or self.receipt
        return self.client.post(
            "/api/v1/games/install",
            headers=self.headers if headers is None else headers,
            data={"allow_unsigned": "true" if allow_unsigned else "false"},
            files={
                "package": (archive.name, archive.read_bytes(), "application/zip"),
                "receipt": (receipt.name, receipt.read_bytes(), "application/json"),
            },
        )

    def test_install_requires_explicit_unsigned_approval(self):
        response = self.install(allow_unsigned=False)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.client.get("/api/v1/games", headers=self.headers).json()["games"], [])

    def test_install_and_launch_are_local_and_isolated(self):
        installed = self.install()
        self.assertEqual(installed.status_code, 201, installed.text)
        game = installed.json()["game"]
        self.assertTrue(game["user_approved_unsigned"])
        self.assertEqual(game["signature_status"], "unsigned-review-required")
        self.assertTrue(game["available"])

        launched = self.client.post(
            "/api/v1/games/api.test-game/launch", headers=self.headers
        )
        self.assertEqual(launched.status_code, 200, launched.text)
        url = launched.json()["url"]
        self.assertTrue(url.startswith("http://127.0.0.1:"))

        response = None
        for _ in range(30):
            try:
                response = urllib.request.urlopen(url, timeout=2)
                break
            except OSError:
                time.sleep(0.05)
        self.assertIsNotNone(response, "The isolated local game server did not start.")
        with response:
            self.assertEqual(response.status, 200)
            self.assertIn("Game running locally", response.read().decode("utf-8"))
            self.assertIn("Content-Security-Policy", response.headers)
            self.assertIn("Permissions-Policy", response.headers)
            self.assertIn("connect-src 'self'", response.headers["Content-Security-Policy"])

        stopped = self.client.post(
            "/api/v1/games/api.test-game/stop", headers=self.headers
        )
        self.assertEqual(stopped.status_code, 200, stopped.text)
        self.assertEqual(stopped.json()["status"], "stopped")

    def test_launch_rejects_modified_installed_assets(self):
        installed = self.install()
        self.assertEqual(installed.status_code, 201, installed.text)
        game = installed.json()["game"]
        installed_dir = self.app.state.games.root / Path(game["path"])
        (installed_dir / "index.html").write_text("<h1>tampered</h1>", encoding="utf-8")

        launched = self.client.post(
            "/api/v1/games/api.test-game/launch", headers=self.headers
        )
        self.assertEqual(launched.status_code, 409, launched.text)
        self.assertIn("integrity", launched.json()["detail"].lower())

    def test_runtime_rejects_network_enabled_packages(self):
        archive, receipt = build_game_package(
            self.root,
            version="1.1.0",
            network={"mode": "optional_online", "hosts": ["example.com"]},
            permissions=["network_optional"],
        )
        response = self.install(archive=archive, receipt=receipt)
        self.assertEqual(response.status_code, 403, response.text)

    def test_runtime_rejects_packages_requesting_system_permissions(self):
        archive, receipt = build_game_package(
            self.root,
            version="1.2.0",
            permissions=["microphone"],
        )
        response = self.install(archive=archive, receipt=receipt)
        self.assertEqual(response.status_code, 403, response.text)

    def test_new_version_preserves_previous_install(self):
        first = self.install()
        self.assertEqual(first.status_code, 201, first.text)
        first_dir = self.app.state.games.root / Path(first.json()["game"]["path"])
        archive, receipt = build_game_package(self.root, version="1.1.0")
        second = self.install(archive=archive, receipt=receipt)
        self.assertEqual(second.status_code, 201, second.text)
        self.assertEqual(second.json()["game"]["version"], "1.1.0")
        self.assertTrue(first_dir.is_dir())

    def test_install_requires_bearer_authentication(self):
        response = self.install(headers={})
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
