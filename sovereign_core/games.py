"""Safe local installation and serving for offline SovereignOS game packages.

Game packages are static web assets only. This module never executes package
code as a native process; each installed game is served on its own loopback
origin so its browser storage is isolated from the SovereignOS API origin.
"""
from __future__ import annotations

from datetime import datetime, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from typing import Any
from uuid import uuid4
from io import BytesIO
import hashlib
import hmac
import json
import os
import re
import shutil
import stat
import threading
import zipfile


MAX_PACKAGE_BYTES = 256 * 1024 * 1024
MAX_PACKAGE_FILES = 2000
MAX_UNPACKED_BYTES = 512 * 1024 * 1024
_GAME_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{2,79}$")
_VERSION = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?$")


class GamePackageError(ValueError):
    """A rejected or unavailable game package with a safe HTTP status."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_archive_path(name: str) -> PurePosixPath:
    if not isinstance(name, str) or not name or "\\" in name or "\x00" in name:
        raise GamePackageError("The game package contains an unsafe file path.")
    raw_parts = name.split("/")
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    if len(name) > 240 or any(
        part in {"", ".", ".."} or part.endswith((" ", "."))
        or part.split(".", 1)[0].upper() in reserved
        for part in raw_parts
    ):
        raise GamePackageError("The game package contains an unsafe or Windows-incompatible file path.")
    path = PurePosixPath(name)
    if path.is_absolute() or ":" in raw_parts[0]:
        raise GamePackageError("The game package contains an absolute or drive-qualified path.")
    return path


class _LocalGameHandler(SimpleHTTPRequestHandler):
    """Static-only handler with path confinement and a restrictive offline CSP."""

    def __init__(self, *args, directory: str, **kwargs):
        self._root = Path(directory).resolve()
        super().__init__(*args, directory=str(self._root), **kwargs)

    def translate_path(self, path: str) -> str:
        candidate = Path(super().translate_path(path)).resolve()
        if not candidate.is_relative_to(self._root):
            return str(self._root / "__blocked__")
        return str(candidate)

    def list_directory(self, path: str):
        self.send_error(403, "Directory listing is disabled.")
        return None

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=(), serial=(), bluetooth=(), display-capture=()")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self' data: blob:; "
            "script-src 'self' 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; media-src 'self' data: blob:; "
            "connect-src 'self'; worker-src 'self' blob:; font-src 'self' data:; "
            "object-src 'none'; form-action 'self'; "
            "frame-ancestors http://127.0.0.1:* http://localhost:*; base-uri 'self'",
        )
        super().end_headers()

    def log_message(self, format: str, *args):
        # Do not write game requests or user activity into the main API log.
        return


class GamesService:
    """Install, list, launch and stop verified offline web-game packages."""

    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._registry_path = self.root / "registry.json"
        self._lock = threading.RLock()
        self._servers: dict[str, dict[str, Any]] = {}
        self._registry = self._load_registry()

    def _load_registry(self) -> dict[str, dict[str, Any]]:
        if not self._registry_path.is_file():
            return {}
        try:
            data = json.loads(self._registry_path.read_text(encoding="utf-8"))
            games = data.get("games", {}) if isinstance(data, dict) else {}
            return games if isinstance(games, dict) else {}
        except (OSError, ValueError, TypeError):
            # A corrupt registry is not silently overwritten or treated as empty.
            raise GamePackageError("The local game registry is unreadable; repair it before installing games.", 500)

    def _save_registry(self) -> None:
        payload = json.dumps(
            {"registry_version": 1, "games": self._registry},
            ensure_ascii=False, sort_keys=True, indent=2,
        ) + "\n"
        temporary = self.root / (".registry-" + uuid4().hex + ".tmp")
        temporary.write_text(payload, encoding="utf-8")
        os.replace(temporary, self._registry_path)

    def _record_directory(self, record: dict[str, Any]) -> Path:
        relative = Path(str(record.get("path", "")))
        if relative.is_absolute() or ".." in relative.parts:
            raise GamePackageError("The installed game registry contains an unsafe path.", 500)
        directory = (self.root / relative).resolve()
        if not directory.is_relative_to(self.root):
            raise GamePackageError("The installed game path escapes the local game library.", 500)
        return directory

    def _summary(self, game_id: str, record: dict[str, Any]) -> dict[str, Any]:
        directory = self._record_directory(record)
        manifest_path = directory / "game.manifest.json"
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            entrypoint = _safe_archive_path(manifest["entrypoint"])
            available = (directory.joinpath(*entrypoint.parts)).is_file()
        except (OSError, ValueError, KeyError, TypeError):
            manifest = {}
            available = False
        server = self._servers.get(game_id)
        running = bool(server and server["thread"].is_alive())
        return {
            "game_id": game_id,
            "name": str(manifest.get("name") or record.get("name") or game_id),
            "version": str(manifest.get("version") or record.get("version") or ""),
            "description": str(manifest.get("description") or ""),
            "category": str(manifest.get("category") or "arcade"),
            "tags": manifest.get("tags", []) if isinstance(manifest.get("tags"), list) else [],
            "entrypoint": str(manifest.get("entrypoint") or ""),
            "engine": manifest.get("engine", {}),
            "minimum_hardware": manifest.get("minimum_hardware", {}),
            "graphics_profiles": manifest.get("graphics_profiles", []),
            "input": manifest.get("input", {}),
            "licence": manifest.get("licence", {}),
            "installed_at": record.get("installed_at"),
            "package_sha256": record.get("package_sha256"),
            "available": available,
            "running": running,
            "url": (
                "http://127.0.0.1:" + str(server["port"]) + "/"
                + "/".join(entrypoint.parts)
            ) if running and available else None,
        }

    def list_games(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                self._summary(game_id, record)
                for game_id, record in sorted(self._registry.items())
                if isinstance(record, dict)
            ]

    def install_package(self, filename: str, package: bytes) -> dict[str, Any]:
        if not isinstance(filename, str) or Path(filename).name != filename:
            raise GamePackageError("Choose a local .sogame.zip package file.")
        if not filename.lower().endswith(".sogame.zip"):
            raise GamePackageError("Only .sogame.zip offline game packages are supported.")
        if not isinstance(package, (bytes, bytearray)) or not package:
            raise GamePackageError("The selected game package is empty.")
        if len(package) > MAX_PACKAGE_BYTES:
            raise GamePackageError("The game package exceeds the 256 MB installation limit.", 413)

        try:
            archive = zipfile.ZipFile(BytesIO(package), "r")
        except (zipfile.BadZipFile, OSError):
            raise GamePackageError("The selected file is not a valid game package ZIP.")

        with archive:
            infos = archive.infolist()
            if len(infos) > MAX_PACKAGE_FILES:
                raise GamePackageError("The game package contains too many files.")
            file_infos: dict[str, zipfile.ZipInfo] = {}
            total_unpacked = 0
            for info in infos:
                if info.is_dir():
                    continue
                path = _safe_archive_path(info.filename)
                normalized = path.as_posix()
                if normalized in file_infos:
                    raise GamePackageError("The game package contains duplicate file paths.")
                if info.flag_bits & 0x1:
                    raise GamePackageError("Encrypted game packages are not supported.")
                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode):
                    raise GamePackageError("Symbolic links are not allowed in game packages.")
                if info.file_size < 0 or info.file_size > MAX_UNPACKED_BYTES:
                    raise GamePackageError("A game package file exceeds the unpacked size limit.")
                total_unpacked += info.file_size
                if total_unpacked > MAX_UNPACKED_BYTES:
                    raise GamePackageError("The game package exceeds the 512 MB unpacked size limit.")
                file_infos[normalized] = info

            if "game.manifest.json" not in file_infos:
                raise GamePackageError("The game package is missing game.manifest.json.")
            if file_infos["game.manifest.json"].file_size > 2 * 1024 * 1024:
                raise GamePackageError("The game package manifest exceeds the 2 MB limit.")
            try:
                manifest_bytes = archive.read(file_infos["game.manifest.json"])
                manifest = json.loads(manifest_bytes.decode("utf-8"))
            except (OSError, UnicodeError, ValueError, TypeError, zipfile.BadZipFile, RuntimeError):
                raise GamePackageError("The game package manifest is not valid UTF-8 JSON.")

            if not isinstance(manifest, dict) or manifest.get("manifest_version") != 1:
                raise GamePackageError("This game package manifest version is not supported.")
            game_id = manifest.get("game_id")
            version = manifest.get("version")
            if not isinstance(game_id, str) or not _GAME_ID.fullmatch(game_id):
                raise GamePackageError("The game package has an invalid game identifier.")
            if not isinstance(version, str) or not _VERSION.fullmatch(version):
                raise GamePackageError("The game package has an invalid version.")
            platforms = manifest.get("platforms")
            if not isinstance(platforms, list) or "web" not in platforms:
                raise GamePackageError("This package does not contain a supported SovereignOS web build.")
            permissions = manifest.get("permissions", [])
            network = manifest.get("network", {})
            if permissions not in ([], None):
                raise GamePackageError("Game packages requesting system permissions cannot be installed.")
            if not isinstance(network, dict) or network.get("mode") != "offline_only" or network.get("hosts") not in ([], None):
                raise GamePackageError("Only offline-only game packages are allowed in SovereignOS.")
            entrypoint = manifest.get("entrypoint")
            entry_path = _safe_archive_path(entrypoint)
            if entry_path.suffix.lower() not in {".html", ".htm"} or entry_path.as_posix() not in file_infos:
                raise GamePackageError("The game package entrypoint is missing or is not an HTML file.")

            assets = manifest.get("assets")
            if not isinstance(assets, list):
                raise GamePackageError("The game package is missing its asset integrity records.")
            expected_asset_paths: set[str] = set()
            for asset in assets:
                if not isinstance(asset, dict):
                    raise GamePackageError("The game package contains an invalid asset integrity record.")
                asset_path = _safe_archive_path(asset.get("path")).as_posix()
                digest = asset.get("sha256")
                if asset_path == "game.manifest.json" or asset_path not in file_infos:
                    raise GamePackageError("The game package asset list does not match its contents.")
                if asset_path in expected_asset_paths or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                    raise GamePackageError("The game package contains an invalid or duplicate asset hash.")
                expected_asset_paths.add(asset_path)
                try:
                    data = archive.read(file_infos[asset_path])
                except (OSError, zipfile.BadZipFile, RuntimeError):
                    raise GamePackageError("A game package asset could not be read: " + asset_path)
                if not hmac.compare_digest(_sha256(data), digest):
                    raise GamePackageError("A game package asset failed SHA-256 verification: " + asset_path)
            actual_asset_paths = set(file_infos) - {"game.manifest.json"}
            if expected_asset_paths != actual_asset_paths:
                raise GamePackageError("The game package asset list does not exactly match its contents.")

            if not isinstance(manifest.get("name"), str) or not manifest["name"].strip():
                raise GamePackageError("The game package name is missing.")
            if len(manifest["name"]) > 80 or len(str(manifest.get("description", ""))) > 600:
                raise GamePackageError("The game package metadata exceeds the supported length.")

            package_sha = _sha256(bytes(package))
            target = self.root / game_id / version
            with self._lock:
                if game_id in self._registry and self._registry[game_id].get("version") == version:
                    raise GamePackageError("This game version is already installed.", 409)
                if target.exists():
                    raise GamePackageError("This game version already exists on disk.", 409)

                staging = self.root / (".install-" + uuid4().hex)
                staging.mkdir(parents=True, exist_ok=False)
                try:
                    for path_text, info in file_infos.items():
                        path = _safe_archive_path(path_text)
                        destination = staging.joinpath(*path.parts)
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        try:
                            destination.write_bytes(archive.read(info))
                        except (OSError, zipfile.BadZipFile, RuntimeError):
                            raise GamePackageError("A game package asset could not be extracted: " + path_text)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    staging.rename(target)
                    previous = self._registry.get(game_id)
                    self._registry[game_id] = {
                        "name": manifest["name"],
                        "version": version,
                        "path": (Path(game_id) / version).as_posix(),
                        "installed_at": datetime.now(timezone.utc).isoformat(),
                        "package_sha256": package_sha,
                        "previous_version": previous.get("version") if isinstance(previous, dict) else None,
                    }
                    try:
                        self._save_registry()
                    except Exception:
                        self._registry.pop(game_id, None)
                        if isinstance(previous, dict):
                            self._registry[game_id] = previous
                        shutil.rmtree(target, ignore_errors=True)
                        raise
                finally:
                    if staging.exists():
                        shutil.rmtree(staging, ignore_errors=True)

        return self.get_game(game_id)

    def get_game(self, game_id: str) -> dict[str, Any]:
        if not isinstance(game_id, str) or not _GAME_ID.fullmatch(game_id):
            raise GamePackageError("Invalid game identifier.")
        with self._lock:
            record = self._registry.get(game_id)
            if not isinstance(record, dict):
                raise GamePackageError("Game is not installed.", 404)
            return self._summary(game_id, record)

    def _preferred_port(self, game_id: str) -> int:
        digest = hashlib.sha256(game_id.encode("utf-8")).hexdigest()
        return 18000 + (int(digest[:8], 16) % 10000)

    def launch(self, game_id: str) -> dict[str, Any]:
        if not isinstance(game_id, str) or not _GAME_ID.fullmatch(game_id):
            raise GamePackageError("Invalid game identifier.")
        with self._lock:
            record = self._registry.get(game_id)
            if not isinstance(record, dict):
                raise GamePackageError("Game is not installed.", 404)
            directory = self._record_directory(record)
            manifest_path = directory / "game.manifest.json"
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                entrypoint = _safe_archive_path(manifest["entrypoint"])
            except (OSError, ValueError, KeyError, TypeError):
                raise GamePackageError("The installed game manifest is missing or invalid.", 500)
            if not directory.joinpath(*entrypoint.parts).is_file():
                raise GamePackageError("The installed game entrypoint is missing.", 500)

            existing = self._servers.get(game_id)
            if existing and existing["thread"].is_alive():
                return {
                    "game_id": game_id,
                    "name": manifest["name"],
                    "url": "http://127.0.0.1:" + str(existing["port"]) + "/" + "/".join(entrypoint.parts),
                    "status": "running",
                }
            if existing:
                existing["server"].server_close()
                self._servers.pop(game_id, None)

            try:
                preferred = int(record.get("port") or self._preferred_port(game_id))
            except (TypeError, ValueError):
                preferred = self._preferred_port(game_id)
            if not 18000 <= preferred < 28000:
                preferred = self._preferred_port(game_id)
            server = None
            port = preferred
            for offset in range(100):
                candidate = 18000 + ((preferred - 18000 + offset) % 10000)
                try:
                    handler = partial(_LocalGameHandler, directory=str(directory))
                    server = ThreadingHTTPServer(("127.0.0.1", candidate), handler)
                    port = candidate
                    break
                except OSError:
                    continue
            if server is None:
                raise GamePackageError("No safe local port is available for this game.", 503)

            server.daemon_threads = True
            thread = threading.Thread(
                target=server.serve_forever,
                name="SovereignOS-Game-" + game_id,
                daemon=True,
            )
            self._servers[game_id] = {"server": server, "thread": thread, "port": port}
            record["port"] = port
            try:
                self._save_registry()
            except Exception:
                self._servers.pop(game_id, None)
                server.server_close()
                raise
            thread.start()
            return {
                "game_id": game_id,
                "name": manifest["name"],
                "url": "http://127.0.0.1:" + str(port) + "/" + "/".join(entrypoint.parts),
                "status": "running",
            }

    def stop(self, game_id: str) -> dict[str, Any]:
        with self._lock:
            if not isinstance(game_id, str) or not _GAME_ID.fullmatch(game_id):
                raise GamePackageError("Invalid game identifier.")
            running = self._servers.pop(game_id, None)
        if running:
            running["server"].shutdown()
            running["server"].server_close()
            running["thread"].join(timeout=3)
        return {"game_id": game_id, "status": "stopped"}

    def shutdown(self) -> None:
        with self._lock:
            game_ids = list(self._servers)
        for game_id in game_ids:
            self.stop(game_id)
