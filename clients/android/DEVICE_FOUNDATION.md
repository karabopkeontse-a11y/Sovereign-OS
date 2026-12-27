# Android client and future SO device contract

The Android deliverable currently produced by CI is a Capacitor APK built from `clients/web`. This directory records the native-device boundary and future implementation rules; it is not a checked-in AOSP system image.

## Current client identity

- App ID: `bw.sovereignos.console`
- Display name: `SovereignOS`
- UI source: `clients/web`
- Packaging: Capacitor 7
- Current build: CI-generated debug APK
- Backend: SovereignOS authenticated API; production use requires HTTPS

## Native capability boundary

Future native integrations must be implemented as narrow Capacitor plugins with typed inputs/outputs and explicit permission checks. Keep UI code independent of vendor SDKs. Each capability reports availability, permission state and hardware support; absence or denial must degrade gracefully.

Initial capability interface names:
- `device.identity` — app installation identity and enrolled device ID (never raw hardware serial/IMEI).
- `device.secure-storage` — Keystore-backed app secrets.
- `device.biometrics` — user-presence confirmation, not silent authentication.
- `device.notifications` — notification permission and registration lifecycle.
- `device.share` — user-initiated share/import.
- `device.health` — app/device resource diagnostics with user consent.
- `device.inference` — local model availability and bounded inference status.

The web client now includes a fail-closed runtime detector and capability resolver in `clients/web/src/device-runtime.js`. It reports browser/native platform, and marks each capability unavailable until a native plugin is present and the invoking feature supplies a granted permission state. The resolver never requests permissions. The actual Android plugins remain future work.

## Do not do

- Do not bundle API/provider keys or a model file in the APK.
- Do not request accessibility, device-admin, VPN, SMS, call-log, location or microphone permissions at first launch.
- Do not collect IMEI, serial number, contacts or precise location as a device identifier.
- Do not add hidden background recording, arbitrary shell execution or unrestricted device control.
- Do not treat an emulator build as hardware validation.
- Do not use a debug signing key for production distribution.

## Future dedicated device

The future product requires an AOSP product/device tree, vendor-supported kernel/HALs, verified boot, signed system components, device owner/system policy, secure OTA and hardware acceptance. See [Android device OS foundation](../../docs/ANDROID_DEVICE_OS_FOUNDATION.md).