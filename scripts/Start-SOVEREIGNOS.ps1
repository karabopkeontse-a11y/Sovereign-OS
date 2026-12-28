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

try {
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
    "[$(Get-Date -Format o)] Launcher started; resolving installation identity." | Add-Content -Encoding UTF8 $LauncherLog
    $Identity = Get-ItemProperty -Path $IdentityKey -ErrorAction SilentlyContinue
    $RegisteredWorkspace = if ($Identity -and $Identity.WorkspaceDir) {
        [Environment]::ExpandEnvironmentVariables([string]$Identity.WorkspaceDir)
    } else { "" }

    # Reconcile the registered path against known legacy locations before
    # creating anything. An empty newly registered folder must never shadow
    # an older populated workspace.
    $LegacyCandidates = @()
    if ($env:SystemDrive) {
        $LegacySystemWorkspace = Join-Path $env:SystemDrive ("SovereignOS" + [IO.Path]::DirectorySeparatorChar + "sovereign_workspace")
        $LegacyCandidates += $LegacySystemWorkspace
    }
    if ($env:USERPROFILE) {
        $LegacyUserWorkspace = Join-Path $env:USERPROFILE ("SovereignOS" + [IO.Path]::DirectorySeparatorChar + "sovereign_workspace")
        $LegacyCandidates += $LegacyUserWorkspace
    }
    $LegacyCandidates += (Join-Path $Root "sovereign_workspace")
    $DefaultWorkspace = Join-Path $env:LOCALAPPDATA "SovereignOS\Data\sovereign_workspace"
    $CandidatePaths = @()
    if ($RegisteredWorkspace) { $CandidatePaths += $RegisteredWorkspace }
    $CandidatePaths += $LegacyCandidates
    $CandidatePaths += $DefaultWorkspace
    $CandidatePaths = @($CandidatePaths | Where-Object { $_ } | ForEach-Object {
        [Environment]::ExpandEnvironmentVariables([string]$_)
    } | Select-Object -Unique)

    $PopulatedCandidates = @()
    foreach ($Candidate in $CandidatePaths) {
        if (Test-Path -LiteralPath $Candidate -PathType Container) {
            if (Get-ChildItem -LiteralPath $Candidate -Force -ErrorAction SilentlyContinue | Select-Object -First 1) {
                $PopulatedCandidates += (Resolve-Path -LiteralPath $Candidate).Path
            }
        }
    }
    $PopulatedCandidates = @($PopulatedCandidates | Select-Object -Unique)

    # Present a real choice whenever more than one populated workspace exists.
    # All candidates remain untouched; the selected path alone becomes active.
    $ApplicationWorkspace = [IO.Path]::GetFullPath((Join-Path $Root "sovereign_workspace")).TrimEnd('\')
    $RegisteredWorkspacePopulated = $false
    if ($RegisteredWorkspace -and (Test-Path -LiteralPath $RegisteredWorkspace -PathType Container)) {
        $RegisteredWorkspacePopulated = [bool](Get-ChildItem -LiteralPath $RegisteredWorkspace -Force -ErrorAction SilentlyContinue | Select-Object -First 1)
    }
    $WorkspaceChoices = @($PopulatedCandidates)
    if ($WorkspaceChoices.Count -gt 1) {
        Add-Type -AssemblyName System.Windows.Forms
        Add-Type -AssemblyName System.Drawing
        $ChoiceForm = New-Object System.Windows.Forms.Form
        $ChoiceForm.Text = "Choose your SovereignOS workspace"
        $ChoiceForm.StartPosition = "CenterScreen"
        $ChoiceForm.Size = New-Object System.Drawing.Size(760, 430)
        $ChoiceForm.MinimumSize = New-Object System.Drawing.Size(650, 380)
        $ChoiceForm.MaximizeBox = $false
        $ChoiceForm.MinimizeBox = $false
        $ChoiceForm.FormBorderStyle = "FixedDialog"
        $Heading = New-Object System.Windows.Forms.Label
        $Heading.Text = "More than one workspace contains data."
        $Heading.Font = New-Object System.Drawing.Font("Segoe UI", 14, [System.Drawing.FontStyle]::Bold)
        $Heading.Location = New-Object System.Drawing.Point(20, 18)
        $Heading.Size = New-Object System.Drawing.Size(700, 30)
        $ChoiceForm.Controls.Add($Heading)
        $Description = New-Object System.Windows.Forms.Label
        $Description.Text = "Choose which workspace SovereignOS should open. Other workspaces will be kept exactly as they are; nothing will be merged or deleted."
        $Description.Font = New-Object System.Drawing.Font("Segoe UI", 9)
        $Description.Location = New-Object System.Drawing.Point(22, 55)
        $Description.Size = New-Object System.Drawing.Size(700, 42)
        $ChoiceForm.Controls.Add($Description)
        $WorkspaceList = New-Object System.Windows.Forms.ListBox
        $WorkspaceList.Font = New-Object System.Drawing.Font("Segoe UI", 9)
        $WorkspaceList.Location = New-Object System.Drawing.Point(22, 105)
        $WorkspaceList.Size = New-Object System.Drawing.Size(700, 205)
        $WorkspaceList.HorizontalScrollbar = $true
        foreach ($Candidate in $WorkspaceChoices) {
            $Label = $Candidate
            if ($RegisteredWorkspacePopulated -and [IO.Path]::GetFullPath($Candidate).TrimEnd('\') -eq [IO.Path]::GetFullPath($RegisteredWorkspace).TrimEnd('\')) {
                $Label = "[CURRENT WORKSPACE] " + $Candidate
            } elseif ([IO.Path]::GetFullPath($Candidate).TrimEnd('\') -eq $ApplicationWorkspace) {
                $Label = "[LEGACY APP FOLDER] " + $Candidate
            }
            [void]$WorkspaceList.Items.Add($Label)
        }
        $WorkspaceList.SelectedIndex = 0
        $ChoiceForm.Controls.Add($WorkspaceList)
        $KeepNote = New-Object System.Windows.Forms.Label
        $KeepNote.Text = "Tip: You can keep both. Selecting one only changes the active workspace; the others remain on disk."
        $KeepNote.Font = New-Object System.Drawing.Font("Segoe UI", 8)
        $KeepNote.Location = New-Object System.Drawing.Point(22, 318)
        $KeepNote.Size = New-Object System.Drawing.Size(700, 24)
        $ChoiceForm.Controls.Add($KeepNote)
        $UseButton = New-Object System.Windows.Forms.Button
        $UseButton.Text = "Use selected workspace"
        $UseButton.Size = New-Object System.Drawing.Size(175, 32)
        $UseButton.Location = New-Object System.Drawing.Point(365, 350)
        $UseButton.DialogResult = [System.Windows.Forms.DialogResult]::OK
        $ChoiceForm.Controls.Add($UseButton)
        $CancelButton = New-Object System.Windows.Forms.Button
        $CancelButton.Text = "Cancel"
        $CancelButton.Size = New-Object System.Drawing.Size(100, 32)
        $CancelButton.Location = New-Object System.Drawing.Point(550, 350)
        $CancelButton.DialogResult = [System.Windows.Forms.DialogResult]::Cancel
        $ChoiceForm.Controls.Add($CancelButton)
        $ChoiceForm.AcceptButton = $UseButton
        $ChoiceForm.CancelButton = $CancelButton
        $ChoiceResult = $ChoiceForm.ShowDialog()
        if ($ChoiceResult -ne [System.Windows.Forms.DialogResult]::OK -or $WorkspaceList.SelectedIndex -lt 0) {
            "[$(Get-Date -Format o)] Workspace selection cancelled; installation identity and workspace data were not changed." | Add-Content -Encoding UTF8 $LauncherLog
            exit 0
        }
        $ExistingWorkspace = $WorkspaceChoices[$WorkspaceList.SelectedIndex]
        $ChoiceForm.Dispose()
        if (-not (Test-Path -LiteralPath $ExistingWorkspace -PathType Container)) {
            throw "The selected workspace is no longer available. No workspace identity was changed."
        }
        # Record the previous identity before committing the user's explicit choice.
        $PreviousWorkspace = if ($Identity -and $Identity.WorkspaceDir) { [string]$Identity.WorkspaceDir } else { "" }
        $PreviousConfig = if ($Identity -and $Identity.ConfigDir) { [string]$Identity.ConfigDir } else { "" }
        "[$(Get-Date -Format o)] Workspace choice: previous='$PreviousWorkspace'; selected='$ExistingWorkspace'; previous config='$PreviousConfig'. Other candidates retained untouched: $(($WorkspaceChoices | Where-Object { $_ -ne $ExistingWorkspace }) -join '; ')" | Add-Content -Encoding UTF8 $LauncherLog
        New-Item -Path $IdentityKey -Force | Out-Null
        New-ItemProperty -Path $IdentityKey -Name "InstallPath" -Value $Root -PropertyType String -Force | Out-Null
        New-ItemProperty -Path $IdentityKey -Name "WorkspaceDir" -Value $ExistingWorkspace -PropertyType String -Force | Out-Null
        New-ItemProperty -Path $IdentityKey -Name "ConfigDir" -Value (Split-Path -Parent $ExistingWorkspace) -PropertyType String -Force | Out-Null
    } elseif ($WorkspaceChoices.Count -eq 1) {
        $ExistingWorkspace = $WorkspaceChoices[0]
        if (-not $RegisteredWorkspace -or [IO.Path]::GetFullPath($RegisteredWorkspace).TrimEnd('\') -ne [IO.Path]::GetFullPath($ExistingWorkspace).TrimEnd('\')) {
            New-Item -Path $IdentityKey -Force | Out-Null
            New-ItemProperty -Path $IdentityKey -Name "InstallPath" -Value $Root -PropertyType String -Force | Out-Null
            New-ItemProperty -Path $IdentityKey -Name "WorkspaceDir" -Value $ExistingWorkspace -PropertyType String -Force | Out-Null
            New-ItemProperty -Path $IdentityKey -Name "ConfigDir" -Value (Split-Path -Parent $ExistingWorkspace) -PropertyType String -Force | Out-Null
            "[$(Get-Date -Format o)] Recovered the sole populated workspace and updated installation identity: $ExistingWorkspace" | Add-Content -Encoding UTF8 $LauncherLog
        }
    } elseif ($RegisteredWorkspace) {
        if (-not (Test-Path -LiteralPath $RegisteredWorkspace -PathType Container)) {
            throw "The registered SovereignOS workspace is missing: $RegisteredWorkspace. Setup repair is required; no replacement workspace was created."
        }
        $ExistingWorkspace = $RegisteredWorkspace
    } else {
        $ExistingWorkspace = $DefaultWorkspace
        New-Item -ItemType Directory -Force -Path $ExistingWorkspace | Out-Null
        New-Item -Path $IdentityKey -Force | Out-Null
        New-ItemProperty -Path $IdentityKey -Name "InstallPath" -Value $Root -PropertyType String -Force | Out-Null
        New-ItemProperty -Path $IdentityKey -Name "WorkspaceDir" -Value $ExistingWorkspace -PropertyType String -Force | Out-Null
        New-ItemProperty -Path $IdentityKey -Name "ConfigDir" -Value (Split-Path -Parent $ExistingWorkspace) -PropertyType String -Force | Out-Null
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

    # User-scoped model settings are written by the local-model installer.
    # Explorer may still hold an older environment snapshot, so hydrate these
    # values into this launcher process before the API child process is created.
    $UserEnvironment = Get-ItemProperty -Path "HKCU:\Environment" -ErrorAction SilentlyContinue
    foreach ($Name in @("LLAMACPP_API_KEY", "LLAMACPP_MODEL", "LLAMACPP_BASE_URL", "LLAMACPP_SERVER_PATH", "LLAMACPP_MAX_TOKENS", "SOVEREIGN_MODEL_ORDER")) {
        $Value = if ($UserEnvironment) { [string]$UserEnvironment.$Name } else { "" }
        if (-not [string]::IsNullOrWhiteSpace($Value)) {
            [Environment]::SetEnvironmentVariable($Name, $Value, "Process")
        }
    }
    $LogDir = Join-Path $ExistingWorkspace "logs"
    # Each launch owns its log files. Reusing fixed filenames and deleting them
    # can fail when a previous child process or log viewer still holds a handle.
    $LaunchId = "{0}-{1}" -f (Get-Date -Format "yyyyMMdd-HHmmss-fff"), $PID
    $Stdout = Join-Path $LogDir ("desktop-runtime-" + $LaunchId + ".stdout.log")
    $Stderr = Join-Path $LogDir ("desktop-runtime-" + $LaunchId + ".stderr.log")
    $LauncherLog = Join-Path $LogDir "desktop-launcher.log"
    

    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
    "[$(Get-Date -Format o)] Launcher started. Root: $Root; workspace: $ExistingWorkspace" | Add-Content -Encoding UTF8 $LauncherLog

    # Do not advertise a local model candidate to the router unless its server
    # is already healthy. The user starts it explicitly to avoid unexpected
    # memory pressure on 4 GB devices.
    if ($env:LLAMACPP_MODEL) {
        try {
            $LocalHealth = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:8080/health" -TimeoutSec 2
            if ($LocalHealth.StatusCode -ne 200) { throw "Local model health endpoint returned HTTP $($LocalHealth.StatusCode)." }
            "[$(Get-Date -Format o)] Local llama.cpp server health check passed; local model routing enabled." | Add-Content -Encoding UTF8 $LauncherLog
        } catch {
            foreach ($Name in @("LLAMACPP_API_KEY", "LLAMACPP_MODEL", "LLAMACPP_BASE_URL", "LLAMACPP_SERVER_PATH", "LLAMACPP_MAX_TOKENS")) {
                [Environment]::SetEnvironmentVariable($Name, $null, "Process")
            }
            "[$(Get-Date -Format o)] Local model is installed but not running; local candidate disabled for this session. Start scripts\Start-SovereignOS-LocalModel.ps1 before launching SovereignOS to enable it." | Add-Content -Encoding UTF8 $LauncherLog
        }
    }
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
    "[$(Get-Date -Format o)] Runtime logs: $Stdout ; $Stderr" | Add-Content -Encoding UTF8 $LauncherLog
    $Arguments = '-u "' + (Join-Path $Root "sovereign_os_ultimate.py") + '"'
    $Process = Start-Process -FilePath $Python -ArgumentList $Arguments -WorkingDirectory $Root -PassThru -Wait -WindowStyle Hidden -RedirectStandardOutput $Stdout -RedirectStandardError $Stderr
    "[$(Get-Date -Format o)] SovereignOS process exited with code $($Process.ExitCode)." | Add-Content -Encoding UTF8 $LauncherLog
    if ($Process.ExitCode -ne 0) { Show-Failure "SovereignOS exited with code $($Process.ExitCode). Review the current launch logs in the active workspace logs folder." ; exit $Process.ExitCode }
} catch {
    try { New-Item -ItemType Directory -Force -Path $LogDir | Out-Null; "[$(Get-Date -Format o)] ERROR: $($_.Exception.Message)" | Add-Content -Encoding UTF8 $LauncherLog } catch {}
    Show-Failure $_.Exception.Message
    exit 1
}
