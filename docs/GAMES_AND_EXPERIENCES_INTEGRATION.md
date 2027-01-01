# SovereignOS Games & Experiences Centre — integration contract

Status: implementation contract only. No third-party game is considered installed or playable until its source package passes the checks in this document. This contract is designed to accept Dola exports or independently built games without giving game code access to SovereignOS internals.

## Product shape

The Games & Experiences Centre is a first-class OS destination, not a folder of links. It owns discovery, category browsing, installation, updates, launch, pause/resume, save management, controller/input settings, parental/accessibility controls, uninstall and recovery. Games run in an isolated host surface and never become trusted OS plugins.

### Launch categories and starter portfolio

The following are portfolio targets, not claims that these titles already exist. Ship two small, complete, offline-capable games in each category before presenting a category as populated:

| Category | Starter concepts |
|---|---|
| Racing | Sovereign Velocity (3D arcade racing), Kalahari Rally (off-road time trials) |
| Adventure | Echoes of the Baobab (original fictional adventure), The Archive of Stars |
| Action | Sentinel Protocol, Rift Runner |
| Arcade | Neon Breaker, Orbit Rush |
| Cards | Solitaire Atelier, Crown & Compass |
| Mind & puzzle | Circuit Mind, Pattern Vault |
| Educational | CodeQuest, WorldLab |
| Business & strategy | Market Street Tycoon, City Systems |
| Sports | Street Football, Hoops Arena |
| Family & social | Pixel Pioneers, Rhythm Pulse |

A title must be playable end-to-end before its card appears in the installed library. Unfinished concepts belong in a clearly labelled catalogue/backlog, never disguised as preinstalled games.

## Runtime and rendering

- Keep the centre and launcher lightweight. Load the selected game only when launched; unload its assets and release its graphics/audio resources on exit.
- Use Phaser for 2D experiences. Use Babylon.js or Three.js for 3D only where the game needs it. Prefer WebGL 2 as the broad compatibility baseline; use WebGPU only with a tested WebGL 2 fallback. SDL2/C games may target the isolated `emscripten-sdl2` WebAssembly runtime with WebGL 2; native executables are not accepted by this web-game package contract.
- No mandatory CDN, remote asset dependency, account sign-in, telemetry or network connection for core play.
- The game host supplies a narrow versioned bridge for lifecycle events, safe-area/viewport changes, input hints, save requests and optional permission prompts. It does not expose arbitrary filesystem, shell, process, credential, workspace, plugin or mission APIs.
- Treat every game archive, manifest, asset and runtime response as untrusted input. Reject path traversal, symlinks, duplicate paths, decompression bombs, oversized assets and undeclared executable files. Verify each declared asset hash and the archive hash before installation.
- Install into an application-owned game directory, not a workspace. Store saves in an app-data namespace keyed by immutable game ID and save schema version. Uninstall offers to retain or delete saves as a separate explicit choice.
- Unsigned packages remain review-required. A hash proves integrity against a known digest, not publisher identity; signed packages require a trusted signer chain before they can be called verified.

## Hardware adaptation

The game declares minimum hardware and supported graphics profiles. The host chooses the safest profile from detected hardware; the user may lower it. Do not promise high-end 3D quality on entry-level hardware.

| Profile | Intended behaviour |
|---|---|
| Low | 2D or simplified 3D, reduced resolution/effects, capped assets, conservative frame pacing; target 30 FPS where feasible |
| Balanced | Moderate resolution, effects and draw distance; target 30–60 FPS according to device |
| High | Higher-quality textures, lighting and effects on capable hardware |
| Ultra | Optional premium effects only on verified modern hardware |

For the known 4 GB RAM / older integrated-graphics Windows test machine, use the low profile, keep games opt-in and separate from OS startup, and do not run risky full-screen GPU acceptance tests on that device until the display-stability issue is resolved. The centre must remain usable if a game crashes or exhausts its own resource budget.

## Permissions and data boundaries

- Default permissions are empty. Camera, microphone, location, notifications, motion sensors, nearby devices and optional network access are requested only at the moment the feature needs them.
- Network access is denied by default. Optional-online games declare exact hostnames and explain what leaves the device. No analytics, advertising SDK or behavioural tracking by default.
- A game cannot read workspace files, other games' saves, OS settings, plugin credentials, mailbox content, agent memory or mission data.
- No game may install another executable, invoke a shell, spawn arbitrary processes, load remote code, or change OS configuration.
- Permission grants are per game, per device and revocable. Sensitive permissions require an understandable purpose and a clear deny path.

## Package and manifest

Every distributable archive contains:
- `game.manifest.json` conforming to `schemas/game-package.schema.json`
- all declared runtime files and assets
- `LICENSE` plus per-asset origin/licence/attribution metadata
- a build/readme file with reproducible commands and supported platforms
- automated test results and a performance report for each claimed graphics profile

The release envelope also carries `package.receipt.json` beside the archive, plus a detached signature file when signed. The receipt records the complete archive SHA-256 (including `game.manifest.json`), the manifest SHA-256, archive byte size, game ID/version and signature status. The receipt is deliberately outside the archive: putting an archive's own SHA-256 inside that archive would create a self-referential hash that cannot be computed reliably. Unsigned receipts remain review-required; a hash alone is not publisher authentication.

The manifest has an immutable `game_id`, semantic version, category, entrypoint, engine/runtime versions, platform targets, minimum hardware, graphics profiles, hashed assets, save schema/migration policy, supported inputs, requested permissions, network policy and licence metadata. The detached receipt carries archive-level integrity and signature metadata.

## Acceptance gate for each game

1. Manifest parses and validates against the checked-in schema; IDs and paths are unique and confined to the archive.
2. Archive integrity, every asset SHA-256, file size, decompressed size and licence/attribution are checked before install.
3. Dependency audit finds no unreviewed critical/high vulnerability; no hidden remote scripts, tracking or unexplained binary blobs.
4. Launch, pause, resume, exit, crash recovery, uninstall and save retention/deletion are tested.
5. Offline launch and core gameplay work with network disabled.
6. Every requested permission is denied by default; each allowed feature is tested after a user grant and after revocation.
7. Save migration is tested from the previous supported schema; corrupt saves do not crash the centre.
8. Low/balanced/high claims have repeatable frame-time, memory and startup measurements on representative hardware.
9. Keyboard, touch and gamepad support match the manifest; accessibility includes scalable UI, captions where relevant, remappable controls and reduced-motion options.
10. Asset provenance and commercial-use rights are reviewed before bundling.

## Dola handoff and import workflow

Dola's export is an input artifact, not an authority. Import into a quarantined staging directory first. Inspect source, dependencies, build scripts, network calls, permissions, assets and licences. Build in a clean environment, run the acceptance suite, then produce a signed/hashed SovereignOS package. Do not copy unknown code directly into `clients/web/src` or execute a Dola-provided installer/script on the user's machine.

The first integration milestone is one polished, tested vertical slice: Games Centre shell + one complete game + safe save/launch lifecycle. Expand to the two-per-category starter portfolio only after the package contract and runtime prove reliable.

## Current implementation status

This document and schema define the integration boundary. A read-only, fail-closed package inspector now verifies the detached receipt, archive and manifest SHA-256 values, every declared asset hash, safe ZIP paths, Windows case-insensitive path collisions, symlink/special-file rejection, size/compression limits and offline/online permission invariants. It never extracts or executes code. Unsigned packages remain review-required; signed receipts are rejected until a trusted signature verifier is configured.

The authenticated `POST /api/v1/games/inspect` endpoint accepts the archive and detached receipt as bounded multipart uploads, inspects them in a temporary directory, and returns verified metadata only. It does not persist, extract, install or execute the uploaded package.

The inspector does not implement package installation, the Games & Experiences Centre UI or the isolated game runtime. It does not certify Dola output or claim that 20 starter titles are available. Those remain separate implementation and acceptance milestones.

### Existing Sovereign-PC-Games candidates

Two existing game projects are now being prepared as the first Games Centre candidates. Source remains in the separate `Sovereign-PC-Games` repository; these entries are not installed into SovereignOS and are not yet accepted packages.

| Candidate | SO runtime target | Windows target | Evidence boundary |
|---|---|---|---|
| Sovereign Velocity | Offline browser/WebGL runtime using its bundled Babylon.js engine | Browser-hosted game; native Windows host/launcher integration still to be packaged | Linux Chromium gameplay smoke and Windows Chromium gameplay smoke are being exercised; physical-device acceptance remains outstanding |
| Forest Snake 3D | Emscripten + SDL2 WebAssembly in the isolated game host | Separate SDL2/OpenGL Windows executable | Linux software-OpenGL title/gameplay rendering and Windows native compilation are in CI; Windows Chromium WebAssembly gameplay and save restoration are being verified |

The original Snake and 2D Forest Snake variants remain preserved in the source repository and are build-checked. They are not being silently folded into either candidate.

Before either candidate can be labelled installed or verified, it still needs a reproducible package archive, a manifest and detached receipt, asset hashes, licence/provenance review, and an importer/runtime acceptance test. A successful source build is not proof that Games Centre installation, save isolation, lifecycle handling or physical Windows play is complete.
