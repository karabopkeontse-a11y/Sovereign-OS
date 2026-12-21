"""Approval-gated, workspace-isolated dependency environments for tool extensions.

This installs hash-pinned binary wheels into a private virtual environment. It does
not import or execute extension code, register adapters, or grant capabilities.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import venv
from pathlib import Path

from .agent_tools import workspace_root

_PLUGIN = re.compile(r"[a-z][a-z0-9_.-]{1,79}\Z")
_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,63}\Z")
_REQUIREMENT = re.compile(
    r"([A-Za-z0-9][A-Za-z0-9_.-]{0,80})==([A-Za-z0-9][A-Za-z0-9_.+-]{0,63})"
    r"(?:\s+--hash=sha256:[a-fA-F0-9]{64}){1,8}\Z"
)
_MAX_REQUIREMENTS = 12
_MAX_LOCK_BYTES = 8_000
_MAX_INSTALL_SECONDS = 360


class ExtensionEnvironmentError(RuntimeError):
    """A safe failure while preparing an extension's private dependencies."""


def _extension_root(workspace_path: Path, plugin_id: str) -> Path:
    if not isinstance(plugin_id, str) or not _PLUGIN.fullmatch(plugin_id):
        raise ValueError("Extension ID must be a stable lowercase plugin identifier.")
    base = (Path(workspace_path).resolve() / ".sovereign" / "extensions")
    current = Path(workspace_path).resolve()
    for part in (".sovereign", "extensions", plugin_id):
        current = current / part
        if current.is_symlink():
            raise ValueError("Extension environments cannot cross symbolic links.")
    base.mkdir(parents=True, exist_ok=True)
    resolved = base.resolve()
    if resolved != Path(workspace_path).resolve() / ".sovereign" / "extensions":
        raise ValueError("Extension environment root is not a trusted workspace folder.")
    return resolved / plugin_id


def validate_requirements_lock(lock_text: str) -> list[str]:
    if not isinstance(lock_text, str) or not lock_text.strip():
        raise ValueError("Provide a hash-pinned dependency lock file.")
    if len(lock_text.encode("utf-8")) > _MAX_LOCK_BYTES:
        raise ValueError("Dependency lock file exceeds 8 KB.")
    lines = [line.strip() for line in lock_text.splitlines()
             if line.strip() and not line.lstrip().startswith("#")]
    if not 1 <= len(lines) <= _MAX_REQUIREMENTS:
        raise ValueError("A tool extension may declare between 1 and 12 pinned dependencies.")
    normalized = []
    seen = set()
    for line in lines:
        match = _REQUIREMENT.fullmatch(line)
        if not match:
            raise ValueError(
                "Every dependency must be exactly pinned and include a SHA-256 wheel hash; "
                "URLs, editable installs, extras and unpinned packages are not accepted."
            )
        name = re.sub(r"[-_.]+", "-", match.group(1)).casefold()
        if name in seen:
            raise ValueError("Dependency names must be unique in the lock file.")
        seen.add(name)
        normalized.append(line)
    return normalized


class WorkspaceNodeExtensionManager:
    """Install lockfile-verified npm dependencies without lifecycle scripts."""

    def __init__(self, db_path: str | Path, *, npm_executable: str | None = None,
                 runner=None, disk_usage=None):
        self.db_path = Path(db_path)
        self.npm_executable = npm_executable or shutil.which("npm")
        self.runner = runner or subprocess.run
        self.disk_usage = disk_usage or shutil.disk_usage

    def _root(self, workspace_id: str, plugin_id: str, version: str):
        if not isinstance(version, str) or not _VERSION.fullmatch(version) or version in {".", ".."}:
            raise ValueError("Provide a valid extension version.")
        workspace = workspace_root(self.db_path, workspace_id)
        root = workspace / ".sovereign" / "node-extensions"
        current = workspace
        for part in (".sovereign", "node-extensions", plugin_id):
            if not isinstance(plugin_id, str) or not _PLUGIN.fullmatch(plugin_id):
                raise ValueError("Extension ID must be a stable lowercase plugin identifier.")
            current = current / part
            if current.is_symlink():
                raise ValueError("Node extension environments cannot cross symbolic links.")
        root.mkdir(parents=True, exist_ok=True)
        if root.resolve() != (workspace / ".sovereign" / "node-extensions").resolve():
            raise ValueError("Node extension root is not a trusted workspace folder.")
        return workspace, root / plugin_id / version

    @staticmethod
    def validate_package_lock(package_json_text: str, package_lock_text: str) -> tuple[dict, dict]:
        if not isinstance(package_json_text, str) or len(package_json_text.encode("utf-8")) > 24_000:
            raise ValueError("Node package.json must be no larger than 24 KB.")
        if not isinstance(package_lock_text, str) or len(package_lock_text.encode("utf-8")) > 2_000_000:
            raise ValueError("Node package-lock.json must be no larger than 2 MB.")
        try:
            manifest = json.loads(package_json_text)
            lock = json.loads(package_lock_text)
        except (TypeError, ValueError) as exc:
            raise ValueError("Node package manifest or lock file is invalid JSON.") from exc
        if not isinstance(manifest, dict) or not isinstance(lock, dict):
            raise ValueError("Node package manifest and lock file must be JSON objects.")
        if set(manifest) - {"name", "version", "description", "dependencies"}:
            raise ValueError("Node package manifest contains scripts or unsupported fields.")
        if not isinstance(manifest.get("name"), str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,80}", manifest["name"]):
            raise ValueError("Node extension package name is invalid.")
        if not isinstance(manifest.get("version"), str) or not _VERSION.fullmatch(manifest["version"]):
            raise ValueError("Node extension package version is invalid.")
        dependencies = manifest.get("dependencies", {})
        if not isinstance(dependencies, dict) or len(dependencies) > 30:
            raise ValueError("Node extensions may declare at most 30 direct dependencies.")
        if any(not isinstance(name, str) or not re.fullmatch(r"(@[a-z0-9_.-]+/)?[a-z0-9_.-]+", name)
               or not isinstance(version, str) or not re.fullmatch(r"[0-9][A-Za-z0-9.*+_-]*", version.lstrip("^~"))
               for name, version in dependencies.items()):
            raise ValueError("Node dependencies must use registry package names and explicit semver versions.")
        if lock.get("lockfileVersion") not in {2, 3} or not isinstance(lock.get("packages"), dict):
            raise ValueError("Node extensions require npm lockfile version 2 or 3.")
        locked_root = lock["packages"].get("")
        if (not isinstance(locked_root, dict)
                or locked_root.get("dependencies", {}) != dependencies
                or locked_root.get("name") != manifest["name"]
                or locked_root.get("version") != manifest["version"]):
            raise ValueError("package.json name, version and dependencies do not match the root package-lock entry.")
        packages = lock["packages"]
        if len(packages) > 151:
            raise ValueError("Node extension lock file exceeds 150 resolved packages.")
        for package_path, item in packages.items():
            if package_path == "":
                continue
            if not isinstance(package_path, str) or not package_path.startswith("node_modules/") or not isinstance(item, dict):
                raise ValueError("Node lock file contains an unsupported package location.")
            if item.get("link") is True or item.get("hasInstallScript") is True:
                raise ValueError("Node extension lock file contains a link or package install script.")
            resolved = item.get("resolved")
            integrity = item.get("integrity")
            if (not isinstance(resolved, str) or not resolved.startswith("https://registry.npmjs.org/")
                    or not isinstance(integrity, str) or not re.fullmatch(r"sha(?:512|1)-[A-Za-z0-9+/=]+", integrity)):
                raise ValueError("Every Node dependency must use the official npm registry and an integrity hash.")
        return manifest, lock

    def install(self, workspace_id: str, plugin_id: str, version: str,
                package_json_text: str, package_lock_text: str, *,
                approved: bool = False, check_cancelled=None) -> dict:
        if approved is not True:
            raise PermissionError("A persisted human approval is required before installing Node extension dependencies.")
        if not self.npm_executable:
            raise FileNotFoundError("Node.js npm is not installed or is not available on PATH.")
        manifest, lock = self.validate_package_lock(package_json_text, package_lock_text)
        check_cancelled = check_cancelled or (lambda: None)
        workspace, target = self._root(workspace_id, plugin_id, version)
        if target.exists() or target.is_symlink():
            raise ValueError("This Node extension environment already exists; remove it before replacing it.")
        if self.disk_usage(workspace).free < 512 * 1024 * 1024:
            raise ExtensionEnvironmentError("At least 512 MB of free disk space is required for a safe Node extension install.")
        target.mkdir(parents=True, exist_ok=False)
        ready_marker = target / "sovereign-node-extension.json"
        try:
            (target / "package.json").write_text(
                json.dumps(manifest, sort_keys=True, indent=2), encoding="utf-8"
            )
            (target / "package-lock.json").write_text(
                json.dumps(lock, sort_keys=True), encoding="utf-8"
            )
            check_cancelled()
            env = {
                key: value for key, value in os.environ.items()
                if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP",
                                    "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"}
            }
            env.update({
                "npm_config_ignore_scripts": "true",
                "npm_config_audit": "false",
                "npm_config_fund": "false",
                "npm_config_update_notifier": "false",
                "npm_config_cache": str(target / ".npm-cache"),
            })
            result = self.runner(
                [self.npm_executable, "ci", "--ignore-scripts", "--no-audit",
                 "--no-fund", "--no-progress", "--no-update-notifier"],
                cwd=str(target), stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=_MAX_INSTALL_SECONDS, check=False, shell=False, env=env,
            )
            check_cancelled()
            output = (result.stdout or b"").decode("utf-8", errors="replace")[-12_000:]
            if result.returncode != 0:
                raise ExtensionEnvironmentError(
                    "npm ci failed; the staging environment was discarded. " + output[-1200:]
                )
            verify = self.runner(
                [self.npm_executable, "ls", "--depth=0", "--json"],
                cwd=str(target), stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=30, check=False, shell=False, env=env,
            )
            if verify.returncode != 0:
                raise ExtensionEnvironmentError("Installed Node dependencies failed npm ls verification.")
            from datetime import datetime, timezone
            ready_marker.write_text(json.dumps({
                "schema_version": 1, "plugin_id": plugin_id, "version": version,
                "package_count": len(lock["packages"]) - 1,
                "installed_at": datetime.now(timezone.utc).isoformat(),
                "activation": "not_loaded", "lifecycle_scripts": "disabled",
            }, sort_keys=True, indent=2), encoding="utf-8")
            return {
                "ready": True, "installed": True, "activated": False,
                "package_count": len(lock["packages"]) - 1,
                "lifecycle_scripts": "disabled",
                "workspace_relative_path": target.relative_to(workspace).as_posix(),
                "note": "npm ci and npm ls passed; lifecycle scripts were disabled and extension code was not loaded.",
            }
        except subprocess.TimeoutExpired as exc:
            raise ExtensionEnvironmentError("Node dependency installation exceeded its 6-minute time limit.") from exc
        finally:
            if target.exists() and not ready_marker.is_file():
                shutil.rmtree(target, ignore_errors=True)

    def inspect(self, workspace_id: str, plugin_id: str, version: str) -> dict:
        workspace, target = self._root(workspace_id, plugin_id, version)
        marker = target / "sovereign-node-extension.json"
        if target.is_symlink():
            raise ValueError("Node extension environment cannot be a symbolic link.")
        if not marker.is_file():
            return {"ready": False, "installed": False, "activated": False}
        data = json.loads(marker.read_text(encoding="utf-8"))
        if data.get("plugin_id") != plugin_id or data.get("version") != version:
            raise ExtensionEnvironmentError("Node extension environment identity does not match its folder.")
        if not (target / "node_modules").is_dir() or not (target / "package-lock.json").is_file():
            raise ExtensionEnvironmentError("The installed Node extension environment is incomplete.")
        if not self.npm_executable:
            raise FileNotFoundError("npm is not available to verify this Node extension environment.")
        env = {"npm_config_ignore_scripts": "true", "npm_config_audit": "false",
               "npm_config_fund": "false", "npm_config_update_notifier": "false"}
        check = self.runner(
            [self.npm_executable, "ls", "--depth=0", "--json"],
            cwd=str(target), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, timeout=20, check=False, shell=False, env=env,
        )
        if check.returncode != 0:
            raise ExtensionEnvironmentError("The installed Node extension environment no longer passes npm ls.")
        return {"ready": True, "installed": True, "activated": False,
                "package_count": data.get("package_count", 0),
                "workspace_relative_path": target.relative_to(workspace).as_posix()}

    def remove(self, workspace_id: str, plugin_id: str, version: str,
               *, approved: bool = False) -> dict:
        if approved is not True:
            raise PermissionError("A persisted human approval is required before removing Node dependencies.")
        workspace, target = self._root(workspace_id, plugin_id, version)
        if target.is_symlink():
            raise ValueError("Node extension environment cannot be a symbolic link.")
        marker = target / "sovereign-node-extension.json"
        if not marker.is_file():
            return {"removed": False}
        data = json.loads(marker.read_text(encoding="utf-8"))
        if data.get("plugin_id") != plugin_id or data.get("version") != version:
            raise ExtensionEnvironmentError("Refusing to remove a Node environment with a mismatched identity.")
        shutil.rmtree(target)
        return {"removed": True, "workspace_relative_path": target.relative_to(workspace).as_posix()}


class WorkspaceExtensionEnvironmentManager:
    def __init__(self, db_path: str | Path, *, python_executable: str | None = None,
                 runner=None, disk_usage=None):
        self.db_path = Path(db_path)
        self.python_executable = str(python_executable or sys.executable)
        self.runner = runner or subprocess.run
        self.disk_usage = disk_usage or shutil.disk_usage

    def _root(self, workspace_id: str, plugin_id: str) -> tuple[Path, Path]:
        workspace = workspace_root(self.db_path, workspace_id)
        plugin_root = _extension_root(workspace, plugin_id)
        return workspace, plugin_root

    def inspect(self, workspace_id: str, plugin_id: str, version: str) -> dict:
        if not isinstance(version, str) or not _VERSION.fullmatch(version) or version in {'.', '..'}:
            raise ValueError("Provide a valid extension version.")
        workspace, plugin_root = self._root(workspace_id, plugin_id)
        target = plugin_root / version
        if target.is_symlink():
            raise ValueError("Extension environment cannot be a symbolic link.")
        metadata = target / "sovereign-extension.json"
        if not target.is_dir() or not metadata.is_file():
            return {"ready": False, "installed": False, "activated": False,
                    "note": "No dependency environment is installed for this workspace and version."}
        try:
            data = json.loads(metadata.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ExtensionEnvironmentError("Extension environment metadata is damaged.") from exc
        if data.get("plugin_id") != plugin_id or data.get("version") != version:
            raise ExtensionEnvironmentError("Extension environment identity does not match its folder.")
        python = target / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if not python.is_file():
            raise ExtensionEnvironmentError("The installed Python extension environment is incomplete.")
        check = self.runner(
            [str(python), "-m", "pip", "check"], cwd=str(workspace),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, timeout=20, check=False, shell=False,
            env={"PYTHONNOUSERSITE": "1", "PIP_CONFIG_FILE": os.devnull},
        )
        if check.returncode != 0:
            raise ExtensionEnvironmentError("The installed Python extension environment no longer passes pip check.")
        return {
            "ready": True, "installed": True, "activated": False,
            "workspace_relative_path": target.relative_to(workspace).as_posix(),
            "package_count": len(data.get("requirements", [])),
            "installed_at": data.get("installed_at"),
            "note": "Dependencies are installed in isolation. Extension code is not loaded or activated.",
        }

    def install(self, workspace_id: str, plugin_id: str, version: str,
                lock_text: str, *, approved: bool = False,
                check_cancelled=None) -> dict:
        if approved is not True:
            raise PermissionError("A persisted human approval is required before installing extension dependencies.")
        if not isinstance(version, str) or not _VERSION.fullmatch(version):
            raise ValueError("Provide a valid extension version.")
        requirements = validate_requirements_lock(lock_text)
        check_cancelled = check_cancelled or (lambda: None)
        workspace, plugin_root = self._root(workspace_id, plugin_id)
        target = plugin_root / version
        if target.exists() or target.is_symlink():
            raise ValueError("This extension dependency environment already exists; remove it before replacing it.")
        usage = self.disk_usage(workspace)
        if usage.free < 512 * 1024 * 1024:
            raise ExtensionEnvironmentError("At least 512 MB of free disk space is required for a safe extension install.")
        plugin_root.mkdir(parents=True, exist_ok=True)
        staging = target
        staging.mkdir(parents=True, exist_ok=False)
        lock_path = staging / "requirements.lock"
        env_path = staging / "venv"
        try:
            lock_path.write_text("\n".join(requirements) + "\n", encoding="utf-8")
            check_cancelled()
            builder = venv.EnvBuilder(with_pip=True, clear=True, symlinks=(os.name != "nt"))
            builder.create(env_path)
            check_cancelled()
            python = env_path / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            if not python.is_file():
                raise ExtensionEnvironmentError("The isolated Python environment could not be created.")
            command = [
                str(python), "-m", "pip", "install",
                "--disable-pip-version-check", "--no-input", "--no-cache-dir",
                "--only-binary=:all:", "--require-hashes",
                "--retries", "1", "--timeout", "15", "-r", str(lock_path),
            ]
            result = self.runner(
                command, cwd=str(workspace), stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=_MAX_INSTALL_SECONDS, check=False, shell=False,
                env={
                    key: value for key, value in os.environ.items()
                    if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP",
                                        "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"}
                } | {"PYTHONNOUSERSITE": "1", "PIP_CONFIG_FILE": os.devnull},
            )
            check_cancelled()
            output = (result.stdout or b"").decode("utf-8", errors="replace")[-12_000:]
            if result.returncode != 0:
                raise ExtensionEnvironmentError(
                    "Dependency installation failed; the staging environment was discarded. "
                    + output[-1200:]
                )
            verify = self.runner(
                [str(python), "-m", "pip", "check"], cwd=str(workspace),
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, timeout=30, check=False,
                shell=False, env={
                    key: value for key, value in os.environ.items()
                    if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP",
                                        "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"}
                } | {"PYTHONNOUSERSITE": "1", "PIP_CONFIG_FILE": os.devnull},
            )
            if verify.returncode != 0:
                raise ExtensionEnvironmentError("Installed dependencies failed pip check; staging was discarded.")
            from datetime import datetime, timezone
            metadata = {
                "schema_version": 1, "plugin_id": plugin_id, "version": version,
                "requirements": requirements,
                "installed_at": datetime.now(timezone.utc).isoformat(),
                "activation": "not_loaded",
            }
            metadata_temp = staging / ".sovereign-extension.json.tmp"
            metadata_temp.write_text(
                json.dumps(metadata, sort_keys=True, indent=2), encoding="utf-8"
            )
            lock_path.unlink(missing_ok=True)
            check_cancelled()
            # The final marker appears atomically only after pip check succeeds.
            os.replace(metadata_temp, staging / "sovereign-extension.json")
            return {
                "ready": True, "installed": True, "activated": False,
                "workspace_relative_path": target.relative_to(workspace).as_posix(),
                "package_count": len(requirements),
                "note": "Hash-verified binary dependencies installed and pip check passed. "
                        "The extension is not loaded, trusted or enabled by this operation.",
            }
        except subprocess.TimeoutExpired as exc:
            raise ExtensionEnvironmentError("Dependency installation exceeded its 6-minute time limit; staging was discarded.") from exc
        finally:
            # Virtual environments are not relocatable: create at final path.
            # Without the final metadata marker, inspect() reports not ready.
            if staging.exists() and not (staging / "sovereign-extension.json").is_file():
                shutil.rmtree(staging, ignore_errors=True)

    def remove(self, workspace_id: str, plugin_id: str, version: str,
               *, approved: bool = False) -> dict:
        if approved is not True:
            raise PermissionError("A persisted human approval is required before removing an extension environment.")
        if not isinstance(version, str) or not _VERSION.fullmatch(version) or version in {".", ".."}:
            raise ValueError("Provide a valid extension version.")
        workspace, plugin_root = self._root(workspace_id, plugin_id)
        target = plugin_root / version
        if target.is_symlink():
            raise ValueError("Extension environment cannot be a symbolic link.")
        if not target.is_dir():
            return {"removed": False, "note": "No extension environment exists."}
        metadata = target / "sovereign-extension.json"
        if not metadata.is_file():
            raise ExtensionEnvironmentError("Refusing to remove an environment without SovereignOS ownership metadata.")
        data = json.loads(metadata.read_text(encoding="utf-8"))
        if data.get("plugin_id") != plugin_id or data.get("version") != version:
            raise ExtensionEnvironmentError("Refusing to remove an environment with a mismatched identity.")
        shutil.rmtree(target)
        return {"removed": True, "workspace_relative_path": target.relative_to(workspace).as_posix()}


def validate_extension_manifest(manifest: object) -> dict:
    """Validate declarative metadata; manifests never select executable Python imports."""
    if not isinstance(manifest, dict) or set(manifest) - {
        "schema_version", "plugin_id", "name", "version", "description",
        "capabilities", "dependencies",
    }:
        raise ValueError("Extension manifest contains unsupported fields.")
    if manifest.get("schema_version") != 1:
        raise ValueError("Only extension manifest schema version 1 is supported.")
    plugin_id, name, version = manifest.get("plugin_id"), manifest.get("name"), manifest.get("version")
    if not isinstance(plugin_id, str) or not _PLUGIN.fullmatch(plugin_id):
        raise ValueError("Extension manifest plugin_id is invalid.")
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        raise ValueError("Extension manifest name must contain 1 to 120 characters.")
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise ValueError("Extension manifest version is invalid.")
    description = manifest.get("description", "")
    if not isinstance(description, str) or len(description) > 1000:
        raise ValueError("Extension description exceeds 1000 characters.")
    capabilities = manifest.get("capabilities", [])
    if not isinstance(capabilities, list) or len(capabilities) > 20:
        raise ValueError("Extension manifest may declare at most 20 capabilities.")
    normalized = []
    seen = set()
    for item in capabilities:
        if not isinstance(item, dict) or set(item) - {"id", "description", "risk_level", "execution_target"}:
            raise ValueError("Extension capability metadata contains unsupported fields.")
        capability_id = item.get("id")
        if not isinstance(capability_id, str) or not re.fullmatch(r"[a-z][a-z0-9_.-]{1,119}", capability_id) or capability_id in seen:
            raise ValueError("Extension capability identifiers must be unique and stable.")
        if item.get("risk_level", "low") not in {"low", "medium", "high", "critical"}:
            raise ValueError("Extension capability risk level is invalid.")
        if item.get("execution_target", "local") not in {"local", "cloud", "either"}:
            raise ValueError("Extension capability execution target is invalid.")
        description = item.get("description", "")
        if not isinstance(description, str) or len(description) > 500:
            raise ValueError("Extension capability description exceeds 500 characters.")
        seen.add(capability_id)
        normalized.append(dict(item))
    dependencies = manifest.get("dependencies", [])
    if not isinstance(dependencies, list) or len(dependencies) > _MAX_REQUIREMENTS or any(not isinstance(item, str) for item in dependencies):
        raise ValueError("Extension manifest dependencies must be a list of at most 12 locked requirement lines.")
    if dependencies:
        validate_requirements_lock("\\n".join(dependencies))
    if version in {".", ".."}:
        raise ValueError("Extension manifest version is invalid.")
    return {**manifest, "capabilities": normalized, "dependencies": dependencies}


from .plugin_lifecycle import PluginLifecycleStore
from .plugin_runtime import PluginAdapter, PluginExecutionContext, PluginRuntime

EXTENSION_PLUGIN_ID = "sovereign.extensions.manager"
EXTENSION_PLUGIN_NAME = "Sovereign Extension Manager"
EXTENSION_PLUGIN_VERSION = "1.0.0"
_EXTENSION_CAPABILITIES = [
    {"capability_id": "extensions.environment.inspect", "version": "1",
     "execution_target": "local", "risk_level": "low",
     "contract": {"input": "object", "required": ["plugin_id", "version"],
                  "description": "Inspect the isolated dependency environment for a workspace extension."}},
    {"capability_id": "extensions.dependencies.install", "version": "1",
     "execution_target": "local", "risk_level": "high",
     "contract": {"input": "object", "required": ["plugin_id", "version", "requirements_lock"],
                  "human_approval_required": True,
                  "description": "Install hash-pinned binary wheel dependencies into a private workspace virtual environment."}},
    {"capability_id": "extensions.environment.remove", "version": "1",
     "execution_target": "local", "risk_level": "high",
     "contract": {"input": "object", "required": ["plugin_id", "version"],
                  "human_approval_required": True,
                  "description": "Remove one SovereignOS-owned workspace extension dependency environment."}},
    {"capability_id": "extensions.node.environment.inspect", "version": "1",
     "execution_target": "local", "risk_level": "low",
     "contract": {"input": "object", "required": ["plugin_id", "version"],
                  "description": "Inspect an isolated npm dependency environment for this workspace extension."}},
    {"capability_id": "extensions.node.dependencies.install", "version": "1",
     "execution_target": "local", "risk_level": "high",
     "contract": {"input": "object", "required": ["plugin_id", "version", "package_json", "package_lock"],
                  "human_approval_required": True,
                  "description": "Install integrity-pinned npm dependencies with lifecycle scripts disabled."}},
    {"capability_id": "extensions.node.environment.remove", "version": "1",
     "execution_target": "local", "risk_level": "high",
     "contract": {"input": "object", "required": ["plugin_id", "version"],
                  "description": "Remove one SovereignOS-owned workspace npm dependency environment."}},
]


class ExtensionManagerAdapter(PluginAdapter):
    execution_targets = frozenset({"local"})

    def __init__(self, db_path: str | Path):
        self.manager = WorkspaceExtensionEnvironmentManager(db_path)
        self.node_manager = WorkspaceNodeExtensionManager(db_path)

    @staticmethod
    def _payload(payload: dict, *, fields: set[str] | None = None) -> dict:
        allowed = fields or {"plugin_id", "version"}
        if not isinstance(payload, dict) or set(payload) != allowed:
            raise ValueError("Extension operation payload contains missing or unsupported fields.")
        return payload

    def execute(self, context: PluginExecutionContext, payload):
        context.check_cancelled()
        capability = context.capability_id
        if capability == "extensions.environment.inspect":
            data = self._payload(dict(payload))
            return self.manager.inspect(context.workspace_id, data["plugin_id"], data["version"])
        if capability == "extensions.dependencies.install":
            data = self._payload(dict(payload), fields={"plugin_id", "version", "requirements_lock"})
            return self.manager.install(
                context.workspace_id, data["plugin_id"], data["version"],
                data["requirements_lock"], approved=True,
                check_cancelled=context.check_cancelled,
            )
        if capability == "extensions.environment.remove":
            data = self._payload(dict(payload))
            return self.manager.remove(
                context.workspace_id, data["plugin_id"], data["version"], approved=True
            )
        if capability == "extensions.node.environment.inspect":
            data = self._payload(dict(payload))
            return self.node_manager.inspect(context.workspace_id, data["plugin_id"], data["version"])
        if capability == "extensions.node.dependencies.install":
            data = self._payload(dict(payload), fields={"plugin_id", "version", "package_json", "package_lock"})
            return self.node_manager.install(
                context.workspace_id, data["plugin_id"], data["version"],
                data["package_json"], data["package_lock"], approved=True,
                check_cancelled=context.check_cancelled,
            )
        if capability == "extensions.node.environment.remove":
            data = self._payload(dict(payload))
            return self.node_manager.remove(
                context.workspace_id, data["plugin_id"], data["version"], approved=True
            )
        raise ValueError("Unsupported extension manager capability.")


def register_builtin_extension_manager_plugin(
    lifecycle: PluginLifecycleStore, runtime: PluginRuntime, db_path: str | Path,
) -> bool:
    existing = lifecycle.get_registry_plugin(EXTENSION_PLUGIN_ID)
    if existing is None:
        existing = lifecycle.register(
            plugin_id=EXTENSION_PLUGIN_ID, name=EXTENSION_PLUGIN_NAME,
            version=EXTENSION_PLUGIN_VERSION, source_type="builtin",
            capabilities=_EXTENSION_CAPABILITIES,
            manifest={"publisher": "SovereignOS", "trust": "first_party",
                      "dependency_policy": "hash_pinned_binary_wheels_only",
                      "activation": "separate_trusted_adapter_review"},
        )
    expected = {item["capability_id"]: item for item in _EXTENSION_CAPABILITIES}
    actual = {item["capability_id"]: item for item in existing.get("capabilities", [])}
    if (existing.get("source_type") != "builtin"
            or existing.get("version") != EXTENSION_PLUGIN_VERSION
            or set(actual) != set(expected)
            or any(actual[key].get("version") != expected[key]["version"]
                   or actual[key].get("risk_level") != expected[key]["risk_level"]
                   or actual[key].get("execution_target") != "local"
                   for key in expected)):
        raise ExtensionEnvironmentError(
            "Extension manager metadata does not match its trusted adapter contract."
        )
    adapter = ExtensionManagerAdapter(db_path)
    for capability_id in expected:
        runtime.register_builtin(EXTENSION_PLUGIN_ID, capability_id, adapter)
    return True
