# Workspace media tools

SovereignOS exposes VLC and FFmpeg as workspace-scoped, least-privilege plugins. They operate only on files under the active workspace's `agent_workspace/<workspace_id>/media` folder.

## VLC playback

- Capability: `media.vlc.open_workspace_video` (medium risk; persisted Agent Collaboration approval).
- Accepts only a workspace-relative `media/<filename>` video path.
- Opens the file with the installed VLC executable; no playlist, remote URL, arbitrary VLC flags or external file path is accepted.
- Reports `opened` only after the visible VLC window belonging to the launched process is verified. Otherwise the launch is pending/failed, never a false success.
- VLC must be discoverable on PATH and the visible-window check is currently Windows-specific.

## FFmpeg conversion

- Capability: `media.ffmpeg.convert_video` (high risk; persisted Agent Collaboration approval).
- Uses one fixed profile: H.264/AAC MP4, 720p, veryfast preset, 10-minute duration ceiling, 512 MB output ceiling, one worker thread.
- Reads only local workspace media. FFmpeg's protocol whitelist is restricted to `file`; remote/network inputs are not accepted.
- Source video is limited to 100 MB. Output is written to a unique temporary file, checked for MP4 signature and SHA-256, then atomically published without overwriting an existing output.
- Original media is never modified. The resulting file is `media/<source>-720p.mp4`.
- No arbitrary command flags, output paths, codecs, shell commands, package installs or network operations are exposed.
- FFmpeg must be on PATH and include the H.264 and AAC encoders; missing encoders or invalid media produce a failed result with bounded diagnostics.

## Workspace UI

The Local Tools inventory routes detected VLC and FFmpeg applications to the matching Agent Collaboration mission. The user selects/identifies a file in the active workspace; the mission uses the corresponding capability and approval policy. Video files appear in the workspace file list but are not exposed as text-readable files.

## Still not integrated

Docker, OBS, VS Code and other detected applications without a trusted adapter remain integration requests, not executable tools. Detection alone never grants permission or claims readiness.
