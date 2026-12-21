"""Provider-neutral workspace and memory service for SovereignOS clients.

Desktop, web and mobile clients should call this service rather than implement
separate memory rules. The caller must retain the selected workspace ID in its
own authenticated/client session; never trust a workspace ID supplied by an LLM.
"""
from __future__ import annotations

from .memory import MemoryRecord, MemoryRevision, MemoryStore
from .models import Workspace
from .store import TaskStore


class WorkspaceService:
    """A small application service shared by Windows, web and mobile adapters."""

    DEFAULT_WORKSPACES = (
        ("General", "Project-neutral personal assistant context and everyday work."),
        ("Nikolai Creative Studio", "Creative briefs, brand systems, campaign strategy and production."),
        ("Yard Truths", "Public-interest editorial investigations, source verification and publishing."),
        ("SmartFlow BW", "Thothi customer experience, support triage and business workflow intelligence."),
        ("Opportunity Finder", "Business opportunity discovery, feasibility validation and evidence-backed decisions."),
        ("Social Lead Hunter", "Public business prospect research, lead qualification and human-reviewed outreach."),
        ("Hustle Pack BW", "Business validation, offers, launch operations and marketing resources."),
        ("SovereignOS", "SovereignOS core platform, architecture and engineering."),
    )

    def __init__(self, db_path):
        self.tasks = TaskStore(db_path)
        self.memory = MemoryStore(db_path)

    def list_workspaces(self) -> list[Workspace]:
        return self.tasks.list_workspaces()

    def select_options(self) -> dict[str, str]:
        """Return NiceGUI select options as value -> display label."""
        return {workspace.id: workspace.name for workspace in self.list_workspaces()}

    def get_workspace(self, workspace_id: str) -> Workspace:
        item = self.tasks.get_workspace((workspace_id or "").strip())
        if item is None:
            raise ValueError("Workspace does not exist or is not available to this local store.")
        return item

    def create_workspace(self, name: str, purpose: str = "") -> Workspace:
        name = (name or "").strip()
        if not name:
            raise ValueError("Workspace name is required.")
        existing = next((w for w in self.tasks.list_workspaces(include_archived=True)
                         if w.name.casefold() == name.casefold()), None)
        if existing:
            if self.tasks.is_workspace_archived(existing.id):
                raise ValueError("A workspace with this name is in recovery. Restore it before creating another.")
            return existing
        try:
            return self.tasks.create_workspace(name, (purpose or "").strip())
        except Exception:
            # A second client may have created the same unique name concurrently.
            existing = next((w for w in self.tasks.list_workspaces(include_archived=True)
                             if w.name.casefold() == name.casefold()), None)
            if existing:
                if self.tasks.is_workspace_archived(existing.id):
                    raise ValueError("A workspace with this name is in recovery. Restore it before creating another.")
                return existing
            raise

    def list_archived_workspaces(self) -> list[Workspace]:
        return self.tasks.list_archived_workspaces()

    def archive_workspace(self, workspace_id: str) -> Workspace:
        return self.tasks.archive_workspace(self._scope(workspace_id))

    def restore_workspace(self, workspace_id: str) -> Workspace:
        return self.tasks.restore_workspace(workspace_id)

    def ensure_default_workspaces(self) -> list[Workspace]:
        # Seed a fresh database once. Never repopulate missing defaults when a
        # user already has workspaces; defaults are starting points, not fixed
        # system workspaces that reappear after the user customizes their set.
        existing = self.list_workspaces()
        if existing:
            return existing
        for name, purpose in self.DEFAULT_WORKSPACES:
            self.create_workspace(name, purpose)
        return self.list_workspaces()

    def _scope(self, workspace_id: str) -> str:
        return self.get_workspace(workspace_id).id

    def remember(self, workspace_id: str, content: str, *, kind: str = "fact",
                 source: str = "user", confidence: float = 1.0,
                 verified: bool = False) -> MemoryRecord:
        return self.memory.remember(self._scope(workspace_id), content, kind,
                                    source, confidence, verified)

    def search(self, workspace_id: str, query: str, *, limit: int = 10,
               verified_only: bool = False) -> list[MemoryRecord]:
        return self.memory.search(self._scope(workspace_id), query, limit, verified_only)

    def list_memories(self, workspace_id: str, *, include_inactive: bool = False) -> list[MemoryRecord]:
        return self.memory.list_memories(self._scope(workspace_id), include_inactive)

    def correct(self, workspace_id: str, memory_id: str, content: str, *,
                source: str = "user correction", confidence: float = 1.0) -> MemoryRecord:
        current = self.memory.get(memory_id)
        if current is None or current.workspace_id != self._scope(workspace_id):
            raise ValueError("Memory does not belong to the selected workspace.")
        return self.memory.supersede(memory_id, content, source, confidence, verified=False)

    def history(self, workspace_id: str, memory_id: str) -> list[MemoryRevision]:
        current = self.memory.get(memory_id)
        if current is None or current.workspace_id != self._scope(workspace_id):
            raise ValueError("Memory does not belong to the selected workspace.")
        return self.memory.history(memory_id)

    def forget(self, workspace_id: str, memory_id: str) -> bool:
        current = self.memory.get(memory_id)
        if current is None:
            return False
        if current.workspace_id != self._scope(workspace_id):
            raise ValueError("Memory does not belong to the selected workspace.")
        return self.memory.delete(memory_id)


    def verify(self, workspace_id: str, memory_id: str) -> MemoryRecord:
        current = self.memory.get(memory_id)
        if current is None or current.workspace_id != self._scope(workspace_id):
            raise ValueError("Memory does not belong to the selected workspace.")
        return self.memory.revise(
            memory_id, current.content, source="user verified in workspace memory panel",
            verified=True,
        )

    def export_json(self, workspace_id: str) -> str:
        return self.memory.export_json(self._scope(workspace_id))
