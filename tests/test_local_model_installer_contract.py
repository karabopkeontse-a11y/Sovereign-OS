"""Regression guards for the pinned, workspace-local model installer."""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "scripts" / "Install-SovereignOS-LocalModel.ps1"


class LocalModelInstallerContractTests(unittest.TestCase):
    def test_pinned_qwen_model_size_matches_upstream_object(self):
        source = INSTALLER.read_text(encoding="utf-8")
        expected_bytes = re.search(r"(?m)^\$ExpectedBytes\s*=\s*(\d+)\s*$", source)
        self.assertIsNotNone(expected_bytes, "installer must declare the pinned model byte length")
        self.assertEqual(
            int(expected_bytes.group(1)),
            563_036_064,
            "Qwen3.5-0.8B-Q4_0.gguf is 563,036,064 bytes; a larger minimum rejects the genuine file",
        )

    def test_download_gate_uses_pinned_size_and_sha256_before_promotion(self):
        source = INSTALLER.read_text(encoding="utf-8")
        self.assertIn(
            '$ExpectedSha256 = "57d1997790d1744fba5b40a7317df71ea5e2acee28c47e78f0cce39c0703f8cf"',
            source,
        )
        self.assertRegex(
            source,
            r"Save-VerifiedDownload\s+-Url\s+\$ModelUrl[\s\S]*?-Sha256\s+\$ExpectedSha256\s+-MinimumBytes\s+\$ExpectedBytes",
        )
        self.assertIn("if ($actualHash -ne $Sha256)", source)
        self.assertIn("Move-Item -LiteralPath $PartialPath -Destination $FinalPath", source)


if __name__ == "__main__":
    unittest.main()
