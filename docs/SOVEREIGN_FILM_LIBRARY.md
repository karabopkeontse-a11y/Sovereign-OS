# SovereignOS Film Library — local-first production asset catalogue

## Purpose
A workspace-scoped library for animation and film projects, beginning with
*Mmutla Matshwara Tsela!* It catalogues scripts, scene files, character
references, storyboards, audio, video, subtitles, project files and exports.

## Efficiency model
- Index the existing folder in place; never duplicate or move the source project.
- SQLite stores metadata only: relative path, type, size, modification time and optional SHA-256.
- Incremental scans skip unchanged files using size and modification time.
- Changed/new files are hashed as a stream in 1 MiB chunks.
- Duplicate detection reports byte-identical files; it never deletes them.
- Scans are explicit and scoped to one registered project.
- Cache, build and hidden directories are excluded.
- No media upload, cloud inference or background indexing.

## Suggested collections
Project overview; story/script versions; character and visual references;
scenes and storyboards; voice/dialogue/music/sound; animation/renders/edit
timelines; subtitles and language versions; final masters/trailers/delivery;
rights and release clearances.

## Current implementation
- SQLite metadata catalogue with incremental scanning, search, SHA-256 checksums,
  duplicate reporting and project summaries.
- Authenticated FastAPI routes for project registration, scanning, asset search,
  summaries and duplicate reports.
- Workspace-scoped catalogue database and project-ID checks.
- Read-only index-in-place design; symlinks are rejected and no media mutation
  or cloud processing is performed.
- Unit tests cover indexing, unchanged-file skips, search, duplicate detection,
  ignored caches and checksum upgrades.

## Known integration limitation
The current API accepts project folders only when they are inside the selected
SovereignOS workspace root. The existing Matshwaratsela source folder
(`C:\film`) is outside that root, so the present implementation cannot yet
index it in place. Do not copy the source merely to work around this restriction.

Issue #146 tracks an explicit, user-approved external-root registration design:
trusted folder selection, persisted workspace allowlisting, canonical-path and
reparse-point checks, revocation and Windows acceptance tests.

## Native desktop approval flow

The installed PyWebView desktop now exposes a native-only folder selection method. It opens the operating-system folder picker, asks the user to confirm the selected folder and target workspace, then registers the canonical path through a process-private bridge capability. The bridge token is generated for that desktop process, is not sent to the web client, and the external-registration API route is not mounted unless the desktop runtime supplies that capability. The ordinary workspace API continues to reject absolute paths.

The desktop Film Library view lists workspace-approved roots, supports explicit metadata scans, displays indexed asset metadata, and supports revocation. The native folder picker is unavailable in ordinary browser/PWA mode. The server revalidates the selected canonical path and rejects symbolic links and Windows reparse points in its ancestors. Revocation removes catalogue records only; it never deletes the source folder.

This is a trusted desktop selection and approval boundary, not a claim that the picker itself has been tested against the user's physical Windows machine. Windows acceptance must still verify the PyWebView dialog, process bridge, ACL/path behaviour and source timestamps on the target device.

## Not yet available
- Safe open/reveal actions remain future work.
- Native folder picker and approved external-root registration are implemented in the desktop branch but still require installed Windows acceptance.
- Backup/export and restore verification.
- Windows laptop acceptance using the actual Matshwaratsela folder.

The catalogue engine and API are a development foundation, not a delivered
production feature.

## Safety boundaries
The first version is an index, not a media editor or cloud drive. It must never
move, rename, delete, upload or modify source assets. Symlinks and Windows
reparse-point escapes must be rejected. Workspace scope must be derived and
enforced server-side; caller-supplied workspace or role labels are not
authorisation. Real stories, recordings, identities, consent records and media
must never enter the public Git repository or be sent to external AI without
purpose-specific permission.

## Integration gates
1. Complete trusted external-root registration and revocation (issue #146).
2. Add a compact Film Library UI with project switcher, categories, search,
   scan progress, duplicate review and storage summary.
3. Add safe open/reveal actions; no delete/move actions in the first UI.
4. Add backup/export and restore verification.
5. Acceptance-test using the actual Matshwaratsela folder on Windows, confirming
   source files are never copied, moved or overwritten and unchanged assets are
   not repeatedly hashed.
