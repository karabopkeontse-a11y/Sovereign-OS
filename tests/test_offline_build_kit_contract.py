"""Static safety contract tests for the offline build/test kit."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "Prepare-SovereignOS-OfflineKit.ps1"
DOC = ROOT / "docs" / "OFFLINE_BUILD_TEST_KIT.md"
AUDIT = ROOT / "scripts" / "Test-SovereignOS-OfflineKit.ps1"
RUNNER = ROOT / "scripts" / "Run-SovereignOS-OfflineValidation.ps1"


class OfflineBuildKitContractTests(unittest.TestCase):
    def test_script_caches_all_python_dependency_sets(self):
        source = SCRIPT.read_text(encoding="utf-8")
        for requirement in (
            "requirements-api.txt",
            "requirements_sovereign.txt",
            "requirements-desktop-native.txt",
        ):
            self.assertIn(requirement, source)
        self.assertIn('"download"', source)
        self.assertIn('"--only-binary=:all:"', source)
        self.assertIn('"--dest"', source)

    def test_web_cache_is_created_in_staging_not_repository(self):
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertIn('"--package-lock-only"', source)
        self.assertIn('"ci"', source)
        self.assertIn('"--cache"', source)
        self.assertIn('Copy-Item -LiteralPath (Join-Path $npmStage "package-lock.json")', source)
        self.assertIn('Remove-Item -LiteralPath $npmStage -Recurse -Force', source)

    def test_optional_model_copy_never_starts_inference(self):
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertIn("[switch]$IncludeExistingLocalModel", source)
        self.assertIn('[switch]$DownloadPinnedLocalModel', source)
        self.assertIn('& $modelInstaller -WorkspaceRoot $WorkspaceRoot', source)
        self.assertIn('$modelFileSource = Join-Path $modelSource "Qwen3.5-0.8B-Q4_0.gguf"', source)
        self.assertIn('Copy-Item -LiteralPath $modelFileSource -Destination $modelDestination', source)
        self.assertIn('$runtimeVersionSource = Join-Path (Join-Path $WorkspaceRoot "runtime") (Join-Path "llama.cpp" "b13638")', source)
        self.assertIn("$copyReserve = 100MB", source)
        self.assertIn("Inference will not start", source)
        self.assertNotIn("Start-SovereignOS-LocalBrain.ps1", source)
        self.assertNotIn("Start-SovereignOS-LocalModel.ps1", source)
        self.assertIn("model inference will not be available offline", source)
        self.assertIn("model_assets_included = [bool]$modelAssetsIncluded", source)
        self.assertIn("model_download_requested = [bool]$DownloadPinnedLocalModel", source)
        self.assertIn("runtime_assets_included = [bool]$runtimeAssetsIncluded", source)

    def test_validation_runner_uses_isolated_python_and_web_environments(self):
        source = RUNNER.read_text(encoding="utf-8")
        self.assertIn('"unittest"', source)
        self.assertIn('"--no-index"', source)
        self.assertIn('"--offline"', source)
        self.assertIn("SovereignOS-offline-validation-", source)
        self.assertIn("node_modules", source)

    def test_offline_audit_checks_hashes_model_and_memory_gate(self):
        source = AUDIT.read_text(encoding="utf-8")
        self.assertIn("SHA256SUMS.txt", source)
        self.assertIn("Get-FileHash", source)
        self.assertIn("Qwen3.5-0.8B-Q4_0.gguf", source)
        self.assertIn("1792", source)
        self.assertIn("offline_inference_ready", source)
        self.assertIn("_cacache", source)
        self.assertIn('"*.whl"', source)
        self.assertIn("$integrityIssues", source)
        self.assertIn("$listedPaths", source)
        self.assertIn("Duplicate checksum inventory entry", source)
        self.assertIn("Unlisted kit file (not covered by SHA256SUMS.txt)", source)
        self.assertIn("$integrityReady = ($integrityIssues.Count -eq 0", source)
        self.assertIn("if (-not $modelReady -or -not $runtimeReady -or -not $memoryGate) { exit 2 }", source)

    def test_integrity_manifest_and_user_instructions_exist(self):
        source = SCRIPT.read_text(encoding="utf-8")
        docs = DOC.read_text(encoding="utf-8")
        self.assertIn("SHA256SUMS.txt", source)
        self.assertIn("manifest.json", source)
        self.assertIn("--no-index", docs)
        self.assertIn("npm ci --offline", docs)
        self.assertIn("1,792 MB", docs)
        self.assertIn("Test-SovereignOS-OfflineKit.ps1", docs)


if __name__ == "__main__":
    unittest.main()
