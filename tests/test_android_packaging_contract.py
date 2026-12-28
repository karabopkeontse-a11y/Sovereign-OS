"""Contract checks for the Android acceptance build and its release boundaries."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "android-apk.yml"
README = ROOT / "clients" / "web" / "README.md"


class AndroidPackagingContractTests(unittest.TestCase):
    def test_android_workflow_runs_frontend_tests_and_production_build(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("run: npm test", source)
        self.assertIn("run: npm run build", source)
        self.assertIn("npx cap add android", source)
        self.assertIn("npx cap sync android", source)
        self.assertIn("assembleDebug", source)

    def test_android_artifact_is_identity_checked_and_checksummed(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("bw.sovereignos.console", source)
        self.assertIn("application-label:'SovereignOS'", source)
        self.assertIn("sha256sum", source)
        self.assertIn("android-apk-SHA256SUMS.txt", source)
        self.assertIn("android-apk-metadata.txt", source)
        self.assertIn("if-no-files-found: error", source)
        self.assertIn("retention-days: 14", source)

    def test_android_docs_do_not_present_debug_apk_as_a_store_release(self):
        source = README.read_text(encoding="utf-8")
        self.assertIn("debug acceptance build only", source)
        self.assertIn("not signed for customer distribution", source)
        self.assertIn("user-controlled release keystore", source)


if __name__ == "__main__":
    unittest.main()
