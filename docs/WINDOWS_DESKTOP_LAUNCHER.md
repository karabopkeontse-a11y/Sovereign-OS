# SovereignOS Windows desktop launcher

The supported Windows desktop entry point is START-SOVEREIGNOS-DESKTOP.bat. It uses the project-local .venv Python 3.11 interpreter and explicitly requests the native PyWebView/WebView2 shell. It never chooses a Python interpreter through PATH at launch time.

## First-time setup

1. Run INSTALL-SOVEREIGNOS-ONE-CLICK.bat. The bootstrap checks for Python 3.11 x64 and Node.js LTS and attempts to install missing runtimes using Windows Package Manager (winget).
2. It then calls the existing INSTALL-SOVEREIGNOS-DESKTOP.bat setup logic to create .venv, install Python and web dependencies, verify imports, and create Desktop and Start Menu shortcuts.
3. Launch SovereignOS from the desktop shortcut.

The bootstrap requires a working winget installation and internet access when a runtime is missing. If winget is unavailable, installation fails, or Windows needs a restart before a new runtime is visible, the script stops with a clear diagnostic. The original manual-runtime installer remains supported.

The installer deliberately does not delete or replace an existing virtual environment. If an existing .venv is not Python 3.11, setup stops and asks for inspection rather than destroying the environment.

## Normal launch

The launcher performs read-only preflight checks, selects .venv\Scripts\python.exe, sets SOVEREIGN_NATIVE_WINDOW=1, and runs sovereign_os_ultimate.py from the repository root. The application remains responsible for its existing Vite production build, loopback preview, embedded API startup and WebView2 window.

No GPU-disabling flags or CSS changes are applied. The 3D orb, orbital animation, lighting and brand styling remain unchanged.

## Diagnostics

Logs are written to sovereign_workspace/logs/:

- desktop-launcher.log — launcher preflight and exit status.
- desktop-runtime.stdout.log — application standard output.
- desktop-runtime.stderr.log — application errors.
- desktop-install.log — first-time dependency setup transcript.
- web-build.log and vite-preview.log — existing frontend build and preview logs.

If startup fails, the launcher shows a Windows error dialog pointing to these logs. Do not repeatedly reinstall dependencies when logs identify a different runtime or graphics failure.

## Graphics safety

The launcher does not change Intel graphics drivers, WebView2 runtime settings, Windows policies, or the SovereignOS visual design. Because this device previously experienced whole-display flickering while SovereignOS was open, do not use the launcher to retest until a deliberate, supervised graphics-compatibility test has been prepared. A launcher standardizes the runtime; it does not itself prove that the GPU issue is resolved.
