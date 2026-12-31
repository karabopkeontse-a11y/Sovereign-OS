"""Authenticated workspace-scoped Film Library API routes."""
from __future__ import annotations
from pathlib import Path
from fastapi import Depends, HTTPException, Query, Header
import secrets
from pydantic import BaseModel, Field
from .film_library import FilmLibrary, FilmLibraryError
from .agent_tools import workspace_root

class RegisterFilmProject(BaseModel):
    relative_path: str = Field(min_length=1, max_length=500)
    label: str | None = Field(default=None, max_length=100)

class RegisterExternalFilmProject(BaseModel):
    selected_path: str = Field(min_length=1, max_length=2048)
    label: str | None = Field(default=None, max_length=100)

def attach_film_library_routes(app, state, authorize, desktop_bridge_token=None):
    def library_for(workspace_id):
        try:
            workspace = state.workspaces.get_workspace(workspace_id)
        except ValueError:
            raise HTTPException(404, "Workspace not found")
        root = Path(workspace_root(state.db_path, workspace.id)).resolve()
        private_dir = root / "film_library"
        private_dir.mkdir(parents=True, exist_ok=True)
        db_path = private_dir / "catalogue.sqlite3"
        return workspace, root, FilmLibrary(db_path)

    def project_path(workspace_root_path, relative_path):
        candidate = Path(relative_path)
        if candidate.is_absolute() or not candidate.parts or any(part in {"..", "."} for part in candidate.parts):
            raise HTTPException(400, "Choose a folder using a relative path inside this workspace.")
        current = workspace_root_path
        for part in candidate.parts:
            current = current / part
            if FilmLibrary._is_reparse_point(current):
                raise HTTPException(400, "Symbolic links, junctions and Windows reparse points are not allowed in Film Library project paths.")
        try:
            resolved = current.resolve(strict=True)
            resolved.relative_to(workspace_root_path)
        except (OSError, ValueError):
            raise HTTPException(400, "The selected folder must exist inside this workspace.")
        if not resolved.is_dir():
            raise HTTPException(400, "The selected project path is not a folder.")
        return resolved

    @app.get("/api/v1/workspaces/{workspace_id}/film-library/projects", dependencies=[Depends(authorize)])
    def film_library_projects(workspace_id: str):
        _, _, library = library_for(workspace_id)
        return {"projects": library.roots()}

    @app.post("/api/v1/workspaces/{workspace_id}/film-library/projects", dependencies=[Depends(authorize)])
    def register_film_project(workspace_id: str, payload: RegisterFilmProject):
        _, root, library = library_for(workspace_id)
        path = project_path(root, payload.relative_path)
        try:
            project = library.add_root(path, payload.label)
            return {"project": project, "summary": library.summary(project["id"])}
        except (FilmLibraryError, OSError) as exc:
            raise HTTPException(400, str(exc))

    if desktop_bridge_token:
        @app.post(
            "/api/v1/workspaces/{workspace_id}/film-library/projects/approved-external",
            dependencies=[Depends(authorize)],
        )
        def register_approved_external_film_project(
            workspace_id: str,
            payload: RegisterExternalFilmProject,
            x_sovereign_desktop_bridge: str | None = Header(default=None),
        ):
            # This route is deliberately unavailable in ordinary API deployments.
            # Only the in-process native desktop bridge receives this short-lived
            # process capability; browser callers never receive it.
            if not desktop_bridge_token or not x_sovereign_desktop_bridge or not secrets.compare_digest(
                x_sovereign_desktop_bridge, desktop_bridge_token
            ):
                raise HTTPException(403, "External folders can only be approved through the native desktop picker.")
            _, _, library = library_for(workspace_id)
            try:
                # Canonicalise and reject reparse points in every ancestor before
                # recording the root. The normal API never accepts absolute paths.
                selected = FilmLibrary._valid_root(payload.selected_path)
                project = library.add_root(selected, payload.label)
                return {
                    "project": project,
                    "summary": library.summary(project["id"]),
                    "approval": "native_desktop_picker",
                    "source_files_changed": False,
                }
            except (FilmLibraryError, OSError) as exc:
                raise HTTPException(400, str(exc))
    
        @app.post("/api/v1/workspaces/{workspace_id}/film-library/projects/{project_id}/scan", dependencies=[Depends(authorize)])
    def scan_film_project(workspace_id: str, project_id: str, hash_files: bool = True):
        _, _, library = library_for(workspace_id)
        if not any(item["id"] == project_id for item in library.roots()):
            raise HTTPException(404, "Film project not found in this workspace.")
        try:
            result = library.scan(project_id, hash_files=hash_files)
            return {"scan": result, "summary": library.summary(project_id)}
        except (FilmLibraryError, OSError) as exc:
            raise HTTPException(400, str(exc))

    @app.get("/api/v1/workspaces/{workspace_id}/film-library/projects/{project_id}/assets", dependencies=[Depends(authorize)])
    def list_film_assets(workspace_id: str, project_id: str, q: str = Query(default="", max_length=200), limit: int = Query(default=200, ge=1, le=500)):
        _, _, library = library_for(workspace_id)
        if not any(item["id"] == project_id for item in library.roots()):
            raise HTTPException(404, "Film project not found in this workspace.")
        return {"assets": library.list_assets(project_id, q, limit)}

    @app.get("/api/v1/workspaces/{workspace_id}/film-library/projects/{project_id}/summary", dependencies=[Depends(authorize)])
    def film_library_summary(workspace_id: str, project_id: str):
        _, _, library = library_for(workspace_id)
        if not any(item["id"] == project_id for item in library.roots()):
            raise HTTPException(404, "Film project not found in this workspace.")
        return {"summary": library.summary(project_id)}

    @app.get("/api/v1/workspaces/{workspace_id}/film-library/projects/{project_id}/duplicates", dependencies=[Depends(authorize)])
    def film_library_duplicates(workspace_id: str, project_id: str):
        _, _, library = library_for(workspace_id)
        if not any(item["id"] == project_id for item in library.roots()):
            raise HTTPException(404, "Film project not found in this workspace.")
        return {"duplicate_groups": library.duplicate_groups(project_id)}

    @app.delete("/api/v1/workspaces/{workspace_id}/film-library/projects/{project_id}", dependencies=[Depends(authorize)])
    def revoke_film_project(workspace_id: str, project_id: str):
        _, _, library = library_for(workspace_id)
        if not any(item["id"] == project_id for item in library.roots()):
            raise HTTPException(404, "Film project not found in this workspace.")
        if not library.remove_root(project_id):
            raise HTTPException(404, "Film project not found in this workspace.")
        return {"revoked": True, "project_id": project_id, "source_files_changed": False}
