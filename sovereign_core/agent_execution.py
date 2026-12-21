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


def _finalize_recovered_task(store, problem_id: str) -> str:
    """Restore a blocked task only after its existing effect has been verified."""
    problem = store.get_problem(problem_id)
    if problem.status in {"completed", "failed", "cancelled"}:
        return problem.status
    remaining = store.list_steps(problem_id)
    all_terminal = bool(remaining) and all(
        item.status in {"verified", "cancelled"} for item in remaining
    )
    if problem.status == "blocked":
        store.set_problem_status(problem_id, "planned")
        problem = store.get_problem(problem_id)
    elif problem.status == "verifying" and not all_terminal:
        store.set_problem_status(problem_id, "running")
        problem = store.get_problem(problem_id)
    if all_terminal:
        if problem.status == "planned":
            store.set_problem_status(problem_id, "running")
        store.complete_problem(problem_id)
    return store.get_problem(problem_id).status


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
        if any(item.status not in {"verified", "cancelled"} for item in steps[:selected_index]):
            raise AgentStepExecutionError(
                409, "Earlier plan steps must be verified before this step can execute."
            )
        spec = store.get_step_spec(selected.id)
    else:
        # The first unverified plan step is the only eligible candidate. A
        # missing tool, pending approval, or failed state is a hard boundary:
        # never skip forward to a later step.
        for candidate in steps:
            if candidate.status in {"verified", "cancelled"}:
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
        task_status = _finalize_recovered_task(store, problem.id)
        return {
            "task_id": problem.id, "step": store.get_step(selected.id).__dict__,
            "tool_result": saved_result, "verified": True, "duration_ms": 0,
            "task_status": task_status,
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
                task_status = _finalize_recovered_task(store, problem.id)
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
            task_status = _finalize_recovered_task(store, problem.id)
            return {
                "task_id": problem.id, "step": store.get_step(selected.id).__dict__,
                "tool_result": saved_result, "verified": True, "duration_ms": 0,
                "task_status": task_status, "reconciled": True,
            }
        elif spec["tool_name"] not in {
            "workspace.list_files", "workspace.search_files", "workspace.read_file",
            "mailbox.search_inbox", "mailbox.read_message", "browser.read_public_page",
            "github.repository.inspect", "github.repository.tree", "github.file.read",
            "github.checks.read", "github.branch.create",
            "github.commit.create", "github.pull_request.create",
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
    safe_input_summary = dict(arguments)
    if isinstance(safe_input_summary.get("content"), str):
        safe_input_summary["content"] = f"[{len(safe_input_summary['content'])} characters]"
    if isinstance(safe_input_summary.get("files"), list):
        safe_input_summary["files"] = [
            {
                "path": item.get("path", ""),
                "content": f"[{len(item.get('content', ''))} characters]"
                if isinstance(item, dict) and isinstance(item.get("content"), str)
                else "[invalid content]",
            }
            for item in safe_input_summary["files"] if isinstance(item, dict)
        ]
    input_summary = json.dumps(safe_input_summary, ensure_ascii=False)
    try:
        store.update_step_execution_receipt(workspace.id, selected.id, "executing")
        current_problem = store.get_problem(problem.id)
        if current_problem and current_problem.status in {"planned", "awaiting_approval"}:
            store.set_problem_status(problem.id, "running")
        started_at = _timestamp()
        started_clock = time.perf_counter()

        if spec["tool_name"].startswith(("mailbox.", "browser.", "github.", "developer.", "media.", "publishing.", "extensions.", "documents.", "paint.", "gimp.", "krita.", "inkscape.", "photoshop.")):
            if plugin_runtime is None:
                raise RuntimeError("The authenticated workspace plugin runtime is unavailable.")
            plugin_id = (
                "sovereign.mailbox" if spec["tool_name"].startswith("mailbox.")
                else "sovereign.browser.reader" if spec["tool_name"].startswith("browser.")
                else "sovereign.github.developer" if spec["tool_name"].startswith("github.")
                else "sovereign.publishing" if spec["tool_name"].startswith("publishing.")
                else "sovereign.extensions.manager" if spec["tool_name"].startswith("extensions.")
                else "sovereign.local.developer" if spec["tool_name"].startswith("developer.")
                else "sovereign.documents" if spec["tool_name"] == "documents.open_workspace_odt"
                else "sovereign.paint" if spec["tool_name"] == "paint.open_workspace_image"
                else "sovereign.gimp" if spec["tool_name"] == "gimp.open_workspace_image"
                else "sovereign.krita" if spec["tool_name"] == "krita.open_workspace_image"
                else "sovereign.inkscape" if spec["tool_name"] == "inkscape.open_workspace_image"
                else "sovereign.photoshop" if spec["tool_name"] == "photoshop.open_workspace_image"
                else "sovereign.vlc" if spec["tool_name"] == "media.vlc.open_workspace_video"
                else "sovereign.ffmpeg"
            )
            try:
                approval_request_id = None
                policy = plugin_runtime.lifecycle.authorize_capability(
                    workspace.id, plugin_id, spec["tool_name"]
                )
                if policy["risk_level"] != "low":
                    if selected.permission_level == "read_only":
                        raise PermissionError("This developer or external action requires an explicitly approved Agent Collaboration step.")
                    approval = store.create_plugin_approval_request(
                        workspace.id, plugin_id, spec["tool_name"],
                        policy["plugin_version"], policy["execution_target"],
                        policy["risk_level"], arguments, policy["contract"],
                        "Agent-approved " + plugin_id.rsplit(".", 1)[-1] + " action",
                    )
                    store.decide_plugin_approval_request(
                        workspace.id, approval["id"], "approved",
                        decided_by="agent_collaboration",
                        note="Delegated from the user's persisted approval of Agent Collaboration step " + selected.id,
                    )
                    approval_request_id = approval["id"]
                result = plugin_runtime.invoke(
                    workspace.id, plugin_id, spec["tool_name"], arguments,
                    actor="agent_collaboration",
                    approval_request_id=approval_request_id,
                )
            except Exception as exc:
                capability_label = (
                    "Mailbox" if plugin_id == "sovereign.mailbox"
                    else "Public web reader" if plugin_id == "sovereign.browser.reader"
                    else "GitHub development" if plugin_id == "sovereign.github.developer"
                    else "Publishing" if plugin_id == "sovereign.publishing"
                    else "Extension manager" if plugin_id == "sovereign.extensions.manager"
                    else "Local developer" if plugin_id == "sovereign.local.developer"
                    else "Documents editor" if plugin_id == "sovereign.documents"
                    else "Microsoft Paint" if plugin_id == "sovereign.paint"
                    else "GIMP" if plugin_id == "sovereign.gimp"
                    else "Krita" if plugin_id == "sovereign.krita"
                    else "Inkscape" if plugin_id == "sovereign.inkscape"
                    else "Adobe Photoshop" if plugin_id == "sovereign.photoshop"
                    else "VLC media" if plugin_id == "sovereign.vlc"
                    else "FFmpeg media"
                )
                raise PermissionError(
                    capability_label + " access was denied by the workspace plugin policy or approval state."
                ) from exc
        else:
            result = execute_workspace_tool(spec["tool_name"], arguments, root)
        store.update_step_execution_receipt(
            workspace.id, selected.id, "effect_applied", result=result,
        )
        passed, criterion, evidence = verify_workspace_tool(
            spec["tool_name"], arguments, result, root
        )
        store.update_step_status(selected.id, "verifying")
        output_summary = (
            f"Initialized local Git for {result.get('project_path')}"
            if spec["tool_name"] == "developer.git.init"
            else f"Inspected Git status for {result.get('project_path')}"
            if spec["tool_name"] == "developer.git.status"
            else f"Checked Python syntax in {result.get('files_checked', 0)} files"
            if spec["tool_name"] == "developer.python.syntax_check"
            else f"Python unittest run {'passed' if result.get('status') == 'passed' else 'failed'} for {result.get('project_path')}"
            if spec["tool_name"] == "developer.python.tests"
            else f"Node tests {'passed' if result.get('status') == 'passed' else 'failed'} for {result.get('project_path')}"
            if spec["tool_name"] == "developer.node.tests"
            else f"Opened workspace video in VLC: {result.get('path')}"
            if spec["tool_name"] == "media.vlc.open_workspace_video"
            else f"Created verified FFmpeg output {result.get('output_path')}"
            if spec["tool_name"] == "media.ffmpeg.convert_video"
            else f"Checked Node syntax for {result.get('path')}"
            if spec["tool_name"] == "developer.node.syntax_check"
            else f"Opened image in {result.get('application')}: {result.get('source_path')} (editable copy: {result.get('editable_copy_path')})"
            if spec["tool_name"] in {
                "paint.open_workspace_image", "gimp.open_workspace_image",
                "krita.open_workspace_image", "inkscape.open_workspace_image",
                "photoshop.open_workspace_image",
            }
            else f"Opened workspace document in {result.get('application')}: {result.get('path')}"
            if spec["tool_name"] == "documents.open_workspace_odt"
            else f"Listed {len(result.get('entries', []))} GitHub repository paths"
            if spec["tool_name"] == "github.repository.tree"
            else f"Read GitHub file {result.get('path')} ({result.get('size', 0)} bytes)"
            if spec["tool_name"] == "github.file.read"
            else f"Inspected GitHub repository {result.get('repository')}"
            if spec["tool_name"] == "github.repository.inspect"
            else f"Read {result.get('total_count', 0)} GitHub checks for {result.get('ref')}"
            if spec["tool_name"] == "github.checks.read"
            else f"Created GitHub branch {result.get('branch')}"
            if spec["tool_name"] == "github.branch.create"
            else f"Committed {result.get('file_count', 0)} files to {result.get('branch')}"
            if spec["tool_name"] == "github.commit.create"
            else f"Opened draft GitHub pull request #{result.get('number')}"
            if spec["tool_name"] == "github.pull_request.create"
            else f"Searched connected mailbox; found {result.get('count', 0)} messages"
            if spec["tool_name"] == "mailbox.search_inbox"
            else "Read one selected message from the connected mailbox"
            if spec["tool_name"] == "mailbox.read_message"
            else f"Read public page {result.get('url')} ({len(result.get('text', ''))} characters)"
            if spec["tool_name"] == "browser.read_public_page"
            else f"Listed {result.get('count')} workspace files"
            if spec["tool_name"] == "workspace.list_files"
            else (
                "Found " + str(result.get("count", 0)) + " matching filenames: "
                + ", ".join(result.get("matches", [])[:8])
                + (" (more results omitted)" if result.get("truncated") else "")
            )
            if spec["tool_name"] == "workspace.search_files"
            else f"Read {result.get('path')} ({result.get('bytes')} bytes)"
            if spec["tool_name"] == "workspace.read_file"
            else f"Created {result.get('path')} ({result.get('bytes')} bytes)"
        )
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
        if remaining and all(item.status in {"verified", "cancelled"} for item in remaining):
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
            item.status in {"verified", "cancelled"} for item in ordered_steps[:current_index + 1]
        ):
            next_step = next((
                item for item in ordered_steps[current_index + 1:]
                if item.status not in {"verified", "cancelled"}
            ), None)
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
