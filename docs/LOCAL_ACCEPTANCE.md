# SovereignOS local acceptance checklist

This checklist is for the first Windows desktop acceptance pass after synchronizing the
`feature/mission-timeline-inspector` branch. The GitHub implementation and automated
regression checks are not a substitute for this real desktop pass.

## Synchronize the complete stack

From the existing SovereignOS repository folder, update directly to the top integration
branch. It contains the stacked PR #27, #29, #30, #31, #32, #35 and #36 work. PR #33 and #34 remain sibling branches and are not included in this sync target.

```powershell
git fetch origin
git switch feature/mission-timeline-inspector
git pull --ff-only origin feature/mission-timeline-inspector
```

This is a normal fast-forward update; it does not reset or overwrite other local branches.

## Launch

1. Start from the SovereignOS repository root on the Windows machine.
2. Confirm the existing Python 3.11 virtual environment and the web dependencies under
   `clients/web/node_modules` are available. Do not install dependencies one by one.
3. Launch the normal desktop entry point: `py -3.11 sovereign_os_ultimate.py`.
4. The launcher should build the Vite production bundle and open the native WebView2
   window when available. Browser fallback is acceptable when native mode is disabled.
5. If startup fails, inspect:
   - `sovereign_workspace/logs/web-build.log`
   - `sovereign_workspace/logs/vite-preview.log`
   - `sovereign_workspace/logs/collaboration-diagnostics.log`

## Acceptance checks

- [ ] Desktop opens the SovereignOS production interface, not a directory listing or Vite development page.
- [ ] API connects automatically; no manual token prompt appears.
- [ ] Active workspace name, model health and worker health load.
- [ ] Agent Collaboration can create a plan, save it, show task progress and queue a safe step.
- [ ] Approval Centre shows pending work, records a decision once, and does not leave a closed task with a stale pending approval.
- [ ] Plugins shows the first-party Sovereign Workspace Files adapter as trusted and available.
- [ ] Install that plugin in one test workspace; verify it is not installed in a second workspace.
- [ ] Grant only `workspace.list_files`, enable the plugin, and queue a list operation.
- [ ] Verify the plugin mission appears in Agent Collaboration and reaches a terminal status when the worker is running.
- [ ] Grant `workspace.read_file` separately; read a harmless test file inside that workspace's agent folder.
- [ ] Verify a path outside the workspace is rejected and the other workspace cannot see the test file.
- [ ] Confirm elevated-risk plugin capabilities still require Approval Centre approval.
- [ ] Confirm the Call Your Agent microphone, transcript, interruption and speech playback work without mojibake or false interruption.
- [ ] Confirm workspace switching does not expose conversations, files, missions, plugin grants or approval details from another workspace.

## New Mission Control and Morning Intelligence acceptance

- [ ] Open Morning Intelligence and confirm the summary, attention items, pending approvals, saved missions, scheduled missions and recent activity load for the selected workspace.
- [ ] Open a saved mission timeline; verify events are newest-first and only lifecycle type, timestamp and worker ownership are shown. Mission payloads, results and raw event details must not appear.
- [ ] Cancel a pending schedule and confirm it changes to cancelled. Confirm a promoted/non-pending schedule cannot be cancelled.
- [ ] Switch workspaces and confirm schedules, missions and briefing data change to the selected workspace only.
- [ ] Open Agent Collaboration and confirm saved collaboration history is loaded for the active workspace.
- [ ] Open a completed mission's Sovereign Lead report after navigating away and returning or refreshing the client. Confirm the saved synthesis is displayed from persisted checkpoints, not regenerated.
- [ ] Confirm collaboration history does not expose model memory context or idempotency request keys.
- [ ] The one-time schedule creation API is implemented, but command-centre creation controls are still in development. Do not mark MISSION-017 accepted until supported step scheduling is available through the interface.
- [ ] Do not count MISSION-016, MISSION-018, MORN-001 or MISSION-017 as verified until their full local acceptance checks pass.

## Release boundary

Do not merge the stacked PRs until this pass is accepted. A debug Android APK is not a
signed production release. Public hosting, multi-user OAuth, real IoT gateways/actuators,
Apple support and billing remain separate workstreams requiring owner-controlled credentials,
hardware or product decisions; they are not silently marked complete by this checklist.
