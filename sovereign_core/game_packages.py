"""Fail-closed inspection of SovereignOS game package archives.

Inspection never extracts or executes game code. It verifies the detached receipt,
manifest, declared asset hashes and archive layout before a later installer is
allowed to stage anything into the application-owned games directory.
"""
from __future__ import annotations

import hashlib
import json
import re
import stat
import zipfile
from pathlib import Path, PurePosixPath


MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_RECEIPT_BYTES = 64 * 1024
MAX_FILE_BYTES = 256 * 1024 * 1024
MAX_TOTAL_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024
MAX_FILES = 10_000
MAX_COMPRESSION_RATIO = 250
HASH_RE = re.compile(r"^[a-f0-9]{64}$")
GAME_ID_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{2,79}$")
VERSION_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-[0-9A-Za-z.-]+)?$")
PATH_RE = re.compile(r"^(?!/)(?!.*(?:^|/)\.\.(?:/|$))[A-Za-z0-9._/-]+$")

CATEGORIES = {
    "racing", "adventure", "action", "arcade", "cards", "mind-puzzle",
    "educational", "business-strategy", "sports", "family-social",
    "simulation", "creative",
}
ENGINES = {"phaser", "babylonjs", "threejs", "godot-web", "custom-web", "emscripten-sdl2"}
RENDERING = {"2d-canvas", "webgl1-compat", "webgl2", "webgpu-with-webgl2-fallback", "native"}
PLATFORMS = {"windows", "web", "android"}
GRAPHICS = {"low", "medium", "balanced", "high", "ultra"}
PERMISSIONS = {
    "network_optional", "camera", "microphone", "location", "notifications",
    "motion_sensors", "nearby_devices",
}
SAVE_STRATEGIES = {"indexeddb", "native-app-data", "serverless-local"}
TOP_LEVEL_KEYS = {
    "manifest_version", "game_id", "version", "name", "category", "tags",
    "description", "publisher", "entrypoint", "engine", "platforms",
    "minimum_hardware", "graphics_profiles", "assets", "save", "input",
    "permissions", "network", "licence",
}


class GamePackageError(ValueError):
    """A game package failed structural, integrity or safety inspection."""


def _fail(message: str) -> None:
    raise GamePackageError(message)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _fail(f"JSON contains a duplicate field: {key}.")
        result[key] = value
    return result


def _reject_constant(value):
    _fail(f"JSON contains a non-standard numeric constant: {value}.")


def _object(value, label: str, allowed: set[str], required: set[str]) -> dict:
    if not isinstance(value, dict):
        _fail(f"{label} must be an object.")
    unknown = set(value) - allowed
    missing = required - set(value)
    if unknown:
        _fail(f"{label} contains unsupported fields: {', '.join(sorted(unknown))}.")
    if missing:
        _fail(f"{label} is missing required fields: {', '.join(sorted(missing))}.")
    return value


def _text(value, label: str, minimum: int = 1, maximum: int = 1000) -> str:
    if not isinstance(value, str) or not minimum <= len(value) <= maximum:
        _fail(f"{label} must be text between {minimum} and {maximum} characters.")
    if "\x00" in value or "\r" in value or "\n" in value:
        _fail(f"{label} contains invalid control characters.")
    return value


def _integer(value, label: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        _fail(f"{label} must be an integer between {minimum} and {maximum}.")
    return value


def _boolean(value, label: str) -> bool:
    if not isinstance(value, bool):
        _fail(f"{label} must be a boolean.")
    return value


def _enum(value, label: str, allowed: set[str]) -> str:
    if not isinstance(value, str) or value not in allowed:
        _fail(f"{label} is not supported.")
    return value


def _string_list(value, label: str, allowed: set[str] | None = None,
                 minimum: int = 0, maximum: int = 20) -> list[str]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        _fail(f"{label} must contain between {minimum} and {maximum} entries.")
    if any(not isinstance(item, str) for item in value):
        _fail(f"{label} entries must be text.")
    if len(set(value)) != len(value):
        _fail(f"{label} entries must be unique.")
    if allowed is not None and any(item not in allowed for item in value):
        _fail(f"{label} contains an unsupported value.")
    return value


def _safe_relative_path(value, label: str) -> str:
    path = _text(value, label, 1, 240)
    if not PATH_RE.fullmatch(path) or "\\" in path or ":" in path:
        _fail(f"{label} must be a safe, relative package path.")
    parts = path.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        _fail(f"{label} contains an unsafe path component.")
    if str(PurePosixPath(path)) != path:
        _fail(f"{label} is not in canonical POSIX path form.")
    return path


def _validate_manifest(manifest: dict) -> dict:
    m = _object(manifest, "manifest", TOP_LEVEL_KEYS, TOP_LEVEL_KEYS - {"tags"})
    if m["manifest_version"] != 1:
        _fail("Unsupported game manifest version.")
    game_id = _text(m["game_id"], "game_id", 3, 80)
    if not GAME_ID_RE.fullmatch(game_id):
        _fail("game_id is not a stable lowercase identifier.")
    version = _text(m["version"], "version", 5, 80)
    if not VERSION_RE.fullmatch(version):
        _fail("version must use semantic versioning.")
    _text(m["name"], "name", 1, 80)
    _enum(m["category"], "category", CATEGORIES)
    _text(m["description"], "description", 20, 1000)

    publisher = _object(m["publisher"], "publisher",
                        {"name", "contact", "website"}, {"name", "contact"})
    _text(publisher["name"], "publisher.name", 1, 120)
    _text(publisher["contact"], "publisher.contact", 0, 200)
    if "website" in publisher:
        _text(publisher["website"], "publisher.website", 8, 2048)

    entrypoint = _safe_relative_path(m["entrypoint"], "entrypoint")
    if not entrypoint.lower().endswith((".html", ".js", ".mjs")):
        _fail("entrypoint must be an HTML or JavaScript file.")

    engine = _object(m["engine"], "engine", {"name", "version", "rendering"},
                     {"name", "version", "rendering"})
    _enum(engine["name"], "engine.name", ENGINES)
    _text(engine["version"], "engine.version", 1, 40)
    _enum(engine["rendering"], "engine.rendering", RENDERING)
    platforms = _string_list(m["platforms"], "platforms", PLATFORMS, 1, 3)

    hardware = _object(m["minimum_hardware"], "minimum_hardware",
                       {"ram_mb", "cpu_class", "graphics", "storage_mb"},
                       {"ram_mb", "cpu_class", "graphics"})
    _integer(hardware["ram_mb"], "minimum_hardware.ram_mb", 512, 131072)
    _enum(hardware["cpu_class"], "minimum_hardware.cpu_class",
          {"entry", "mainstream", "performance"})
    _enum(hardware["graphics"], "minimum_hardware.graphics",
          {"software-2d", "webgl1-basic", "webgl2-basic", "webgl2-capable", "modern-gpu"})
    if "storage_mb" in hardware:
        _integer(hardware["storage_mb"], "minimum_hardware.storage_mb", 1, 512000)

    _string_list(m["graphics_profiles"], "graphics_profiles", GRAPHICS, 1, 4)
    assets = m["assets"]
    if not isinstance(assets, list) or not 1 <= len(assets) <= MAX_FILES:
        _fail("assets must contain between 1 and 10,000 entries.")
    asset_paths = set()
    for index, asset in enumerate(assets):
        item = _object(asset, f"assets[{index}]",
                       {"path", "sha256", "licence", "origin", "attribution"},
                       {"path", "sha256", "licence", "origin"})
        path = _safe_relative_path(item["path"], f"assets[{index}].path")
        folded = path.casefold()
        if folded in asset_paths:
            _fail("Asset paths must be unique on case-insensitive Windows filesystems.")
        asset_paths.add(folded)
        if not isinstance(item["sha256"], str) or not HASH_RE.fullmatch(item["sha256"]):
            _fail(f"assets[{index}].sha256 must be a lowercase SHA-256 digest.")
        _text(item["licence"], f"assets[{index}].licence", 1, 120)
        _text(item["origin"], f"assets[{index}].origin", 1, 500)
        if "attribution" in item:
            _text(item["attribution"], f"assets[{index}].attribution", 0, 1000)
    if entrypoint.casefold() not in asset_paths:
        _fail("entrypoint must be declared in assets.")

    save = _object(m["save"], "save",
                   {"schema_version", "strategy", "migration_supported", "max_bytes"},
                   {"schema_version", "strategy", "migration_supported"})
    _integer(save["schema_version"], "save.schema_version", 1, 2**31 - 1)
    _enum(save["strategy"], "save.strategy", SAVE_STRATEGIES)
    _boolean(save["migration_supported"], "save.migration_supported")
    if "max_bytes" in save:
        _integer(save["max_bytes"], "save.max_bytes", 1024, 104857600)

    inputs = _object(m["input"], "input",
                     {"keyboard", "touch", "gamepad", "remappable"},
                     {"keyboard", "touch", "gamepad"})
    for key, value in inputs.items():
        _boolean(value, f"input.{key}")
    permissions = _string_list(m["permissions"], "permissions", PERMISSIONS, 0, len(PERMISSIONS))

    network = _object(m["network"], "network", {"mode", "hosts"}, {"mode", "hosts"})
    mode = _enum(network["mode"], "network.mode", {"offline_only", "optional_online"})
    hosts = network["hosts"]
    if (not isinstance(hosts, list) or len(hosts) > 20
            or any(not isinstance(host, str) for host in hosts)
            or len(set(hosts)) != len(hosts)):
        _fail("network.hosts must be a unique list of at most 20 hostnames.")
    host_re = re.compile(r"^(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$")
    if any(not isinstance(host, str) or not host_re.fullmatch(host) for host in hosts):
        _fail("network.hosts contains an invalid hostname.")
    if mode == "offline_only" and (hosts or "network_optional" in permissions):
        _fail("offline_only packages cannot declare network hosts or network permission.")
    if mode == "optional_online" and (not hosts or "network_optional" not in permissions):
        _fail("optional_online packages must declare hosts and network_optional permission.")

    licence = _object(m["licence"], "licence",
                      {"name", "text_file", "commercial_use"},
                      {"name", "text_file"})
    _text(licence["name"], "licence.name", 1, 120)
    licence_path = _safe_relative_path(licence["text_file"], "licence.text_file")
    if licence_path.casefold() not in asset_paths:
        _fail("licence.text_file must be declared as a hashed asset.")
    if "commercial_use" in licence:
        _boolean(licence["commercial_use"], "licence.commercial_use")
    if "tags" in m:
        tags = _string_list(m["tags"], "tags", None, 0, 12)
        if any(len(tag) > 24 for tag in tags):
            _fail("tags must be at most 24 characters each.")
    return m


def _safe_archive_info(info: zipfile.ZipInfo) -> tuple[str, bool]:
    name = info.filename
    if not isinstance(name, str) or not name or "\x00" in name:
        _fail("Archive contains an invalid path.")
    is_dir = info.is_dir()
    raw = name[:-1] if is_dir and name.endswith("/") else name
    path = _safe_relative_path(raw, "archive entry")
    mode = (info.external_attr >> 16) & 0xFFFF
    kind = stat.S_IFMT(mode)
    if kind == stat.S_IFLNK:
        _fail("Archive symlinks are not allowed.")
    if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
        _fail("Archive contains a special filesystem entry.")
    if info.flag_bits & 0x1:
        _fail("Encrypted ZIP entries are not supported.")
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        _fail("Only stored and deflated ZIP entries are supported.")
    if info.file_size < 0 or info.file_size > MAX_FILE_BYTES:
        _fail("Archive contains an oversized file.")
    if info.compress_size < 0:
        _fail("Archive contains an invalid compressed size.")
    if info.file_size and info.file_size / max(1, info.compress_size) > MAX_COMPRESSION_RATIO:
        _fail("Archive contains an excessive compression ratio.")
    if is_dir and info.file_size != 0:
        _fail("Directory entries cannot contain file data.")
    return path, is_dir


def _digest_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_game_package(archive_path: str | Path,
                         receipt_path: str | Path) -> dict:
    """Verify a game archive and detached receipt without extracting or executing it.

    Unsigned packages are returned as review-required. This function deliberately
    does not install, grant permissions, verify publisher signatures or launch code.
    """
    archive = Path(archive_path).expanduser()
    receipt_file = Path(receipt_path).expanduser()
    for candidate, label in ((archive, "archive"), (receipt_file, "receipt")):
        try:
            metadata = candidate.lstat()
        except OSError as exc:
            raise GamePackageError(f"Game {label} file is not accessible.") from exc
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        if (stat.S_ISLNK(metadata.st_mode)
                or bool(getattr(metadata, "st_file_attributes", 0) & reparse_flag)
                or not stat.S_ISREG(metadata.st_mode)):
            _fail(f"Game {label} must be a regular file, not a link or special file.")
    archive_size = archive.stat().st_size
    if not 1 <= archive_size <= MAX_ARCHIVE_BYTES:
        _fail("Game archive size is outside the allowed limit.")
    receipt_size = receipt_file.stat().st_size
    if not 1 <= receipt_size <= MAX_RECEIPT_BYTES:
        _fail("Detached receipt size is outside the allowed limit.")

    try:
        receipt = json.loads(receipt_file.read_text(encoding="utf-8"), object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise GamePackageError("Detached package receipt is not valid UTF-8 JSON.") from exc
    receipt = _object(
        receipt, "receipt",
        {"receipt_version", "game_id", "version", "manifest_sha256",
         "archive_sha256", "package_size_bytes", "signature_status", "signer",
         "signature_file"},
        {"receipt_version", "game_id", "version", "manifest_sha256",
         "archive_sha256", "package_size_bytes", "signature_status"},
    )
    if receipt["receipt_version"] != 1:
        _fail("Unsupported game package receipt version.")
    receipt_game_id = _text(receipt["game_id"], "receipt.game_id", 3, 80)
    receipt_version = _text(receipt["version"], "receipt.version", 5, 80)
    if not GAME_ID_RE.fullmatch(receipt_game_id):
        _fail("Receipt game_id is invalid.")
    if not VERSION_RE.fullmatch(receipt_version):
        _fail("Receipt version is invalid.")
    if (not isinstance(receipt["manifest_sha256"], str)
            or not HASH_RE.fullmatch(receipt["manifest_sha256"])):
        _fail("Receipt manifest_sha256 is invalid.")
    if (not isinstance(receipt["archive_sha256"], str)
            or not HASH_RE.fullmatch(receipt["archive_sha256"])):
        _fail("Receipt archive_sha256 is invalid.")
    _integer(receipt["package_size_bytes"], "receipt.package_size_bytes", 1, 2**31)
    signature_status = _enum(
        receipt["signature_status"], "receipt.signature_status",
        {"signed", "unsigned-review-required"},
    )
    if signature_status == "signed":
        if "signer" not in receipt or "signature_file" not in receipt:
            _fail("Signed receipts must declare signer and detached signature file.")
        _text(receipt["signer"], "receipt.signer", 1, 200)
        _safe_relative_path(receipt["signature_file"], "receipt.signature_file")
        _fail("Publisher signature verification is not configured; signed package rejected.")
    if "signer" in receipt or "signature_file" in receipt:
        _fail("Unsigned review-required receipts cannot declare signer fields.")

    if receipt["package_size_bytes"] != archive_size:
        _fail("Archive byte size does not match the detached receipt.")
    archive_digest = _digest_file(archive)
    if archive_digest != receipt["archive_sha256"]:
        _fail("Archive SHA-256 does not match the detached receipt.")

    try:
        with zipfile.ZipFile(archive, "r") as bundle:
            infos = bundle.infolist()
            if len(infos) > MAX_FILES:
                _fail("Archive contains too many entries.")
            names: dict[str, zipfile.ZipInfo] = {}
            folded_names = set()
            total_uncompressed = 0
            for info in infos:
                path, is_dir = _safe_archive_info(info)
                folded = path.casefold()
                if folded in folded_names:
                    _fail("Archive contains duplicate paths on a case-insensitive filesystem.")
                folded_names.add(folded)
                if not is_dir:
                    names[path] = info
                    total_uncompressed += info.file_size
                    if total_uncompressed > MAX_TOTAL_UNCOMPRESSED_BYTES:
                        _fail("Archive expands beyond the total uncompressed size limit.")

            manifest_info = names.get("game.manifest.json")
            if manifest_info is None:
                _fail("Archive is missing game.manifest.json.")
            if manifest_info.file_size > MAX_MANIFEST_BYTES:
                _fail("Game manifest exceeds the size limit.")
            manifest_bytes = bundle.read(manifest_info)
            manifest_digest = hashlib.sha256(manifest_bytes).hexdigest()
            if manifest_digest != receipt["manifest_sha256"]:
                _fail("Manifest SHA-256 does not match the detached receipt.")
            try:
                manifest = json.loads(manifest_bytes.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_reject_constant)
            except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
                raise GamePackageError("Game manifest is not valid UTF-8 JSON.") from exc
            manifest = _validate_manifest(manifest)
            if manifest["game_id"] != receipt["game_id"] or manifest["version"] != receipt["version"]:
                _fail("Receipt game identity/version does not match the manifest.")

            declared: dict[str, str] = {}
            for asset in manifest["assets"]:
                path = asset["path"]
                declared[path] = asset["sha256"]
            declared_folded = {path.casefold(): path for path in declared}
            actual_folded = {path.casefold(): path for path in names if path != "game.manifest.json"}
            if set(declared_folded) != set(actual_folded):
                _fail("Archive files must exactly match the manifest's declared asset list.")
            for folded_path, declared_path in declared_folded.items():
                actual_path = actual_folded[folded_path]
                if actual_path != declared_path:
                    _fail(f"Asset path casing does not match the archive: {declared_path}")
                info = names[actual_path]
                digest = hashlib.sha256()
                with bundle.open(info, "r") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                if digest.hexdigest() != declared[declared_path]:
                    _fail(f"Asset SHA-256 mismatch: {declared_path}")
    except zipfile.BadZipFile as exc:
        raise GamePackageError("Game archive is not a valid ZIP package.") from exc
    except OSError as exc:
        raise GamePackageError("Game package could not be read safely.") from exc

    return {
        "game_id": manifest["game_id"],
        "version": manifest["version"],
        "name": manifest["name"],
        "category": manifest["category"],
        "entrypoint": manifest["entrypoint"],
        "engine": manifest["engine"]["name"],
        "platforms": list(manifest["platforms"]),
        "package_size_bytes": archive_size,
        "archive_sha256": archive_digest,
        "manifest_sha256": manifest_digest,
        "assets_verified": len(manifest["assets"]),
        "signature_status": signature_status,
        "review_required": True,
        "installable": False,
    }
