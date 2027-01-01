"""Regression checks for the SovereignOS game package contract.

These tests use only the Python standard library. Full JSON Schema conformance
validation belongs in the package importer once that runtime is implemented.
"""
import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "schemas" / "game-package.schema.json"
RECEIPT_SCHEMA_PATH = ROOT / "schemas" / "game-package-receipt.schema.json"


class GamePackageSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        cls.receipt = json.loads(RECEIPT_SCHEMA_PATH.read_text(encoding="utf-8"))

    def test_manifest_is_versioned_and_rejects_unknown_top_level_fields(self):
        schema = self.schema
        self.assertEqual(schema.get("$schema"), "https://json-schema.org/draft/2020-12/schema")
        self.assertEqual(schema["properties"]["manifest_version"], {"const": 1})
        self.assertFalse(schema["additionalProperties"])
        self.assertTrue({
            "game_id", "version", "entrypoint", "engine", "minimum_hardware",
            "graphics_profiles", "assets", "save", "permissions", "network",
            "licence",
        }.issubset(schema["required"]))

    def test_webassembly_sdl2_is_a_supported_web_runtime_target(self):
        engines = self.schema["properties"]["engine"]["properties"]["name"]["enum"]
        self.assertIn("emscripten-sdl2", engines)
        self.assertIn("webgl2", self.schema["properties"]["engine"]["properties"]["rendering"]["enum"])

    def test_game_permissions_do_not_include_os_or_workspace_authority(self):
        permissions = set(self.schema["properties"]["permissions"]["items"]["enum"])
        self.assertIn("network_optional", permissions)
        self.assertNotIn("workspace_files", permissions)
        self.assertNotIn("shell", permissions)
        self.assertNotIn("process_execution", permissions)
        self.assertNotIn("credentials", permissions)

    def test_offline_and_online_network_modes_have_distinct_constraints(self):
        conditions = self.schema["allOf"]
        self.assertGreaterEqual(len(conditions), 2)
        serialized = json.dumps(conditions, sort_keys=True)
        self.assertIn('"offline_only"', serialized)
        self.assertIn('"optional_online"', serialized)
        self.assertIn('"network_optional"', serialized)
        self.assertIn('"hosts"', serialized)

    def test_manifest_does_not_contain_a_self_referential_archive_hash(self):
        self.assertNotIn("package", self.schema["properties"])
        self.assertNotIn("package", self.schema["required"])
        self.assertEqual(
            self.receipt["properties"]["archive_sha256"]["pattern"],
            "^[a-f0-9]{64}$",
        )
        self.assertEqual(
            self.receipt["properties"]["manifest_sha256"]["pattern"],
            "^[a-f0-9]{64}$",
        )

    def test_signed_package_receipts_require_signer_and_detached_signature(self):
        conditions = self.receipt["allOf"]
        serialized = json.dumps(conditions, sort_keys=True)
        self.assertIn('"signature_status"', serialized)
        self.assertIn('"signed"', serialized)
        self.assertIn('"signer"', serialized)
        self.assertIn('"signature_file"', serialized)

    def test_save_data_is_versioned_and_migration_policy_is_explicit(self):
        save = self.schema["properties"]["save"]
        self.assertIn("schema_version", save["required"])
        self.assertIn("migration_supported", save["required"])
        self.assertIn("strategy", save["properties"])


if __name__ == "__main__":
    unittest.main()
