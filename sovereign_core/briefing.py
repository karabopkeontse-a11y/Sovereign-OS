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


def _failure_next_action(category):
    if category in {"TimeoutError", "ConnectionError"}:
        return "Check model/provider health, then resume the saved mission."
    if category in {"PermissionError"}:
        return "Review workspace permissions and approvals before retrying."
    if category in {"FileNotFoundError"}:
        return "Check the referenced workspace file, then resume the saved mission."
    if category in {"unclassified", None}:
        return "Inspect the saved mission timeline for the failure event before retrying."
    return "Inspect the saved mission timeline, correct the reported cause, then resume."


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
        if status in {"new", "planned", "awaiting_approval", "blocked", "failed", "running", "verifying"}:
            priority = str(_value(problem, "priority", "normal") or "normal").lower()
            if priority not in {"high", "normal", "low"}:
                priority = "normal"
            actionable.append({
                "id": _value(problem, "id"),
                "title": str(_value(problem, "title", "Untitled task"))[:240],
                "status": status,
                "priority": priority,
                "updated_at": _value(problem, "updated_at"),
            })

    priority_order = {"high": 0, "normal": 1, "low": 2}
    status_order = {
        "awaiting_approval": 0, "blocked": 1, "failed": 2,
        "running": 3, "verifying": 4, "new": 5, "planned": 6,
    }
    actionable.sort(
        key=lambda item: (
            priority_order.get(item["priority"], 1),
            status_order.get(item["status"], 9),
            item.get("updated_at") or "",
            item["id"] or "",
        ),
        reverse=False,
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
                _failure_next_action(_failure_category(_value(mission, "last_error")))
                if _value(mission, "last_error") else None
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
