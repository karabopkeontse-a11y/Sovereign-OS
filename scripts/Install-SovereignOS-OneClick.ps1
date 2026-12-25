[CmdletBinding()]
param(
    [string]$WorkspaceDir,
    [string]$ConfigDir
)

# The graphical installer passes its validated data paths before registry
# finalization so runtime failures can still trigger installer rollback.

$ErrorActionPreference = "Stop"
$LogDir = Join-Path $env:LOCALAPPDATA "SovereignOS\Logs"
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

function Test-FFmpegRuntime {
    $ffmpeg = Get-Command ffmpeg.exe -ErrorAction SilentlyContinue
    if (-not $ffmpeg) { return $false }
    & $ffmpeg.Source -version *> $null
    return ($LASTEXITCODE -eq 0)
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
    $Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
    if ($env:SOVEREIGNOS_INSTALLER_TEST -eq "fail") {
        throw "Simulated runtime preparation failure for installer acceptance testing."
    }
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
    Write-Host "=== SovereignOS one-click Windows setup ===" -ForegroundColor Cyan
    if (-not [Environment]::Is64BitOperatingSystem) {
        throw "SovereignOS desktop currently requires 64-bit Windows."
    }

    if (-not (Test-Python311)) {
        Write-Host "Preparing Python 3.11 x64 automatically..."
        $installExit = Invoke-WingetInstall -PackageId "Python.Python.3.11"
        Refresh-ProcessPath
        if (-not (Test-Python311)) {
            throw "Python 3.11 is not ready after the installation attempt (winget exit $installExit). Install or repair Python 3.11 x64, reopen PowerShell, and rerun setup; existing project files are safe."
        }
        if ($installExit -eq 0) {
            Write-Host "Python 3.11: installed and verified."
        } else {
            Write-Host "Python 3.11: existing compatible runtime verified; winget reported no applicable upgrade (exit $installExit)."
        }
    } else {
        Write-Host "Python 3.11: already available."
    }

    if (-not (Test-FFmpegRuntime)) {
        Write-Host "Preparing FFmpeg for audio decoding..."
        $installExit = Invoke-WingetInstall -PackageId "Gyan.FFmpeg"
        Refresh-ProcessPath
        if (-not (Test-FFmpegRuntime)) {
            throw "FFmpeg is not ready after the installation attempt (winget exit $installExit). Install or repair FFmpeg, reopen PowerShell, and rerun setup."
        }
        if ($installExit -eq 0) {
            Write-Host "FFmpeg: installed and verified."
        } else {
            Write-Host "FFmpeg: existing working runtime verified; winget reported no applicable upgrade (exit $installExit)."
        }
    } else {
        Write-Host "FFmpeg: already available and verified."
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
    & powershell.exe -NoLogo -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File $SetupScript -WorkspaceDir $WorkspaceDir -ConfigDir $ConfigDir
    if ($LASTEXITCODE -ne 0) { throw "SovereignOS application setup failed (exit $LASTEXITCODE). Review %LOCALAPPDATA%\\SovereignOS\\Logs\\desktop-install.log." }

    # Local inference is part of the standard install. A model/runtime failure must
    # not roll back the working desktop app or touch existing workspace data.
    $LocalModelInstaller = Join-Path $PSScriptRoot "Install-SovereignOS-LocalModel.ps1"
    if (Test-Path -LiteralPath $LocalModelInstaller) {
        try {
            & powershell.exe -NoLogo -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File $LocalModelInstaller -WorkspaceRoot $WorkspaceDir
            if ($LASTEXITCODE -ne 0) { throw "Local model setup exited with code $LASTEXITCODE." }
            Refresh-ProcessPath
        } catch {
            Write-Warning "SovereignOS desktop is installed, but local model setup needs attention: $($_.Exception.Message)"
            Write-Warning "Rerun scripts\\Install-SovereignOS-LocalModel.ps1 when an internet connection is available."
        }
    }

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
