"""Deterministic, model-free planning fallback for bounded workspace tasks.

This module deliberately does not interpret arbitrary instructions as executable
commands. It creates a small, reviewable plan from fixed templates and only
attaches a registered read-only workspace tool when workspace inspection is
clearly relevant.
"""
from __future__ import annotations

import re

MAX_PLAN_STEPS = 4
MAX_GOAL_CHARS = 4000


def build_deterministic_plan(goal: str, workspace_name: str):
    """Return the same bounded plan for the same goal/workspace, without inference.

    The returned tuple matches the API planner contract:
    (title, description, actions, clarifying_questions).
    Each action is (action, permission, tool_name, arguments, verification).
    No write, delete, launch, network, mailbox, or cloud action is generated.
    """
    if not isinstance(goal, str):
        raise ValueError("Goal must be text.")
    normalized_goal = " ".join(goal.split())
    if len(normalized_goal) < 10 or len(normalized_goal) > MAX_GOAL_CHARS:
        raise ValueError("Goal must contain 10 to 4000 characters.")
    workspace = " ".join(str(workspace_name or "active workspace").split())[:80]
    if not workspace:
        workspace = "active workspace"

    first_sentence = re.split(r"(?<=[.!?])\s+", normalized_goal, maxsplit=1)[0]
    title_seed = first_sentence[:96].rstrip(" .,:;")
    title = ("Plan: " + title_seed)[:120]
    description = (
        "Deterministic offline plan for the requested outcome in the "
        + workspace
        + " workspace. This plan uses fixed, bounded steps; it does not "
        "infer permission for consequential actions or contact external services. "
        "Any action that changes files or affects another system requires a separate "
        "explicitly approved plan."
    )[:2000]

    actions = []
    workspace_terms = (
        "workspace", "file", "folder", "document", "note", "directory",
        "inventory", "local", "artifact", "project",
    )
    if any(term in normalized_goal.casefold() for term in workspace_terms):
        # Put the one registered, read-only operation first so the safe runner
        # can execute it without crossing an unregistered-step boundary.
        actions.append(
            (
                "Inspect the active workspace's scoped file inventory",
                "read_only",
                "workspace.list_files",
                {},
                "The registered workspace file tool returns an inventory confined to this workspace.",
            )
        )

    actions.extend(
        [
            (
                "Review the requested outcome and record its explicit constraints",
                "read_only",
                None,
                {},
                "The task brief and its stated boundaries are visible in the saved task.",
            ),
            (
                "Review bounded work items and identify any required human decisions",
                "read_only",
                None,
                {},
                "The task contains only the steps saved in this plan; no unapproved action is implied.",
            ),
            (
                "Verify completion evidence against the original goal and report any remaining blockers",
                "read_only",
                None,
                {},
                "Completion is reported only when the required evidence is present; otherwise the task remains incomplete.",
            ),
        ]
    )

    return title, description, actions[:MAX_PLAN_STEPS], []
