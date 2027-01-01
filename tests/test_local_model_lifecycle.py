"""Tests for safe local model artifact validation."""
import hashlib
from pathlib import Path

import pytest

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


def test_manifest_requires_pinned_revision_and_checksum():
    data = b"model"
    manifest = manifest_for(data)
    validate_manifest(manifest)
    with pytest.raises(ValueError, match="revision must be pinned"):
        validate_manifest(LocalModelManifest(
            **{**manifest.__dict__, "revision": "main"}
        ))
    with pytest.raises(ValueError, match="SHA-256"):
        validate_manifest(LocalModelManifest(
            **{**manifest.__dict__, "sha256": "unknown"}
        ))


def test_manifest_rejects_path_traversal_filename():
    manifest = LocalModelManifest(
        **{**manifest_for(b"x").__dict__, "filename": "../tiny-model.gguf"}
    )
    with pytest.raises(ValueError, match="plain filename"):
        validate_manifest(manifest)


def test_preflight_checks_cpu_and_disk_without_side_effects(tmp_path):
    manifest = manifest_for(b"1234")
    result = model_install_preflight(
        manifest, tmp_path, cpu_features={"sse4_2": False},
        disk_reserve_bytes=0,
    )
    assert result["ready"] is False
    assert result["missing_cpu_features"] == ["sse4_2"]
    assert result["side_effects"] == {
        "files_created": 0, "downloads_started": 0, "processes_started": 0,
    }
    assert list(tmp_path.iterdir()) == []


def test_preflight_accepts_satisfied_declared_requirements(tmp_path):
    result = model_install_preflight(
        manifest_for(b"1234"), tmp_path,
        cpu_features={"sse4_2": True}, disk_reserve_bytes=0,
    )
    assert result["ready"] is True
    assert result["reasons"] == []


def test_artifact_verification_checks_size_and_sha256(tmp_path):
    data = b"known test model bytes"
    manifest = manifest_for(data)
    artifact = tmp_path / manifest.filename
    artifact.write_bytes(data)
    result = verify_model_artifact(artifact, manifest)
    assert result["verified"] is True
    assert result["sha256"] == manifest.sha256


def test_artifact_verification_rejects_wrong_checksum(tmp_path):
    artifact = tmp_path / "tiny-model.gguf"
    artifact.write_bytes(b"tampered")
    manifest = manifest_for(b"original")
    result = verify_model_artifact(artifact, manifest)
    assert result["verified"] is False
    assert "SHA-256" in result["reason"]


def test_artifact_verification_rejects_wrong_size(tmp_path):
    artifact = tmp_path / "tiny-model.gguf"
    artifact.write_bytes(b"short")
    manifest = manifest_for(b"different-size")
    result = verify_model_artifact(artifact, manifest)
    assert result["verified"] is False
    assert "size" in result["reason"]


def test_artifact_verification_rejects_symlink(tmp_path):
    target = tmp_path / "payload.bin"
    target.write_bytes(b"model")
    link = tmp_path / "tiny-model.gguf"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable in this test environment.")
    result = verify_model_artifact(link, manifest_for(b"model"))
    assert result["verified"] is False
    assert "symbolic link" in result["reason"]
