"""Evidence-backed, workspace-scoped Morning Intelligence summaries.

This module deliberately emits metadata and counts, not file contents, model
prompts, tool payloads, credentials, or raw execution outputs.
"""
from __future__ import annotations


def _value(item, key, default=None):
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


def _failure_category(error):
    """Expose a safe exception class, never raw provider text or credentials."""
    if not error:
        return None
    import re
    match = re.match(r"^([A-Za-z][A-Za-z0-9_]{0,39})(?:\s*:|$)", str(error).strip())
    if not match:
        return "unclassified"
    name = match.group(1)
    return name if name.endswith(("Error", "Exception")) else "unclassified"


def _recovery_plan(category, status):
    """Return safe, concrete recovery guidance without exposing raw errors."""
    plans = {
        "TimeoutError": {
            "cause": "The operation did not finish before its time limit.",
            "steps": ["Check provider or worker health.", "Review the saved mission timeline.", "Resume only after confirming the previous attempt stopped safely."],
            "destination": "models",
            "destination_label": "Model health",
            "tip": "Avoid submitting a duplicate mission while the original run may still be active.",
        },
        "ConnectionError": {
            "cause": "A required service could not be reached.",
            "steps": ["Check the local API and relevant provider connection.", "Confirm the service is available.", "Resume the saved mission after connectivity returns."],
            "destination": "settings",
            "destination_label": "Connection settings",
            "tip": "A connection failure does not prove that the remote action did not complete; inspect the receipt first.",
        },
        "PermissionError": {
            "cause": "The active workspace does not have the required permission.",
            "steps": ["Open Security Centre for this workspace.", "Review the exact capability and its risk.", "Grant only the permission needed, then request approval if required."],
            "destination": "security",
            "destination_label": "Security Centre",
            "tip": "Installation, permission grants and approval are separate gates.",
        },
        "FileNotFoundError": {
            "cause": "A referenced workspace file could not be found.",
            "steps": ["Open Workspace Files.", "Check the file name and workspace location.", "Restore or upload the required file, then return to the mission."],
            "destination": "files",
            "destination_label": "Workspace Files",
            "tip": "Keep the original source file; use an editable copy for repair work.",
        },
        "unclassified": {
            "cause": "The saved record does not identify a safe failure category.",
            "steps": ["Open the saved task or mission timeline.", "Read the sanitized failure detail and last completed checkpoint.", "Correct the cause before retrying."],
            "destination": "agent",
            "destination_label": "Agent Collaboration",
            "tip": "Do not blindly retry an operation whose completion state is uncertain.",
        },
    }
    plan = dict(plans.get(category, plans["unclassified"]))
    if status in {"awaiting_approval", "blocked"}:
        plan.update({
            "cause": "Progress is paused at a permission, dependency or decision boundary.",
            "steps": ["Inspect the blocked step and its evidence.", "Provide the missing input or resolve the dependency.", "Review and approve consequential actions explicitly."],
            "destination": "approvals" if status == "awaiting_approval" else "agent",
            "destination_label": "Approval Centre" if status == "awaiting_approval" else "Agent Collaboration",
            "tip": "Approving a request records consent; it does not bypass the worker's permission checks.",
        })
    elif status in {"running", "verifying"}:
        plan.update({
            "cause": "The task is still processing or verifying its latest step.",
            "steps": ["Inspect the current run and last checkpoint.", "Wait for verification or use the recovery controls if the run is interrupted.", "Do not create a duplicate mission."],
            "destination": "agent",
            "destination_label": "Agent Collaboration",
            "tip": "A running state is not proof of success; wait for a persisted terminal result.",
        })
    return plan


def _failure_next_action(category):
    return _recovery_plan(category, "failed")["steps"][0]

def _status_counts(items):
    counts = {}
    for item in items:
        status = str(_value(item, "status", "unknown") or "unknown")
        counts[status] = counts.get(status, 0) + 1
    return dict(sorted(counts.items()))


def build_workspace_briefing(
    workspace, missions, problems, approvals, activity, *, limit=8
):
    """Build a deterministic briefing from already workspace-scoped records."""
    workspace_id = _value(workspace, "id")
    if not workspace_id:
        raise ValueError("A workspace identity is required.")

    missions = list(missions or [])
    problems = list(problems or [])
    approvals = list(approvals or [])
    activity = list(activity or [])
    bounded_limit = max(1, min(int(limit), 20))

    actionable = []
    for problem in problems:
        status = str(_value(problem, "status", "unknown"))
        if status in {"awaiting_approval", "blocked", "failed", "running", "verifying"}:
            actionable.append({
                "id": _value(problem, "id"),
                "title": str(_value(problem, "title", "Untitled task"))[:240],
                "status": status,
                "updated_at": _value(problem, "updated_at"),\n                "recovery": _recovery_plan(_failure_category(_value(problem, "last_error")), status),
            })

    actionable.sort(
        key=lambda item: (item.get("updated_at") or "", item["id"] or ""),
        reverse=True,
    )

    safe_missions = []
    for mission in sorted(
        missions,
        key=lambda item: (_value(item, "updated_at", "") or "", _value(item, "id", "") or ""),
        reverse=True,
    )[:bounded_limit]:
        safe_missions.append({
            "id": _value(mission, "id"),
            "title": str(_value(mission, "title", "Untitled mission"))[:240],
            "status": str(_value(mission, "status", "unknown")),
            "updated_at": _value(mission, "updated_at"),
            "has_error": bool(_value(mission, "last_error")),
            "failure_category": _failure_category(_value(mission, "last_error")),
            "next_action": (
                _recovery_plan(_failure_category(_value(mission, "last_error")), str(_value(mission, "status", "unknown")))
                if _value(mission, "last_error") else (
                    _recovery_plan("unclassified", str(_value(mission, "status", "unknown")))
                    if str(_value(mission, "status", "unknown")) in {"failed", "blocked", "awaiting_approval", "running", "verifying"} else None
                )
            ),
        })

    safe_activity = []
    for event in sorted(
        activity,
        key=lambda item: (_value(item, "created_at", "") or "", _value(item, "id", "") or ""),
        reverse=True,
    )[:bounded_limit]:
        safe_activity.append({
            "id": _value(event, "id"),
            "source": str(_value(event, "source", "activity")),
            "event_type": str(_value(event, "event_type", "activity")),
            "status": _value(event, "to_status"),
            "created_at": _value(event, "created_at"),
        })

    safe_approvals = []
    for approval in approvals[:bounded_limit]:
        safe_approvals.append({
            "id": _value(approval, "id"),
            "type": str(_value(approval, "approval_type", "plugin_runtime")),
            "title": str(
                _value(approval, "task_title", _value(approval, "request_summary", "Approval required"))
            )[:240],
            "risk_level": _value(approval, "risk_level"),
            "created_at": _value(approval, "created_at"),
            "expires_at": _value(approval, "expires_at"),
        })

    mission_counts = _status_counts(missions)
    task_counts = _status_counts(problems)
    verification_events = [
        item for item in activity
        if _value(item, "event_type") == "verification"
    ]
    passed_verifications = sum(
        1 for item in verification_events if _value(item, "to_status") == "passed"
    )
    failed_verifications = sum(
        1 for item in verification_events if _value(item, "to_status") == "failed"
    )

    return {
        "workspace_id": workspace_id,
        "workspace_name": str(_value(workspace, "name", "Workspace")),
        "generated_from": "persisted_workspace_records",
        "summary": {
            "missions_total": len(missions),
            "missions_by_status": mission_counts,
            "tasks_total": len(problems),
            "tasks_by_status": task_counts,
            "pending_approvals": len(approvals),
            "verified_checks": passed_verifications,
            "failed_checks": failed_verifications,
        },
        "attention": actionable[:bounded_limit],
        "pending_approvals": safe_approvals,
        "recent_missions": safe_missions,
        "recent_activity": safe_activity,
        "limitations": [
            "This briefing summarizes persisted records only.",
            "It does not infer revenue, opportunity validity, or external action completion.",
            "Raw prompts, file contents, tool payloads, credentials and execution outputs are excluded.",
        ],
    }
