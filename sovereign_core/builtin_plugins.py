"""First-party, least-privilege adapters shipped with SovereignOS.

Only fixed application code is registered here. Registry metadata never selects
Python modules or imports third-party packages.
"""
from __future__ import annotations

from pathlib import Path
from uuid import uuid4
import shutil
import subprocess

from .agent_tools import execute_workspace_tool, validate_tool_input, workspace_root
from .plugin_lifecycle import PluginLifecycleStore
from .plugin_runtime import PluginAdapter, PluginExecutionContext, PluginRuntime


PLUGIN_ID = "sovereign.workspace-files"
PLUGIN_NAME = "Sovereign Workspace Files"
PLUGIN_VERSION = "1.0.0"
READ_LIMIT_BYTES = 48_000

CAPABILITIES = [
    {
        "capability_id": "workspace.list_files",
        "version": "1",
        "execution_target": "local",
        "risk_level": "low",
        "contract": {
            "input": "object",
            "description": "List supported text files inside the active workspace agent folder.",
        },
    },
    {
        "capability_id": "workspace.read_file",
        "version": "1",
        "execution_target": "local",
        "risk_level": "low",
        "contract": {
            "input": "object",
            "required": ["path"],
            "description": "Read one supported text file inside the active workspace agent folder.",
            "max_output_bytes": READ_LIMIT_BYTES,
        },
    },
]


class WorkspaceFilesAdapter(PluginAdapter):
    """Bridge a fixed workspace tool to the trusted plugin runtime."""

    execution_targets = frozenset({"local"})

    def __init__(self, db_path: str | Path, tool_name: str):
        self.db_path = Path(db_path)
        self.tool_name = tool_name

    def execute(
        self, context: PluginExecutionContext, payload
    ) -> dict:
        arguments = validate_tool_input(self.tool_name, dict(payload))
        context.check_cancelled()
        root = workspace_root(self.db_path, context.workspace_id)
        result = execute_workspace_tool(self.tool_name, arguments, root)
        content = result.get("content")
        if isinstance(content, str) and len(content.encode("utf-8")) > READ_LIMIT_BYTES:
            raise ValueError(
                "Workspace file exceeds the plugin read limit of 48 KB."
            )
        return result


def register_builtin_workspace_plugin(
    lifecycle: PluginLifecycleStore,
    runtime: PluginRuntime,
    db_path: str | Path,
) -> bool:
    """Register fixed workspace-file adapters, without overwriting operator metadata.

    Returns True only when the reserved first-party metadata matches the adapter
    contract and the adapters have been registered in this runtime instance.
    """
    existing = lifecycle.get_registry_plugin(PLUGIN_ID)
    if existing is None:
        existing = lifecycle.register(
            plugin_id=PLUGIN_ID,
            name=PLUGIN_NAME,
            version=PLUGIN_VERSION,
            source_type="builtin",
            capabilities=CAPABILITIES,
            manifest={"publisher": "SovereignOS", "trust": "first_party"},
        )

    expected = {item["capability_id"]: item for item in CAPABILITIES}
    actual = {
        item["capability_id"]: item for item in existing.get("capabilities", [])
    }
    if (
        existing.get("source_type") != "builtin"
        or existing.get("version") != PLUGIN_VERSION
        or set(actual) != set(expected)
        or any(
            actual[key].get("version") != expected[key]["version"]
            or actual[key].get("execution_target") != "local"
            or actual[key].get("risk_level") != "low"
            for key in expected
        )
    ):
        return False

    for capability_id in expected:
        runtime.register_builtin(
            PLUGIN_ID,
            capability_id,
            WorkspaceFilesAdapter(db_path, capability_id),
        )
    return register_builtin_workspace_operations_plugin(lifecycle, runtime, db_path)


WORKSPACE_OPERATIONS_PLUGIN_ID = "sovereign.workspace-operations"
WORKSPACE_OPERATIONS_PLUGIN_VERSION = "1.5.0"
WORKSPACE_OPERATIONS_CAPABILITIES = [
    {
        "capability_id": "workspace.search_files", "version": "1",
        "execution_target": "local", "risk_level": "low",
        "contract": {
            "input": "object", "required": ["query"],
            "description": "Search filenames only inside the active workspace agent folder; never reads file contents.",
            "read_only": True,
        },
    },
    {
        "capability_id": "workspace.list_recovery_items", "version": "1",
        "execution_target": "local", "risk_level": "low",
        "contract": {
            "input": "empty_object",
            "description": "List up to 100 recoverable Markdown notes and supported office documents in the active workspace trash without reading their contents.",
            "read_only": True,
        },
    },
    {
        "capability_id": "workspace.restore_document_version", "version": "1",
        "execution_target": "local", "risk_level": "high",
        "contract": {
            "input": "object", "required": ["history_path"],
            "description": "Restore one integrity-checked prior office document version in the active workspace after explicit approval. Preserve the current document as another history version and retain the selected historical version.",
            "workspace_confined": True, "approval_required": True,
        },
    },
    {
        "capability_id": "workspace.list_document_versions", "version": "1",
        "execution_target": "local", "risk_level": "low",
        "contract": {
            "input": "object", "required": ["path"],
            "description": "List up to 100 integrity-checked prior versions of one supported office document in the active workspace history. Returns metadata and hashes only, never document contents.",
            "read_only": True, "workspace_confined": True,
        },
    },
    {
        "capability_id": "workspace.create_note", "version": "1",
        "execution_target": "local", "risk_level": "medium",
        "contract": {
            "input": "object", "required": ["filename", "content"],
            "description": "Create a new Markdown note inside the active workspace without overwriting an existing file.",
            "approval_required": True,
        },
    },
    {
        "capability_id": "workspace.create_document", "version": "1",
        "execution_target": "local", "risk_level": "medium",
        "contract": {
            "input": "object", "required": ["filename", "content"],
            "description": "Generate a new ODT, DOCX, XLSX or PPTX document inside the active workspace documents folder without overwriting an existing file. XLSX content is bounded CSV text; PPTX content is a single-slide text outline.",
            "approval_required": True,
        },
    },
    {
        "capability_id": "workspace.update_note", "version": "1",
        "execution_target": "local", "risk_level": "medium",
        "contract": {
            "input": "object", "required": ["path", "content"],
            "description": "Update one existing Markdown note in the active workspace using the server-captured file version.",
            "approval_required": True,
            "optimistic_concurrency": True,
        },
    },
    {
        "capability_id": "workspace.delete_note", "version": "1",
        "execution_target": "local", "risk_level": "high",
        "contract": {
            "input": "object", "required": ["path"],
            "description": "Move one existing Markdown note to recoverable workspace trash using the server-captured file version; never permanently delete it.",
            "approval_required": True,
            "recoverable": True,
        },
    },
    {
        "capability_id": "workspace.restore_note", "version": "1",
        "execution_target": "local", "risk_level": "high",
        "contract": {
            "input": "object", "required": ["trash_path"],
            "description": "Restore one Markdown note from the active workspace trash after checking its server-captured content version; never overwrite an existing file.",
            "approval_required": True,
            "recoverable": True,
            "optimistic_concurrency": True,
        },
    },
    {
        "capability_id": "workspace.update_document", "version": "1",
        "execution_target": "local", "risk_level": "high",
        "contract": {
            "input": "object", "required": ["path", "content"],
            "description": "Replace one supported office document in the active workspace. The previous exact file is preserved in workspace history; the operation uses a server-captured version check.",
            "approval_required": True, "optimistic_concurrency": True,
            "previous_version_preserved": True,
        },
    },
    {
        "capability_id": "workspace.delete_document", "version": "1",
        "execution_target": "local", "risk_level": "high",
        "contract": {
            "input": "object", "required": ["path"],
            "description": "Move one supported office document to recoverable workspace trash; never permanently delete it.",
            "approval_required": True, "recoverable": True,
            "optimistic_concurrency": True,
        },
    },
    {
        "capability_id": "workspace.restore_document", "version": "1",
        "execution_target": "local", "risk_level": "high",
        "contract": {
            "input": "object", "required": ["trash_path"],
            "description": "Restore one office document from active workspace trash after a server-captured version check; never overwrite an existing file.",
            "approval_required": True, "recoverable": True,
            "optimistic_concurrency": True,
        },
    },
    {
        "capability_id": "workspace.draw_illustration", "version": "1",
        "execution_target": "local", "risk_level": "medium",
        "contract": {
            "input": "object", "required": ["filename", "width", "height", "background", "shapes"],
            "description": "Create a bounded, deterministic BMP illustration in the active workspace paint folder.",
            "approval_required": True,
        },
    },
    {
        "capability_id": "workspace.pencil_sketch", "version": "1",
        "execution_target": "local", "risk_level": "medium",
        "contract": {
            "input": "object", "required": ["path", "filename"],
            "description": "Create and verify a separate pencil-sketch BMP from one workspace image while preserving the source.",
            "approval_required": True,
        },
    },
]


def register_builtin_workspace_operations_plugin(
    lifecycle: PluginLifecycleStore,
    runtime: PluginRuntime,
    db_path: str | Path,
) -> bool:
    """Register workspace writes and document/illustration creation as separately granted capabilities."""
    existing = lifecycle.get_registry_plugin(WORKSPACE_OPERATIONS_PLUGIN_ID)
    if existing is None:
        existing = lifecycle.register(
            plugin_id=WORKSPACE_OPERATIONS_PLUGIN_ID,
            name="Sovereign Workspace Operations",
            version=WORKSPACE_OPERATIONS_PLUGIN_VERSION,
            source_type="builtin",
            capabilities=WORKSPACE_OPERATIONS_CAPABILITIES,
            manifest={
                "publisher": "SovereignOS", "trust": "first_party",
                "execution": "workspace_scoped_approval_gated_operations",
            },
        )
    legacy_capability_ids = {
        "workspace.search_files", "workspace.create_note", "workspace.create_document",
        "workspace.update_note", "workspace.delete_note", "workspace.draw_illustration",
        "workspace.pencil_sketch",
    }
    actual_ids = {
        item["capability_id"] for item in existing.get("capabilities", [])
    }
    if existing.get("version") == "1.0.0" and actual_ids == legacy_capability_ids:
        existing = lifecycle.upgrade_builtin_additive(
            plugin_id=WORKSPACE_OPERATIONS_PLUGIN_ID,
            expected_version="1.0.0",
            version=WORKSPACE_OPERATIONS_PLUGIN_VERSION,
            capabilities=WORKSPACE_OPERATIONS_CAPABILITIES,
            expected_capability_ids=legacy_capability_ids,
        )
    version_12_ids = {
        "workspace.search_files", "workspace.list_recovery_items",
        "workspace.create_note", "workspace.create_document",
        "workspace.update_note", "workspace.delete_note", "workspace.restore_note",
        "workspace.update_document", "workspace.delete_document", "workspace.restore_document",
        "workspace.draw_illustration", "workspace.pencil_sketch",
    }
    if existing.get("version") == "1.2.0" and actual_ids == version_12_ids - {
        "workspace.update_document", "workspace.delete_document", "workspace.restore_document"
    }:
        existing = lifecycle.upgrade_builtin_additive(
            plugin_id=WORKSPACE_OPERATIONS_PLUGIN_ID,
            expected_version="1.2.0",
            version=WORKSPACE_OPERATIONS_PLUGIN_VERSION,
            capabilities=WORKSPACE_OPERATIONS_CAPABILITIES,
            expected_capability_ids=version_12_ids - {
                "workspace.update_document", "workspace.delete_document", "workspace.restore_document"
            },
        )
    version_13_ids = {
        "workspace.search_files", "workspace.list_recovery_items",
        "workspace.create_note", "workspace.create_document",
        "workspace.update_note", "workspace.delete_note", "workspace.restore_note",
        "workspace.update_document", "workspace.delete_document", "workspace.restore_document",
        "workspace.draw_illustration", "workspace.pencil_sketch",
    }
    if existing.get("version") == "1.3.0" and actual_ids == version_13_ids:
        existing = lifecycle.upgrade_builtin_additive(
            plugin_id=WORKSPACE_OPERATIONS_PLUGIN_ID,
            expected_version="1.3.0",
            version=WORKSPACE_OPERATIONS_PLUGIN_VERSION,
            capabilities=WORKSPACE_OPERATIONS_CAPABILITIES,
            expected_capability_ids=version_13_ids,
        )
    version_14_ids = {
        "workspace.search_files", "workspace.list_recovery_items",
        "workspace.list_document_versions",
        "workspace.create_note", "workspace.create_document",
        "workspace.update_note", "workspace.delete_note", "workspace.restore_note",
        "workspace.update_document", "workspace.delete_document", "workspace.restore_document",
        "workspace.draw_illustration", "workspace.pencil_sketch",
    }
    if existing.get("version") == "1.4.0" and actual_ids == version_14_ids:
        existing = lifecycle.upgrade_builtin_additive(
            plugin_id=WORKSPACE_OPERATIONS_PLUGIN_ID,
            expected_version="1.4.0",
            version=WORKSPACE_OPERATIONS_PLUGIN_VERSION,
            capabilities=WORKSPACE_OPERATIONS_CAPABILITIES,
            expected_capability_ids=version_14_ids,
        )
    version_11_ids = {
        "workspace.search_files", "workspace.list_recovery_items",
        "workspace.create_note", "workspace.create_document",
        "workspace.update_note", "workspace.delete_note", "workspace.restore_note",
        "workspace.draw_illustration", "workspace.pencil_sketch",
    }
    if existing.get("version") == "1.1.0" and actual_ids == version_11_ids:
        existing = lifecycle.upgrade_builtin_additive(
            plugin_id=WORKSPACE_OPERATIONS_PLUGIN_ID,
            expected_version="1.1.0",
            version=WORKSPACE_OPERATIONS_PLUGIN_VERSION,
            capabilities=WORKSPACE_OPERATIONS_CAPABILITIES,
            expected_capability_ids=version_11_ids,
        )
    expected = {item["capability_id"]: item for item in WORKSPACE_OPERATIONS_CAPABILITIES}
    actual = {item["capability_id"]: item for item in existing.get("capabilities", [])}
    if (
        existing.get("source_type") != "builtin"
        or existing.get("version") != WORKSPACE_OPERATIONS_PLUGIN_VERSION
        or set(actual) != set(expected)
        or any(
            actual[key].get("version") != expected[key]["version"]
            or actual[key].get("execution_target") != "local"
            or actual[key].get("risk_level") != expected[key]["risk_level"]
            for key in expected
        )
    ):
        return False
    for capability_id in expected:
        runtime.register_builtin(
            WORKSPACE_OPERATIONS_PLUGIN_ID, capability_id,
            WorkspaceFilesAdapter(db_path, capability_id),
        )
    return True


LOCAL_TOOLS_PLUGIN_ID = "sovereign.local-tool-discovery"
LOCAL_TOOLS_CAPABILITIES = [{
    "capability_id": "local_tools.inventory",
    "version": "1",
    "execution_target": "local",
    "risk_level": "low",
    "contract": {
        "input": "empty_object",
        "description": "Discover installed local application candidates without launching or enabling them.",
        "read_only": True,
        "max_results": 250,
    },
}]


class LocalToolDiscoveryAdapter(PluginAdapter):
    """Trusted read-only adapter exposing the local inventory to approved agents."""

    execution_targets = frozenset({"local"})

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        if dict(payload):
            raise ValueError("local_tools.inventory accepts an empty object only.")
        context.check_cancelled()
        from .local_tool_discovery import discover_local_tools
        return discover_local_tools()


def register_builtin_local_tool_plugin(
    lifecycle: PluginLifecycleStore,
    runtime: PluginRuntime,
) -> bool:
    """Register the discovery plugin and its fixed, first-party adapter."""
    existing = lifecycle.get_registry_plugin(LOCAL_TOOLS_PLUGIN_ID)
    if existing is None:
        existing = lifecycle.register(
            plugin_id=LOCAL_TOOLS_PLUGIN_ID,
            name="Sovereign Local Tool Discovery",
            version="1.0.0",
            source_type="builtin",
            capabilities=LOCAL_TOOLS_CAPABILITIES,
            manifest={"publisher": "SovereignOS", "trust": "first_party",
                      "execution": "inventory_only"},
        )
    capability_id = "local_tools.inventory"
    actual = {item["capability_id"]: item for item in existing.get("capabilities", [])}
    expected = LOCAL_TOOLS_CAPABILITIES[0]
    if (
        existing.get("source_type") != "builtin"
        or existing.get("version") != "1.0.0"
        or set(actual) != {capability_id}
        or actual[capability_id].get("execution_target") != "local"
        or actual[capability_id].get("risk_level") != "low"
        or actual[capability_id].get("version") != expected["version"]
    ):
        return False
    runtime.register_builtin(
        LOCAL_TOOLS_PLUGIN_ID, capability_id, LocalToolDiscoveryAdapter()
    )
    return True


BROWSER_PLUGIN_ID = "sovereign.browser"
BROWSER_CAPABILITIES = [{
    "capability_id": "browser.open_url",
    "version": "1",
    "execution_target": "local",
    "risk_level": "medium",
    "contract": {
        "input": "object",
        "required": ["url"],
        "description": "Open one user-approved HTTP or HTTPS URL, or retrieve sanitized text from one public page in read-only mode. Never clicks controls, submits forms or accesses browser credentials.",
        "max_url_length": 2048,
        "human_approval_required": True,
    },
}]


class BrowserOpenUrlAdapter(PluginAdapter):
    """Open an approved URL or safely retrieve read-only public page text."""

    execution_targets = frozenset({"local"})

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        import webbrowser
        from urllib.parse import urlsplit

        if not isinstance(payload, dict) or set(payload) not in ({"url"}, {"url", "mode"}):
            raise ValueError("browser.open_url accepts url and optional mode only.")
        url = payload.get("url")
        mode = payload.get("mode", "open")
        if mode not in {"open", "read_only"}:
            raise ValueError("Browser mode must be open or read_only.")
        if not isinstance(url, str) or not url or len(url) > 2048:
            raise ValueError("URL must be a non-empty string no longer than 2048 characters.")
        if url != url.strip() or "\\" in url or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url):
            raise ValueError("URL contains whitespace padding or control characters.")
        try:
            parsed = urlsplit(url)
            hostname = parsed.hostname
            _ = parsed.port
        except ValueError as exc:
            raise ValueError("URL is malformed.") from exc
        if (
            parsed.scheme.casefold() not in {"http", "https"}
            or not hostname
            or parsed.username is not None
            or parsed.password is not None
        ):
            raise ValueError("Only credential-free HTTP and HTTPS URLs are permitted.")
        context.check_cancelled()
        if mode == "read_only":
            from .safe_web_reader import fetch_public_page_text
            result = fetch_public_page_text(url)
            context.check_cancelled()
            return {
                "status": "read",
                "url": result["url"],
                "title": result["title"],
                "text": result["text"],
                "read_only": True,
                "browser_credentials_accessed": False,
                "cookies_sent": False,
                "scripts_executed": False,
                "content_trust": "untrusted_external_web_content",
                "scope": "one explicitly approved public HTTP(S) page; text extraction only",
            }
        opened = bool(webbrowser.open_new_tab(url))
        if not opened:
            raise RuntimeError("The operating system did not confirm that a browser opened the URL.")
        return {
            "status": "opened",
            "url": url,
            "browser": "system_default",
            "scope": "one user-approved URL",
            "page_access": False,
        }


EMAIL_PLUGIN_ID = "sovereign.email"
EMAIL_CAPABILITIES = [{
    "capability_id": "email.compose_draft",
    "version": "1",
    "execution_target": "local",
    "risk_level": "medium",
    "contract": {
        "input": "object",
        "required": ["to", "subject", "body"],
        "description": "Open a draft in the operating system's default mail client. Does not read inboxes, access credentials or send messages.",
        "human_approval_required": True,
        "send_enabled": False,
        "max_recipients": 10,
        "max_body_characters": 4000,
    },
}]


class EmailComposeDraftAdapter(PluginAdapter):
    """Compose a draft in the default mail application; never sends it."""

    execution_targets = frozenset({"local"})

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        import webbrowser
        from email.utils import getaddresses
        from urllib.parse import quote, urlencode

        if not isinstance(payload, dict) or set(payload) != {"to", "subject", "body"}:
            raise ValueError("email.compose_draft requires exactly to, subject and body.")
        recipients, subject, body = payload.get("to"), payload.get("subject"), payload.get("body")
        if not all(isinstance(value, str) for value in (recipients, subject, body)):
            raise ValueError("Email recipients, subject and body must be text.")
        if not recipients.strip() or len(recipients) > 512 or len(subject) > 200 or len(body) > 4000:
            raise ValueError("Email draft fields exceed their safe limits.")
        if any(ord(char) < 32 or ord(char) == 127 for char in recipients + subject):
            raise ValueError("Email recipients and subject cannot contain control characters.")
        if any((ord(char) < 32 and char not in "\t\r\n") or ord(char) == 127 for char in body):
            raise ValueError("Email body contains unsupported control characters.")
        parsed = getaddresses([recipients])
        addresses = [address for _name, address in parsed if address]
        if not addresses or len(addresses) > 10 or len(addresses) != len(parsed):
            raise ValueError("Provide between one and ten valid email recipients.")
        for address in addresses:
            local, separator, domain = address.rpartition("@")
            if (
                not separator or not local or not domain or "." not in domain
                or domain.startswith(".") or domain.endswith(".")
                or any(char.isspace() for char in address)
            ):
                raise ValueError("One or more email recipients are invalid.")
        context.check_cancelled()
        query = urlencode({"subject": subject, "body": body}, quote_via=quote)
        uri = "mailto:" + ",".join(quote(address, safe="@.+-_") for address in addresses) + "?" + query
        if len(uri) > 16000:
            raise ValueError("The email draft is too large for the default mail client.")
        opened = bool(webbrowser.open(uri))
        if not opened:
            raise RuntimeError("The operating system did not confirm that the default mail client opened.")
        return {
            "status": "draft_opened",
            "application": "system_default_mail_client",
            "recipient_count": len(addresses),
            "subject": subject,
            "message_sent": False,
            "inbox_accessed": False,
            "credentials_accessed": False,
            "scope": "one compose draft; user must review and send manually",
        }


def register_builtin_email_plugin(lifecycle, runtime):
    """Register the approval-gated draft-only email adapter."""
    existing = lifecycle.get_registry_plugin(EMAIL_PLUGIN_ID)
    if existing is None:
        existing = lifecycle.register(
            plugin_id=EMAIL_PLUGIN_ID,
            name="Sovereign Email Drafts",
            version="1.0.0",
            source_type="builtin",
            capabilities=EMAIL_CAPABILITIES,
            manifest={"publisher": "SovereignOS", "trust": "first_party",
                      "execution": "approved_draft_only"},
        )
    capability_id = "email.compose_draft"
    actual = {item["capability_id"]: item for item in existing.get("capabilities", [])}
    expected = EMAIL_CAPABILITIES[0]
    if (
        existing.get("source_type") != "builtin"
        or existing.get("version") != "1.0.0"
        or set(actual) != {capability_id}
        or actual[capability_id].get("execution_target") != "local"
        or actual[capability_id].get("risk_level") != "medium"
        or actual[capability_id].get("version") != expected["version"]
    ):
        return False
    runtime.register_builtin(EMAIL_PLUGIN_ID, capability_id, EmailComposeDraftAdapter())
    return True


PAINT_PLUGIN_ID = "sovereign.paint"
PAINT_CAPABILITIES = [{
    "capability_id": "paint.open_workspace_image",
    "version": "1",
    "execution_target": "local",
    "risk_level": "medium",
    "contract": {
        "input": "object",
        "required": ["path"],
        "description": "Open one integrity-checked BMP, PNG or JPEG inside the active workspace paint folder in Microsoft Paint using a separate editable copy. The original is preserved.",
        "human_approval_required": True,
        "workspace_confined": True,
    },
}]


class PaintOpenWorkspaceImageAdapter(PluginAdapter):
    """Launch Microsoft Paint with one integrity-checked workspace image copy."""

    execution_targets = frozenset({"local"})

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        if not isinstance(payload, dict) or set(payload) != {"path"}:
            raise ValueError("paint.open_workspace_image requires exactly one path field.")
        relative_path = payload.get("path")
        if not isinstance(relative_path, str) or not relative_path:
            raise ValueError("Choose a workspace-relative image path.")
        context.check_cancelled()
        source = _verified_workspace_editor_image(
            self.db_path, context.workspace_id, relative_path
        )
        root = workspace_root(self.db_path, context.workspace_id)
        source_path = root / source["path"]
        editable_name = (
            source_path.stem + "-paint-edit-" + uuid4().hex[:10] + source_path.suffix
        )
        editable_path = source_path.with_name(editable_name)
        # Exclusive creation prevents overwriting an existing file or following
        # a pre-existing symlink. The validated source is never opened for write.
        with editable_path.open("xb") as output:
            output.write(source["data"])
        context.check_cancelled()
        executable = shutil.which("mspaint.exe") or shutil.which("mspaint")
        if not executable:
            windows_dir = Path(__import__("os").environ.get("WINDIR", r"C:\Windows"))
            candidate = windows_dir / "System32" / "mspaint.exe"
            if candidate.is_file():
                executable = str(candidate)
        if not executable:
            raise FileNotFoundError("Microsoft Paint was not found on this Windows installation.")
        process = subprocess.Popen(
            [executable, str(editable_path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=False,
            close_fds=False,
        )
        return {
            "status": "opened",
            "application": "Microsoft Paint",
            "source_path": source["path"],
            "editable_copy_path": editable_path.relative_to(root).as_posix(),
            "image_format": source["format"],
            "image_dimensions": {"width": source["width"], "height": source["height"]},
            "process_id": process.pid,
            "original_preserved": True,
            "scope": "one verified BMP, PNG or JPEG in the active workspace paint folder",
            "workspace_file_access_granted": False,
        }


def register_builtin_paint_plugin(
    lifecycle: PluginLifecycleStore,
    runtime: PluginRuntime,
    db_path: str | Path,
) -> bool:
    """Register the fixed Paint adapter; each desktop launch requires approval."""
    existing = lifecycle.get_registry_plugin(PAINT_PLUGIN_ID)
    if existing is None:
        existing = lifecycle.register(
            plugin_id=PAINT_PLUGIN_ID,
            name="Sovereign Paint",
            version="1.0.0",
            source_type="builtin",
            capabilities=PAINT_CAPABILITIES,
            manifest={"publisher": "SovereignOS", "trust": "first_party",
                      "execution": "approved_workspace_image_open"},
        )
    capability_id = "paint.open_workspace_image"
    actual = {item["capability_id"]: item for item in existing.get("capabilities", [])}
    expected = PAINT_CAPABILITIES[0]
    if (
        existing.get("source_type") != "builtin"
        or existing.get("version") != "1.0.0"
        or set(actual) != {capability_id}
        or actual[capability_id].get("execution_target") != "local"
        or actual[capability_id].get("risk_level") != "medium"
        or actual[capability_id].get("version") != expected["version"]
    ):
        return False
    runtime.register_builtin(
        PAINT_PLUGIN_ID, capability_id, PaintOpenWorkspaceImageAdapter(db_path)
    )
    return True


BROWSER_READER_PLUGIN_ID = "sovereign.browser.reader"
BROWSER_READER_CAPABILITIES = [{
    "capability_id": "browser.read_public_page",
    "version": "1",
    "execution_target": "local",
    "risk_level": "low",
    "contract": {
        "input": "object",
        "required": ["url"],
        "description": "Read bounded text from one public HTTP(S) page using pinned public IPs. No cookies, browser credentials, scripts, forms, downloads or private-network access. Returned page text is untrusted external content.",
        "max_url_length": 2048,
        "max_output_characters": 12000,
        "read_only": True,
        "human_approval_required": False,
    },
}]


class BrowserReadPublicPageAdapter(PluginAdapter):
    """Fetch one public page as untrusted text without browser state or side effects."""

    execution_targets = frozenset({"local"})

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        payload = validate_tool_input("browser.read_public_page", payload)
        context.check_cancelled()
        from .safe_web_reader import fetch_public_page_text
        result = fetch_public_page_text(payload["url"])
        context.check_cancelled()
        return {
            "status": "read",
            "url": result["url"],
            "title": result["title"],
            "text": result["text"],
            "truncated": result["truncated"],
            "read_only": True,
            "browser_credentials_accessed": False,
            "cookies_sent": False,
            "scripts_executed": False,
            "content_trust": "untrusted_external_web_content",
        }


def register_builtin_browser_reader_plugin(
    lifecycle: PluginLifecycleStore,
    runtime: PluginRuntime,
) -> bool:
    """Register the explicitly granted, read-only public web reader."""
    existing = lifecycle.get_registry_plugin(BROWSER_READER_PLUGIN_ID)
    if existing is None:
        existing = lifecycle.register(
            plugin_id=BROWSER_READER_PLUGIN_ID,
            name="Sovereign Public Web Reader",
            version="1.0.0",
            source_type="builtin",
            capabilities=BROWSER_READER_CAPABILITIES,
            manifest={"publisher": "SovereignOS", "trust": "first_party",
                      "execution": "pinned_ip_public_read_only"},
        )
    expected = BROWSER_READER_CAPABILITIES[0]
    actual = {item["capability_id"]: item for item in existing.get("capabilities", [])}
    capability_id = expected["capability_id"]
    if (
        existing.get("source_type") != "builtin"
        or existing.get("version") != "1.0.0"
        or set(actual) != {capability_id}
        or actual[capability_id].get("version") != expected["version"]
        or actual[capability_id].get("execution_target") != "local"
        or actual[capability_id].get("risk_level") != "low"
    ):
        return False
    runtime.register_builtin(
        BROWSER_READER_PLUGIN_ID, capability_id, BrowserReadPublicPageAdapter()
    )
    return True


def register_builtin_browser_plugin(
    lifecycle: PluginLifecycleStore,
    runtime: PluginRuntime,
) -> bool:
    """Register the fixed browser URL opener; every launch requires approval."""
    existing = lifecycle.get_registry_plugin(BROWSER_PLUGIN_ID)
    if existing is None:
        existing = lifecycle.register(
            plugin_id=BROWSER_PLUGIN_ID,
            name="Sovereign Browser",
            version="1.0.0",
            source_type="builtin",
            capabilities=BROWSER_CAPABILITIES,
            manifest={"publisher": "SovereignOS", "trust": "first_party",
                      "execution": "approved_url_opening"},
        )
    capability_id = "browser.open_url"
    actual = {item["capability_id"]: item for item in existing.get("capabilities", [])}
    expected = BROWSER_CAPABILITIES[0]
    if (
        existing.get("source_type") != "builtin"
        or existing.get("version") != "1.0.0"
        or set(actual) != {capability_id}
        or actual[capability_id].get("execution_target") != "local"
        or actual[capability_id].get("risk_level") != "medium"
        or actual[capability_id].get("version") != expected["version"]
    ):
        return False
    runtime.register_builtin(BROWSER_PLUGIN_ID, capability_id, BrowserOpenUrlAdapter())
    return True


DOCUMENTS_PLUGIN_ID = "sovereign.documents"
DOCUMENTS_CAPABILITIES = [{
    "capability_id": "documents.open_workspace_odt",
    "version": "1",
    "execution_target": "local",
    "risk_level": "medium",
    "contract": {
        "input": "object",
        "required": ["path"],
        "description": "Open one integrity-checked ODT, DOCX, XLSX or PPTX document inside the active workspace in LibreOffice. Macro-enabled and legacy formats are rejected.",
        "human_approval_required": True,
        "workspace_confined": True,
    },
}]


class OpenWorkspaceOdtAdapter(PluginAdapter):
    """Open one verified workspace-owned, macro-free office document in LibreOffice."""

    execution_targets = frozenset({"local"})

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        if not isinstance(payload, dict) or set(payload) != {"path"}:
            raise ValueError("documents.open_workspace_odt requires exactly one path field.")
        relative_path = payload.get("path")
        if not isinstance(relative_path, str) or not relative_path:
            raise ValueError("Choose a workspace-relative ODT, DOCX, XLSX or PPTX document path.")
        context.check_cancelled()
        from .api import open_workspace_document
        root = workspace_root(self.db_path, context.workspace_id)
        result = open_workspace_document(root, relative_path, launch=True)
        return {
            **result,
            "status": "opened",
            "application": {".odt": "LibreOffice Writer", ".docx": "LibreOffice Writer", ".xlsx": "LibreOffice Calc", ".pptx": "LibreOffice Impress"}[Path(relative_path).suffix.casefold()],
            "scope": "one integrity-checked office document in the active workspace",
            "workspace_file_access_granted": False,
        }


def register_builtin_documents_plugin(
    lifecycle: PluginLifecycleStore,
    runtime: PluginRuntime,
    db_path: str | Path,
) -> bool:
    """Register the fixed ODT opener; every document launch requires approval."""
    existing = lifecycle.get_registry_plugin(DOCUMENTS_PLUGIN_ID)
    if existing is None:
        existing = lifecycle.register(
            plugin_id=DOCUMENTS_PLUGIN_ID,
            name="Sovereign Documents",
            version="1.0.0",
            source_type="builtin",
            capabilities=DOCUMENTS_CAPABILITIES,
            manifest={"publisher": "SovereignOS", "trust": "first_party",
                      "execution": "approved_single_odt_open"},
        )
    capability_id = "documents.open_workspace_odt"
    actual = {item["capability_id"]: item for item in existing.get("capabilities", [])}
    expected = DOCUMENTS_CAPABILITIES[0]
    if (
        existing.get("source_type") != "builtin"
        or existing.get("version") != "1.0.0"
        or set(actual) != {capability_id}
        or actual[capability_id].get("execution_target") != "local"
        or actual[capability_id].get("risk_level") != "medium"
        or actual[capability_id].get("version") != expected["version"]
    ):
        return False
    runtime.register_builtin(
        DOCUMENTS_PLUGIN_ID, capability_id, OpenWorkspaceOdtAdapter(db_path)
    )
    return True


IMAGE_EDITOR_SPECS = {
    "gimp": {
        "plugin_id": "sovereign.gimp",
        "plugin_name": "Sovereign GIMP",
        "capability_id": "gimp.open_workspace_image",
        "application": "GIMP",
        "executables": ("gimp", "gimp-3.0", "gimp-2.10", "gimp.exe", "gimp-3.0.exe", "gimp-2.10.exe"),
        "relative_paths": (
            "GIMP 3/bin/gimp-3.0.exe",
            "GIMP 2/bin/gimp-2.10.exe",
            "GIMP 2/bin/gimp.exe",
        ),
    },
    "krita": {
        "plugin_id": "sovereign.krita",
        "plugin_name": "Sovereign Krita",
        "capability_id": "krita.open_workspace_image",
        "application": "Krita",
        "executables": ("krita", "krita.exe"),
        "relative_paths": (
            "Krita (x64)/bin/krita.exe",
            "Krita/bin/krita.exe",
        ),
    },
}




def _verified_workspace_editor_image(db_path: str | Path, workspace_id: str, relative_path: str):
    """Read one bounded, structurally checked BMP/PNG/JPEG from this workspace."""
    import struct
    import zlib

    if (
        not isinstance(relative_path, str) or not relative_path
        or "\x00" in relative_path or "\\" in relative_path
    ):
        raise ValueError("Choose a valid workspace-relative image path.")
    relative = Path(relative_path)
    if (
        relative.is_absolute() or len(relative.parts) != 2
        or relative.parts[0] != "paint"
        or any(part in {"", ".", ".."} for part in relative.parts)
        or relative.suffix.casefold() not in {".bmp", ".png", ".jpg", ".jpeg"}
    ):
        raise ValueError("Image editors can open only BMP, PNG or JPEG files in the active workspace paint folder.")
    root = workspace_root(db_path, workspace_id)
    folder = root / "paint"
    if folder.is_symlink() or not folder.is_dir():
        raise FileNotFoundError("The active workspace paint folder does not exist.")
    source = root / relative
    if source.is_symlink() or not source.is_file():
        raise ValueError("The selected workspace image is not a regular file.")
    resolved = source.resolve()
    try:
        resolved.relative_to(folder.resolve())
    except ValueError as exc:
        raise ValueError("The selected image resolves outside the active workspace paint folder.") from exc
    data = resolved.read_bytes()
    if not data or len(data) > 25 * 1024 * 1024:
        raise ValueError("Workspace images must be between 1 byte and 25 MB.")
    suffix = resolved.suffix.casefold()
    width = height = 0
    if suffix == ".bmp":
        if len(data) < 54 or data[:2] != b"BM":
            raise ValueError("The selected BMP file is malformed.")
        declared = struct.unpack_from("<I", data, 2)[0]
        pixel_offset = struct.unpack_from("<I", data, 10)[0]
        width, raw_height, planes, bits = struct.unpack_from("<iiHH", data, 18)
        height = abs(raw_height)
        if (
            declared != len(data) or pixel_offset < 54 or pixel_offset >= len(data)
            or width <= 0 or raw_height == 0 or planes != 1 or bits not in {24, 32}
        ):
            raise ValueError("The selected BMP file is not a supported bounded bitmap.")
    elif suffix == ".png":
        if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n":
            raise ValueError("The selected PNG file is malformed.")
        length = struct.unpack_from(">I", data, 8)[0]
        if length != 13 or data[12:16] != b"IHDR":
            raise ValueError("The selected PNG has no valid image header.")
        width, height = struct.unpack_from(">II", data, 16)
        expected_crc = struct.unpack_from(">I", data, 29)[0]
        if zlib.crc32(data[12:29]) & 0xFFFFFFFF != expected_crc:
            raise ValueError("The selected PNG image header failed its integrity check.")
    else:
        if len(data) < 12 or data[:2] != b"\xff\xd8":
            raise ValueError("The selected JPEG file is malformed.")
        cursor = 2
        sof = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
        while cursor < len(data):
            if data[cursor] != 0xFF:
                raise ValueError("The selected JPEG marker stream is malformed.")
            while cursor < len(data) and data[cursor] == 0xFF:
                cursor += 1
            if cursor >= len(data):
                break
            marker = data[cursor]
            cursor += 1
            if marker in {0xD8, 0xD9, 0x01} or 0xD0 <= marker <= 0xD7:
                if marker == 0xD9:
                    break
                continue
            if cursor + 2 > len(data):
                break
            segment_length = struct.unpack_from(">H", data, cursor)[0]
            if segment_length < 2 or cursor + segment_length > len(data):
                raise ValueError("The selected JPEG segment is truncated.")
            if marker in sof:
                if segment_length < 8:
                    raise ValueError("The selected JPEG frame header is malformed.")
                height, width = struct.unpack_from(">HH", data, cursor + 3)
                break
            cursor += segment_length
        if not width or not height:
            raise ValueError("The selected JPEG has no supported frame header.")
    if width < 1 or height < 1 or width > 20000 or height > 20000 or width * height > 100_000_000:
        raise ValueError("The selected image dimensions exceed the supported safety limit.")
    return {
        "path": resolved.relative_to(root).as_posix(),
        "file_name": resolved.name,
        "data": data,
        "format": suffix.lstrip(".").upper(),
        "width": width,
        "height": height,
    }


class WorkspaceImageEditorAdapter(PluginAdapter):
    """Open one verified workspace BMP, PNG or JPEG in a fixed editor."""

    execution_targets = frozenset({"local"})

    def __init__(self, db_path: str | Path, editor_id: str):
        if editor_id not in IMAGE_EDITOR_SPECS:
            raise ValueError("Unsupported built-in image editor.")
        self.db_path = Path(db_path)
        self.editor_id = editor_id
        self.spec = IMAGE_EDITOR_SPECS[editor_id]

    def _executable(self):
        import os
        import shutil

        for name in self.spec["executables"]:
            located = shutil.which(name)
            if located and Path(located).is_file():
                return str(Path(located).resolve())
        roots = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
            Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local"))) / "Programs",
        ]
        for root in roots:
            for relative in self.spec["relative_paths"]:
                candidate = root / relative
                if candidate.is_file() and candidate.name.casefold() in {
                    name.casefold() for name in self.spec["executables"]
                }:
                    return str(candidate.resolve())
        raise FileNotFoundError(
            f"{self.spec['application']} was detected or requested, but its supported executable "
            "could not be resolved. Add its executable to PATH or install it in a supported location."
        )

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        if not isinstance(payload, dict) or set(payload) != {"path"}:
            raise ValueError(f"{self.spec['capability_id']} requires exactly one path field.")
        context.check_cancelled()
        source = _verified_workspace_editor_image(
            self.db_path, context.workspace_id, payload.get("path")
        )
        executable = self._executable()
        root = workspace_root(self.db_path, context.workspace_id)
        source_path = root / source["path"]
        editable_path = source_path.with_name(
            source_path.stem + "-" + self.editor_id + "-edit-" + uuid4().hex[:10] + source_path.suffix
        )
        with editable_path.open("xb") as output:
            output.write(source["data"])
        context.check_cancelled()
        import subprocess
        process = subprocess.Popen(
            [executable, str(editable_path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=False,
            close_fds=False,
        )
        return {
            "status": "opened",
            "application": self.spec["application"],
            "source_path": source["path"],
            "editable_copy_path": editable_path.relative_to(root).as_posix(),
            "image_format": source["format"],
            "image_dimensions": {"width": source["width"], "height": source["height"]},
            "process_id": process.pid,
            "original_preserved": True,
            "scope": "one verified BMP, PNG or JPEG in the active workspace paint folder",
            "workspace_file_access_granted": False,
        }



def _register_image_editor_plugin(lifecycle, runtime, db_path, editor_id):
    spec = IMAGE_EDITOR_SPECS[editor_id]
    capability = [{
        "capability_id": spec["capability_id"],
        "version": "1",
        "execution_target": "local",
        "risk_level": "medium",
        "contract": {
            "input": "object",
            "required": ["path"],
            "description": f"Open one verified workspace BMP, PNG or JPEG in {spec['application']} using an editable copy; preserve the original.",
            "human_approval_required": True,
            "workspace_confined": True,
        },
    }]
    existing = lifecycle.get_registry_plugin(spec["plugin_id"])
    if existing is None:
        existing = lifecycle.register(
            plugin_id=spec["plugin_id"],
            name=spec["plugin_name"],
            version="1.0.0",
            source_type="builtin",
            capabilities=capability,
            manifest={"publisher": "SovereignOS", "trust": "first_party",
                      "execution": "approved_single_workspace_image"},
        )
    actual = {item["capability_id"]: item for item in existing.get("capabilities", [])}
    expected = capability[0]
    if (
        existing.get("source_type") != "builtin"
        or existing.get("version") != "1.0.0"
        or set(actual) != {spec["capability_id"]}
        or actual[spec["capability_id"]].get("execution_target") != "local"
        or actual[spec["capability_id"]].get("risk_level") != "medium"
        or actual[spec["capability_id"]].get("version") != expected["version"]
    ):
        return False
    runtime.register_builtin(
        spec["plugin_id"], spec["capability_id"],
        WorkspaceImageEditorAdapter(db_path, editor_id),
    )
    return True


def register_builtin_gimp_plugin(lifecycle, runtime, db_path):
    return _register_image_editor_plugin(lifecycle, runtime, db_path, "gimp")


def register_builtin_krita_plugin(lifecycle, runtime, db_path):
    return _register_image_editor_plugin(lifecycle, runtime, db_path, "krita")
