[CmdletBinding()]
param([switch]$SkipRuntimeInstall, [string]$WorkspaceRoot = "")
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Net.Http

$ModelName = "Qwen3.5-0.8B-Q4_0.gguf"
$ModelRevision = "9447f74101aeb4e93621884dfa36ee8effb8831b"
$ModelUrl = "https://huggingface.co/ggml-org/Qwen3.5-0.8B-GGUF/resolve/$ModelRevision/$ModelName"
$ExpectedSha256 = "57d1997790d1744fba5b40a7317df71ea5e2acee28c47e78f0cce39c0703f8cf"
$ExpectedBytes = 590000000
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$WorkspaceWasExplicit = -not [string]::IsNullOrWhiteSpace($WorkspaceRoot) -or
  -not [string]::IsNullOrWhiteSpace($env:SOVEREIGN_WORKSPACE_DIR) -or
  -not [string]::IsNullOrWhiteSpace($env:SOVEREIGN_WORKSPACE_ROOT)
$WorkspaceRoot = if ($WorkspaceRoot) { $WorkspaceRoot } elseif ($env:SOVEREIGN_WORKSPACE_DIR) { $env:SOVEREIGN_WORKSPACE_DIR } elseif ($env:SOVEREIGN_WORKSPACE_ROOT) { $env:SOVEREIGN_WORKSPACE_ROOT } else { Join-Path $ProjectRoot "sovereign_workspace" }
$ModelDirectory = Join-Path $WorkspaceRoot "models"
$ModelPath = Join-Path $ModelDirectory $ModelName
$PartialPath = "$ModelPath.partial"

function Refresh-ProcessPath {
  $machinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
  $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
  $env:Path = @($machinePath, $userPath) -join ";"
}

function Test-LlamaServer {
  Refresh-ProcessPath
  $command = Get-Command llama-server.exe -ErrorAction SilentlyContinue
  if (-not $command) { return $false }
  & $command.Source --version *> $null
  return ($LASTEXITCODE -eq 0)
}

Write-Host "SovereignOS Local Intelligence setup" -ForegroundColor Cyan
Write-Host "Qwen3.5 0.8B Q4_0 GGUF; approximately 563 MB"
Write-Host "Destination: $ModelPath"
if (-not (Test-Path -LiteralPath $WorkspaceRoot -PathType Container)) {
  if ($WorkspaceWasExplicit) {
    throw "Selected workspace does not exist; refusing to create a detached model store: $WorkspaceRoot"
  }
  New-Item -ItemType Directory -Force -Path $WorkspaceRoot | Out-Null
}
New-Item -ItemType Directory -Force -Path $ModelDirectory | Out-Null

if (Test-Path -LiteralPath $ModelPath) {
  $existingHash = (Get-FileHash -LiteralPath $ModelPath -Algorithm SHA256).Hash.ToLowerInvariant()
  if ($existingHash -ne $ExpectedSha256) { throw "Existing model failed SHA-256 verification; file left untouched: $ModelPath" }
  Write-Host "Verified model already exists." -ForegroundColor Green
} else {
  if (Test-Path -LiteralPath $PartialPath) { Remove-Item -LiteralPath $PartialPath -Force }
  Write-Host "Downloading pinned model from Hugging Face..." -ForegroundColor Yellow
  $client = $null
  $response = $null
  $inputStream = $null
  $outputStream = $null
  try {
    $client = [System.Net.Http.HttpClient]::new()
    $client.Timeout = [System.Threading.Timeout]::InfiniteTimeSpan
    $response = $client.GetAsync($ModelUrl, [System.Net.Http.HttpCompletionOption]::ResponseHeadersRead).GetAwaiter().GetResult()
    $response.EnsureSuccessStatusCode()
    $inputStream = $response.Content.ReadAsStreamAsync().GetAwaiter().GetResult()
    $outputStream = [System.IO.File]::Create($PartialPath)
    $buffer = New-Object byte[] (1024 * 1024)
    while (($read = $inputStream.Read($buffer, 0, $buffer.Length)) -gt 0) {
      $outputStream.Write($buffer, 0, $read)
    }
    $outputStream.Flush()
  } catch {
    if (Test-Path -LiteralPath $PartialPath) { Remove-Item -LiteralPath $PartialPath -Force }
    throw
  } finally {
    if ($outputStream) { $outputStream.Dispose() }
    if ($inputStream) { $inputStream.Dispose() }
    if ($response) { $response.Dispose() }
    if ($client) { $client.Dispose() }
  }

  try {
    $actualLength = (Get-Item -LiteralPath $PartialPath).Length
    if ($actualLength -lt $ExpectedBytes) { throw "Downloaded model is unexpectedly small ($actualLength bytes)." }
    $actualHash = (Get-FileHash -LiteralPath $PartialPath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualHash -ne $ExpectedSha256) { throw "Model checksum mismatch; downloaded file was not promoted." }
    Move-Item -LiteralPath $PartialPath -Destination $ModelPath
    Write-Host "Model downloaded and SHA-256 verified." -ForegroundColor Green
  } catch {
    if (Test-Path -LiteralPath $PartialPath) { Remove-Item -LiteralPath $PartialPath -Force }
    throw
  }
}

if (-not (Test-LlamaServer)) {
  if ($SkipRuntimeInstall) {
    throw "llama-server.exe is unavailable. Remove -SkipRuntimeInstall or install the llama.cpp runtime before configuring local inference."
  }
  $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
  if (-not $winget) { throw "Windows Package Manager (winget) is unavailable. The verified model is retained; install llama.cpp and rerun this script." }
  Write-Host "Installing llama.cpp CPU-capable runtime..." -ForegroundColor Yellow
  & $winget.Source install --id ggml.llamacpp --exact --silent --accept-package-agreements --accept-source-agreements --disable-interactivity
  $installExit = $LASTEXITCODE
  if (-not (Test-LlamaServer)) {
    throw "llama.cpp installation could not be verified (winget exit $installExit). The verified model is retained; repair the runtime and rerun setup."
  }
  Write-Host "llama.cpp runtime verified." -ForegroundColor Green
}

[Environment]::SetEnvironmentVariable("LLAMACPP_MODEL", "Qwen3.5-0.8B-Q4_0", "User")
[Environment]::SetEnvironmentVariable("LLAMACPP_BASE_URL", "http://127.0.0.1:8080/v1", "User")
[Environment]::SetEnvironmentVariable("SOVEREIGN_MODEL_ORDER", "llamacpp,ollama,groq,openrouter,cloudflare,zai,sambanova,nvidia", "User")
Write-Host "Local model and llama.cpp runtime verified." -ForegroundColor Green
Write-Host "Start scripts/Start-SovereignOS-LocalModel.ps1, then restart SovereignOS."
Write-Host "Model stored under sovereign_workspace/models and preserved with workspace data."
