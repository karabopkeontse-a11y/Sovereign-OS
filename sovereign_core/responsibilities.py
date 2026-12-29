"""Workspace-scoped persistent agent responsibilities and deterministic review.

Responsibilities describe bounded ongoing work. They are records of intent, not
execution grants: scheduling, tool invocation, external communication and
publishing remain behind the existing mission, capability and approval layers.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

STATUSES = {"active", "paused", "completed", "archived"}
MAX_TEXT = 4000


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_text(value, field, limit=MAX_TEXT, required=False):
    text = str(value or "").strip()
    if required and not text:
        raise ValueError(field + " is required.")
    if len(text) > limit:
        raise ValueError(field + " must be no more than " + str(limit) + " characters.")
    return text


def _clean_list(values, field, limit=30, item_limit=240):
    if not isinstance(values, (list, tuple)):
        raise ValueError(field + " must be a list.")
    if len(values) > limit:
        raise ValueError(field + " contains too many entries.")
    result = []
    for item in values:
        text = _clean_text(item, field, item_limit, required=True)
        if text not in result:
            result.append(text)
    return result


class ResponsibilityStore:
    """Durable CRUD for ROCKETS responsibilities, isolated by workspace ID."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path, timeout=15)) as db:
            with db:
                db.execute("""
                    CREATE TABLE IF NOT EXISTS agent_responsibilities (
                        id TEXT PRIMARY KEY,
                        workspace_id TEXT NOT NULL,
                        owner TEXT NOT NULL,
                        agent TEXT NOT NULL,
                        responsibility TEXT NOT NULL,
                        operations_scope TEXT NOT NULL,
                        cadence TEXT NOT NULL,
                        triggers_json TEXT NOT NULL,
                        key_results_json TEXT NOT NULL,
                        engagement TEXT NOT NULL,
                        term_start TEXT NOT NULL,
                        term_end TEXT NOT NULL,
                        status TEXT NOT NULL CHECK(status IN ('active','paused','completed','archived')),
                        allowed_sources_json TEXT NOT NULL,
                        allowed_tools_json TEXT NOT NULL,
                        approval_policy_json TEXT NOT NULL,
                        last_run_at TEXT,
                        next_due_at TEXT,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                """)
                db.execute("""CREATE INDEX IF NOT EXISTS idx_agent_responsibilities_workspace
                              ON agent_responsibilities(workspace_id, status, updated_at)""")
                db.execute("""
                    CREATE TABLE IF NOT EXISTS responsibility_review_decisions (
                        id TEXT PRIMARY KEY,
                        workspace_id TEXT NOT NULL,
                        responsibility_id TEXT NOT NULL,
                        mission_id TEXT NOT NULL,
                        decision TEXT NOT NULL CHECK(decision IN ('accepted','rejected','needs_changes')),
                        note TEXT NOT NULL,
                        decided_by TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        UNIQUE(workspace_id, mission_id)
                    )
                """)
                db.execute("""CREATE INDEX IF NOT EXISTS idx_responsibility_review_decisions_workspace
                              ON responsibility_review_decisions(workspace_id, created_at)""")

    @staticmethod
    def _public(row):
        item = dict(row)
        for field in ("triggers", "key_results", "allowed_sources", "allowed_tools", "approval_policy"):
            item[field] = json.loads(item.pop(field + "_json"))
        return item

    def create(self, workspace_id: str, payload: dict) -> dict:
        if not workspace_id:
            raise ValueError("Workspace is required.")
        if not isinstance(payload, dict):
            raise ValueError("Responsibility data must be an object.")
        owner = _clean_text(payload.get("owner"), "Owner", 120, True)
        agent = _clean_text(payload.get("agent"), "Agent", 120, True)
        responsibility = _clean_text(payload.get("responsibility"), "Responsibility", 1000, True)
        operations_scope = _clean_text(payload.get("operations_scope"), "Operations scope", 3000, True)
        cadence = _clean_text(payload.get("cadence"), "Cadence", 160, True)
        engagement = _clean_text(payload.get("engagement"), "Engagement and escalation", 2000, True)
        term_start = _clean_text(payload.get("term_start") or _now(), "Term start", 80, True)
        term_end = _clean_text(payload.get("term_end"), "Term end", 80, True)
        try:
            start_dt = datetime.fromisoformat(term_start.replace("Z", "+00:00"))
            end_dt = datetime.fromisoformat(term_end.replace("Z", "+00:00"))
            if end_dt <= start_dt:
                raise ValueError("Term end must be later than term start.")
        except (TypeError, ValueError) as exc:
            raise ValueError("Term dates must be valid ISO-8601 timestamps, with term end after term start.") from exc
        triggers = _clean_list(payload.get("triggers", []), "Triggers")
        key_results = _clean_list(payload.get("key_results", []), "Key results")
        if not key_results:
            raise ValueError("At least one measurable key result is required.")
        allowed_sources = _clean_list(payload.get("allowed_sources", []), "Allowed sources")
        allowed_tools = _clean_list(payload.get("allowed_tools", []), "Allowed tools")
        approval_policy = payload.get("approval_policy") or {}
        if not isinstance(approval_policy, dict) or len(approval_policy) > 20:
            raise ValueError("Approval policy must be a small object.")
        # Publishing, external messages, purchases, cloud spend and physical actions
        # are never implicitly approved by a responsibility record.
        policy = {
            "external_communication": "human_approval",
            "publishing": "human_approval",
            "purchases_or_paid_compute": "human_approval",
            "physical_actuation": "human_approval",
            "requested": approval_policy,
        }
        status = str(payload.get("status") or "active").strip().lower()
        if status not in STATUSES:
            raise ValueError("Status must be active, paused, completed or archived.")
        now = _now()
        rid = "resp_" + uuid4().hex
        values = (
            rid, workspace_id, owner, agent, responsibility, operations_scope, cadence,
            json.dumps(triggers), json.dumps(key_results), engagement, term_start, term_end,
            status, json.dumps(allowed_sources), json.dumps(allowed_tools), json.dumps(policy),
            None, None, now, now,
        )
        with closing(sqlite3.connect(self.db_path, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            with db:
                db.execute("""INSERT INTO agent_responsibilities
                    (id,workspace_id,owner,agent,responsibility,operations_scope,cadence,
                     triggers_json,key_results_json,engagement,term_start,term_end,status,
                     allowed_sources_json,allowed_tools_json,approval_policy_json,last_run_at,
                     next_due_at,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", values)
                row = db.execute("SELECT * FROM agent_responsibilities WHERE id=?", (rid,)).fetchone()
                return self._public(row)

    def list_for_workspace(self, workspace_id: str, limit: int = 100) -> list[dict]:
        limit = max(1, min(int(limit), 200))
        with closing(sqlite3.connect(self.db_path, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("""SELECT * FROM agent_responsibilities
                WHERE workspace_id=? ORDER BY updated_at DESC LIMIT ?""",
                (workspace_id, limit)).fetchall()
            return [self._public(row) for row in rows]

    def get(self, workspace_id: str, responsibility_id: str) -> dict | None:
        with closing(sqlite3.connect(self.db_path, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            row = db.execute("""SELECT * FROM agent_responsibilities
                WHERE workspace_id=? AND id=?""", (workspace_id, responsibility_id)).fetchone()
            return self._public(row) if row else None


    def record_review_decision(
        self, workspace_id: str, responsibility_id: str, mission_id: str,
        decision: str, note: str = "", decided_by: str = "authenticated_api_client",
    ) -> dict:
        """Append a human disposition for a completed review; never enqueue execution."""
        decision = str(decision or "").strip().lower()
        if decision not in {"accepted", "rejected", "needs_changes"}:
            raise ValueError("Decision must be accepted, rejected or needs_changes.")
        mission_id = _clean_text(mission_id, "Mission ID", 160, True)
        note = _clean_text(note, "Decision note", 1000)
        decided_by = _clean_text(decided_by, "Decision maker", 120, True)
        with closing(sqlite3.connect(self.db_path, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            with db:
                exists = db.execute(
                    "SELECT 1 FROM agent_responsibilities WHERE workspace_id=? AND id=?",
                    (workspace_id, responsibility_id),
                ).fetchone()
                if not exists:
                    raise KeyError("Responsibility not found in this workspace.")
                previous = db.execute(
                    "SELECT * FROM responsibility_review_decisions WHERE workspace_id=? AND mission_id=?",
                    (workspace_id, mission_id),
                ).fetchone()
                if previous:
                    raise ValueError("A decision has already been recorded for this review.")
                record_id = "rdec_" + uuid4().hex
                stamp = _now()
                db.execute("""
                    INSERT INTO responsibility_review_decisions
                    (id,workspace_id,responsibility_id,mission_id,decision,note,decided_by,created_at)
                    VALUES (?,?,?,?,?,?,?,?)
                """, (record_id, workspace_id, responsibility_id, mission_id,
                      decision, note, decided_by, stamp))
                row = db.execute(
                    "SELECT * FROM responsibility_review_decisions WHERE id=?",
                    (record_id,),
                ).fetchone()
                return dict(row)

    def get_review_decision(self, workspace_id: str, mission_id: str) -> dict | None:
        with closing(sqlite3.connect(self.db_path, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT * FROM responsibility_review_decisions WHERE workspace_id=? AND mission_id=?",
                (workspace_id, mission_id),
            ).fetchone()
            return dict(row) if row else None

    def list_review_decisions(
        self, workspace_id: str, responsibility_id: str | None = None, limit: int = 100
    ) -> list[dict]:
        limit = max(1, min(int(limit), 200))
        with closing(sqlite3.connect(self.db_path, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            if responsibility_id:
                rows = db.execute("""
                    SELECT * FROM responsibility_review_decisions
                    WHERE workspace_id=? AND responsibility_id=?
                    ORDER BY created_at DESC LIMIT ?
                """, (workspace_id, responsibility_id, limit)).fetchall()
            else:
                rows = db.execute("""
                    SELECT * FROM responsibility_review_decisions
                    WHERE workspace_id=?
                    ORDER BY created_at DESC LIMIT ?
                """, (workspace_id, limit)).fetchall()
            return [dict(row) for row in rows]

    def set_status(self, workspace_id: str, responsibility_id: str, status: str) -> dict:
        status = str(status or "").strip().lower()
        if status not in STATUSES:
            raise ValueError("Status must be active, paused, completed or archived.")
        with closing(sqlite3.connect(self.db_path, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            with db:
                cursor = db.execute("""UPDATE agent_responsibilities SET status=?, updated_at=?
                    WHERE workspace_id=? AND id=?""",
                    (status, _now(), workspace_id, responsibility_id))
                if cursor.rowcount != 1:
                    raise KeyError("Responsibility not found in this workspace.")
                row = db.execute("SELECT * FROM agent_responsibilities WHERE workspace_id=? AND id=?",
                                 (workspace_id, responsibility_id)).fetchone()
                return self._public(row)


def _verify_workspace_evidence(item: dict, workspace_root: str | Path | None, allowed_sources: list[str]) -> dict:
    """Resolve only an explicitly allowed workspace file; never fetch network URLs."""
    source = str(item.get("source") or "").strip()
    observation = str(item.get("observation") or "").strip()
    if not source or not observation:
        return {"status": "incomplete", "reason": "A source and observation are required."}
    if not source.startswith("workspace://"):
        return {"status": "unverified", "reason": "Only explicitly permitted workspace files are resolved; external and manual sources are not fetched."}
    if "workspace://" not in allowed_sources:
        return {"status": "unverified", "reason": "Workspace-file evidence is not declared in this responsibility's allowed sources."}
    if workspace_root is None:
        return {"status": "unverified", "reason": "No workspace file resolver was supplied."}
    relative = source[len("workspace://"):]
    if not relative or "\\" in relative or "\x00" in relative:
        return {"status": "unresolved", "reason": "Workspace evidence path is malformed."}
    from pathlib import PurePosixPath
    rel = PurePosixPath(relative)
    if rel.is_absolute() or any(part in {"", ".", ".."} for part in rel.parts):
        return {"status": "unresolved", "reason": "Workspace evidence path escapes its approved scope."}
    root = Path(workspace_root).resolve()
    candidate = root.joinpath(*rel.parts)
    try:
        # Reject symlinks in every path component, then enforce containment again
        # after resolution to protect against traversal and symlink escapes.
        current = root
        for part in rel.parts:
            current = current / part
            if current.is_symlink():
                return {"status": "unresolved", "reason": "Symbolic-link evidence paths are not accepted."}
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(root)
        if not resolved.is_file() or resolved.stat().st_size > 1_048_576:
            return {"status": "unresolved", "reason": "Evidence must be a regular file no larger than 1 MiB."}
        content = resolved.read_text(encoding="utf-8")
    except (OSError, UnicodeError, ValueError):
        return {"status": "unresolved", "reason": "The workspace evidence file could not be safely resolved as UTF-8 text."}
    matched = observation.casefold() in content.casefold()
    return {
        "status": "matched" if matched else "unverified",
        "reason": "The stated observation appears verbatim in the resolved workspace file." if matched else "The stated observation was not found verbatim in the resolved workspace file.",
        "source": source,
        "file_size": len(content.encode("utf-8")),
    }


def review_responsibility(
    responsibility: dict, evidence: list[dict] | None = None,
    workspace_root: str | Path | None = None,
) -> dict:
    """Bounded deterministic evidence check; no model, network or task execution."""
    evidence = evidence or []
    if not isinstance(evidence, list) or len(evidence) > 50:
        raise ValueError("Evidence must be a list of no more than 50 items.")
    findings = []
    if not responsibility.get("responsibility"):
        findings.append({"severity": "blocker", "code": "missing_responsibility", "message": "A clear responsibility is required."})
    if not responsibility.get("operations_scope"):
        findings.append({"severity": "blocker", "code": "missing_scope", "message": "Allowed operations and boundaries must be explicit."})
    if not responsibility.get("cadence") and not responsibility.get("triggers"):
        findings.append({"severity": "blocker", "code": "missing_cadence", "message": "Define a cadence or explicit trigger."})
    if not responsibility.get("key_results"):
        findings.append({"severity": "blocker", "code": "missing_key_results", "message": "At least one measurable key result is required."})
    if not responsibility.get("engagement"):
        findings.append({"severity": "blocker", "code": "missing_escalation", "message": "Define when and how the agent escalates."})
    if not responsibility.get("term_end"):
        findings.append({"severity": "blocker", "code": "missing_term", "message": "Set a finite review or expiry date."})
    policy = responsibility.get("approval_policy") or {}
    for key in ("external_communication", "publishing", "purchases_or_paid_compute", "physical_actuation"):
        if policy.get(key) != "human_approval":
            findings.append({"severity": "blocker", "code": "unsafe_approval_policy", "message": key + " must require human approval."})
    checks = []
    if not evidence:
        findings.append({"severity": "warning", "code": "no_evidence", "message": "No outcome evidence has been attached yet."})
    else:
        for index, item in enumerate(evidence):
            if not isinstance(item, dict):
                item = {}
            check = _verify_workspace_evidence(
                item, workspace_root, responsibility.get("allowed_sources") or []
            )
            checks.append(check)
            if check["status"] != "matched":
                findings.append({
                    "severity": "warning", "code": "evidence_" + check["status"],
                    "message": "Evidence item " + str(index + 1) + ": " + check["reason"],
                })
    blockers = sum(1 for item in findings if item["severity"] == "blocker")
    warnings = sum(1 for item in findings if item["severity"] == "warning")
    return {
        "status": "blocked" if blockers else (("needs_evidence" if warnings else "ready_for_human_review")),
        "blockers": blockers, "warnings": warnings, "findings": findings,
        "evidence_count": len(evidence), "evidence_checks": checks,
        "verified_evidence_count": sum(1 for item in checks if item["status"] == "matched"),
        "reviewer": "sovereign_deterministic_evidence_check",
        "review_cycles": 1, "max_review_cycles": 1,
        "execution_authorized": False,
        "note": "Workspace evidence is checked for safe resolution and exact observation text only. This does not authenticate authorship or truth, fetch external sources, grant permissions or authorize execution.",
    }

def responsibility_review_executor(db_path):
    """Build a mission executor that reviews responsibility metadata only.

    It does not invoke an agent, read external sources, or execute declared tools.
    """
    def execute(job, context):
        from .worker import MissionExecutionError

        payload = job.get("payload")
        if not isinstance(payload, dict) or payload.get("kind") != "responsibility_due_review":
            raise MissionExecutionError(
                "Unsupported responsibility mission payload.", retryable=False
            )
        responsibility_id = payload.get("responsibility_id")
        if payload.get("review_only") is not True:
            raise MissionExecutionError(
                "Responsibility mission is not marked as review-only.", retryable=False
            )
        if not isinstance(responsibility_id, str) or not responsibility_id.strip():
            raise MissionExecutionError(
                "Responsibility mission is missing its responsibility ID.", retryable=False
            )
        context.check_cancelled()
        item = ResponsibilityStore(db_path).get(
            context.workspace_id, responsibility_id.strip()
        )
        if item is None:
            raise MissionExecutionError(
                "Responsibility no longer exists in this workspace.", retryable=False
            )
        if item.get("status") != "active":
            return {
                "kind": "responsibility_due_review",
                "responsibility_id": responsibility_id,
                "review_status": "skipped",
                "reason": "Responsibility is not active.",
                "execution_authorized": False,
            }
        current = datetime.now(timezone.utc)
        try:
            term_start = datetime.fromisoformat(
                item["term_start"].replace("Z", "+00:00")
            )
            term_end = datetime.fromisoformat(
                item["term_end"].replace("Z", "+00:00")
            )
        except (KeyError, TypeError, ValueError):
            raise MissionExecutionError(
                "Responsibility has invalid term dates; human correction required.",
                retryable=False,
            )
        if term_start.tzinfo is None:
            term_start = term_start.replace(tzinfo=timezone.utc)
        if term_end.tzinfo is None:
            term_end = term_end.replace(tzinfo=timezone.utc)
        if current < term_start.astimezone(timezone.utc):
            return {
                "kind": "responsibility_due_review",
                "responsibility_id": responsibility_id,
                "review_status": "skipped",
                "reason": "Responsibility term has not started.",
                "execution_authorized": False,
            }
        if current > term_end.astimezone(timezone.utc):
            return {
                "kind": "responsibility_due_review",
                "responsibility_id": responsibility_id,
                "review_status": "skipped",
                "reason": "Responsibility term has expired.",
                "execution_authorized": False,
            }
        context.check_cancelled()
        from .agent_tools import workspace_root as resolve_workspace_root
        evidence = payload.get("evidence") or []
        review = review_responsibility(
            item, evidence,
            workspace_root=resolve_workspace_root(db_path, context.workspace_id)
        )
        return {
            "kind": "responsibility_due_review",
            "responsibility_id": responsibility_id,
            "trigger": payload.get("trigger"),
            "event_id": payload.get("event_id"),
            "review": review,
            "review_status": review["status"],
            "next_action": "human_review",
            "execution_authorized": False,
        }

    return execute

