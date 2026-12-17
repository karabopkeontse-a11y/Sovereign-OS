"""Safe local application discovery for SovereignOS.

Discovery is inventory-only: it never launches a program, imports a plugin, reads
browser profiles, inspects credentials, or grants capabilities. Unknown tools are
reported as unclassified candidates for review.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

MAX_RESULTS = 250
KNOWN_TOOLS = {
    "paint": {
        "names": {"mspaint", "paint"},
        "category": "creative",
        "capabilities": ["open_image_for_manual_editing"],
        "risk": "medium",
    },
    "browser": {
        "names": {"msedge", "chrome", "firefox", "brave", "opera"},
        "category": "browser",
        "capabilities": ["open_user_approved_url", "read_public_page_text_without_browser_credentials"],
        "risk": "medium",
    },
    "image_editor": {
        "names": {"gimp", "krita", "inkscape", "photoshop"},
        "category": "creative",
        "capabilities": ["open_image_for_manual_editing"],
        "risk": "medium",
    },
    "office": {
        "names": {"winword", "excel", "powerpnt", "soffice", "libreoffice"},
        "category": "productivity",
        "capabilities": ["open_document_for_manual_editing"],
        "risk": "medium",
    },
    "email": {
        "names": {"outlook", "thunderbird"},
        "category": "communication",
        "capabilities": ["compose_email_draft_in_default_mail_client"],
        "risk": "medium",
    },
    "communication": {
        "names": {"whatsapp", "telegram"},
        "category": "communication",
        "capabilities": ["open_application"],
        "risk": "high",
    },
    "development": {
        "names": {"git", "python", "node", "code", "docker"},
        "category": "development",
        "capabilities": ["diagnostic_presence_only"],
        "risk": "medium",
    },
    "media": {
        "names": {"obs", "ffmpeg", "vlc"},
        "category": "media",
        "capabilities": ["diagnostic_presence_only"],
        "risk": "medium",
    },
}


DISPLAY_NAME_ALIASES = {
    "microsoft paint": "paint",
    "microsoft edge": "msedge",
    "google chrome": "chrome",
    "mozilla firefox": "firefox",
    "brave browser": "brave",
    "adobe photoshop": "photoshop",
    "microsoft word": "winword",
    "microsoft excel": "excel",
    "microsoft powerpoint": "powerpnt",
    "microsoft outlook": "outlook",
    "visual studio code": "code",
    "vlc media player": "vlc",
    "obs studio": "obs",
}


def _classify(executable: str) -> tuple[str, dict | None]:
    display = str(executable).strip().casefold()
    stem = Path(display).name
    if stem.endswith(".exe"):
        stem = stem[:-4]
    stem = DISPLAY_NAME_ALIASES.get(display, DISPLAY_NAME_ALIASES.get(stem, stem))
    for tool_id, spec in KNOWN_TOOLS.items():
        if stem in spec["names"]:
            return tool_id, spec
    return "unknown", None


def _candidate_paths() -> dict[str, str]:
    found: dict[str, str] = {}
    # PATH discovery is bounded to executable names we know how to classify.
    names = sorted({name for spec in KNOWN_TOOLS.values() for name in spec["names"]})
    suffixes = [".exe", ".cmd", ".bat"] if os.name == "nt" else ["", ".app"]
    for name in names:
        for suffix in suffixes:
            candidate = shutil.which(name + suffix)
            if candidate and Path(candidate).is_file():
                found.setdefault(name, str(Path(candidate).resolve()))
                break

    if sys.platform == "darwin":
        for root in (Path("/Applications"), Path.home() / "Applications"):
            if root.is_dir():
                for app in sorted(root.glob("*.app"))[:100]:
                    found.setdefault(app.stem.casefold(), str(app.resolve()))
    elif os.name != "nt":
        for root in (Path("/usr/share/applications"), Path.home() / ".local/share/applications"):
            if root.is_dir():
                for desktop in sorted(root.glob("*.desktop"))[:100]:
                    found.setdefault(desktop.stem.casefold(), str(desktop.resolve()))
    else:
        try:
            import winreg
            registry_roots = (
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            )
            for hive, key_path in registry_roots:
                try:
                    with winreg.OpenKey(hive, key_path) as root:
                        count = min(winreg.QueryInfoKey(root)[0], 500)
                        for index in range(count):
                            try:
                                subkey = winreg.EnumKey(root, index)
                                with winreg.OpenKey(root, subkey) as item:
                                    name = winreg.QueryValueEx(item, "DisplayName")[0]
                                    location = ""
                                    for value_name in ("DisplayIcon", "InstallLocation"):
                                        try:
                                            location = str(winreg.QueryValueEx(item, value_name)[0]).strip('"')
                                            if location:
                                                break
                                        except OSError:
                                            pass
                                    if name and location:
                                        found.setdefault(str(name).casefold(), location)
                            except OSError:
                                continue
                except OSError:
                    continue
        except ImportError:
            pass
    return found


def discover_local_tools() -> dict:
    """Return a bounded, deterministic inventory without performing integrations."""
    entries = []
    seen = set()
    for display_name, path in sorted(_candidate_paths().items(), key=lambda item: item[0]):
        tool_id, spec = _classify(display_name)
        canonical = os.path.normcase(os.path.abspath(path))
        identity = (tool_id, canonical)
        if identity in seen:
            continue
        seen.add(identity)
        known = spec is not None
        entries.append({
            "id": f"local.{tool_id}.{len(entries) + 1}",
            "name": display_name,
            "path": path,
            "category": spec["category"] if known else "unclassified",
            "capabilities": list(spec["capabilities"]) if known else [],
            "risk_level": spec["risk"] if known else "unknown",
            "trust_state": "detected_unverified" if known else "unknown_unverified",
            "integration_state": "not_connected",
            "requires_review": True,
            "executable": Path(path).is_file() if not path.lower().endswith(".app") else Path(path).is_dir(),
        })
        if len(entries) >= MAX_RESULTS:
            break
    return {
        "status": "inventory_only",
        "platform": sys.platform,
        "count": len(entries),
        "tools": entries,
        "policy": {
            "launched_anything": False,
            "granted_permissions": False,
            "loaded_plugin_code": False,
            "unknown_tools_enabled": False,
        },
    }
