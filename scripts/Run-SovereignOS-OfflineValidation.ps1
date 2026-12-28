[CmdletBinding()]
param(
  [string]$KitRoot = "",
  [switch]$IncludeDesktopDependencies
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
if (-not $KitRoot) { $KitRoot = Join-Path $ProjectRoot "offline-kit\SovereignOS-Offline-Kit" }
$KitRoot = [System.IO.Path]::GetFullPath($KitRoot)
$wheelRoot = Join-Path $KitRoot "python-wheelhouse"
$npmRoot = Join-Path $KitRoot "npm"
foreach ($required in @(
  (Join-Path $wheelRoot "core"),
  (Join-Path $wheelRoot "api"),
  (Join-Path $npmRoot "package-lock.json")
)) {
  if (-not (Test-Path -LiteralPath $required)) { throw "Offline validation cache is incomplete: $required" }
}

$runId = [guid]::NewGuid().ToString("N")
$tempRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("SovereignOS-offline-validation-" + $runId)
$venv = Join-Path $tempRoot "venv"
$webStage = Join-Path $tempRoot "web"
$logRoot = Join-Path $KitRoot "validation-logs"
New-Item -ItemType Directory -Force -Path $tempRoot,$webStage,$logRoot | Out-Null
$summary = [System.Collections.Generic.List[string]]::new()

function Invoke-Logged([string]$File, [string[]]$Arguments, [string]$Label) {
  $log = Join-Path $logRoot (($Label -replace '[^a-zA-Z0-9_-]','-') + ".log")
  Add-Content -LiteralPath $log -Value ("=== " + [DateTime]::UtcNow.ToString("o") + " ===")
  Write-Host "[$Label] running..." -ForegroundColor Cyan
  # Native tools such as Python unittest may write normal progress to stderr.
  # Keep PowerShell from promoting that stream to a terminating error; use the
  # native process exit code as the authoritative pass/fail signal instead.
  $previousErrorActionPreference = $ErrorActionPreference
  try {
    $ErrorActionPreference = "Continue"
    & $File @Arguments 2>&1 | Tee-Object -FilePath $log -Append
    $code = $LASTEXITCODE
  } finally {
    $ErrorActionPreference = $previousErrorActionPreference
  }
  if ($code -ne 0) { throw "$Label failed with exit code $code. See $log" }
  $summary.Add("$Label : PASS")
}

Push-Location $ProjectRoot
try {
  Invoke-Logged "py" @("-3.11","-m","venv",$venv) "Create isolated validation environment"
  $python = Join-Path $venv "Scripts\python.exe"
  Invoke-Logged $python @("-m","pip","install","--no-index","--find-links",(Join-Path $wheelRoot "core"),"-r",(Join-Path $ProjectRoot "requirements_sovereign.txt")) "Install core dependencies offline"
  Invoke-Logged $python @("-m","pip","install","--no-index","--find-links",(Join-Path $wheelRoot "api"),"-r",(Join-Path $ProjectRoot "requirements-api.txt")) "Install API dependencies offline"
  if ($IncludeDesktopDependencies) {
    $desktopWheelhouse = Join-Path $wheelRoot "desktop"
    if (-not (Test-Path -LiteralPath $desktopWheelhouse)) { throw "Desktop wheelhouse is missing: $desktopWheelhouse" }
    Invoke-Logged $python @("-m","pip","install","--no-index","--find-links",$desktopWheelhouse,"-r",(Join-Path $ProjectRoot "requirements-desktop-native.txt")) "Install desktop dependencies offline"
  }
  Invoke-Logged $python @("-m","compileall","-q","sovereign_core","tests","sovereign_os_ultimate.py") "Compile Python sources"
  Invoke-Logged $python @("-m","unittest","discover","-s","tests","-v") "Run Python test suite"

  $webRoot = Join-Path $ProjectRoot "clients\web"
  foreach ($item in Get-ChildItem -LiteralPath $webRoot -Force | Where-Object { $_.Name -ne "node_modules" }) {
    Copy-Item -LiteralPath $item.FullName -Destination $webStage -Recurse -Force
  }
  Copy-Item -LiteralPath (Join-Path $npmRoot "package-lock.json") -Destination (Join-Path $webStage "package-lock.json") -Force
  Push-Location $webStage
  try {
    Invoke-Logged "npm" @("ci","--offline","--cache",$npmRoot,"--no-audit","--no-fund") "Install web dependencies offline"
    Invoke-Logged "npm" @("test") "Run web tests"
    Invoke-Logged "npm" @("run","build") "Build web production bundle"
  } finally { Pop-Location }

  $summary | ForEach-Object { Write-Host $_ -ForegroundColor Green }
  Write-Host "Offline validation completed. Logs: $logRoot" -ForegroundColor Green
} catch {
  Write-Host "Offline validation stopped: $($_.Exception.Message)" -ForegroundColor Red
  Write-Host "Partial logs: $logRoot" -ForegroundColor Yellow
  throw
} finally {
  if (Test-Path -LiteralPath $tempRoot) { Remove-Item -LiteralPath $tempRoot -Recurse -Force -ErrorAction SilentlyContinue }
  Pop-Location
}
