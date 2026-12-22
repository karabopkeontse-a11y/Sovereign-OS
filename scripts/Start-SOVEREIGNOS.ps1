[CmdletBinding()]
param()
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $Root ".venv\Scripts\python.exe"

# Reconnect existing user data before any app modules are imported. Prefer a
# populated legacy workspace; never replace or copy over customer data here.
$WorkspaceCandidates = @()
if ($env:SOVEREIGN_WORKSPACE_DIR) {
    $WorkspaceCandidates += $env:SOVEREIGN_WORKSPACE_DIR
}
if ($env:SystemDrive) {
    $WorkspaceCandidates += (Join-Path $env:SystemDrive "SovereignOS\sovereign_workspace")
}
if ($env:USERPROFILE) {
    $WorkspaceCandidates += (Join-Path $env:USERPROFILE "SovereignOS\sovereign_workspace")
}
$WorkspaceCandidates += (Join-Path $Root "sovereign_workspace")
$WorkspaceCandidates += (Join-Path $env:LOCALAPPDATA "SovereignOS\Data\sovereign_workspace")

$ExistingWorkspace = $null
foreach ($Candidate in ($WorkspaceCandidates | Select-Object -Unique)) {
    if (Test-Path -LiteralPath $Candidate -PathType Container) {
        if (Get-ChildItem -LiteralPath $Candidate -Force -ErrorAction SilentlyContinue | Select-Object -First 1) {
            $ExistingWorkspace = (Resolve-Path -LiteralPath $Candidate).Path
            break
        }
        if (-not $ExistingWorkspace) {
            $ExistingWorkspace = (Resolve-Path -LiteralPath $Candidate).Path
        }
    }
}
if (-not $ExistingWorkspace) {
    $ExistingWorkspace = Join-Path $env:LOCALAPPDATA "SovereignOS\Data\sovereign_workspace"
}
New-Item -ItemType Directory -Force -Path $ExistingWorkspace | Out-Null
$env:SOVEREIGN_WORKSPACE_DIR = $ExistingWorkspace
$env:SOVEREIGN_CONFIG_DIR = Split-Path -Parent $ExistingWorkspace
$LogDir = Join-Path $ExistingWorkspace "logs"
$Stdout = Join-Path $LogDir "desktop-runtime.stdout.log"
$Stderr = Join-Path $LogDir "desktop-runtime.stderr.log"
$LauncherLog = Join-Path $LogDir "desktop-launcher.log"
function Show-Failure([string]$Message) {
    $body = $Message + [Environment]::NewLine + [Environment]::NewLine + "Diagnostics: " + $LauncherLog
    try {
        Add-Type -AssemblyName PresentationFramework
        [System.Windows.MessageBox]::Show($body, "SovereignOS could not start", "OK", "Error") | Out-Null
    } catch { Write-Error $body }
}
try {
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
    "[$(Get-Date -Format o)] Launcher started. Root: $Root" | Add-Content -Encoding UTF8 $LauncherLog
    if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw "Project Python environment is missing. Run INSTALL-SOVEREIGNOS-DESKTOP.bat once." }
    $Version = & $Python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
    if ($LASTEXITCODE -ne 0 -or $Version.Trim() -ne "3.11") { throw "Project environment must use Python 3.11. Detected: $Version." }
    $Check = & $Python -c "import importlib.util,sys; required=('nicegui','uvicorn','fastapi','webview','pyaudio','edge_tts','speech_recognition','pydub','langchain_core','langchain_groq','dotenv','clr'); missing=[name for name in required if importlib.util.find_spec(name) is None]; print(','.join(missing)); sys.exit(1 if missing else 0)"
    if ($LASTEXITCODE -ne 0) { throw "Required desktop components are missing: $Check. Run INSTALL-SOVEREIGNOS-DESKTOP.bat." }
    $Node = Get-Command node.exe -ErrorAction SilentlyContinue
    $Vite = Join-Path $Root "clients\web\node_modules\vite\bin\vite.js"
    if (-not $Node -or -not (Test-Path -LiteralPath $Vite -PathType Leaf)) { throw "Node.js or web dependencies are missing. Run INSTALL-SOVEREIGNOS-DESKTOP.bat." }
    $env:SOVEREIGN_NATIVE_WINDOW = "1"
    $env:PYTHONUTF8 = "1"
    "[$(Get-Date -Format o)] Preflight passed. Native WebView2 mode requested." | Add-Content -Encoding UTF8 $LauncherLog
    if (Test-Path $Stdout) { Remove-Item $Stdout -Force }
    if (Test-Path $Stderr) { Remove-Item $Stderr -Force }
    $Arguments = '-u "' + (Join-Path $Root "sovereign_os_ultimate.py") + '"'
    $Process = Start-Process -FilePath $Python -ArgumentList $Arguments -WorkingDirectory $Root -PassThru -Wait -WindowStyle Hidden -RedirectStandardOutput $Stdout -RedirectStandardError $Stderr
    "[$(Get-Date -Format o)] SovereignOS process exited with code $($Process.ExitCode)." | Add-Content -Encoding UTF8 $LauncherLog
    if ($Process.ExitCode -ne 0) { Show-Failure "SovereignOS exited with code $($Process.ExitCode). Review desktop-runtime.stderr.log and desktop-runtime.stdout.log."; exit $Process.ExitCode }
} catch {
    "[$(Get-Date -Format o)] ERROR: $($_.Exception.Message)" | Add-Content -Encoding UTF8 $LauncherLog
    Show-Failure $_.Exception.Message
    exit 1
}
