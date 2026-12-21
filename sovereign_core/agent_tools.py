"""Least-privilege local tools for the SovereignOS agent runtime.

Workspace file operations are confined to one workspace's dedicated agent_workspace folder.
No arbitrary shell, process, network, or host-filesystem tool is registered here; fixed local developer
operations are dispatched through separately permissioned first-party plugin adapters.
"""
from __future__ import annotations

import hashlib
from collections.abc import Mapping
import os
import re
import time
from pathlib import Path, PurePosixPath
from uuid import uuid4
from urllib.parse import urlsplit

from .paint_canvas import create_pencil_sketch, render_workspace_illustration, validate_drawing_spec
from .github_developer import validate_github_tool_input


MAX_TEXT_BYTES = 1_000_000
ALLOWED_READ_EXTENSIONS = {
    ".md", ".txt", ".json", ".csv", ".py", ".js", ".mjs", ".cjs",
    ".ts", ".tsx", ".jsx", ".html", ".css", ".scss", ".toml", ".ini",
    ".yaml", ".yml", ".sql", ".xml", ".sh", ".ps1", ".bat", ".cmd",
    ".go", ".rs", ".java", ".kt", ".c", ".h", ".cpp", ".hpp", ".cs",
    ".php", ".rb", ".swift", ".dart", ".vue", ".svelte",
}
ALLOWED_SPECIAL_FILENAMES = {".gitignore", ".gitattributes", ".dockerignore", ".editorconfig", ".npmignore", ".prettierrc"}
ALLOWED_LIST_EXTENSIONS = ALLOWED_READ_EXTENSIONS | ALLOWED_SPECIAL_FILENAMES | {".bmp", ".png", ".jpg", ".jpeg", ".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".ogv", ".mpeg", ".mpg", ".odt", ".docx", ".xlsx", ".pptx"}
TOOLS = {
    "workspace.list_files": "read_only",
    "workspace.search_files": "read_only",
    "workspace.read_file": "read_only",
    "workspace.create_note": "external_effect",
    "workspace.create_document": "external_effect",
    "workspace.update_document": "external_effect",
    "workspace.delete_document": "external_effect",
    "workspace.restore_document": "external_effect",
    "documents.open_workspace_odt": "external_effect",
    "paint.open_workspace_image": "external_effect",
    "gimp.open_workspace_image": "external_effect",
    "krita.open_workspace_image": "external_effect",
    "inkscape.open_workspace_image": "external_effect",
    "photoshop.open_workspace_image": "external_effect",
    "workspace.update_note": "external_effect",
    "workspace.delete_note": "external_effect",
    "workspace.restore_note": "external_effect",
    "workspace.draw_illustration": "external_effect",
    "workspace.pencil_sketch": "external_effect",
    "mailbox.search_inbox": "read_only",
    "mailbox.read_message": "read_only",
    "browser.read_public_page": "read_only",
    "github.repository.inspect": "read_only",
    "github.repository.tree": "read_only",
    "github.file.read": "read_only",
    "github.checks.read": "read_only",
    "github.branch.create": "external_effect",
    "github.commit.create": "external_effect",
    "github.pull_request.create": "external_effect",
    "publishing.post.create_draft": "external_effect",
    "publishing.post.publish": "external_effect",
    "publishing.post.schedule": "external_effect",
    "extensions.environment.inspect": "read_only",
    "extensions.dependencies.install": "external_effect",
    "extensions.environment.remove": "external_effect",
    "extensions.node.environment.inspect": "read_only",
    "extensions.node.dependencies.install": "external_effect",
    "extensions.node.environment.remove": "external_effect",
    "developer.git.status": "read_only",
    "developer.git.init": "external_effect",
    "developer.python.syntax_check": "read_only",
    "developer.python.tests": "external_effect",
    "developer.node.syntax_check": "read_only",
    "developer.node.tests": "external_effect",
    "media.vlc.open_workspace_video": "external_effect",
    "media.ffmpeg.convert_video": "external_effect",
}


def workspace_root(db_path: str | Path, workspace_id: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", workspace_id or ""):
        raise ValueError("Invalid workspace identifier.")
    parent = Path(db_path).resolve().parent
    base_candidate = parent / "agent_workspace"
    base_candidate.mkdir(parents=True, exist_ok=True)
    base = base_candidate.resolve()
    if base_candidate.is_symlink() or base.parent != parent:
        raise ValueError("The agent workspace root must be a real folder beside the database.")
    root_candidate = base / workspace_id
    if root_candidate.exists() and root_candidate.is_symlink():
        raise ValueError("Workspace agent folders cannot be symbolic links.")
    root = root_candidate.resolve()
    if root.parent != base:
        raise ValueError("Workspace agent folder escaped its approved root.")
    root.mkdir(parents=True, exist_ok=True)
    return root


def validate_tool_input(tool_name: str, arguments: object) -> dict:
    if tool_name not in TOOLS:
        raise ValueError("This agent tool is not registered.")
    if not isinstance(arguments, Mapping):
        raise ValueError("Tool arguments must be an object.")
    arguments = dict(arguments)
    if tool_name.startswith("github."):
        return validate_github_tool_input(tool_name, arguments)
    if tool_name.startswith("publishing.post."):
        from .publishing_integrations import PublishingService
        return PublishingService._validate_post(tool_name, arguments)
    if tool_name.startswith("extensions."):
        if tool_name == "extensions.node.dependencies.install":
            if set(arguments) != {"plugin_id", "version", "package_json", "package_lock"}:
                raise ValueError("Node extension installation requires plugin_id, version, package_json and package_lock.")
            from .extension_environments import WorkspaceNodeExtensionManager, validate_extension_manifest
            WorkspaceNodeExtensionManager.validate_package_lock(arguments["package_json"], arguments["package_lock"])
            validate_extension_manifest({"schema_version": 1, "plugin_id": arguments["plugin_id"],
                                         "name": arguments["plugin_id"], "version": arguments["version"]})
            return arguments
        if tool_name == "extensions.dependencies.install":
            if set(arguments) != {"plugin_id", "version", "requirements_lock"}:
                raise ValueError("Extension dependency installation requires plugin_id, version and requirements_lock.")
            from .extension_environments import validate_extension_manifest, validate_requirements_lock
            validate_extension_manifest({"schema_version": 1, "plugin_id": arguments["plugin_id"],
                                         "name": arguments["plugin_id"], "version": arguments["version"]})
            validate_requirements_lock(arguments["requirements_lock"])
            return arguments
        if set(arguments) != {"plugin_id", "version"}:
            raise ValueError("Extension environment operations require plugin_id and version.")
        from .extension_environments import validate_extension_manifest
        validate_extension_manifest({"schema_version": 1, "plugin_id": arguments["plugin_id"],
                                     "name": arguments["plugin_id"], "version": arguments["version"]})
        return arguments
    if tool_name == "browser.read_public_page":
        if set(arguments) != {"url"}:
            raise ValueError("browser.read_public_page requires a single public URL.")
        url = arguments["url"]
        if (
            not isinstance(url, str) or not url or len(url) > 2048
            or url != url.strip() or "\\" in url
            or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url)
        ):
            raise ValueError("Public page URL must be a clean HTTP(S) URL no longer than 2048 characters.")
        try:
            parsed = urlsplit(url)
            hostname = parsed.hostname
            port = parsed.port
        except ValueError as exc:
            raise ValueError("Public page URL is malformed.") from exc
        expected_port = 443 if parsed.scheme.casefold() == "https" else 80
        if (
            parsed.scheme.casefold() not in {"http", "https"} or not hostname
            or parsed.username is not None or parsed.password is not None
            or (port is not None and port != expected_port)
        ):
            raise ValueError("Only credential-free public HTTP(S) URLs on standard ports are supported.")
        return {"url": url}
    if tool_name == "mailbox.search_inbox":
        if set(arguments) - {"provider", "query", "limit"} or not {"provider", "query"}.issubset(arguments):
            raise ValueError("mailbox.search_inbox requires provider and query; limit is optional.")
        provider, query = arguments["provider"], arguments["query"]
        limit = arguments.get("limit", 10)
        if provider not in {"gmail", "microsoft"}:
            raise ValueError("Mailbox provider must be gmail or microsoft.")
        if not isinstance(query, str) or not query.strip() or len(query) > 500 or any(ord(c) < 32 for c in query):
            raise ValueError("Mailbox search query must contain 1 to 500 safe characters.")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 25:
            raise ValueError("Mailbox result limit must be an integer from 1 to 25.")
        return {"provider": provider, "query": query.strip(), "limit": limit}
    if tool_name == "mailbox.read_message":
        if set(arguments) != {"provider", "message_id"}:
            raise ValueError("mailbox.read_message requires provider and message_id only.")
        provider, message_id = arguments["provider"], arguments["message_id"]
        if provider not in {"gmail", "microsoft"}:
            raise ValueError("Mailbox provider must be gmail or microsoft.")
        if not isinstance(message_id, str) or not re.fullmatch(r"[A-Za-z0-9_+=/-]{1,512}", message_id):
            raise ValueError("Mailbox message ID is invalid.")
        return {"provider": provider, "message_id": message_id}
    if tool_name in {"media.vlc.open_workspace_video", "media.ffmpeg.convert_video"}:
        if set(arguments) != {"path"} or not isinstance(arguments.get("path"), str):
            raise ValueError("Workspace media tools require exactly one workspace-relative media path.")
        relative = PurePosixPath(arguments["path"])
        if (
            len(arguments["path"]) > 1024 or relative.is_absolute()
            or any(part in {"", ".", ".."} for part in relative.parts)
            or len(relative.parts) < 2 or relative.parts[0].casefold() != "media"
            or "\\" in arguments["path"] or "\x00" in arguments["path"]
            or any(":" in part or part != part.rstrip(" .") for part in relative.parts)
            or relative.suffix.casefold() not in {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".ogv", ".mpeg", ".mpg"}
        ):
            raise ValueError("Media tools can access only supported video files inside the active workspace media folder.")
        return {"path": arguments["path"]}
    if tool_name.startswith("developer."):
        allowed = {
            "developer.git.status", "developer.git.init", "developer.python.syntax_check",
            "developer.python.tests", "developer.node.syntax_check", "developer.node.tests",
        }
        if tool_name not in allowed:
            raise ValueError("Local developer operation is not registered.")
        expected = {"project_path", "path"} if tool_name == "developer.node.syntax_check" else {"project_path"}
        if set(arguments) != expected:
            raise ValueError("Developer tool arguments do not match the registered contract.")
        project_path = arguments.get("project_path")
        if (
            not isinstance(project_path, str) or not project_path or len(project_path) > 240
            or "\\" in project_path or "\x00" in project_path
            or project_path.startswith("/")
            or any(part in {"", ".."} for part in project_path.split("/"))
        ):
            raise ValueError("Project path must be a safe workspace-relative folder (use . for the workspace root).")
        if project_path != "." and any(part == "." for part in project_path.split("/")):
            raise ValueError("Project path cannot contain dot segments.")
        result = {"project_path": project_path}
        if tool_name == "developer.node.syntax_check":
            path = arguments.get("path")
            if (
                not isinstance(path, str) or not path or len(path) > 240
                or "\\" in path or "\x00" in path or path.startswith("/")
                or any(part in {"", ".", ".."} for part in path.split("/"))
                or Path(path).suffix.casefold() not in {".js", ".mjs", ".cjs"}
            ):
                raise ValueError("Node source path must be a safe relative .js, .mjs or .cjs file.")
            result["path"] = path
        return result
    if tool_name == "workspace.list_files":
        if arguments:
            raise ValueError("workspace.list_files takes no arguments.")
        return {}
    if tool_name == "workspace.search_files":
        if set(arguments) - {"query", "limit"}:
            raise ValueError("workspace.search_files accepts query and optional limit only.")
        query = arguments.get("query")
        limit = arguments.get("limit", 25)
        if not isinstance(query, str) or len(query.strip()) < 2 or len(query) > 80 or "\x00" in query:
            raise ValueError("Search query must contain 2 to 80 safe characters.")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise ValueError("Search result limit must be an integer from 1 to 50.")
        return {"query": query.strip(), "limit": limit}
    if tool_name == "workspace.read_file":
        if set(arguments) != {"path"} or not isinstance(arguments.get("path"), str):
            raise ValueError("workspace.read_file requires only a relative path.")
        _validate_relative_path(arguments["path"])
        return {"path": arguments["path"]}
    if tool_name == "workspace.create_note":
        if set(arguments) != {"filename", "content"}:
            raise ValueError("workspace.create_note requires filename and content only.")
        filename, content = arguments["filename"], arguments["content"]
        if not isinstance(filename, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.md", filename):
            raise ValueError("Note filename must be a simple .md filename.")
        if not isinstance(content, str) or not content.strip() or len(content.encode("utf-8")) > 50_000:
            raise ValueError("Note content must be non-empty and no larger than 50 KB.")
        if "\x00" in content:
            raise ValueError("Note content contains an invalid null character.")
        return {"filename": filename, "content": content}
    if tool_name == "workspace.create_document":
        if set(arguments) != {"filename", "content"}:
            raise ValueError("workspace.create_document requires filename and content only.")
        filename, content = arguments["filename"], arguments["content"]
        if not isinstance(filename, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.odt", filename
        ):
            raise ValueError("Document filename must be a simple .odt filename.")
        if not isinstance(content, str) or not content.strip() or len(content.encode("utf-8")) > 50_000:
            raise ValueError("Document content must be non-empty and no larger than 50 KB.")
        if "\x00" in content:
            raise ValueError("Document content contains an invalid null character.")
        return {"filename": filename, "content": content}
    if tool_name in {
        "paint.open_workspace_image", "gimp.open_workspace_image",
        "krita.open_workspace_image", "inkscape.open_workspace_image",
        "photoshop.open_workspace_image",
    }:
        if set(arguments) != {"path"}:
            raise ValueError("An image editor handoff requires exactly one workspace-relative path.")
        path = arguments["path"]
        allowed_suffixes = {
            ".avif", ".bmp", ".dib", ".gif", ".heic", ".heif", ".jfif",
            ".jpe", ".jpeg", ".jpg", ".png", ".psd", ".tif", ".tiff", ".webp",
        }
        if (
            not isinstance(path, str) or not path or len(path) > 240
            or "\\x00" in path or "\\\\" in path or path.startswith("/")
            or any(part in {"", ".", ".."} or ":" in part for part in path.split("/"))
            or Path(path).suffix.casefold() not in allowed_suffixes
        ):
            raise ValueError("Choose one supported raster image inside the active workspace; absolute paths and traversal are not allowed.")
        return {"path": path}
    if tool_name == "documents.open_workspace_odt":
        if set(arguments) != {"path"}:
            raise ValueError("documents.open_workspace_odt requires exactly one workspace-relative path.")
        path = arguments["path"]
        if not isinstance(path, str) or not re.fullmatch(
            r"documents/[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.(?:odt|docx|xlsx|pptx)", path, re.IGNORECASE
        ):
            raise ValueError("The editor handoff accepts one ODT, DOCX, XLSX or PPTX file directly inside this workspace documents folder.")
        return {"path": path}
    if tool_name == "workspace.update_document":
        if set(arguments) - {"path", "content", "expected_sha256"} or not {"path", "content"}.issubset(arguments):
            raise ValueError("workspace.update_document requires path and content; expected_sha256 is supplied by the server.")
        path, content = arguments["path"], arguments["content"]
        if not isinstance(path, str) or not re.fullmatch(r"documents/[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.odt", path):
            raise ValueError("Only a simple ODT document inside this workspace documents folder can be updated.")
        if not isinstance(content, str) or not content.strip() or len(content.encode("utf-8")) > 50_000:
            raise ValueError("Updated document content must be non-empty text no larger than 50 KB.")
        from .document_generation import _validate_document_text
        _validate_document_text(content)
        expected = arguments.get("expected_sha256")
        if expected is not None and (not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)):
            raise ValueError("expected_sha256 must be a lowercase SHA-256 digest.")
        result = {"path": path, "content": content}
        if expected is not None:
            result["expected_sha256"] = expected
        return result
    if tool_name == "workspace.delete_document":
        if set(arguments) - {"path", "expected_sha256"} or "path" not in arguments:
            raise ValueError("workspace.delete_document requires a document path; expected_sha256 is supplied by the server.")
        path = arguments["path"]
        if not isinstance(path, str) or not re.fullmatch(r"documents/[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.odt", path):
            raise ValueError("Only an ODT document inside this workspace documents folder can be deleted.")
        expected = arguments.get("expected_sha256")
        if expected is not None and (not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)):
            raise ValueError("expected_sha256 must be a lowercase SHA-256 digest.")
        result = {"path": path}
        if expected is not None:
            result["expected_sha256"] = expected
        return result
    if tool_name == "workspace.restore_document":
        if set(arguments) - {"path", "trash_path", "expected_sha256"} or not {"path", "trash_path"}.issubset(arguments):
            raise ValueError("workspace.restore_document requires the original document path and its workspace trash path.")
        path, trash_path = arguments["path"], arguments["trash_path"]
        if not isinstance(path, str) or not re.fullmatch(r"documents/[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.odt", path):
            raise ValueError("Only an ODT document path inside this workspace documents folder can be restored.")
        if not isinstance(trash_path, str) or not re.fullmatch(r"\.trash/[0-9]+-[0-9a-f]{8}-[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.odt", trash_path):
            raise ValueError("The recovery path must identify one ODT document created by SovereignOS in this workspace trash.")
        expected = arguments.get("expected_sha256")
        if expected is not None and (not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)):
            raise ValueError("expected_sha256 must be a lowercase SHA-256 digest.")
        result = {"path": path, "trash_path": trash_path}
        if expected is not None:
            result["expected_sha256"] = expected
        return result
    if tool_name == "workspace.update_note":
        if set(arguments) - {"path", "content", "expected_sha256"} or not {"path", "content"}.issubset(arguments):
            raise ValueError("workspace.update_note requires path and content; expected_sha256 is supplied by the server.")
        path, content = arguments["path"], arguments["content"]
        _validate_relative_path(path)
        if Path(path).suffix.casefold() != ".md":
            raise ValueError("Only Markdown notes can be updated by the agent.")
        if not isinstance(content, str) or len(content.encode("utf-8")) > 50_000 or "\x00" in content:
            raise ValueError("Updated note content must be valid text no larger than 50 KB.")
        expected = arguments.get("expected_sha256")
        if expected is not None and (
            not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)
        ):
            raise ValueError("expected_sha256 must be a lowercase SHA-256 digest.")
        result = {"path": path, "content": content}
        if expected is not None:
            result["expected_sha256"] = expected
        return result
    if tool_name == "workspace.delete_note":
        if set(arguments) - {"path", "expected_sha256"} or "path" not in arguments:
            raise ValueError("workspace.delete_note requires a path; expected_sha256 is supplied by the server.")
        path = arguments["path"]
        _validate_relative_path(path)
        if Path(path).suffix.casefold() != ".md":
            raise ValueError("Only Markdown notes can be moved to the workspace trash.")
        expected = arguments.get("expected_sha256")
        if expected is not None and (
            not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)
        ):
            raise ValueError("expected_sha256 must be a lowercase SHA-256 digest.")
        result = {"path": path}
        if expected is not None:
            result["expected_sha256"] = expected
        return result
    if tool_name == "workspace.restore_note":
        if set(arguments) - {"path", "trash_path", "expected_sha256"} or not {"path", "trash_path"}.issubset(arguments):
            raise ValueError("workspace.restore_note requires the original path and its workspace trash path.")
        path, trash_path = arguments["path"], arguments["trash_path"]
        if not isinstance(path, str):
            raise ValueError("The restored note path must be a workspace-relative Markdown path.")
        _validate_relative_path(path)
        if Path(path).suffix.casefold() != ".md":
            raise ValueError("Only Markdown notes can be restored.")
        if not isinstance(trash_path, str) or not re.fullmatch(
            r"\.trash/[0-9]+-[0-9a-f]{8}-[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.md",
            trash_path,
        ):
            raise ValueError("The recovery path must identify one note created by SovereignOS in this workspace trash.")
        expected = arguments.get("expected_sha256")
        if expected is not None and (
            not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)
        ):
            raise ValueError("expected_sha256 must be a lowercase SHA-256 digest.")
        result = {"path": path, "trash_path": trash_path}
        if expected is not None:
            result["expected_sha256"] = expected
        return result
    if tool_name == "workspace.draw_illustration":
        return validate_drawing_spec(arguments)
    if tool_name == "workspace.pencil_sketch":
        if not isinstance(arguments, dict) or set(arguments) != {"path", "filename"}:
            raise ValueError("workspace.pencil_sketch requires path and filename.")
        path, filename = arguments["path"], arguments["filename"]
        if not isinstance(path, str) or not re.fullmatch(
            r"paint/[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.bmp", path
        ):
            raise ValueError("Source must be a BMP directly inside the workspace paint folder.")
        if not isinstance(filename, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.bmp", filename
        ):
            raise ValueError("Sketch filename must be a simple .bmp filename.")
        return {"path": path, "filename": filename}
    raise ValueError("This agent tool is not registered.")


def _sensitive_workspace_path(relative_path: str | Path) -> bool:
    parts = [part.casefold() for part in Path(relative_path).parts]
    if any(part in {".git", ".ssh", ".aws", ".azure", ".venv", "venv", "node_modules", "__pycache__", ".trash", ".history"} for part in parts):
        return True
    basename = parts[-1] if parts else ""
    if (
        basename in {".env", ".npmrc", ".pypirc", ".netrc", "credentials.json",
                     "secrets.json", "id_rsa", "id_ed25519"}
        or basename.startswith(".env.")
        or any(word in basename for word in ("secret", "token", "credential"))
        or Path(basename).suffix in {".pem", ".key", ".p12", ".pfx", ".keystore", ".jks"}
    ):
        return True
    return False


def _validate_relative_path(relative_path: str) -> None:
    if not relative_path or "\x00" in relative_path or "\\" in relative_path:
        raise ValueError("Use a non-empty relative path with forward slashes.")
    candidate = Path(relative_path)
    if candidate.is_absolute() or any(part in {"", ".", ".."} for part in candidate.parts):
        raise ValueError("Absolute paths and parent-directory traversal are not allowed.")
    if _sensitive_workspace_path(candidate):
        raise ValueError("Sensitive or generated workspace paths are not available to agent file tools.")
    if candidate.suffix.casefold() not in ALLOWED_READ_EXTENSIONS and candidate.name.casefold() not in ALLOWED_SPECIAL_FILENAMES:
        raise ValueError("This workspace file type is not available to agent file tools.")


def _existing_note(root: Path, relative_path: str) -> Path:
    _validate_relative_path(relative_path)
    if Path(relative_path).suffix.casefold() != ".md":
        raise ValueError("Only Markdown notes can be updated or deleted.")
    candidate = Path(root) / relative_path
    current = Path(root)
    for part in Path(relative_path).parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Symbolic links cannot be updated or deleted by the agent.")
    target = candidate.resolve()
    try:
        target.relative_to(Path(root).resolve())
    except ValueError as exc:
        raise ValueError("Requested note resolves outside this workspace.") from exc
    if not target.is_file():
        raise FileNotFoundError("The requested Markdown note does not exist in this workspace.")
    return target


def _managed_folder(root: Path, name: str) -> Path:
    candidate = Path(root) / name
    if candidate.is_symlink():
        raise ValueError("Workspace recovery folders cannot be symbolic links.")
    candidate.mkdir(parents=True, exist_ok=True)
    folder = candidate.resolve()
    try:
        folder.relative_to(Path(root).resolve())
    except ValueError as exc:
        raise ValueError("Workspace recovery folder escaped its approved root.") from exc
    return folder


def _existing_document(root: Path, relative_path: str) -> Path:
    if not isinstance(relative_path, str) or not re.fullmatch(
        r"documents/[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.odt", relative_path
    ):
        raise ValueError("Only an ODT document directly inside the workspace documents folder is supported.")
    root = Path(root).resolve()
    folder = root / "documents"
    candidate = root / relative_path
    if folder.is_symlink() or candidate.is_symlink():
        raise ValueError("Workspace documents and document files cannot be symbolic links.")
    if not folder.is_dir() or not candidate.is_file():
        raise FileNotFoundError("The requested ODT document does not exist in this workspace.")
    target = candidate.resolve(strict=True)
    try:
        target.relative_to(folder.resolve(strict=True))
    except ValueError as exc:
        raise ValueError("The requested document escaped its approved workspace folder.") from exc
    from .document_generation import ODT_MIMETYPE
    import zipfile
    from xml.etree import ElementTree
    if target.stat().st_size > 5 * 1024 * 1024:
        raise ValueError("The ODT document exceeds the 5 MB recovery limit.")
    try:
        with zipfile.ZipFile(target, "r") as archive:
            if not {"mimetype", "content.xml", "META-INF/manifest.xml"}.issubset(set(archive.namelist())):
                raise ValueError("The ODT document package is incomplete.")
            if archive.read("mimetype") != ODT_MIMETYPE.encode("ascii"):
                raise ValueError("The document is not a supported ODT package.")
            ElementTree.fromstring(archive.read("content.xml"))
            ElementTree.fromstring(archive.read("META-INF/manifest.xml"))
            if archive.testzip() is not None:
                raise ValueError("The ODT document package failed its integrity check.")
    except (OSError, KeyError, zipfile.BadZipFile, ElementTree.ParseError) as exc:
        raise ValueError("The ODT document package could not be verified.") from exc
    return target


def capture_document_version(root: Path, relative_path: str) -> str:
    return hashlib.sha256(_existing_document(Path(root).resolve(), relative_path).read_bytes()).hexdigest()


def _existing_trash_document(root: Path, trash_path: str) -> Path:
    if not isinstance(trash_path, str) or not re.fullmatch(
        r"\.trash/[0-9]+-[0-9a-f]{8}-[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.odt", trash_path
    ):
        raise ValueError("The recovery path is not a valid workspace ODT trash item.")
    root = Path(root).resolve()
    trash = root / ".trash"
    candidate = root / trash_path
    if trash.is_symlink() or not trash.is_dir() or candidate.is_symlink() or not candidate.is_file():
        raise FileNotFoundError("The selected recoverable ODT document does not exist.")
    resolved = candidate.resolve(strict=True)
    try:
        resolved.relative_to(trash.resolve(strict=True))
    except ValueError as exc:
        raise ValueError("The recovery document escaped the workspace trash folder.") from exc
    if resolved.stat().st_size > 5 * 1024 * 1024:
        raise ValueError("The recoverable ODT document exceeds the 5 MB limit.")
    from .document_generation import ODT_MIMETYPE
    import zipfile
    from xml.etree import ElementTree
    try:
        with zipfile.ZipFile(resolved, "r") as archive:
            if not {"mimetype", "content.xml", "META-INF/manifest.xml"}.issubset(set(archive.namelist())):
                raise ValueError("The recovery ODT package is incomplete.")
            if archive.read("mimetype") != ODT_MIMETYPE.encode("ascii") or archive.testzip() is not None:
                raise ValueError("The recovery item is not a valid ODT document.")
            ElementTree.fromstring(archive.read("content.xml"))
            ElementTree.fromstring(archive.read("META-INF/manifest.xml"))
    except (OSError, KeyError, zipfile.BadZipFile, ElementTree.ParseError) as exc:
        raise ValueError("The recovery ODT package could not be verified.") from exc
    return resolved


def capture_trash_document_version(root: Path, trash_path: str) -> str:
    return hashlib.sha256(_existing_trash_document(Path(root).resolve(), trash_path).read_bytes()).hexdigest()


def capture_file_version(root: Path, relative_path: str) -> str:
    """Capture a note's current version before an approval request is presented."""
    target = _existing_note(Path(root).resolve(), relative_path)
    data = target.read_bytes()
    if len(data) > 50_000:
        raise ValueError("The note is larger than the 50 KB agent update limit.")
    return hashlib.sha256(data).hexdigest()


def _existing_trash_note(root: Path, trash_path: str) -> Path:
    """Resolve one generated Markdown recovery item without following links."""
    if not isinstance(trash_path, str) or not re.fullmatch(
        r"\.trash/[0-9]+-[0-9a-f]{8}-[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.md",
        trash_path,
    ):
        raise ValueError("The recovery path is not a valid workspace note trash item.")
    root = Path(root).resolve()
    trash = root / ".trash"
    if trash.is_symlink() or not trash.is_dir():
        raise ValueError("The workspace recovery folder is unavailable or unsafe.")
    candidate = root / trash_path
    if candidate.is_symlink() or not candidate.is_file():
        raise FileNotFoundError("The selected recoverable note does not exist.")
    resolved = candidate.resolve(strict=True)
    try:
        resolved.relative_to(trash.resolve())
    except ValueError as exc:
        raise ValueError("The recovery item escaped the workspace trash folder.") from exc
    return resolved


def capture_trash_file_version(root: Path, trash_path: str) -> str:
    """Capture a deleted note's current version before restore approval."""
    target = _existing_trash_note(Path(root).resolve(), trash_path)
    data = target.read_bytes()
    if len(data) > 50_000:
        raise ValueError("The recoverable note is larger than the 50 KB agent limit.")
    return hashlib.sha256(data).hexdigest()


def _inside_root(root: Path, relative_path: str) -> Path:
    _validate_relative_path(relative_path)
    target = (root / relative_path).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError("Requested file resolves outside this workspace.") from exc
    return target


def execute_workspace_tool(tool_name: str, arguments: dict, root: Path) -> dict:
    args = validate_tool_input(tool_name, arguments)
    root = Path(root).resolve()
    if tool_name in {"mailbox.search_inbox", "mailbox.read_message"}:
        raise ValueError("Mailbox tools must execute through the authenticated Sovereign Mailbox plugin runtime.")
    if tool_name.startswith("developer."):
        from .local_developer import execute_local_developer_tool
        return execute_local_developer_tool(tool_name, args, root, lambda: None)
    if tool_name == "workspace.list_files":
        files = []
        for item in root.rglob("*"):
            if len(files) >= 100:
                break
            if not item.is_file():
                continue
            if _sensitive_workspace_path(item.relative_to(root)):
                continue
            resolved = item.resolve()
            try:
                relative = resolved.relative_to(root).as_posix()
            except ValueError:
                continue
            if resolved.suffix.casefold() in ALLOWED_LIST_EXTENSIONS or item.name.casefold() in ALLOWED_SPECIAL_FILENAMES:
                files.append(relative)
        return {"tool": tool_name, "files": sorted(files), "count": len(files)}
    if tool_name == "workspace.search_files":
        query = args["query"].casefold()
        matches = []
        scanned = 0
        for item in root.rglob("*"):
            scanned += 1
            if scanned > 5000:
                break
            if not item.is_file():
                continue
            if _sensitive_workspace_path(item.relative_to(root)):
                continue
            resolved = item.resolve()
            try:
                relative = resolved.relative_to(root).as_posix()
            except ValueError:
                continue
            if (resolved.suffix.casefold() in ALLOWED_LIST_EXTENSIONS or item.name.casefold() in ALLOWED_SPECIAL_FILENAMES) and query in item.name.casefold():
                matches.append(relative)
        matches = sorted(set(matches))
        limit = args["limit"]
        return {
            "tool": tool_name, "query": args["query"],
            "matches": matches[:limit], "count": min(len(matches), limit),
            "truncated": len(matches) > limit or scanned > 5000,
            "scan_limit_reached": scanned > 5000,
        }
    if tool_name == "workspace.read_file":
        target = _inside_root(root, args["path"])
        if not target.is_file():
            raise FileNotFoundError("The requested file does not exist in this agent workspace.")
        with target.open("rb") as handle:
            data = handle.read(MAX_TEXT_BYTES + 1)
        if len(data) > MAX_TEXT_BYTES:
            raise ValueError("The requested file is larger than the 1 MB read limit.")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("The requested file is not valid UTF-8 text.") from exc
        return {"tool": tool_name, "path": args["path"], "content": text, "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest()}
    if tool_name == "workspace.create_note":
        target = _inside_root(root, args["filename"])
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(args["content"])
        return {"tool": tool_name, "path": args["filename"],
                "bytes": target.stat().st_size, "created": True}
    if tool_name == "workspace.create_document":
        from .document_generation import create_verified_odt
        return create_verified_odt(root, args["filename"], args["content"])
    if tool_name == "workspace.update_document":
        target = _existing_document(root, args["path"])
        current = target.read_bytes()
        current_hash = hashlib.sha256(current).hexdigest()
        if not args.get("expected_sha256") or current_hash != args["expected_sha256"]:
            raise ValueError("The document changed after approval was prepared; no changes were made. Read it again and create a new approval.")
        from .document_generation import _document_xml, _manifest_xml, ODT_MIMETYPE, _verify_package
        import zipfile
        history = _managed_folder(root, ".history")
        backup = history / (str(time.time_ns()) + "-" + uuid4().hex[:8] + "-" + target.name + ".bak")
        with backup.open("xb") as handle:
            handle.write(current)
            handle.flush()
            os.fsync(handle.fileno())
        temporary = target.with_name("." + target.name + "." + uuid4().hex + ".tmp")
        try:
            with zipfile.ZipFile(temporary, "x") as archive:
                archive.writestr("mimetype", ODT_MIMETYPE, compress_type=zipfile.ZIP_STORED)
                archive.writestr("content.xml", _document_xml(args["content"]), compress_type=zipfile.ZIP_DEFLATED)
                archive.writestr("META-INF/manifest.xml", _manifest_xml(), compress_type=zipfile.ZIP_DEFLATED)
            descriptor = os.open(temporary, os.O_RDWR)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            _verify_package(temporary, _document_xml(args["content"]))
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        data = target.read_bytes()
        return {"tool": tool_name, "path": args["path"], "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "backup_path": backup.relative_to(root).as_posix(), "updated": True}
    if tool_name == "workspace.delete_document":
        target = _existing_document(root, args["path"])
        current = target.read_bytes()
        current_hash = hashlib.sha256(current).hexdigest()
        if not args.get("expected_sha256") or current_hash != args["expected_sha256"]:
            raise ValueError("The document changed after approval was prepared; no changes were made. Read it again and create a new approval.")
        trash = _managed_folder(root, ".trash")
        moved = trash / (str(time.time_ns()) + "-" + uuid4().hex[:8] + "-" + target.name)
        target.replace(moved)
        return {"tool": tool_name, "path": args["path"],
                "trash_path": moved.relative_to(root).as_posix(),
                "sha256": current_hash, "deleted": True, "recoverable": True}
    if tool_name == "workspace.restore_document":
        source = _existing_trash_document(root, args["trash_path"])
        current = source.read_bytes()
        current_hash = hashlib.sha256(current).hexdigest()
        if not args.get("expected_sha256") or current_hash != args["expected_sha256"]:
            raise ValueError("The recovery document changed after approval was prepared; no changes were made. Inspect it and create a new approval.")
        folder = root / "documents"
        target = root / args["path"]
        if folder.is_symlink() or not folder.is_dir():
            raise ValueError("The workspace documents folder is unavailable or unsafe.")
        if target.is_symlink() or target.exists():
            raise FileExistsError("A file already exists at the original document path; restore will not overwrite it.")
        os.link(source, target)
        source.unlink()
        return {"tool": tool_name, "path": args["path"], "trash_path": args["trash_path"],
                "sha256": current_hash, "restored": True}
    if tool_name == "workspace.update_note":
        target = _existing_note(root, args["path"])
        current = target.read_bytes()
        current_hash = hashlib.sha256(current).hexdigest()
        if not args.get("expected_sha256") or current_hash != args["expected_sha256"]:
            raise ValueError("The note changed after approval was prepared; no changes were made. Read it again and create a new approval.")
        history = _managed_folder(root, ".history")
        backup = history / (str(time.time_ns()) + "-" + uuid4().hex[:8] + "-" + target.name + ".bak")
        with backup.open("xb") as handle:
            handle.write(current)
        temporary = target.with_name("." + target.name + "." + uuid4().hex + ".tmp")
        new_data = args["content"].encode("utf-8")
        try:
            with temporary.open("xb") as handle:
                handle.write(new_data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        return {"tool": tool_name, "path": args["path"], "bytes": len(new_data),
                "sha256": hashlib.sha256(new_data).hexdigest(),
                "backup_path": backup.relative_to(root).as_posix(), "updated": True}
    if tool_name == "workspace.delete_note":
        target = _existing_note(root, args["path"])
        current = target.read_bytes()
        current_hash = hashlib.sha256(current).hexdigest()
        if not args.get("expected_sha256") or current_hash != args["expected_sha256"]:
            raise ValueError("The note changed after approval was prepared; no changes were made. Read it again and create a new approval.")
        trash = _managed_folder(root, ".trash")
        moved = trash / (str(time.time_ns()) + "-" + uuid4().hex[:8] + "-" + target.name)
        target.replace(moved)
        return {"tool": tool_name, "path": args["path"],
                "trash_path": moved.relative_to(root).as_posix(),
                "sha256": current_hash, "deleted": True, "recoverable": True}
    if tool_name == "workspace.restore_note":
        source = _existing_trash_note(root, args["trash_path"])
        current = source.read_bytes()
        current_hash = hashlib.sha256(current).hexdigest()
        if not args.get("expected_sha256") or current_hash != args["expected_sha256"]:
            raise ValueError("The recovery copy changed after approval was prepared; no changes were made. Inspect it and create a new approval.")
        target = root / args["path"]
        current_parent = root
        for part in Path(args["path"]).parts[:-1]:
            current_parent = current_parent / part
            if current_parent.is_symlink():
                raise ValueError("Symbolic links cannot be used in a note restore path.")
        parent = target.parent.resolve()
        try:
            parent.relative_to(root)
        except ValueError as exc:
            raise ValueError("The restore destination escaped this workspace.") from exc
        if not parent.is_dir():
            raise FileNotFoundError("The original note folder no longer exists.")
        if target.exists() or target.is_symlink():
            raise FileExistsError("A file already exists at the original note path; restore will not overwrite it.")
        os.link(source, target)
        source.unlink()
        return {
            "tool": tool_name, "path": args["path"], "trash_path": args["trash_path"],
            "sha256": current_hash, "restored": True,
        }
    if tool_name == "workspace.draw_illustration":
        return render_workspace_illustration(root, args)
    if tool_name == "workspace.pencil_sketch":
        return create_pencil_sketch(root, args)
    raise ValueError("This agent tool is not registered.")


def verify_workspace_tool(tool_name: str, arguments: dict, result: dict, root: Path) -> tuple[bool, str, str]:
    root = Path(root).resolve()
    if tool_name == "browser.read_public_page":
        text = result.get("text")
        passed = (
            result.get("status") == "read"
            and result.get("read_only") is True
            and result.get("content_trust") == "untrusted_external_web_content"
            and result.get("browser_credentials_accessed") is False
            and result.get("cookies_sent") is False
            and result.get("scripts_executed") is False
            and isinstance(result.get("url"), str)
            and isinstance(result.get("title"), str)
            and isinstance(text, str) and len(text) <= 12000
        )
        return passed, "One public page was read as bounded, untrusted text without browser state or active content.", "public-page:" + hashlib.sha256(str(result.get("url", "")).encode()).hexdigest()[:16]
    if tool_name == "mailbox.search_inbox":
        messages = result.get("messages")
        passed = (
            result.get("read_only") is True
            and result.get("content_trust") == "untrusted_external_email"
            and isinstance(messages, list)
            and len(messages) <= arguments.get("limit", 10)
            and result.get("count") == len(messages)
            and all(isinstance(item, dict) and isinstance(item.get("id"), str) for item in messages)
        )
        return passed, "Mailbox search returned bounded, read-only message metadata.", "mailbox-search-count:" + str(result.get("count", 0))
    if tool_name == "mailbox.read_message":
        body = result.get("body")
        passed = (
            result.get("read_only") is True
            and result.get("content_trust") == "untrusted_external_email"
            and result.get("attachments_included") is False
            and result.get("id") == arguments.get("message_id")
            and isinstance(body, str) and len(body) <= 12000
        )
        return passed, "One selected mailbox message was read without downloading attachments or changing the mailbox.", "mailbox-message:" + hashlib.sha256(str(arguments.get("message_id", "")).encode()).hexdigest()[:16]
    if tool_name == "workspace.list_files":
        passed = isinstance(result.get("files"), list) and result.get("count") == len(result["files"])
        return passed, "A scoped file listing was returned.", "file-count:" + str(result.get("count", 0))
    if tool_name == "workspace.search_files":
        matches = result.get("matches")
        passed = (
            isinstance(matches, list)
            and result.get("count") == len(matches)
            and len(matches) <= arguments.get("limit", 25)
            and all(isinstance(path, str) and not Path(path).is_absolute()
                    and ".." not in Path(path).parts for path in matches)
        )
        return passed, "Matching filenames were returned from the active workspace only.", "search-count:" + str(result.get("count", 0))
    if tool_name == "workspace.read_file":
        target = _inside_root(root, arguments["path"])
        passed = target.is_file() and target.stat().st_size == result.get("bytes")
        return passed, "The requested workspace file was read within the size limit.", arguments["path"]
    if tool_name == "workspace.create_note":
        target = _inside_root(root, arguments["filename"])
        passed = target.is_file() and target.read_text(encoding="utf-8") == arguments["content"]
        return passed, "The new note was read back and matched the approved content.", arguments["filename"]
    if tool_name == "workspace.create_document":
        import zipfile
        from .document_generation import _document_xml, _manifest_xml
        relative = result.get("path", "")
        if not isinstance(relative, str) or not re.fullmatch(
            r"documents/[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.odt", relative
        ):
            return False, "The document receipt contains an invalid workspace-relative path.", ""
        candidate = root / relative
        if candidate.is_symlink() or candidate.parent.is_symlink():
            return False, "The document path contains a symbolic link.", relative
        target = candidate.resolve()
        try:
            target.relative_to(root.resolve())
        except ValueError:
            return False, "The document escaped the workspace.", ""
        try:
            with zipfile.ZipFile(target, "r") as archive:
                content_xml = archive.read("content.xml")
                valid = (
                    archive.read("mimetype") == b"application/vnd.oasis.opendocument.text"
                    and content_xml == _document_xml(arguments["content"])
                    and archive.read("META-INF/manifest.xml") == _manifest_xml()
                    and archive.testzip() is None
                )
        except (OSError, KeyError, zipfile.BadZipFile, ValueError):
            valid = False
        passed = (
            valid and target.is_file()
            and hashlib.sha256(target.read_bytes()).hexdigest() == result.get("sha256")
            and result.get("created") is True
            and result.get("format") == "ODT"
        )
        return passed, "The ODT document content, package and workspace location were read back and verified.", relative
    if tool_name in {
        "paint.open_workspace_image", "gimp.open_workspace_image",
        "krita.open_workspace_image", "inkscape.open_workspace_image",
        "photoshop.open_workspace_image",
    }:
        source_path = root / arguments["path"]
        editable_relative = result.get("editable_copy_path")
        if not isinstance(editable_relative, str) or not editable_relative or "\\\\" in editable_relative:
            return False, "The image editor did not return a safe editable-copy path.", ""
        editable_path = root / editable_relative
        try:
            for candidate in (source_path, editable_path):
                candidate.resolve(strict=True).relative_to(root.resolve())
                current = root
                for part in candidate.relative_to(root).parts:
                    current = current / part
                    if current.is_symlink():
                        raise ValueError("Symbolic links are not allowed in editor handoff paths.")
            source_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()
            editable_hash = hashlib.sha256(editable_path.read_bytes()).hexdigest()
        except (OSError, ValueError):
            return False, "The source image or editable copy is missing or escaped the workspace.", ""
        passed = (
            result.get("status") == "opened"
            and result.get("window_verified") is True
            and result.get("source_path") == arguments["path"]
            and result.get("source_sha256") == source_hash
            and result.get("editable_copy_sha256") == editable_hash
            and result.get("original_preserved") is True
            and result.get("workspace_file_access_granted") is False
            and isinstance(result.get("process_id"), int)
            and bool(result.get("application"))
            and result.get("scope") == "one verified raster image in the active workspace; original preserved"
        )
        return passed, "The approved image was opened in the selected local editor, the visible window was verified, and the original and editable copy were independently hashed.", editable_relative
    if tool_name == "documents.open_workspace_odt":
        relative = arguments.get("path")
        target = root / relative if isinstance(relative, str) else root / "__invalid__"
        try:
            target.resolve(strict=True).relative_to((root / "documents").resolve(strict=True))
            safe_file = target.is_file() and not target.is_symlink()
        except (OSError, ValueError):
            safe_file = False
        passed = (
            safe_file
            and result.get("status") == "opened"
            and result.get("opened") is True
            and result.get("window_verified") is True
            and result.get("path") == relative
            and isinstance(result.get("process_id"), int)
            and result.get("workspace_file_access_granted") is False
            and result.get("scope") == "one integrity-checked office document in the active workspace"
        )
        return passed, "The approved workspace document was opened in its local editor and its visible application window was verified.", relative or ""
    if tool_name == "workspace.update_document":
        target = _existing_document(root, arguments["path"])
        backup = (root / result.get("backup_path", "")).resolve()
        try:
            backup.relative_to((root / ".history").resolve())
        except ValueError:
            return False, "The document update backup escaped the workspace history folder.", ""
        passed = (
            target.is_file() and not target.is_symlink()
            and hashlib.sha256(target.read_bytes()).hexdigest() == result.get("sha256")
            and backup.is_file() and not backup.is_symlink()
            and hashlib.sha256(backup.read_bytes()).hexdigest() == arguments.get("expected_sha256")
            and result.get("updated") is True
        )
        return passed, "The approved ODT update was verified and the previous document version was preserved.", arguments["path"]
    if tool_name == "workspace.delete_document":
        original = root / arguments["path"]
        moved = _existing_trash_document(root, result.get("trash_path", ""))
        passed = (
            not original.exists() and moved.is_file()
            and hashlib.sha256(moved.read_bytes()).hexdigest() == arguments.get("expected_sha256")
            and result.get("recoverable") is True
        )
        return passed, "The approved ODT document was moved to workspace recovery storage.", result.get("trash_path", "")
    if tool_name == "workspace.restore_document":
        target = root / arguments["path"]
        source = root / arguments["trash_path"]
        try:
            _existing_document(root, arguments["path"])
            source.resolve().relative_to((root / ".trash").resolve())
        except (ValueError, FileNotFoundError):
            return False, "The restored document or recovery receipt escaped its approved workspace folder or failed package validation.", ""
        passed = (
            target.is_file() and not target.is_symlink()
            and hashlib.sha256(target.read_bytes()).hexdigest() == result.get("sha256")
            and result.get("sha256") == arguments.get("expected_sha256")
            and result.get("restored") is True
            and not source.exists() and not source.is_symlink()
        )
        return passed, "The deleted ODT document was restored to its original workspace path and verified.", arguments["path"]
    if tool_name == "workspace.update_note":
        target = _existing_note(root, arguments["path"])
        backup = (root / result.get("backup_path", "")).resolve()
        try:
            backup.relative_to(root)
        except ValueError:
            return False, "The update backup escaped the workspace.", ""
        passed = (
            target.is_file()
            and hashlib.sha256(target.read_bytes()).hexdigest() == result.get("sha256")
            and backup.is_file()
            and hashlib.sha256(backup.read_bytes()).hexdigest() == arguments.get("expected_sha256")
        )
        return passed, "The approved note update was verified and the previous version was preserved.", arguments["path"]
    if tool_name == "workspace.delete_note":
        original = root / arguments["path"]
        moved = (root / result.get("trash_path", "")).resolve()
        try:
            moved.relative_to(root)
        except ValueError:
            return False, "The recovery copy escaped the workspace.", ""
        passed = (
            not original.exists()
            and moved.is_file()
            and hashlib.sha256(moved.read_bytes()).hexdigest() == arguments.get("expected_sha256")
            and result.get("recoverable") is True
        )
        return passed, "The approved note was moved to the workspace recovery folder.", result.get("trash_path", "")
    if tool_name == "workspace.restore_note":
        target = root / arguments["path"]
        trash_folder = root / ".trash"
        source = root / arguments["trash_path"]
        try:
            target.resolve().relative_to(root)
            source.resolve().relative_to(trash_folder.resolve())
        except ValueError:
            return False, "The restored note or recovery receipt escaped the active workspace.", ""
        source_absent = (
            trash_folder.is_dir() and not trash_folder.is_symlink()
            and not source.exists() and not source.is_symlink()
        )
        passed = (
            target.is_file() and not target.is_symlink()
            and hashlib.sha256(target.read_bytes()).hexdigest() == result.get("sha256")
            and result.get("sha256") == arguments.get("expected_sha256")
            and result.get("restored") is True
            and source_absent
        )
        return passed, "The deleted note was restored to its original workspace path and verified.", arguments["path"]
    if tool_name == "workspace.pencil_sketch":
        target = root / result.get("path", "")
        source = root / arguments["path"]
        try:
            target.resolve().relative_to((root / "paint").resolve())
            source.resolve().relative_to((root / "paint").resolve())
        except ValueError:
            return False, "The sketch or source escaped the workspace Paint folder.", ""
        try:
            data = target.read_bytes()
            valid = (
                target.is_file() and not target.is_symlink()
                and data[:2] == b"BM" and len(data) == result.get("bytes")
                and hashlib.sha256(data).hexdigest() == result.get("sha256")
                and source.is_file() and result.get("original_preserved") is True
                and result.get("created") is True
            )
        except OSError:
            valid = False
        return valid, "The pencil sketch was read back and verified; the source image was preserved.", result.get("path", "")
    if tool_name == "workspace.draw_illustration":
        target = (root / result.get("path", "")).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            return False, "The generated illustration escaped the workspace.", ""
        passed = (
            target.is_file()
            and target.suffix.casefold() == ".bmp"
            and target.read_bytes()[:2] == b"BM"
            and hashlib.sha256(target.read_bytes()).hexdigest() == result.get("sha256")
            and result.get("created") is True
        )
        return passed, "The original BMP illustration was saved and verified inside the active workspace.", result.get("path", "")
    if tool_name == "developer.git.init":
        project = (root / arguments["project_path"]).resolve()
        try:
            project.relative_to(root.resolve())
        except ValueError:
            return False, "The Git project escaped the active workspace.", ""
        metadata = project / ".git"
        passed = result.get("status") == "initialized" and result.get("exit_code") == 0 and result.get("git_metadata_created") is True and metadata.is_dir() and not metadata.is_symlink() and result.get("network_access") is False
        return passed, "A local Git repository was initialized inside the selected workspace project without network access.", "git-init:" + str(result.get("project_path", ""))
    if tool_name == "developer.git.status":
        passed = result.get("status") == "ok" and result.get("exit_code") == 0 and result.get("read_only") is True and result.get("network_access") is False and isinstance(result.get("git_status"), str)
        return passed, "The selected workspace Git working tree was inspected without changing it or accessing the network.", "git-status:" + str(result.get("exit_code"))
    if tool_name == "developer.python.syntax_check":
        passed = result.get("status") == "passed" and result.get("read_only") is True and result.get("code_executed") is False and isinstance(result.get("files_checked"), int) and result.get("error_count") == 0 and result.get("error_count") == len(result.get("errors", []))
        return passed, "Python source files were parsed without executing project code.", "python-syntax:" + str(result.get("files_checked"))
    if tool_name == "developer.python.tests":
        passed = result.get("status") == "passed" and result.get("exit_code") == 0 and result.get("project_code_executed") is True and isinstance(result.get("tests_discovered"), int) and result.get("tests_discovered") > 0 and isinstance(result.get("output_tail"), str) and len(result.get("output_tail", "")) <= 12000
        return passed, "The approved Python unittest suite discovered and passed tests within the selected workspace project.", "python-tests:" + str(result.get("exit_code"))
    if tool_name == "media.vlc.open_workspace_video":
        passed = (
            result.get("status") == "opened"
            and result.get("window_verified") is True
            and result.get("path") == arguments.get("path")
            and result.get("network_access") is False
            and isinstance(result.get("process_id"), int)
        )
        return passed, "VLC opened the selected workspace media file and its visible window was verified.", "vlc-window:" + str(result.get("process_id"))
    if tool_name == "media.ffmpeg.convert_video":
        output_path = result.get("output_path", "")
        output_file = (root / output_path).resolve() if isinstance(output_path, str) else root / "__invalid__"
        try:
            output_file.relative_to((root / "media").resolve())
            output_exists = output_file.is_file() and not (root / output_path).is_symlink()
        except ValueError:
            output_exists = False
        passed = (
            output_exists
            and result.get("status") == "converted"
            and result.get("output_verified") is True
            and result.get("path") == arguments.get("path")
            and isinstance(output_path, str) and output_path.startswith("media/")
            and result.get("network_access") is False
            and isinstance(result.get("output_bytes"), int)
            and 16 <= result.get("output_bytes", 0) <= 512 * 1024 * 1024
            and isinstance(result.get("output_sha256"), str)
            and re.fullmatch(r"[a-f0-9]{64}", result.get("output_sha256", "")) is not None
        )
        return passed, "FFmpeg created and verified a new bounded MP4 inside the active workspace without network access or overwriting the source.", "ffmpeg-output:" + str(output_path)
    if tool_name == "developer.node.tests":
        passed = result.get("status") == "passed" and result.get("exit_code") == 0 and result.get("project_code_executed") is True and isinstance(result.get("tests_discovered"), int) and result.get("tests_discovered") > 0 and isinstance(result.get("output_tail"), str) and len(result.get("output_tail", "")) <= 12000
        return passed, "The approved Node built-in test runner discovered and passed tests within the selected workspace project.", "node-tests:" + str(result.get("exit_code"))
    if tool_name == "developer.node.syntax_check":
        passed = result.get("status") == "passed" and result.get("exit_code") == 0 and result.get("read_only") is True and result.get("code_executed") is False and result.get("path") == arguments.get("path")
        return passed, "The selected JavaScript source file passed through Node's syntax-only check.", "node-syntax:" + str(result.get("exit_code"))
    if tool_name == "github.repository.inspect":
        passed = (
            result.get("verified") is True
            and result.get("repository") == arguments.get("repository")
            and isinstance(result.get("default_branch"), str)
            and bool(result.get("default_branch"))
            and isinstance(result.get("html_url"), str)
            and result["html_url"].startswith("https://github.com/")
        )
        return passed, "GitHub repository metadata was read from the workspace allowlist.", "github-repository:" + str(result.get("repository", ""))
    if tool_name == "github.repository.tree":
        entries = result.get("entries")
        passed = (
            result.get("verified") is True
            and result.get("repository") == arguments.get("repository")
            and result.get("ref") == arguments.get("ref")
            and isinstance(entries, list) and len(entries) <= 150
            and all(isinstance(item, dict) and isinstance(item.get("path"), str)
                    and not item["path"].startswith("/") and ".." not in item["path"].split("/")
                    for item in entries)
            and result.get("total_count", 0) >= len(entries)
        )
        return passed, "A bounded repository file tree was read without exposing secret paths.", "github-tree:" + str(result.get("repository", "")) + ":" + str(result.get("ref", ""))
    if tool_name == "github.file.read":
        content = result.get("content")
        passed = (
            result.get("verified") is True
            and result.get("repository") == arguments.get("repository")
            and result.get("ref") == arguments.get("ref")
            and result.get("path") == arguments.get("path")
            and isinstance(content, str) and len(content.encode("utf-8")) <= 40_000
            and result.get("size") == len(content.encode("utf-8"))
            and isinstance(result.get("sha"), str) and len(result["sha"]) >= 20
        )
        return passed, "The selected GitHub source file was read as bounded UTF-8 text.", "github-file:" + str(result.get("repository", "")) + ":" + str(result.get("path", ""))
    if tool_name == "github.checks.read":
        checks = result.get("checks")
        passed = (
            result.get("verified") is True
            and result.get("repository") == arguments.get("repository")
            and result.get("ref") == arguments.get("ref")
            and isinstance(checks, list) and len(checks) <= 50
            and result.get("total_count", 0) >= len(checks)
        )
        return passed, "GitHub check-run summaries were read from the workspace allowlist.", "github-checks:" + str(result.get("repository", "")) + ":" + str(result.get("ref", ""))
    if tool_name == "github.branch.create":
        branch = result.get("branch")
        passed = (
            result.get("verified") is True
            and result.get("repository") == arguments.get("repository")
            and branch == arguments.get("branch")
            and isinstance(result.get("commit_sha"), str)
            and len(result["commit_sha"]) >= 20
            and branch.startswith("sovereignos/")
        )
        return passed, "The isolated GitHub development branch was read back and matched its approved base.", "github-branch:" + str(branch or "")
    if tool_name == "github.commit.create":
        files = result.get("files")
        passed = (
            result.get("verified") is True
            and result.get("repository") == arguments.get("repository")
            and result.get("branch") == arguments.get("branch")
            and result.get("file_count") == len(arguments.get("files", []))
            and isinstance(files, list) and len(files) == result.get("file_count")
            and set(files) == {item.get("path") for item in arguments.get("files", []) if isinstance(item, dict)}
            and isinstance(result.get("commit_sha"), str)
            and len(result["commit_sha"]) >= 20
        )
        return passed, "The GitHub branch head was read back and matched the approved commit.", "github-commit:" + str(result.get("commit_sha", ""))
    if tool_name.startswith("publishing.post."):
        passed = (
            result.get("verified") is True
            and result.get("provider") == arguments.get("provider")
            and isinstance(result.get("post_id"), (str, int))
            and bool(str(result.get("post_id")))
            and result.get("status") in {"draft", "publish", "published", "future", "scheduled"}
            and (tool_name != "publishing.post.publish" or result.get("status") in {"publish", "published"})
            and (tool_name != "publishing.post.create_draft" or result.get("status") == "draft")
            and (tool_name != "publishing.post.schedule" or result.get("status") in {"future", "scheduled"})
        )
        return passed, "The publishing provider returned a verified remote post ID and state.", "published-post:" + str(result.get("post_id", ""))
    if tool_name == "extensions.environment.inspect":
        passed = isinstance(result.get("installed"), bool) and result.get("activated") is False
        return passed, "The workspace extension environment was inspected without loading extension code.", "extension-inspect:" + str(arguments.get("plugin_id"))
    if tool_name == "extensions.dependencies.install":
        from .extension_environments import validate_requirements_lock
        expected_count = len(validate_requirements_lock(arguments["requirements_lock"]))
        passed = result.get("ready") is True and result.get("installed") is True and result.get("activated") is False and result.get("package_count") == expected_count
        return passed, "Hash-pinned dependencies were installed in a workspace-only environment and passed pip check; no extension code was loaded.", "extension-installed:" + str(arguments.get("plugin_id"))
    if tool_name == "extensions.environment.remove":
        passed = result.get("removed") is True
        return passed, "The SovereignOS-owned workspace extension environment was removed.", "extension-removed:" + str(arguments.get("plugin_id"))
    if tool_name == "extensions.node.environment.inspect":
        passed = isinstance(result.get("installed"), bool) and result.get("activated") is False
        return passed, "The workspace npm environment was inspected without loading extension code.", "node-extension-inspect:" + str(arguments.get("plugin_id"))
    if tool_name == "extensions.node.dependencies.install":
        passed = result.get("ready") is True and result.get("installed") is True and result.get("activated") is False and result.get("lifecycle_scripts") == "disabled"
        return passed, "Integrity-verified npm dependencies were installed with lifecycle scripts disabled; extension code was not loaded.", "node-extension-installed:" + str(arguments.get("plugin_id"))
    if tool_name == "extensions.node.environment.remove":
        passed = result.get("removed") is True
        return passed, "The SovereignOS-owned workspace npm environment was removed.", "node-extension-removed:" + str(arguments.get("plugin_id"))
    if tool_name == "github.pull_request.create":
        url = result.get("url")
        passed = (
            result.get("verified") is True
            and result.get("repository") == arguments.get("repository")
            and result.get("head") == arguments.get("head")
            and result.get("base") == arguments.get("base")
            and result.get("draft") is True
            and isinstance(result.get("number"), int)
            and isinstance(url, str) and url.startswith("https://github.com/")
        )
        return passed, "GitHub confirmed creation of the requested draft pull request.", "github-pull-request:" + str(result.get("number", ""))
    return False, "No verification rule is registered for this tool.", ""
