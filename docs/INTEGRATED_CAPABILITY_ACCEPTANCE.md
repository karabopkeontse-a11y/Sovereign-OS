# SovereignOS integrated capability acceptance

This checklist groups the mission scheduler, authenticated inbox, Security Centre, local tools and end-to-end regression into one release gate. It distinguishes implementation and automated CI from acceptance on the actual Windows machine and live provider accounts.

## 0. Model provider and cloud consent

**Implemented**
- Chat and streamed-chat API requests default to local model candidates only.
- Cloud model candidates are eligible only when the authenticated request explicitly includes allow_cloud_processing=true; the UI asks for workspace-session consent and carries that decision to the backend.
- When local and cloud candidates are configured but consent is absent, routing remains local-only even after local capacity failures. A cloud-only configuration is rejected before the request is sent.
- Voice model consent is separate from consent for online speech recognition; approving one does not silently approve the other.
- Model Health reports configured as untested until a successful live request; ready reflects recent successful use, not a promise that future requests cannot fail.

**Release checks**
- With local and cloud providers configured, send a chat request without cloud consent and verify the router receives local candidates only.
- With a cloud-only provider configured, verify the API rejects chat and streaming requests without consent before making a provider call.
- Approve cloud processing for a workspace session and verify the selected cloud provider can answer; confirm the UI identifies the cloud provider.
- Trigger a local-provider failure with cloud consent absent and verify there is no cloud fallback. Repeat with explicit consent and verify the configured fallback path.
- Confirm voice AI cloud consent and speech-recognition consent are presented separately.

## 1. Mission scheduling

**Implemented**
- Authenticated, workspace-scoped create/list/inspect/cancel API.
- Only a persisted registered-agent task step can be scheduled; arbitrary payloads are rejected.
- Explicit IANA timezone validation, UTC normalization, idempotency and one-shot execution policy.
- Agent Collaboration captures local date/time and the browser's IANA timezone.
- Morning Intelligence lists schedules, confirms cancellation and now exposes a bounded schedule lifecycle inspector. The inspector displays only schedule metadata and event type/timestamp, never the mission payload.

**Release checks**
- Create a schedule for a future eligible step; confirm it survives app restart.
- Confirm the schedule remains pending before its due time and promotes once after it is due.
- Confirm a repeated request does not create a duplicate.
- Confirm another workspace cannot inspect or cancel it.
- Confirm cancellation before promotion prevents queue insertion.
- Confirm an already-promoted mission is not falsely reported as cancelled.

## 2. Authenticated inbox

**Implemented**
- Separate `sovereign.mailbox` first-party plugin for Gmail and Microsoft 365.
- OAuth 2.0 authorization-code flow with PKCE, one-use state and verified provider identity.
- Tokens are stored only in an approved native OS credential vault; vault failures fail closed.
- Connection and agent grants are workspace-scoped. Agent access requires a separate explicit confirmation.
- Agent capabilities are bounded to inbox search and selected-message reading. No send, forward, delete, move, rules, settings or attachment-download capability exists.
- Mail content is treated as untrusted external input; security audit events contain metadata rather than message bodies or tokens.

**External prerequisites / release checks**
- Configure the provider's public-client application ID and exact loopback callback locally; do not commit credentials.
- Complete a real Gmail or Microsoft 365 sign-in on the target Windows machine.
- Confirm the provider identity and connected status, then explicitly enable agent access in the intended workspace.
- Test inbox search and one selected message; confirm attachments and write actions are unavailable.
- Pause agent access, disconnect, and separately revoke the provider-side app grant.
- Live provider registration and sign-in are not established by unit tests or CI.

## 3. Security Centre

**Implemented**
- Dedicated workspace-aware Security Centre with identity, authorization, execution-integrity, data-protection and network-egress boundaries.
- Deny-by-default plugin installation and workspace grants; trusted built-in adapters only; authorization is rechecked at dispatch.
- Durable human approval for elevated actions; browser launch and page reading do not inherit browser cookies or credentials.
- Inventory and audit views are redacted; mailbox credentials are never returned to the frontend.
- Threat model documents assets, trust boundaries, credential theft, privilege escalation, SSRF, malicious adapters, prompt injection, incident response and residual risks.

**Release checks**
- Verify workspace A cannot see workspace B's connections, grants, inventory requests or audit history.
- Verify unknown applications have no executable capability.
- Revoke a capability after creating an approval and confirm dispatch is blocked.
- Verify no token, authorization code, message body or file content appears in security audit output.
- Treat compromised OS accounts, administrator malware and provider compromise as residual host/provider risks; this feature is not a substitute for endpoint protection or disk encryption.

## 4. Local tools and browser

**Implemented**
- Bounded startup/on-demand application inventory. Discovery never launches, installs, imports or authorizes an application.
- Known candidates are classified conservatively; unknown applications remain unclassified and disabled.
- Reviewed first-party adapters provide supported workflows for Paint, GIMP, Krita, documents and browser operations.
- Browser launch remains a medium-risk, per-action-approved operation. A separate `sovereign.browser.reader` plugin exposes `browser.read_public_page` to agent missions only after an explicit workspace grant; it uses pinned public IPs, revalidates redirects, blocks private networks and HTTPS downgrade, sends no cookies or browser credentials, executes no scripts, and labels returned text as untrusted.
- Integration requests for unknown tools are durable review requests, not arbitrary code execution. A new tool becomes executable only after a reviewed, shipped trusted adapter and explicit workspace grant exist.

**Release checks**
- Scan on startup and on demand; confirm inventory is bounded and repeatable.
- Confirm unknown applications remain disabled after rescanning.
- Create a harmless workspace-owned test file/image and open it in the selected installed editor.
- Confirm no personal folders are scanned or modified.
- Confirm browser launch requires its per-action approval. Confirm agent page reading is unavailable until the public reader is installed and explicitly granted in that workspace; another workspace must not inherit the grant. Test private-IP rejection, unsafe schemes, mixed public/private DNS answers, redirect revalidation and HTTPS downgrade rejection.

## 6. Role-driven workspace capability provisioning

**Implemented**
- Creating a workspace automatically infers its operating role from the name, purpose and role prompt, or accepts an explicit supported role.
- A persisted, workspace-scoped capability profile is provisioned with outcome workflows, success metrics and safeguards.
- General capabilities are included alongside role-specific capabilities so the role prompt is a starting point, not a ceiling.
- Capabilities distinguish native workflows from plugin-required integrations and approval-gated actions; a blueprint never pretends an uninstalled plugin or unapproved external action is already enabled.
- Authenticated API responses expose the generated profile, and a dedicated endpoint retrieves it for the selected workspace.
- Profiles survive restart and remain attached to their owning workspace.

**Release checks**
- Create Sales, Marketing, Engineering, Creative, Research, Finance, Operations, Support and Security workspaces; verify each receives the matching role pack plus core capabilities.
- Create a generic workspace with a detailed role prompt; verify role inference uses the prompt rather than only the workspace name.
- Verify plugin-required and approval-gated capabilities are clearly distinguished from native capabilities.
- Verify profile retrieval requires authentication and an unknown workspace is rejected.
- Restart the app and confirm each profile persists; archive and restore a workspace and confirm its profile remains attached.
- Confirm capability provisioning does not grant plugin permissions, send messages, publish campaigns, spend money, or deploy to production.

## 7. Regression and release evidence

- Platform validation and Windows desktop validation are separate required CI workflows.
- Automated green status proves the checked-in test/build paths passed; it does not prove live OAuth registration, physical-device UX, local application availability or user acceptance.
- Before release, retain the workflow run links, test summaries, target-machine smoke results and provider sign-in results alongside the commit SHA.
- Do not mark MAIL-001/MAIL-002, TOOL-001/TOOL-002 or SEC-001 as released until their documented real-world acceptance gates pass.
- Do not claim that a detected application is integrated merely because it appears in inventory.


## 8. Tool and plugin operational readiness

SovereignOS must distinguish the following states in every tool/plugin surface; a single green "connected" indicator is not sufficient:

- **Discovered**: the host application or provider candidate was detected. This does not mean it is integrated.
- **Adapter available**: a trusted, shipped adapter is registered in the runtime. This does not install or grant it.
- **Installed**: the plugin is installed for this workspace.
- **Granted**: the specific capability permission is enabled for this workspace.
- **Approval required**: the exact elevated action is waiting for the user's decision.
- **Ready**: prerequisites are satisfied and a supported health or harmless operation has succeeded recently.
- **Unavailable / needs setup**: a dependency, provider account, credential-vault capability, application binary or permission is missing.
- **Failed**: the most recent attempted operation failed. The result must include a safe, actionable reason and must not mark the integration ready.

The local application inventory is a background, inventory-only service. API construction, native window opening, mission-worker startup and unrelated plugin dispatch must not wait for discovery. The Local Tool Discovery plugin must return the shared inventory snapshot rather than launch a second scan in the mission worker. Inventory readers use synchronized snapshots; a scan failure is isolated and visible.

### Cross-plugin acceptance matrix

For every registered first-party plugin and every capability, verify:
1. Registry metadata matches the shipped adapter contract and the runtime adapter is present.
2. Workspace installation and each capability grant are independent and survive restart.
3. An ungranted workspace cannot invoke the capability; another workspace cannot inherit the grant.
4. Risk level and exact-action approval are enforced immediately before dispatch.
5. A missing host application, offline provider, expired authorization, unavailable vault, timeout or adapter exception returns a clear bounded failure and does not crash the desktop/API or unrelated mission workers.
6. Durable queued work remains inspectable and follows its retry/lease policy after restart.
7. Successful live operations have evidence and timestamps; inventory detection or adapter registration alone must never be displayed as operational readiness.

### External service reality checks

Gmail, Microsoft 365 and other provider integrations require real account registration, sign-in, consent and provider-side availability. Paint, LibreOffice, GIMP and Krita require the relevant application to be installed and accessible. Browser launch and public-page reading are distinct capabilities. These cannot be declared live-ready from static tests or a local inventory result alone.
