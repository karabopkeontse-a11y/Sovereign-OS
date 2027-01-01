"""Safe local installation and serving for offline SovereignOS game packages.

Packages are first inspected by the shared detached-receipt contract. Only
static web assets are installed and served; package code is never executed as
a native process.
"""
from __future__ import annotations

from datetime import datetime, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from typing import Any
from uuid import uuid4
import hashlib
import hmac
import json
import os
import shutil
import stat
import threading
import zipfile

from .game_packages import GAME_ID_RE, GamePackageError, inspect_game_package


class GamesServiceError(GamePackageError):
    """A runtime/install error with a safe HTTP status."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_archive_path(name: str) -> PurePosixPath:
    if not isinstance(name, str) or not name or "\\" in name or "\x00" in name:
        raise GamesServiceError("The game package contains an unsafe file path.")
    raw_parts = name.split("/")
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    if len(name) > 240 or any(
        part in {"", ".", ".."} or part.endswith((" ", "."))
        or part.split(".", 1)[0].upper() in reserved
        for part in raw_parts
    ):
        raise GamesServiceError("The game package contains an unsafe or Windows-incompatible file path.")
    path = PurePosixPath(name)
    if path.is_absolute() or ":" in raw_parts[0]:
        raise GamesServiceError("The game package contains an absolute or drive-qualified path.")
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
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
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

    def guess_type(self, path: str):
        lowered = path.lower()
        if lowered.endswith(".wasm"):
            return "application/wasm"
        if lowered.endswith(".mjs"):
            return "text/javascript"
        return super().guess_type(path)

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
            raise GamesServiceError("The local game registry is unreadable; repair it before installing games.", 500)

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
            raise GamesServiceError("The installed game registry contains an unsafe path.", 500)
        directory = (self.root / relative).resolve()
        if not directory.is_relative_to(self.root):
            raise GamesServiceError("The installed game path escapes the local game library.", 500)
        return directory

    def _summary(self, game_id: str, record: dict[str, Any]) -> dict[str, Any]:
        directory = self._record_directory(record)
        manifest_path = directory / "game.manifest.json"
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            entrypoint = _safe_archive_path(manifest["entrypoint"])
            available = (
                directory.joinpath(*entrypoint.parts).is_file()
                and (directory / "package.receipt.json").is_file()
            )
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
            "publisher": manifest.get("publisher", {}),
            "minimum_hardware": manifest.get("minimum_hardware", {}),
            "graphics_profiles": manifest.get("graphics_profiles", []),
            "input": manifest.get("input", {}),
            "save": manifest.get("save", {}),
            "licence": manifest.get("licence", {}),
            "signature_status": record.get("signature_status", "unsigned-review-required"),
            "review_required": bool(record.get("review_required", True)),
            "user_approved_unsigned": bool(record.get("user_approved_unsigned", False)),
            "assets_verified": record.get("assets_verified", 0),
            "package_size_bytes": record.get("package_size_bytes", 0),
            "installed_at": record.get("installed_at"),
            "package_sha256": record.get("package_sha256"),
            "manifest_sha256": record.get("manifest_sha256"),
            "receipt_sha256": record.get("receipt_sha256"),
            "previous_version": record.get("previous_version"),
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

    def install_package(
        self,
        archive_path: str | Path,
        receipt_path: str | Path,
        *,
        allow_unsigned: bool = False,
    ) -> dict[str, Any]:
        """Install a contract-validated package after explicit unsigned approval."""
        archive_path = Path(archive_path)
        receipt_path = Path(receipt_path)
        inspection = inspect_game_package(archive_path, receipt_path)
        if inspection.get("signature_status") != "unsigned-review-required":
            raise GamesServiceError(
                "This package does not have a trusted publisher-signature status.",
                403,
            )
        if not allow_unsigned:
            raise GamesServiceError(
                "This package is unsigned. Explicit approval for internal evaluation is required.",
                409,
            )

        try:
            archive = zipfile.ZipFile(archive_path, "r")
        except (zipfile.BadZipFile, OSError) as exc:
            raise GamesServiceError("The selected game package ZIP could not be opened.") from exc

        with archive:
            if not hmac.compare_digest(_sha256_file(archive_path), inspection["archive_sha256"]):
                raise GamesServiceError("The game archive changed after package inspection.", 409)
            try:
                manifest_bytes = archive.read("game.manifest.json")
                manifest = json.loads(manifest_bytes.decode("utf-8"))
                receipt_bytes = receipt_path.read_bytes()
                receipt_data = json.loads(receipt_bytes.decode("utf-8"))
            except (KeyError, OSError, UnicodeError, ValueError, TypeError, zipfile.BadZipFile, RuntimeError) as exc:
                raise GamesServiceError("The inspected game manifest or receipt could not be read.") from exc
            if not hmac.compare_digest(_sha256(manifest_bytes), inspection["manifest_sha256"]):
                raise GamesServiceError("The game manifest changed after package inspection.", 409)
            if (
                not isinstance(receipt_data, dict)
                or receipt_data.get("archive_sha256") != inspection["archive_sha256"]
                or receipt_data.get("manifest_sha256") != inspection["manifest_sha256"]
                or receipt_data.get("signature_status") != inspection["signature_status"]
            ):
                raise GamesServiceError("The detached receipt changed after package inspection.", 409)

            network = manifest.get("network", {})
            if manifest.get("permissions") not in ([], None):
                raise GamesServiceError(
                    "Games Centre currently accepts packages with no system permissions.",
                    403,
                )
            if not isinstance(network, dict) or network.get("mode") != "offline_only" or network.get("hosts") not in ([], None):
                raise GamesServiceError(
                    "Games Centre currently accepts offline-only packages with no network hosts.",
                    403,
                )
            if "web" not in manifest.get("platforms", []):
                raise GamesServiceError("This package does not contain a supported web build.", 422)

            game_id = manifest["game_id"]
            version = manifest["version"]
            if not isinstance(game_id, str) or not GAME_ID_RE.fullmatch(game_id):
                raise GamesServiceError("The inspected package has an invalid game identifier.")
            with self._lock:
                game_root = self.root / game_id
                if game_root.exists() or game_root.is_symlink():
                    try:
                        game_root_info = game_root.lstat()
                    except OSError as exc:
                        raise GamesServiceError("The game install directory cannot be inspected.", 409) from exc
                    reparse = bool(getattr(game_root_info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))
                    if not stat.S_ISDIR(game_root_info.st_mode) or stat.S_ISLNK(game_root_info.st_mode) or reparse:
                        raise GamesServiceError("The game install directory must be a real folder.", 409)
                    if not game_root.resolve().is_relative_to(self.root):
                        raise GamesServiceError("The game install directory escapes the application game library.", 409)
                else:
                    try:
                        game_root.mkdir(parents=True, exist_ok=False)
                    except FileExistsError:
                        if game_root.is_symlink() or not game_root.is_dir() or not game_root.resolve().is_relative_to(self.root):
                            raise GamesServiceError("The game install directory is unsafe.", 409)
                target = game_root / version
                running = self._servers.get(game_id)
                if running and running["thread"].is_alive():
                    raise GamesServiceError("Close the running game before installing an update.", 409)
                previous = self._registry.get(game_id)
                if isinstance(previous, dict) and previous.get("version") == version:
                    raise GamesServiceError("This game version is already installed.", 409)
                if target.exists():
                    raise GamesServiceError("This game version already exists on disk.", 409)

                staging = self.root / (".install-" + uuid4().hex)
                staging.mkdir(parents=True, exist_ok=False)
                try:
                    for info in archive.infolist():
                        if info.is_dir():
                            continue
                        relative = _safe_archive_path(info.filename)
                        destination = staging.joinpath(*relative.parts)
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        try:
                            with archive.open(info, "r") as source, destination.open("xb") as output:
                                shutil.copyfileobj(source, output, length=1024 * 1024)
                        except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
                            raise GamesServiceError(
                                "A verified game asset could not be extracted: " + relative.as_posix()
                            ) from exc

                    if not hmac.compare_digest(_sha256_file(archive_path), inspection["archive_sha256"]):
                        raise GamesServiceError("The game archive changed during installation.", 409)
                    receipt_destination = staging / "package.receipt.json"
                    receipt_destination.write_bytes(receipt_bytes)
                    if target.exists() or target.is_symlink():
                        raise GamesServiceError("This game version already exists on disk.", 409)
                    staging.rename(target)

                    record = {
                        "game_id": game_id,
                        "name": manifest["name"],
                        "version": version,
                        "path": (Path(game_id) / version).as_posix(),
                        "installed_at": datetime.now(timezone.utc).isoformat(),
                        "package_sha256": inspection["archive_sha256"],
                        "manifest_sha256": inspection["manifest_sha256"],
                        "receipt_sha256": _sha256(receipt_bytes),
                        "signature_status": inspection["signature_status"],
                        "review_required": True,
                        "user_approved_unsigned": True,
                        "assets_verified": inspection["assets_verified"],
                        "package_size_bytes": inspection["package_size_bytes"],
                        "previous_version": previous.get("version") if isinstance(previous, dict) else None,
                        "port": previous.get("port") if isinstance(previous, dict) else None,
                    }
                    self._registry[game_id] = record
                    try:
                        self._save_registry()
                    except Exception:
                        if isinstance(previous, dict):
                            self._registry[game_id] = previous
                        else:
                            self._registry.pop(game_id, None)
                        shutil.rmtree(target, ignore_errors=True)
                        raise
                finally:
                    if staging.exists():
                        shutil.rmtree(staging, ignore_errors=True)

        return self.get_game(game_id)

    def _verify_installed(self, directory: Path, record: dict[str, Any]) -> dict[str, Any]:
        manifest_path = directory / "game.manifest.json"
        receipt_path = directory / "package.receipt.json"
        try:
            manifest_info = manifest_path.lstat()
            receipt_info = receipt_path.lstat()
            if not stat.S_ISREG(manifest_info.st_mode) or not stat.S_ISREG(receipt_info.st_mode):
                raise GamesServiceError("Installed game metadata must be regular files.", 409)
            manifest_bytes = manifest_path.read_bytes()
            receipt_bytes = receipt_path.read_bytes()
            if not hmac.compare_digest(_sha256(manifest_bytes), str(record.get("manifest_sha256", ""))):
                raise GamesServiceError("The installed game manifest failed integrity verification.", 409)
            if not hmac.compare_digest(_sha256(receipt_bytes), str(record.get("receipt_sha256", ""))):
                raise GamesServiceError("The installed game receipt failed integrity verification.", 409)
            manifest = json.loads(manifest_bytes.decode("utf-8"))
            receipt = json.loads(receipt_bytes.decode("utf-8"))
        except GamesServiceError:
            raise
        except (OSError, UnicodeError, ValueError, TypeError) as exc:
            raise GamesServiceError("The installed game metadata is missing or invalid.", 409) from exc

        if not isinstance(manifest, dict) or not isinstance(receipt, dict):
            raise GamesServiceError("The installed game metadata has an invalid structure.", 409)
        if (
            manifest.get("game_id") != record.get("game_id")
            or manifest.get("version") != record.get("version")
            or receipt.get("game_id") != record.get("game_id")
            or receipt.get("version") != record.get("version")
            or receipt.get("manifest_sha256") != record.get("manifest_sha256")
            or receipt.get("archive_sha256") != record.get("package_sha256")
            or receipt.get("signature_status") != record.get("signature_status")
            or receipt.get("package_size_bytes") != record.get("package_size_bytes")
        ):
            raise GamesServiceError("The installed game receipt does not match its registry record.", 409)

        expected = {"game.manifest.json", "package.receipt.json"}
        assets = manifest.get("assets")
        if not isinstance(assets, list):
            raise GamesServiceError("The installed game manifest has no valid asset inventory.", 409)
        for asset in assets:
            if not isinstance(asset, dict):
                raise GamesServiceError("The installed game asset inventory is invalid.", 409)
            relative = _safe_archive_path(asset.get("path"))
            digest = asset.get("sha256")
            target = directory.joinpath(*relative.parts)
            try:
                info = target.lstat()
                reparse = bool(getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))
                if not stat.S_ISREG(info.st_mode) or reparse:
                    raise GamesServiceError("An installed game asset is not a regular file: " + relative.as_posix(), 409)
                actual_digest = _sha256_file(target)
            except GamesServiceError:
                raise
            except OSError as exc:
                raise GamesServiceError("An installed game asset is missing: " + relative.as_posix(), 409) from exc
            if not isinstance(digest, str) or not hmac.compare_digest(actual_digest, digest):
                raise GamesServiceError("An installed game asset failed integrity verification: " + relative.as_posix(), 409)
            expected.add(relative.as_posix())

        actual = set()
        for path in directory.rglob("*"):
            try:
                info = path.lstat()
            except OSError as exc:
                raise GamesServiceError("The installed game directory could not be inspected.", 409) from exc
            reparse = bool(getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))
            if stat.S_ISLNK(info.st_mode) or reparse:
                raise GamesServiceError("Symbolic links and reparse points are not allowed in installed games.", 409)
            if stat.S_ISREG(info.st_mode):
                actual.add(path.relative_to(directory).as_posix())
            elif not stat.S_ISDIR(info.st_mode):
                raise GamesServiceError("The installed game contains an unsupported filesystem entry.", 409)
        if actual != expected:
            raise GamesServiceError("The installed game files do not match the verified package inventory.", 409)

        entrypoint = _safe_archive_path(manifest.get("entrypoint"))
        if entrypoint.as_posix() not in expected:
            raise GamesServiceError("The installed game entrypoint is not in its verified asset inventory.", 409)
        return manifest

    def get_game(self, game_id: str) -> dict[str, Any]:
        if not isinstance(game_id, str) or not GAME_ID_RE.fullmatch(game_id):
            raise GamesServiceError("Invalid game identifier.")
        with self._lock:
            record = self._registry.get(game_id)
            if not isinstance(record, dict):
                raise GamesServiceError("Game is not installed.", 404)
            return self._summary(game_id, record)

    def _preferred_port(self, game_id: str) -> int:
        digest = hashlib.sha256(game_id.encode("utf-8")).hexdigest()
        return 18000 + (int(digest[:8], 16) % 10000)

    def launch(self, game_id: str) -> dict[str, Any]:
        if not isinstance(game_id, str) or not GAME_ID_RE.fullmatch(game_id):
            raise GamesServiceError("Invalid game identifier.")
        with self._lock:
            record = self._registry.get(game_id)
            if not isinstance(record, dict):
                raise GamesServiceError("Game is not installed.", 404)
            directory = self._record_directory(record)
            manifest = self._verify_installed(directory, record)
            entrypoint = _safe_archive_path(manifest["entrypoint"])

            existing = self._servers.get(game_id)
            if existing and existing["thread"].is_alive() and existing.get("version") == record.get("version"):
                return {
                    "game_id": game_id,
                    "name": manifest["name"],
                    "url": "http://127.0.0.1:" + str(existing["port"]) + "/" + "/".join(entrypoint.parts),
                    "status": "running",
                }
            if existing:
                existing["server"].shutdown()
                existing["server"].server_close()
                existing["thread"].join(timeout=3)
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
                raise GamesServiceError("No safe local port is available for this game.", 503)

            server.daemon_threads = True
            thread = threading.Thread(
                target=server.serve_forever,
                name="SovereignOS-Game-" + game_id,
                daemon=True,
            )
            self._servers[game_id] = {"server": server, "thread": thread, "port": port, "version": record.get("version")}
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
            if not isinstance(game_id, str) or not GAME_ID_RE.fullmatch(game_id):
                raise GamesServiceError("Invalid game identifier.")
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
