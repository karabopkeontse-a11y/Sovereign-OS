# SovereignOS Games Centre

The Games Centre installs and launches offline web-game builds inside the SovereignOS web/desktop client. The current package format is `.sogame.zip`; it is deliberately separate from native Windows installers.

## Runtime model

- Game packages are static web assets (HTML, JavaScript, CSS, images, audio and WebAssembly).
- The API verifies a package before extracting it into the existing workspace:
  `sovereign_workspace/games/<game_id>/<version>/`.
- Each installed game is served from a dedicated loopback origin on `127.0.0.1`. Its port is stored in the local game registry so browser-origin save data remains stable across normal restarts.
- The Games Centre embeds the local game in a sandboxed iframe. The game origin cannot read the SovereignOS API token or workspace-origin browser storage.
- The local server has a restrictive offline Content Security Policy, denies directory listing, denies access outside its install root, and disables camera, microphone, geolocation, USB, serial, Bluetooth and display-capture permissions.
- No native executable or package script is executed by the installer. The game runs only as browser content in the WebView/browser.

## Package contract

A package must contain:

- `game.manifest.json` at the ZIP root.
- The declared HTML entrypoint.
- An `assets` array listing every other packaged file exactly once, with a SHA-256 digest for each file.

Required manifest fields:

| Field | Requirement |
| --- | --- |
| `manifest_version` | Integer `1` |
| `game_id` | Stable lowercase ID: letters, numbers, dot, underscore or hyphen |
| `name` | Non-empty display name, at most 80 characters |
| `version` | Semantic version, e.g. `1.0.0` |
| `platforms` | Must include `web` |
| `entrypoint` | Relative HTML file included in the package |
| `permissions` | Empty; packages cannot request system permissions |
| `network` | `{"mode":"offline_only","hosts":[]}` |
| `assets` | Exact inventory of packaged files and their 64-character lowercase SHA-256 hashes |

Optional descriptive fields include `description`, `category`, `engine`, `minimum_hardware`, `graphics_profiles`, `input` and `licence`.

The installer rejects path traversal, absolute/drive-qualified paths, symbolic links, duplicate paths, encrypted ZIP entries, Windows-reserved names, mismatched asset inventories, incorrect hashes and packages exceeding 256 MB compressed, 512 MB unpacked, 2,000 files or a 2 MB manifest.

SHA-256 confirms that package files match the manifest; it does **not** prove who published the package. Install only packages from trusted sources. Current game builds are internal evaluation builds, not approved for commercial redistribution.

## API

All endpoints require the SovereignOS bearer token.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/api/v1/games` | List installed games and availability |
| POST | `/api/v1/games/install` | Upload raw ZIP bytes with `X-File-Name: <name>.sogame.zip` |
| POST | `/api/v1/games/{game_id}/launch` | Start or reopen the isolated local server |
| POST | `/api/v1/games/{game_id}/stop` | Stop the local game server |

The API stores its registry at `sovereign_workspace/games/registry.json`. Installing a new version updates the active version record without deleting older version folders. Normal application shutdown stops active game servers; installed packages and browser-origin save data are not removed.

## Build and test

The game repository contains the package builder and the four independent source projects:

- [Sovereign-PC-Games](https://github.com/karabopkeontse-a11y/Sovereign-PC-Games)
- `tools/package_so_games.py` creates the two current SovereignOS evaluation packages.
- The SO API regression suite tests authentication, package integrity, traversal rejection, offline policy, launch, static asset serving and clean stop.

The Games Centre currently targets the Windows desktop WebView/browser and the SovereignOS web client. A future native game package format would require a separate, explicit execution and permission model; do not add native execution to this package manager.
