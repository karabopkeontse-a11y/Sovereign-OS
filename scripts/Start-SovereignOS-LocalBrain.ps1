[CmdletBinding()]
param([string]$WorkspaceRoot = "", [int]$StartupTimeoutSeconds = 45, [int]$MinimumFreeMemoryMB = 1792)
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Identity = Get-ItemProperty -Path "HKCU:\Software\SovereignOS\Installations\Current" -ErrorAction SilentlyContinue
$RegisteredWorkspace = if ($Identity -and $Identity.WorkspaceDir) { [Environment]::ExpandEnvironmentVariables([string]$Identity.WorkspaceDir) } else { "" }
$WorkspaceRoot = if ($WorkspaceRoot) { $WorkspaceRoot } elseif ($RegisteredWorkspace) { $RegisteredWorkspace } elseif ($env:SOVEREIGN_WORKSPACE_DIR) { $env:SOVEREIGN_WORKSPACE_DIR } elseif ($env:SOVEREIGN_WORKSPACE_ROOT) { $env:SOVEREIGN_WORKSPACE_ROOT } else { Join-Path $ProjectRoot "sovereign_workspace" }
if (-not (Test-Path -LiteralPath $WorkspaceRoot -PathType Container)) { throw "Registered SovereignOS workspace is missing; no detached model store was created." }
$StateRoot = Join-Path $WorkspaceRoot "runtime\llama.cpp\managed"
$PidPath = Join-Path $StateRoot "server.pid"
$StdoutPath = Join-Path $StateRoot "server.stdout.log"
$StderrPath = Join-Path $StateRoot "server.stderr.log"
$ServerScript = Join-Path $PSScriptRoot "Start-SovereignOS-LocalModel.ps1"
if (-not (Test-Path -LiteralPath $ServerScript -PathType Leaf)) { throw "Local Brain server script is missing." }
if ([string]::IsNullOrWhiteSpace($env:LLAMACPP_API_KEY)) {
  $userEnvironment = Get-ItemProperty -Path "HKCU:\Environment" -ErrorAction SilentlyContinue
  if ($userEnvironment) {
    $env:LLAMACPP_API_KEY = [string]$userEnvironment.LLAMACPP_API_KEY
    if ([string]::IsNullOrWhiteSpace($env:LLAMACPP_MODEL)) {
      $env:LLAMACPP_MODEL = [string]$userEnvironment.LLAMACPP_MODEL
    }
  }
}
$ExpectedModel = if ($env:LLAMACPP_MODEL) { [string]$env:LLAMACPP_MODEL } else { "Qwen3.5-0.8B-Q4_0" }
function Test-LocalBrainReady {
  if ([string]::IsNullOrWhiteSpace($env:LLAMACPP_API_KEY)) { return $false }
  try {
    $headers = @{ Authorization = "Bearer $env:LLAMACPP_API_KEY" }
    $response = Invoke-RestMethod -Uri "http://127.0.0.1:8080/v1/models" -Headers $headers -Method Get -TimeoutSec 2
    return (@($response.data | Where-Object { $_.id -eq $ExpectedModel }).Count -gt 0)
  } catch { return $false }
}
New-Item -ItemType Directory -Force -Path $StateRoot | Out-Null
if (Test-LocalBrainReady) { return @{ state="responding"; endpoint="http://127.0.0.1:8080/v1"; model=$ExpectedModel; managed=$false; message="The expected local model is already responding. It was not replaced." } }
if (Test-Path -LiteralPath $PidPath) {
  $oldPid = 0
  [void][int]::TryParse((Get-Content -LiteralPath $PidPath -Raw).Trim(), [ref]$oldPid)
  if ($oldPid -gt 0 -and (Get-Process -Id $oldPid -ErrorAction SilentlyContinue)) { throw "A managed Local Brain process is already running but is not healthy. Inspect its diagnostics before retrying." }
  Remove-Item -LiteralPath $PidPath -Force
}
$os = Get-CimInstance Win32_OperatingSystem
$freeMemoryMB = [math]::Floor(([double]$os.FreePhysicalMemory) / 1024)
if ($freeMemoryMB -lt $MinimumFreeMemoryMB) { return @{ state="deferred_low_memory"; free_memory_mb=$freeMemoryMB; required_free_memory_mb=$MinimumFreeMemoryMB; message="Local Brain was not started because Windows has insufficient free memory. Close other apps and retry; SovereignOS remains available." } }
if ([string]::IsNullOrWhiteSpace($env:LLAMACPP_API_KEY)) {
  $userEnvironment = Get-ItemProperty -Path "HKCU:\Environment" -ErrorAction SilentlyContinue
  if ($userEnvironment) { $env:LLAMACPP_API_KEY = [string]$userEnvironment.LLAMACPP_API_KEY }
}
if ([string]::IsNullOrWhiteSpace($env:LLAMACPP_API_KEY)) { throw "Local Brain is not configured. Complete the verified local-model setup first." }
$arguments = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $ServerScript + '" -WorkspaceRoot "' + $WorkspaceRoot.Replace('"','""') + '"'
$process = Start-Process -FilePath (Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe") -ArgumentList $arguments -WindowStyle Hidden -PassThru -RedirectStandardOutput $StdoutPath -RedirectStandardError $StderrPath
Set-Content -LiteralPath $PidPath -Value $process.Id -Encoding ASCII
$deadline = (Get-Date).AddSeconds([math]::Max(5, [math]::Min(180, $StartupTimeoutSeconds)))
while ((Get-Date) -lt $deadline) {
  Start-Sleep -Milliseconds 750
  if (-not (Get-Process -Id $process.Id -ErrorAction SilentlyContinue)) { Remove-Item -LiteralPath $PidPath -Force -ErrorAction SilentlyContinue; throw "Local Brain exited during startup. Review its workspace runtime diagnostics." }
  if (Test-LocalBrainReady) { return @{ state="responding"; endpoint="http://127.0.0.1:8080/v1"; managed=$true; process_id=$process.Id; message="Local Brain is running privately in the background." } }
}
Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $PidPath -Force -ErrorAction SilentlyContinue
throw "Local Brain did not become ready before the startup deadline. The managed process was stopped; diagnostics were preserved."
