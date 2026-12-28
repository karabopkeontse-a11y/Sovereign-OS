"""Contract tests for managed Local Brain process lifecycle."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
START = ROOT / "scripts" / "Start-SovereignOS-LocalBrain.ps1"
STOP = ROOT / "scripts" / "Stop-SovereignOS-LocalBrain.ps1"


class ManagedLocalBrainContractTests(unittest.TestCase):
    def test_start_is_hidden_and_reports_readiness(self):
        source = START.read_text(encoding="utf-8")
        self.assertIn("-WindowStyle Hidden", source)
        self.assertIn("http://127.0.0.1:8080/v1/models", source)
        self.assertIn("Authorization = \"Bearer $env:LLAMACPP_API_KEY\"", source)
        self.assertIn("$_.id -eq $ExpectedModel", source)
        self.assertIn('state="responding"', source)
        self.assertIn("server.stdout.log", source)
        self.assertIn("server.stderr.log", source)

    def test_start_fails_closed_for_missing_workspace_and_low_memory(self):
        source = START.read_text(encoding="utf-8")
        self.assertIn("Registered SovereignOS workspace is missing", source)
        self.assertIn("Get-CimInstance Win32_OperatingSystem", source)
        self.assertIn("[int]$MinimumFreeMemoryMB = 1792", source)
        self.assertIn("deferred_low_memory", source)
        self.assertIn("SovereignOS remains available", source)

    def test_existing_server_is_not_replaced_and_stop_checks_process_identity(self):
        start = START.read_text(encoding="utf-8")
        stop = STOP.read_text(encoding="utf-8")
        self.assertIn("The expected local model is already responding. It was not replaced.", start)
        self.assertIn("Start-SovereignOS-LocalModel\\.ps1", stop)
        self.assertIn("It was not stopped", stop)
        self.assertIn("/T /F", stop)
        self.assertIn("workspace data were preserved", stop)


if __name__ == "__main__":
    unittest.main()
