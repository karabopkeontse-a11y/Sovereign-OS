# SovereignOS Desktop Mode and Capability Reliability

Status: implementation contract for issue #149. This document is a design/acceptance contract, not a claim that the desktop environment or every integration is already implemented.

## Product model

SovereignOS has two first-class presentation modes:

- **Workspace mode**: the current focused workspace/application experience.
- **Desktop mode**: a persistent OS-like home surface that hosts workspace-aware app windows, launcher, dock/taskbar, notifications and system status.

The desktop shell is a presentation and window-management layer over the existing services. It must not become a second mission engine or bypass workspace authorization.

## Desktop shell components

1. **Desktop surface** — wallpaper, shortcuts, optional lightweight widgets and workspace switcher.
2. **Application launcher** — searchable installed-capability/app catalogue, recent and pinned entries, clear unavailable/permission-required states.
3. **Dock/taskbar** — pinned apps, running windows, active-window indication, position/size/autohide preferences.
4. **Window manager** — create/focus/move/resize/minimize/maximize/restore/close; bounded geometry; task switching; modal ownership; safe handling of app crashes.
5. **System tray/status** — connectivity, model/runtime status, notifications and background-task indicators.
6. **Settings** — display scale, UI density, text/icon sizing, theme/accent, wallpaper, motion, dock, panel and window behaviour.
7. **Recovery** — reset appearance, safe layout defaults, keyboard access and a mode that disables optional visual effects/widgets.

## Preference model

Persist a versioned preference document per device/user, with optional workspace overrides. Validate every value against supported bounds before applying it. Migrate older versions deterministically; if a preference document is corrupt or invalid, load safe defaults and preserve the original for diagnosis. Provide reset-to-default without deleting workspace data.

Suggested groups:

- display: scale, density, text size, icon size
- appearance: theme, accent, wallpaper identifier
- desktop: shortcuts, widget visibility, layout
- dock: edge, size, autohide, pinned application IDs
- windows: default placement, remember positions, focus behaviour
- accessibility: reduced motion, contrast, keyboard navigation

Never store executable paths, secrets, tokens or permission grants in appearance preferences.

## Capability reliability contract

Every local tool, built-in capability and external plugin is represented by a stable capability ID and workspace-scoped policy. Discovery, configuration, permission, health and execution are distinct states:

- discovered
- configuration_required
- permission_required
- ready
- degraded
- unavailable
- failed

A successful discovery only proves that an entry point or installation was found. It does not prove the capability can execute. A capability may be marked ready only after its defined health/contract check succeeds and required permissions are present.

Each capability contract declares:

- input/output schema and version
- required permissions and data scope
- local/network/cloud classification and any cost/consent requirements
- health-check method and timeout
- execution timeout, cancellation and retry policy
- workspace isolation and audit requirements
- recovery behaviour and user-facing failure classification

Run discovery and health checks asynchronously, outside desktop startup and mission-worker critical paths. Execute tools in isolated workers with bounded timeouts. Apply per-capability circuit breakers and safe retry controls. A failure must be recorded and surfaced without taking down the shell, unrelated capabilities, other workspaces or the mission scheduler.

Do not silently switch from local to cloud or paid services. Require the relevant explicit consent and permission. Preserve approval gates for consequential actions.

## Mission continuity

Mission/task state is durable and separate from desktop windows and tool worker processes. A desktop restart must not imply cancellation. On recovery, reconcile running tasks using idempotency keys/leases, detect stale workers, and resume only work whose policy permits safe recovery. Never blindly replay a non-idempotent external action. Record cancellation as an explicit state transition.

## Verification matrix

For every shipped capability, test:

1. discovery with present, absent and malformed installation state
2. health check success, failure and timeout
3. permission denied, granted and revoked
4. workspace isolation and cross-workspace access rejection
5. valid/invalid input and output schema
6. execution timeout, worker crash, cancellation and retry
7. audit event and secret redaction
8. restart/recovery and idempotency
9. degraded/offline mode and no unconsented cloud/paid fallback

Desktop tests cover:

- small display, DPI scaling, display change and reconnect
- no off-screen initial windows; all primary controls reachable
- minimize/maximize/restore/move/resize/focus/task switching
- keyboard-only operation and reduced-motion mode
- preference persistence, migration, corruption recovery and reset
- low-memory startup and optional-effects disabled mode

## Target hardware budget

The initial acceptance target includes low-end Windows hardware with 4 GB RAM and older integrated graphics. Prefer CSS/native window management over GPU-heavy compositing; lazy-load widgets; cap concurrent background discovery; avoid polling loops; make animation optional; and provide a reduced-effects profile. Do not run heavyweight visual benchmarks on the target laptop if they risk display instability.

## Delivery gates

1. Desktop-mode entry/exit and responsive shell foundation.
2. Versioned appearance/display preferences and recovery defaults.
3. Launcher, dock/taskbar, notifications and window management.
4. Capability registry with truthful health and permission states.
5. Per-capability contract coverage and failure isolation.
6. Installed-device acceptance for geometry, restart, mission recovery and representative local/plugin capabilities.

A feature is not production-ready because it has a UI card, is listed as installed, or passes a static test. Report evidence per capability and keep untested integrations visibly unverified.
