"""Consent-gated, atomic local model artifact downloader.

Importing this module performs no I/O. Downloads require an explicit
user_approved=True argument, a validated pinned manifest, and a successful
resource preflight. No runtime is launched and no model is loaded.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from threading import Event
from typing import Any, Callable
from urllib.parse import urlparse
from urllib.request import urlopen

from sovereign_core.local_model_lifecycle import (
    LocalModelManifest,
    model_install_preflight,
    validate_manifest,
    verify_model_artifact,
)


class DownloadCancelled(Exception):
    """Raised when a user cancels an in-progress artifact download."""


def download_model_artifact(
    manifest: LocalModelManifest,
    model_dir: str | Path,
    *,
    user_approved: bool = False,
    cancel_event: Event | None = None,
    available_memory_bytes: int | None = None,
    cpu_features: dict[str, bool] | None = None,
    disk_reserve_bytes: int = 256 * 1024 * 1024,
    timeout_seconds: float = 20.0,
    chunk_size: int = 256 * 1024,
    opener: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Download one pinned artifact to a temporary file, verify, then publish.

    The caller must obtain affirmative user consent immediately before calling.
    Existing artifacts are never overwritten. Partial files are removed on
    cancellation or failure. The optional opener exists for deterministic tests.
    """
    validate_manifest(manifest)
    if user_approved is not True:
        return {"downloaded": False, "reason": "Explicit user approval is required.",
                "files_created": 0, "downloads_started": 0}
    if timeout_seconds <= 0 or chunk_size <= 0:
        return {"downloaded": False, "reason": "Invalid download limits."}

    directory = Path(model_dir).expanduser()
    destination = directory / manifest.filename
    preflight = model_install_preflight(
        manifest, directory, available_memory_bytes=available_memory_bytes,
        cpu_features=cpu_features, disk_reserve_bytes=disk_reserve_bytes,
    )
    if not preflight.get("ready"):
        return {"downloaded": False, "reason": "Model install preflight failed.",
                "preflight": preflight, "files_created": 0, "downloads_started": 0}
    if destination.exists() or destination.is_symlink():
        existing = verify_model_artifact(destination, manifest)
        if existing.get("verified"):
            return {"downloaded": True, "already_present": True, **existing}
        return {"downloaded": False, "reason": "Destination exists and will not be overwritten."}

    source_host = (urlparse(manifest.source_url).hostname or "").casefold()
    request_opener = opener or urlopen
    temporary_path: Path | None = None
    temporary_dir: Path | None = None
    try:
        directory.mkdir(parents=True, exist_ok=True)
        temporary_dir = Path(tempfile.mkdtemp(prefix=".so-model-", dir=str(directory)))
        temporary_path = temporary_dir / manifest.filename
        received = 0
        with temporary_path.open("xb") as output:
            with request_opener(manifest.source_url, timeout=timeout_seconds) as response:
                final_url = response.geturl()
                parsed_final = urlparse(final_url)
                if parsed_final.scheme != "https" or (parsed_final.hostname or "").casefold() != source_host:
                    raise ValueError("Download redirected outside the pinned HTTPS host.")
                status = getattr(response, "status", 200)
                if status != 200:
                    raise ValueError("Model server did not return HTTP 200.")
                header = response.headers.get("Content-Length")
                if header is not None and int(header) != manifest.size_bytes:
                    raise ValueError("Download content length does not match the manifest.")
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise DownloadCancelled("Download cancelled.")
                    chunk = response.read(min(chunk_size, manifest.size_bytes - received + 1))
                    if not chunk:
                        break
                    received += len(chunk)
                    if received > manifest.size_bytes:
                        raise ValueError("Download exceeded the manifest file size.")
                    output.write(chunk)
            output.flush()
            os.fsync(output.fileno())

        if cancel_event is not None and cancel_event.is_set():
            raise DownloadCancelled("Download cancelled.")
        if received != manifest.size_bytes:
            raise ValueError("Downloaded file size does not match the manifest.")
        verification = verify_model_artifact(temporary_path, manifest)
        if not verification.get("verified"):
            raise ValueError(verification.get("reason", "Artifact verification failed."))
        if destination.exists() or destination.is_symlink():
            raise ValueError("Destination appeared during download; refusing to overwrite.")
        # Atomic no-clobber publication: hard-link creation fails if the
        # destination already exists, unlike os.replace on POSIX systems.
        os.link(temporary_path, destination)
        temporary_path.unlink()
        temporary_path = None
        return {"downloaded": True, "path": str(destination), **verification}
    except DownloadCancelled as exc:
        return {"downloaded": False, "cancelled": True, "reason": str(exc)}
    except (OSError, ValueError, TypeError) as exc:
        return {"downloaded": False, "reason": str(exc)}
    finally:
        if temporary_dir is not None:
            try:
                shutil.rmtree(temporary_dir, ignore_errors=True)
            except OSError:
                pass
