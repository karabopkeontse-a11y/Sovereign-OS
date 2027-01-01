"""Offline tests for the consent-gated local model downloader."""
import hashlib
from dataclasses import replace
import tempfile
import unittest
from pathlib import Path
from threading import Event

from sovereign_core.local_model_lifecycle import LocalModelManifest
from sovereign_core.local_model_download import download_model_artifact


class FakeResponse:
    def __init__(self, data, *, url=None, status=200, content_length=None):
        self.data = data
        self.offset = 0
        self.status = status
        self.url = url or "https://models.example/model.gguf"
        self.headers = {} if content_length is None else {"Content-Length": str(content_length)}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def geturl(self):
        return self.url

    def read(self, size=-1):
        if size < 0:
            size = len(self.data) - self.offset
        part = self.data[self.offset:self.offset + size]
        self.offset += len(part)
        return part


def manifest_for(data):
    return LocalModelManifest(
        model_id="vendor/small-model",
        filename="small-model.gguf",
        source_url="https://models.example/model.gguf",
        revision="0123456789abcdef",
        license_id="Apache-2.0",
        sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        required_cpu_features=("sse4_2",),
    )


class LocalModelDownloadTests(unittest.TestCase):
    def setUp(self):
        self.data = b"small deterministic model artifact"
        self.manifest = manifest_for(self.data)

    def fake_opener(self, response):
        return lambda *args, **kwargs: response

    def test_requires_explicit_approval_without_creating_directory(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "models"
            result = download_model_artifact(self.manifest, target)
            self.assertFalse(result["downloaded"])
            self.assertIn("approval", result["reason"])
            self.assertFalse(target.exists())

    def test_success_verifies_and_atomically_publishes_artifact(self):
        with tempfile.TemporaryDirectory() as root:
            response = FakeResponse(self.data, content_length=len(self.data))
            result = download_model_artifact(
                self.manifest, root, user_approved=True,
                cpu_features={"sse4_2": True}, disk_reserve_bytes=0,
                opener=self.fake_opener(response),
            )
            self.assertTrue(result["downloaded"])
            artifact = Path(root) / self.manifest.filename
            self.assertEqual(artifact.read_bytes(), self.data)
            self.assertEqual(list(Path(root).iterdir()), [artifact])

    def test_refuses_redirect_to_another_host(self):
        with tempfile.TemporaryDirectory() as root:
            response = FakeResponse(self.data, url="https://attacker.example/model.gguf")
            result = download_model_artifact(
                self.manifest, root, user_approved=True,
                cpu_features={"sse4_2": True}, disk_reserve_bytes=0,
                opener=self.fake_opener(response),
            )
            self.assertFalse(result["downloaded"])
            self.assertIn("redirected", result["reason"])
            self.assertEqual(list(Path(root).iterdir()), [])

    def test_rejects_wrong_content_length_and_cleans_partial_file(self):
        with tempfile.TemporaryDirectory() as root:
            response = FakeResponse(self.data, content_length=len(self.data) + 1)
            result = download_model_artifact(
                self.manifest, root, user_approved=True,
                cpu_features={"sse4_2": True}, disk_reserve_bytes=0,
                opener=self.fake_opener(response),
            )
            self.assertFalse(result["downloaded"])
            self.assertIn("content length", result["reason"])
            self.assertEqual(list(Path(root).iterdir()), [])

    def test_cancellation_cleans_partial_file(self):
        with tempfile.TemporaryDirectory() as root:
            cancelled = Event()
            cancelled.set()
            response = FakeResponse(self.data)
            result = download_model_artifact(
                self.manifest, root, user_approved=True, cancel_event=cancelled,
                cpu_features={"sse4_2": True}, disk_reserve_bytes=0,
                opener=self.fake_opener(response),
            )
            self.assertFalse(result["downloaded"])
            self.assertTrue(result["cancelled"])
            self.assertEqual(list(Path(root).iterdir()), [])

    def test_existing_destination_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as root:
            destination = Path(root) / self.manifest.filename
            destination.write_bytes(b"keep this file")
            response = FakeResponse(self.data)
            result = download_model_artifact(
                self.manifest, root, user_approved=True,
                cpu_features={"sse4_2": True}, disk_reserve_bytes=0,
                opener=self.fake_opener(response),
            )
            self.assertFalse(result["downloaded"])
            self.assertEqual(destination.read_bytes(), b"keep this file")
            self.assertEqual(list(Path(root).iterdir()), [destination])

    def test_rejects_checksum_mismatch_and_cleans_staging_directory(self):
        with tempfile.TemporaryDirectory() as root:
            wrong_manifest = replace(self.manifest, sha256="0" * 64)
            response = FakeResponse(self.data, content_length=len(self.data))
            result = download_model_artifact(
                wrong_manifest, root, user_approved=True,
                cpu_features={"sse4_2": True}, disk_reserve_bytes=0,
                opener=self.fake_opener(response),
            )
            self.assertFalse(result["downloaded"])
            self.assertEqual(list(Path(root).iterdir()), [])

    def test_rejects_non_200_response_and_cleans_staging_directory(self):
        with tempfile.TemporaryDirectory() as root:
            response = FakeResponse(self.data, status=206)
            result = download_model_artifact(
                self.manifest, root, user_approved=True,
                cpu_features={"sse4_2": True}, disk_reserve_bytes=0,
                opener=self.fake_opener(response),
            )
            self.assertFalse(result["downloaded"])
            self.assertIn("HTTP 200", result["reason"])
            self.assertEqual(list(Path(root).iterdir()), [])

    def test_cpu_preflight_blocks_download_before_opener(self):
        with tempfile.TemporaryDirectory() as root:
            called = []
            def opener(*args, **kwargs):
                called.append(True)
                return FakeResponse(self.data)
            result = download_model_artifact(
                self.manifest, root, user_approved=True,
                cpu_features={"sse4_2": False}, disk_reserve_bytes=0,
                opener=opener,
            )
            self.assertFalse(result["downloaded"])
            self.assertEqual(called, [])
            self.assertEqual(list(Path(root).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
