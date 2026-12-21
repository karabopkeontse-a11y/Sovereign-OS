"""Workspace-scoped plugin installation and permission lifecycle.

This module manages registry metadata and grants only. It deliberately does not
execute plugin code; runtime adapters must enforce the same grants before dispatch.
"""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


_PLUGIN_ID = re.compile(r"[a-z0-9][a-z0-9._-]{1,79}\Z")
_CAPABILITY_ID = re.compile(r"[a-z0-9][a-z0-9._:-]{1,99}\Z")
_SOURCE_TYPES = {"builtin", "local", "git", "cloud", "external"}
_TARGETS = {"local", "cloud", "either"}
_RISKS = {"low", "medium", "high", "critical"}
_SECRET_KEYS = {"secret", "token", "password", "api_key", "apikey", "access_key", "private_key"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _reject_secret_fields(value, path="config"):
    if isinstance(value, dict):
        for key, child in value.items():
            normalized = str(key).casefold().replace("-", "_")
            if normalized in _SECRET_KEYS or any(part in normalized for part in ("password", "secret", "token", "api_key", "apikey", "private_key", "access_key")):
                raise ValueError(f"{path} must store secret references outside plugin metadata.")
            _reject_secret_fields(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _reject_secret_fields(child, f"{path}[{index}]")


class PluginLifecycleStore:
    """SQLite-backed registry and workspace-local installation lifecycle."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.db_path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def _initialize(self):
        with self._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS plugin_audit_events (
                    event_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    plugin_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_plugin_audit_scope
                    ON plugin_audit_events(workspace_id, plugin_id, created_at);
                CREATE TABLE IF NOT EXISTS plugin_permission_events (
                    event_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    plugin_id TEXT NOT NULL,
                    capability_id TEXT NOT NULL,
                    granted INTEGER NOT NULL CHECK(granted IN (0,1)),
                    actor TEXT NOT NULL,
                    note TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_plugin_permission_scope
                    ON plugin_permission_events(workspace_id, plugin_id, created_at);
            """)
            # TaskStore creates the default workspaces after its first registry
            # migration. Backfill metadata idempotently so those workspaces can
            # install plugins without rewriting existing metadata.
            existing = db.execute(
                """SELECT w.id, w.name FROM workspaces w
                   LEFT JOIN workspace_metadata m ON m.workspace_id=w.id
                   WHERE m.workspace_id IS NULL"""
            ).fetchall()
            stamp = _now()
            for workspace_id, name in existing:
                if name in ("General", "SovereignOS"):
                    kind = "core"
                elif name in ("Nikolai Creative Studio", "Yard Truths"):
                    kind = "placeholder"
                else:
                    kind = "legacy"
                db.execute(
                    """INSERT OR IGNORE INTO workspace_metadata
                       (workspace_id,kind,status,created_at,updated_at)
                       VALUES (?,?,'active',?,?)""",
                    (workspace_id, kind, stamp, stamp),
                )

    def _audit(self, db, workspace_id, plugin_id, event_type, actor, details):
        db.execute(
            "INSERT INTO plugin_audit_events VALUES (?, ?, ?, ?, ?, ?, ?)",
            (str(uuid4()), workspace_id, plugin_id, event_type, actor,
             json.dumps(details, sort_keys=True), _now()),
        )

    def register(self, *, plugin_id: str, name: str, version: str,
                 source_type: str, capabilities: list[dict],
                 source_uri: str | None = None, manifest: dict | None = None) -> dict:
        plugin_id = (plugin_id or "").strip()
        name = (name or "").strip()
        version = (version or "").strip()
        if not _PLUGIN_ID.fullmatch(plugin_id):
            raise ValueError("plugin_id must be a lowercase stable identifier.")
        if not name or len(name) > 120 or not version or len(version) > 64:
            raise ValueError("Plugin name and version are required and must be within limits.")
        if source_type not in _SOURCE_TYPES:
            raise ValueError("Unsupported plugin source type.")
        if source_uri is not None and (len(source_uri) > 2048 or "\n" in source_uri or "\r" in source_uri):
            raise ValueError("Invalid plugin source URI.")
        if not isinstance(capabilities, list) or len(capabilities) > 32:
            raise ValueError("A plugin may declare at most 32 capabilities.")
        normalized = []
        seen = set()
        for item in capabilities:
            if not isinstance(item, dict):
                raise ValueError("Each capability must be an object.")
            capability_id = str(item.get("capability_id", "")).strip()
            if not _CAPABILITY_ID.fullmatch(capability_id) or capability_id in seen:
                raise ValueError("Capability identifiers must be unique stable identifiers.")
            seen.add(capability_id)
            target = item.get("execution_target", "either")
            risk = item.get("risk_level", "low")
            contract = item.get("contract", {})
            if target not in _TARGETS or risk not in _RISKS or not isinstance(contract, dict):
                raise ValueError("Capability target, risk or contract is invalid.")
            _reject_secret_fields(contract, f"capabilities.{capability_id}.contract")
            normalized.append({
                "capability_id": capability_id,
                "version": str(item.get("version", "1"))[:32],
                "contract": contract,
                "execution_target": target,
                "risk_level": risk,
            })
        if manifest is not None and not isinstance(manifest, dict):
            raise ValueError("Manifest metadata must be an object.")
        manifest_data = dict(manifest or {})
        _reject_secret_fields(manifest_data, "manifest")
        manifest_data.update({"plugin_id": plugin_id, "name": name, "version": version})
        stamp = _now()
        with self._db() as db:
            if db.execute("SELECT 1 FROM plugins WHERE plugin_id=?", (plugin_id,)).fetchone():
                raise ValueError("Plugin is already registered; use a versioned update workflow.")
            db.execute(
                """INSERT INTO plugins
                   (plugin_id,name,version,manifest_json,source_type,source_uri,
                    install_path,manifest_hash,signature,status,created_at,updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, NULL, 'registered', ?, ?)""",
                (plugin_id, name, version, json.dumps(manifest_data, sort_keys=True),
                 source_type, source_uri, stamp, stamp),
            )
            for cap in normalized:
                db.execute(
                    """INSERT INTO plugin_capabilities
                       (plugin_id,capability_id,version,contract_json,execution_target,
                        risk_level,enabled,created_at,updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)""",
                    (plugin_id, cap["capability_id"], cap["version"],
                     json.dumps(cap["contract"], sort_keys=True), cap["execution_target"],
                     cap["risk_level"], stamp, stamp),
                )
        return self.get_registry_plugin(plugin_id)

    def upgrade_builtin_additive(
        self, plugin_id: str, expected_version: str, new_version: str,
        capabilities: list[dict], *, actor: str = "system",
    ) -> bool:
        """Apply a compare-and-swap, additive-only first-party capability upgrade.

        Existing capability contracts, registry enablement, workspace grants,
        plugin configuration and workspace enabled/disabled state are preserved.
        New capabilities receive no workspace permission by default.
        """
        old_match = re.fullmatch(r"(\\d+)\\.(\\d+)\\.(\\d+)", expected_version or "")
        new_match = re.fullmatch(r"(\\d+)\\.(\\d+)\\.(\\d+)", new_version or "")
        if not old_match or not new_match or tuple(map(int, new_match.groups())) <= tuple(map(int, old_match.groups())):
            raise ValueError("Built-in plugin upgrades require a higher semantic version.")
        if not _PLUGIN_ID.fullmatch(plugin_id or "") or not isinstance(capabilities, list) or len(capabilities) > 32:
            raise ValueError("Invalid built-in plugin upgrade contract.")
        normalized = {}
        for item in capabilities:
            if not isinstance(item, dict):
                raise ValueError("Each upgraded capability must be an object.")
            capability_id = str(item.get("capability_id", "")).strip()
            target, risk, contract = item.get("execution_target", "either"), item.get("risk_level", "low"), item.get("contract", {})
            if not _CAPABILITY_ID.fullmatch(capability_id) or capability_id in normalized:
                raise ValueError("Upgraded capability identifiers must be unique and stable.")
            if target not in _TARGETS or risk not in _RISKS or not isinstance(contract, dict):
                raise ValueError("Upgraded capability target, risk or contract is invalid.")
            _reject_secret_fields(contract, f"capabilities.{capability_id}.contract")
            normalized[capability_id] = {
                "version": str(item.get("version", "1"))[:32],
                "execution_target": target, "risk_level": risk, "contract": contract,
            }

        stamp = _now()
        with self._db() as db:
            plugin = db.execute(
                "SELECT version,source_type,status,manifest_json FROM plugins WHERE plugin_id=?",
                (plugin_id,),
            ).fetchone()
            if not plugin or plugin["source_type"] != "builtin" or plugin["status"] == "uninstalled" or plugin["version"] != expected_version:
                return False
            existing_rows = db.execute(
                """SELECT capability_id,version,execution_target,risk_level,contract_json
                   FROM plugin_capabilities WHERE plugin_id=?""",
                (plugin_id,),
            ).fetchall()
            existing = {row["capability_id"]: row for row in existing_rows}
            if not set(existing).issubset(normalized):
                return False
            for capability_id, row in existing.items():
                try:
                    old_contract = json.loads(row["contract_json"] or "{}")
                except (TypeError, ValueError):
                    return False
                target = normalized[capability_id]
                if (
                    row["version"] != target["version"]
                    or row["execution_target"] != target["execution_target"]
                    or row["risk_level"] != target["risk_level"]
                    or old_contract != target["contract"]
                ):
                    return False
            added = sorted(set(normalized) - set(existing))
            try:
                manifest = json.loads(plugin["manifest_json"] or "{}")
            except (TypeError, ValueError):
                return False
            if not isinstance(manifest, dict):
                return False
            manifest["version"] = new_version
            for capability_id in added:
                item = normalized[capability_id]
                db.execute(
                    """INSERT INTO plugin_capabilities
                       (plugin_id,capability_id,version,contract_json,execution_target,
                        risk_level,enabled,created_at,updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)""",
                    (plugin_id, capability_id, item["version"],
                     json.dumps(item["contract"], sort_keys=True), item["execution_target"],
                     item["risk_level"], stamp, stamp),
                )
            db.execute(
                "UPDATE plugins SET version=?,manifest_json=?,updated_at=? WHERE plugin_id=? AND version=?",
                (new_version, json.dumps(manifest, sort_keys=True), stamp, plugin_id, expected_version),
            )
            installations = db.execute(
                "SELECT workspace_id FROM workspace_plugins WHERE plugin_id=?",
                (plugin_id,),
            ).fetchall()
            for installation in installations:
                workspace_id = installation["workspace_id"]
                db.execute(
                    "UPDATE workspace_plugins SET installed_version=?,updated_at=? WHERE workspace_id=? AND plugin_id=?",
                    (new_version, stamp, workspace_id, plugin_id),
                )
                self._audit(
                    db, workspace_id, plugin_id, "builtin_upgraded", actor,
                    {"from_version": expected_version, "to_version": new_version,
                     "added_capabilities": added, "workspace_permissions_preserved": True},
                )
        return True

    def get_registry_plugin(self, plugin_id: str) -> dict | None:
        with self._db() as db:
            row = db.execute(
                "SELECT plugin_id,name,version,source_type,source_uri,status,created_at,updated_at "
                "FROM plugins WHERE plugin_id=?", (plugin_id,)
            ).fetchone()
            if not row:
                return None
            result = dict(row)
            caps = db.execute(
                """SELECT capability_id,version,execution_target,risk_level,enabled
                   FROM plugin_capabilities WHERE plugin_id=? ORDER BY capability_id""",
                (plugin_id,),
            ).fetchall()
            result["capabilities"] = [dict(item) for item in caps]
            return result

    def list_registry(self) -> list[dict]:
        with self._db() as db:
            ids = [row["plugin_id"] for row in db.execute(
                "SELECT plugin_id FROM plugins WHERE status!='uninstalled' ORDER BY name"
            ).fetchall()]
        return [self.get_registry_plugin(plugin_id) for plugin_id in ids]

    def install(self, workspace_id: str, plugin_id: str, *, config: dict | None = None,
                actor: str = "user") -> dict:
        if not isinstance(config or {}, dict):
            raise ValueError("Plugin configuration must be an object.")
        _reject_secret_fields(config or {})
        encoded = json.dumps(config or {}, sort_keys=True)
        if len(encoded.encode("utf-8")) > 16384:
            raise ValueError("Plugin configuration exceeds 16 KB.")
        stamp = _now()
        with self._db() as db:
            workspace = db.execute(
                "SELECT status FROM workspace_metadata WHERE workspace_id=?", (workspace_id,)
            ).fetchone()
            if not workspace or workspace["status"] != "active":
                raise ValueError("Workspace does not exist or is not active.")
            plugin = db.execute(
                "SELECT version,status FROM plugins WHERE plugin_id=?", (plugin_id,)
            ).fetchone()
            if not plugin or plugin["status"] == "uninstalled":
                raise ValueError("Plugin is not registered.")
            if db.execute(
                "SELECT 1 FROM workspace_plugins WHERE workspace_id=? AND plugin_id=?",
                (workspace_id, plugin_id),
            ).fetchone():
                raise ValueError("Plugin is already installed in this workspace.")
            db.execute(
                """INSERT INTO workspace_plugins
                   (workspace_id,plugin_id,installed_version,config_json,permissions_json,
                    status,installed_at,updated_at)
                   VALUES (?, ?, ?, ?, '{}', 'disabled', ?, ?)""",
                (workspace_id, plugin_id, plugin["version"], encoded, stamp, stamp),
            )
            self._audit(db, workspace_id, plugin_id, "installed", actor, {"status": "disabled"})
        return self.get_workspace_plugin(workspace_id, plugin_id)

    def get_workspace_plugin(self, workspace_id: str, plugin_id: str) -> dict | None:
        with self._db() as db:
            row = db.execute(
                """SELECT wp.workspace_id,wp.plugin_id,wp.installed_version,wp.status,
                          wp.installed_at,wp.updated_at,p.name,p.version,p.source_type
                   FROM workspace_plugins wp JOIN plugins p ON p.plugin_id=wp.plugin_id
                   WHERE wp.workspace_id=? AND wp.plugin_id=?""",
                (workspace_id, plugin_id),
            ).fetchone()
            if not row:
                return None
            result = dict(row)
            installation = db.execute(
                "SELECT permissions_json FROM workspace_plugins WHERE workspace_id=? AND plugin_id=?",
                (workspace_id, plugin_id),
            ).fetchone()
            try:
                permissions = json.loads(installation["permissions_json"] or "{}")
            except (TypeError, ValueError):
                permissions = {}
            result["permissions"] = permissions
            caps = db.execute(
                """SELECT capability_id,version,execution_target,risk_level
                   FROM plugin_capabilities WHERE plugin_id=? ORDER BY capability_id""",
                (plugin_id,),
            ).fetchall()
            result["capabilities"] = [dict(item) for item in caps]
            # Configuration is intentionally never returned: it may contain private values.
            return result

    def get_workspace_plugin_config(self, workspace_id: str, plugin_id: str) -> dict:
        """Return non-secret plugin configuration for a single workspace installation."""
        with self._db() as db:
            row = db.execute(
                "SELECT config_json FROM workspace_plugins WHERE workspace_id=? AND plugin_id=?",
                (workspace_id, plugin_id),
            ).fetchone()
        if not row:
            return {}
        try:
            config = json.loads(row["config_json"] or "{}")
        except (TypeError, ValueError) as exc:
            raise ValueError("Workspace plugin configuration is unreadable.") from exc
        if not isinstance(config, dict):
            raise ValueError("Workspace plugin configuration must be an object.")
        _reject_secret_fields(config)
        return config

    def list_workspace_plugins(self, workspace_id: str) -> list[dict]:
        with self._db() as db:
            ids = [row["plugin_id"] for row in db.execute(
                "SELECT plugin_id FROM workspace_plugins WHERE workspace_id=? ORDER BY installed_at",
                (workspace_id,),
            ).fetchall()]
        return [self.get_workspace_plugin(workspace_id, plugin_id) for plugin_id in ids]

    def update_config(self, workspace_id: str, plugin_id: str, config: dict,
                      actor: str = "user") -> dict:
        if not isinstance(config, dict):
            raise ValueError("Plugin configuration must be an object.")
        _reject_secret_fields(config)
        encoded = json.dumps(config, sort_keys=True)
        if len(encoded.encode("utf-8")) > 16384:
            raise ValueError("Plugin configuration exceeds 16 KB.")
        with self._db() as db:
            row = db.execute(
                "SELECT status FROM workspace_plugins WHERE workspace_id=? AND plugin_id=?",
                (workspace_id, plugin_id),
            ).fetchone()
            if not row:
                raise ValueError("Plugin is not installed in this workspace.")
            db.execute(
                "UPDATE workspace_plugins SET config_json=?,updated_at=? WHERE workspace_id=? AND plugin_id=?",
                (encoded, _now(), workspace_id, plugin_id),
            )
            self._audit(db, workspace_id, plugin_id, "configuration_updated", actor,
                        {"config_keys": sorted(config.keys())})
        return {"configured": True, "config_keys": sorted(config.keys())}

    def set_permission(self, workspace_id: str, plugin_id: str, capability_id: str,
                       granted: bool, note: str = "", actor: str = "user") -> dict:
        if not isinstance(granted, bool):
            raise ValueError("Permission grant must be a boolean.")
        with self._db() as db:
            installation = db.execute(
                "SELECT permissions_json FROM workspace_plugins WHERE workspace_id=? AND plugin_id=?",
                (workspace_id, plugin_id),
            ).fetchone()
            if not installation:
                raise ValueError("Plugin is not installed in this workspace.")
            capability = db.execute(
                "SELECT enabled FROM plugin_capabilities WHERE plugin_id=? AND capability_id=?",
                (plugin_id, capability_id),
            ).fetchone()
            if not capability:
                raise ValueError("Capability is not declared by this plugin.")
            if granted and not capability["enabled"]:
                raise ValueError("Capability is disabled in the plugin registry.")
            try:
                permissions = json.loads(installation["permissions_json"] or "{}")
            except (TypeError, ValueError):
                permissions = {}
            permissions[capability_id] = granted
            db.execute(
                "UPDATE workspace_plugins SET permissions_json=?,updated_at=? WHERE workspace_id=? AND plugin_id=?",
                (json.dumps(permissions, sort_keys=True), _now(), workspace_id, plugin_id),
            )
            db.execute(
                "INSERT INTO plugin_permission_events VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (str(uuid4()), workspace_id, plugin_id, capability_id, int(granted),
                 actor, (note or "")[:500], _now()),
            )
            self._audit(db, workspace_id, plugin_id,
                        "permission_granted" if granted else "permission_revoked",
                        actor, {"capability_id": capability_id})
            enabled_capabilities = {
                item["capability_id"] for item in db.execute(
                    "SELECT capability_id FROM plugin_capabilities WHERE plugin_id=? AND enabled=1",
                    (plugin_id,),
                ).fetchall()
            }
            if not any(permissions.get(item) is True for item in enabled_capabilities):
                db.execute(
                    "UPDATE workspace_plugins SET status='disabled',updated_at=? WHERE workspace_id=? AND plugin_id=?",
                    (_now(), workspace_id, plugin_id),
                )
                self._audit(db, workspace_id, plugin_id, "disabled", actor,
                            {"reason": "last_capability_permission_revoked"})
        return {"capability_id": capability_id, "granted": granted}

    def authorize_capability(self, workspace_id: str, plugin_id: str,
                             capability_id: str) -> dict:
        """Fail-closed policy check for a future plugin runtime adapter."""
        with self._db() as db:
            workspace = db.execute(
                "SELECT status FROM workspace_metadata WHERE workspace_id=?",
                (workspace_id,),
            ).fetchone()
            if not workspace or workspace["status"] != "active":
                raise PermissionError("Workspace is not active.")

            installation = db.execute(
                "SELECT status,permissions_json FROM workspace_plugins "
                "WHERE workspace_id=? AND plugin_id=?",
                (workspace_id, plugin_id),
            ).fetchone()
            if not installation:
                raise ValueError("Plugin is not installed in this workspace.")
            if installation["status"] != "enabled":
                raise PermissionError("Plugin is not enabled in this workspace.")

            plugin = db.execute(
                "SELECT status,version FROM plugins WHERE plugin_id=?", (plugin_id,)
            ).fetchone()
            if not plugin or plugin["status"] == "uninstalled":
                raise PermissionError("Plugin is not available in the registry.")

            capability = db.execute(
                """SELECT capability_id,version,contract_json,execution_target,risk_level,enabled
                   FROM plugin_capabilities WHERE plugin_id=? AND capability_id=?""",
                (plugin_id, capability_id),
            ).fetchone()
            if not capability or not capability["enabled"]:
                raise PermissionError("Capability is not enabled in the plugin registry.")

            try:
                permissions = json.loads(installation["permissions_json"] or "{}")
            except (TypeError, ValueError):
                permissions = {}
            if not isinstance(permissions, dict) or permissions.get(capability_id) is not True:
                raise PermissionError("Workspace capability permission has not been granted.")

            try:
                contract = json.loads(capability["contract_json"] or "{}")
            except (TypeError, ValueError):
                raise PermissionError("Capability contract is invalid.")
            if not isinstance(contract, dict):
                raise PermissionError("Capability contract is invalid.")

            return {
                "workspace_id": workspace_id,
                "plugin_id": plugin_id,
                "capability_id": capability_id,
                "version": capability["version"],
                "plugin_version": plugin["version"],
                "execution_target": capability["execution_target"],
                "risk_level": capability["risk_level"],
                "contract": contract,
            }

    def set_enabled(self, workspace_id: str, plugin_id: str, enabled: bool,
                    actor: str = "user") -> dict:
        with self._db() as db:
            row = db.execute(
                "SELECT permissions_json FROM workspace_plugins WHERE workspace_id=? AND plugin_id=?",
                (workspace_id, plugin_id),
            ).fetchone()
            if not row:
                raise ValueError("Plugin is not installed in this workspace.")
            if enabled:
                workspace = db.execute(
                    "SELECT status FROM workspace_metadata WHERE workspace_id=?", (workspace_id,)
                ).fetchone()
                if not workspace or workspace["status"] != "active":
                    raise ValueError("Workspace is not active.")
                try:
                    permissions = json.loads(row["permissions_json"] or "{}")
                except (TypeError, ValueError):
                    permissions = {}
                enabled_capabilities = {
                    item["capability_id"] for item in db.execute(
                        "SELECT capability_id FROM plugin_capabilities WHERE plugin_id=? AND enabled=1",
                        (plugin_id,),
                    ).fetchall()
                }
                if not any(permissions.get(item) is True for item in enabled_capabilities):
                    raise ValueError("Grant at least one enabled declared capability before enabling this plugin.")
            status = "enabled" if enabled else "disabled"
            db.execute(
                "UPDATE workspace_plugins SET status=?,updated_at=? WHERE workspace_id=? AND plugin_id=?",
                (status, _now(), workspace_id, plugin_id),
            )
            self._audit(db, workspace_id, plugin_id, status, actor, {})
        return self.get_workspace_plugin(workspace_id, plugin_id)

    def uninstall(self, workspace_id: str, plugin_id: str, actor: str = "user") -> dict:
        with self._db() as db:
            row = db.execute(
                "SELECT 1 FROM workspace_plugins WHERE workspace_id=? AND plugin_id=?",
                (workspace_id, plugin_id),
            ).fetchone()
            if not row:
                raise ValueError("Plugin is not installed in this workspace.")
            self._audit(db, workspace_id, plugin_id, "uninstalled", actor, {})
            db.execute(
                "DELETE FROM workspace_plugins WHERE workspace_id=? AND plugin_id=?",
                (workspace_id, plugin_id),
            )
        return {"plugin_id": plugin_id, "workspace_id": workspace_id, "uninstalled": True}

    def audit(self, workspace_id: str, plugin_id: str, limit: int = 100) -> list[dict]:
        limit = max(1, min(int(limit), 200))
        with self._db() as db:
            rows = db.execute(
                """SELECT event_type,actor,details_json,created_at
                   FROM plugin_audit_events WHERE workspace_id=? AND plugin_id=?
                   ORDER BY created_at DESC LIMIT ?""",
                (workspace_id, plugin_id, limit),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["details"] = json.loads(item.pop("details_json"))
            result.append(item)
        return result


    def record_security_event(self, workspace_id: str, plugin_id: str,
                              event_type: str, actor: str = "user",
                              details: dict | None = None) -> None:
        """Record redacted security lifecycle events without account or message content."""
        allowed_events = {"mailbox_connected", "mailbox_disconnected", "mailbox_agent_access_revoked"}
        safe_details = details or {}
        if event_type not in allowed_events or not isinstance(safe_details, dict):
            raise ValueError("Unsupported security lifecycle event.")
        if event_type in {"mailbox_connected", "mailbox_disconnected"}:
            if not set(safe_details).issubset({"provider", "credential_store"}):
                raise ValueError("Security lifecycle event contains unsupported fields.")
            if safe_details.get("provider") not in {"gmail", "microsoft"}:
                raise ValueError("Security lifecycle event provider is invalid.")
            if safe_details.get("credential_store") != "os_vault":
                raise ValueError("Security lifecycle event must identify the native OS vault.")
        else:
            if set(safe_details) != {"credentials_retained", "capabilities_revoked"}:
                raise ValueError("Mailbox access revocation event metadata is incomplete.")
            if safe_details.get("credentials_retained") is not True or safe_details.get("capabilities_revoked") is not True:
                raise ValueError("Mailbox access revocation event metadata is invalid.")
        with self._db() as db:
            workspace = db.execute(
                "SELECT status FROM workspace_metadata WHERE workspace_id=?",
                (workspace_id,),
            ).fetchone()
            if not workspace or workspace["status"] != "active":
                raise ValueError("Workspace does not exist or is not active.")
            self._audit(db, workspace_id, plugin_id, event_type,
                        (actor or "user")[:120], safe_details)

    def record_runtime_event(self, workspace_id: str, plugin_id: str,
                             event_type: str, actor: str = "runtime",
                             details: dict | None = None) -> None:
        """Append a redacted runtime audit event; never persist payloads or outputs."""
        allowed_events = {
            "execution_started", "execution_completed", "execution_failed",
            "execution_blocked",
        }
        allowed_detail_keys = {
            "capability_id", "request_id", "risk_level", "adapter_key", "error_type",
            "diagnostic_code", "user_message",
        }
        if event_type not in allowed_events:
            raise ValueError("Unsupported runtime audit event.")
        safe_details = details or {}
        if not isinstance(safe_details, dict) or not set(safe_details).issubset(allowed_detail_keys):
            raise ValueError("Runtime audit details contain unsupported fields.")
        if any(not isinstance(value, (str, int, float, bool, type(None)))
               for value in safe_details.values()):
            raise ValueError("Runtime audit details must be scalar metadata.")
        diagnostic_code = safe_details.get("diagnostic_code")
        if diagnostic_code is not None:
            safe_paint_messages = {
                "paint_editor_unavailable": "Microsoft Paint could not be located. Check that Paint is installed and available to this Windows account.",
                "paint_access_denied": "Windows denied access to the selected image or its editable copy. Check workspace folder permissions.",
                "paint_workspace_boundary": "The image path was blocked because it points outside the active workspace or crosses a symbolic link.",
                "paint_image_not_found": "Select an existing supported raster image from the active workspace.",
                "paint_image_limit": "The image exceeds the supported size or dimension limit. Choose a smaller image.",
                "paint_image_invalid": "The selected image appears damaged or its format is unsupported. Try exporting it as PNG or JPEG.",
                "paint_image_rejected": "SovereignOS could not verify this image. Choose a supported raster image inside the active workspace; formats Paint cannot open are converted to PNG.",
                "paint_execution_failed": "SovereignOS could not complete the Paint handoff. Your original image was not intentionally modified; check that Paint is installed and retry.",
            }
            if (
                event_type != "execution_failed"
                or plugin_id != "sovereign.paint"
                or safe_details.get("capability_id") != "paint.open_workspace_image"
                or diagnostic_code not in safe_paint_messages
                or safe_details.get("user_message") != safe_paint_messages[diagnostic_code]
            ):
                raise ValueError("Runtime diagnostic metadata is not an approved Paint explanation.")
        with self._db() as db:
            self._audit(db, workspace_id, plugin_id, event_type,
                        (actor or "runtime")[:120], safe_details)
