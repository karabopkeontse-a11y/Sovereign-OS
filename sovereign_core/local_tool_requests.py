"""Workspace-scoped requests to review integrations for discovered local apps.

Requests are durable intent records only. They never import code, launch programs,
create plugin registrations, or grant workspace permissions.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class LocalToolIntegrationRequests:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path, timeout=15)) as db:
            with db:
                db.execute("""
                    CREATE TABLE IF NOT EXISTS local_tool_integration_requests (
                        id TEXT PRIMARY KEY,
                        workspace_id TEXT NOT NULL,
                        candidate_id TEXT NOT NULL,
                        candidate_name TEXT NOT NULL,
                        requested_workflow TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'pending_review'
                            CHECK(status IN ('pending_review','adapter_available','declined')),
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                """)
                db.execute("""
                    CREATE INDEX IF NOT EXISTS idx_local_tool_requests_workspace
                    ON local_tool_integration_requests(workspace_id, created_at)
                """)

    def create(self, *, workspace_id: str, candidate_id: str,
               candidate_name: str, requested_workflow: str) -> dict:
        workflow = str(requested_workflow).strip()
        if not workflow or len(workflow) < 10 or len(workflow) > 2000:
            raise ValueError("Describe the requested workflow in 10 to 2000 characters.")
        if not workspace_id or not candidate_id or not candidate_name:
            raise ValueError("Workspace and discovered application details are required.")
        now = _now()
        with closing(sqlite3.connect(self.db_path, timeout=15)) as db:
            with db:
                db.row_factory = sqlite3.Row
                row = db.execute("""
                    SELECT * FROM local_tool_integration_requests
                    WHERE workspace_id=? AND candidate_id=? AND requested_workflow=?
                      AND status='pending_review'
                    ORDER BY created_at DESC LIMIT 1
                """, (workspace_id, candidate_id, workflow)).fetchone()
                if row is None:
                    request_id = "ltr_" + uuid4().hex
                    db.execute("""
                        INSERT INTO local_tool_integration_requests
                        (id,workspace_id,candidate_id,candidate_name,requested_workflow,
                         status,created_at,updated_at)
                        VALUES (?,?,?,?,?,'pending_review',?,?)
                    """, (request_id, workspace_id, candidate_id, candidate_name[:160],
                          workflow, now, now))
                    row = db.execute(
                        "SELECT * FROM local_tool_integration_requests WHERE id=?",
                        (request_id,),
                    ).fetchone()
                result = self._public(row)
        return result

    def list_for_workspace(self, workspace_id: str) -> list[dict]:
        with closing(sqlite3.connect(self.db_path, timeout=15)) as db:
            with db:
                db.row_factory = sqlite3.Row
                rows = db.execute("""
                    SELECT * FROM local_tool_integration_requests
                    WHERE workspace_id=? ORDER BY created_at DESC LIMIT 100
                """, (workspace_id,)).fetchall()
                result = [self._public(row) for row in rows]
        return result

    @staticmethod
    def _public(row: sqlite3.Row) -> dict:
        return {key: row[key] for key in (
            "id", "candidate_id", "candidate_name", "requested_workflow",
            "status", "created_at", "updated_at",
        )}
