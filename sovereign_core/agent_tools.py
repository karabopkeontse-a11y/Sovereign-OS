"""Least-privilege local tools for the SovereignOS agent runtime.

All filesystem access is confined to one workspace's dedicated agent_workspace folder.
No shell, process, network, or arbitrary host-filesystem tools are registered here.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
import os
import re
import time
from pathlib import Path, PurePosixPath
from uuid import uuid4
from urllib.parse import urlsplit

from .paint_canvas import create_pencil_sketch, render_workspace_illustration, validate_drawing_spec


MAX_TEXT_BYTES = 1_000_000
MAX_DOCUMENT_BYTES = 25_000_000
DOCUMENT_EXTENSIONS = {".odt", ".docx", ".xlsx", ".pptx"}
ALLOWED_READ_EXTENSIONS = {".md", ".txt", ".json", ".csv"}
ALLOWED_LIST_EXTENSIONS = ALLOWED_READ_EXTENSIONS | {".bmp", ".png", ".jpg", ".jpeg", ".odt", ".docx", ".xlsx", ".pptx"}
TOOLS = {
    "workspace.list_files": "read_only",
    "workspace.search_files": "read_only",
    "workspace.list_recovery_items": "read_only",
    "workspace.read_file": "read_only",
    "workspace.create_note": "external_effect",
    "workspace.create_document": "external_effect",
    "workspace.update_document": "external_effect",
    "workspace.archive_document": "high_impact",
    "workspace.restore_document": "high_impact",
    "workspace.update_note": "external_effect",
    "workspace.delete_note": "external_effect",
    "workspace.restore_note": "external_effect",
    "workspace.draw_illustration": "external_effect",
    "workspace.pencil_sketch": "external_effect",
    "image.generate_cloud": "external_effect",
    "documents.open_workspace_odt": "external_effect",
    "paint.open_workspace_image": "external_effect",
    "gimp.open_workspace_image": "external_effect",
    "krita.open_workspace_image": "external_effect",
    "mailbox.search_inbox": "read_only",
    "mailbox.read_message": "read_only",
    "browser.read_public_page": "read_only",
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
    if tool_name == "image.generate_cloud":
        from .image_generation import validate_image_request
        return validate_image_request(arguments)
    if tool_name in {
        "documents.open_workspace_odt", "paint.open_workspace_image",
        "gimp.open_workspace_image", "krita.open_workspace_image",
    }:
        if not isinstance(arguments, dict) or set(arguments) != {"path"}:
            raise ValueError("Desktop handoff requires exactly one workspace-relative path.")
        path = arguments.get("path")
        if not isinstance(path, str) or not path or len(path) > 240 or "\\" in path or "\x00" in path:
            raise ValueError("Desktop handoff path must be a safe workspace-relative path.")
        relative = PurePosixPath(path)
        if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts):
            raise ValueError("Desktop handoff paths cannot be absolute or traverse parent folders.")
        if tool_name == "documents.open_workspace_odt":
            if len(relative.parts) != 2 or relative.parts[0] != "documents" or relative.suffix.lower() not in {".odt", ".docx", ".xlsx", ".pptx"}:
                raise ValueError("Choose one supported office document from the active workspace documents folder.")
        else:
            if (
                relative.parts[0] != "paint"
                or len(relative.parts) not in {2, 3}
                or (len(relative.parts) == 3 and relative.parts[1] != "ai-generated")
                or relative.suffix.lower() not in {".bmp", ".png", ".jpg", ".jpeg"}
            ):
                raise ValueError("Choose one supported image from the active workspace Paint folder.")
        return {"path": relative.as_posix()}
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
    if tool_name == "workspace.list_files":
        if arguments:
            raise ValueError("workspace.list_files takes no arguments.")
        return {}
    if tool_name == "workspace.list_recovery_items":
        if arguments:
            raise ValueError("workspace.list_recovery_items takes no arguments.")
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
        if any(part in {".trash", ".history"} for part in Path(arguments["path"]).parts):
            raise ValueError("Internal recovery and history folders cannot be read directly.")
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
            r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.(?:odt|docx)", filename,
            flags=re.IGNORECASE,
        ):
            raise ValueError("Document filename must be a simple .odt or .docx filename.")
        if not isinstance(content, str) or not content.strip() or len(content.encode("utf-8")) > 50_000:
            raise ValueError("Document content must be non-empty and no larger than 50 KB.")
        if "\x00" in content:
            raise ValueError("Document content contains an invalid null character.")
        return {"filename": filename, "content": content}
    if tool_name == "workspace.update_document":
        if set(arguments) - {"path", "content", "expected_sha256"} or not {"path", "content"}.issubset(arguments):
            raise ValueError("workspace.update_document requires path and content; expected_sha256 is supplied by the server.")
        path, content = arguments["path"], arguments["content"]
        if (
            not isinstance(path, str) or not path or len(path) > 240
            or "\\" in path or "\x00" in path
        ):
            raise ValueError("Document path must be a safe workspace-relative path.")
        relative = PurePosixPath(path)
        if (
            relative.is_absolute() or len(relative.parts) != 2
            or relative.parts[0] != "documents"
            or any(part in {"", ".", ".."} for part in relative.parts)
            or relative.suffix.casefold() not in {".odt", ".docx"}
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.(?:odt|docx)", relative.name, re.IGNORECASE)
        ):
            raise ValueError("Only one existing ODT or DOCX in the workspace documents folder can be updated.")
        if not isinstance(content, str) or not content.strip() or len(content.encode("utf-8")) > 50_000 or "\x00" in content:
            raise ValueError("Updated document content must be non-empty text no larger than 50 KB.")
        expected = arguments.get("expected_sha256")
        if expected is not None and (
            not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)
        ):
            raise ValueError("expected_sha256 must be a lowercase SHA-256 digest.")
        result = {"path": relative.as_posix(), "content": content}
        if expected is not None:
            result["expected_sha256"] = expected
        return result
    if tool_name == "workspace.archive_document":
        if set(arguments) - {"path", "expected_sha256"} or "path" not in arguments:
            raise ValueError("workspace.archive_document requires a path; expected_sha256 is supplied by the server.")
        path = arguments["path"]
        if not isinstance(path, str) or not path or len(path) > 240 or "\\" in path or "\x00" in path:
            raise ValueError("Document path must be a safe workspace-relative path.")
        relative = PurePosixPath(path)
        if (
            relative.is_absolute() or len(relative.parts) != 2
            or relative.parts[0] != "documents"
            or any(part in {"", ".", ".."} for part in relative.parts)
            or relative.suffix.casefold() not in DOCUMENT_EXTENSIONS
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.(?:odt|docx|xlsx|pptx)", relative.name, re.IGNORECASE)
        ):
            raise ValueError("Choose one supported workspace document to move to recoverable trash.")
        expected = arguments.get("expected_sha256")
        if expected is not None and (
            not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)
        ):
            raise ValueError("expected_sha256 must be a lowercase SHA-256 digest.")
        result = {"path": relative.as_posix()}
        if expected is not None:
            result["expected_sha256"] = expected
        return result
    if tool_name == "workspace.restore_document":
        if set(arguments) - {"trash_path", "expected_sha256", "original_path"} or "trash_path" not in arguments:
            raise ValueError("workspace.restore_document requires trash_path; version and destination are supplied by the server.")
        trash_path = arguments["trash_path"]
        if not isinstance(trash_path, str) or not re.fullmatch(
            r"\.trash/[0-9]{1,30}-[a-f0-9]{8}-[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.(?:odt|docx|xlsx|pptx)",
            trash_path, re.IGNORECASE,
        ):
            raise ValueError("Choose one managed office document from the active workspace recovery folder.")
        expected = arguments.get("expected_sha256")
        if expected is not None and (
            not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)
        ):
            raise ValueError("expected_sha256 must be a lowercase SHA-256 digest.")
        result = {"trash_path": trash_path}
        if expected is not None:
            result["expected_sha256"] = expected
        original_path = arguments.get("original_path")
        if original_path is not None:
            relative = PurePosixPath(original_path) if isinstance(original_path, str) else PurePosixPath("")
            if (
                relative.is_absolute() or len(relative.parts) != 2
                or relative.parts[0] != "documents"
                or any(part in {"", ".", ".."} for part in relative.parts)
                or relative.suffix.casefold() not in DOCUMENT_EXTENSIONS
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.(?:odt|docx|xlsx|pptx)", relative.name, re.IGNORECASE)
            ):
                raise ValueError("The captured restore destination must be a safe office document path.")
            result["original_path"] = relative.as_posix()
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
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.md", Path(path).name):
            raise ValueError("The note must have a portable filename before it can be moved to recovery.")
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
        if set(arguments) - {"trash_path", "expected_sha256"} or "trash_path" not in arguments:
            raise ValueError("workspace.restore_note requires a trash_path; expected_sha256 is supplied by the server.")
        trash_path = arguments["trash_path"]
        if not isinstance(trash_path, str) or not re.fullmatch(
            r"\.trash/[0-9]{1,30}-[a-f0-9]{8}-[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.md",
            trash_path,
        ):
            raise ValueError("Choose one Markdown note from the active workspace recovery folder.")
        expected = arguments.get("expected_sha256")
        if expected is not None and (
            not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)
        ):
            raise ValueError("expected_sha256 must be a lowercase SHA-256 digest.")
        result = {"trash_path": trash_path}
        if expected is not None:
            result["expected_sha256"] = expected
        return result
    if tool_name == "workspace.draw_illustration":
        return validate_drawing_spec(arguments)
    if tool_name == "workspace.update_document":
        try:
            target = _existing_document(root, arguments["path"])
            backup = root / result.get("backup_path", "")
            history = root / ".history"
            backup.resolve().relative_to(history.resolve())
            passed = (
                not history.is_symlink() and not backup.is_symlink()
                and backup.parent == history and backup.is_file()
                and hashlib.sha256(target.read_bytes()).hexdigest() == result.get("sha256")
                and hashlib.sha256(backup.read_bytes()).hexdigest() == arguments.get("expected_sha256")
                and result.get("path") == arguments.get("path")
                and result.get("previous_sha256") == arguments.get("expected_sha256")
                and result.get("updated") is True
                and result.get("workspace_scoped") is True
                and result.get("workspace_file_access_granted") is False
            )
        except (OSError, ValueError, TypeError, KeyError):
            passed = False
        return passed, "The approved office document was updated and read back; the previous version is preserved in workspace history.", str(arguments.get("path", ""))
    if tool_name == "workspace.archive_document":
        try:
            original = _document_target(root, arguments["path"], must_exist=False)
            moved = root / result.get("trash_path", "")
            trash = root / ".trash"
            moved.resolve().relative_to(trash.resolve())
            metadata_path = moved.with_name(moved.name + ".meta.json")
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            digest = hashlib.sha256(moved.read_bytes()).hexdigest()
            passed = (
                not trash.is_symlink() and not moved.is_symlink()
                and not metadata_path.is_symlink()
                and moved.parent == trash and moved.is_file()
                and result.get("path") == arguments.get("path")
                and not original.exists()
                and digest == arguments.get("expected_sha256")
                and metadata.get("format") == "sovereign-workspace-document-recovery-v1"
                and metadata.get("original_path") == arguments.get("path")
                and metadata.get("sha256") == digest
                and result.get("archived") is True
                and result.get("recoverable") is True
                and result.get("workspace_scoped") is True
                and result.get("workspace_file_access_granted") is False
            )
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            passed = False
        return passed, "The office document was moved to workspace recovery storage with matching metadata; it was not permanently erased.", str(result.get("trash_path", ""))
    if tool_name == "workspace.restore_document":
        try:
            target = _existing_document(root, result.get("path", ""))
            source = root / arguments["trash_path"]
            source.resolve().relative_to((root / ".trash").resolve())
            passed = (
                not source.exists() and not source.is_symlink()
                and result.get("path") == arguments.get("original_path")
                and target.is_file() and not target.is_symlink()
                and hashlib.sha256(target.read_bytes()).hexdigest() == result.get("sha256")
                and result.get("restored") is True
                and result.get("workspace_scoped") is True
                and result.get("workspace_file_access_granted") is False
            )
        except (OSError, ValueError, TypeError, KeyError):
            passed = False
        return passed, "The office document was restored to its original workspace path without overwriting another file.", str(result.get("path", ""))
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


def _validate_relative_path(relative_path: str) -> None:
    if not relative_path or "\x00" in relative_path or "\\" in relative_path:
        raise ValueError("Use a non-empty relative path with forward slashes.")
    candidate = Path(relative_path)
    if candidate.is_absolute() or any(part in {"", ".", ".."} for part in candidate.parts):
        raise ValueError("Absolute paths and parent-directory traversal are not allowed.")
    if candidate.suffix.casefold() not in ALLOWED_READ_EXTENSIONS:
        raise ValueError("Only Markdown, text, JSON and CSV files can be read.")


def _existing_note(root: Path, relative_path: str) -> Path:
    _validate_relative_path(relative_path)
    if Path(relative_path).suffix.casefold() != ".md":
        raise ValueError("Only Markdown notes can be updated or deleted.")
    if any(part in {".trash", ".history"} for part in Path(relative_path).parts):
        raise ValueError("Internal recovery and history folders cannot be edited or deleted directly.")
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


def _document_target(root: Path, relative_path: str, *, must_exist: bool) -> Path:
    root = Path(root).resolve()
    if (
        not isinstance(relative_path, str) or not relative_path
        or len(relative_path) > 240 or "\\" in relative_path or "\x00" in relative_path
    ):
        raise ValueError("Document path must be a safe workspace-relative path.")
    relative = PurePosixPath(relative_path)
    if (
        relative.is_absolute() or len(relative.parts) != 2
        or relative.parts[0] != "documents"
        or any(part in {"", ".", ".."} for part in relative.parts)
        or relative.suffix.casefold() not in DOCUMENT_EXTENSIONS
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.(?:odt|docx|xlsx|pptx)", relative.name, re.IGNORECASE)
    ):
        raise ValueError("Choose one supported document directly inside this workspace's documents folder.")
    folder = root / "documents"
    if folder.is_symlink():
        raise ValueError("The workspace documents folder cannot be a symbolic link.")
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / relative.name
    if target.is_symlink():
        raise ValueError("Workspace documents cannot be symbolic links.")
    resolved = target.resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError("Requested document resolves outside this workspace.") from exc
    if must_exist and not resolved.is_file():
        raise FileNotFoundError("The requested document does not exist in this workspace.")
    return resolved


def _existing_document(root: Path, relative_path: str) -> Path:
    return _document_target(root, relative_path, must_exist=True)


def capture_document_version(root: Path, relative_path: str) -> str:
    """Capture one existing office document's exact version before approval."""
    target = _existing_document(Path(root).resolve(), relative_path)
    if target.stat().st_size > MAX_DOCUMENT_BYTES:
        raise ValueError("The document is larger than the 25 MB agent update limit.")
    data = target.read_bytes()
    return hashlib.sha256(data).hexdigest()


def capture_document_recovery_details(root: Path, trash_path: str) -> dict:
    """Capture the exact recovery version and its approved original path."""
    args = validate_tool_input("workspace.restore_document", {"trash_path": trash_path})
    root = Path(root).resolve()
    trash = _managed_folder(root, ".trash")
    candidate = root / args["trash_path"]
    if candidate.parent != trash or candidate.is_symlink():
        raise ValueError("Recovery item must be a regular file directly inside workspace trash.")
    target = candidate.resolve()
    try:
        target.relative_to(trash)
    except ValueError as exc:
        raise ValueError("Recovery item escaped the active workspace trash folder.") from exc
    if target.parent != trash or not target.is_file():
        raise FileNotFoundError("The selected recovery item is no longer available.")
    if target.stat().st_size > MAX_DOCUMENT_BYTES:
        raise ValueError("The recovery document is larger than the 25 MB restore limit.")
    data = target.read_bytes()
    metadata_path = target.with_name(target.name + ".meta.json")
    if metadata_path.is_symlink() or (metadata_path.exists() and not metadata_path.is_file()):
        raise ValueError("Recovery metadata must be a regular, non-linked file.")
    metadata_data = metadata_path.read_bytes() if metadata_path.is_file() else b""
    if not metadata_data:
        raise ValueError("The recovery document has no managed metadata.")
    metadata = json.loads(metadata_data.decode("utf-8"))
    if (
        not isinstance(metadata, dict)
        or metadata.get("format") != "sovereign-workspace-document-recovery-v1"
        or metadata.get("sha256") != hashlib.sha256(data).hexdigest()
    ):
        raise ValueError("Recovery document metadata does not match the saved document.")
    original_path = metadata.get("original_path")
    _document_target(root, original_path, must_exist=False)
    return {
        "expected_sha256": hashlib.sha256(data + b"\\0" + metadata_data).hexdigest(),
        "original_path": original_path,
    }


def capture_document_recovery_version(root: Path, trash_path: str) -> str:
    """Capture the exact recovery version for compatibility with version-only callers."""
    return capture_document_recovery_details(root, trash_path)["expected_sha256"]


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


def capture_file_version(root: Path, relative_path: str) -> str:
    """Capture a note's current version before an approval request is presented."""
    target = _existing_note(Path(root).resolve(), relative_path)
    data = target.read_bytes()
    if len(data) > 50_000:
        raise ValueError("The note is larger than the 50 KB agent update limit.")
    return hashlib.sha256(data).hexdigest()


def capture_recovery_version(root: Path, trash_path: str) -> str:
    """Capture one managed trashed note version before a restore approval."""
    args = validate_tool_input("workspace.restore_note", {"trash_path": trash_path})
    root = Path(root).resolve()
    trash = _managed_folder(root, ".trash")
    candidate = root / args["trash_path"]
    if candidate.parent != trash or candidate.is_symlink():
        raise ValueError("Recovery item must be a regular file directly inside workspace trash.")
    target = candidate.resolve()
    try:
        target.relative_to(trash)
    except ValueError as exc:
        raise ValueError("Recovery item escaped the active workspace trash folder.") from exc
    if target.parent != trash or not target.is_file():
        raise FileNotFoundError("The selected recovery item is no longer available.")
    data = target.read_bytes()
    if len(data) > 50_000:
        raise ValueError("The recovery item is larger than the 50 KB restore limit.")
    metadata_path = target.with_name(target.name + ".meta.json")
    if metadata_path.is_symlink() or (
        metadata_path.exists() and not metadata_path.is_file()
    ):
        raise ValueError("Recovery metadata must be a regular, non-linked file.")
    metadata_data = metadata_path.read_bytes() if metadata_path.is_file() else b""
    return (
        hashlib.sha256(data + b"\0" + metadata_data).hexdigest()
        if metadata_data else hashlib.sha256(data).hexdigest()
    )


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
    if tool_name == "workspace.list_files":
        files = []
        for item in root.rglob("*"):
            if len(files) >= 100:
                break
            if not item.is_file():
                continue
            if any(part in {".trash", ".history"} for part in item.relative_to(root).parts):
                continue
            resolved = item.resolve()
            try:
                relative = resolved.relative_to(root).as_posix()
            except ValueError:
                continue
            if resolved.suffix.casefold() in ALLOWED_LIST_EXTENSIONS:
                files.append(relative)
        return {"tool": tool_name, "files": sorted(files), "count": len(files)}
    if tool_name == "workspace.list_recovery_items":
        trash = _managed_folder(root, ".trash")
        items = []
        for item in sorted(trash.iterdir(), key=lambda entry: entry.name):
            if len(items) >= 100:
                break
            if item.is_symlink() or not item.is_file():
                continue
            match = re.fullmatch(
                r"([0-9]{1,30})-([a-f0-9]{8})-(.+\.(?:md|odt|docx|xlsx|pptx))", item.name, re.IGNORECASE
            )
            if not match:
                continue
            stat = item.stat()
            original_path = match.group(3)
            metadata_path = item.with_name(item.name + ".meta.json")
            if metadata_path.is_file() and not metadata_path.is_symlink():
                try:
                    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                    candidate_path = metadata.get("original_path")
                    if isinstance(candidate_path, str):
                        suffix = Path(candidate_path).suffix.casefold()
                        if suffix == ".md":
                            _validate_relative_path(candidate_path)
                            original_path = candidate_path
                        elif suffix in DOCUMENT_EXTENSIONS:
                            _document_target(root, candidate_path, must_exist=False)
                            original_path = candidate_path
                except (OSError, ValueError, TypeError):
                    pass
            items.append({
                "trash_path": ".trash/" + item.name,
                "original_filename": Path(original_path).name,
                "original_path": original_path,
                "kind": "document" if Path(original_path).suffix.casefold() in DOCUMENT_EXTENSIONS else "note",
                "bytes": stat.st_size,
                "deleted_at": stat.st_mtime,
            })
        return {"tool": tool_name, "items": items, "count": len(items)}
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
            if any(part in {".trash", ".history"} for part in item.relative_to(root).parts):
                continue
            resolved = item.resolve()
            try:
                relative = resolved.relative_to(root).as_posix()
            except ValueError:
                continue
            if resolved.suffix.casefold() in ALLOWED_LIST_EXTENSIONS and query in item.name.casefold():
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
        import zipfile
        from xml.sax.saxutils import escape
        folder = root / "documents"
        if folder.is_symlink():
            raise ValueError("The workspace documents folder cannot be a symbolic link.")
        folder.mkdir(parents=True, exist_ok=True)
        folder = folder.resolve()
        folder.relative_to(root)
        target = folder / args["filename"]
        if target.is_symlink():
            raise ValueError("A workspace document cannot be a symbolic link.")
        lines = args["content"].splitlines() or [args["content"]]
        if target.suffix.casefold() == ".odt":
            paragraphs = "".join(
                "<text:p>" + escape(line) + "</text:p>" for line in lines
            )
            document_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<office:document-content '
                'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
                'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
                'office:version="1.2"><office:body><office:text>'
                + paragraphs + '</office:text></office:body></office:document-content>'
            )
            manifest_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<manifest:manifest '
                'xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" '
                'manifest:version="1.2">'
                '<manifest:file-entry manifest:full-path="/" '
                'manifest:media-type="application/vnd.oasis.opendocument.text"/>'
                '<manifest:file-entry manifest:full-path="content.xml" '
                'manifest:media-type="text/xml"/></manifest:manifest>'
            )
            with zipfile.ZipFile(target, "x") as archive:
                archive.writestr(
                    "mimetype", "application/vnd.oasis.opendocument.text",
                    compress_type=zipfile.ZIP_STORED,
                )
                archive.writestr("content.xml", document_xml, compress_type=zipfile.ZIP_DEFLATED)
                archive.writestr("META-INF/manifest.xml", manifest_xml, compress_type=zipfile.ZIP_DEFLATED)
            document_format = "ODT"
        else:
            paragraphs = "".join(
                '<w:p><w:r><w:t xml:space="preserve">' + escape(line)
                + "</w:t></w:r></w:p>" for line in lines
            )
            document_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body>' + paragraphs
                + '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
                '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
                'w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>'
                '</w:body></w:document>'
            )
            content_types = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/word/document.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                '</Types>'
            )
            relationships = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
                'Target="word/document.xml"/></Relationships>'
            )
            with zipfile.ZipFile(target, "x") as archive:
                archive.writestr("[Content_Types].xml", content_types, compress_type=zipfile.ZIP_DEFLATED)
                archive.writestr("_rels/.rels", relationships, compress_type=zipfile.ZIP_DEFLATED)
                archive.writestr("word/document.xml", document_xml, compress_type=zipfile.ZIP_DEFLATED)
            document_format = "DOCX"
        data = target.read_bytes()
        return {
            "tool": tool_name, "path": "documents/" + target.name,
            "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "created": True, "format": document_format,
        }
    if tool_name == "workspace.update_document":
        target = _existing_document(root, args["path"])
        if target.stat().st_size > MAX_DOCUMENT_BYTES:
            raise ValueError("The document is larger than the 25 MB update limit.")
        current = target.read_bytes()
        current_hash = hashlib.sha256(current).hexdigest()
        if not args.get("expected_sha256") or current_hash != args["expected_sha256"]:
            raise ValueError("The document changed after approval was prepared; no changes were made. Read it again and create a new approval.")
        temp_name = "update-" + uuid4().hex + target.suffix
        temp_target = target.parent / temp_name
        try:
            execute_workspace_tool(
                "workspace.create_document",
                {"filename": temp_name, "content": args["content"]},
                root,
            )
            new_data = temp_target.read_bytes()
        finally:
            temp_target.unlink(missing_ok=True)
        history = _managed_folder(root, ".history")
        backup = history / (str(time.time_ns()) + "-" + uuid4().hex[:8] + "-" + target.name + ".bak")
        with backup.open("xb") as handle:
            handle.write(current)
            handle.flush()
            os.fsync(handle.fileno())
        temporary = target.with_name("." + target.name + "." + uuid4().hex + ".tmp")
        try:
            with temporary.open("xb") as handle:
                handle.write(new_data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        return {
            "tool": tool_name, "path": args["path"], "bytes": len(new_data),
            "sha256": hashlib.sha256(new_data).hexdigest(),
            "previous_sha256": current_hash,
            "backup_path": backup.relative_to(root).as_posix(),
            "updated": True, "workspace_scoped": True,
            "workspace_file_access_granted": False,
        }
    if tool_name == "workspace.archive_document":
        target = _existing_document(root, args["path"])
        if target.stat().st_size > MAX_DOCUMENT_BYTES:
            raise ValueError("The document is larger than the 25 MB recovery limit.")
        current = target.read_bytes()
        current_hash = hashlib.sha256(current).hexdigest()
        if not args.get("expected_sha256") or current_hash != args["expected_sha256"]:
            raise ValueError("The document changed after approval was prepared; no changes were made. Read it again and create a new approval.")
        trash = _managed_folder(root, ".trash")
        moved = trash / (str(time.time_ns()) + "-" + uuid4().hex[:8] + "-" + target.name)
        metadata_path = moved.with_name(moved.name + ".meta.json")
        metadata = {
            "original_path": args["path"], "sha256": current_hash,
            "format": "sovereign-workspace-document-recovery-v1",
        }
        metadata_data = json.dumps(metadata, sort_keys=True).encode("utf-8")
        with metadata_path.open("xb") as handle:
            handle.write(metadata_data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            target.replace(moved)
        except OSError:
            metadata_path.unlink(missing_ok=True)
            raise
        return {
            "tool": tool_name, "path": args["path"],
            "trash_path": moved.relative_to(root).as_posix(),
            "sha256": current_hash, "archived": True, "recoverable": True,
            "workspace_scoped": True, "workspace_file_access_granted": False,
        }
    if tool_name == "workspace.restore_document":
        trash = _managed_folder(root, ".trash")
        source_candidate = root / args["trash_path"]
        if source_candidate.parent != trash or source_candidate.is_symlink():
            raise ValueError("Recovery item must be a regular file directly inside workspace trash.")
        source = source_candidate.resolve()
        try:
            source.relative_to(trash)
        except ValueError as exc:
            raise ValueError("Recovery item escaped the active workspace trash folder.") from exc
        if source.parent != trash or not source.is_file():
            raise FileNotFoundError("The selected recovery document is no longer available.")
        if source.stat().st_size > MAX_DOCUMENT_BYTES:
            raise ValueError("The recovery document is larger than the 25 MB restore limit.")
        current = source.read_bytes()
        current_hash = hashlib.sha256(current).hexdigest()
        metadata_path = source.with_name(source.name + ".meta.json")
        if metadata_path.is_symlink() or (metadata_path.exists() and not metadata_path.is_file()):
            raise ValueError("Recovery metadata must be a regular, non-linked file.")
        metadata_data = metadata_path.read_bytes() if metadata_path.is_file() else b""
        expected_version = hashlib.sha256(current + b"\\0" + metadata_data).hexdigest()
        if not metadata_data or not args.get("expected_sha256") or expected_version != args["expected_sha256"]:
            raise ValueError("The recovery document changed after approval was prepared; no restore was made.")
        metadata = json.loads(metadata_data.decode("utf-8"))
        if (
            not isinstance(metadata, dict)
            or metadata.get("format") != "sovereign-workspace-document-recovery-v1"
            or metadata.get("sha256") != current_hash
        ):
            raise ValueError("Recovery document metadata does not match the saved document.")
        if metadata.get("original_path") != args.get("original_path"):
            raise ValueError("The recovery item's original destination changed after approval was prepared.")
        target = _document_target(root, metadata.get("original_path"), must_exist=False)
        if target.exists() or target.is_symlink():
            raise FileExistsError("A document already exists at the original path; restore will not overwrite it.")
        source.replace(target)
        metadata_path.unlink(missing_ok=True)
        return {
            "tool": tool_name, "path": metadata["original_path"],
            "sha256": current_hash, "restored": True,
            "workspace_scoped": True, "workspace_file_access_granted": False,
        }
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
        metadata_path = moved.with_name(moved.name + ".meta.json")
        metadata = {
            "original_path": args["path"],
            "sha256": current_hash,
            "format": "sovereign-workspace-recovery-v1",
        }
        with metadata_path.open("x", encoding="utf-8") as handle:
            json.dump(metadata, handle, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            target.replace(moved)
        except OSError:
            metadata_path.unlink(missing_ok=True)
            raise
        return {"tool": tool_name, "path": args["path"],
                "trash_path": moved.relative_to(root).as_posix(),
                "sha256": current_hash, "deleted": True, "recoverable": True}
    if tool_name == "workspace.restore_note":
        trash = _managed_folder(root, ".trash")
        source_candidate = root / args["trash_path"]
        if source_candidate.parent != trash or source_candidate.is_symlink():
            raise ValueError("Recovery item must be a regular file directly inside workspace trash.")
        source = source_candidate.resolve()
        try:
            source.relative_to(trash)
        except ValueError as exc:
            raise ValueError("Recovery item escaped the active workspace trash folder.") from exc
        if source.parent != trash or not source.is_file():
            raise FileNotFoundError("The selected recovery item is no longer available.")
        current = source.read_bytes()
        current_hash = hashlib.sha256(current).hexdigest()
        match = re.fullmatch(r"[0-9]{1,30}-[a-f0-9]{8}-(.+\.md)", source.name)
        if not match:
            raise ValueError("The recovery item has an invalid managed filename.")
        filename = match.group(1)
        metadata_path = source.with_name(source.name + ".meta.json")
        if metadata_path.is_symlink() or (
            metadata_path.exists() and not metadata_path.is_file()
        ):
            raise ValueError("Recovery metadata must be a regular, non-linked file.")
        metadata_data = metadata_path.read_bytes() if metadata_path.is_file() else b""
        approval_hash = (
            hashlib.sha256(current + b"\0" + metadata_data).hexdigest()
            if metadata_data else current_hash
        )
        if not args.get("expected_sha256") or approval_hash != args["expected_sha256"]:
            raise ValueError("The recovery item or its original-path metadata changed after approval; no changes were made.")
        if metadata_data:
            try:
                metadata = json.loads(metadata_data.decode("utf-8"))
            except (UnicodeDecodeError, ValueError) as exc:
                raise ValueError("Recovery metadata is invalid; the note was not restored.") from exc
            original_path = metadata.get("original_path")
            if (
                metadata.get("format") != "sovereign-workspace-recovery-v1"
                or metadata.get("sha256") != current_hash
                or not isinstance(original_path, str)
            ):
                raise ValueError("Recovery metadata does not match the selected note.")
            _validate_relative_path(original_path)
            if (
                Path(original_path).suffix.casefold() != ".md"
                or any(part in {".trash", ".history"} for part in Path(original_path).parts)
            ):
                raise ValueError("Recovery metadata does not identify a user-owned Markdown note.")
        else:
            original_path = filename
        target = root / original_path
        current_parent = root
        for part in Path(original_path).parts[:-1]:
            current_parent = current_parent / part
            if current_parent.is_symlink():
                raise ValueError("A symbolic link blocks restoration to the original folder.")
            current_parent.mkdir(exist_ok=True)
        if target.exists() or target.is_symlink():
            raise FileExistsError("A file with the original name already exists; nothing was restored.")
        with target.open("xb") as handle:
            handle.write(current)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            source.unlink()
        except OSError:
            target.unlink(missing_ok=True)
            raise
        try:
            metadata_path.unlink(missing_ok=True)
        except OSError:
            # The note is safely restored; an orphaned sidecar is ignored by recovery scans.
            pass
        return {"tool": tool_name, "path": original_path, "trash_path": args["trash_path"],
                "sha256": current_hash, "restored": True, "recoverable": True}
    if tool_name == "workspace.draw_illustration":
        return render_workspace_illustration(root, args)
    if tool_name == "workspace.pencil_sketch":
        return create_pencil_sketch(root, args)
    raise ValueError("This agent tool is not registered.")


def verify_workspace_tool(tool_name: str, arguments: dict, result: dict, root: Path) -> tuple[bool, str, str]:
    root = Path(root).resolve()
    if tool_name == "documents.open_workspace_odt":
        try:
            relative = arguments.get("path")
            target = _inside_root(root, relative)
            documents_root = root / "documents"
            target.resolve().relative_to(documents_root.resolve())
            digest = hashlib.sha256(target.read_bytes()).hexdigest()
            passed = (
                not documents_root.is_symlink()
                and target.is_file() and not target.is_symlink()
                and result.get("status") == "opened"
                and result.get("opened") is True
                and result.get("path") == relative
                and result.get("source_sha256") == digest
                and isinstance(result.get("process_id"), int)
                and result.get("process_id") > 0
                and result.get("workspace_scoped") is True
                and result.get("workspace_file_access_granted") is False
                and result.get("application") in {"LibreOffice Writer", "LibreOffice Calc", "LibreOffice Impress"}
            )
        except (OSError, ValueError, TypeError, KeyError):
            passed = False
        return passed, "The selected macro-free workspace document was integrity-checked and the approved office application launch was accepted.", str(arguments.get("path", ""))
    if tool_name in {"paint.open_workspace_image", "gimp.open_workspace_image", "krita.open_workspace_image"}:
        try:
            source_relative = arguments.get("path")
            source = _inside_root(root, result.get("source_path"))
            editable = _inside_root(root, result.get("editable_copy_path"))
            paint_root = root / "paint"
            source.resolve().relative_to(paint_root.resolve())
            editable.resolve().relative_to(paint_root.resolve())
            source_bytes = source.read_bytes()
            editable_bytes = editable.read_bytes()
            source_digest = hashlib.sha256(source_bytes).hexdigest()
            editable_digest = hashlib.sha256(editable_bytes).hexdigest()
            image_format = result.get("image_format")
            if image_format == "PNG":
                from .image_generation import _validated_png
                dimensions = _validated_png(source_bytes)
            elif image_format in {"JPEG", "JPG"}:
                from .image_generation import _validated_jpeg
                dimensions = _validated_jpeg(source_bytes)
            elif image_format == "BMP" and source_bytes[:2] == b"BM" and len(source_bytes) >= 54:
                import struct
                width, height = struct.unpack_from("<ii", source_bytes, 18)
                dimensions = (width, abs(height))
            else:
                dimensions = None
            application, editor_id = {
                "paint.open_workspace_image": ("Microsoft Paint", "paint"),
                "gimp.open_workspace_image": ("GIMP", "gimp"),
                "krita.open_workspace_image": ("Krita", "krita"),
            }[tool_name]
            image_dimensions = result.get("image_dimensions") or {}
            passed = (
                not paint_root.is_symlink()
                and not source.is_symlink() and not editable.is_symlink()
                and source.is_file() and editable.is_file()
                and source != editable and source.parent == editable.parent
                and source.suffix.casefold() == editable.suffix.casefold()
                and editable.stem.startswith(source.stem + "-" + editor_id + "-edit-")
                and dimensions == (image_dimensions.get("width"), image_dimensions.get("height"))
                and result.get("image_format") == source.suffix.lstrip(".").upper()
                and source_digest == editable_digest
                and result.get("status") == "opened"
                and result.get("source_path") == source_relative
                and result.get("source_sha256") == source_digest
                and result.get("editable_copy_sha256") == editable_digest
                and result.get("application") == application
                and isinstance(result.get("process_id"), int)
                and result.get("process_id") > 0
                and result.get("original_preserved") is True
                and result.get("workspace_file_access_granted") is False
            )
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            passed = False
        return passed, "The original workspace image and separate editable copy were read back and hash-verified before reporting the approved editor launch.", str(result.get("editable_copy_path", ""))
    if tool_name == "image.generate_cloud":
        from .image_generation import _validated_jpeg, _validated_png
        relative = result.get("path")
        try:
            target = _inside_root(root, relative)
            paint_root = root / "paint"
            target.resolve().relative_to(paint_root.resolve())
            manifest_path = target.with_name(target.name + ".provenance.json")
            manifest_path.resolve().relative_to(paint_root.resolve())
            if (
                paint_root.is_symlink() or target.is_symlink()
                or manifest_path.is_symlink() or not target.is_file()
                or not manifest_path.is_file()
            ):
                raise ValueError("Image or provenance sidecar is missing or unsafe.")
            image_bytes = target.read_bytes()
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            digest = hashlib.sha256(image_bytes).hexdigest()
            image_format = result.get("format")
            if image_format == "PNG":
                dimensions = _validated_png(image_bytes)
            elif image_format == "JPEG":
                dimensions = _validated_jpeg(image_bytes)
            elif image_format == "BMP" and image_bytes[:2] == b"BM" and len(image_bytes) >= 54:
                import struct
                width, height = struct.unpack_from("<ii", image_bytes, 18)
                dimensions = (width, abs(height))
            else:
                dimensions = None
            passed = (
                isinstance(manifest, dict)
                and dimensions == (result.get("width"), result.get("height"))
                and result.get("status") == "created"
                and result.get("created") is True
                and result.get("read_back_verified") is True
                and result.get("provenance_verified") is True
                and result.get("workspace_scoped") is True
                and result.get("cloud_processing_confirmed") is True
                and result.get("paid_provider_contacted") is False
                and manifest.get("paid_provider_contacted") is False
                and result.get("sha256") == digest
                and result.get("bytes") == len(image_bytes)
                and manifest.get("schema_version") == 1
                and manifest.get("path") == relative
                and manifest.get("sha256") == digest
                and manifest.get("bytes") == len(image_bytes)
                and manifest.get("provider") == result.get("provider")
                and manifest.get("model") == result.get("model")
                and manifest.get("format") == image_format
                and manifest.get("width") == dimensions[0]
                and manifest.get("height") == dimensions[1]
                and manifest.get("asset_id") == result.get("asset_id")
                and manifest.get("version_number") == result.get("version_number")
                and manifest.get("parent_asset_path") == result.get("parent_asset_path")
                and manifest.get("parent_sha256") == result.get("parent_sha256")
                and manifest.get("prompt") == arguments.get("prompt")
                and manifest.get("prompt_sha256") == hashlib.sha256(
                    arguments.get("prompt", "").encode("utf-8")
                ).hexdigest()
                and manifest.get("cloud_processing_confirmed") is True
                and isinstance(result.get("asset_id"), str)
                and isinstance(result.get("version_number"), int)
            )
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
            passed = False
        return passed, "Generated image and workspace provenance sidecar were read back and matched the approved prompt, provider, dimensions and SHA-256 digest.", str(relative or "")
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
    if tool_name == "workspace.list_recovery_items":
        items = result.get("items")
        passed = (
            isinstance(items, list) and len(items) <= 100
            and result.get("count") == len(items)
            and all(
                isinstance(item, dict)
                and isinstance(item.get("trash_path"), str)
                and item["trash_path"].startswith(".trash/")
                and isinstance(item.get("original_filename"), str)
                and item["original_filename"].endswith(".md")
                and isinstance(item.get("bytes"), int)
                and isinstance(item.get("deleted_at"), (int, float))
                for item in items
            )
        )
        return passed, "Listed recoverable Markdown notes in the active workspace without reading their contents.", "recovery-count:" + str(result.get("count", 0))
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
        relative = result.get("path", "")
        target = (root / relative).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            return False, "The document escaped the workspace.", ""
        try:
            with zipfile.ZipFile(target, "r") as archive:
                if result.get("format") == "ODT":
                    valid = (
                        archive.read("mimetype") == b"application/vnd.oasis.opendocument.text"
                        and b"<office:document-content" in archive.read("content.xml")
                        and archive.testzip() is None
                    )
                elif result.get("format") == "DOCX":
                    valid = (
                        b"<w:document" in archive.read("word/document.xml")
                        and b"word/document.xml" in archive.read("_rels/.rels")
                        and archive.testzip() is None
                    )
                else:
                    valid = False
        except (OSError, KeyError, zipfile.BadZipFile):
            valid = False
        passed = (
            valid and target.is_file()
            and hashlib.sha256(target.read_bytes()).hexdigest() == result.get("sha256")
            and result.get("created") is True
        )
        return passed, "The " + str(result.get("format", "office")) + " document package was read back and verified inside the active workspace.", relative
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
        target = root / arguments["path"] if arguments.get("path") else root / result.get("path", "")
        source = root / arguments["trash_path"]
        try:
            target.resolve().relative_to(root)
            source.resolve().relative_to((root / ".trash").resolve())
        except ValueError:
            return False, "The restored note or recovery source escaped the active workspace.", ""
        passed = (
            target.is_file() and not target.is_symlink()
            and hashlib.sha256(target.read_bytes()).hexdigest() == result.get("sha256")
            and result.get("restored") is True
            and not source.exists()
        )
        return passed, "The approved note was restored and read back with its original content.", result.get("path", "")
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
    return False, "No verification rule is registered for this tool.", ""
