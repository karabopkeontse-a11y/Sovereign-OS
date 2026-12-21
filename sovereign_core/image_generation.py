"""Workspace-scoped Image Studio: free hosted providers, then approved local rendering.

Provider endpoints are fixed in code. The optional paid OpenAI adapter is not
registered by the default plugin. No caller-controlled URL or filesystem path
is accepted.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
from datetime import datetime, timezone
from uuid import uuid4
import json
import os
import re
import struct
import urllib.error
import urllib.request
import urllib.parse
import zlib
from pathlib import Path, PurePosixPath

from .agent_tools import workspace_root
from .paint_canvas import render_workspace_illustration, validate_drawing_spec
from .plugin_runtime import PluginAdapter, PluginExecutionContext


PLUGIN_ID = "sovereign.ai-image-generation-free"
PLUGIN_NAME = "Sovereign AI Image Generation (Free)"
PLUGIN_VERSION = "1.0.0"
CAPABILITY_ID = "image.generate_cloud"
MAX_PROMPT_CHARS = 4000
MAX_IMAGE_BYTES = 25 * 1024 * 1024
MAX_RESPONSE_BYTES = 36 * 1024 * 1024
MAX_PIXELS = 16_000_000
_FILENAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.png")
_ALLOWED_MODELS = frozenset({
    "gpt-image-2.5-sunburst",
    "gpt-image-2.5-flare",
})


def validate_image_request(payload):
    if (
        not isinstance(payload, dict)
        or set(payload) - {"filename", "prompt", "confirm_cloud_processing", "local_fallback", "version_of"}
        or not {"filename", "prompt", "confirm_cloud_processing"}.issubset(payload)
    ):
        raise ValueError(
            "Image generation requires filename, prompt and confirm_cloud_processing; "
            "local_fallback and version_of are optional."
        )
    filename = payload["filename"]
    prompt = payload["prompt"]
    confirmed = payload["confirm_cloud_processing"]
    if not isinstance(filename, str) or not _FILENAME.fullmatch(filename):
        raise ValueError("Image filename must be a simple PNG filename.")
    if (
        not isinstance(prompt, str) or not prompt.strip()
        or len(prompt) > MAX_PROMPT_CHARS
        or "\x00" in prompt
        or any(ord(char) < 32 and char not in "\n\t\r" for char in prompt)
    ):
        raise ValueError("Image prompt must contain 1 to 4000 safe characters.")
    if confirmed is not True:
        raise PermissionError(
            "Hosted image generation requires explicit prompt-transmission confirmation."
        )
    result = {
        "filename": filename,
        "prompt": prompt.strip(),
        "confirm_cloud_processing": True,
    }
    if "version_of" in payload:
        version_of = payload["version_of"]
        if not isinstance(version_of, str) or len(version_of) > 240 or "\\" in version_of:
            raise ValueError("version_of must be a safe workspace-relative Paint image path.")
        version_path = PurePosixPath(version_of)
        if (
            version_path.is_absolute()
            or len(version_path.parts) not in {2, 3}
            or version_path.parts[0] != "paint"
            or any(part in {"", ".", ".."} for part in version_path.parts)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.(png|jpe?g|bmp)", version_path.name, re.I)
        ):
            raise ValueError("version_of must point to an existing image directly inside the workspace Paint folder.")
        result["version_of"] = version_path.as_posix()
    if "local_fallback" in payload:
        fallback = validate_drawing_spec(payload["local_fallback"])
        if not fallback["filename"].lower().endswith(".bmp"):
            raise ValueError("The local Paint fallback must use a .bmp filename.")
        result["local_fallback"] = fallback
    return result


def _validated_png(data: bytes) -> tuple[int, int]:
    """Validate PNG chunks, CRCs, non-interlaced pixel stream and safe dimensions."""
    if not isinstance(data, bytes) or not 33 <= len(data) <= MAX_IMAGE_BYTES:
        raise ValueError("Provider image is empty or exceeds the 25 MB image limit.")
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Provider did not return a PNG image.")
    cursor = 8
    width = height = channels = 0
    saw_header = saw_data = saw_end = idat_finished = False
    compressed_parts = []
    while cursor + 12 <= len(data):
        length = struct.unpack_from(">I", data, cursor)[0]
        chunk_end = cursor + 12 + length
        if length > MAX_IMAGE_BYTES or chunk_end > len(data):
            raise ValueError("Provider returned a truncated PNG chunk.")
        chunk_type = data[cursor + 4:cursor + 8]
        chunk_data = data[cursor + 8:cursor + 8 + length]
        expected_crc = struct.unpack_from(">I", data, cursor + 8 + length)[0]
        if zlib.crc32(chunk_type + chunk_data) & 0xFFFFFFFF != expected_crc:
            raise ValueError("Provider PNG failed its chunk integrity check.")
        if not saw_header:
            if chunk_type != b"IHDR" or length != 13:
                raise ValueError("Provider PNG has no valid image header.")
            (
                width, height, bit_depth, color_type,
                compression, filtering, interlace,
            ) = struct.unpack(">IIBBBBB", chunk_data)
            if (
                width < 1 or height < 1 or width > 8192 or height > 8192
                or width * height > MAX_PIXELS
            ):
                raise ValueError("Provider image dimensions exceed the safe pixel limit.")
            if bit_depth != 8 or color_type not in {2, 6} or compression != 0 or filtering != 0 or interlace != 0:
                raise ValueError("Provider PNG uses an unsupported encoding.")
            channels = 3 if color_type == 2 else 4
            saw_header = True
        elif chunk_type == b"IHDR":
            raise ValueError("Provider PNG contains multiple image headers.")

        if chunk_type == b"IDAT":
            if idat_finished:
                raise ValueError("Provider PNG has non-consecutive image data chunks.")
            saw_data = True
            compressed_parts.append(chunk_data)
        elif saw_data and chunk_type != b"IEND":
            idat_finished = True

        if chunk_type == b"IEND":
            if length != 0:
                raise ValueError("Provider PNG has an invalid end chunk.")
            saw_end = True
            cursor = chunk_end
            break
        if chunk_type not in {b"IHDR", b"IDAT"} and chunk_type[0:1].isupper():
            raise ValueError("Provider PNG contains an unsupported critical chunk.")
        cursor = chunk_end

    if not saw_header or not saw_data or not saw_end or cursor != len(data):
        raise ValueError("Provider PNG is incomplete or contains trailing data.")
    expected_size = height * (1 + width * channels)
    try:
        decoder = zlib.decompressobj()
        decoded = decoder.decompress(b"".join(compressed_parts), expected_size + 1)
        if (
            len(decoded) != expected_size or not decoder.eof
            or decoder.unconsumed_tail or decoder.unused_data
        ):
            raise ValueError
    except zlib.error:
        raise ValueError("Provider PNG image data failed decompression integrity checks.") from None
    row_size = 1 + width * channels
    if any(decoded[offset] > 4 for offset in range(0, expected_size, row_size)):
        raise ValueError("Provider PNG contains an invalid scanline filter.")
    return width, height


def _validated_jpeg(data: bytes) -> tuple[int, int]:
    """Validate a bounded JPEG envelope and extract dimensions from a supported SOF marker."""
    if not isinstance(data, bytes) or not 16 <= len(data) <= MAX_IMAGE_BYTES:
        raise ValueError("Provider image is empty or exceeds the 25 MB image limit.")
    if data[:2] != b"\xff\xd8" or data[-2:] != b"\xff\xd9":
        raise ValueError("Provider did not return a complete JPEG image.")
    cursor = 2
    dimensions = None
    sof_markers = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
    while cursor < len(data) - 2:
        if data[cursor] != 0xFF:
            raise ValueError("Provider JPEG marker stream is malformed.")
        while cursor < len(data) and data[cursor] == 0xFF:
            cursor += 1
        if cursor >= len(data):
            break
        marker = data[cursor]
        cursor += 1
        if marker in {0xD8, 0xD9, 0x01} or 0xD0 <= marker <= 0xD7:
            continue
        if cursor + 2 > len(data):
            raise ValueError("Provider JPEG segment is truncated.")
        length = struct.unpack_from(">H", data, cursor)[0]
        if length < 2 or cursor + length > len(data):
            raise ValueError("Provider JPEG segment is malformed.")
        if marker in sof_markers:
            if length < 8:
                raise ValueError("Provider JPEG frame header is malformed.")
            height, width = struct.unpack_from(">HH", data, cursor + 3)
            if not width or not height or width > 8192 or height > 8192 or width * height > MAX_PIXELS:
                raise ValueError("Provider image dimensions exceed the safe pixel limit.")
            dimensions = (width, height)
        if marker == 0xDA:
            break
        cursor += length
    if dimensions is None:
        raise ValueError("Provider JPEG has no supported frame header.")
    return dimensions


def _resolve_version_context(root: Path, version_of: str | None) -> dict:
    """Validate a prior workspace asset and return its immutable version lineage."""
    if not version_of:
        return {"asset_id": str(uuid4()), "version_number": 1, "parent_asset_path": None, "parent_sha256": None}
    root = Path(root).resolve()
    paint_root = root / "paint"
    if paint_root.is_symlink():
        raise ValueError("Workspace Paint folder cannot be a symbolic link.")
    source = root.joinpath(*PurePosixPath(version_of).parts)
    if source.is_symlink() or not source.is_file():
        raise ValueError("The image selected as the version parent does not exist in this workspace.")
    try:
        source.resolve().relative_to(paint_root.resolve())
    except (OSError, ValueError):
        raise ValueError("The version parent must remain inside the active workspace Paint folder.") from None
    manifest_path = source.with_name(source.name + ".provenance.json")
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ValueError("The selected image has no verified provenance record and cannot be versioned.")
    try:
        manifest_bytes = manifest_path.read_bytes()
        manifest = json.loads(manifest_bytes.decode("utf-8"))
        source_bytes = source.read_bytes()
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("The selected image provenance record is unreadable.") from None
    digest = hashlib.sha256(source_bytes).hexdigest()
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema_version") != 1
        or manifest.get("path") != version_of
        or manifest.get("sha256") != digest
        or not isinstance(manifest.get("asset_id"), str)
        or not manifest.get("asset_id")
        or not isinstance(manifest.get("version_number"), int)
        or manifest["version_number"] < 1
    ):
        raise ValueError("The selected image failed provenance or integrity verification.")
    return {
        "asset_id": manifest["asset_id"],
        "version_number": manifest["version_number"] + 1,
        "parent_asset_path": version_of,
        "parent_sha256": digest,
    }


def _write_provenance_manifest(
    target: Path, root: Path, *, prompt: str, provider: str, model: str,
    runtime: str, image_format: str, width: int, height: int, data: bytes,
    version_context: dict, fallback_reason: str | None = None,
    cloud_processing_confirmed: bool | None = None,
) -> dict:
    """Write and read-back verify a private, immutable sidecar for a saved asset."""
    relative_path = target.resolve().relative_to(Path(root).resolve()).as_posix()
    manifest_path = target.with_name(target.name + ".provenance.json")
    if manifest_path.exists() or manifest_path.is_symlink():
        raise FileExistsError("An image provenance record already exists; existing history was preserved.")
    digest = hashlib.sha256(data).hexdigest()
    document = {
        "schema_version": 1,
        "asset_id": version_context["asset_id"],
        "version_number": version_context["version_number"],
        "parent_asset_path": version_context.get("parent_asset_path"),
        "parent_sha256": version_context.get("parent_sha256"),
        "path": relative_path,
        "provider": provider,
        "model": model,
        "runtime": runtime,
        "prompt": prompt,
        "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        "format": image_format,
        "width": width,
        "height": height,
        "bytes": len(data),
        "sha256": digest,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "cloud_processing_confirmed": runtime == "cloud" if cloud_processing_confirmed is None else cloud_processing_confirmed,
        "paid_provider_contacted": provider == "OpenAI",
        "fallback_reason": fallback_reason,
    }
    encoded = json.dumps(document, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")
    try:
        descriptor = os.open(manifest_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        read_back = manifest_path.read_bytes()
        if read_back != encoded or hashlib.sha256(read_back).hexdigest() != hashlib.sha256(encoded).hexdigest():
            raise RuntimeError("Image provenance manifest failed read-back verification.")
        parsed = json.loads(read_back.decode("utf-8"))
        if parsed.get("sha256") != digest or parsed.get("path") != relative_path:
            raise RuntimeError("Image provenance manifest does not match its saved asset.")
    except Exception:
        manifest_path.unlink(missing_ok=True)
        raise
    return {
        "provenance_path": manifest_path.relative_to(Path(root).resolve()).as_posix(),
        "asset_id": document["asset_id"],
        "version_number": document["version_number"],
        "parent_asset_path": document["parent_asset_path"],
        "parent_sha256": document["parent_sha256"],
        "provenance_verified": True,
    }


def list_workspace_image_provenance(db_path, workspace_id: str) -> list[dict]:
    """List only workspace Paint images whose immutable sidecars match their bytes."""
    root = workspace_root(db_path, workspace_id).resolve()
    paint_root = root / "paint"
    if paint_root.is_symlink() or not paint_root.exists():
        return []
    records = []
    for manifest_path in paint_root.rglob("*.provenance.json"):
        if manifest_path.is_symlink() or len(records) >= 200:
            continue
        try:
            manifest_path.resolve().relative_to(paint_root.resolve())
            document = json.loads(manifest_path.read_text(encoding="utf-8"))
            if (
                not isinstance(document, dict)
                or document.get("schema_version") != 1
                or not isinstance(document.get("asset_id"), str)
                or not document.get("asset_id")
                or not isinstance(document.get("version_number"), int)
                or document.get("version_number", 0) < 1
            ):
                continue
            relative = document.get("path")
            relative_path = PurePosixPath(relative) if isinstance(relative, str) else None
            if (
                relative_path is None or relative_path.is_absolute()
                or len(relative_path.parts) not in {2, 3}
                or relative_path.parts[0] != "paint"
                or any(part in {"", ".", ".."} for part in relative_path.parts)
            ):
                continue
            asset = root.joinpath(*relative_path.parts)
            asset.resolve().relative_to(paint_root.resolve())
            if (
                asset.is_symlink() or not asset.is_file()
                or manifest_path.name != asset.name + ".provenance.json"
            ):
                continue
            raw = asset.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            image_format = document.get("format")
            if image_format == "PNG" and asset.suffix.lower() == ".png":
                dimensions = _validated_png(raw)
            elif image_format == "JPEG" and asset.suffix.lower() in {".jpg", ".jpeg"}:
                dimensions = _validated_jpeg(raw)
            elif image_format == "BMP" and asset.suffix.lower() == ".bmp" and raw[:2] == b"BM" and len(raw) >= 54:
                width, height = struct.unpack_from("<ii", raw, 18)
                dimensions = (width, abs(height))
            else:
                continue
            if (
                document.get("sha256") != digest
                or document.get("path") != relative_path.as_posix()
                or document.get("bytes") != len(raw)
                or document.get("width") != dimensions[0]
                or document.get("height") != dimensions[1]
            ):
                continue
            records.append({
                "asset_id": document.get("asset_id"),
                "version_number": document.get("version_number"),
                "path": relative_path.as_posix(),
                "provenance_path": manifest_path.relative_to(root).as_posix(),
                "provider": document.get("provider"),
                "model": document.get("model"),
                "runtime": document.get("runtime"),
                "format": document.get("format"),
                "width": document.get("width"),
                "height": document.get("height"),
                "bytes": document.get("bytes"),
                "sha256": digest,
                "prompt": document.get("prompt"),
                "parent_asset_path": document.get("parent_asset_path"),
                "created_at": document.get("created_at"),
                "integrity_verified": True,
            })
        except (OSError, ValueError, TypeError, AttributeError, json.JSONDecodeError):
            continue
    records.sort(key=lambda item: (str(item.get("asset_id")), int(item.get("version_number") or 0)))
    return records


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        # Never forward a bearer credential to a redirect destination.
        return None


class QwenImageGenerationAdapter(PluginAdapter):
    """Provider-independent Image Studio router with free Qwen and Pollinations routes.

    Both hosted services are shared best-effort endpoints. Prompt enhancement is
    disabled because the Qwen demo's optional path calls a separate paid API.
    """
    execution_targets = frozenset({"cloud"})
    provider_name = "Qwen"
    SPACE_ORIGIN = "https://qwen-qwen-image-2512.hf.space"
    MAX_EVENT_BYTES = 2 * 1024 * 1024

    def __init__(self, db_path, opener=None, environ=None):
        self.db_path = Path(db_path)
        self.environ = os.environ if environ is None else environ
        self.opener = opener or urllib.request.build_opener(_NoRedirectHandler()).open

    def _request_json(self, url, payload=None, timeout=30):
        if not (url == self.SPACE_ORIGIN + "/gradio_api/call/infer"
                or url.startswith(self.SPACE_ORIGIN + "/gradio_api/call/infer/")):
            raise ValueError("Qwen image request URL is not an approved endpoint.")
        body = None if payload is None else json.dumps(
            payload, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        request = urllib.request.Request(
            url, data=body,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="GET" if body is None else "POST",
        )
        try:
            with self.opener(request, timeout=timeout) as response:
                raw = response.read(self.MAX_EVENT_BYTES + 1)
        except urllib.error.HTTPError as exc:
            status = int(getattr(exc, "code", 0) or 0)
            raise RuntimeError(
                "Free Qwen image service is busy or unavailable "
                f"(HTTP {status or 'unknown'}); no paid provider was contacted."
            ) from None
        except (TimeoutError, OSError):
            raise RuntimeError(
                "Free Qwen image service could not be reached; no paid provider was contacted."
            ) from None
        if len(raw) > self.MAX_EVENT_BYTES:
            raise ValueError("Qwen image service response exceeded the safe response limit.")
        return raw

    def _generate(self, prompt: str) -> tuple[bytes, str]:
        # Public Space endpoint is fixed in code; no user-controlled URL or token.
        submitted = self._request_json(
            self.SPACE_ORIGIN + "/gradio_api/call/infer",
            {"data": [prompt, 0, True, "16:9", 4.0, 20, False]},
            timeout=30,
        )
        try:
            event_id = json.loads(submitted.decode("utf-8"))["event_id"]
            if not isinstance(event_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", event_id):
                raise ValueError
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError, ValueError):
            raise RuntimeError(
                "Qwen did not accept the image request; no paid provider was contacted."
            ) from None

        # Gradio streams progress and a final JSON data event using SSE.
        request = urllib.request.Request(
            self.SPACE_ORIGIN + "/gradio_api/call/infer/" + event_id,
            headers={"Accept": "text/event-stream"}, method="GET",
        )
        try:
            with self.opener(request, timeout=150) as response:
                stream = response.read(self.MAX_EVENT_BYTES + 1)
        except urllib.error.HTTPError as exc:
            status = int(getattr(exc, "code", 0) or 0)
            raise RuntimeError(
                "Qwen generation queue failed "
                f"(HTTP {status or 'unknown'}); no paid provider was contacted."
            ) from None
        except (TimeoutError, OSError):
            raise RuntimeError(
                "Qwen generation timed out or the queue disconnected; no paid provider was contacted."
            ) from None
        if len(stream) > self.MAX_EVENT_BYTES:
            raise ValueError("Qwen generation event stream exceeded the safe response limit.")
        final_data = None
        for block in re.split(rb"\r?\n\r?\n", stream):
            event = None
            data_lines = []
            for line in block.splitlines():
                if line.startswith(b"event:"):
                    event = line[6:].strip()
                elif line.startswith(b"data:"):
                    data_lines.append(line[5:].strip())
            if event in {b"complete", b"generating"} and data_lines:
                final_data = b"\n".join(data_lines)
            if event == b"error":
                raise RuntimeError(
                    "Qwen could not complete this free image request; no paid provider was contacted."
                )
        if not final_data:
            raise RuntimeError(
                "Qwen queue ended without an image result; no paid provider was contacted."
            )
        try:
            result = json.loads(final_data.decode("utf-8"))
            file_info = result[0]
            image_url = file_info.get("url") if isinstance(file_info, dict) else None
            image_path = file_info.get("path") if isinstance(file_info, dict) else None
            if isinstance(image_url, str) and image_url.startswith("/"):
                image_url = self.SPACE_ORIGIN + image_url
            if not image_url and isinstance(image_path, str) and image_path.startswith("/"):
                image_url = self.SPACE_ORIGIN + "/gradio_api/file=" + image_path
            parsed = urllib.parse.urlparse(image_url or "")
            if parsed.scheme != "https" or parsed.netloc != "qwen-qwen-image-2512.hf.space":
                raise ValueError
            if not (parsed.path.startswith("/gradio_api/file=") or parsed.path.startswith("/file=")):
                raise ValueError
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, IndexError,
                AttributeError, TypeError, ValueError):
            raise RuntimeError(
                "Qwen returned an unsupported image result; no file was written."
            ) from None
        request = urllib.request.Request(image_url, headers={"Accept": "image/png"})
        try:
            with self.opener(request, timeout=45) as response:
                image = response.read(MAX_IMAGE_BYTES + 1)
        except (urllib.error.HTTPError, TimeoutError, OSError):
            raise RuntimeError("Qwen generated an image but it could not be retrieved safely.") from None
        if len(image) > MAX_IMAGE_BYTES:
            raise ValueError("Qwen image exceeded the 25 MB image limit.")
        _validated_png(image)
        return image, "Qwen-Image-2512"

    def _generate_pollinations(self, prompt: str) -> tuple[bytes, str]:
        """Use Pollinations' no-key Classic Sana image route as the second hosted option."""
        encoded = urllib.parse.quote(prompt, safe="")
        url = "https://image.pollinations.ai/prompt/" + encoded + "?width=768&height=768"
        request = urllib.request.Request(
            url, headers={"Accept": "image/jpeg"}, method="GET"
        )
        try:
            with self.opener(request, timeout=150) as response:
                image = response.read(MAX_IMAGE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            status = int(getattr(exc, "code", 0) or 0)
            if status in {402, 429}:
                raise RuntimeError(
                    "Free Pollinations image capacity or rate limit was reached; "
                    "no paid provider was contacted."
                ) from None
            raise RuntimeError(
                f"Free Pollinations image service failed (HTTP {status or 'unknown'}); "
                "no paid provider was contacted."
            ) from None
        except (TimeoutError, OSError):
            raise RuntimeError(
                "Free Pollinations image service could not be reached; no paid provider was contacted."
            ) from None
        if len(image) > MAX_IMAGE_BYTES:
            raise ValueError("Pollinations image exceeded the 25 MB image limit.")
        _validated_jpeg(image)
        return image, "Sana (Pollinations Free API Classic)"


    def execute(self, context: PluginExecutionContext, payload) -> dict:
        """Route image generation through free hosted providers, then an approved local renderer."""
        args = validate_image_request(dict(payload))
        context.check_cancelled()
        root = workspace_root(self.db_path, context.workspace_id)
        version_context = _resolve_version_context(root, args.get("version_of"))
        paint_root = root / "paint"
        if paint_root.is_symlink():
            raise ValueError("Workspace Paint folder cannot be a symbolic link.")
        paint_root.mkdir(parents=True, exist_ok=True)
        output_folder = paint_root / "ai-generated"
        if output_folder.is_symlink():
            raise ValueError("AI image output folder cannot be a symbolic link.")
        output_folder.mkdir(parents=True, exist_ok=True)
        resolved_folder = output_folder.resolve()
        try:
            resolved_folder.relative_to(paint_root.resolve())
        except ValueError as exc:
            raise ValueError("AI image output folder escaped the active workspace.") from exc
        target = resolved_folder / args["filename"]
        if (
            target.exists() or target.is_symlink()
            or target.with_name(target.name + ".provenance.json").exists()
            or target.with_name(target.name + ".provenance.json").is_symlink()
        ):
            raise FileExistsError("An image or its provenance record already exists in this workspace.")

        provider = "Qwen"
        runtime = "cloud"
        image_format = "PNG"
        output_target = target
        fallback_reason = None
        try:
            image, model = self._generate(args["prompt"])
            validator = _validated_png
        except (RuntimeError, ValueError):
            context.check_cancelled()
            # The second hosted route is also no-key and free, but is independently
            # rate-limited by the public service. It is never retried automatically.
            output_target = resolved_folder / (Path(args["filename"]).stem + ".jpg")
            if (
                output_target.exists() or output_target.is_symlink()
                or output_target.with_name(output_target.name + ".provenance.json").exists()
                or output_target.with_name(output_target.name + ".provenance.json").is_symlink()
            ):
                raise FileExistsError("A same-name JPEG or its provenance record already exists in this workspace.")
            image = None
            pollinations_error = "Free Pollinations image generation was unavailable."
            if output_target.exists() or output_target.is_symlink():
                pollinations_error = "A same-name JPEG already exists in this workspace."
            else:
                try:
                    image, model = self._generate_pollinations(args["prompt"])
                    provider = "Pollinations"
                    image_format = "JPEG"
                    fallback_reason = "qwen_unavailable"
                    validator = _validated_jpeg
                except (RuntimeError, ValueError) as exc:
                    pollinations_error = str(exc)
                    image = None
            if image is None:
                fallback = args.get("local_fallback")
                if fallback is None:
                    raise RuntimeError(
                        "Free Qwen and Pollinations generation were unavailable. "
                        + pollinations_error
                        + " no paid provider was contacted."
                    ) from None
                # This is a deterministic local renderer, not another hosted provider.
                # Its exact drawing specification is part of the approval-bound payload.
                local = render_workspace_illustration(root, fallback)
                context.check_cancelled()
                local_path = root / local["path"]
                local_bytes = local_path.read_bytes()
                if (
                    len(local_bytes) != local["bytes"]
                    or hashlib.sha256(local_bytes).hexdigest() != local["sha256"]
                    or local_bytes[:2] != b"BM"
                ):
                    local_path.unlink(missing_ok=True)
                    raise RuntimeError("Local Paint fallback failed workspace read-back verification.")
                try:
                    provenance = _write_provenance_manifest(
                        local_path, root, prompt=args["prompt"],
                        provider="SovereignOS Paint Renderer",
                        model="deterministic-vector-bmp", runtime="local",
                        image_format="BMP", width=local["width"], height=local["height"],
                        data=local_bytes, version_context=version_context,
                        fallback_reason="free_hosted_providers_unavailable",
                        cloud_processing_confirmed=True,
                    )
                except Exception:
                    local_path.unlink(missing_ok=True)
                    raise
                return {
                    "status": "created",
                    "provider": "SovereignOS Paint Renderer",
                    "model": "deterministic-vector-bmp",
                    "runtime": "local",
                    "path": local["path"],
                    "format": "BMP",
                    "width": local["width"],
                    "height": local["height"],
                    "bytes": local["bytes"],
                    "sha256": local["sha256"],
                    **provenance,
                    "created": True,
                    "read_back_verified": True,
                    "workspace_scoped": True,
                    "cloud_processing_confirmed": True,
                    "fallback_reason": "free_hosted_providers_unavailable",
                    "paid_provider_contacted": False,
                    "next_manual_editors": ["Microsoft Paint", "GIMP", "Krita"],
                }

        context.check_cancelled()
        width, height = validator(image)
        digest = hashlib.sha256(image).hexdigest()
        if output_target.exists() or output_target.is_symlink():
            raise FileExistsError("An image with that filename already exists in this workspace.")
        try:
            descriptor = os.open(output_target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(image)
                handle.flush()
                os.fsync(handle.fileno())
        except FileExistsError:
            raise FileExistsError(
                "An image with that filename already exists in this workspace."
            ) from None
        except OSError:
            output_target.unlink(missing_ok=True)
            raise
        read_back = output_target.read_bytes()
        if hashlib.sha256(read_back).hexdigest() != digest or read_back != image:
            output_target.unlink(missing_ok=True)
            raise RuntimeError("Generated image failed workspace read-back verification.")
        try:
            provenance = _write_provenance_manifest(
                output_target, root, prompt=args["prompt"], provider=provider,
                model=model, runtime=runtime, image_format=image_format,
                width=width, height=height, data=read_back,
                version_context=version_context, fallback_reason=fallback_reason,
            )
        except Exception:
            output_target.unlink(missing_ok=True)
            raise
        return {
            "status": "created",
            "provider": provider,
            "model": model,
            "runtime": runtime,
            "path": output_target.relative_to(root).as_posix(),
            "format": image_format,
            "width": width,
            "height": height,
            "bytes": len(read_back),
            "sha256": digest,
            **provenance,
            "created": True,
            "read_back_verified": True,
            "workspace_scoped": True,
            "cloud_processing_confirmed": True,
            "automatic_retry": False,
            "paid_provider_contacted": False,
            "fallback_reason": fallback_reason,
        }


class OpenAIImageGenerationAdapter(PluginAdapter):
    """Optional paid OpenAI Images API adapter; cloud-only and fail-closed."""

    provider_name = "OpenAI"
    execution_targets = frozenset({"cloud"})

    def __init__(self, db_path, environ=None, opener=None):
        self.db_path = Path(db_path)
        self.environ = os.environ if environ is None else environ
        self.opener = opener or urllib.request.build_opener(_NoRedirectHandler()).open

    def _generate(self, prompt: str) -> tuple[bytes, str]:
        if self.environ.get(
            "SOVEREIGN_OPENAI_IMAGE_GENERATION_ENABLED", ""
        ).casefold() not in {"1", "true", "yes", "on"}:
            raise PermissionError(
                "OpenAI image generation is disabled. Enable it explicitly in local provider settings."
            )
        api_key = self.environ.get("OPENAI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError(
                "OpenAI image generation is not configured: OPENAI_API_KEY is missing."
            )
        model = self.environ.get(
            "SOVEREIGN_OPENAI_IMAGE_MODEL", "gpt-image-2.5-flare"
        ).strip()
        if model not in _ALLOWED_MODELS:
            raise ValueError("Configured OpenAI image model is not in the supported allowlist.")
        try:
            timeout = float(self.environ.get(
                "SOVEREIGN_OPENAI_IMAGE_TIMEOUT_SECONDS", "90"
            ))
        except (TypeError, ValueError):
            timeout = 90.0
        timeout = max(10.0, min(timeout, 120.0))
        body = json.dumps({
            "model": model,
            "prompt": prompt,
            "size": "1024x1024",
            "n": 1,
            "output_format": "png",
        }, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            "https://api.openai.com/v1/images/generations",
            data=body,
            headers={
                "Authorization": "Bearer " + api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with self.opener(request, timeout=timeout) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            # Never include provider response bodies, headers, or credentials in logs/receipts.
            status = int(getattr(exc, "code", 0) or 0)
            if status in {401, 403}:
                raise RuntimeError(
                    "OpenAI rejected the configured image-generation credentials or organization access."
                ) from None
            if status == 429:
                raise RuntimeError(
                    "OpenAI image-generation quota or rate limit was reached; no automatic retry was made."
                ) from None
            raise RuntimeError(
                f"OpenAI image generation failed with HTTP status {status or 'unknown'}; no automatic retry was made."
            ) from None
        except (TimeoutError, OSError) as exc:
            raise RuntimeError(
                "OpenAI image generation could not complete due to a network or timeout failure; no automatic retry was made."
            ) from None
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ValueError("OpenAI image-generation response exceeded the response-size limit.")
        try:
            document = json.loads(raw.decode("utf-8"))
            encoded = document["data"][0]["b64_json"]
            if not isinstance(encoded, str) or not encoded:
                raise ValueError
            image = base64.b64decode(encoded, validate=True)
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, IndexError,
                TypeError, ValueError, binascii.Error):
            raise RuntimeError(
                "OpenAI returned no valid base64 image; no file was written."
            ) from None
        _validated_png(image)
        return image, model

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        args = validate_image_request(dict(payload))
        context.check_cancelled()

        # Resolve and reserve the workspace destination before any billable API call.
        root = workspace_root(self.db_path, context.workspace_id)
        version_context = _resolve_version_context(root, args.get("version_of"))
        paint_root = root / "paint"
        if paint_root.is_symlink():
            raise ValueError("Workspace Paint folder cannot be a symbolic link.")
        paint_root.mkdir(parents=True, exist_ok=True)
        folder = paint_root / "ai-generated"
        if folder.is_symlink():
            raise ValueError("AI image output folder cannot be a symbolic link.")
        folder.mkdir(parents=True, exist_ok=True)
        resolved_folder = folder.resolve()
        try:
            resolved_folder.relative_to(paint_root.resolve())
        except ValueError as exc:
            raise ValueError("AI image output folder escaped the active workspace.") from exc
        target = resolved_folder / args["filename"]
        if (
            target.exists() or target.is_symlink()
            or target.with_name(target.name + ".provenance.json").exists()
            or target.with_name(target.name + ".provenance.json").is_symlink()
        ):
            raise FileExistsError("An image or its provenance record already exists in this workspace.")

        image, model = self._generate(args["prompt"])
        context.check_cancelled()
        width, height = _validated_png(image)
        digest = hashlib.sha256(image).hexdigest()
        try:
            descriptor = os.open(
                target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
            )
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(image)
                handle.flush()
                os.fsync(handle.fileno())
        except FileExistsError:
            raise FileExistsError(
                "An image with that filename already exists in this workspace."
            ) from None
        except OSError:
            target.unlink(missing_ok=True)
            raise
        try:
            read_back = target.read_bytes()
        except OSError:
            target.unlink(missing_ok=True)
            raise RuntimeError("Generated image could not be read back for verification.") from None
        if (
            hashlib.sha256(read_back).hexdigest() != digest
            or read_back != image
        ):
            target.unlink(missing_ok=True)
            raise RuntimeError("Generated image failed workspace read-back verification.")
        try:
            provenance = _write_provenance_manifest(
                target, root, prompt=args["prompt"], provider=self.provider_name,
                model=model, runtime="cloud", image_format="PNG",
                width=width, height=height, data=read_back,
                version_context=version_context,
            )
        except Exception:
            target.unlink(missing_ok=True)
            raise
        return {
            "status": "created",
            "provider": self.provider_name,
            "model": model,
            "runtime": "cloud",
            "path": target.relative_to(root).as_posix(),
            "format": "PNG",
            "width": width,
            "height": height,
            "bytes": len(read_back),
            "sha256": digest,
            **provenance,
            "created": True,
            "read_back_verified": True,
            "workspace_scoped": True,
            "cloud_processing_confirmed": True,
            "automatic_retry": False,
        }
