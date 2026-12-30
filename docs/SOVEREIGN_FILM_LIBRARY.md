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

## Safety boundaries
The first version is an index, not a media editor or cloud drive. It never
moves, renames, deletes, uploads or modifies source assets. Symlinks are
skipped. The authenticated SovereignOS API must derive workspace scope from
the signed-in session and validate roots against that workspace. Real stories,
recordings, identities, consent records and media must never enter the public
Git repository or be sent to external AI without purpose-specific permission.

## Current status
The catalogue engine is implemented in sovereign_core/film_library.py with
incremental scanning, search, checksums, duplicate reporting and summaries.
It is not yet wired into the FastAPI API or web UI and has not been tested on
the user's Windows laptop. It is not yet available in the installed app.

## Integration gates
1. Add authenticated API routes, deriving workspace scope server-side.
2. Add a compact Film Library UI with project switcher, categories, search,
   scan progress, duplicate review and storage summary.
3. Add safe open/reveal actions; no delete/move actions in the first UI.
4. Add backup/export and restore verification.
5. Acceptance-test using the actual MPV folder on Windows, confirming source
   files are never copied, moved or overwritten and unchanged assets are not
   repeatedly hashed.
