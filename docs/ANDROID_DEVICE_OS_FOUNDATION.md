# SovereignOS Android and dedicated-device foundation

## Product boundary

SovereignOS has one shared intelligence, workspace, policy and execution core with multiple clients. The current Android deliverable is a **Capacitor Android client APK** that connects to the authenticated SovereignOS API. It is not a replacement Android operating system, does not own the device, and does not execute privileged hardware actions.

The long-term product is a family of SovereignOS-designed devices. That requires a separate device-platform programme built on the Android Open Source Project (AOSP), supported hardware, signed system images, verified boot, update infrastructure and vendor hardware integration. We must not confuse an APK milestone with an OS milestone.

## Architecture

```text
SovereignOS Device
  Android System Layer (future AOSP product)
    Boot / Verified Boot / Device Owner / System UI / OTA
    Hardware Abstraction Layer (HAL) + vendor drivers
    Android Keystore / StrongBox / encrypted storage
  SovereignOS Device Services (future privileged, signed components)
    Identity & enrollment | Policy | Update agent | Device health
    Local inference broker | Workspace vault | Audit/event journal
  SovereignOS Client (current Capacitor APK)
    UI shell | secure API session | offline app shell
    permissions broker | notifications | attachment picker
  SovereignOS Core (shared backend contract)
    workspace isolation | memory | model router | agent execution
    approvals | audit | provider policy | sync
```

The current APK must remain useful on ordinary Android phones. Device-specific capabilities are added behind explicit interfaces and capability checks; the app must not assume it is a privileged system app.

## Current Android foundation (Phase A)

- Keep the web client as the shared UI source and Capacitor as the Android packaging bridge.
- Stable application ID: `bw.sovereignos.console`.
- Keep provider credentials, model-provider keys and privileged policy on the backend. Never embed them in APK assets, JavaScript bundles, Gradle files or build logs.
- Use authenticated HTTPS for remote API sessions. Localhost is for development only; do not ship a hard-coded development endpoint or bearer token.
- Keep offline support deliberately scoped to the app shell and user-approved local data. A cached shell is not a claim that cloud inference or remote workspaces operate offline.
- Treat Android permissions as just-in-time capabilities: request only when a user invokes a feature that needs them.
- Do not expose arbitrary shell, device-admin, accessibility-service or physical-device control from the ordinary client.
- Label simulated device telemetry as simulation. Physical device commands remain blocked until a trusted device gateway and explicit approvals exist.
- Generate a debug APK in CI for engineering validation. A debug APK is not a production release and is not Play-Store ready.

## Android security contract

1. **Transport:** HTTPS with normal platform certificate validation. No permissive trust manager, cleartext production traffic, or certificate-validation bypass.
2. **Authentication:** short-lived access sessions where supported; keep credentials out of persistent web storage and logs. Revoke sessions on logout.
3. **Secrets:** no model/provider secrets in the app. Android Keystore-backed storage is required before persisting device-bound refresh credentials.
4. **Data:** minimize local retention; encrypt sensitive local records; isolate workspaces and clear account-scoped caches on logout.
5. **Permissions:** no blanket permission requests at first launch. Explain purpose and request at point of use.
6. **Updates:** verify package signatures; keep signing keys outside CI source and repository. Never commit keystores or passwords.
7. **Device commands:** deny by default. Require enrolled device identity, authenticated gateway, replay protection, allow-listed commands, policy checks, user approval where appropriate and immutable audit events.
8. **Privacy:** disclose which data leaves the device and which provider receives it. Respect workspace boundaries and explicit model/provider consent.

## Local intelligence on Android

The Windows 4 GB profile is not the Android model profile. Android needs its own runtime and model-selection policy:

- Inspect ABI, RAM class, free storage, thermal state, battery state and available acceleration before offering a model.
- Prefer ARM64 builds and CPU fallback. Add GPU/NPU delegates only behind device-specific compatibility checks and measured acceptance tests.
- Download quantized model assets on demand, from pinned revisions, with SHA-256 verification before activation. Keep weights out of the APK.
- Store model assets in app-private storage and preserve them across app upgrades where compatible.
- Use one inference slot on constrained devices, bounded context/output, cancellation, thermal backoff and memory-pressure handling.
- Never silently switch from local inference to a remote provider. A remote fallback requires an explicit policy and user-visible disclosure/consent.
- Provide a genuinely useful no-model mode: workspace access, notes, task capture and cached help must not pretend to be model inference.

Initial mobile model targets should be benchmarked on representative hardware rather than fixed by marketing claims: entry tier 4 GB RAM (small model or no local LLM), mainstream 8 GB (small quantized model), premium 12–16 GB (larger quantized model where thermals permit). These are planning tiers, not guarantees.

## Dedicated SovereignOS device programme (Phase B/C)

### Phase B — device-ready Android client
- Hardened Android client with account/device enrollment, secure session lifecycle, app-private encrypted cache, push notification registration, share intents and attachment capture.
- Capability registry for camera, microphone, biometrics, secure hardware, connectivity, local inference and update state.
- Offline queue for user-created drafts/tasks with idempotency keys and explicit sync/conflict resolution.
- Device diagnostics with privacy-preserving telemetry and user-controlled export.
- Release pipeline for signed Android App Bundles/APKs with reproducible build metadata and SBOM.

### Phase C — SovereignOS system image
- Select a reference ARM64 board/device with a committed vendor support lifecycle and access to required kernel/device trees, firmware and HAL sources.
- Establish an AOSP product/device tree and reproducible build environment. Keep the platform fork separate from the application repository until hardware selection is real.
- Define bootloader unlock policy for development, then production Verified Boot (AVB), rollback protection, hardware-backed key attestation and signed OTA updates.
- Build the SovereignOS launcher/System UI, device enrollment and policy services as signed system components. Privileged permissions must be narrowly allow-listed.
- Implement A/B seamless updates, staged rollout, health checks, automatic rollback and recovery mode.
- Establish a monthly security patch process, vulnerability intake, SBOM, provenance, signing-key custody and end-of-life policy.
- Integrate vendor HALs and drivers only from supported, licensed sources. Do not assume a generic APK can control modem, camera, sensors or power management.

### Phase D — purpose-built hardware
- ARM64 SoC with supported mainline/vendor kernel and long-term security updates.
- Secure boot chain, hardware-backed keystore/StrongBox-class protection, rollback-resistant storage and A/B update partitions.
- Minimum planning target: 8 GB RAM / 128 GB storage; premium configuration 12–16 GB RAM. Entry devices may use 4 GB but should not promise capable local LLM inference.
- Replaceable battery where practical, repairable design, documented thermal envelope, Wi-Fi/cellular certification, GNSS, cameras and microphones selected to match privacy commitments.
- Dedicated hardware acceptance: battery life, thermal throttling, sustained inference, suspend/resume, radio stability, camera/mic privacy indicators, recovery and OTA rollback.

## Release gates

| Gate | Required evidence |
|---|---|
| Android shell | Capacitor build succeeds; APK artifact and SHA-256 produced |
| API integration | HTTPS/auth contract tests; no secrets in bundle; logout/session tests |
| Offline behavior | airplane-mode test; cached shell and queued draft behavior accurately represented |
| Device permissions | permission-denial and revocation tests; no blanket prompts |
| Local inference | per-device benchmark, verified model assets, memory/thermal tests |
| Production app | signed AAB, signing custody, SBOM, privacy disclosures, Play policy review |
| SovereignOS system image | reproducible AOSP build, AVB, signed OTA, rollback and recovery tests on selected hardware |

## Decision rule

Build the Windows product and shared core first. Android work should create a maintainable client boundary and device capability contract without diverting effort into an unsupported AOSP fork before a reference device, vendor support and engineering resources are secured.