# SovereignOS Windows live acceptance checklist

This checklist is for the first supervised test of a release-candidate installer on an existing Windows installation. It is not a substitute for CI or a separate clean-machine acceptance run.

## Before touching the installed copy

- Confirm the installer was built from the reviewed release-candidate branch with the unique-runtime-log launcher fix included.
- Verify the published SHA-256 checksum against the downloaded installer before running it.
- Prefer a trusted Authenticode-signed build. The current candidate is not yet signed; if an unsigned test build is used, expect a Windows publisher warning, do not disable SmartScreen or bypass security controls, and stop if Windows blocks execution.
- Close SovereignOS and wait for its Python, WebView2 and Vite processes to exit. Do not terminate unrelated Python or Node processes.
- Record the currently registered installation path, workspace path and configuration path from:
  `HKCU:\Software\SovereignOS\Installations\Current`.
- Confirm the registered workspace exists and contains the expected user data. Do not proceed if it is missing or ambiguous.
- Ensure there is a current backup of irreplaceable workspace data. The installer has rollback protections, but those are not a replacement for a user backup.
- Do not update Intel graphics drivers, Windows policies, WebView2 system settings or persistent environment variables as part of this test.

## Upgrade/repair acceptance

1. Run the signed/verified graphical setup executable over the existing installation; do not uninstall first.
2. Observe that the wizard communicates progress and only presents Finish after runtime preparation succeeds.
3. Confirm setup exits successfully and the registered workspace/configuration paths remain unchanged.
4. Confirm the existing workspace sentinel files, settings, chat history and local configuration remain present.
5. Confirm the desktop and Start Menu shortcuts use the SovereignOS icon and point to the installed launcher.
6. If setup reports failure, stop. Preserve the installer log and rollback diagnostics; do not repeatedly reinstall.

## First launch — supervised, graphics-safe

1. Before launch, close other SovereignOS instances. Use only the normal desktop shortcut.
2. Keep the display visible and be ready to stop the test immediately if the screen flickers, blanks or becomes unstable. Do not continue experimenting with graphics settings.
3. Confirm there is no duplicate-instance window and no “could not start” warning when the application opens.
4. Confirm the application reaches its normal home/workspace view and the previously selected workspace is still selected.
5. Confirm the workspace data remains intact. Do not run performance, GPU stress, microphone or voice tests during this first launch check.
6. Close SovereignOS normally.

## Evidence to retain

- Setup executable SHA-256 and exact source commit.
- Setup exit code and the Inno Setup log.
- The before/after installation identity values (paths only; redact secrets).
- The latest `desktop-launcher.log`.
- The exact GUID-named `desktop-runtime.<run-id>.stdout.log` and `desktop-runtime.<run-id>.stderr.log` paths recorded by the launcher.
- Whether the warning appeared, whether the app opened, and whether any display instability occurred.

## Pass criteria

- Setup completes without an error and preserves the registered workspace/configuration.
- The launcher opens the application without the former fixed-log collision warning.
- Each launch attempt creates a distinct GUID-based stdout/stderr log pair; no pre-launch deletion of a fixed runtime log is required.
- The application opens and closes normally with no display instability.

A successful CI build or installer simulation does not prove these device-side criteria. If graphics instability occurs, mark the live test failed and stop; do not repeat the launch until a separate safe graphics investigation is approved.
