# Preparing the SovereignOS Offline Build and Test Kit

Run this script **while internet is still available** on the Windows machine that
will later be used offline:

~~~powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\Prepare-SovereignOS-OfflineKit.ps1
~~~

The script:
- Requires Python 3.11, Node.js and npm.
- Downloads Windows/Python-compatible wheels only (no source archives) for API,
  core and optional desktop dependency sets into separate wheelhouses. Preparation
  stops early if any required dependency has no compatible wheel.
- Generates a web dependency lockfile in a temporary directory and fills a
  local npm content cache without changing the repository's package files.
- Creates a Git bundle of available refs when run from a full Git checkout.
- Writes a manifest and SHA-256 inventory.
- Default preparation does not install packages into the active environment,
  start the model, change provider credentials, or alter the selected workspace.
  The explicit model option adds verified model/runtime assets to the existing
  workspace and provisions per-user local endpoint variables; it does not start
  inference or change cloud-provider credentials.

Optional: download the pinned Qwen 0.8B model and CPU runtime while connected,
then copy the verified assets into the kit:

~~~powershell
.\scripts\Prepare-SovereignOS-OfflineKit.ps1 -DownloadPinnedLocalModel -WorkspaceRoot "C:\SovereignOS\sovereign_workspace"
~~~

This explicit option invokes the existing hash-pinned installer. It downloads into
the selected existing workspace, provisions the per-user local endpoint
environment settings, then copies the model and CPU runtime into the kit. It does
**not** start inference. The manifest marks model assets present only when the
pinned GGUF file is actually copied. It requires enough free
disk space for the model and runtime. The inference launcher still enforces its
1,792 MB free-memory gate.

Alternatively, include model/runtime files that are **already present** in the
selected workspace:

~~~powershell
.\scripts\Prepare-SovereignOS-OfflineKit.ps1 -IncludeExistingLocalModel -WorkspaceRoot "C:\SovereignOS\sovereign_workspace"
~~~

This option copies existing assets only. It does not download a model. If the
pinned Qwen model is absent, the script says so rather than claiming offline
inference is ready. The local inference launcher has a 1,792 MB free-memory
gate; do not bypass it.

## Offline installation and validation

From the repository root, with the kit at offline-kit\SovereignOS-Offline-Kit:

~~~powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-index --find-links .\offline-kit\SovereignOS-Offline-Kit\python-wheelhouse\core -r requirements_sovereign.txt
.\.venv\Scripts\python.exe -m pip install --no-index --find-links .\offline-kit\SovereignOS-Offline-Kit\python-wheelhouse\api -r requirements-api.txt
# Optional native desktop window support:
.\.venv\Scripts\python.exe -m pip install --no-index --find-links .\offline-kit\SovereignOS-Offline-Kit\python-wheelhouse\desktop -r requirements-desktop-native.txt
.\.venv\Scripts\python.exe -m compileall -q sovereign_core tests
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
~~~

For web build and tests, use the cached lockfile and npm cache:

~~~powershell
Copy-Item .\offline-kit\SovereignOS-Offline-Kit\npm\package-lock.json .\clients\web\package-lock.json
Push-Location .\clients\web
npm ci --offline --cache ..\..\offline-kit\SovereignOS-Offline-Kit\npm
npm test
npm run build
Pop-Location
~~~

The copied lockfile is generated during preparation against the then-current
package manifest. If package.json changes after preparation, regenerate the
kit while online. Do not assume a cache prepared for one architecture, Python
minor version or OS will work on another.

## One-command offline validation

Run the full Python and web test/build sequence without modifying the active
Python environment or the repository's existing `clients/web/node_modules`:

~~~powershell
.\scripts\Run-SovereignOS-OfflineValidation.ps1
~~~

The runner creates a temporary Python virtual environment and a temporary web
source copy, installs only from the kit's local wheelhouses/npm cache, compiles
Python sources, runs the Python and web tests, and builds the production web
bundle. Use `-IncludeDesktopDependencies` to include the optional native
desktop Python dependency set. Logs are retained under
`offline-kit\SovereignOS-Offline-Kit\validation-logs`; temporary environments
are removed when the run finishes.

## Offline kit audit

After preparing or copying the kit, run this audit on the target Windows machine:

~~~powershell
.\scripts\Test-SovereignOS-OfflineKit.ps1
~~~

It verifies the SHA-256 inventory, required wheelhouses, npm lockfile, pinned
Qwen model hash, CPU runtime presence and currently available physical memory.
Exit code 0 means the build/test kit and local inference gates are all ready;
exit code 1 means the build cache or integrity check failed; exit code 2 means
the build kit is intact but model assets or the 1,792 MB memory gate are not
ready. This is a readiness audit, not a claim that inference has been run.

The model pack is separate from the Python/npm build kit. A successful build
kit does not prove local LLM inference is available. Always inspect
manifest.json, SHA256SUMS.txt, model and CPU runtime presence, and the hardware
gate before declaring the machine offline-ready. The model installer may set
per-user local endpoint variables, but it does not launch the server or alter
cloud-provider credentials.
