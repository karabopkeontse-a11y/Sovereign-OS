[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$LogDir = Join-Path $Root "sovereign_workspace\logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$Log = Join-Path $LogDir "one-click-install.log"
Start-Transcript -Path $Log -Append | Out-Null

function Refresh-ProcessPath {
    $machinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = @($machinePath, $userPath) -join ";"
}

function Test-Python311 {
    $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($launcher) {
        & $launcher.Source -3.11 -c "import sys; assert sys.version_info[:2] == (3,11)"
        return ($LASTEXITCODE -eq 0)
    }
    $python = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($python) {
        & $python.Source -c "import sys; assert sys.version_info[:2] == (3,11)"
        return ($LASTEXITCODE -eq 0)
    }
    return $false
}

function Test-NodeLtsRuntime {
    $node = Get-Command node.exe -ErrorAction SilentlyContinue
    $npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
    if (-not $node -or -not $npm) { return $false }

    & $node.Source -e "const major=Number(process.versions.node.split('.')[0]); if (major < 20) process.exit(1)"
    if ($LASTEXITCODE -ne 0) { return $false }

    & $npm.Source --version *> $null
    return ($LASTEXITCODE -eq 0)
}

function Invoke-WingetInstall {
    param([Parameter(Mandatory=$true)][string]$PackageId)
    $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
    if (-not $winget) {
        throw "A required dependency ($PackageId) is missing and Windows Package Manager (winget) is unavailable. Install or update Microsoft's App Installer, then rerun setup."
    }
    & $winget.Source install --id $PackageId --exact --silent --accept-package-agreements --accept-source-agreements --disable-interactivity
    $exitCode = $LASTEXITCODE
    Refresh-ProcessPath
    return $exitCode
}

try {
    Write-Host "=== SovereignOS one-click Windows setup ===" -ForegroundColor Cyan
    if (-not [Environment]::Is64BitOperatingSystem) {
        throw "SovereignOS desktop currently requires 64-bit Windows."
    }

    if (-not (Test-Python311)) {
        Write-Host "Preparing Python 3.11 x64 automatically..."
        $installExit = Invoke-WingetInstall -PackageId "Python.Python.3.11"
        if ($installExit -ne 0) { throw "Automatic Python 3.11 installation failed (winget exit $installExit)." }
        if (-not (Test-Python311)) {
            throw "Python 3.11 installation completed but is not visible yet. Restart Windows once, then rerun this installer; existing project files are safe."
        }
    } else {
        Write-Host "Python 3.11: already available."
    }

    if (-not (Get-Command ffmpeg.exe -ErrorAction SilentlyContinue)) {
        Write-Host "Preparing FFmpeg for audio decoding..."
        $installExit = Invoke-WingetInstall -PackageId "Gyan.FFmpeg"
        if ($installExit -ne 0) { throw "Automatic FFmpeg installation failed (winget exit $installExit)." }
        if (-not (Get-Command ffmpeg.exe -ErrorAction SilentlyContinue)) {
            throw "FFmpeg installation completed but is not visible yet. Restart Windows once, then rerun this installer."
        }
    } else {
        Write-Host "FFmpeg: already available."
    }

    if (-not (Test-NodeLtsRuntime)) {
        Write-Host "Preparing Node.js LTS automatically..."
        $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
        if (-not $winget) {
            throw "Node.js LTS or npm is missing and winget is unavailable. Install Node.js LTS, reopen PowerShell, and rerun setup."
        }
        & $winget.Source install --id OpenJS.NodeJS.LTS --exact --silent --accept-package-agreements --accept-source-agreements --disable-interactivity
        $nodeInstallExit = $LASTEXITCODE
        # winget can return a non-zero "no applicable upgrade" code when a
        # compatible Node.js installation already exists. Validate the actual
        # runtime after refreshing PATH before treating that result as fatal.
        Refresh-ProcessPath
        if (-not (Test-NodeLtsRuntime)) {
            $nodeVersion = "unavailable"
            $npmVersion = "unavailable"
            $nodeCommand = Get-Command node.exe -ErrorAction SilentlyContinue
            $npmCommand = Get-Command npm.cmd -ErrorAction SilentlyContinue
            if ($nodeCommand) { $nodeVersion = (& $nodeCommand.Source --version 2>&1 | Out-String).Trim() }
            if ($npmCommand) { $npmVersion = (& $npmCommand.Source --version 2>&1 | Out-String).Trim() }
            throw "Node.js LTS is not ready after installation attempt (winget exit $nodeInstallExit; node=$nodeVersion; npm=$npmVersion). Install or repair Node.js LTS, reopen PowerShell, and rerun setup."
        }
        if ($nodeInstallExit -eq 0) {
            Write-Host "Node.js LTS and npm: installed and verified."
        } else {
            Write-Host "Node.js and npm: existing compatible runtime verified; winget reported no applicable upgrade (exit $nodeInstallExit)."
        }
    } else {
        Write-Host "Node.js and npm: already available."
    }

    $SetupScript = Join-Path $PSScriptRoot "Install-SovereignOS-Desktop.ps1"
    if (-not (Test-Path $SetupScript)) { throw "The existing desktop setup script is missing: $SetupScript" }

    Write-Host "Runtime prerequisites are ready. Preparing the SovereignOS application..."
    & powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File $SetupScript
    if ($LASTEXITCODE -ne 0) { throw "SovereignOS application setup failed (exit $LASTEXITCODE). Review desktop-install.log." }

    Write-Host ""
    Write-Host "SovereignOS setup completed. A desktop shortcut and Start Menu entry are ready." -ForegroundColor Green
    Write-Host "For this device, keep the first graphics compatibility launch controlled; setup has not changed GPU drivers or graphics settings."
    Write-Host "Setup log: $Log"
} catch {
    Write-Host ""
    Write-Host "ONE-CLICK SETUP DID NOT COMPLETE: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "No existing .venv was deleted or replaced by this bootstrapper."
    Write-Host "Log: $Log"
    throw
} finally {
    Stop-Transcript | Out-Null
}
