[CmdletBinding()]
param([string]$WorkspaceRoot = "", [switch]$RuntimeOnly)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Net.Http

$ModelName = "Qwen3.5-0.8B-Q4_0.gguf"
$ModelRevision = "9447f74101aeb4e93621884dfa36ee8effb8831b"
$ModelUrl = "https://huggingface.co/ggml-org/Qwen3.5-0.8B-GGUF/resolve/$ModelRevision/$ModelName"
$ExpectedSha256 = "57d1997790d1744fba5b40a7317df71ea5e2acee28c47e78f0cce39c0703f8cf"
# Exact byte length published by Hugging Face for this pinned GGUF object.
$ExpectedBytes = 563036064

# Pin the upstream CPU release and its GitHub-published SHA-256. This build
# includes runtime-selected CPU variants and never requires Vulkan/CUDA.
$RuntimeVersion = "b13638"
$RuntimeZipName = "llama-$RuntimeVersion-bin-win-cpu-x64.zip"
$RuntimeUrl = "https://github.com/ggml-org/llama.cpp/releases/download/$RuntimeVersion/$RuntimeZipName"
$RuntimeSha256 = "a95433848762a7c73f20f34df741c4b537e4b4b64b7807c09fd927f0ff731079"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Identity = Get-ItemProperty -Path "HKCU:\Software\SovereignOS\Installations\Current" -ErrorAction SilentlyContinue
$RegisteredWorkspace = if ($Identity -and $Identity.WorkspaceDir) {
  [Environment]::ExpandEnvironmentVariables([string]$Identity.WorkspaceDir)
} else { "" }
$WorkspaceWasExplicit = -not [string]::IsNullOrWhiteSpace($WorkspaceRoot) -or
  -not [string]::IsNullOrWhiteSpace($RegisteredWorkspace) -or
  -not [string]::IsNullOrWhiteSpace($env:SOVEREIGN_WORKSPACE_DIR) -or
  -not [string]::IsNullOrWhiteSpace($env:SOVEREIGN_WORKSPACE_ROOT)
$WorkspaceRoot = if ($WorkspaceRoot) { $WorkspaceRoot } elseif ($RegisteredWorkspace) { $RegisteredWorkspace } elseif ($env:SOVEREIGN_WORKSPACE_DIR) { $env:SOVEREIGN_WORKSPACE_DIR } elseif ($env:SOVEREIGN_WORKSPACE_ROOT) { $env:SOVEREIGN_WORKSPACE_ROOT } else { Join-Path $ProjectRoot "sovereign_workspace" }
$ModelDirectory = Join-Path $WorkspaceRoot "models"
$ModelPath = Join-Path $ModelDirectory $ModelName
$ModelPartialPath = "$ModelPath.partial"
$RuntimeRoot = Join-Path $WorkspaceRoot "runtime\llama.cpp"
$RuntimePath = Join-Path $RuntimeRoot $RuntimeVersion
$RuntimeZipPath = Join-Path $RuntimeRoot $RuntimeZipName
$RuntimeZipPartialPath = "$RuntimeZipPath.partial"
$RuntimeServer = Join-Path $RuntimePath "llama-server.exe"

function Test-LlamaServer([string]$Path) {
  if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $false }
  $previousLocation = Get-Location
  try {
    Set-Location -LiteralPath (Split-Path -Parent $Path)
    & $Path --version *> $null
    return ($LASTEXITCODE -eq 0)
  } catch { return $false }
  finally { Set-Location $previousLocation }
}

function Save-VerifiedDownload([string]$Url, [string]$PartialPath, [string]$FinalPath, [string]$Sha256, [long]$MinimumBytes) {
  if (Test-Path -LiteralPath $PartialPath) { Remove-Item -LiteralPath $PartialPath -Force }
  $client = $null
  $response = $null
  $inputStream = $null
  $outputStream = $null
  try {
    $client = [System.Net.Http.HttpClient]::new()
    $client.Timeout = [System.Threading.Timeout]::InfiniteTimeSpan
    $response = $client.GetAsync($Url, [System.Net.Http.HttpCompletionOption]::ResponseHeadersRead).GetAwaiter().GetResult()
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
    $length = (Get-Item -LiteralPath $PartialPath).Length
    if ($length -lt $MinimumBytes) { throw "Downloaded file is unexpectedly small ($length bytes)." }
    $actualHash = (Get-FileHash -LiteralPath $PartialPath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualHash -ne $Sha256) { throw "SHA-256 mismatch for $Url; unverified file will not be promoted." }
    Move-Item -LiteralPath $PartialPath -Destination $FinalPath
  } catch {
    if (Test-Path -LiteralPath $PartialPath) { Remove-Item -LiteralPath $PartialPath -Force }
    throw
  }
}

Write-Host "SovereignOS Local Intelligence setup" -ForegroundColor Cyan
Write-Host "Qwen3.5 0.8B Q4_0 model; approximately 563 MB"
Write-Host "Runtime: llama.cpp $RuntimeVersion Windows x64 CPU build"
Write-Host "Workspace: $WorkspaceRoot"
if (-not (Test-Path -LiteralPath $WorkspaceRoot -PathType Container)) {
  if ($WorkspaceWasExplicit) { throw "Selected workspace does not exist; refusing to create a detached model store: $WorkspaceRoot" }
  New-Item -ItemType Directory -Force -Path $WorkspaceRoot | Out-Null
}
# Refuse to fill a customer's drive halfway through a large model download.
$RequiredFreeBytes = 0L
if (-not $RuntimeOnly -and -not (Test-Path -LiteralPath $ModelPath -PathType Leaf)) { $RequiredFreeBytes += ($ExpectedBytes + 100MB) }
if (-not (Test-LlamaServer $RuntimeServer)) { $RequiredFreeBytes += 75MB }
$DriveRoot = [System.IO.Path]::GetPathRoot([System.IO.Path]::GetFullPath($WorkspaceRoot))
$Drive = [System.IO.DriveInfo]::new($DriveRoot)
if ($Drive.IsReady -and $Drive.AvailableFreeSpace -lt $RequiredFreeBytes) {
  $requiredMb = [math]::Ceiling($RequiredFreeBytes / 1MB)
  $availableMb = [math]::Floor($Drive.AvailableFreeSpace / 1MB)
  throw "Not enough free space for SovereignOS Local Intelligence. Need approximately $requiredMb MB; only $availableMb MB is available on $DriveRoot. Free space and retry."
}
New-Item -ItemType Directory -Force -Path $ModelDirectory, $RuntimeRoot | Out-Null

if ($RuntimeOnly -and -not (Test-Path -LiteralPath $ModelPath -PathType Leaf)) {
  throw "The existing pinned model is missing; full Local Intelligence setup is required before runtime-only repair."
}
if (Test-Path -LiteralPath $ModelPath) {
  $existingHash = (Get-FileHash -LiteralPath $ModelPath -Algorithm SHA256).Hash.ToLowerInvariant()
  if ($existingHash -ne $ExpectedSha256) { throw "Existing model failed SHA-256 verification; file left untouched: $ModelPath" }
  Write-Host "Verified model already exists." -ForegroundColor Green
} elseif (-not $RuntimeOnly) {
  Write-Host "Downloading pinned Qwen model..." -ForegroundColor Yellow
  Save-VerifiedDownload -Url $ModelUrl -PartialPath $ModelPartialPath -FinalPath $ModelPath -Sha256 $ExpectedSha256 -MinimumBytes $ExpectedBytes
  Write-Host "Model downloaded and SHA-256 verified." -ForegroundColor Green
}

if (-not (Test-LlamaServer $RuntimeServer)) {
  if (Test-Path -LiteralPath $RuntimePath) {
    throw "Existing llama.cpp runtime failed verification; it was left untouched: $RuntimePath"
  }
  if (Test-Path -LiteralPath $RuntimeZipPath) {
    $runtimeZipHash = (Get-FileHash -LiteralPath $RuntimeZipPath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($runtimeZipHash -ne $RuntimeSha256) { throw "Existing llama.cpp archive failed SHA-256 verification; file left untouched: $RuntimeZipPath" }
  } else {
    Write-Host "Downloading pinned CPU-only llama.cpp runtime..." -ForegroundColor Yellow
    Save-VerifiedDownload -Url $RuntimeUrl -PartialPath $RuntimeZipPartialPath -FinalPath $RuntimeZipPath -Sha256 $RuntimeSha256 -MinimumBytes 10000000
  }
  $staging = Join-Path $RuntimeRoot ("staging-" + [guid]::NewGuid().ToString("N"))
  try {
    Expand-Archive -LiteralPath $RuntimeZipPath -DestinationPath $staging -Force
    $stagedServer = Join-Path $staging "llama-server.exe"
    if (-not (Test-LlamaServer $stagedServer)) { throw "Downloaded CPU runtime did not pass llama-server --version." }
    Move-Item -LiteralPath $staging -Destination $RuntimePath
  } catch {
    if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Recurse -Force }
    throw
  }
}
if (-not (Test-LlamaServer $RuntimeServer)) { throw "Pinned llama.cpp runtime failed its final executable check: $RuntimeServer" }

if ($RuntimeOnly) {
  Write-Host "Pinned CPU runtime restored and verified. Existing model and settings were preserved; inference was not started." -ForegroundColor Green
  exit 0
}

$keyBytes = New-Object byte[] 32
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try { $rng.GetBytes($keyBytes) } finally { $rng.Dispose() }
$LocalApiKey = [BitConverter]::ToString($keyBytes).Replace("-", "").ToLowerInvariant()
[Environment]::SetEnvironmentVariable("LLAMACPP_API_KEY", $LocalApiKey, "User")
[Environment]::SetEnvironmentVariable("LLAMACPP_MODEL", "Qwen3.5-0.8B-Q4_0", "User")
[Environment]::SetEnvironmentVariable("LLAMACPP_MAX_TOKENS", "512", "User")
[Environment]::SetEnvironmentVariable("LLAMACPP_BASE_URL", "http://127.0.0.1:8080/v1", "User")
[Environment]::SetEnvironmentVariable("LLAMACPP_SERVER_PATH", $RuntimeServer, "User")
[Environment]::SetEnvironmentVariable("SOVEREIGN_MODEL_ORDER", "llamacpp", "User")
Write-Host "Local model and CPU inference runtime verified." -ForegroundColor Green
Write-Host "Start scripts/Start-SovereignOS-LocalModel.ps1, then restart SovereignOS."
Write-Host "Model and runtime are stored inside the selected workspace and preserved with workspace data."
