"""Regression guards for the shared SovereignOS desktop identity and shell mode."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DesktopShellContractTests(unittest.TestCase):
    def test_desktop_header_and_core_use_the_same_master_svg(self):
        source = (ROOT / "sovereign_os_ultimate.py").read_text(encoding="utf-8")
        self.assertIn('app.add_static_files("/sovereign-assets", str(MASTER_BRAND_ASSET))', source)
        self.assertIn('src="/sovereign-assets/sovereign-os-mark.svg"', source)
        self.assertIn('desktop-brand-mark" src="/sovereign-assets/sovereign-os-mark.svg"', source)

    def test_master_mark_preserves_adopted_layering(self):
        mark = (ROOT / "clients" / "web" / "public" / "sovereign-os-mark.svg").read_text(encoding="utf-8")
        self.assertIn("SovereignOS official SO monogram", mark)
        self.assertIn("O visibly overlaps the S", mark)
        self.assertIn("O is deliberately rendered second", mark)

    def test_web_and_installed_pwa_use_the_same_master_mark(self):
        index = (ROOT / "clients" / "web" / "index.html").read_text(encoding="utf-8")
        manifest = (ROOT / "clients" / "web" / "public" / "manifest.webmanifest").read_text(encoding="utf-8")
        self.assertIn('rel="icon" href="./sovereign-os-mark.svg"', index)
        self.assertIn('"src":"./sovereign-os-mark.svg"', manifest)

    def test_2050_chat_surface_has_fixed_composer_and_desktop_rail(self):
        source = (ROOT / "sovereign_os_ultimate.py").read_text(encoding="utf-8")
        self.assertIn("2050 intelligence workspace: visual system upgrade", source)
        self.assertIn(".chat-input-row{flex:0 0 auto!important", source)
        self.assertIn(".sovereign-desktop-dock{left:18px!important", source)
        self.assertIn(".chat-bubble-assistant{", source)
        self.assertIn(".desktop-brand-mark{", source)

    def test_low_resource_rendering_profile_disables_continuous_compositing_effects(self):
        script = (ROOT / "clients" / "web" / "src" / "main.js").read_text(encoding="utf-8")
        styles = (ROOT / "clients" / "web" / "src" / "style.css").read_text(encoding="utf-8")
        self.assertIn("navigator.hardwareConcurrency", script)
        self.assertIn("navigator.deviceMemory", script)
        self.assertIn('classList.add("so-low-resource-rendering")', script)
        self.assertIn(".so-low-resource-rendering *::before", styles)
        self.assertIn("animation: none !important", styles)
        self.assertIn("transition: none !important", styles)
        self.assertIn("backdrop-filter: none !important", styles)
        self.assertIn(".so-low-resource-rendering .orb-ring", styles)

    def test_launcher_uses_unique_runtime_logs_and_reports_the_current_log_location(self):
        launcher = (ROOT / "scripts" / "Start-SOVEREIGNOS.ps1").read_text(encoding="utf-8")
        self.assertIn('$LaunchId = "{0}-{1}"', launcher)
        self.assertIn('$Stdout = Join-Path $LogDir ("desktop-runtime-" + $LaunchId + ".stdout.log")', launcher)
        self.assertIn('$Stderr = Join-Path $LogDir ("desktop-runtime-" + $LaunchId + ".stderr.log")', launcher)
        self.assertIn("Review the current launch logs in the active workspace logs folder.", launcher)
        self.assertNotIn("Review desktop-runtime.stderr.log and desktop-runtime.stdout.log", launcher)

    def test_launcher_offers_safe_interactive_workspace_choice(self):
        launcher = (ROOT / "scripts" / "Start-SOVEREIGNOS.ps1").read_text(encoding="utf-8")
        self.assertIn('$ApplicationWorkspace = [IO.Path]::GetFullPath((Join-Path $Root "sovereign_workspace"))', launcher)
        self.assertIn("$RegisteredWorkspacePopulated = $false", launcher)
        self.assertIn("$WorkspaceChoices = @($PopulatedCandidates)", launcher)
        self.assertIn('Choose your SovereignOS workspace', launcher)
        self.assertIn("More than one workspace contains data.", launcher)
        self.assertIn("Use selected workspace", launcher)
        self.assertIn("Other workspaces will be kept exactly as they are", launcher)
        self.assertIn("You can keep both.", launcher)
        self.assertIn("Workspace selection cancelled; installation identity and workspace data were not changed.", launcher)
        self.assertIn("The selected workspace is no longer available.", launcher)
        self.assertIn("Other candidates retained untouched:", launcher)
        self.assertIn('New-ItemProperty -Path $IdentityKey -Name "WorkspaceDir"', launcher)
        self.assertIn("} elseif ($RegisteredWorkspace) {", launcher)
        self.assertIn("The registered SovereignOS workspace is missing:", launcher)
        self.assertIn("no replacement workspace was created.", launcher)
        self.assertIn('Join-Path $env:LOCALAPPDATA "SovereignOS\\Data\\sovereign_workspace"', launcher)
        self.assertNotIn('Join-Path $env:LOCALAPPDATA "SovereignOS\\\\Data\\\\sovereign_workspace"', launcher)
        self.assertNotIn('throw ("Multiple populated customer workspaces', launcher)


    def test_desktop_shortcuts_use_hidden_script_host_not_a_console_batch_file(self):
        installer = (ROOT / "scripts" / "Install-SovereignOS-Desktop.ps1").read_text(encoding="utf-8")
        hidden_launcher = (ROOT / "START-SOVEREIGNOS-DESKTOP.vbs").read_text(encoding="utf-8")
        self.assertIn('START-SOVEREIGNOS-DESKTOP.vbs', installer)
        self.assertIn('System32\\wscript.exe', installer)
        self.assertIn('$Shortcut.TargetPath = $WindowsScriptHost', installer)
        self.assertIn('$Shortcut.Arguments = \'"\' + $HiddenLauncher + \'"\'', installer)
        self.assertNotIn('$Shortcut.TargetPath = $Launcher', installer)
        self.assertIn('shell.Run command, 0, False', hidden_launcher)
        self.assertIn('Start-SOVEREIGNOS.ps1', hidden_launcher)
        self.assertIn('vbCritical', hidden_launcher)

    def test_local_model_launcher_reverifies_pinned_model_before_start(self):
        launcher = (ROOT / "scripts" / "Start-SovereignOS-LocalModel.ps1").read_text(encoding="utf-8")
        self.assertIn("57d1997790d1744fba5b40a7317df71ea5e2acee28c47e78f0cce39c0703f8cf", launcher)
        self.assertIn("Get-FileHash -LiteralPath $ModelPath -Algorithm SHA256", launcher)
        self.assertIn("Local model SHA-256 verification failed", launcher)

    def test_local_model_installer_defaults_to_local_only_routing(self):
        installer = (ROOT / "scripts" / "Install-SovereignOS-LocalModel.ps1").read_text(encoding="utf-8")
        self.assertIn('SetEnvironmentVariable("SOVEREIGN_MODEL_ORDER", "llamacpp", "User")', installer)
        self.assertNotIn('SetEnvironmentVariable("SOVEREIGN_MODEL_ORDER", "llamacpp,', installer)

    def test_installer_shows_visible_progress_during_hidden_runtime_preparation(self):
        installer = (ROOT / "packaging" / "windows" / "SovereignOS.iss").read_text(encoding="utf-8")
        self.assertIn("WizardForm.ProgressGauge.Style := npbstMarquee", installer)
        self.assertIn("WizardForm.StatusLabel.Caption := 'Preparing SovereignOS. Checking and installing required components...'", installer)
        self.assertIn("setup remains open until completion.", installer)
        self.assertIn("WizardForm.ProgressGauge.Position := 100", installer)

    def test_windows_installer_signing_is_verified_or_explicitly_marked_unsigned(self):
        workflow = (ROOT / ".github" / "workflows" / "windows-desktop.yml").read_text(encoding="utf-8")
        self.assertIn("WINDOWS_SIGNING_CERTIFICATE_BASE64", workflow)
        self.assertIn("WINDOWS_SIGNING_CERTIFICATE_PASSWORD", workflow)
        self.assertIn("Import-PfxCertificate", workflow)
        self.assertIn("1.3.6.1.5.5.7.3.3", workflow)
        self.assertIn("Get-AuthenticodeSignature", workflow)
        self.assertIn("verify /pa /v", workflow)
        self.assertIn("UNSIGNED - no code-signing certificate configured", workflow)
        self.assertIn("SIGNING_STATUS", workflow)
        self.assertIn("Remove-Item -LiteralPath $pfxPath -Force", workflow)
        self.assertIn("$existingThumbprints = @(Get-ChildItem", workflow)
        self.assertIn("$imported.Thumbprint -notin $existingThumbprints", workflow)

    def test_native_window_has_safe_browser_fallback(self):
        source = (ROOT / "sovereign_os_ultimate.py").read_text(encoding="utf-8")
        self.assertIn('os.getenv("SOVEREIGN_NATIVE_WINDOW", "auto")', source)
        self.assertIn('webview_available = importlib.util.find_spec("webview") is not None', source)
        # Native mode must launch through PyWebView.
        self.assertIn("if native_mode:", source)
        self.assertIn("webview.create_window(", source)
        self.assertIn("webview.start(", source)

        # Missing PyWebView or invalid configuration must fall back safely.
        self.assertIn("if native_mode and not webview_available:", source)
        self.assertIn("Unrecognised SOVEREIGN_NATIVE_WINDOW", source)

        # Browser mode must explicitly use NiceGUI's non-native browser mode.
        self.assertIn('print("Launching SovereignOS in local browser mode.")', source)
        self.assertIn("ui.run(", source)
        self.assertIn("native=False", source)
        self.assertIn("show=True", source)


if __name__ == "__main__":
    unittest.main()
