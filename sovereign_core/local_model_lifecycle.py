"""Safe, side-effect-limited validation for local model artifacts.

This module does not download, install, launch, or load models. It validates
manifest metadata, checks local resource prerequisites, and verifies an
already-present artifact before a future explicit load action.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re
import shutil
from pathlib import Path
from urllib.parse import urlparse
from typing import Any


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_MODEL_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._/-]{0,159}$")
_DEFAULT_DISK_RESERVE_BYTES = 256 * 1024 * 1024


@dataclass(frozen=True)
class LocalModelManifest:
    """Pinned metadata required to identify and verify one model artifact."""

    model_id: str
    filename: str
    source_url: str
    revision: str
    license_id: str
    sha256: str
    size_bytes: int
    required_cpu_features: tuple[str, ...] = ()
    minimum_ram_bytes: int | None = None


def validate_manifest(manifest: LocalModelManifest) -> None:
    """Reject incomplete, mutable, or unsafe artifact metadata."""
    if not _MODEL_ID_RE.fullmatch(manifest.model_id):
        raise ValueError("Invalid model identifier.")
    if (not manifest.filename or manifest.filename in {".", ".."}
            or Path(manifest.filename).name != manifest.filename
            or "/" in manifest.filename or "\\\\" in manifest.filename):
        raise ValueError("Model filename must be a plain filename.")
    parsed = urlparse(manifest.source_url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Model source must use HTTPS.")
    if not manifest.revision or manifest.revision.casefold() in {"main", "master", "latest"}:
        raise ValueError("Model source revision must be pinned.")
    if not manifest.license_id.strip():
        raise ValueError("Model licence must be declared.")
    if not _SHA256_RE.fullmatch(manifest.sha256.casefold()):
        raise ValueError("A complete SHA-256 checksum is required.")
    if not isinstance(manifest.size_bytes, int) or manifest.size_bytes <= 0:
        raise ValueError("Model size must be a positive integer.")
    if manifest.minimum_ram_bytes is not None and manifest.minimum_ram_bytes <= 0:
        raise ValueError("Minimum RAM must be a positive integer.")
    allowed_features = {"sse4_2", "avx", "avx2", "neon"}
    if any(feature not in allowed_features for feature in manifest.required_cpu_features):
        raise ValueError("Manifest contains an unsupported CPU feature name.")


def model_install_preflight(
    manifest: LocalModelManifest,
    model_dir: str | Path,
    *,
    available_memory_bytes: int | None = None,
    cpu_features: dict[str, bool] | None = None,
    disk_reserve_bytes: int = _DEFAULT_DISK_RESERVE_BYTES,
) -> dict[str, Any]:
    """Check disk, RAM and CPU prerequisites without creating or changing files."""
    validate_manifest(manifest)
    directory = Path(model_dir).expanduser()
    try:
        resolved = directory.resolve(strict=False)
        probe = resolved
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        usage = shutil.disk_usage(probe)
    except (OSError, RuntimeError):
        return {"ready": False, "reasons": ["Model storage location is unavailable."]}
    reasons: list[str] = []
    required_disk = manifest.size_bytes + max(0, int(disk_reserve_bytes))
    if usage.free < required_disk:
        reasons.append("Insufficient free disk space for the model and safety reserve.")
    features = cpu_features or {}
    missing = [name for name in manifest.required_cpu_features if not features.get(name, False)]
    if missing:
        reasons.append("CPU is missing required features: " + ", ".join(missing))
    if (manifest.minimum_ram_bytes is not None and available_memory_bytes is not None
            and available_memory_bytes < manifest.minimum_ram_bytes):
        reasons.append("Available memory is below the model's declared minimum.")
    if manifest.minimum_ram_bytes is not None and available_memory_bytes is None:
        reasons.append("Available memory could not be verified.")
    return {
        "ready": not reasons,
        "reasons": reasons,
        "required_disk_bytes": required_disk,
        "free_disk_bytes": int(usage.free),
        "available_memory_bytes": available_memory_bytes,
        "missing_cpu_features": missing,
        "side_effects": {"files_created": 0, "downloads_started": 0, "processes_started": 0},
    }


def verify_model_artifact(
    artifact_path: str | Path,
    manifest: LocalModelManifest,
    *,
    chunk_size: int = 1024 * 1024,
) -> dict[str, Any]:
    """Verify an existing regular file against its pinned size and SHA-256."""
    validate_manifest(manifest)
    path = Path(artifact_path).expanduser()
    try:
        if path.is_symlink():
            return {"verified": False, "reason": "Model artifact must not be a symbolic link."}
        resolved = path.resolve(strict=True)
        if resolved.name != manifest.filename or not resolved.is_file():
            return {"verified": False, "reason": "Artifact path does not match the manifest filename."}
        size = resolved.stat().st_size
        if size != manifest.size_bytes:
            return {"verified": False, "reason": "Artifact size does not match the manifest."}
        digest = hashlib.sha256()
        with resolved.open("rb") as stream:
            for chunk in iter(lambda: stream.read(max(1, int(chunk_size))), b""):
                digest.update(chunk)
        actual = digest.hexdigest()
        if actual != manifest.sha256.casefold():
            return {"verified": False, "reason": "Artifact SHA-256 does not match the manifest.",
                    "actual_sha256": actual}
        return {"verified": True, "sha256": actual, "size_bytes": size}
    except (OSError, RuntimeError, ValueError):
        return {"verified": False, "reason": "Artifact could not be safely read."}
