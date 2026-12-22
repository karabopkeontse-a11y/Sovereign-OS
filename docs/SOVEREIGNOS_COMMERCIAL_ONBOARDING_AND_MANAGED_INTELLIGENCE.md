# SovereignOS One-Click Onboarding and Managed Intelligence

**Status:** Product and engineering specification for implementation  
**Branch:** `feature/one-click-managed-intelligence-onboarding`  
**Product outcome:** A customer installs SovereignOS without separately installing developer runtimes, registering for third-party model providers, or copying provider API keys.

This specification establishes the intended commercial customer experience. It does not claim that account billing, managed inference, packaged runtimes, or the complete onboarding flow are implemented.

## 1. Product promise

**One click. Ready to work.**

A customer downloads the official SovereignOS installer, starts setup, and receives a guided installation that performs routine work automatically. The installer discovers the device, selects a safe compatible profile, prepares the runtime, configures the application, validates the installation, and creates the launch entry.

Customer interaction is limited to decisions that genuinely require the customer's authority or preference:

- Accepting the applicable licence, privacy terms and essential notices.
- Granting operating-system permissions when a feature needs them.
- Choosing a storage location only when the default is unsuitable.
- Signing into a SovereignOS account to activate hosted services.
- Choosing a paid plan or approving a purchase.
- Approving optional components or actions that have meaningful cost, privacy, security or system impact.

No third-party provider account or API key should be required for the normal premium customer journey.

## 2. Distribution and installation

### Base installer

The supported customer installer must not require the customer to pre-install Python, Node.js, npm, Git, a compiler, or development tools.

Package or securely bootstrap the supported application runtime and web assets. Prefer a signed, reproducible application bundle with pinned dependencies over downloading arbitrary latest packages at install time.

The installer must:

1. Verify OS version, architecture, available storage and installer integrity.
2. Run a read-only hardware and compatibility scan before selecting optional runtime components.
3. Recommend a hardware profile and explain material limitations.
4. Install the core application and only the components required for the selected profile.
5. Create a user-writable data directory, secure local configuration and application shortcuts.
6. Run smoke tests for the installed runtime, API, web interface and selected capabilities.
7. Present a clear success state or actionable recovery report.
8. Support upgrade, repair, rollback and clean uninstall without deleting user data unless explicitly requested.

The normal installation should not require administrator elevation. If a component genuinely requires elevation, isolate that step, explain why, and request consent at that point.

### Hardware-aware setup

The profiler is read-only. It should inspect, where supported:

- OS version, architecture and compatibility.
- CPU model, cores and supported instruction sets.
- Total and available RAM.
- GPU adapter, driver, supported rendering backends and graphics health indicators.
- Storage capacity and free space.
- Audio devices and microphone availability.
- Network connectivity and metered-network state where available.
- Relevant permissions and runtime prerequisites.

Unknown values must be reported as unknown, not interpreted as absent. Shared graphics memory must not be represented as dedicated VRAM.

Profiles:

- **Minimal:** core application, deterministic tools, workspace storage and cloud access when enabled; no local LLM by default.
- **Constrained:** conservative resource budgets; optional tiny model only after explicit benchmark and approval.
- **Standard:** compatible local inference options and bounded context/concurrency.
- **Accelerated:** GPU/NPU inference only after backend detection and a successful smoke benchmark.
- **Gateway/server:** larger workloads on suitable hardware.

Do not silently download large model weights, change drivers, weaken OS security, create background services, add startup tasks, or open firewall ports. Optional resident services require explicit opt-in and visible controls.

## 3. Managed intelligence: customer experience

The customer buys a SovereignOS plan, not a bundle of third-party provider credentials.

The application authenticates the customer to SovereignOS. The SovereignOS service checks account status and entitlements, then routes eligible inference requests to approved providers using credentials held exclusively by the service.

The customer must never need to:

- Create a Groq, OpenRouter, Cloudflare, NVIDIA, Mistral or other model-provider account.
- Copy provider keys into a local `.env` file.
- Understand provider-specific billing, rate limits or authentication.
- Reconfigure the application when SovereignOS changes an upstream provider.

Local models and deterministic capabilities remain available independently of a premium subscription where supported by the device. A hosted account is required only for features that depend on SovereignOS-hosted services.

## 4. Credential and trust boundaries

There are three distinct credential classes:

1. **Upstream provider credentials:** service-owned secrets used by the managed inference gateway. These remain in a server-side secret manager or equivalent protected secret store. They are never distributed to clients, embedded in installers, placed in application databases as plaintext, or returned by APIs.
2. **Customer identity credentials:** the customer's SovereignOS login/session. Use a mature identity provider or a securely implemented account service. Store refresh/session credentials using platform-native secure storage; use short-lived, revocable access tokens.
3. **Optional user-owned integration credentials:** OAuth grants or keys for integrations the customer explicitly connects. Keep these separate from the managed inference provider pool and apply least-privilege scopes.

The desktop, web and Android clients call an authenticated SovereignOS API. They do not call premium upstream providers with a shared master key.

The service must enforce authorization server-side on every request. Client-supplied plan names, usage counters, workspace IDs or model names are not proof of entitlement.

Never place secrets in source control, public model configuration, installer assets, client bundles, logs, crash reports, analytics, task history or exported backups. Redact secrets from exceptions and diagnostics. Support rotation, revocation and incident response.

## 5. Managed inference gateway

Implement a provider-neutral service boundary between SovereignOS clients and upstream model providers.

Responsibilities:

- Authenticate the SovereignOS customer and validate the session.
- Resolve the customer's active subscription and entitlements from server-side records.
- Apply plan model access, request limits, token limits, concurrency limits and spend budgets.
- Enforce workspace and data-processing consent on every cloud request.
- Route requests to eligible providers/models using health, capability, cost, region and privacy policy.
- Apply bounded retries, provider/model circuit breakers and safe fallback.
- Meter input/output usage and record provider cost estimates or actual cost where available.
- Return a stable provider-neutral response and a truthful model/runtime identity.
- Provide administrative controls to disable a provider, model, region or account.
- Keep provider secrets entirely server-side.

The gateway must distinguish local inference, SovereignOS-managed cloud inference and any explicitly user-configured external service in the UI.

A fallback may move between providers only when the destination is covered by the customer's consent, plan and data-processing policy. Do not silently move a request from local processing to cloud, from a no-cost tier to a paid upstream route, or to a provider with materially different data handling. If no eligible fallback exists, explain the limitation and preserve the task for retry.

## 6. Plans, payments and usage economics

The commercial system needs a server-side subscription and entitlement ledger. A payment success redirect in the client is not sufficient to activate a plan.

Required records and controls:

- Customer account and subscription identity.
- Plan catalogue and versioned entitlements.
- Subscription state: trial, active, past due, paused, cancelled and expired as applicable.
- Verified payment-provider events and webhook signature validation.
- Idempotent payment and entitlement updates.
- Usage events with customer, request, model/provider, token counts, timestamps and workspace scope.
- Provider cost and margin reporting.
- Included allowances, rate limits, concurrency limits and fair-use policy.
- Graceful handling of failed payments, refunds, disputes, cancellation and renewal.
- Customer-visible plan, usage and billing status.
- Administrative reconciliation and audit trail.

Do not advertise unlimited premium inference until measured upstream costs, concurrency and abuse controls support that promise. Begin with transparent plan allowances and optional top-ups or higher tiers only after real usage economics are understood.

Payment-provider selection is a separate researched decision. Verify merchant onboarding, supported customer countries, payout availability, recurring billing, fees, refunds, taxes and webhook support for the markets SovereignOS will serve. Do not hard-code a provider before this review.

## 7. Customer privacy and consent

Before a cloud request, the customer must understand that relevant prompt content, selected conversation context, attachments or tool output may leave the device and be processed by an upstream provider.

Provide:

- Clear local/cloud status.
- A concise explanation of the data being sent and the purpose.
- A persistent setting to disable cloud processing.
- Workspace-aware cloud consent where appropriate.
- Provider/data-region policy and retention disclosures.
- A visible record of cloud usage without exposing secrets or unnecessary prompt content.
- Account export and deletion workflows, subject to clearly disclosed legal retention requirements.

Premium subscription does not mean blanket consent to upload every workspace or file.

## 8. Resilience and customer-facing behavior

Provider quota, outage, authentication, model retirement and billing failures are service conditions—not raw provider stack traces to show customers.

The service should classify these conditions, cool down unavailable routes, and choose only eligible alternatives. The UI should explain when the active model changes, when a task is paused, and whether a retry may consume allowance.

Never claim a task succeeded when the provider failed or the output was not verified. Preserve recoverable task state and allow safe retry.

## 9. Compatibility with existing SovereignOS work

This is an evolution of the existing SovereignOS core, not a replacement.

Preserve:

- Workspace isolation for conversations, memory, files, identities, agent tasks, discussions, plugin configuration, permissions and UI state.
- Existing provider-neutral model routing, circuit breakers, Qwen fallback coverage and local Ollama adapter.
- The deterministic/no-model path and offline usefulness.
- Explicit cloud-processing consent and existing human approval gates.
- The existing desktop API, web client, Android client and plugin architecture.
- Credential-free health reporting and secret redaction.

The current repository documentation describes customer-supplied provider keys and no managed premium entitlement. That describes the existing developer-oriented configuration, not the intended commercial customer experience. Implement a migration path that keeps developer/self-hosted mode available while adding managed-account mode. Do not break existing local development or silently reinterpret an existing `.env`.

## 10. Delivery phases

### Phase A — Customer installation foundation

- Turn the current Windows launcher into a true customer installer that does not require preinstalled developer runtimes.
- Package/bootstrap pinned Python/runtime and web components safely.
- Add hardware scan fixtures and a read-only Windows profiler.
- Add profile recommendation, install plan, progress, smoke tests, diagnostics, repair and uninstall.
- Preserve full visual identity and avoid unsafe graphics workarounds.

### Phase B — Identity and service boundary

- Define SovereignOS account/session contracts.
- Add authenticated client-to-service requests and short-lived session handling.
- Define server-side account, device, subscription, entitlement and usage schemas.
- Keep upstream provider credentials out of all clients.
- Add security tests for expired/revoked sessions, workspace isolation, secret leakage and forged entitlement claims.

### Phase C — Managed inference

- Implement provider-neutral gateway adapters.
- Connect existing routing/circuit-breaker logic behind the gateway.
- Add server-side secrets management, rotation and provider health controls.
- Add per-plan model access, quotas, usage metering and cost attribution.
- Add explicit cloud consent and eligible-provider fallback rules.

### Phase D — Payments and customer plans

- Select a payment provider after market and merchant-availability review.
- Implement checkout, verified webhooks, subscription ledger, cancellation/refunds and reconciliation.
- Add customer plan and usage screens.
- Load-test cost controls and abuse protection before commercial launch.

### Phase E — Product acceptance and release

- Test clean install on supported Windows versions and low-resource hardware.
- Test account creation/sign-in, local-only use, premium activation, expired plan, failed payment and account deletion.
- Test provider outage, quota exhaustion, provider rotation and no-eligible-fallback behavior.
- Verify no upstream provider credential appears in client binaries, logs, databases, crash output or exported files.
- Verify offline core operation and workspace isolation.
- Sign release artifacts, publish checksums and maintain a tested rollback path.

## 11. Release definition

SovereignOS is ready for a customer release only when a non-developer can install it on a clean supported device, complete only necessary consent and account steps, open the application, use included capabilities, activate premium service without obtaining provider keys, understand usage and billing, and recover safely from installation or service failures.

CI success alone is not customer acceptance. A clean-device installation, real hardware scan, account flow, managed inference request, usage metering, payment lifecycle and uninstall/repair test are required before claiming the complete commercial journey is ready.
