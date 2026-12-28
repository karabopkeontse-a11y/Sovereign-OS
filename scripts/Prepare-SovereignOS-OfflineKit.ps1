[CmdletBinding()]
param(
  [string]$OutputRoot = "",
  [string]$WorkspaceRoot = "",
  [switch]$IncludeExistingLocalModel,
  [switch]$DownloadPinnedLocalModel
)
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
if (-not $OutputRoot) { $OutputRoot = Join-Path $ProjectRoot "offline-kit" }
$OutputRoot = [System.IO.Path]::GetFullPath($OutputRoot)
$Python = Get-Command py -ErrorAction SilentlyContinue
if (-not $Python) { throw "Python launcher (py.exe) is required. Install Python 3.11 before preparing this kit." }
$pythonVersion = & py -3.11 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
if ($LASTEXITCODE -ne 0 -or $pythonVersion.Trim() -ne "3.11") { throw "Python 3.11 is required for the supported offline build/test environment." }
$Node = Get-Command node -ErrorAction SilentlyContinue
$Npm = Get-Command npm -ErrorAction SilentlyContinue
if (-not $Node -or -not $Npm) { throw "Node.js and npm are required to prepare the web build cache." }
$nodeVersion = (& node --version).Trim()
$npmVersion = (& npm --version).Trim()
$kit = Join-Path $OutputRoot "SovereignOS-Offline-Kit"
$wheelRoot = Join-Path $kit "python-wheelhouse"
$npmRoot = Join-Path $kit "npm"
$workRoot = Join-Path $kit ".prepare"
New-Item -ItemType Directory -Force -Path $wheelRoot,$npmRoot,$workRoot | Out-Null

function Invoke-Checked([string]$File, [string[]]$Arguments, [string]$Label) {
  Write-Host "[$Label] $File $($Arguments -join ' ')" -ForegroundColor Cyan
  & $File @Arguments
  if ($LASTEXITCODE -ne 0) { throw "$Label failed with exit code $LASTEXITCODE." }
}

# Download wheels for the same Windows/Python environment that will consume them.
$requirementSets = @(
  @{ Name = "api"; File = "requirements-api.txt" },
  @{ Name = "core"; File = "requirements_sovereign.txt" },
  @{ Name = "desktop"; File = "requirements-desktop-native.txt" }
)
foreach ($set in $requirementSets) {
  $requirements = Join-Path $ProjectRoot $set.File
  if (-not (Test-Path -LiteralPath $requirements -PathType Leaf)) { throw "Required dependency manifest is missing: $requirements" }
  $destination = Join-Path $wheelRoot $set.Name
  New-Item -ItemType Directory -Force -Path $destination | Out-Null
  if ($set.Name -eq "desktop") {
    # pywebview depends on proxy-tools, an old pure-Python package published
    # as an sdist only. Build a wheel on this connected preparation machine,
    # then resolve the remaining desktop dependencies from binary wheels.
    Invoke-Checked "py" @("-3.11","-m","pip","wheel","--no-deps","--wheel-dir",$destination,"proxy-tools==0.1.0") "Build proxy-tools desktop dependency wheel"
    Invoke-Checked "py" @("-3.11","-m","pip","download","--only-binary=:all:","--find-links",$destination,"--dest",$destination,"-r",$requirements) "Python $($set.Name) dependency cache"
  } else {
    Invoke-Checked "py" @("-3.11","-m","pip","download","--only-binary=:all:","--dest",$destination,"-r",$requirements) "Python $($set.Name) dependency cache"
  }
}

# Generate a lockfile in an isolated staging directory, then populate npm's
# content-addressed cache. No lockfile or node_modules is written to the repo.
$webRoot = Join-Path $ProjectRoot "clients\web"
$packageJson = Join-Path $webRoot "package.json"
if (-not (Test-Path -LiteralPath $packageJson -PathType Leaf)) { throw "Web package manifest is missing: $packageJson" }
$npmStage = Join-Path $workRoot "web"
New-Item -ItemType Directory -Force -Path $npmStage | Out-Null
Copy-Item -LiteralPath $packageJson -Destination (Join-Path $npmStage "package.json") -Force
$env:npm_config_cache = $npmRoot
Push-Location $npmStage
try {
  Invoke-Checked "npm" @("install","--package-lock-only","--no-audit","--no-fund") "Generate offline web dependency lock"
  Invoke-Checked "npm" @("ci","--cache",$npmRoot,"--no-audit","--no-fund") "Populate offline web dependency cache"
  Copy-Item -LiteralPath (Join-Path $npmStage "package-lock.json") -Destination (Join-Path $npmRoot "package-lock.json") -Force
} finally {
  Pop-Location
  Remove-Item Env:\npm_config_cache -ErrorAction SilentlyContinue
}
Remove-Item -LiteralPath $npmStage -Recurse -Force

# Preserve a portable Git history bundle when this checkout has a valid .git.
$git = Get-Command git -ErrorAction SilentlyContinue
if ($git -and (Test-Path -LiteralPath (Join-Path $ProjectRoot ".git"))) {
  $bundle = Join-Path $kit "SovereignOS-source.bundle"
  Invoke-Checked "git" @("-C",$ProjectRoot,"bundle","create",$bundle,"--all") "Git source history bundle"
} else {
  Write-Warning "No Git checkout metadata found; source history bundle was not created."
}

if ($IncludeExistingLocalModel -and $DownloadPinnedLocalModel) { throw "Choose either -IncludeExistingLocalModel or -DownloadPinnedLocalModel, not both." }
$modelAssetsIncluded = $false
if ($IncludeExistingLocalModel -or $DownloadPinnedLocalModel) {
  if (-not $WorkspaceRoot) {
    $identity = Get-ItemProperty -Path "HKCU:\Software\SovereignOS\Installations\Current" -ErrorAction SilentlyContinue
    if ($identity -and $identity.WorkspaceDir) { $WorkspaceRoot = [Environment]::ExpandEnvironmentVariables([string]$identity.WorkspaceDir) }
    elseif ($env:SOVEREIGN_WORKSPACE_DIR) { $WorkspaceRoot = $env:SOVEREIGN_WORKSPACE_DIR }
    elseif ($env:SOVEREIGN_WORKSPACE_ROOT) { $WorkspaceRoot = $env:SOVEREIGN_WORKSPACE_ROOT }
  }
  if (-not $WorkspaceRoot -or -not (Test-Path -LiteralPath $WorkspaceRoot -PathType Container)) {
    throw "A valid existing SovereignOS workspace is required to copy model assets. No workspace was created or changed."
  }
  if ($DownloadPinnedLocalModel) {
    $modelInstaller = Join-Path $PSScriptRoot "Install-SovereignOS-LocalModel.ps1"
    if (-not (Test-Path -LiteralPath $modelInstaller -PathType Leaf)) { throw "Pinned local-model installer is missing: $modelInstaller" }
    Write-Host "Downloading and verifying the pinned local model and CPU runtime into the existing workspace. Inference will not start." -ForegroundColor Yellow
    & $modelInstaller -WorkspaceRoot $WorkspaceRoot
    if (-not $?) { throw "Pinned local-model setup failed; see the installer error above." }
  }
  $modelSource = Join-Path $WorkspaceRoot "models"
  $modelFileSource = Join-Path $modelSource "Qwen3.5-0.8B-Q4_0.gguf"
  $runtimeVersionSource = Join-Path (Join-Path $WorkspaceRoot "runtime") (Join-Path "llama.cpp" "b13638")
  $assetRoot = Join-Path $kit "local-model-assets"
  $modelDestination = Join-Path $assetRoot "models"
  $runtimeDestination = Join-Path (Join-Path $assetRoot "runtime") (Join-Path "llama.cpp" "b13638")
  New-Item -ItemType Directory -Force -Path $modelDestination,$runtimeDestination | Out-Null

  $copyBytes = 0L
  if (Test-Path -LiteralPath $modelFileSource -PathType Leaf) {
    $copyBytes += (Get-Item -LiteralPath $modelFileSource).Length
  }
  if (Test-Path -LiteralPath $runtimeVersionSource -PathType Container) {
    $runtimeFiles = Get-ChildItem -LiteralPath $runtimeVersionSource -File -Recurse
    if ($runtimeFiles) { $copyBytes += [long](($runtimeFiles | Measure-Object -Property Length -Sum).Sum) }
  }
  $kitDriveRoot = [System.IO.Path]::GetPathRoot($kit)
  $kitDrive = [System.IO.DriveInfo]::new($kitDriveRoot)
  $copyReserve = 100MB
  if ($kitDrive.IsReady -and $kitDrive.AvailableFreeSpace -lt ($copyBytes + $copyReserve)) {
    $neededMb = [math]::Ceiling(($copyBytes + $copyReserve) / 1MB)
    $availableMb = [math]::Floor($kitDrive.AvailableFreeSpace / 1MB)
    throw "Verified model assets remain in the workspace, but the offline kit drive needs approximately $neededMb MB free to copy them; only $availableMb MB is available. Free space or choose an OutputRoot on another drive, then rerun with -IncludeExistingLocalModel."
  }
  if (Test-Path -LiteralPath $modelFileSource -PathType Leaf) {
    Copy-Item -LiteralPath $modelFileSource -Destination $modelDestination -Force
  }
  if (Test-Path -LiteralPath $runtimeVersionSource -PathType Container) {
    foreach ($item in Get-ChildItem -LiteralPath $runtimeVersionSource -Force) {
      Copy-Item -LiteralPath $item.FullName -Destination $runtimeDestination -Recurse -Force
    }
  }
  $modelAssetsIncluded = Test-Path -LiteralPath (Join-Path $modelDestination "Qwen3.5-0.8B-Q4_0.gguf") -PathType Leaf
  if (-not $modelAssetsIncluded) {
    Write-Warning "The pinned local model is not present in the selected workspace; model inference will not be available offline."
  }
  if (-not (Test-Path -LiteralPath (Join-Path $runtimeDestination "llama-server.exe") -PathType Leaf)) {
    Write-Warning "The pinned CPU runtime is not present in the selected workspace; offline model inference is not ready."
  }
}

$modelAssetsIncluded = Test-Path -LiteralPath (Join-Path $kit "local-model-assets\models\Qwen3.5-0.8B-Q4_0.gguf") -PathType Leaf
$runtimeAssetsIncluded = Test-Path -LiteralPath (Join-Path $kit "local-model-assets\runtime\llama.cpp\b13638\llama-server.exe") -PathType Leaf

# Use stable environment metadata compatible with Windows PowerShell 5.1
# and older .NET Framework installations.
$platformDescription = [Environment]::OSVersion.VersionString
$platformArchitecture = if ([Environment]::Is64BitOperatingSystem) { "X64" } else { "X86" }

$manifest = [ordered]@{
  product = "SovereignOS Offline Build and Test Kit"
  created_utc = [DateTime]::UtcNow.ToString("o")
  python = $pythonVersion.Trim()
  node = $nodeVersion
  npm = $npmVersion
  platform = $platformDescription
  architecture = $platformArchitecture
  dependency_sets = @("api","core","desktop")
  npm_lockfile = "npm\package-lock.json"
  model_assets_included = [bool]$modelAssetsIncluded
  runtime_assets_included = [bool]$runtimeAssetsIncluded
  model_download_requested = [bool]$DownloadPinnedLocalModel
  note = "Caches are platform and interpreter specific. Model assets are included only when the pinned model file is present. This preparation never starts inference."
}
$manifest | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $kit "manifest.json") -Encoding UTF8
$hashes = Get-ChildItem -LiteralPath $kit -File -Recurse | Where-Object { $_.Name -ne "SHA256SUMS.txt" -and $_.FullName -notmatch "\\.prepare\\" } | ForEach-Object {
  $relative = $_.FullName.Substring($kit.Length + 1)
  $hash = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
  "$hash  $relative"
}
$hashes | Set-Content -LiteralPath (Join-Path $kit "SHA256SUMS.txt") -Encoding UTF8
Write-Host ""
Write-Host "Offline kit prepared: $kit" -ForegroundColor Green
Write-Host "Python wheelhouses: $wheelRoot"
Write-Host "npm cache and lock: $npmRoot"
Write-Host "Keep this kit on the same machine/Windows architecture, or prepare a separate kit for each target platform."
