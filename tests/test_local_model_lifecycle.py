"""Tests for safe local model artifact validation."""
import hashlib
import tempfile
import unittest
from pathlib import Path

from sovereign_core.local_model_lifecycle import (
    LocalModelManifest,
    model_install_preflight,
    validate_manifest,
    verify_model_artifact,
)


def manifest_for(data: bytes) -> LocalModelManifest:
    return LocalModelManifest(
        model_id="ggml-org/qwen-smoke-test",
        filename="tiny-model.gguf",
        source_url="https://huggingface.co/ggml-org/qwen-smoke-test/resolve/abc123/tiny-model.gguf",
        revision="abc123",
        license_id="Apache-2.0",
        sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        required_cpu_features=("sse4_2",),
    )


class LocalModelLifecycleTests(unittest.TestCase):
    def test_manifest_requires_pinned_revision_and_checksum(self):
        manifest = manifest_for(b"model")
        validate_manifest(manifest)
        with self.assertRaisesRegex(ValueError, "revision must be pinned"):
            validate_manifest(LocalModelManifest(**{**manifest.__dict__, "revision": "main"}))
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            validate_manifest(LocalModelManifest(**{**manifest.__dict__, "sha256": "unknown"}))

    def test_manifest_rejects_path_traversal_filename(self):
        manifest = LocalModelManifest(**{
            **manifest_for(b"x").__dict__, "filename": "../tiny-model.gguf"
        })
        with self.assertRaisesRegex(ValueError, "plain filename"):
            validate_manifest(manifest)

    def test_preflight_checks_cpu_and_disk_without_side_effects(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            result = model_install_preflight(
                manifest_for(b"1234"), root, cpu_features={"sse4_2": False},
                disk_reserve_bytes=0,
            )
            self.assertFalse(result["ready"])
            self.assertEqual(result["missing_cpu_features"], ["sse4_2"])
            self.assertEqual(result["side_effects"], {
                "files_created": 0, "downloads_started": 0, "processes_started": 0,
            })
            self.assertEqual(list(root.iterdir()), [])

    def test_preflight_accepts_satisfied_declared_requirements(self):
        with tempfile.TemporaryDirectory() as directory:
            result = model_install_preflight(
                manifest_for(b"1234"), directory,
                cpu_features={"sse4_2": True}, disk_reserve_bytes=0,
            )
            self.assertTrue(result["ready"])
            self.assertEqual(result["reasons"], [])

    def test_artifact_verification_checks_size_and_sha256(self):
        data = b"known test model bytes"
        manifest = manifest_for(data)
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / manifest.filename
            artifact.write_bytes(data)
            result = verify_model_artifact(artifact, manifest)
            self.assertTrue(result["verified"])
            self.assertEqual(result["sha256"], manifest.sha256)

    def test_artifact_verification_rejects_wrong_checksum(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "tiny-model.gguf"
            artifact.write_bytes(b"tampered")
            result = verify_model_artifact(artifact, manifest_for(b"original"))
            self.assertFalse(result["verified"])
            self.assertIn("SHA-256", result["reason"])

    def test_artifact_verification_rejects_wrong_size(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "tiny-model.gguf"
            artifact.write_bytes(b"short")
            result = verify_model_artifact(artifact, manifest_for(b"different-size"))
            self.assertFalse(result["verified"])
            self.assertIn("size", result["reason"])

    def test_artifact_verification_rejects_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "payload.bin"
            target.write_bytes(b"model")
            link = root / "tiny-model.gguf"
            try:
                link.symlink_to(target)
            except (OSError, NotImplementedError):
                self.skipTest("Symlinks are unavailable in this test environment.")
            result = verify_model_artifact(link, manifest_for(b"model"))
            self.assertFalse(result["verified"])
            self.assertIn("symbolic link", result["reason"])


if __name__ == "__main__":
    unittest.main()
