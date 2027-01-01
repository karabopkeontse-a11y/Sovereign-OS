"""Security and integrity regression tests for game package inspection."""
import hashlib
import json
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path

from sovereign_core.game_packages import GamePackageError, inspect_game_package


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def base_payloads():
    return {
        "index.html": b"<!doctype html><title>Test Game</title><main>Play</main>",
        "LICENSE-REVIEW-REQUIRED.txt": (
            b"No redistribution or commercial-use rights are asserted by this test fixture. "
            b"Review all source and third-party asset rights before distribution."
        ),
    }


def base_manifest(payloads):
    return {
        "manifest_version": 1,
        "game_id": "test.arcade",
        "version": "1.0.0",
        "name": "Inspector Test Game",
        "category": "arcade",
        "description": "A small test game used to verify the safe package inspector.",
        "publisher": {"name": "SovereignOS Test", "contact": ""},
        "entrypoint": "index.html",
        "engine": {"name": "custom-web", "version": "1.0", "rendering": "2d-canvas"},
        "platforms": ["windows", "web"],
        "minimum_hardware": {"ram_mb": 512, "cpu_class": "entry", "graphics": "software-2d"},
        "graphics_profiles": ["low"],
        "assets": [
            {"path": path, "sha256": digest(data),
             "licence": "Unlicensed-review-required",
             "origin": "Local test fixture; no distribution rights asserted"}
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


class GamePackageInspectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.archive = self.root / "game.zip"
        self.receipt = self.root / "package.receipt.json"

    def tearDown(self):
        self.temp.cleanup()

    def build_package(self, *, payloads=None, mutate_manifest=None,
                      extra_entries=None, mutate_receipt=None, duplicate_receipt=False):
        payloads = dict(payloads or base_payloads())
        manifest = base_manifest(payloads)
        if mutate_manifest:
            mutate_manifest(manifest)
        manifest_bytes = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
        with zipfile.ZipFile(self.archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("game.manifest.json", manifest_bytes)
            for path, data in payloads.items():
                bundle.writestr(path, data)
            for path, data in (extra_entries or {}).items():
                bundle.writestr(path, data)
        archive_bytes = self.archive.read_bytes()
        receipt = {
            "receipt_version": 1,
            "game_id": manifest["game_id"],
            "version": manifest["version"],
            "manifest_sha256": digest(manifest_bytes),
            "archive_sha256": digest(archive_bytes),
            "package_size_bytes": len(archive_bytes),
            "signature_status": "unsigned-review-required",
        }
        if mutate_receipt:
            mutate_receipt(receipt)
        receipt_text = json.dumps(receipt, sort_keys=True, separators=(",", ":"))
        if duplicate_receipt:
            receipt_text = receipt_text[:-1] + ',"receipt_version":1}'
        self.receipt.write_text(receipt_text, encoding="utf-8")
        return manifest

    def test_valid_package_verifies_every_asset_but_remains_review_required(self):
        manifest = self.build_package()
        result = inspect_game_package(self.archive, self.receipt)
        self.assertEqual(result["game_id"], manifest["game_id"])
        self.assertEqual(result["assets_verified"], 2)
        self.assertTrue(result["review_required"])
        self.assertFalse(result["installable"])
        self.assertEqual(result["signature_status"], "unsigned-review-required")

    def test_webgl1_compatibility_profile_is_accepted(self):
        self.build_package(mutate_manifest=lambda manifest: (
            manifest["engine"].update(
                name="emscripten-sdl2", version="7.0.5", rendering="webgl1-compat"
            ),
            manifest["minimum_hardware"].update(graphics="webgl1-basic"),
        ))
        result = inspect_game_package(self.archive, self.receipt)
        self.assertEqual(result["engine"], "emscripten-sdl2")
        self.assertFalse(result["installable"])

    def test_archive_hash_mismatch_is_rejected(self):
        self.build_package(mutate_receipt=lambda receipt: receipt.update(
            archive_sha256="0" * 64
        ))
        with self.assertRaisesRegex(GamePackageError, "Archive SHA-256"):
            inspect_game_package(self.archive, self.receipt)

    def test_manifest_hash_mismatch_is_rejected(self):
        self.build_package(mutate_receipt=lambda receipt: receipt.update(
            manifest_sha256="0" * 64
        ))
        with self.assertRaisesRegex(GamePackageError, "Manifest SHA-256"):
            inspect_game_package(self.archive, self.receipt)

    def test_asset_hash_mismatch_is_rejected(self):
        self.build_package(mutate_manifest=lambda manifest:
                           manifest["assets"][0].update(sha256="0" * 64))
        with self.assertRaisesRegex(GamePackageError, "Asset SHA-256 mismatch"):
            inspect_game_package(self.archive, self.receipt)

    def test_archive_path_traversal_is_rejected_before_asset_processing(self):
        self.build_package(extra_entries={"../outside.txt": b"unsafe"})
        with self.assertRaisesRegex(GamePackageError, "safe, relative package path"):
            inspect_game_package(self.archive, self.receipt)

    def test_symlink_entries_are_rejected(self):
        manifest = base_manifest(base_payloads())
        manifest_bytes = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
        with zipfile.ZipFile(self.archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("game.manifest.json", manifest_bytes)
            for path, data in base_payloads().items():
                bundle.writestr(path, data)
            link = zipfile.ZipInfo("shortcut")
            link.create_system = 3
            link.external_attr = (stat.S_IFLNK | 0o777) << 16
            bundle.writestr(link, b"index.html")
        archive_bytes = self.archive.read_bytes()
        receipt = {
            "receipt_version": 1, "game_id": manifest["game_id"],
            "version": manifest["version"], "manifest_sha256": digest(manifest_bytes),
            "archive_sha256": digest(archive_bytes), "package_size_bytes": len(archive_bytes),
            "signature_status": "unsigned-review-required",
        }
        self.receipt.write_text(json.dumps(receipt), encoding="utf-8")
        with self.assertRaisesRegex(GamePackageError, "symlinks"):
            inspect_game_package(self.archive, self.receipt)

    def test_case_insensitive_duplicate_paths_are_rejected(self):
        self.build_package(extra_entries={"INDEX.HTML": b"second copy"})
        with self.assertRaisesRegex(GamePackageError, "duplicate paths"):
            inspect_game_package(self.archive, self.receipt)

    def test_excessive_compression_ratio_is_rejected(self):
        payloads = base_payloads()
        payloads["repetitive-data.bin"] = b"Z" * 500_000
        self.build_package(payloads=payloads)
        with self.assertRaisesRegex(GamePackageError, "compression ratio"):
            inspect_game_package(self.archive, self.receipt)

    def test_offline_manifest_cannot_declare_network_hosts(self):
        self.build_package(mutate_manifest=lambda manifest:
                           manifest["network"].update(hosts=["example.com"]))
        with self.assertRaisesRegex(GamePackageError, "offline_only"):
            inspect_game_package(self.archive, self.receipt)

    def test_optional_online_manifest_requires_host_and_permission(self):
        def mutate(manifest):
            manifest["network"] = {"mode": "optional_online", "hosts": ["example.com"]}
        self.build_package(mutate_manifest=mutate)
        with self.assertRaisesRegex(GamePackageError, "network_optional"):
            inspect_game_package(self.archive, self.receipt)

    def test_signed_receipt_is_rejected_until_trust_verification_exists(self):
        self.build_package(mutate_receipt=lambda receipt: receipt.update(
            signature_status="signed", signer="Test signer", signature_file="package.sig"
        ))
        with self.assertRaisesRegex(GamePackageError, "signature verification is not configured"):
            inspect_game_package(self.archive, self.receipt)

    def test_duplicate_json_fields_are_rejected(self):
        self.build_package(duplicate_receipt=True)
        with self.assertRaisesRegex(GamePackageError, "duplicate field"):
            inspect_game_package(self.archive, self.receipt)

    def test_receipt_identity_must_match_manifest(self):
        self.build_package(mutate_receipt=lambda receipt: receipt.update(game_id="other.game"))
        with self.assertRaisesRegex(GamePackageError, "identity/version"):
            inspect_game_package(self.archive, self.receipt)


if __name__ == "__main__":
    unittest.main()
