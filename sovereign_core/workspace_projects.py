"""Safe import of a bounded source project archive into one workspace."""
from __future__ import annotations

import hashlib
import io
import re
import shutil
import stat
import zipfile
from pathlib import Path, PurePosixPath
from uuid import uuid4

from .agent_tools import workspace_root

MAX_ARCHIVE_BYTES = 12 * 1024 * 1024
MAX_PROJECT_BYTES = 20 * 1024 * 1024
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_FILES = 500
MAX_ARCHIVE_ENTRIES = 1000
SKIP_DIRECTORIES = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".tox",
    ".mypy_cache", ".pytest_cache", "dist", "build", "coverage",
}
SENSITIVE_NAMES = {
    ".env", ".env.local", ".env.production", ".npmrc", ".pypirc",
    ".netrc", "credentials.json", "secrets.json", "id_rsa", "id_ed25519",
}
SENSITIVE_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".keystore", ".jks"}
ALLOWED_SUFFIXES = {
    ".md", ".txt", ".json", ".csv", ".py", ".js", ".mjs", ".cjs",
    ".ts", ".tsx", ".jsx", ".html", ".css", ".scss", ".toml", ".ini",
    ".yaml", ".yml", ".sql", ".xml", ".svg", ".sh", ".ps1", ".bat",
    ".cmd", ".go", ".rs", ".java", ".kt", ".c", ".h", ".cpp", ".hpp",
    ".cs", ".php", ".rb", ".swift", ".dart", ".vue", ".svelte",
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".woff", ".woff2",
    ".ttf", ".otf", ".properties", ".gradle", ".lock", ".map",
    ".gitignore", ".gitattributes", ".dockerignore", ".editorconfig",
}
ALLOWED_EXTENSIONLESS_NAMES = {
    "dockerfile", "makefile", "license", "notice", "procfile",
    "gemfile", "rakefile", "justfile", "readme", "changelog",
    "copying", "authors", "contributors", ".gitignore", ".gitattributes",
    ".dockerignore", ".editorconfig", ".npmignore", ".prettierrc",
}


def import_workspace_project(db_path, workspace_id: str, project_name: str, archive_bytes: bytes) -> dict:
    if not isinstance(project_name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", project_name):
        raise ValueError("Project name must be a simple 1 to 80 character folder name.")
    if project_name.endswith(".") or project_name.split(".", 1)[0].casefold() in {
        "con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))
    }:
        raise ValueError("Project name is reserved by the operating system.")
    if project_name.casefold() in {"projects", "agent_workspace", "recovery", ".trash", ".history"}:
        raise ValueError("That project name is reserved.")
    if not isinstance(archive_bytes, (bytes, bytearray)) or not 1 <= len(archive_bytes) <= MAX_ARCHIVE_BYTES:
        raise ValueError("Project ZIP archives must be between 1 byte and 12 MB.")

    root = workspace_root(db_path, workspace_id)
    projects = root / "projects"
    if projects.is_symlink():
        raise ValueError("The workspace projects folder cannot be a symbolic link.")
    projects.mkdir(parents=True, exist_ok=True)
    destination = projects / project_name
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("A project with that name already exists in this workspace.")

    try:
        archive = zipfile.ZipFile(io.BytesIO(archive_bytes), "r")
    except (OSError, zipfile.BadZipFile) as exc:
        raise ValueError("The selected file is not a valid ZIP project archive.") from exc

    with archive:
        if len(archive.infolist()) > MAX_ARCHIVE_ENTRIES:
            raise ValueError("A project archive may contain no more than 1,000 ZIP entries.")
        entries = []
        total_declared = 0
        for info in archive.infolist():
            name = info.filename
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise ValueError("Project archives cannot contain symbolic links.")
            if info.is_dir():
                continue
            if info.flag_bits & 0x1:
                raise ValueError("Encrypted ZIP entries are not supported.")
            if not name or "\\" in name or "\x00" in name:
                raise ValueError("The project archive contains an invalid path.")
            relative = PurePosixPath(name)
            if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts):
                raise ValueError("The project archive contains an absolute or traversing path.")
            if any(":" in part or part != part.rstrip(" .") or len(part) > 120 for part in relative.parts):
                raise ValueError("The project archive contains an invalid Windows path component.")
            if relative.parts and relative.parts[0].endswith(":"):
                raise ValueError("Drive-qualified paths are not allowed in project archives.")
            windows_reserved = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
            if any(part.split(".", 1)[0].casefold() in windows_reserved for part in relative.parts):
                raise ValueError("The project archive contains a reserved operating-system path.")
            if any(part.casefold() in {".env", ".ssh", ".aws", ".azure", ".secrets", "secrets", "credentials"} for part in relative.parts):
                raise ValueError("The project archive contains a sensitive directory path.")
            if any(part.casefold() in SKIP_DIRECTORIES for part in relative.parts):
                continue
            if any(any(word in part.casefold() for word in ("secret", "token", "credential")) for part in relative.parts):
                raise ValueError("The project archive contains a secret-like folder path.")
            basename = relative.name.casefold()
            if (
                basename in SENSITIVE_NAMES
                or basename.startswith(".env.")
                or any(word in basename for word in ("secret", "token", "credential"))
                or Path(basename).suffix in SENSITIVE_SUFFIXES
            ):
                raise ValueError("The project archive contains a credential or secret-like file: " + relative.name)
            suffix = Path(relative.name).suffix.casefold()
            if suffix not in ALLOWED_SUFFIXES and relative.name.casefold() not in ALLOWED_EXTENSIONLESS_NAMES:
                raise ValueError("Unsupported project file type: " + (suffix or "[no extension]"))
            if info.file_size < 0 or info.file_size > MAX_FILE_BYTES:
                raise ValueError("Each imported project file is limited to 2 MB.")
            if info.file_size > max(1, info.compress_size) * 100:
                raise ValueError("The project archive contains a suspicious compression ratio.")
            total_declared += info.file_size
            if total_declared > MAX_PROJECT_BYTES:
                raise ValueError("The uncompressed project is limited to 20 MB.")
            entries.append((info, relative))
            if len(entries) > MAX_FILES:
                raise ValueError("A project archive may contain no more than 500 files.")

        if not entries:
            raise ValueError("The archive contains no supported project source files.")

        # GitHub-style ZIPs commonly wrap the repository in one top-level folder.
        first_parts = {relative.parts[0] for _info, relative in entries}
        if len(first_parts) == 1 and all(len(relative.parts) > 1 for _info, relative in entries):
            entries = [(info, PurePosixPath(*relative.parts[1:])) for info, relative in entries]

        seen = set()
        for _info, relative in entries:
            key = relative.as_posix().casefold()
            if not relative.parts or key in seen:
                raise ValueError("The project archive contains an empty or duplicate file path.")
            if any(parent.as_posix().casefold() in seen for parent in relative.parents if parent.as_posix() != ".") or any(existing.startswith(key + "/") for existing in seen):
                raise ValueError("A project file path conflicts with a file used as a parent folder.")
            seen.add(key)

        staging = projects / (".import-" + uuid4().hex)
        staging.mkdir(mode=0o700)
        digest = hashlib.sha256()
        written = 0
        try:
            for info, relative in entries:
                target = staging.joinpath(*relative.parts)
                resolved = target.resolve()
                try:
                    resolved.relative_to(staging.resolve())
                except ValueError as exc:
                    raise ValueError("An imported project path escaped its staging folder.") from exc
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info, "r") as source:
                    data = source.read(MAX_FILE_BYTES + 1)
                if len(data) != info.file_size or len(data) > MAX_FILE_BYTES:
                    raise ValueError("A project archive entry did not match its declared size.")
                if Path(relative.name).suffix.casefold() not in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".woff", ".woff2", ".ttf", ".otf"}:
                    try:
                        data.decode("utf-8")
                    except UnicodeDecodeError as exc:
                        raise ValueError("Project source files must be valid UTF-8 text; binary files are not imported.") from exc
                    if b"\x00" in data:
                        raise ValueError("Project source files cannot contain null bytes.")
                with target.open("xb") as output:
                    output.write(data)
                digest.update(relative.as_posix().encode("utf-8"))
                digest.update(data)
                written += len(data)
            staging.rename(destination)
        except Exception as exc:
            shutil.rmtree(staging, ignore_errors=True)
            if isinstance(exc, (zipfile.BadZipFile, RuntimeError, OSError)):
                raise ValueError("The project ZIP is damaged or could not be safely extracted.") from exc
            raise

    return {
        "status": "imported",
        "workspace_id": workspace_id,
        "project_path": "projects/" + project_name,
        "file_count": len(entries),
        "bytes": written,
        "sha256": digest.hexdigest(),
        "code_executed": False,
        "credentials_imported": False,
        "git_metadata_imported": False,
        "note": "Supported source and static assets were copied into this workspace. Dependencies were not installed and no project code was executed.",
    }
