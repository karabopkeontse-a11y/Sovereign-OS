[CmdletBinding()]
param([string]$ModelPath = "", [string]$ServerPath = "", [string]$WorkspaceRoot = "")
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Identity = Get-ItemProperty -Path "HKCU:\Software\SovereignOS\Installations\Current" -ErrorAction SilentlyContinue
$RegisteredWorkspace = if ($Identity -and $Identity.WorkspaceDir) {
  [Environment]::ExpandEnvironmentVariables([string]$Identity.WorkspaceDir)
} else { "" }
$WorkspaceRoot = if ($WorkspaceRoot) { $WorkspaceRoot } elseif ($RegisteredWorkspace) { $RegisteredWorkspace } elseif ($env:SOVEREIGN_WORKSPACE_DIR) { $env:SOVEREIGN_WORKSPACE_DIR } elseif ($env:SOVEREIGN_WORKSPACE_ROOT) { $env:SOVEREIGN_WORKSPACE_ROOT } else { Join-Path $ProjectRoot "sovereign_workspace" }
$UserEnvironment = Get-ItemProperty -Path "HKCU:\Environment" -ErrorAction SilentlyContinue
if ([string]::IsNullOrWhiteSpace($env:LLAMACPP_API_KEY) -and $UserEnvironment) {
  $env:LLAMACPP_API_KEY = [string]$UserEnvironment.LLAMACPP_API_KEY
}
if (-not (Test-Path -LiteralPath $WorkspaceRoot -PathType Container)) { throw "Registered SovereignOS workspace is missing: $WorkspaceRoot" }
if (-not $ModelPath) { $ModelPath = Join-Path $WorkspaceRoot "models\Qwen3.5-0.8B-Q4_0.gguf" }
if (-not $ServerPath -and $env:LLAMACPP_SERVER_PATH) { $ServerPath = $env:LLAMACPP_SERVER_PATH }
if (-not $ServerPath) { $ServerPath = Join-Path $WorkspaceRoot "runtime\llama.cpp\b13638\llama-server.exe" }
if (-not (Test-Path -LiteralPath $ServerPath -PathType Leaf)) { throw "llama-server.exe not found. Run the local-model installer first." }
if (-not (Test-Path -LiteralPath $ModelPath -PathType Leaf)) { throw "Local model missing: $ModelPath" }
$ExpectedModelSha256 = "57d1997790d1744fba5b40a7317df71ea5e2acee28c47e78f0cce39c0703f8cf"
$ActualModelSha256 = (Get-FileHash -LiteralPath $ModelPath -Algorithm SHA256).Hash.ToLowerInvariant()
if ($ActualModelSha256 -ne $ExpectedModelSha256) { throw "Local model SHA-256 verification failed; the model was not started: $ModelPath" }
$previousLocation = Get-Location
try {
  Set-Location -LiteralPath (Split-Path -Parent $ServerPath)
  & $ServerPath --version
  if ($LASTEXITCODE -ne 0) { throw "llama-server runtime verification failed." }
} finally { Set-Location $previousLocation }
if ([string]::IsNullOrWhiteSpace($env:LLAMACPP_API_KEY)) { throw "Local inference API key is missing. Rerun the local-model installer to provision a secure endpoint key." }
$env:LLAMA_API_KEY = $env:LLAMACPP_API_KEY
Write-Host "Starting authenticated local inference on 127.0.0.1:8080 (CPU-only, one slot). Keep this window open." -ForegroundColor Cyan
& $ServerPath --model $ModelPath --alias "Qwen3.5-0.8B-Q4_0" --host 127.0.0.1 --port 8080 --no-webui --ctx-size 2048 --threads 2 --threads-batch 2 --n-gpu-layers 0 --parallel 1
if ($LASTEXITCODE -ne 0) { throw "llama-server exited with code $LASTEXITCODE." }
