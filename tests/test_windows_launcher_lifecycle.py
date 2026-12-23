"""Contract tests for the installed Windows desktop launcher lifecycle."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts" / "Start-SOVEREIGNOS.ps1"


class WindowsLauncherLifecycleTests(unittest.TestCase):
    def test_single_instance_mutex_is_acquired_before_runtime_logs_are_touched(self):
        source = LAUNCHER.read_text(encoding="utf-8")
        mutex = source.index('Local\\SovereignOS.DesktopLauncher')
        log_cleanup = source.index('if (Test-Path $Stdout) { Remove-Item $Stdout -Force }')
        self.assertLess(mutex, log_cleanup)
        self.assertIn('$LauncherMutex.WaitOne(0)', source)
        self.assertIn('if (-not $MutexAcquired) { exit 0 }', source)

    def test_mutex_is_released_on_success_and_failure(self):
        source = LAUNCHER.read_text(encoding="utf-8")
        self.assertIn('} finally {', source)
        self.assertIn('$LauncherMutex.ReleaseMutex()', source)
        self.assertIn('$LauncherMutex.Dispose()', source)


if __name__ == "__main__":
    unittest.main()
