[CmdletBinding()]
param()
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$IdentityKey = "HKCU:\Software\SovereignOS\Installations\Current"
$LogDir = Join-Path $env:LOCALAPPDATA "SovereignOS\Logs"
$LauncherLog = Join-Path $LogDir "desktop-launcher.log"
function Show-Failure([string]$Message) {
    $body = $Message + [Environment]::NewLine + [Environment]::NewLine + "Diagnostics: " + $LauncherLog
    try {
        Add-Type -AssemblyName PresentationFramework
        [System.Windows.MessageBox]::Show($body, "SovereignOS could not start", "OK", "Error") | Out-Null
    } catch { Write-Error $body }
}
function Show-Notice([string]$Message) {
    try {
        Add-Type -AssemblyName PresentationFramework
        [System.Windows.MessageBox]::Show($Message, "SovereignOS", "OK", "Information") | Out-Null
    } catch { Write-Output $Message }
}

# A named mutex makes startup single-instance across desktop shortcuts, Start
# Menu launches and accidental double-clicks. Acquire it before touching either
# redirected runtime log so a second launcher cannot truncate or lock live logs.
$LauncherMutex = [System.Threading.Mutex]::new($false, 'Local\SovereignOS.DesktopLauncher')
$MutexAcquired = $false
try {
    try {
        $MutexAcquired = $LauncherMutex.WaitOne(40000)
    } catch [System.Threading.AbandonedMutexException] {
        # The previous launcher exited unexpectedly; ownership is granted here.
        $MutexAcquired = $true
    }
    if (-not $MutexAcquired) { Show-Notice "SovereignOS is already running or still shutting down. Wait a few seconds, then try again."; exit 0 }
} catch {
    $LauncherMutex.Dispose()
    throw
}

try {
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
    "[$(Get-Date -Format o)] Launcher started; resolving installation identity." | Add-Content -Encoding UTF8 $LauncherLog
    $Identity = Get-ItemProperty -Path $IdentityKey -ErrorAction SilentlyContinue
    $ExistingWorkspace = $null
    
    # The installer writes this persistent identity. It is authoritative and is
    # deliberately checked before any legacy compatibility discovery.
    if ($Identity -and $Identity.WorkspaceDir) {
        $ExistingWorkspace = [Environment]::ExpandEnvironmentVariables([string]$Identity.WorkspaceDir)
        if (-not (Test-Path -LiteralPath $ExistingWorkspace -PathType Container)) {
            throw "The registered SovereignOS workspace is missing: $ExistingWorkspace. Setup repair is required; no replacement workspace was created."
        }
        $ExistingWorkspace = (Resolve-Path -LiteralPath $ExistingWorkspace).Path
    } else {
        # One-time compatibility path for installations created before persistent
        # workspace registration existed. Refuse to guess if multiple populated
        # legacy workspaces are present.
        $LegacyCandidates = @()
        if ($env:SystemDrive) { $LegacyCandidates += (Join-Path $env:SystemDrive "SovereignOS\sovereign_workspace") }
        if ($env:USERPROFILE) { $LegacyCandidates += (Join-Path $env:USERPROFILE "SovereignOS\sovereign_workspace") }
        $LegacyCandidates += (Join-Path $Root "sovereign_workspace")
        $PopulatedCandidates = @()
        foreach ($Candidate in ($LegacyCandidates | Select-Object -Unique)) {
            if (Test-Path -LiteralPath $Candidate -PathType Container) {
                if (Get-ChildItem -LiteralPath $Candidate -Force -ErrorAction SilentlyContinue | Select-Object -First 1) {
                    $PopulatedCandidates += (Resolve-Path -LiteralPath $Candidate).Path
                }
            }
        }
        $PopulatedCandidates = @($PopulatedCandidates | Select-Object -Unique)
        if ($PopulatedCandidates.Count -gt 1) {
            throw "More than one populated legacy SovereignOS workspace was found. Setup must register the correct workspace before launch; no data was changed."
        }
        if ($PopulatedCandidates.Count -eq 1) {
            $ExistingWorkspace = $PopulatedCandidates[0]
        } else {
            $ExistingWorkspace = Join-Path $env:LOCALAPPDATA "SovereignOS\Data\sovereign_workspace"
        }
        New-Item -ItemType Directory -Force -Path $ExistingWorkspace | Out-Null
        New-Item -Path $IdentityKey -Force | Out-Null
        New-ItemProperty -Path $IdentityKey -Name "InstallPath" -Value $Root -PropertyType String -Force | Out-Null
        New-ItemProperty -Path $IdentityKey -Name "WorkspaceDir" -Value $ExistingWorkspace -PropertyType String -Force | Out-Null
        New-ItemProperty -Path $IdentityKey -Name "ConfigDir" -Value (Split-Path -Parent $ExistingWorkspace) -PropertyType String -Force | Out-Null
    }
    New-Item -ItemType Directory -Force -Path $ExistingWorkspace | Out-Null
    $env:SOVEREIGN_WORKSPACE_DIR = $ExistingWorkspace
    $env:SOVEREIGN_CONFIG_DIR = Split-Path -Parent $ExistingWorkspace
    $LogDir = Join-Path $ExistingWorkspace "logs"
    # Give every process attempt its own redirected logs. A stale handle from
    # another process, crash reporter or scanner must never block a new launch.
    $RunId = [Guid]::NewGuid().ToString('N')
    $Stdout = Join-Path $LogDir ("desktop-runtime." + $RunId + ".stdout.log")
    $Stderr = Join-Path $LogDir ("desktop-runtime." + $RunId + ".stderr.log")
    $LauncherLog = Join-Path $LogDir "desktop-launcher.log"
    

    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
    "[$(Get-Date -Format o)] Launcher started. Root: $Root; workspace: $ExistingWorkspace" | Add-Content -Encoding UTF8 $LauncherLog
    if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw "SovereignOS runtime files are incomplete. Open SovereignOS Setup and choose Repair. Your workspace remains untouched." }
    $Version = & $Python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
    if ($LASTEXITCODE -ne 0 -or $Version.Trim() -ne "3.11") { throw "The installed SovereignOS Python runtime is not valid. Open SovereignOS Setup and choose Repair." }
    $Check = & $Python -c "import importlib.util,sys; required=('nicegui','uvicorn','fastapi','webview','pyaudio','edge_tts','speech_recognition','pydub','langchain_core','langchain_groq','dotenv','clr'); missing=[name for name in required if importlib.util.find_spec(name) is None]; print(','.join(missing)); sys.exit(1 if missing else 0)"
    if ($LASTEXITCODE -ne 0) { throw "Required SovereignOS components are missing: $Check. Open SovereignOS Setup and choose Repair." }
    $Node = Get-Command node.exe -ErrorAction SilentlyContinue
    $Vite = Join-Path $Root "clients\web\node_modules\vite\bin\vite.js"
    if (-not $Node -or -not (Test-Path -LiteralPath $Vite -PathType Leaf)) { throw "SovereignOS web components are missing. Open SovereignOS Setup and choose Repair." }

    # Avoid the known WebView2 black-screen path on legacy Intel graphics.
    # This is a per-process compatibility flag only; no driver or system setting changes.
    try {
        $LegacyIntel = Get-CimInstance -ClassName Win32_VideoController -ErrorAction Stop |
            Where-Object { $_.Name -match 'Intel.*HD Graphics (4000|3000|[0-9]+)?' -and
                ($_.DriverVersion -match '^20\.19\.15\.' -or $_.Name -match 'HD Graphics (4000|3000)') } |
            Select-Object -First 1
        if ($LegacyIntel -and $env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS -notmatch '--disable-gpu') {
            $env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = (($env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS + " --disable-gpu").Trim())
            "[$(Get-Date -Format o)] Legacy Intel adapter detected ($($LegacyIntel.Name), driver $($LegacyIntel.DriverVersion)); WebView2 GPU compatibility mode enabled for this process." | Add-Content -Encoding UTF8 $LauncherLog
        }
    } catch {
        "[$(Get-Date -Format o)] Graphics compatibility detection unavailable; continuing with default WebView2 settings." | Add-Content -Encoding UTF8 $LauncherLog
    }

    $env:SOVEREIGN_NATIVE_WINDOW = "1"
    $env:PYTHONUTF8 = "1"
    "[$(Get-Date -Format o)] Preflight passed. Native WebView2 mode requested." | Add-Content -Encoding UTF8 $LauncherLog
    $Arguments = '-u "' + (Join-Path $Root "sovereign_os_ultimate.py") + '"'
    $Process = Start-Process -FilePath $Python -ArgumentList $Arguments -WorkingDirectory $Root -PassThru -Wait -WindowStyle Hidden -RedirectStandardOutput $Stdout -RedirectStandardError $Stderr
    "[$(Get-Date -Format o)] SovereignOS process exited with code $($Process.ExitCode)." | Add-Content -Encoding UTF8 $LauncherLog
    if ($Process.ExitCode -ne 0) { Show-Failure "SovereignOS exited with code $($Process.ExitCode). Review $Stderr and $Stdout." ; exit $Process.ExitCode }
} catch {
    try { New-Item -ItemType Directory -Force -Path $LogDir | Out-Null; "[$(Get-Date -Format o)] ERROR: $($_.Exception.Message)" | Add-Content -Encoding UTF8 $LauncherLog } catch {}
    Show-Failure $_.Exception.Message
    exit 1
} finally {
    if ($MutexAcquired) {
        try { $LauncherMutex.ReleaseMutex() } catch {}
    }
    $LauncherMutex.Dispose()
}
