"""Authenticated API coverage for read-only game package inspection."""
import hashlib
import json
import tempfile
import unittest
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


def build_package(root: Path):
    payloads = {
        "index.html": b"<!doctype html><title>API Test Game</title>",
        "LICENSE-REVIEW-REQUIRED.txt": (
            b"No distribution rights are asserted by this fixture. Review provenance first."
        ),
    }
    sha = lambda value: hashlib.sha256(value).hexdigest()
    manifest = {
        "manifest_version": 1,
        "game_id": "api.test-game",
        "version": "1.0.0",
        "name": "API Test Game",
        "category": "arcade",
        "description": "A fixture used to verify the authenticated inspection endpoint.",
        "publisher": {"name": "SovereignOS Test", "contact": ""},
        "entrypoint": "index.html",
        "engine": {"name": "custom-web", "version": "1.0", "rendering": "2d-canvas"},
        "platforms": ["windows", "web"],
        "minimum_hardware": {"ram_mb": 512, "cpu_class": "entry", "graphics": "software-2d"},
        "graphics_profiles": ["low"],
        "assets": [
            {"path": path, "sha256": sha(data),
             "licence": "Unlicensed-review-required",
             "origin": "Local API test fixture; review required"}
            for path, data in payloads.items()
        ],
        "save": {"schema_version": 1, "strategy": "serverless-local",
                 "migration_supported": True},
        "input": {"keyboard": True, "touch": False, "gamepad": False},
        "permissions": [],
        "network": {"mode": "offline_only", "hosts": []},
        "licence": {"name": "Unlicensed—review required",
                    "text_file": "LICENSE-REVIEW-REQUIRED.txt",
                    "commercial_use": False},
    }
    manifest_bytes = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    archive = root / "game.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("game.manifest.json", manifest_bytes)
        for path, data in payloads.items():
            bundle.writestr(path, data)
    archive_bytes = archive.read_bytes()
    receipt = {
        "receipt_version": 1,
        "game_id": manifest["game_id"],
        "version": manifest["version"],
        "manifest_sha256": sha(manifest_bytes),
        "archive_sha256": sha(archive_bytes),
        "package_size_bytes": len(archive_bytes),
        "signature_status": "unsigned-review-required",
    }
    receipt_path = root / "package.receipt.json"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    return archive, receipt_path


@unittest.skipIf(TestClient is None or create_app is None, "API test dependencies are unavailable")
class GamePackageInspectionApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.client = TestClient(create_app(
            self.root / "api.sqlite3", router=FakeRouter(), token="test-secret"
        ))
        self.client.__enter__()
        self.headers = {"Authorization": "Bearer test-secret"}
        self.archive, self.receipt = build_package(self.root)

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp.cleanup()

    def upload(self, headers=None, package=None, receipt=None):
        package = package or self.archive
        receipt = receipt or self.receipt
        return self.client.post(
            "/api/v1/games/inspect",
            headers=self.headers if headers is None else headers,
            files={
                "package": ("game.zip", package.read_bytes(), "application/zip"),
                "receipt": ("package.receipt.json", receipt.read_bytes(), "application/json"),
            },
        )

    def test_valid_package_is_inspected_but_not_installed(self):
        response = self.upload()
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertFalse(payload["installed"])
        self.assertFalse(payload["inspection"]["installable"])
        self.assertTrue(payload["inspection"]["review_required"])
        self.assertEqual(payload["inspection"]["assets_verified"], 2)

    def test_inspection_requires_bearer_authentication(self):
        response = self.upload(headers={})
        self.assertEqual(response.status_code, 401)

    def test_invalid_receipt_is_rejected_without_installing(self):
        invalid_receipt = self.root / "invalid.receipt.json"
        invalid_receipt.write_text("{not json", encoding="utf-8")
        response = self.upload(receipt=invalid_receipt)
        self.assertEqual(response.status_code, 422)
        self.assertFalse(response.json().get("installed", False))


if __name__ == "__main__":
    unittest.main()
