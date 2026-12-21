"""Shared, workspace-scoped execution service for registered agent tools.

The API and durable mission workers use this same path so validation, approval,
execution and verification rules cannot drift between entry points.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from .agent_tools import (
    TOOLS,
    execute_workspace_tool,
    verify_workspace_tool,
    workspace_root,
    validate_tool_input,
)


class AgentStepExecutionError(Exception):
    """An expected, safe-to-report agent step execution failure."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


WORKSPACE_PLUGIN_TOOLS = frozenset({
    "workspace.list_files", "workspace.read_file", "workspace.search_files",
    "workspace.list_recovery_items",
    "workspace.create_note", "workspace.create_document", "workspace.update_note",
    "workspace.delete_note", "workspace.restore_note",
    "workspace.update_document", "workspace.archive_document", "workspace.restore_document",
    "workspace.draw_illustration", "workspace.pencil_sketch",
    "image.generate_cloud",
    "documents.open_workspace_odt", "paint.open_workspace_image",
    "gimp.open_workspace_image", "krita.open_workspace_image",
})


def _plugin_id_for_tool(tool_name: str) -> str | None:
    desktop_plugins = {
        "documents.open_workspace_odt": "sovereign.documents",
        "paint.open_workspace_image": "sovereign.paint",
        "gimp.open_workspace_image": "sovereign.gimp",
        "krita.open_workspace_image": "sovereign.krita",
    }
    if tool_name in desktop_plugins:
        return desktop_plugins[tool_name]
    if tool_name == "image.generate_cloud":
        return "sovereign.ai-image-generation-free"
    if tool_name in WORKSPACE_PLUGIN_TOOLS:
        return (
            "sovereign.workspace-files"
            if tool_name in {"workspace.list_files", "workspace.read_file"}
            else "sovereign.workspace-operations"
        )
    if tool_name.startswith("mailbox."):
        return "sovereign.mailbox"
    if tool_name.startswith("browser."):
        return "sovereign.browser.reader"
    return None


def _tool_output_summary(tool_name: str, result: dict) -> str:
    if tool_name == "mailbox.search_inbox":
        return f"Searched connected mailbox; found {result.get('count', 0)} messages"
    if tool_name == "mailbox.read_message":
        return "Read one selected message from the connected mailbox"
    if tool_name == "browser.read_public_page":
        return f"Read public page {result.get('url')} ({len(result.get('text', ''))} characters)"
    if tool_name == "workspace.list_files":
        return f"Listed {result.get('count')} workspace files"
    if tool_name == "workspace.list_recovery_items":
        return f"Listed {result.get('count', 0)} recoverable workspace notes and documents"
    if tool_name == "workspace.search_files":
        return (
            "Found " + str(result.get("count", 0)) + " matching filenames: "
            + ", ".join(result.get("matches", [])[:8])
            + (" (more results omitted)" if result.get("truncated") else "")
        )
    if tool_name == "workspace.read_file":
        return f"Read {result.get('path')} ({result.get('bytes')} bytes)"
    if tool_name in {"workspace.create_note", "workspace.create_document"}:
        return f"Created {result.get('path')} ({result.get('bytes')} bytes)"
    if tool_name == "workspace.update_note":
        return f"Updated {result.get('path')} ({result.get('bytes')} bytes)"
    if tool_name == "workspace.update_document":
        return f"Updated office document {result.get('path')}; previous version archived"
    if tool_name == "workspace.archive_document":
        return f"Moved office document {result.get('path')} to recoverable workspace trash"
    if tool_name == "workspace.restore_document":
        return f"Restored office document {result.get('path')} from workspace trash"
    if tool_name == "workspace.delete_note":
        return f"Moved {result.get('path')} to recoverable workspace trash"
    if tool_name == "workspace.restore_note":
        return f"Restored {result.get('path')} from workspace trash"
    if tool_name == "workspace.draw_illustration":
        return f"Created workspace illustration {result.get('path')}"
    if tool_name == "workspace.pencil_sketch":
        return f"Created verified pencil sketch {result.get('path')}"
    if tool_name == "image.generate_cloud":
        return (
            f"Generated {result.get('format')} image {result.get('path')} "
            f"with {result.get('provider')} · version {result.get('version_number')}"
        )
    if tool_name in {
        "documents.open_workspace_odt", "paint.open_workspace_image",
        "gimp.open_workspace_image", "krita.open_workspace_image",
    }:
        return (
            f"Opened {result.get('path') or result.get('source_path')} in "
            f"{result.get('application')} using an approved workspace-scoped desktop handoff"
        )
    return "Completed registered workspace operation"


def execute_registered_step(
    store,
    db_path: str | Path,
    workspace_id: str,
    problem_id: str,
    step_id: str | None = None,
    recover_interrupted: bool = False,
    plugin_runtime=None,
) -> dict:
    """Execute exactly one registered plan step within its owning workspace.

    Workspace identity is resolved from persisted task records, never from tool
    arguments. Only registered tools can execute. Non-read-only steps require a
    persisted approved state. Every successful execution is verified and saved.
    """
    workspace = store.get_workspace(workspace_id)
    if workspace is None:
        raise AgentStepExecutionError(404, "Workspace not found")

    problem = store.get_problem(problem_id)
    if problem is None or problem.workspace_id != workspace.id:
        raise AgentStepExecutionError(404, "Task not found in this workspace")
    steps = store.list_steps(problem.id)
    selected = None
    spec = None
    if step_id:
        selected_index = next(
            (index for index, item in enumerate(steps) if item.id == step_id),
            None,
        )
        if selected_index is None:
            raise AgentStepExecutionError(404, "Plan step not found in this task")
        selected = steps[selected_index]
        if any(item.status != "verified" for item in steps[:selected_index]):
            raise AgentStepExecutionError(
                409, "Earlier plan steps must be verified before this step can execute."
            )
        spec = store.get_step_spec(selected.id)
    else:
        # The first unverified plan step is the only eligible candidate. A
        # missing tool, pending approval, or failed state is a hard boundary:
        # never skip forward to a later step.
        for candidate in steps:
            if candidate.status == "verified":
                continue
            candidate_spec = store.get_step_spec(candidate.id)
            candidate_receipt = (
                store.get_step_execution_receipt(workspace.id, candidate.id)
                if recover_interrupted else None
            )
            ready = candidate.status in {"planned", "approved"}
            recoverable = bool(candidate_receipt) and candidate.status in {
                "running", "verifying", "blocked"
            }
            if candidate_spec and (ready or recoverable):
                selected, spec = candidate, candidate_spec
            break

    if selected is None or spec is None:
        raise AgentStepExecutionError(
            409, "No registered tool step is ready. Review pending approvals or add a supported tool step."
        )
    if spec.get("tool_name") not in TOOLS:
        raise AgentStepExecutionError(403, "This step does not reference a registered workspace tool.")

    try:
        arguments = validate_tool_input(spec["tool_name"], json.loads(spec["input_json"]))
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise AgentStepExecutionError(400, "Registered tool input is invalid: " + str(exc)) from exc
    receipt = store.get_step_execution_receipt(workspace.id, selected.id)
    if receipt and (receipt["tool_name"] != spec["tool_name"] or receipt["input_json"] != spec["input_json"]):
        raise AgentStepExecutionError(409, "The registered step changed after its execution receipt was created.")

    if receipt and receipt["status"] in {"prepared", "executing", "effect_applied", "unknown"} and not recover_interrupted:
        raise AgentStepExecutionError(
            409, "This step has an existing execution receipt. Use the explicit recovery path to reconcile it."
        )

    if receipt and receipt["status"] == "verified":
        saved_result = json.loads(receipt["result_json"] or "{}")
        return {
            "task_id": problem.id, "step": store.get_step(selected.id).__dict__,
            "tool_result": saved_result, "verified": True, "duration_ms": 0,
            "task_status": store.get_problem(problem.id).status,
            "replayed": True,
        }

    root = workspace_root(db_path, workspace.id)
    if receipt and receipt["status"] in {"executing", "effect_applied", "unknown"}:
        if spec["tool_name"] == "workspace.create_note":
            target = (root / arguments["filename"]).resolve()
            try:
                target.relative_to(root.resolve())
            except ValueError as exc:
                raise AgentStepExecutionError(400, "Receipt target resolves outside this workspace.") from exc
            if target.exists():
                if not target.is_file() or target.read_text(encoding="utf-8") != arguments["content"]:
                    store.update_step_execution_receipt(
                        workspace.id, selected.id, "unknown",
                        error="A file exists at the approved path but does not match the approved content.",
                    )
                    current = store.get_step(selected.id)
                    if current and current.status == "running":
                        store.update_step_status(selected.id, "blocked")
                    raise AgentStepExecutionError(409, "Execution outcome is uncertain: the target file exists with different content. It was not overwritten.")
                reconciled_result = {
                    "tool": "workspace.create_note", "path": arguments["filename"],
                    "bytes": target.stat().st_size, "created": False, "reconciled": True,
                }
                passed, criterion, evidence = verify_workspace_tool(
                    spec["tool_name"], arguments, reconciled_result, root
                )
                current_step = store.get_step(selected.id)
                if current_step and current_step.status == "blocked":
                    store.update_step_status(selected.id, "planned")
                    store.update_step_status(selected.id, "running")
                    current_step = store.get_step(selected.id)
                elif current_step and current_step.status == "planned":
                    store.update_step_status(selected.id, "running")
                    current_step = store.get_step(selected.id)
                if current_step and current_step.status == "running":
                    store.update_step_status(selected.id, "verifying")
                if current_step and current_step.status in {"running", "verifying"}:
                    store.record_verification(
                        selected.id, spec["verification_criterion"] or criterion,
                        "durable receipt recovery and server-side read-back", passed, evidence,
                    )
                elif not current_step or current_step.status != "verified":
                    raise AgentStepExecutionError(409, "The interrupted step is not in a recoverable state.")
                store.update_step_execution_receipt(
                    workspace.id, selected.id, "verified" if passed else "failed",
                    result=reconciled_result, evidence_reference=evidence,
                    error="" if passed else "Recovered file failed read-back verification.",
                )
                if not passed:
                    raise AgentStepExecutionError(500, "Recovered tool effect failed verification.")
                remaining = store.list_steps(problem.id)
                if remaining and all(item.status == "verified" for item in remaining):
                    store.complete_problem(problem.id)
                return {
                    "task_id": problem.id, "step": store.get_step(selected.id).__dict__,
                    "tool_result": reconciled_result, "verified": True,
                    "duration_ms": 0, "task_status": store.get_problem(problem.id).status,
                    "reconciled": True,
                }
        elif receipt["status"] == "effect_applied":
            saved_result = json.loads(receipt["result_json"] or "{}")
            passed, criterion, evidence = verify_workspace_tool(
                spec["tool_name"], arguments, saved_result, root
            )
            current_step = store.get_step(selected.id)
            if current_step and current_step.status == "running":
                store.update_step_status(selected.id, "verifying")
            if current_step and current_step.status in {"running", "verifying"}:
                store.record_verification(
                    selected.id, spec["verification_criterion"] or criterion,
                    "durable receipt recovery and server-side verification", passed, evidence,
                )
            store.update_step_execution_receipt(
                workspace.id, selected.id, "verified" if passed else "failed",
                result=saved_result, evidence_reference=evidence,
                error="" if passed else "Recovered tool result failed verification.",
            )
            if not passed:
                raise AgentStepExecutionError(500, "Recovered tool result failed verification.")
            remaining = store.list_steps(problem.id)
            if remaining and all(item.status == "verified" for item in remaining):
                store.complete_problem(problem.id)
            return {
                "task_id": problem.id, "step": store.get_step(selected.id).__dict__,
                "tool_result": saved_result, "verified": True, "duration_ms": 0,
                "task_status": store.get_problem(problem.id).status, "reconciled": True,
            }
        elif spec["tool_name"] not in {
            "workspace.list_files", "workspace.search_files", "workspace.read_file",
            "mailbox.search_inbox", "mailbox.read_message", "browser.read_public_page",
        }:
            raise AgentStepExecutionError(409, "This execution receipt requires manual reconciliation; the tool will not be repeated.")

    if problem.status in {"blocked", "failed", "completed", "cancelled"} and not receipt:
        raise AgentStepExecutionError(409, "This task is not in an executable state.")

    if selected.permission_level != "read_only":
        decisions = [
            event for event in store.list_approval_events(workspace.id, problem.id)
            if event.get("step_id") == selected.id
        ]
        if not decisions or decisions[-1].get("decision") != "approved":
            raise AgentStepExecutionError(
                403, "This tool step requires explicit approval with a persisted approval decision before execution."
            )

    tool_name = spec["tool_name"]
    plugin_id = _plugin_id_for_tool(tool_name)
    plugin_policy = None
    if plugin_id:
        if plugin_runtime is None:
            raise AgentStepExecutionError(
                503, "The authenticated workspace plugin runtime is unavailable; no action was executed."
            )
        try:
            plugin_policy = plugin_runtime.lifecycle.authorize_capability(
                workspace.id, plugin_id, tool_name
            )
        except Exception as exc:
            capability_label = (
                "Workspace operation" if plugin_id.startswith("sovereign.workspace-")
                else "Mailbox" if plugin_id == "sovereign.mailbox"
                else "Image generation" if plugin_id == "sovereign.ai-image-generation-free"
                else "Desktop editor" if plugin_id in {"sovereign.documents", "sovereign.paint", "sovereign.gimp", "sovereign.krita"}
                else "Public web reader"
            )
            raise AgentStepExecutionError(
                403,
                capability_label + " access was denied because the required workspace plugin "
                "capability is not installed, enabled and granted. No action was executed; "
                "grant the exact capability and retry.",
            ) from exc

    if receipt is None:
        if (
            selected.status == "awaiting_approval"
            and selected.permission_level != "read_only"
        ):
            raise AgentStepExecutionError(403, "This tool step requires explicit approval before execution.")
        if selected.status not in {"planned", "approved"}:
            raise AgentStepExecutionError(409, "This plan step is not ready for execution.")
        if selected.permission_level != "read_only" and selected.status != "approved":
            raise AgentStepExecutionError(403, "This tool step requires explicit approval before execution.")
        receipt = store.claim_step_execution(
            workspace.id, problem.id, selected.id, spec["tool_name"],
            spec["input_json"], selected.status,
        )
        if receipt is None:
            raise AgentStepExecutionError(409, "This plan step has already been claimed or is no longer ready.")
    elif receipt["status"] not in {"prepared", "executing"}:
        raise AgentStepExecutionError(409, "This execution receipt is not resumable.")

    started_at = None
    started_clock = None
    run_recorded = False
    input_summary = json.dumps({
            key: (f"[{len(value)} characters]" if key in {"content", "prompt"} and isinstance(value, str) else value)
            for key, value in arguments.items()
        }, ensure_ascii=False)
    try:
        store.update_step_execution_receipt(workspace.id, selected.id, "executing")
        current_problem = store.get_problem(problem.id)
        if current_problem and current_problem.status in {"planned", "awaiting_approval"}:
            store.set_problem_status(problem.id, "running")
        started_at = _timestamp()
        started_clock = time.perf_counter()

        if plugin_id:
            try:
                approval_request_id = None
                policy = plugin_policy
                if policy["risk_level"] != "low":
                    if selected.permission_level == "read_only":
                        raise PermissionError(
                            "This workspace operation requires a persisted human-approved mission step."
                        )
                    approval = store.create_plugin_approval_request(
                        workspace_id=workspace.id,
                        plugin_id=plugin_id,
                        capability_id=tool_name,
                        plugin_version=policy["plugin_version"],
                        execution_target=policy["execution_target"],
                        risk_level=policy["risk_level"],
                        payload=arguments,
                        contract=policy["contract"],
                        request_summary=(
                            "Delegated from the owner's persisted approval of Agent Collaboration step "
                            + selected.id + " (" + tool_name + ")."
                        ),
                    )
                    store.decide_plugin_approval_request(
                        workspace.id, approval["id"], "approved",
                        decided_by="agent_collaboration",
                        note="Delegated from the user's persisted approval of Agent Collaboration step " + selected.id,
                    )
                    approval_request_id = approval["id"]
                result = plugin_runtime.invoke(
                    workspace.id, plugin_id, tool_name, arguments,
                    actor="agent_collaboration",
                    approval_request_id=approval_request_id,
                )
            except Exception as exc:
                capability_label = (
                    "Workspace operation" if plugin_id.startswith("sovereign.workspace-")
                    else "Mailbox" if plugin_id == "sovereign.mailbox"
                    else "Image generation" if plugin_id == "sovereign.ai-image-generation-free"
                else "Desktop editor" if plugin_id in {"sovereign.documents", "sovereign.paint", "sovereign.gimp", "sovereign.krita"}
                else "Public web reader"
                )
                raise PermissionError(
                    capability_label + " access was denied by workspace plugin policy or approval state."
                ) from exc
        else:
            result = execute_workspace_tool(tool_name, arguments, root)
        store.update_step_execution_receipt(
            workspace.id, selected.id, "effect_applied", result=result,
        )
        passed, criterion, evidence = verify_workspace_tool(
            spec["tool_name"], arguments, result, root
        )
        store.update_step_status(selected.id, "verifying")
        output_summary = _tool_output_summary(spec["tool_name"], result)
        store.record_tool_run(
            selected.id, spec["tool_name"], input_summary, output_summary,
            "success" if passed else "verification_failed", started_at, _timestamp(),
        )
        run_recorded = True
        store.record_verification(
            selected.id, spec["verification_criterion"] or criterion,
            "server-side workspace boundary and read-back check",
            passed, evidence,
        )
        store.update_step_execution_receipt(
            workspace.id, selected.id, "verified" if passed else "failed",
            result=result, evidence_reference=evidence,
            error="" if passed else "Tool effect failed server-side verification.",
        )
        if not passed:
            current = store.get_problem(problem.id)
            if current and current.status == "running":
                store.set_problem_status(problem.id, "failed")
            raise AgentStepExecutionError(500, "The tool ran, but its verification check failed.")

        remaining = store.list_steps(problem.id)
        if remaining and all(item.status == "verified" for item in remaining):
            store.complete_problem(problem.id)
        output = dict(result)
        if isinstance(output.get("content"), str) and len(output["content"]) > 20000:
            output["content"] = output["content"][:20000]
            output["truncated"] = True
        return {
            "task_id": problem.id,
            "step": store.get_step(selected.id).__dict__,
            "tool_result": output,
            "verified": True,
            "duration_ms": round((time.perf_counter() - started_clock) * 1000),
            "task_status": store.get_problem(problem.id).status,
        }
    except AgentStepExecutionError:
        raise
    except Exception as exc:
        if started_at and not run_recorded:
            try:
                store.record_tool_run(
                    selected.id, spec["tool_name"], input_summary,
                    "Tool failed: " + type(exc).__name__, "failed", started_at, _timestamp(),
                )
            except Exception:
                pass
        current_receipt = store.get_step_execution_receipt(workspace.id, selected.id)
        if current_receipt and current_receipt["status"] in {"prepared", "executing", "effect_applied"}:
            try:
                store.update_step_execution_receipt(
                    workspace.id, selected.id,
                    "failed" if selected.permission_level == "read_only" else "unknown",
                    error=type(exc).__name__ + ": " + str(exc),
                )
            except Exception:
                pass
        current_step = store.get_step(selected.id)
        if selected.permission_level == "read_only":
            if current_step and current_step.status in {"running", "verifying"}:
                try:
                    if current_step.status == "running":
                        store.update_step_status(selected.id, "failed")
                    else:
                        store.record_verification(
                            selected.id, spec.get("verification_criterion", ""),
                            "Execution error", False, type(exc).__name__,
                        )
                except Exception:
                    pass
            current_problem = store.get_problem(problem.id)
            if current_problem and current_problem.status == "running":
                try:
                    store.set_problem_status(problem.id, "failed")
                except ValueError:
                    pass
        raise AgentStepExecutionError(
            500, "Agent tool failed safely: " + type(exc).__name__ + ": " + str(exc)
        ) from exc


def registered_agent_step_executor(store, db_path, plugin_runtime=None):
    """Build the durable-worker adapter for one persisted registered agent step.

    Mission payload contract:
      {"kind": "registered_agent_step", "problem_id": "...", "step_id": "..."}

    The workspace comes only from the claimed mission record. The persisted task,
    step specification, approval event, and execution receipt remain authoritative.
    """
    from .worker import MissionExecutionError

    def execute(job, context):
        payload = job.get("payload")
        if not isinstance(payload, dict) or payload.get("kind") != "registered_agent_step":
            raise MissionExecutionError(
                "Unsupported mission payload kind; expected registered_agent_step.",
                retryable=False,
            )
        problem_id = payload.get("problem_id")
        step_id = payload.get("step_id")
        if not isinstance(problem_id, str) or not problem_id.strip():
            raise MissionExecutionError(
                "Registered agent mission is missing problem_id.", retryable=False
            )
        if not isinstance(step_id, str) or not step_id.strip():
            raise MissionExecutionError(
                "Registered agent mission is missing step_id.", retryable=False
            )

        context.check_cancelled()
        try:
            result = execute_registered_step(
                store,
                db_path,
                context.workspace_id,
                problem_id.strip(),
                step_id=step_id.strip(),
                recover_interrupted=True,
                plugin_runtime=plugin_runtime,
            )
        except AgentStepExecutionError as exc:
            # Permission failures, invalid task references, and uncertain external
            # effects need human correction, not blind queue retries.
            raise MissionExecutionError(
                f"Registered agent step rejected ({exc.status_code}): {exc.detail}",
                retryable=False,
            ) from exc

        # A shutdown after a verified step is safe: the queue job is retried and
        # the next worker replays the durable verified receipt without repeating
        # the tool. A lost lease leaves the queue job reclaimable by its owner.
        context.check_cancelled()
        if not result.get("verified"):
            raise MissionExecutionError(
                "Registered agent step did not produce verified evidence.",
                retryable=False,
            )
        step = result.get("step") or {}
        next_mission = None
        ordered_steps = store.list_steps(problem_id.strip())
        current_index = next(
            (index for index, item in enumerate(ordered_steps)
             if item.id == step_id.strip()),
            None,
        )
        if current_index is not None and all(
            item.status == "verified" for item in ordered_steps[:current_index + 1]
        ):
            next_step = (
                ordered_steps[current_index + 1]
                if current_index + 1 < len(ordered_steps) else None
            )
            if next_step and next_step.status in {"planned", "approved"}:
                next_spec = store.get_step_spec(next_step.id)
                if (
                    next_spec
                    and next_spec.get("tool_name") in TOOLS
                    and (
                        next_step.permission_level == "read_only"
                        or next_step.status == "approved"
                    )
                ):
                    try:
                        next_arguments = validate_tool_input(
                            next_spec["tool_name"],
                            json.loads(next_spec["input_json"]),
                        )
                        next_mission = store.create_mission_job(
                            context.workspace_id,
                            ("Continue agent task: " + next_step.action)[:240],
                            {
                                "kind": "registered_agent_step",
                                "problem_id": problem_id.strip(),
                                "step_id": next_step.id,
                            },
                            idempotency_key=(
                                "registered-agent-step:"
                                + problem_id.strip() + ":" + next_step.id
                            ),
                            max_attempts=3,
                        )
                    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                        # An invalid later step is left visible for user correction;
                        # it is never converted into a different tool or action.
                        next_mission = None

        return {
            "task_id": result["task_id"],
            "step_id": step_id.strip(),
            "step_status": step.get("status"),
            "verified": True,
            "replayed": bool(result.get("replayed")),
            "reconciled": bool(result.get("reconciled")),
            "tool_result": result.get("tool_result") or {},
            "next_mission_id": next_mission["id"] if next_mission else None,
        }

    return execute
