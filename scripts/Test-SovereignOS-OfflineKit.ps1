[CmdletBinding()]
param([string]$KitRoot = "")

$ErrorActionPreference = "Stop"
if (-not $KitRoot) {
  $ProjectRoot = Split-Path -Parent $PSScriptRoot
  $KitRoot = Join-Path $ProjectRoot "offline-kit\SovereignOS-Offline-Kit"
}
$KitRoot = [System.IO.Path]::GetFullPath($KitRoot)
$manifestPath = Join-Path $KitRoot "manifest.json"
$checksumsPath = Join-Path $KitRoot "SHA256SUMS.txt"
$issues = [System.Collections.Generic.List[string]]::new()
$integrityIssues = [System.Collections.Generic.List[string]]::new()
$verified = 0
$listedPaths = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)

if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) { throw "Offline kit manifest is missing: $manifestPath" }
if (-not (Test-Path -LiteralPath $checksumsPath -PathType Leaf)) { throw "Offline kit checksum inventory is missing: $checksumsPath" }
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
foreach ($line in Get-Content -LiteralPath $checksumsPath) {
  if ($line -notmatch '^([a-fA-F0-9]{64})  (.+)$') {
    $message = "Malformed checksum line: $line"
    $issues.Add($message); $integrityIssues.Add($message); continue
  }
  $expected = $Matches[1].ToLowerInvariant()
  $relative = $Matches[2]
  $path = [System.IO.Path]::GetFullPath((Join-Path $KitRoot $relative))
  if (-not $path.StartsWith($KitRoot.TrimEnd('\') + '\',[System.StringComparison]::OrdinalIgnoreCase)) {
    $message = "Checksum path escapes the kit root: $relative"
    $issues.Add($message); $integrityIssues.Add($message); continue
  }
  $normalizedRelative = $path.Substring($KitRoot.Length + 1)
  if (-not $listedPaths.Add($normalizedRelative)) {
    $message = "Duplicate checksum inventory entry: $relative"
    $issues.Add($message); $integrityIssues.Add($message); continue
  }
  if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
    $message = "Missing kit file: $relative"
    $issues.Add($message); $integrityIssues.Add($message); continue
  }
  $actual = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
  if ($actual -ne $expected) {
    $message = "Checksum mismatch: $relative"
    $issues.Add($message); $integrityIssues.Add($message); continue
  }
  $verified++
}

# Require a complete inventory: files added or substituted after preparation
# must not silently escape checksum verification.
$unlistedFiles = Get-ChildItem -LiteralPath $KitRoot -File -Recurse | Where-Object {
  $_.Name -ne "SHA256SUMS.txt" -and $_.FullName -notmatch "\\\.prepare\\"
}
foreach ($file in $unlistedFiles) {
  $relative = $file.FullName.Substring($KitRoot.Length + 1)
  if (-not $listedPaths.Contains($relative)) {
    $message = "Unlisted kit file (not covered by SHA256SUMS.txt): $relative"
    $issues.Add($message); $integrityIssues.Add($message)
  }
}

$requiredPaths = @(
  "python-wheelhouse\api",
  "python-wheelhouse\core",
  "python-wheelhouse\desktop",
  "npm\package-lock.json",
  "npm\_cacache"
)
$buildCacheReady = $true
foreach ($relative in $requiredPaths) {
  $path = Join-Path $KitRoot $relative
  if (-not (Test-Path -LiteralPath $path)) { $issues.Add("Required build cache missing: $relative"); $buildCacheReady = $false }
}
foreach ($name in @("api","core","desktop")) {
  $path = Join-Path $KitRoot "python-wheelhouse\$name"
  $wheels = if (Test-Path -LiteralPath $path -PathType Container) { @(Get-ChildItem -LiteralPath $path -Filter "*.whl" -File -Recurse) } else { @() }
  if ($wheels.Count -eq 0) {
    $issues.Add("Python wheelhouse has no installable .whl files: $name")
    $buildCacheReady = $false
  }
}
$npmCachePath = Join-Path $KitRoot "npm\_cacache"
$npmCacheFiles = if (Test-Path -LiteralPath $npmCachePath -PathType Container) { @(Get-ChildItem -LiteralPath $npmCachePath -File -Recurse | Select-Object -First 1) } else { @() }
if ($npmCacheFiles.Count -eq 0) {
  $issues.Add("npm offline cache contains no cached files.")
  $buildCacheReady = $false
}
$integrityReady = ($integrityIssues.Count -eq 0 -and $verified -gt 0)
$modelPath = Join-Path $KitRoot "local-model-assets\models\Qwen3.5-0.8B-Q4_0.gguf"
$runtimePath = Join-Path $KitRoot "local-model-assets\runtime\llama.cpp\b13638\llama-server.exe"
$modelHash = "57d1997790d1744fba5b40a7317df71ea5e2acee28c47e78f0cce39c0703f8cf"
$modelReady = $false
if (Test-Path -LiteralPath $modelPath -PathType Leaf) {
  $actualModelHash = (Get-FileHash -LiteralPath $modelPath -Algorithm SHA256).Hash.ToLowerInvariant()
  $modelReady = ($actualModelHash -eq $modelHash)
  if (-not $modelReady) { $issues.Add("Pinned Qwen model SHA-256 mismatch.") }
} else { $issues.Add("Pinned Qwen model is not included in this kit.") }
$runtimeReady = Test-Path -LiteralPath $runtimePath -PathType Leaf
if (-not $runtimeReady) { $issues.Add("Pinned llama.cpp CPU runtime is not included in this kit.") }

$os = Get-CimInstance -ClassName Win32_OperatingSystem
$freeMb = [math]::Floor(([double]$os.FreePhysicalMemory * 1KB) / 1MB)
$memoryGate = ($freeMb -ge 1792)
$report = [ordered]@{
  kit_root = $KitRoot
  manifest_python = $manifest.python
  manifest_node = $manifest.node
  checksums_verified = $verified
  integrity_ready = $integrityReady
  build_test_cache_ready = $buildCacheReady
  model_hash_verified = $modelReady
  cpu_runtime_present = $runtimeReady
  model_pack_ready = ($modelReady -and $runtimeReady)
  free_memory_mb = $freeMb
  inference_memory_gate_passed = $memoryGate
  offline_inference_ready = ($integrityReady -and $buildCacheReady -and $modelReady -and $runtimeReady -and $memoryGate)
  issues = @($issues)
}
$report | ConvertTo-Json -Depth 5
if (-not $integrityReady -or -not $buildCacheReady) { exit 1 }
if (-not $modelReady -or -not $runtimeReady -or -not $memoryGate) { exit 2 }
exit 0
