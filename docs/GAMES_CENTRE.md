# SovereignOS Games Centre

The Games Centre provides a controlled path for installing and playing offline web-game builds in the SovereignOS web client and Windows WebView2 desktop client. It is a static web-game runtime, not a native executable launcher.

## Trust and import flow

Every import requires two files produced together by the game packager:

1. A `.sogame.zip` archive containing `game.manifest.json` and the declared assets.
2. A detached `.receipt.json` file that binds the game ID, version, manifest SHA-256, archive SHA-256 and package size.

The flow is deliberately two-stage:

1. **Inspect** — `POST /api/v1/games/inspect` verifies the detached receipt, archive structure, manifest schema, exact asset inventory and SHA-256 digests. Inspection does not extract or execute anything.
2. **Approve** — the UI shows the package identity, engine, platforms, verified asset count and signature status. Current evaluation packages are unsigned, so the user must explicitly confirm internal evaluation on this device.
3. **Install** — `POST /api/v1/games/install` re-inspects the uploaded bytes, checks that they have not changed, enforces offline-only/no-permission policy, then extracts only static web assets into an application-owned game directory.
4. **Launch** — the installed manifest, detached receipt and every installed asset are re-verified before a local server starts.

The current package inspector does not establish publisher identity or distribution rights. SHA-256 proves that bytes match the receipt; it is not a publisher signature. Unsigned builds remain marked `review_required` after the user approves local internal testing. Do not treat that approval as permission for commercial or public distribution.

## Runtime isolation

- Default install root: `sovereign_workspace/games/<game_id>/<version>/`. This is the application-owned game library alongside the core database; it is not an agent workspace folder.
- Each game receives a stable loopback origin on `127.0.0.1`, keyed by immutable game ID. A new version reuses the game's port so browser-origin save data remains available; the game must be closed before an update can be installed.
- The game runs in a sandboxed iframe with scripts, same-origin storage, pointer lock, fullscreen and gamepad support. It does not receive the SovereignOS bearer token.
- The local server binds only to loopback, denies directory listing and path escape, applies an offline Content Security Policy, disables unnecessary device permissions, and prevents stale version assets from being cached.
- The runtime accepts only packages declaring `web`, `network.mode = offline_only`, no network hosts and no system permissions. Native executables and package scripts are never run.
- Save data is scoped to the stable per-game browser origin. The manifest's save schema version and migration declaration are part of the package contract; game updates must preserve or migrate their own local save schema.

## API

All endpoints require the SovereignOS bearer token. Package uploads use multipart form data.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/api/v1/games/inspect` | Inspect archive and detached receipt; never installs or executes |
| POST | `/api/v1/games/install` | Install after explicit `allow_unsigned=true` approval |
| GET | `/api/v1/games` | List installed games and availability |
| POST | `/api/v1/games/{game_id}/launch` | Verify installed content and start the local game server |
| POST | `/api/v1/games/{game_id}/stop` | Stop the local game server |

The package inspector enforces the contract and archive limits in `sovereign_core/game_packages.py`. The Games Centre adds the runtime policy: offline-only packages, no requested system permissions, explicit approval for unsigned internal builds, installed-file verification before launch, and version-safe updates.

## Game repository and build

The four game projects remain separate in [Sovereign-PC-Games](https://github.com/karabopkeontse-a11y/Sovereign-PC-Games). The package builder creates the archive and detached receipt together. Keep the two files paired; the UI intentionally refuses an archive without its receipt.

The Games Centre CI tests package installation, unsigned approval, network/permission rejection, asset tamper detection, launch headers, stop behaviour and preservation of earlier versions. Browser gameplay and Windows hardware acceptance remain separate release gates.
