#!/usr/bin/env python3
"""Validate the Android client boundary without requiring an Android SDK."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"ANDROID FOUNDATION CHECK FAILED: {message}")


def main() -> int:
    config_path = ROOT / "clients/web/capacitor.config.json"
    package_path = ROOT / "clients/web/package.json"
    profile_path = ROOT / "clients/android/device-profile.json"
    workflow_path = ROOT / ".github/workflows/android-apk.yml"
    docs_path = ROOT / "docs/ANDROID_DEVICE_OS_FOUNDATION.md"
    runtime_path = ROOT / "clients/web/src/device-runtime.js"
    runtime_tests_path = ROOT / "clients/web/tests/device-runtime.test.js"

    for path in (config_path, package_path, profile_path, workflow_path, docs_path, runtime_path, runtime_tests_path):
        require(path.is_file(), f"required file missing: {path.relative_to(ROOT)}")

    config = json.loads(config_path.read_text(encoding="utf-8"))
    package = json.loads(package_path.read_text(encoding="utf-8"))
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    workflow = workflow_path.read_text(encoding="utf-8")
    docs = docs_path.read_text(encoding="utf-8")
    runtime = runtime_path.read_text(encoding="utf-8")
    runtime_tests = runtime_tests_path.read_text(encoding="utf-8")

    expected_id = "bw.sovereignos.console"
    require(config.get("appId") == expected_id, "Capacitor application ID changed unexpectedly")
    require(config.get("appName") == "SovereignOS", "Android display name must remain SovereignOS")
    require(config.get("webDir") == "dist", "Capacitor webDir must point to the production bundle")
    require("@capacitor/core" in package.get("dependencies", {}), "Capacitor core dependency missing")
    require("@capacitor/android" in package.get("dependencies", {}), "Capacitor Android dependency missing")
    require("@capacitor/cli" in package.get("devDependencies", {}), "Capacitor CLI dependency missing")
    require(profile.get("application_id") == expected_id, "device profile application ID mismatch")
    require(profile.get("current_delivery") == "capacitor-android-client", "current delivery must be accurately labelled")
    require(profile.get("not_yet_delivered"), "future OS capabilities must be explicitly listed as not yet delivered")
    require(profile.get("security_baseline", {}).get("secrets_in_client") is False, "client must not contain provider/API secrets")
    require(profile.get("security_baseline", {}).get("device_commands") == "deny-by-default", "device commands must default deny")
    require("npx cap add android" in workflow, "CI must generate the native Android project")
    require("npx cap sync android" in workflow, "CI must sync the Capacitor native project")
    require("assembleDebug" in workflow, "CI must build a debug APK")
    require("upload-artifact" in workflow, "CI must publish the APK artifact")
    require("sha256sum" in workflow, "CI must publish a checksum for the APK")
    require("AOSP" in docs and "not a replacement Android operating system" in docs,
            "documentation must distinguish the APK from a future system image")
    require("detectDeviceRuntime" in runtime and "resolveDeviceCapability" in runtime,
            "client must expose the fail-closed device capability boundary")
    require("CAPABILITY_CONTRACTS" in runtime and "plugin-invalid" in runtime,
            "native adapters must satisfy explicit method contracts before becoming available")
    require('permission: "not-required"' in runtime,
            "capabilities without Android runtime permissions must not be blocked by permission prompts")
    require("requestPermissions" not in runtime,
            "device discovery must not request permissions automatically")
    require("permission-denied" in runtime_tests and "permission-required" in runtime_tests,
            "device capability permission states must be regression-tested")
    require("plugin-invalid" in runtime_tests and "inherited" in runtime_tests,
            "invalid and inherited plugin registrations must fail closed")
    require("never requested during discovery" in runtime_tests,
            "permission discovery must remain non-interactive")

    # Guard against accidental credential literals in the app configuration/profile.
    serialized = json.dumps({"config": config, "profile": profile}).lower()
    for marker in ("api_key", "client_secret", "bearer ", "ghp_", "sk_live_"):
        require(marker not in serialized, f"credential-like marker found in Android config: {marker}")

    print("SovereignOS Android foundation contract: PASS")
    print(f"Application ID: {expected_id}")
    print("Delivery: Capacitor client APK (not an AOSP system image)")
    print("Secrets: none in app configuration; device commands: deny by default")
    return 0


if __name__ == "__main__":
    sys.exit(main())
