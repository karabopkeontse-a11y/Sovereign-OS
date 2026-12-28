[CmdletBinding()]
param([string]$WorkspaceRoot = "")
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Identity = Get-ItemProperty -Path "HKCU:\Software\SovereignOS\Installations\Current" -ErrorAction SilentlyContinue
$RegisteredWorkspace = if ($Identity -and $Identity.WorkspaceDir) { [Environment]::ExpandEnvironmentVariables([string]$Identity.WorkspaceDir) } else { "" }
$WorkspaceRoot = if ($WorkspaceRoot) { $WorkspaceRoot } elseif ($RegisteredWorkspace) { $RegisteredWorkspace } elseif ($env:SOVEREIGN_WORKSPACE_DIR) { $env:SOVEREIGN_WORKSPACE_DIR } elseif ($env:SOVEREIGN_WORKSPACE_ROOT) { $env:SOVEREIGN_WORKSPACE_ROOT } else { Join-Path $ProjectRoot "sovereign_workspace" }
$PidPath = Join-Path $WorkspaceRoot "runtime\llama.cpp\managed\server.pid"
if (-not (Test-Path -LiteralPath $PidPath -PathType Leaf)) { return @{ state="stopped"; message="Local Brain is not managed or is already stopped." } }
$serverPid = 0
if (-not [int]::TryParse((Get-Content -LiteralPath $PidPath -Raw).Trim(), [ref]$serverPid) -or $serverPid -le 0) { Remove-Item -LiteralPath $PidPath -Force; throw "Local Brain process record is invalid and was cleared." }
$process = Get-CimInstance Win32_Process -Filter "ProcessId = $serverPid" -ErrorAction SilentlyContinue
if ($process -and $process.CommandLine -match "Start-SovereignOS-LocalModel\.ps1") {
  # The recorded PID is the hidden PowerShell supervisor; terminate its child tree too
  # so llama-server.exe cannot survive as an orphaned inference process.
  $taskkill = Join-Path $env:SystemRoot "System32\taskkill.exe"
  & $taskkill /PID $serverPid /T /F | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "Windows could not stop the managed Local Brain process tree." }
}
elseif ($process) { throw "The recorded process no longer identifies the SovereignOS Local Brain launcher. It was not stopped." }
Remove-Item -LiteralPath $PidPath -Force
return @{ state="stopped"; message="Managed Local Brain process stopped. Model files and workspace data were preserved." }
