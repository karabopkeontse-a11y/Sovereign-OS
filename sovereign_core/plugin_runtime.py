"""Fail-closed dispatch boundary for trusted, built-in plugin adapters.

This module never imports or executes code from plugin packages. Operators register
trusted adapter objects in-process. Every invocation is authorized against the
workspace lifecycle store immediately before dispatch. Elevated-risk calls use the
persistent workspace-scoped Approval Centre and consume one approval exactly once.
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Callable, Mapping
from uuid import uuid4

from .plugin_lifecycle import PluginLifecycleStore, _reject_secret_fields


class PluginExecutionDenied(PermissionError):
    """The invocation failed a runtime policy check."""


class PluginApprovalRequired(PluginExecutionDenied):
    """A durable human approval is pending before dispatch."""

    def __init__(self, message: str, approval_id: str | None = None):
        super().__init__(message)
        self.approval_id = approval_id


class PluginAdapterUnavailable(PluginExecutionDenied):
    """No trusted in-process adapter is registered for this capability."""


class PluginExecutionTimedOut(PluginExecutionDenied):
    """An adapter exceeded its cooperative execution time budget."""


@dataclass(frozen=True)
class PluginExecutionContext:
    workspace_id: str
    plugin_id: str
    capability_id: str
    actor: str
    request_id: str
    version: str
    execution_target: str
    risk_level: str
    contract: Mapping[str, Any]
    cancellation_check: Callable[[], None] | None = None
    deadline_monotonic: float | None = None

    def check_cancelled(self) -> None:
        if self.cancellation_check is not None:
            self.cancellation_check()
        if self.deadline_monotonic is not None and time.monotonic() >= self.deadline_monotonic:
            raise PluginExecutionTimedOut("Plugin adapter exceeded its cooperative execution time budget.")


class PluginAdapter:
    """Base contract for trusted adapters shipped with SovereignOS."""

    execution_targets = frozenset({"local"})

    def execute(self, context: PluginExecutionContext,
                payload: Mapping[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


def _safe_execution_failure_detail(plugin_id: str, capability_id: str, exc: Exception) -> dict[str, str]:
    """Return a user-safe, non-sensitive explanation for known first-party actions.

    Never persist arbitrary exception messages: they may contain private paths,
    document names, credentials, or data supplied by an adapter.
    """
    if plugin_id == "sovereign.paint" and capability_id == "paint.open_workspace_image":
        if isinstance(exc, FileNotFoundError):
            return {
                "diagnostic_code": "paint_editor_unavailable",
                "user_message": "Microsoft Paint could not be located. Check that Paint is installed and available to this Windows account.",
            }
        if isinstance(exc, PermissionError):
            return {
                "diagnostic_code": "paint_access_denied",
                "user_message": "Windows denied access to the selected image or its editable copy. Check workspace folder permissions.",
            }
        if isinstance(exc, ValueError):
            message = str(exc).casefold()
            if "outside the active workspace" in message or "symbolic link" in message:
                code, explanation = "paint_workspace_boundary", "The image path was blocked because it points outside the active workspace or crosses a symbolic link."
            elif (
                "not a regular file" in message
                or "workspace-relative image path" in message
                or "choose an image from inside" in message
            ):
                code, explanation = "paint_image_not_found", "Select an existing supported raster image from the active workspace."
            elif "25 mb" in message or "dimensions" in message or "safety limit" in message:
                code, explanation = "paint_image_limit", "The image exceeds the supported size or dimension limit. Choose a smaller image."
            elif any(word in message for word in ("malformed", "truncated", "integrity", "header", "bitmap", "marker stream", "damaged", "match the file extension", "could not be safely converted")):
                code, explanation = "paint_image_invalid", "The selected image appears damaged or its format is unsupported. Try exporting it as PNG or JPEG."
            else:
                code, explanation = "paint_image_rejected", "SovereignOS could not verify this image. Choose a supported raster image inside the active workspace; formats Paint cannot open are converted to PNG."
            return {"diagnostic_code": code, "user_message": explanation}
        return {
            "diagnostic_code": "paint_execution_failed",
            "user_message": "SovereignOS could not complete the Paint handoff. Your original image was not intentionally modified; check that Paint is installed and retry.",
        }
    if plugin_id in {"sovereign.vlc", "sovereign.ffmpeg"}:
        if isinstance(exc, FileNotFoundError):
            return {
                "diagnostic_code": "workspace_media_or_application_unavailable",
                "user_message": "The selected workspace video or required media application is unavailable. Check the media file and confirm VLC or FFmpeg is installed.",
            }
        if isinstance(exc, FileExistsError):
            return {
                "diagnostic_code": "workspace_media_output_exists",
                "user_message": "The converted media output already exists. The original and existing output were left untouched.",
            }
        if isinstance(exc, TimeoutError):
            return {
                "diagnostic_code": "workspace_media_timeout",
                "user_message": "The media operation exceeded its time limit. The original file was preserved and incomplete output was cleaned up.",
            }
        if isinstance(exc, ValueError):
            return {
                "diagnostic_code": "workspace_media_path_rejected",
                "user_message": "The selected media path or format is not allowed. Choose a supported video inside this workspace's media folder.",
            }
        if isinstance(exc, (RuntimeError, OSError)):
            return {
                "diagnostic_code": "workspace_media_operation_failed",
                "user_message": "The media operation could not be completed or verified. The original file was preserved.",
            }
    return {}


ApprovalChecker = Callable[[PluginExecutionContext, Mapping[str, Any]], bool]


class PluginRuntime:
    """In-process allowlist and policy-enforced adapter dispatcher."""

    def __init__(self, lifecycle: PluginLifecycleStore,
                 approval_checker: ApprovalChecker | None = None,
                 approval_store=None, execution_timeout_seconds: float = 120.0):
        if not 1.0 <= float(execution_timeout_seconds) <= 3600.0:
            raise ValueError("execution_timeout_seconds must be between 1 and 3600")
        self.lifecycle = lifecycle
        self.approval_checker = approval_checker
        self.approval_store = approval_store
        self.execution_timeout_seconds = float(execution_timeout_seconds)
        self._adapters: dict[tuple[str, str], PluginAdapter] = {}

    def register_builtin(self, plugin_id: str, capability_id: str,
                         adapter: PluginAdapter) -> None:
        """Register trusted application code; manifests cannot register handlers."""
        if not plugin_id or not capability_id:
            raise ValueError("Plugin and capability identifiers are required.")
        if not callable(getattr(adapter, "execute", None)):
            raise TypeError("A trusted adapter must implement execute().")
        targets = getattr(adapter, "execution_targets", None)
        if not isinstance(targets, (set, frozenset, tuple, list)) or not targets:
            raise ValueError("Adapter must declare supported execution targets.")
        if not set(targets).issubset({"local", "cloud"}):
            raise ValueError("Adapter declares an unsupported execution target.")
        key = (plugin_id, capability_id)
        if key in self._adapters:
            raise ValueError("An adapter is already registered for this capability.")
        self._adapters[key] = adapter

    def has_adapter(self, plugin_id: str, capability_id: str) -> bool:
        """Report whether trusted application code is registered for this capability."""
        return (plugin_id, capability_id) in self._adapters

    def inspect_adapter(self, plugin_id: str, capability_id: str, workspace_id: str | None = None) -> dict[str, Any]:
        """Return a non-invasive adapter and optional local-application preflight."""
        adapter = self._adapters.get((plugin_id, capability_id))
        if adapter is None:
            return {"registered": False, "checked": True, "available": False,
                    "reason": "No trusted adapter is registered."}
        checker = getattr(adapter, "health_check", None)
        if not callable(checker):
            return {"registered": True, "checked": False, "available": None,
                    "reason": "Adapter is registered; availability is verified when invoked."}
        try:
            result = checker(workspace_id)
            if not isinstance(result, Mapping) or not isinstance(result.get("available"), bool):
                return {"registered": True, "checked": True, "available": False,
                        "reason": "Adapter preflight returned an invalid health result."}
            return {"registered": True, "checked": True, **dict(result)}
        except Exception as exc:
            return {"registered": True, "checked": True, "available": False,
                    "reason": "Adapter preflight failed: " + type(exc).__name__}

    @staticmethod
    def _context(policy: dict, actor: str, request_id: str,
                 cancellation_check: Callable[[], None] | None = None,
                 deadline_monotonic: float | None = None) -> PluginExecutionContext:
        return PluginExecutionContext(
            workspace_id=policy["workspace_id"],
            plugin_id=policy["plugin_id"],
            capability_id=policy["capability_id"],
            actor=(actor or "user")[:120],
            request_id=request_id,
            version=policy["version"],
            execution_target=policy["execution_target"],
            risk_level=policy["risk_level"],
            contract=MappingProxyType(dict(policy["contract"])),
            cancellation_check=cancellation_check,
            deadline_monotonic=deadline_monotonic,
        )

    def invoke(self, workspace_id: str, plugin_id: str, capability_id: str,
               payload: Mapping[str, Any], *, actor: str = "user",
               request_id: str | None = None,
               approval_request_id: str | None = None,
               cancellation_check: Callable[[], None] | None = None) -> dict[str, Any]:
        if not isinstance(payload, Mapping):
            raise ValueError("Plugin invocation payload must be an object.")
        safe_payload = dict(payload)
        _reject_secret_fields(safe_payload, "invocation payload")
        encoded = json.dumps(safe_payload, sort_keys=True, allow_nan=False, ensure_ascii=False)
        if len(encoded.encode("utf-8")) > 65536:
            raise ValueError("Plugin invocation payload exceeds 64 KB.")
        payload_hash = hashlib.sha256(
            json.dumps(safe_payload, sort_keys=True, separators=(",", ":"),
                       ensure_ascii=False, allow_nan=False).encode("utf-8")
        ).hexdigest()
        request_id = (request_id or str(uuid4()))[:80]

        # First gate prevents uninstalled or unauthorized callers from probing adapters.
        # If a queued, already-approved action is now unauthorized, terminally fail
        # that approval too; otherwise the Approval Centre would keep showing a
        # stale "approved" state even though the durable mission correctly failed.
        try:
            policy = self.lifecycle.authorize_capability(
                workspace_id, plugin_id, capability_id
            )
        except Exception as exc:
            if approval_request_id and self.approval_store is not None:
                try:
                    self.approval_store.finish_plugin_approval_request(
                        workspace_id, approval_request_id, "failed",
                        error_type=type(exc).__name__,
                    )
                except (ValueError, PermissionError):
                    # Preserve the authorization failure if the approval is absent,
                    # belongs to another workspace, or was already finalized.
                    pass
            raise
        adapter_key = f"{plugin_id}:{capability_id}"
        adapter = self._adapters.get((plugin_id, capability_id))
        if adapter is None:
            self.lifecycle.record_runtime_event(
                workspace_id, plugin_id, "execution_blocked", actor,
                {"capability_id": capability_id, "request_id": request_id,
                 "risk_level": policy["risk_level"], "adapter_key": adapter_key},
            )
            raise PluginAdapterUnavailable("No trusted adapter is registered.")

        target = policy["execution_target"]
        supported = set(adapter.execution_targets)
        if target != "either" and target not in supported:
            self.lifecycle.record_runtime_event(
                workspace_id, plugin_id, "execution_blocked", actor,
                {"capability_id": capability_id, "request_id": request_id,
                 "risk_level": policy["risk_level"], "adapter_key": adapter_key},
            )
            raise PluginExecutionDenied("Adapter does not support the declared execution target.")

        deadline_monotonic = time.monotonic() + self.execution_timeout_seconds
        context = self._context(policy, actor, request_id, cancellation_check, deadline_monotonic)
        approval_claimed = False
        if policy["risk_level"] == "low":
            if approval_request_id:
                raise ValueError("A low-risk capability cannot consume an elevated-risk approval.")
        elif self.approval_store is not None:
            contract_json = json.dumps(
                policy["contract"], sort_keys=True, separators=(",", ":"),
                ensure_ascii=False, allow_nan=False,
            )
            contract_hash = hashlib.sha256(contract_json.encode("utf-8")).hexdigest()
            if not approval_request_id:
                request = self.approval_store.create_plugin_approval_request(
                    workspace_id=workspace_id,
                    plugin_id=plugin_id,
                    capability_id=capability_id,
                    plugin_version=policy["plugin_version"],
                    execution_target=policy["execution_target"],
                    risk_level=policy["risk_level"],
                    payload=safe_payload,
                    contract=policy["contract"],
                    request_summary=(
                        f"{plugin_id} requests permission to execute {capability_id}."
                    ),
                )
                self.lifecycle.record_runtime_event(
                    workspace_id, plugin_id, "execution_blocked", actor,
                    {"capability_id": capability_id, "request_id": request_id,
                     "risk_level": policy["risk_level"], "adapter_key": adapter_key},
                )
                raise PluginApprovalRequired(
                    "Human approval is pending in the SovereignOS Approval Centre.",
                    approval_id=request["id"],
                )
            self.approval_store.claim_plugin_approval_request(
                workspace_id, approval_request_id, plugin_id, capability_id,
                policy["plugin_version"], policy["execution_target"], policy["risk_level"],
                payload_hash, contract_hash,
            )
            approval_claimed = True
            try:
                # Approval may have waited in the queue. Recheck the complete policy
                # immediately before dispatch; revocation or contract changes fail closed.
                refreshed = self.lifecycle.authorize_capability(
                    workspace_id, plugin_id, capability_id
                )
                if any(refreshed[key] != policy[key] for key in
                       ("version", "plugin_version", "execution_target", "risk_level", "contract")):
                    raise PluginExecutionDenied(
                        "Capability policy changed after human approval."
                    )
                context = self._context(refreshed, actor, request_id, cancellation_check, deadline_monotonic)
            except Exception as exc:
                self.approval_store.finish_plugin_approval_request(
                    workspace_id, approval_request_id, "failed",
                    error_type=type(exc).__name__,
                )
                raise
        else:
            if self.approval_checker is None or not self.approval_checker(context, safe_payload):
                self.lifecycle.record_runtime_event(
                    workspace_id, plugin_id, "execution_blocked", actor,
                    {"capability_id": capability_id, "request_id": request_id,
                     "risk_level": policy["risk_level"], "adapter_key": adapter_key},
                )
                raise PluginApprovalRequired("A trusted approval decision is required.")

            # Legacy in-process approval seam retained for existing internal callers.
            refreshed = self.lifecycle.authorize_capability(
                workspace_id, plugin_id, capability_id
            )
            if any(refreshed[key] != policy[key] for key in
                   ("version", "plugin_version", "execution_target", "risk_level", "contract")):
                raise PluginExecutionDenied("Capability policy changed during approval.")
            context = self._context(refreshed, actor, request_id, cancellation_check, deadline_monotonic)

        try:
            self.lifecycle.record_runtime_event(
                workspace_id, plugin_id, "execution_started", actor,
                {"capability_id": capability_id, "request_id": request_id,
                 "risk_level": context.risk_level, "adapter_key": adapter_key},
            )
            # Final server-side authorization gate is deliberately adjacent to
            # adapter dispatch. This also protects low-risk calls from stale grants.
            final_policy = self.lifecycle.authorize_capability(
                workspace_id, plugin_id, capability_id
            )
            if any(final_policy[key] != policy[key] for key in
                   ("version", "plugin_version", "execution_target", "risk_level", "contract")):
                raise PluginExecutionDenied(
                    "Capability policy changed immediately before dispatch."
                )
            context = self._context(final_policy, actor, request_id, cancellation_check, deadline_monotonic)
            context.check_cancelled()
            result = adapter.execute(context, MappingProxyType(safe_payload))
            context.check_cancelled()
            if not isinstance(result, dict):
                raise TypeError("Adapter result must be an object.")
            _reject_secret_fields(result, "adapter output")
            result_json = json.dumps(result, sort_keys=True, allow_nan=False, ensure_ascii=False)
            if len(result_json.encode("utf-8")) > 65536:
                raise ValueError("Adapter output exceeds 64 KB.")
        except Exception as exc:
            if approval_claimed:
                self.approval_store.finish_plugin_approval_request(
                    workspace_id, approval_request_id, "failed",
                    error_type=type(exc).__name__,
                )
            failure_detail = _safe_execution_failure_detail(
                plugin_id, capability_id, exc
            )
            self.lifecycle.record_runtime_event(
                workspace_id, plugin_id, "execution_failed", actor,
                {"capability_id": capability_id, "request_id": request_id,
                 "risk_level": context.risk_level, "adapter_key": adapter_key,
                 "error_type": type(exc).__name__, **failure_detail},
            )
            raise

        if approval_claimed:
            self.approval_store.finish_plugin_approval_request(
                workspace_id, approval_request_id, "consumed"
            )
        self.lifecycle.record_runtime_event(
            workspace_id, plugin_id, "execution_completed", actor,
            {"capability_id": capability_id, "request_id": request_id,
             "risk_level": context.risk_level, "adapter_key": adapter_key},
        )
        return result

def plugin_runtime_invocation_executor(runtime: PluginRuntime):
    """Build a durable executor for approved or explicitly queued low-risk actions.

    Elevated-risk missions must carry their one-time Approval Centre request ID.
    Low-risk missions may omit it, but are re-authorized as low risk at dispatch.
    Every invocation failure is terminal to prevent blind replay.
    """
    from .worker import MissionExecutionError

    if not isinstance(runtime, PluginRuntime):
        raise TypeError("A configured PluginRuntime instance is required.")

    def execute(job: dict, context) -> dict:
        payload = job.get("payload")
        if not isinstance(payload, dict) or payload.get("kind") != "plugin_runtime_invocation":
            raise MissionExecutionError(
                "Unsupported plugin mission payload kind.", retryable=False
            )
        plugin_id = payload.get("plugin_id")
        capability_id = payload.get("capability_id")
        approval_id = payload.get("approval_id")
        action_payload = payload.get("payload")
        if (
            not all(isinstance(value, str) and value.strip() for value in (plugin_id, capability_id))
            or (approval_id is not None and (not isinstance(approval_id, str) or not approval_id.strip()))
            or not isinstance(action_payload, dict)
        ):
            raise MissionExecutionError(
                "Plugin mission is missing its approved action identity.", retryable=False
            )

        context.check_cancelled()
        try:
            if approval_id is None:
                policy = runtime.lifecycle.authorize_capability(
                    context.workspace_id, plugin_id.strip(), capability_id.strip()
                )
                if policy["risk_level"] != "low":
                    raise PluginExecutionDenied(
                        "Elevated-risk plugin missions require a one-time Approval Centre decision."
                    )
            result = runtime.invoke(
                context.workspace_id,
                plugin_id.strip(),
                capability_id.strip(),
                action_payload,
                actor="durable_mission_worker",
                request_id=context.mission_id,
                approval_request_id=approval_id.strip() if approval_id else None,
                cancellation_check=context.check_cancelled,
            )
        except Exception as exc:
            # Approval is claimed before elevated-risk dispatch; all failures are terminal.
            # Include bounded validation detail for ValueError so users can correct
            # bad inputs instead of seeing only an exception class. Other exception
            # messages may contain provider or environment details, so keep those typed.
            detail = type(exc).__name__
            if isinstance(exc, ValueError):
                message = " ".join(str(exc).split())
                if message:
                    detail += ": " + message[:320]
            raise MissionExecutionError(
                "Plugin invocation failed (" + detail + ").",
                retryable=False,
            ) from exc

        context.check_cancelled()
        return {
            "kind": "plugin_runtime_invocation",
            "plugin_id": plugin_id,
            "capability_id": capability_id,
            "approval_id": approval_id,
            "result": result,
        }

    return execute
