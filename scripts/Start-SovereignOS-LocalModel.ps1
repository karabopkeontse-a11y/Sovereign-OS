[CmdletBinding()]
param([string]$ModelPath = "")
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$WorkspaceRoot = if ($env:SOVEREIGN_WORKSPACE_DIR) { $env:SOVEREIGN_WORKSPACE_DIR } elseif ($env:SOVEREIGN_WORKSPACE_ROOT) { $env:SOVEREIGN_WORKSPACE_ROOT } else { Join-Path $ProjectRoot "sovereign_workspace" }
if (-not $ModelPath) { $ModelPath = Join-Path $WorkspaceRoot "models\Qwen3.5-0.8B-Q4_0.gguf" }
$Server = Get-Command llama-server.exe -ErrorAction SilentlyContinue
if (-not $Server) { throw "llama-server.exe not found. Run the local-model installer first." }
if (-not (Test-Path -LiteralPath $ModelPath)) { throw "Local model missing: $ModelPath" }
Write-Host "Starting local inference on 127.0.0.1:8080 (CPU-only). Keep this window open." -ForegroundColor Cyan
& $Server.Source --model $ModelPath --alias "Qwen3.5-0.8B-Q4_0" --host 127.0.0.1 --port 8080 --ctx-size 1024 --threads 2 --threads-batch 2 --n-gpu-layers 0 --parallel 1
if ($LASTEXITCODE -ne 0) { throw "llama-server exited with code $LASTEXITCODE." }