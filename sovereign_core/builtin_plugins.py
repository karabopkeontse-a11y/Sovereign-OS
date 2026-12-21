"""First-party, least-privilege adapters shipped with SovereignOS.

Only fixed application code is registered here. Registry metadata never selects
Python modules or imports third-party packages.
"""
from __future__ import annotations

from pathlib import Path, PurePosixPath
from collections.abc import Mapping
from uuid import uuid4
import hashlib
import shutil
import subprocess
import time

# Keep the concrete process class stable when tests or integrations mock Popen.
_PopenProcess = subprocess.Popen


def resolve_office_application(extension: str, *, windows: bool | None = None) -> tuple[str | None, str | None]:
    """Resolve LibreOffice or the matching Microsoft Office app for a safe document format."""
    import os

    windows = os.name == "nt" if windows is None else bool(windows)
    roots = [
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")),
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")),
        Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local"))),
    ] if windows else []
    libreoffice_candidates = [shutil.which("soffice"), shutil.which("libreoffice")]
    for root in roots:
        libreoffice_candidates.extend([
            str(root / "LibreOffice" / "program" / "soffice.exe"),
            str(root / "Programs" / "LibreOffice" / "program" / "soffice.exe"),
        ])
    libreoffice = next(
        (item for item in libreoffice_candidates if item and Path(item).is_file()),
        None,
    )
    if libreoffice:
        labels = {
            ".odt": "LibreOffice Writer", ".docx": "LibreOffice Writer",
            ".xlsx": "LibreOffice Calc", ".pptx": "LibreOffice Impress",
        }
        return labels.get(extension, "LibreOffice"), libreoffice
    if not windows:
        return None, None
    office = {
        ".odt": ("Microsoft Word", "winword.exe", "winword"),
        ".docx": ("Microsoft Word", "winword.exe", "winword"),
        ".xlsx": ("Microsoft Excel", "excel.exe", "excel"),
        ".pptx": ("Microsoft PowerPoint", "powerpnt.exe", "powerpnt"),
    }.get(extension)
    if not office:
        return None, None
    label, executable_name, command_name = office
    candidates = [shutil.which(command_name), shutil.which(executable_name)]
    for root in roots:
        for version in ("16", "15", "14"):
            candidates.extend([
                str(root / "Microsoft Office" / "root" / ("Office" + version) / executable_name),
                str(root / "Microsoft Office" / ("Office" + version) / executable_name),
            ])
        candidates.append(str(root / "Microsoft" / "WindowsApps" / executable_name))
    executable = next((item for item in candidates if item and Path(item).is_file()), None)
    return (label, executable) if executable else (None, None)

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

    def health_check(self, workspace_id: str | None = None) -> dict:
        if not workspace_id:
            return {"available": False, "reason": "A workspace identity is required for file access."}
        try:
            root = workspace_root(self.db_path, workspace_id)
            return {"available": root.is_dir() and not root.is_symlink(), "workspace_root_available": True}
        except (OSError, ValueError) as exc:
            return {"available": False, "reason": str(exc)[:240]}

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

    def health_check(self, workspace_id: str | None = None) -> dict:
        from .local_tool_discovery import discover_local_tools
        return {"available": callable(discover_local_tools), "inventory_only": True}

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


LOCAL_DEVELOPER_PLUGIN_ID = "sovereign.local.developer"
LOCAL_DEVELOPER_CAPABILITIES = [
    {
        "capability_id": "developer.git.status", "version": "1",
        "execution_target": "local", "risk_level": "low",
        "contract": {"input": "object", "required": ["project_path"],
                     "description": "Read Git branch and tracked-file status inside one selected workspace project. No network or mutations."},
    },
    {
        "capability_id": "developer.git.init", "version": "1",
        "execution_target": "local", "risk_level": "high",
        "contract": {"input": "object", "required": ["project_path"],
                     "description": "Initialize local Git metadata in one selected workspace project. Does not add remotes, commit, push or access the network.",
                     "human_approval_required": True},
    },
    {
        "capability_id": "developer.python.syntax_check", "version": "1",
        "execution_target": "local", "risk_level": "low",
        "contract": {"input": "object", "required": ["project_path"],
                     "description": "Parse bounded Python source files in one workspace project without executing project code."},
    },
    {
        "capability_id": "developer.python.tests", "version": "1",
        "execution_target": "local", "risk_level": "high",
        "contract": {"input": "object", "required": ["project_path"],
                     "description": "Run the fixed Python unittest discovery command in one workspace project. Executes project test code and requires persisted human approval.",
                     "human_approval_required": True, "timeout_seconds": 180,
                     "network_isolation": "not_guaranteed"},
    },
    {
        "capability_id": "developer.node.tests", "version": "1",
        "execution_target": "local", "risk_level": "high",
        "contract": {"input": "object", "required": ["project_path"],
                     "description": "Run the fixed Node built-in --test runner in one selected workspace project. Executes project test code and requires persisted human approval.",
                     "human_approval_required": True, "timeout_seconds": 180,
                     "network_isolation": "not_guaranteed"},
    },
    {
        "capability_id": "developer.node.syntax_check", "version": "1",
        "execution_target": "local", "risk_level": "low",
        "contract": {"input": "object", "required": ["project_path", "path"],
                     "description": "Run Node.js syntax-only validation on one JavaScript source file. Does not execute the file."},
    },
]


class LocalDeveloperAdapter(PluginAdapter):
    """Expose fixed, workspace-confined development operations."""

    execution_targets = frozenset({"local"})

    def __init__(self, capability_id: str, db_path: str | Path):
        self.capability_id = capability_id
        self.db_path = Path(db_path)

    def health_check(self, workspace_id: str | None = None) -> dict:
        from .local_developer import developer_tool_health
        health = developer_tool_health()
        tool = {
            "developer.git.status": "git",
            "developer.git.init": "git",
            "developer.python.syntax_check": "python",
            "developer.python.tests": "python",
            "developer.node.syntax_check": "node",
            "developer.node.tests": "node",
        }[self.capability_id]
        selected = health["tools"][tool]
        return {
            "available": bool(selected["available"]),
            "application": tool.title(),
            "executable": selected["executable"],
            "reason": "" if selected["available"] else tool.title() + " executable was not found.",
        }

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        from .local_developer import execute_local_developer_tool
        from .agent_tools import validate_tool_input, workspace_root
        arguments = validate_tool_input(self.capability_id, dict(payload))
        context.check_cancelled()
        root = workspace_root(self.db_path, context.workspace_id)
        return execute_local_developer_tool(
            self.capability_id, arguments, root, context.check_cancelled
        )


def register_builtin_local_developer_plugin(lifecycle, runtime, db_path) -> bool:
    """Register local developer operations; test execution remains approval-gated."""
    existing = lifecycle.get_registry_plugin(LOCAL_DEVELOPER_PLUGIN_ID)
    if existing is None:
        existing = lifecycle.register(
            plugin_id=LOCAL_DEVELOPER_PLUGIN_ID,
            name="Sovereign Local Developer Tools",
            version="1.2.0",
            source_type="builtin",
            capabilities=LOCAL_DEVELOPER_CAPABILITIES,
            manifest={"publisher": "SovereignOS", "trust": "first_party",
                      "execution": "workspace_scoped_fixed_operations"},
        )
    if existing.get("version") in {"1.0.0", "1.1.0"}:
        previous_version = existing["version"]
        if not lifecycle.upgrade_builtin_additive(
            LOCAL_DEVELOPER_PLUGIN_ID, previous_version, "1.2.0",
            LOCAL_DEVELOPER_CAPABILITIES,
        ):
            return False
        existing = lifecycle.get_registry_plugin(LOCAL_DEVELOPER_PLUGIN_ID)
    expected = {item["capability_id"]: item for item in LOCAL_DEVELOPER_CAPABILITIES}
    actual = {item["capability_id"]: item for item in existing.get("capabilities", [])}
    if (
        existing.get("source_type") != "builtin"
        or existing.get("version") != "1.2.0"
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
        adapter = LocalDeveloperAdapter(capability_id, db_path)
        runtime.register_builtin(LOCAL_DEVELOPER_PLUGIN_ID, capability_id, adapter)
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

    def health_check(self, workspace_id: str | None = None) -> dict:
        import webbrowser
        return {
            "available": callable(webbrowser.open_new_tab),
            "handler_verified_on_invocation": True,
            "reason": "The URL adapter is loaded; the operating-system browser handler is verified only when the approved URL is opened.",
        }

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        import webbrowser
        from urllib.parse import urlsplit

        if not isinstance(payload, Mapping) or set(payload) not in ({"url"}, {"url", "mode"}):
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

    def health_check(self, workspace_id: str | None = None) -> dict:
        import webbrowser
        return {
            "available": callable(webbrowser.open),
            "handler_verified_on_invocation": True,
            "reason": "The draft adapter is loaded; the operating-system mailto handler is verified only when a draft is opened. No message is sent.",
        }

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        import webbrowser
        from email.utils import getaddresses
        from urllib.parse import quote, urlencode

        if not isinstance(payload, Mapping) or set(payload) != {"to", "subject", "body"}:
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
        "description": "Open a verified raster image selected from anywhere inside the active workspace in Microsoft Paint. Unsupported Paint formats are converted to a separate PNG working copy; the original is preserved.",
        "human_approval_required": True,
        "workspace_confined": True,
    },
}]


def _wait_for_paint_image_window(process_id: int, image_stem: str, timeout_seconds: float = 8.0) -> str | None:
    """Return the visible Paint window title only when it belongs to this process and image."""
    import os

    if os.name != "nt":
        return None

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found_title: list[str] = []

    enum_callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def inspect_window(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        owner_pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner_pid))
        if owner_pid.value != int(process_id):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        title = buffer.value.strip()
        if image_stem.casefold() in title.casefold() and "paint" in title.casefold():
            found_title.append(title)
            return False
        return True

    callback = enum_callback_type(inspect_window)
    deadline = time.monotonic() + max(0.0, timeout_seconds)
    while time.monotonic() <= deadline:
        user32.EnumWindows(callback, 0)
        if found_title:
            return found_title[0]
        time.sleep(0.2)
    return None


def _wait_for_editor_document_window(
    process_id: int, document_stem: str, timeout_seconds: float = 8.0
) -> str | None:
    """Verify a visible Windows window owned by the launched editor contains the document name."""
    import os

    if os.name != "nt":
        return None

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found_title: list[str] = []
    enum_callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def inspect_window(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        owner_pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner_pid))
        if owner_pid.value != int(process_id):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        title = buffer.value.strip()
        if document_stem.casefold() in title.casefold():
            found_title.append(title)
            return False
        return True

    callback = enum_callback_type(inspect_window)
    deadline = time.monotonic() + max(0.0, timeout_seconds)
    while time.monotonic() <= deadline:
        user32.EnumWindows(callback, 0)
        if found_title:
            return found_title[0]
        time.sleep(0.2)
    return None


class PaintOpenWorkspaceImageAdapter(PluginAdapter):
    """Launch Microsoft Paint with one integrity-checked workspace image copy."""

    execution_targets = frozenset({"local"})

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)

    def health_check(self, workspace_id: str | None = None) -> dict:
        import os
        candidates = [
            shutil.which("mspaint.exe"), shutil.which("mspaint"),
            str(Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WindowsApps" / "mspaint.exe"),
            str(Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32" / "mspaint.exe"),
        ]
        executable = next((item for item in candidates if item and Path(item).is_file()), None)
        return {"available": bool(executable), "application": "Microsoft Paint",
                "executable": executable, "reason": "" if executable else "Microsoft Paint executable was not found."}

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        if not isinstance(payload, Mapping) or set(payload) != {"path"}:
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
        edit_folder = root / "paint-edits"
        if edit_folder.is_symlink():
            raise ValueError("The workspace Paint edit folder cannot be a symbolic link.")
        edit_folder.mkdir(parents=True, exist_ok=True)
        editable_path = edit_folder / ("so-paint-" + uuid4().hex[:12] + source["editable_suffix"])
        with editable_path.open("xb") as output:
            output.write(source["data"])
        context.check_cancelled()
        executable = shutil.which("mspaint.exe") or shutil.which("mspaint")
        if not executable and __import__("os").name == "nt":
            # Microsoft Store Paint commonly exposes its execution alias here,
            # even when the directory is absent from the service PATH.
            local_app_alias = (
                Path(__import__("os").environ.get("LOCALAPPDATA", ""))
                / "Microsoft" / "WindowsApps" / "mspaint.exe"
            )
            if local_app_alias.is_file():
                executable = str(local_app_alias)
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
        # Popen only proves that Windows accepted a launch request. Report
        # "opened" only after a visible Paint window owned by this process
        # identifies the exact editable image in its title bar.
        window_title = None
        if isinstance(process, _PopenProcess):
            window_title = _wait_for_paint_image_window(
                process.pid, editable_path.stem
            )
        verified_open = bool(window_title)
        return {
            "status": "opened" if verified_open else "launch_pending",
            "launch_status": "process_started",
            "window_verified": verified_open,
            "window_title": window_title,
            "application": "Microsoft Paint",
            "source_path": source["path"],
            "source_sha256": hashlib.sha256(source["data"]).hexdigest(),
            "editable_copy_sha256": hashlib.sha256(editable_path.read_bytes()).hexdigest(),
            "editable_copy_path": editable_path.relative_to(root).as_posix(),
            "image_format": source["format"],
            "editable_copy_format": source["editable_suffix"].lstrip(".").upper(),
            "converted_to_png": source["converted_to_png"],
            "source_frame_count": source["frame_count"],
            "image_dimensions": {"width": source["width"], "height": source["height"]},
            "process_id": process.pid,
            "original_preserved": True,
            "scope": "one verified raster image in the active workspace; original preserved",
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

    def health_check(self, workspace_id: str | None = None) -> dict:
        from .safe_web_reader import fetch_public_page_text
        return {
            "available": callable(fetch_public_page_text),
            "public_network_checked_per_request": True,
            "reason": "The safe reader is loaded; public connectivity is verified for each requested URL.",
        }

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        payload = validate_tool_input("browser.read_public_page", dict(payload))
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
        "description": "Open one integrity-checked ODT, DOCX, XLSX or PPTX document in LibreOffice or the matching Microsoft Office app. Macro-enabled and legacy formats are rejected.",
        "human_approval_required": True,
        "workspace_confined": True,
    },
}]


class OpenWorkspaceOdtAdapter(PluginAdapter):
    """Open one verified workspace-owned, macro-free office document in LibreOffice."""

    execution_targets = frozenset({"local"})

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)

    def health_check(self, workspace_id: str | None = None) -> dict:
        supported = {}
        for extension in (".odt", ".docx", ".xlsx", ".pptx"):
            application, executable = resolve_office_application(extension)
            if executable:
                supported[extension.lstrip(".").upper()] = application
        return {
            "available": bool(supported),
            "application": "Office document editors",
            "available_formats": supported,
            "reason": "" if supported else "LibreOffice or a matching Microsoft Office application was not found.",
        }

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        if not isinstance(payload, Mapping) or set(payload) != {"path"}:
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
            "status": "opened" if result.get("opened") else "launch_pending",
            "application": result.get("application", "Office document editor"),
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
    "inkscape": {
        "plugin_id": "sovereign.inkscape",
        "plugin_name": "Sovereign Inkscape",
        "capability_id": "inkscape.open_workspace_image",
        "application": "Inkscape",
        "executables": ("inkscape", "inkscape.exe"),
        "relative_paths": ("Inkscape/bin/inkscape.exe", "Inkscape/inkscape.exe"),
    },
    "photoshop": {
        "plugin_id": "sovereign.photoshop",
        "plugin_name": "Sovereign Photoshop",
        "capability_id": "photoshop.open_workspace_image",
        "application": "Adobe Photoshop",
        "executables": ("photoshop", "photoshop.exe", "Photoshop.exe"),
        "relative_paths": (
            "Adobe/Adobe Photoshop 2026/Photoshop.exe",
            "Adobe/Adobe Photoshop 2025/Photoshop.exe",
            "Adobe/Adobe Photoshop 2024/Photoshop.exe",
            "Adobe/Adobe Photoshop 2023/Photoshop.exe",
            "Adobe/Adobe Photoshop 2022/Photoshop.exe",
            "Adobe/Adobe Photoshop 2021/Photoshop.exe",
            "Adobe/Adobe Photoshop 2020/Photoshop.exe",
        ),
    },
}




def _verified_workspace_editor_image(
    db_path: str | Path, workspace_id: str, relative_path: str, *, normalize_for_paint: bool = True
):
    """Read a bounded, verified raster image and normalize editor-incompatible formats."""
    import io
    import warnings
    from PIL import Image, ImageOps

    # Optional codecs are already part of requirements-api. Register them when
    # present so HEIF/HEIC and AVIF images are discoverable like other raster files.
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    try:
        import pillow_avif  # noqa: F401
    except ImportError:
        pass

    if (
        not isinstance(relative_path, str) or not relative_path
        or "\x00" in relative_path or "\\" in relative_path
    ):
        raise ValueError("Choose a valid workspace-relative image path.")
    relative = PurePosixPath(relative_path)
    if (
        relative.is_absolute() or not relative.parts
        or any(part in {"", ".", ".."} or ":" in part for part in relative.parts)
    ):
        raise ValueError("Choose an image from inside the active workspace.")

    root = workspace_root(db_path, workspace_id).resolve()
    source = root.joinpath(*relative.parts)
    for depth in range(1, len(relative.parts) + 1):
        component = root.joinpath(*relative.parts[:depth])
        if component.is_symlink():
            raise ValueError("Workspace image paths cannot traverse symbolic links.")
    if not source.is_file():
        raise ValueError("The selected workspace image is not a regular file.")
    resolved = source.resolve(strict=True)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError("The selected image resolves outside the active workspace.") from exc

    size = resolved.stat().st_size
    if size < 1 or size > 25 * 1024 * 1024:
        raise ValueError("Workspace images must be between 1 byte and 25 MB.")
    data = resolved.read_bytes()

    # Use Pillow's installed decoder registry rather than trusting file extensions.
    # Keep this to raster formats; vector/document formats are handled by their
    # appropriate editor instead of being mistaken for a bitmap.
    allowed_formats = {
        "AVIF", "BMP", "BLP", "BUFR", "CUR", "DCX", "DDS", "DIB", "FITS", "FLI", "FTEX", "GBR", "GIF", "GRIB", "HDF5", "HEIF",
        "ICNS", "ICO", "IM", "IPTC", "JPEG", "JPEG2000", "JPEGXL", "MCIDAS",
        "MPO", "MSP", "PCX", "PIXAR", "PNG", "PPM", "PSD", "QOI", "SGI",
        "SPIDER", "SUN", "TGA", "TIFF", "WEBP", "XBM", "XPM",
    }
    registered = Image.registered_extensions()
    suffix = resolved.suffix.casefold()
    expected_format = registered.get(suffix)
    if not expected_format or expected_format not in allowed_formats:
        raise ValueError(
            "This image format is not supported by the installed image decoder. "
            "Choose a common raster image such as PNG, JPEG, BMP, GIF, TIFF, WebP or HEIC."
        )

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                detected_format = image.format
                width, height = image.size
                frame_count = int(getattr(image, "n_frames", 1))
                if detected_format != expected_format and not (expected_format == "DIB" and detected_format == "BMP"):
                    raise ValueError("The image contents do not match the file extension.")
                if (
                    width < 1 or height < 1 or width > 20000 or height > 20000
                    or width * height > 100_000_000
                ):
                    raise ValueError("The selected image dimensions exceed the supported safety limit.")
                image.verify()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError("The selected image exceeds the supported safety limit.") from exc
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("The selected image is damaged or its format could not be verified.") from exc

    # Microsoft Paint reliably edits the classic Windows raster formats. Other
    # Pillow-supported raster formats are converted to a PNG working copy, so
    # Paint version/codec differences never require changing the user's original.
    paint_native_extensions = {
        ".bmp", ".dib", ".png", ".jpg", ".jpeg", ".jpe", ".jfif",
        ".gif", ".tif", ".tiff",
    }
    converted_to_png = normalize_for_paint and (suffix not in paint_native_extensions or frame_count > 1)
    editable_data = data
    editable_suffix = suffix
    if converted_to_png:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(data)) as image:
                    image.seek(0)
                    frame = ImageOps.exif_transpose(image)
                    has_alpha = "A" in frame.getbands() or "transparency" in frame.info
                    frame = frame.convert("RGBA" if has_alpha else "RGB")
                    output = io.BytesIO()
                    frame.save(output, format="PNG")
                    editable_data = output.getvalue()
                    editable_suffix = ".png"
        except Exception as exc:
            raise ValueError("The selected image could not be safely converted for Microsoft Paint.") from exc

    return {
        "path": resolved.relative_to(root).as_posix(),
        "file_name": resolved.name,
        "data": editable_data,
        "format": "JPG" if detected_format == "JPEG" and suffix in {".jpg", ".jpe", ".jfif"} else detected_format,
        "width": width,
        "height": height,
        "editable_suffix": editable_suffix,
        "converted_to_png": converted_to_png,
        "frame_count": frame_count,
    }


class WorkspaceImageEditorAdapter(PluginAdapter):
    """Open one verified workspace raster image in a fixed editor."""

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

    def health_check(self, workspace_id: str | None = None) -> dict:
        try:
            executable = self._executable()
            return {"available": True, "application": self.spec["application"],
                    "executable": executable, "reason": ""}
        except FileNotFoundError as exc:
            return {"available": False, "application": self.spec["application"],
                    "executable": None, "reason": str(exc)}

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        if not isinstance(payload, Mapping) or set(payload) != {"path"}:
            raise ValueError(f"{self.spec['capability_id']} requires exactly one path field.")
        context.check_cancelled()
        source = _verified_workspace_editor_image(
            self.db_path, context.workspace_id, payload.get("path"), normalize_for_paint=False
        )
        executable = self._executable()
        root = workspace_root(self.db_path, context.workspace_id)
        source_path = root / source["path"]
        editable_path = source_path.with_name(
            source_path.stem + "-" + self.editor_id + "-edit-" + uuid4().hex[:10]
            + source["editable_suffix"]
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
        window_title = _wait_for_editor_document_window(process.pid, editable_path.stem)
        verified_open = bool(window_title)
        return {
            "status": "opened" if verified_open else "launch_pending",
            "launch_status": "process_started",
            "window_verified": verified_open,
            "window_title": window_title,
            "application": self.spec["application"],
            "source_path": source["path"],
            "source_sha256": hashlib.sha256(source["data"]).hexdigest(),
            "editable_copy_sha256": hashlib.sha256(editable_path.read_bytes()).hexdigest(),
            "editable_copy_path": editable_path.relative_to(root).as_posix(),
            "image_format": source["format"],
            "editable_copy_format": source["editable_suffix"].lstrip(".").upper(),
            "converted_to_png": source["converted_to_png"],
            "source_frame_count": source["frame_count"],
            "image_dimensions": {"width": source["width"], "height": source["height"]},
            "process_id": process.pid,
            "original_preserved": True,
            "scope": "one verified raster image in the active workspace; original preserved",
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
            "description": f"Open one verified workspace raster image in {spec['application']}; normalize formats the editor cannot open and preserve the original.",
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


def register_builtin_inkscape_plugin(lifecycle, runtime, db_path):
    return _register_image_editor_plugin(lifecycle, runtime, db_path, "inkscape")


def register_builtin_photoshop_plugin(lifecycle, runtime, db_path):
    return _register_image_editor_plugin(lifecycle, runtime, db_path, "photoshop")


VLC_PLUGIN_ID = "sovereign.vlc"
FFMPEG_PLUGIN_ID = "sovereign.ffmpeg"
WORKSPACE_MEDIA_CAPABILITIES = {
    VLC_PLUGIN_ID: [{
        "capability_id": "media.vlc.open_workspace_video", "version": "1",
        "execution_target": "local", "risk_level": "medium",
        "contract": {"input": "object", "required": ["path"],
                     "description": "Open one video from the active workspace media folder in VLC and verify the launched VLC window. No playlist, remote URL or arbitrary arguments.",
                     "human_approval_required": True},
    }],
    FFMPEG_PLUGIN_ID: [{
        "capability_id": "media.ffmpeg.convert_video", "version": "1",
        "execution_target": "local", "risk_level": "high",
        "contract": {"input": "object", "required": ["path"],
                     "description": "Create a new 720p H.264/AAC MP4 in the active workspace media folder using fixed local-file-only FFmpeg arguments. Preserves the original, never overwrites, caps input at 100 MB, output at 512 MB and duration at 10 minutes.",
                     "human_approval_required": True, "timeout_seconds": 180,
                     "network_access": False},
    }],
}


class WorkspaceMediaAdapter(PluginAdapter):
    """Fixed, workspace-confined VLC/FFmpeg operations."""

    execution_targets = frozenset({"local"})

    def __init__(self, db_path, tool_name: str):
        self.db_path = Path(db_path)
        self.tool_name = tool_name

    def health_check(self, workspace_id: str | None = None) -> dict:
        import shutil
        executable_name = "vlc" if self.tool_name == "media.vlc.open_workspace_video" else "ffmpeg"
        executable = shutil.which(executable_name) or shutil.which(executable_name + ".exe")
        return {
            "available": bool(executable),
            "executable_found": bool(executable),
            "reason": "" if executable else executable_name.upper() + " is not installed or is not available on PATH.",
        }

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        from .workspace_media_tools import execute_workspace_media_tool
        arguments = validate_tool_input(self.tool_name, dict(payload))
        root = workspace_root(self.db_path, context.workspace_id)
        return execute_workspace_media_tool(
            self.tool_name, arguments, root, context.check_cancelled,
        )


def register_builtin_workspace_media_plugins(
    lifecycle: PluginLifecycleStore, runtime: PluginRuntime, db_path,
) -> bool:
    definitions = {
        VLC_PLUGIN_ID: ("Sovereign VLC Media Player", "Verified workspace video playback"),
        FFMPEG_PLUGIN_ID: ("Sovereign FFmpeg Media Tools", "Bounded, approved workspace video conversion"),
    }
    for plugin_id, (name, description) in definitions.items():
        capabilities = WORKSPACE_MEDIA_CAPABILITIES[plugin_id]
        existing = lifecycle.get_registry_plugin(plugin_id)
        if existing is None:
            lifecycle.register(
                plugin_id=plugin_id, name=name, version="1.0.0",
                source_type="builtin", capabilities=capabilities,
                manifest={"publisher": "SovereignOS", "trust": "first_party",
                          "description": description, "execution_target": "local"},
            )
            existing = lifecycle.get_registry_plugin(plugin_id)
        expected = {item["capability_id"]: item for item in capabilities}
        actual = {item["capability_id"]: item for item in existing.get("capabilities", [])}
        if (
            existing.get("source_type") != "builtin"
            or existing.get("version") != "1.0.0"
            or set(actual) != set(expected)
        ):
            return False
        for capability_id, definition in expected.items():
            registered = actual[capability_id]
            if (
                registered.get("version") != definition["version"]
                or registered.get("execution_target") != definition["execution_target"]
                or registered.get("risk_level") != definition["risk_level"]
            ):
                return False
        for capability_id in expected:
            runtime.register_builtin(
                plugin_id, capability_id, WorkspaceMediaAdapter(db_path, capability_id)
            )
    return True
