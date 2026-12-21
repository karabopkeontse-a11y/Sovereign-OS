"""Least-privilege local tools for the SovereignOS agent runtime.

All filesystem access is confined to one workspace's dedicated agent_workspace folder.
No shell, process, network, or arbitrary host-filesystem tools are registered here.
"""
from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Mapping
import os
import re
import time
import tempfile
import zipfile
from pathlib import Path
from uuid import uuid4
from urllib.parse import urlsplit

from .paint_canvas import create_pencil_sketch, render_workspace_illustration, validate_drawing_spec


MAX_TEXT_BYTES = 1_000_000
ALLOWED_READ_EXTENSIONS = {".md", ".txt", ".json", ".csv"}
ALLOWED_LIST_EXTENSIONS = ALLOWED_READ_EXTENSIONS | {".bmp", ".png", ".jpg", ".jpeg", ".odt", ".docx", ".xlsx", ".pptx"}
TOOLS = {
    "workspace.list_files": "read_only",
    "workspace.search_files": "read_only",
    "workspace.list_recovery_items": "read_only",
    "workspace.list_document_versions": "read_only",
    "workspace.restore_document_version": "external_effect",
    "workspace.read_file": "read_only",
    "workspace.create_note": "external_effect",
    "workspace.create_document": "external_effect",
    "workspace.update_note": "external_effect",
    "workspace.delete_note": "external_effect",
    "workspace.restore_note": "external_effect",
    "workspace.update_document": "external_effect",
    "workspace.delete_document": "external_effect",
    "workspace.restore_document": "external_effect",
    "workspace.draw_illustration": "external_effect",
    "workspace.pencil_sketch": "external_effect",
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
    if tool_name == "workspace.list_document_versions":
        if set(arguments) != {"path"} or not isinstance(arguments.get("path"), str):
            raise ValueError("workspace.list_document_versions requires one document path.")
        path = arguments["path"]
        _validate_relative_path(path)
        if Path(path).parent.as_posix() != "documents" or Path(path).suffix.casefold() not in {".odt", ".docx", ".xlsx", ".pptx"}:
            raise ValueError("Document history is available only for supported office documents directly inside the workspace documents folder.")
        return {"path": path}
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
        if Path(arguments["path"]).suffix.casefold() not in ALLOWED_READ_EXTENSIONS:
            raise ValueError("Only Markdown, text, JSON and CSV files can be read.")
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
            r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.(?:odt|docx|xlsx|pptx)", filename,
            flags=re.IGNORECASE,
        ):
            raise ValueError("Document filename must be a simple .odt, .docx, .xlsx or .pptx filename.")
        if not isinstance(content, str) or not content.strip() or len(content.encode("utf-8")) > 50_000:
            raise ValueError("Document content must be non-empty and no larger than 50 KB.")
        if "\x00" in content:
            raise ValueError("Document content contains an invalid null character.")
        return {"filename": filename, "content": content}
    if tool_name == "workspace.update_document":
        if set(arguments) - {"path", "content", "expected_sha256"} or not {"path", "content"}.issubset(arguments):
            raise ValueError("workspace.update_document requires path and replacement content.")
        path, content = arguments["path"], arguments["content"]
        _validate_relative_path(path)
        if Path(path).parent.as_posix() != "documents" or Path(path).suffix.casefold() not in {".odt", ".docx", ".xlsx", ".pptx"}:
            raise ValueError("Only supported office documents directly inside the workspace documents folder can be updated.")
        if not isinstance(content, str) or not content.strip() or len(content.encode("utf-8")) > 50_000 or "\x00" in content:
            raise ValueError("Replacement document content must be non-empty valid text no larger than 50 KB.")
        expected = arguments.get("expected_sha256")
        if expected is not None and (not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)):
            raise ValueError("expected_sha256 must be a lowercase SHA-256 digest.")
        result = {"path": path, "content": content}
        if expected is not None:
            result["expected_sha256"] = expected
        return result
    if tool_name == "workspace.delete_document":
        if set(arguments) - {"path", "expected_sha256"} or "path" not in arguments:
            raise ValueError("workspace.delete_document requires a path.")
        path = arguments["path"]
        _validate_relative_path(path)
        if Path(path).parent.as_posix() != "documents" or Path(path).suffix.casefold() not in {".odt", ".docx", ".xlsx", ".pptx"}:
            raise ValueError("Only supported office documents directly inside the workspace documents folder can be moved to recovery.")
        expected = arguments.get("expected_sha256")
        if expected is not None and (not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)):
            raise ValueError("expected_sha256 must be a lowercase SHA-256 digest.")
        result = {"path": path}
        if expected is not None:
            result["expected_sha256"] = expected
        return result
    if tool_name == "workspace.restore_document_version":
        if set(arguments) - {"history_path", "expected_sha256"} or "history_path" not in arguments:
            raise ValueError("workspace.restore_document_version requires one history_path.")
        history_path = arguments["history_path"]
        if not isinstance(history_path, str) or not re.fullmatch(
            r"\.history/[0-9]{1,30}-[a-f0-9]{8}-[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.(?:odt|docx|xlsx|pptx)",
            history_path, re.IGNORECASE,
        ):
            raise ValueError("Choose one supported office document version from the active workspace history.")
        expected = arguments.get("expected_sha256")
        if expected is not None and (
            not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)
        ):
            raise ValueError("expected_sha256 must be a lowercase SHA-256 digest.")
        result = {"history_path": history_path}
        if expected is not None:
            result["expected_sha256"] = expected
        return result
    if tool_name == "workspace.restore_document":
        if set(arguments) - {"trash_path", "expected_sha256"} or "trash_path" not in arguments:
            raise ValueError("workspace.restore_document requires a trash_path.")
        trash_path = arguments["trash_path"]
        if not isinstance(trash_path, str) or not re.fullmatch(r"\.trash/[0-9]{1,30}-[a-f0-9]{8}-[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.(?:odt|docx|xlsx|pptx)", trash_path, re.IGNORECASE):
            raise ValueError("Choose one office document from the active workspace recovery folder.")
        expected = arguments.get("expected_sha256")
        if expected is not None and (not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)):
            raise ValueError("expected_sha256 must be a lowercase SHA-256 digest.")
        result = {"trash_path": trash_path}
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


def capture_document_version(root: Path, relative_path: str) -> str:
    args = validate_tool_input("workspace.delete_document", {"path": relative_path})
    root = Path(root).resolve()
    candidate = root / args["path"]
    if candidate.is_symlink():
        raise ValueError("Workspace documents cannot be symbolic links.")
    target = _inside_root(root, args["path"])
    if not target.is_file():
        raise FileNotFoundError("The selected workspace document is unavailable.")
    if target.stat().st_size > 50 * 1024 * 1024:
        raise ValueError("Workspace documents larger than 50 MB cannot be changed.")
    return hashlib.sha256(target.read_bytes()).hexdigest()




def _validate_historical_office_package(data: bytes, suffix: str) -> None:
    """Validate a bounded, macro-free office archive before a history restore."""
    required = {
        ".odt": {"mimetype", "content.xml", "META-INF/manifest.xml"},
        ".docx": {"[Content_Types].xml", "_rels/.rels", "word/document.xml"},
        ".xlsx": {"[Content_Types].xml", "_rels/.rels", "xl/workbook.xml"},
        ".pptx": {"[Content_Types].xml", "_rels/.rels", "ppt/presentation.xml"},
    }
    if suffix not in required:
        raise ValueError("Historical office document is not a valid supported package.")
    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as archive:
            members = archive.infolist()
            if len(members) > 10000 or sum(item.file_size for item in members) > 200 * 1024 * 1024:
                raise ValueError("Historical office document exceeds safe archive limits.")
            for item in members:
                name = item.filename
                member_path = Path(name)
                if (
                    not name or "\\" in name or member_path.is_absolute()
                    or any(part in {"..", ""} for part in member_path.parts)
                ):
                    raise ValueError("Historical office document contains an unsafe archive path.")
                if (item.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError("Historical office document contains a symbolic link.")
            names = {item.filename for item in members}
            lowered_names = {name.casefold() for name in names}
            if not required[suffix].issubset(names):
                raise ValueError("Historical office document is not a valid supported package.")
            if suffix == ".odt":
                if archive.read("mimetype") != b"application/vnd.oasis.opendocument.text":
                    raise ValueError("Historical office document is not a valid supported package.")
                if any(name.startswith(("basic/", "scripts/")) for name in lowered_names):
                    raise ValueError("Macro-bearing historical office documents are not accepted.")
            else:
                if "[Content_Types].xml" not in names:
                    raise ValueError("Historical office document is not a valid supported package.")
                if any(
                    "vbaproject" in name
                    or name.startswith(("word/activex/", "xl/activex/", "ppt/activex/"))
                    for name in lowered_names
                ):
                    raise ValueError("Macro-bearing or ActiveX historical office documents are not accepted.")
            if archive.testzip() is not None:
                raise ValueError("Historical office document failed package integrity validation.")
    except (OSError, KeyError, zipfile.BadZipFile) as exc:
        raise ValueError("Historical office document is not a valid supported package.") from exc



def capture_document_history_version(root: Path, history_path: str) -> str:
    args = validate_tool_input(
        "workspace.restore_document_version", {"history_path": history_path}
    )
    root = Path(root).resolve()
    history = _managed_folder(root, ".history")
    candidate = root / args["history_path"]
    if candidate.parent != history or candidate.is_symlink() or not candidate.is_file():
        raise FileNotFoundError("The selected historical document version is unavailable.")
    metadata_path = candidate.with_name(candidate.name + ".meta.json")
    if metadata_path.is_symlink() or not metadata_path.is_file() or metadata_path.stat().st_size > 8192:
        raise ValueError("Historical document metadata is unavailable or invalid.")
    if candidate.stat().st_size > 50 * 1024 * 1024:
        raise ValueError("Historical documents larger than 50 MB cannot be restored.")
    data = candidate.read_bytes()
    metadata_data = metadata_path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    try:
        metadata = json.loads(metadata_data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError("Historical document metadata is invalid.") from exc
    if not isinstance(metadata, dict):
        raise ValueError("Historical document metadata must be an object.")
    original_path = metadata.get("original_path")
    if (
        metadata.get("format") != "sovereign-workspace-document-history-v1"
        or metadata.get("sha256") != digest
        or not isinstance(original_path, str)
    ):
        raise ValueError("Historical document metadata does not match the selected version.")
    _validate_relative_path(original_path)
    if (
        Path(original_path).parent.as_posix() != "documents"
        or Path(original_path).suffix.casefold() not in {".odt", ".docx", ".xlsx", ".pptx"}
    ):
        raise ValueError("Historical metadata does not identify a supported workspace document.")
    history_match = re.fullmatch(r"[0-9]{1,30}-[a-f0-9]{8}-(.+)", candidate.name)
    if not history_match or history_match.group(1) != Path(original_path).name:
        raise ValueError("Historical filename does not match its original workspace document.")
    target = _inside_workspace_office_document(root, original_path)
    if not target.is_file() or target.stat().st_size > 50 * 1024 * 1024:
        raise FileNotFoundError("The current workspace document is unavailable or too large.")
    current = target.read_bytes()
    return hashlib.sha256(data + b"\0" + metadata_data + b"\0" + current).hexdigest()


def capture_document_recovery_version(root: Path, trash_path: str) -> str:
    args = validate_tool_input("workspace.restore_document", {"trash_path": trash_path})
    trash = _managed_folder(Path(root).resolve(), ".trash")
    candidate = Path(root).resolve() / args["trash_path"]
    if candidate.parent != trash or candidate.is_symlink() or not candidate.is_file():
        raise FileNotFoundError("The selected recovery document is unavailable.")
    metadata_path = candidate.with_name(candidate.name + ".meta.json")
    if metadata_path.is_symlink() or (metadata_path.exists() and not metadata_path.is_file()):
        raise ValueError("Recovery metadata must be a regular file.")
    data = candidate.read_bytes()
    metadata = metadata_path.read_bytes() if metadata_path.is_file() else b""
    return hashlib.sha256(data + b"\0" + metadata).hexdigest()


def _inside_root(root: Path, relative_path: str) -> Path:
    _validate_relative_path(relative_path)
    target = (root / relative_path).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError("Requested file resolves outside this workspace.") from exc
    return target


def _inside_workspace_office_document(root: Path, relative_path: str) -> Path:
    """Resolve one office document without following workspace-folder symlinks."""
    _validate_relative_path(relative_path)
    relative = Path(relative_path)
    if (
        relative.parent.as_posix() != "documents"
        or relative.suffix.casefold() not in {".odt", ".docx", ".xlsx", ".pptx"}
    ):
        raise ValueError("Choose a supported office document directly inside the workspace documents folder.")
    documents = root / "documents"
    if documents.is_symlink():
        raise ValueError("The workspace documents folder cannot be a symbolic link.")
    if not documents.is_dir():
        raise FileNotFoundError("The workspace documents folder is unavailable.")
    candidate = documents / relative.name
    if candidate.is_symlink():
        raise ValueError("Workspace documents cannot be symbolic links.")
    target = candidate.resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError("Office document resolves outside the active workspace.") from exc
    if target.parent != documents.resolve():
        raise ValueError("Office document must remain directly inside the workspace documents folder.")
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
    if tool_name == "workspace.list_document_versions":
        history_candidate = root / ".history"
        if history_candidate.is_symlink():
            raise ValueError("Workspace history folder cannot be a symbolic link.")
        if not history_candidate.exists():
            return {"tool": tool_name, "path": args["path"], "versions": [], "count": 0}
        history = _managed_folder(root, ".history")
        versions = []
        scanned_bytes = 0
        for item in sorted(history.iterdir(), key=lambda entry: entry.name, reverse=True):
            if len(versions) >= 100:
                break
            if item.is_symlink() or not item.is_file() or item.name.endswith(".meta.json"):
                continue
            metadata_path = item.with_name(item.name + ".meta.json")
            if metadata_path.is_symlink() or not metadata_path.is_file() or metadata_path.stat().st_size > 8192:
                continue
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                continue
            if not isinstance(metadata, dict):
                continue
            if metadata.get("format") != "sovereign-workspace-document-history-v1" or metadata.get("original_path") != args["path"]:
                continue
            size = item.stat().st_size
            if size > 50 * 1024 * 1024 or scanned_bytes + size > 100 * 1024 * 1024:
                continue
            scanned_bytes += size
            digest_state = hashlib.sha256()
            with item.open("rb") as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    digest_state.update(chunk)
            digest = digest_state.hexdigest()
            if metadata.get("sha256") != digest:
                continue
            match = re.match(r"([0-9]{1,30})-[a-f0-9]{8}-(.+)$", item.name)
            if not match or match.group(2) != Path(args["path"]).name:
                continue
            versions.append({
                "history_path": ".history/" + item.name,
                "original_path": args["path"],
                "filename": item.name,
                "bytes": size,
                "saved_at": int(match.group(1)) / 1_000_000_000,
                "sha256": digest,
            })
        return {"tool": tool_name, "path": args["path"], "versions": versions, "count": len(versions)}
    if tool_name == "workspace.list_recovery_items":
        trash = _managed_folder(root, ".trash")
        items = []
        for item in sorted(trash.iterdir(), key=lambda entry: entry.name):
            if len(items) >= 100:
                break
            if item.is_symlink() or not item.is_file():
                continue
            match = re.fullmatch(
                r"([0-9]{1,30})-([a-f0-9]{8})-(.+\.(?:md|odt|docx|xlsx|pptx))", item.name,
                flags=re.IGNORECASE,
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
                        _validate_relative_path(candidate_path)
                        if Path(candidate_path).suffix.casefold() in {".md", ".odt", ".docx", ".xlsx", ".pptx"}:
                            original_path = candidate_path
                except (OSError, ValueError, TypeError):
                    pass
            items.append({
                "trash_path": ".trash/" + item.name,
                "original_filename": Path(original_path).name,
                "original_path": original_path,
                "kind": "office_document" if Path(original_path).suffix.casefold() in {".odt", ".docx", ".xlsx", ".pptx"} else "note",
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
        elif target.suffix.casefold() == ".xlsx":
            import csv
            rows = list(csv.reader(io.StringIO(args["content"], newline="")))
            if not rows or len(rows) > 2000 or any(len(row) > 50 for row in rows):
                raise ValueError("Spreadsheet CSV must contain 1 to 2,000 rows and no more than 50 columns.")
            if any(len(cell) > 10000 for row in rows for cell in row):
                raise ValueError("Spreadsheet cells cannot exceed 10,000 characters.")
            def column_name(number):
                result = ""
                while number:
                    number, remainder = divmod(number - 1, 26)
                    result = chr(65 + remainder) + result
                return result
            sheet_rows = []
            for row_index, row in enumerate(rows, start=1):
                cells = []
                for column_index, value in enumerate(row, start=1):
                    reference = column_name(column_index) + str(row_index)
                    cells.append('<c r="' + reference + '" t="inlineStr"><is><t xml:space="preserve">' + escape(value) + '</t></is></c>')
                sheet_rows.append('<row r="' + str(row_index) + '">' + ''.join(cells) + '</row>')
            worksheet = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>' + ''.join(sheet_rows) + '</sheetData></worksheet>'
            content_types = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>'
            relationships = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>'
            workbook = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>'
            workbook_relationships = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'
            with zipfile.ZipFile(target, "x") as archive:
                archive.writestr("[Content_Types].xml", content_types, compress_type=zipfile.ZIP_DEFLATED)
                archive.writestr("_rels/.rels", relationships, compress_type=zipfile.ZIP_DEFLATED)
                archive.writestr("xl/workbook.xml", workbook, compress_type=zipfile.ZIP_DEFLATED)
                archive.writestr("xl/_rels/workbook.xml.rels", workbook_relationships, compress_type=zipfile.ZIP_DEFLATED)
                archive.writestr("xl/worksheets/sheet1.xml", worksheet, compress_type=zipfile.ZIP_DEFLATED)
            document_format = "XLSX"
        elif target.suffix.casefold() == ".pptx":
            slide_lines = lines[:100]
            if len(lines) > 100 or any(len(line) > 2000 for line in slide_lines):
                raise ValueError("A presentation is limited to 100 text lines and 2,000 characters per line.")
            text_paragraphs = "".join(
                '<a:p><a:r><a:rPr lang="en-US" dirty="0"/><a:t xml:space="preserve">'
                + escape(line) + '</a:t></a:r><a:endParaRPr lang="en-US"/></a:p>'
                for line in slide_lines
            )
            slide_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
                'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
                '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/>'
                '<p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr>'
                '<a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
                '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
                '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Content"/><p:cNvSpPr/>'
                '<p:nvPr/></p:nvSpPr>'
                '<p:spPr><a:xfrm><a:off x="914400" y="685800"/>'
                '<a:ext cx="10972800" cy="5486400"/></a:xfrm>'
                '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
                '<p:txBody><a:bodyPr wrap="square"/><a:lstStyle/>'
                + text_paragraphs + '</p:txBody></p:sp></p:spTree></p:cSld>'
                '<p:clrMapOvr><a masterClrMapping/></p:clrMapOvr></p:sld>'
            )
            presentation_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
                'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
                '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
                '<p:sldIdLst><p:sldId id="256" r:id="rId2"/></p:sldIdLst>'
                '<p:sldSz cx="12192000" cy="6858000" type="wide"/>'
                '<p:notesSz cx="6858000" cy="9144000"/><p:defaultTextStyle/></p:presentation>'
            )
            presentation_rels = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>'
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide1.xml"/>'
                '</Relationships>'
            )
            slide_rels = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
                '</Relationships>'
            )
            layout_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
                'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" type="blank" preserve="1">'
                '<p:cSld name="Blank"><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/>'
                '<p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm>'
                '<a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/>'
                '<a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr></p:spTree></p:cSld>'
                '<p:clrMapOvr><a masterClrMapping/></p:clrMapOvr></p:sldLayout>'
            )
            layout_rels = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/>'
                '</Relationships>'
            )
            master_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<p:sldMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
                'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
                '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/>'
                '<p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm>'
                '<a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/>'
                '<a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr></p:spTree></p:cSld>'
                '<p:clrMap accent1="4F81BD" accent2="C0504D" accent3="9BBB59" accent4="8064A2" '
                'accent5="4BACC6" accent6="F79646" bg1="lt1" bg2="lt2" tx1="dk1" tx2="dk2" '
                'hlink="0000FF" folHlink="800080"/>'
                '<p:sldLayoutIdLst><p:sldLayoutId id="1" r:id="rId1"/></p:sldLayoutIdLst>'
                '<p:txStyles><p:titleStyle/><p:bodyStyle/><p:otherStyle/></p:txStyles></p:sldMaster>'
            )
            master_rels = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme1.xml"/>'
                '</Relationships>'
            )
            theme_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="Sovereign">'
                '<a:themeElements><a:clrScheme name="Sovereign"><a:dk1><a:srgbClr val="172B4D"/></a:dk1>'
                '<a:lt1><a:srgbClr val="FFFFFF"/></a:lt1><a:dk2><a:srgbClr val="203864"/></a:dk2>'
                '<a:lt2><a:srgbClr val="F2F5FA"/></a:lt2><a:accent1><a:srgbClr val="00A6C8"/></a:accent1>'
                '<a:accent2><a:srgbClr val="D6A84B"/></a:accent2><a:accent3><a:srgbClr val="70AD47"/></a:accent3>'
                '<a:accent4><a:srgbClr val="8064A2"/></a:accent4><a:accent5><a:srgbClr val="4BACC6"/></a:accent5>'
                '<a:accent6><a:srgbClr val="F79646"/></a:accent6><a:hlink><a:srgbClr val="0000FF"/></a:hlink>'
                '<a:folHlink><a:srgbClr val="800080"/></a:folHlink></a:clrScheme>'
                '<a:fontScheme name="Sovereign"><a:majorFont><a:latin typeface="Aptos Display"/></a:majorFont>'
                '<a:minorFont><a:latin typeface="Aptos"/></a:minorFont></a:fontScheme>'
                '<a:fmtScheme name="Sovereign"><a:fillStyleLst/><a:lnStyleLst/><a:effectStyleLst/><a:bgFillStyleLst/></a:fmtScheme>'
                '</a:themeElements></a:theme>'
            )
            content_types = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
                '<Override PartName="/ppt/slides/slide1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
                '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>'
                '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>'
                '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>'
                '</Types>'
            )
            root_rels = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>'
                '</Relationships>'
            )
            theme_rels = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme1.xml"/>'
                '</Relationships>'
            )
            with zipfile.ZipFile(target, "x") as archive:
                for name, value in {
                    "[Content_Types].xml": content_types,
                    "_rels/.rels": root_rels,
                    "ppt/presentation.xml": presentation_xml,
                    "ppt/_rels/presentation.xml.rels": presentation_rels,
                    "ppt/slides/slide1.xml": slide_xml,
                    "ppt/slides/_rels/slide1.xml.rels": slide_rels,
                    "ppt/slideLayouts/slideLayout1.xml": layout_xml,
                    "ppt/slideLayouts/_rels/slideLayout1.xml.rels": layout_rels,
                    "ppt/slideMasters/slideMaster1.xml": master_xml,
                    "ppt/slideMasters/_rels/slideMaster1.xml.rels": master_rels,
                    "ppt/theme/theme1.xml": theme_xml,
                }.items():
                    archive.writestr(name, value, compress_type=zipfile.ZIP_DEFLATED)
            document_format = "PPTX"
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
    if tool_name == "workspace.restore_document_version":
        history = _managed_folder(root, ".history")
        source_candidate = root / args["history_path"]
        if source_candidate.parent != history or source_candidate.is_symlink() or not source_candidate.is_file():
            raise FileNotFoundError("The selected historical document version is unavailable.")
        source = source_candidate.resolve()
        try:
            source.relative_to(history)
        except ValueError as exc:
            raise ValueError("Historical version escaped the active workspace history folder.") from exc
        metadata_path = source.with_name(source.name + ".meta.json")
        if metadata_path.is_symlink() or not metadata_path.is_file() or metadata_path.stat().st_size > 8192:
            raise ValueError("Historical document metadata is unavailable or invalid.")
        historical = source.read_bytes()
        metadata_data = metadata_path.read_bytes()
        if len(historical) > 50 * 1024 * 1024:
            raise ValueError("Historical documents larger than 50 MB cannot be restored.")
        try:
            approval_metadata = json.loads(metadata_data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ValueError("Historical document metadata is invalid.") from exc
        if not isinstance(approval_metadata, dict):
            raise ValueError("Historical document metadata must be an object.")
        target_path_from_metadata = approval_metadata.get("original_path")
        if not isinstance(target_path_from_metadata, str):
            raise ValueError("Historical document metadata does not identify the current document.")
        _validate_relative_path(target_path_from_metadata)
        if (
            Path(target_path_from_metadata).parent.as_posix() != "documents"
            or Path(target_path_from_metadata).suffix.casefold() not in {".odt", ".docx", ".xlsx", ".pptx"}
        ):
            raise ValueError("Historical metadata does not identify a supported workspace document.")
        history_match = re.fullmatch(r"[0-9]{1,30}-[a-f0-9]{8}-(.+)", source.name)
        if not history_match or history_match.group(1) != Path(target_path_from_metadata).name:
            raise ValueError("Historical filename does not match its original workspace document.")
        target_for_approval = _inside_workspace_office_document(root, target_path_from_metadata)
        if not target_for_approval.is_file() or target_for_approval.stat().st_size > 50 * 1024 * 1024:
            raise FileNotFoundError("The current workspace document is unavailable or too large.")
        current_for_approval = target_for_approval.read_bytes()
        approval_hash = hashlib.sha256(
            historical + b"\0" + metadata_data + b"\0" + current_for_approval
        ).hexdigest()
        if not args.get("expected_sha256") or approval_hash != args["expected_sha256"]:
            raise ValueError("The historical version or current document changed after approval; no changes were made.")
        try:
            metadata = json.loads(metadata_data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ValueError("Historical document metadata is invalid.") from exc
        if not isinstance(metadata, dict):
            raise ValueError("Historical document metadata must be an object.")
        historical_hash = hashlib.sha256(historical).hexdigest()
        original_path = metadata.get("original_path")
        if (
            metadata.get("format") != "sovereign-workspace-document-history-v1"
            or metadata.get("sha256") != historical_hash
            or not isinstance(original_path, str)
        ):
            raise ValueError("Historical document metadata does not match the selected version.")
        _validate_relative_path(original_path)
        suffix = Path(original_path).suffix.casefold()
        if Path(original_path).parent.as_posix() != "documents" or suffix not in {".odt", ".docx", ".xlsx", ".pptx"}:
            raise ValueError("Historical metadata does not identify a supported workspace document.")
        target = _inside_workspace_office_document(root, original_path)
        if not target.is_file():
            raise FileNotFoundError("The current workspace document is unavailable.")
        current = current_for_approval
        if len(current) > 50 * 1024 * 1024:
            raise ValueError("Current documents larger than 50 MB cannot be replaced.")
        if target.read_bytes() != current:
            raise ValueError("The current document changed during restore validation; no changes were made.")
        _validate_historical_office_package(historical, suffix)
        current_hash = hashlib.sha256(current).hexdigest()
        backup = history / (str(time.time_ns()) + "-" + uuid4().hex[:8] + "-" + target.name)
        backup_meta = backup.with_name(backup.name + ".meta.json")
        backup_metadata = {
            "original_path": original_path,
            "sha256": current_hash,
            "format": "sovereign-workspace-document-history-v1",
        }
        with backup_meta.open("x", encoding="utf-8") as handle:
            json.dump(backup_metadata, handle, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            with backup.open("xb") as handle:
                handle.write(current)
                handle.flush()
                os.fsync(handle.fileno())
            temporary = target.with_name("." + target.name + "." + uuid4().hex + ".restore")
            try:
                with temporary.open("xb") as handle:
                    handle.write(historical)
                    handle.flush()
                    os.fsync(handle.fileno())
                if target.is_symlink() or not target.is_file() or target.read_bytes() != current:
                    raise ValueError("The current document changed during restore; no changes were made.")
                os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
        except Exception:
            for cleanup_path in (backup, backup_meta):
                try:
                    cleanup_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise
        return {
            "tool": tool_name, "path": original_path,
            "history_path": args["history_path"],
            "sha256": historical_hash, "previous_sha256": current_hash,
            "backup_path": backup.relative_to(root).as_posix(),
            "restored": True, "current_version_preserved": True,
            "historical_version_retained": True,
        }
    if tool_name == "workspace.update_document":
        candidate = root / args["path"]
        if candidate.is_symlink():
            raise ValueError("Workspace documents cannot be symbolic links.")
        target = _inside_root(root, args["path"])
        if not target.is_file():
            raise FileNotFoundError("The selected office document does not exist.")
        current = target.read_bytes()
        current_hash = hashlib.sha256(current).hexdigest()
        if not args.get("expected_sha256") or current_hash != args["expected_sha256"]:
            raise ValueError("The document changed after approval was prepared; no changes were made.")
        if len(current) > 50 * 1024 * 1024:
            raise ValueError("Workspace documents larger than 50 MB cannot be updated.")
        with tempfile.TemporaryDirectory(prefix=".document-update-", dir=root) as staging:
            stage_root = Path(staging)
            generated = execute_workspace_tool("workspace.create_document",
                {"filename": target.name, "content": args["content"]}, stage_root)
            replacement = stage_root / "documents" / target.name
            try:
                with zipfile.ZipFile(replacement, "r") as archive:
                    required = {
                        ".odt": {"mimetype", "content.xml", "META-INF/manifest.xml"},
                        ".docx": {"[Content_Types].xml", "_rels/.rels", "word/document.xml"},
                        ".xlsx": {"[Content_Types].xml", "xl/workbook.xml", "xl/worksheets/sheet1.xml"},
                        ".pptx": {"[Content_Types].xml", "ppt/presentation.xml", "ppt/slides/slide1.xml"},
                    }[target.suffix.casefold()]
                    if not required.issubset(set(archive.namelist())) or archive.testzip() is not None:
                        raise ValueError("The generated replacement office package failed integrity validation.")
            except (OSError, KeyError, zipfile.BadZipFile) as exc:
                raise ValueError("The generated replacement office package is invalid.") from exc
            history = _managed_folder(root, ".history")
            backup = history / (str(time.time_ns()) + "-" + uuid4().hex[:8] + "-" + target.name)
            backup_meta = backup.with_name(backup.name + ".meta.json")
            metadata = {"original_path": args["path"], "sha256": current_hash,
                        "format": "sovereign-workspace-document-history-v1"}
            with backup_meta.open("x", encoding="utf-8") as handle:
                json.dump(metadata, handle, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                target.replace(backup)
                try:
                    replacement.replace(target)
                except OSError:
                    backup.replace(target)
                    backup_meta.unlink(missing_ok=True)
                    raise
            except OSError:
                backup_meta.unlink(missing_ok=True)
                raise
        return {"tool": tool_name, "path": args["path"],
                "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                "previous_sha256": current_hash, "backup_path": backup.relative_to(root).as_posix(),
                "updated": True, "previous_version_preserved": True, "format": generated.get("format")}
    if tool_name == "workspace.delete_document":
        candidate = root / args["path"]
        if candidate.is_symlink():
            raise ValueError("Workspace documents cannot be symbolic links.")
        target = _inside_root(root, args["path"])
        if not target.is_file():
            raise FileNotFoundError("The selected office document does not exist.")
        current = target.read_bytes()
        current_hash = hashlib.sha256(current).hexdigest()
        if not args.get("expected_sha256") or current_hash != args["expected_sha256"]:
            raise ValueError("The document changed after approval was prepared; no changes were made.")
        if len(current) > 50 * 1024 * 1024:
            raise ValueError("Workspace documents larger than 50 MB cannot be moved to recovery.")
        trash = _managed_folder(root, ".trash")
        moved = trash / (str(time.time_ns()) + "-" + uuid4().hex[:8] + "-" + target.name)
        metadata_path = moved.with_name(moved.name + ".meta.json")
        with metadata_path.open("x", encoding="utf-8") as handle:
            json.dump({"original_path": args["path"], "sha256": current_hash,
                       "format": "sovereign-workspace-document-recovery-v1"}, handle, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            target.replace(moved)
        except OSError:
            metadata_path.unlink(missing_ok=True)
            raise
        return {"tool": tool_name, "path": args["path"], "trash_path": moved.relative_to(root).as_posix(),
                "sha256": current_hash, "deleted": True, "recoverable": True}
    if tool_name == "workspace.restore_document":
        trash = _managed_folder(root, ".trash")
        source = root / args["trash_path"]
        if source.parent != trash or source.is_symlink() or not source.is_file():
            raise FileNotFoundError("The selected recovery document is unavailable.")
        current = source.read_bytes()
        current_hash = hashlib.sha256(current).hexdigest()
        metadata_path = source.with_name(source.name + ".meta.json")
        if metadata_path.is_symlink() or (metadata_path.exists() and not metadata_path.is_file()):
            raise ValueError("Recovery metadata must be a regular file.")
        metadata_data = metadata_path.read_bytes() if metadata_path.is_file() else b""
        if not args.get("expected_sha256") or hashlib.sha256(current + b"\0" + metadata_data).hexdigest() != args["expected_sha256"]:
            raise ValueError("The recovery document changed after approval; no changes were made.")
        try:
            metadata = json.loads(metadata_data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ValueError("Recovery document metadata is invalid.") from exc
        original_path = metadata.get("original_path")
        if metadata.get("format") != "sovereign-workspace-document-recovery-v1" or metadata.get("sha256") != current_hash or not isinstance(original_path, str):
            raise ValueError("Recovery metadata does not match the selected document.")
        _validate_relative_path(original_path)
        if Path(original_path).parent.as_posix() != "documents" or Path(original_path).suffix.casefold() not in {".odt", ".docx", ".xlsx", ".pptx"}:
            raise ValueError("Recovery metadata does not identify a supported workspace document.")
        target = _inside_root(root, original_path)
        if target.exists() or target.is_symlink():
            raise FileExistsError("A document with the original name already exists; nothing was restored.")
        target.parent.mkdir(parents=True, exist_ok=True)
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
            # The document is safely restored; an orphaned sidecar is ignored by recovery scans.
            pass
        return {"tool": tool_name, "path": original_path, "trash_path": args["trash_path"],
                "sha256": current_hash, "restored": True, "recoverable": True}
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
                and Path(item["original_filename"]).suffix.casefold() in {".md", ".odt", ".docx", ".xlsx", ".pptx"}
                and isinstance(item.get("bytes"), int)
                and isinstance(item.get("deleted_at"), (int, float))
                for item in items
            )
        )
        return passed, "Listed recoverable Markdown notes in the active workspace without reading their contents.", "recovery-count:" + str(result.get("count", 0))
    if tool_name == "workspace.restore_document_version":
        passed = (
            result.get("restored") is True
            and result.get("current_version_preserved") is True
            and result.get("historical_version_retained") is True
            and isinstance(result.get("path"), str)
            and Path(result["path"]).parent.as_posix() == "documents"
            and Path(result["path"]).suffix.casefold() in {".odt", ".docx", ".xlsx", ".pptx"}
            and isinstance(result.get("history_path"), str)
            and result["history_path"] == arguments.get("history_path")
            and isinstance(result.get("sha256"), str)
            and re.fullmatch(r"[0-9a-f]{64}", result["sha256"]) is not None
            and isinstance(result.get("backup_path"), str)
            and Path(result["backup_path"]).parts[:1] == (".history",)
        )
        return passed, "Restored the selected verified office version and preserved the replaced version.", "document-version-restored"
    if tool_name == "workspace.list_document_versions":
        versions = result.get("versions")
        passed = (
            result.get("path") == arguments.get("path")
            and isinstance(versions, list) and len(versions) <= 100
            and result.get("count") == len(versions)
            and all(
                isinstance(item, dict)
                and isinstance(item.get("history_path"), str)
                and Path(item["history_path"]).parts == (".history", Path(item["history_path"]).name)
                and isinstance(item.get("original_path"), str)
                and item["original_path"] == arguments.get("path")
                and isinstance(item.get("bytes"), int) and item["bytes"] >= 0
                and isinstance(item.get("saved_at"), (int, float))
                and isinstance(item.get("sha256"), str)
                and re.fullmatch(r"[0-9a-f]{64}", item["sha256"]) is not None
                for item in versions
            )
        )
        return passed, "Listed integrity-checked prior document versions as metadata only.", "document-history-count:" + str(result.get("count", 0))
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
                elif result.get("format") == "XLSX":
                    valid = (
                        b"<workbook" in archive.read("xl/workbook.xml")
                        and b"<worksheet" in archive.read("xl/worksheets/sheet1.xml")
                        and b"xl/workbook.xml" in archive.read("[Content_Types].xml")
                        and archive.testzip() is None
                    )
                elif result.get("format") == "PPTX":
                    valid = (
                        b"<p:presentation" in archive.read("ppt/presentation.xml")
                        and b"<p:sld" in archive.read("ppt/slides/slide1.xml")
                        and b"ppt/presentation.xml" in archive.read("[Content_Types].xml")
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
    if tool_name == "workspace.update_document":
        import zipfile
        target = _inside_root(root, arguments["path"])
        backup = (root / result.get("backup_path", "")).resolve()
        try:
            backup.relative_to((root / ".history").resolve())
        except ValueError:
            return False, "The document history backup escaped workspace history.", ""
        passed = (target.is_file() and not target.is_symlink()
            and hashlib.sha256(target.read_bytes()).hexdigest() == result.get("sha256")
            and backup.is_file()
            and hashlib.sha256(backup.read_bytes()).hexdigest() == arguments.get("expected_sha256")
            and result.get("previous_version_preserved") is True)
        try:
            with zipfile.ZipFile(target, "r") as archive:
                required = {
                    ".odt": {"mimetype", "content.xml", "META-INF/manifest.xml"},
                    ".docx": {"[Content_Types].xml", "_rels/.rels", "word/document.xml"},
                    ".xlsx": {"[Content_Types].xml", "xl/workbook.xml", "xl/worksheets/sheet1.xml"},
                    ".pptx": {"[Content_Types].xml", "ppt/presentation.xml", "ppt/slides/slide1.xml"},
                }[target.suffix.casefold()]
                passed = passed and required.issubset(set(archive.namelist())) and archive.testzip() is None
        except (OSError, KeyError, zipfile.BadZipFile):
            passed = False
        return passed, "The office document was updated and its previous version was preserved.", arguments["path"]
    if tool_name == "workspace.delete_document":
        original = _inside_root(root, arguments["path"])
        moved = (root / result.get("trash_path", "")).resolve()
        try:
            moved.relative_to((root / ".trash").resolve())
        except ValueError:
            return False, "The document recovery copy escaped workspace trash.", ""
        passed = (not original.exists() and moved.is_file()
            and hashlib.sha256(moved.read_bytes()).hexdigest() == arguments.get("expected_sha256")
            and result.get("recoverable") is True)
        return passed, "The office document was moved to recoverable workspace trash.", result.get("trash_path", "")
    if tool_name == "workspace.restore_document":
        target = _inside_root(root, result.get("path", ""))
        source = root / arguments["trash_path"]
        try:
            source.resolve().relative_to((root / ".trash").resolve())
        except ValueError:
            return False, "The recovery source escaped active workspace trash.", ""
        passed = (target.is_file() and not target.is_symlink()
            and hashlib.sha256(target.read_bytes()).hexdigest() == result.get("sha256")
            and result.get("restored") is True and not source.exists())
        return passed, "The office document was restored without overwriting an existing file.", result.get("path", "")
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
