[CmdletBinding()]
param(
    [string]$WorkspaceDir,
    [string]$ConfigDir
)
$ErrorActionPreference = "Stop"
$LogDir = Join-Path $env:LOCALAPPDATA "SovereignOS\Logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$Log = Join-Path $LogDir "desktop-install.log"
Start-Transcript -Path $Log -Append | Out-Null
try {
    $Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
    $Identity = Get-ItemProperty -Path "HKCU:\Software\SovereignOS\Installations\Current" -ErrorAction SilentlyContinue
    if ([string]::IsNullOrWhiteSpace($WorkspaceDir)) {
        if ($Identity -and $Identity.WorkspaceDir) {
            $WorkspaceDir = [Environment]::ExpandEnvironmentVariables([string]$Identity.WorkspaceDir)
        } else {
            $WorkspaceDir = Join-Path $env:LOCALAPPDATA "SovereignOS\Data\sovereign_workspace"
            New-Item -ItemType Directory -Force -Path $WorkspaceDir | Out-Null
        }
    }
    if (-not (Test-Path -LiteralPath $WorkspaceDir -PathType Container)) {
        throw "The selected or registered SovereignOS workspace is missing: $WorkspaceDir. Setup has stopped to protect your data; no replacement workspace was created."
    }
    if ([string]::IsNullOrWhiteSpace($ConfigDir)) {
        if ($Identity -and $Identity.ConfigDir) {
            $ConfigDir = [Environment]::ExpandEnvironmentVariables([string]$Identity.ConfigDir)
        } else {
            $ConfigDir = Split-Path -Parent $WorkspaceDir
        }
    }
    $env:SOVEREIGN_WORKSPACE_DIR = $WorkspaceDir
    $env:SOVEREIGN_CONFIG_DIR = $ConfigDir
    Write-Host "=== SovereignOS desktop setup ===" -ForegroundColor Cyan
    $PyLauncher = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($PyLauncher) {
        & $PyLauncher.Source -3.11 -c "import sys; print(sys.version); assert sys.version_info[:2] == (3,11)"
        if ($LASTEXITCODE -ne 0) { throw "Python 3.11 is required. Install Python 3.11 x64 and rerun." }
        $BasePython = $PyLauncher.Source
        $BaseArgs = @("-3.11", "-m", "venv", (Join-Path $Root ".venv"))
    } else {
        $PythonCommand = Get-Command python.exe -ErrorAction SilentlyContinue
        if (-not $PythonCommand) { throw "Python 3.11 was not found. Install Python 3.11 x64 and rerun." }
        & $PythonCommand.Source -c "import sys; print(sys.version); assert sys.version_info[:2] == (3,11)"
        if ($LASTEXITCODE -ne 0) { throw "Available Python is not 3.11. Install Python 3.11 x64 and rerun." }
        $BasePython = $PythonCommand.Source
        $BaseArgs = @("-m", "venv", (Join-Path $Root ".venv"))
    }
    $VenvPython = Join-Path $Root ".venv\Scripts\python.exe"
    if (Test-Path $VenvPython) {
        $Existing = & $VenvPython -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
        if ($LASTEXITCODE -ne 0 -or $Existing.Trim() -ne "3.11") { throw "Existing .venv is not a working Python 3.11 environment. It has been left untouched." }
    } else {
        Write-Host "Creating project-local Python 3.11 environment..."
        & $BasePython @BaseArgs
        if ($LASTEXITCODE -ne 0) { throw "Could not create project virtual environment." }
    }
    Write-Host "Installing SovereignOS Python dependencies into .venv..."
    $OfflineWheelhouse = Join-Path $Root "offline\python-wheels"
    if (Test-Path -LiteralPath $OfflineWheelhouse -PathType Container) {
        Write-Host "Using the bundled offline Python wheelhouse."
        & $VenvPython -m pip install --no-index --find-links $OfflineWheelhouse --upgrade pip
        if ($LASTEXITCODE -ne 0) { throw "Offline pip bootstrap failed; the bundled wheelhouse may be incomplete." }
        & $VenvPython -m pip install --no-index --find-links $OfflineWheelhouse -r (Join-Path $Root "requirements_sovereign.txt") -r (Join-Path $Root "requirements-desktop-native.txt")
    } else {
        Write-Host "No offline wheelhouse found; using the configured Python package index."
        & $VenvPython -m pip install --upgrade pip
        if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed." }
        & $VenvPython -m pip install -r (Join-Path $Root "requirements_sovereign.txt") -r (Join-Path $Root "requirements-desktop-native.txt")
    }
    if ($LASTEXITCODE -ne 0) { throw "Python dependency installation failed. Review the setup log." }
    $Node = Get-Command node.exe -ErrorAction SilentlyContinue
    $Npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
    if (-not $Node -or -not $Npm) { throw "Node.js LTS and npm are required. Install Node.js LTS, reopen this installer, and retry." }
    $WebDir = Join-Path $Root "clients\web"
    Write-Host "Installing SovereignOS web dependencies..."
    $OfflineNpmCache = Join-Path $Root "offline\npm-cache"
    Push-Location $WebDir
    try {
        if (Test-Path -LiteralPath $OfflineNpmCache -PathType Container) {
            Write-Host "Using the bundled offline npm cache."
            $NpmArgs = @("install", "--offline", "--cache", $OfflineNpmCache, "--no-audit", "--no-fund")
            & $Npm.Source @NpmArgs
        } else {
            Write-Host "No offline npm cache found; using the configured npm registry."
            & $Npm.Source install --no-audit --no-fund
        }
        if ($LASTEXITCODE -ne 0) { throw "npm dependency installation failed in clients/web." }
    } finally { Pop-Location }
    Write-Host "Checking native desktop imports..."
    & $VenvPython -c "import nicegui, fastapi, uvicorn, webview, pyaudio, edge_tts, speech_recognition, pydub, langchain_core, langchain_groq, dotenv, clr; print('Python desktop runtime: OK')"
    if ($LASTEXITCODE -ne 0) { throw "Desktop runtime verification failed." }
    $Launcher = Join-Path $Root "START-SOVEREIGNOS-DESKTOP.bat"
$IconPath = Join-Path $Root "branding\sovereignos.ico"
if (-not (Test-Path -LiteralPath $IconPath -PathType Leaf)) { throw "The SovereignOS brand icon is missing from the installation package." }
    $Shell = New-Object -ComObject WScript.Shell
    $Desktop = [Environment]::GetFolderPath("Desktop")
    $StartMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
    foreach ($Destination in @($Desktop, $StartMenu)) {
        $ShortcutPath = Join-Path $Destination "SovereignOS.lnk"
        $Shortcut = $Shell.CreateShortcut($ShortcutPath)
        $Shortcut.TargetPath = $Launcher
        $Shortcut.WorkingDirectory = $Root
        $Shortcut.Description = "Launch SovereignOS desktop"
        $Shortcut.IconLocation = "$IconPath,0"
        $Shortcut.Save()
        Write-Host "Shortcut created: $ShortcutPath"
    }
    Write-Host "SovereignOS desktop setup completed." -ForegroundColor Green
    Write-Host "Launch from the desktop shortcut or START-SOVEREIGNOS-DESKTOP.bat."
    Write-Host "Setup log: $Log"
} catch {
    Write-Host "SETUP FAILED: $($_.Exception.Message)" -ForegroundColor Red
    throw
} finally { Stop-Transcript | Out-Null }
