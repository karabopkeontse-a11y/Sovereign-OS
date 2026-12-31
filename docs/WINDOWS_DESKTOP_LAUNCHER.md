# SovereignOS Windows desktop launcher

The supported Windows desktop entry point is START-SOVEREIGNOS-DESKTOP.bat. It uses the project-local .venv Python 3.11 interpreter and explicitly requests the native PyWebView/WebView2 shell. It never chooses a Python interpreter through PATH at launch time.

## Customer installation

Customers install SovereignOS by opening the Windows setup executable. It presents the modern graphical setup wizard for welcome, destination, installation progress and completion. Runtime checks and preparation run invisibly inside the wizard; PowerShell and batch windows are not part of the customer experience. The Finish page appears only after setup completes.

The installer performs an in-place upgrade/repair when SovereignOS is already installed. It preserves the workspace, local environment configuration, project virtual environment and installed web dependencies while repairing packaged application files. Customers do not need to uninstall a previous version or run a separate setup script.

Legacy batch entry points remain available for developer diagnostics only; they are not customer installation instructions.


## Normal launch

The launcher performs read-only preflight checks, selects .venv\\Scripts\\python.exe, sets SOVEREIGN_NATIVE_WINDOW=1, and runs sovereign_os_ultimate.py from the repository root. It allows up to 40 seconds for a previous launcher to finish its orderly shutdown before reporting that SO is still running. The application starts Vite preview as a direct Node child rather than through an npm parent, allowing shutdown to terminate the exact preview process it owns.

For legacy Intel graphics drivers matching the launcher's compatibility check, `--disable-gpu` is added only to that SovereignOS WebView2 process. No driver, Windows policy, persistent WebView2 setting, CSS, or visual-design changes are made. The 3D orb, orbital animation, lighting and brand styling remain unchanged.

## Native desktop folder approval

The native PyWebView window exposes a limited desktop bridge for the Film Library. Its folder-selection method opens the Windows folder picker itself; the web page cannot pass an arbitrary filesystem path to that method. The user then confirms the selected folder and target workspace in a native confirmation dialog. The Python bridge registers the selected canonical folder through a process-private capability that is not exposed to JavaScript. Ordinary API clients cannot register absolute paths, and the capability route is only mounted when the desktop runtime supplies its per-process secret.

The Film Library view is also present in the web client, but external-folder approval is intentionally unavailable in browser/PWA mode. Project scans are metadata-only; revocation removes the workspace catalogue entry, not the source folder. This is an implementation description, not proof of acceptance on a physical Windows device. Verify the picker, confirmation, registration, scan, revocation and source timestamp preservation on the installed application before release.

## Diagnostics

Logs are written to sovereign_workspace/logs/:

- desktop-launcher.log — launcher preflight and exit status.
- desktop-runtime.<run-id>.stdout.log — application standard output for that launch attempt.
- desktop-runtime.<run-id>.stderr.log — application errors for that launch attempt.

Each launch attempt receives a fresh GUID-based pair of runtime log files. The launcher no longer deletes or reuses fixed runtime log paths, so a stale file handle cannot block a subsequent launch. The exact paths are recorded in `desktop-launcher.log` and included in startup failure details.
- desktop-install.log — first-time dependency setup transcript.
- web-build.log and vite-preview.log — existing frontend build and preview logs.

If startup fails, the launcher shows a Windows error dialog pointing to these logs. Do not repeatedly reinstall dependencies when logs identify a different runtime or graphics failure.

## Graphics safety

The launcher does not change Intel graphics drivers, persistent WebView2 runtime settings, Windows policies, or the SovereignOS visual design. On matching legacy Intel adapters, it requests the per-process WebView2 GPU compatibility flag described above. Because this device previously experienced whole-display flickering while SovereignOS was open, do not use the launcher to retest until a deliberate, supervised graphics-compatibility test has been prepared. A launcher standardizes the runtime; it does not itself prove that the GPU issue is resolved.


## Offline installation package

The Windows acceptance bundle carries an offline Python wheelhouse and npm cache alongside the application source. When these directories are present, runtime preparation installs Python and web dependencies without contacting package registries. If the caches are absent, setup retains its online installation path.

The offline caches do not replace operating-system prerequisites. A machine still needs 64-bit Windows, Python 3.11, Node.js 20 or later with npm, and FFmpeg. The acceptance package carries offline Python and npm dependency caches, but it does not redistribute FFmpeg or the Python/Node.js Windows installers. Verify Python 3.11 and Node.js/npm before the connection expires, and install FFmpeg while internet access is still available (the one-click bootstrap uses winget when FFmpeg is missing).

The acceptance workflow checks that the Python wheelhouse is populated and copies the npm package cache into the clean source/installer staging directory. The installer then carries those assets in its normal application payload.

## Window placement and mission continuity

The native window reads the current Windows display dimensions and opens centred within the available screen area. Its width, height and minimum size are bounded by the detected display, including laptop panels smaller than the former fixed 1440x900 default.

Local-tool discovery runs asynchronously and cannot hold up desktop/API startup. Agent-step and plugin-invocation queues remain persisted in the workspace task database across normal desktop restarts. A restart is a shell/runtime lifecycle event, not a request to cancel missions. Individual tool/plugin failures remain isolated from unrelated work; permission and approval checks are still enforced.
