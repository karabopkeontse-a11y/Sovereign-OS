"""Contract tests for the installed Windows desktop launcher lifecycle."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts" / "Start-SOVEREIGNOS.ps1"


class WindowsLauncherLifecycleTests(unittest.TestCase):
    def test_single_instance_mutex_is_acquired_before_runtime_logs_are_touched(self):
        source = LAUNCHER.read_text(encoding="utf-8")
        mutex = source.index('Local\\SovereignOS.DesktopLauncher')
        log_setup = source.index('$RunId = [Guid]::NewGuid().ToString')
        self.assertLess(mutex, log_setup)
        self.assertIn('$LauncherMutex.WaitOne(40000)', source)
        self.assertIn('Show-Notice "SovereignOS is already running or still shutting down.', source)

    def test_runtime_logs_are_unique_per_launch_and_never_deleted_before_start(self):
        source = LAUNCHER.read_text(encoding="utf-8")
        self.assertIn('desktop-runtime." + $RunId + ".stdout.log', source)
        self.assertIn('desktop-runtime." + $RunId + ".stderr.log', source)
        self.assertNotIn('Remove-Item $Stdout', source)
        self.assertNotIn('Remove-Item $Stderr', source)
        self.assertIn('Review $Stderr and $Stdout', source)

    def test_vite_preview_is_a_direct_child_with_explicit_shutdown(self):
        source = (ROOT / "sovereign_os_ultimate.py").read_text(encoding="utf-8")
        self.assertIn('node, str(vite_entry), "preview",', source)
        self.assertNotIn('node, str(npm_cli), "run", "preview"', source)
        self.assertIn('process.terminate()', source)
        self.assertIn('process.wait(timeout=8)', source)

    def test_installer_shows_active_progress_during_runtime_preparation(self):
        installer = (ROOT / "packaging" / "windows" / "SovereignOS.iss").read_text(encoding="utf-8")
        self.assertIn("WizardForm.ProgressGauge.Style := npbstMarquee", installer)
        self.assertIn("Preparing SovereignOS components. This may take a few minutes...", installer)
        self.assertIn("SovereignOS components prepared successfully.", installer)

    def test_mutex_is_released_on_success_and_failure(self):
        source = LAUNCHER.read_text(encoding="utf-8")
        self.assertIn('} finally {', source)
        self.assertIn('$LauncherMutex.ReleaseMutex()', source)
        self.assertIn('$LauncherMutex.Dispose()', source)


if __name__ == "__main__":
    unittest.main()
