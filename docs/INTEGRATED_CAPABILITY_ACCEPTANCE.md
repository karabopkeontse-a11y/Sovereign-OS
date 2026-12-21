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

## 5. Regression and release evidence

- Platform validation and Windows desktop validation are separate required CI workflows.
- Automated green status proves the checked-in test/build paths passed; it does not prove live OAuth registration, physical-device UX, local application availability or user acceptance.
- Before release, retain the workflow run links, test summaries, target-machine smoke results and provider sign-in results alongside the commit SHA.
- Do not mark MAIL-001/MAIL-002, TOOL-001/TOOL-002 or SEC-001 as released until their documented real-world acceptance gates pass.
- Do not claim that a detected application is integrated merely because it appears in inventory.
- The local-tool inventory status badge must distinguish `CONNECTED · READY`, `DETECTED · NO TRUSTED ADAPTER`, `DETECTED · PLUGIN NOT INSTALLED`, `PLUGIN DISABLED`, `ADAPTER UNAVAILABLE` and `PERMISSION NOT GRANTED`. A ready action is shown only when the exact workspace plugin is enabled, its adapter is registered and its capability grant is present.


## 8. Workspace archive and recovery

**Implemented**
- Workspace deletion is a soft archive. The workspace is removed from active listings and normal API access, but its workspace ID and data remain retained.
- The Recovery Vault lists archived workspaces and restores the same identity, conversations, files, memory, agent history and plugin grants.
- Core workspaces and the last active workspace cannot be archived.
- Archived names remain reserved so a duplicate cannot silently shadow a recoverable workspace.

**Release checks**
- Create a user workspace, add a note, memory record, agent task and plugin grant, then archive it.
- Confirm the workspace disappears from the active selector and its normal API endpoints return 404.
- Confirm the Recovery Vault lists only metadata and does not expose archived private contents.
- Restore the workspace and confirm the original ID, files, memory, conversations and plugin grants remain intact.
- Confirm General and SovereignOS cannot be archived and the final active workspace is protected.
- Confirm an archived workspace cannot invoke plugins, create missions or receive new plugin installations until restored.
- Confirm queued/scheduled missions and collaboration runs are not claimed while archived and resume eligibility after restore.
- Confirm archive is refused while a mission, collaboration run, agent step or elevated plugin invocation is actively executing.
- Confirm unclaimed plugin approvals cannot be approved or claimed while archived; executing approvals block archive.
- Confirm repeated archive/restore requests fail safely and do not duplicate workspace records.

## 10. Tool integration truth and self-development

**Current local application inventory**
- Discovery is inventory-only. A detected executable is not an installed integration and receives no permission from discovery.
- Reviewed adapters currently cover workspace files/documents, Paint, GIMP, Krita, Inkscape and Photoshop image handoff, browser URL opening, public-page reading, email drafts and authenticated read-only mailbox access.
- Microsoft Word, Excel and PowerPoint can open validated workspace-owned DOCX, XLSX and PPTX files through the Office document adapter when the matching application executable is available; LibreOffice supports all four validated formats. Outlook/Thunderbird, WhatsApp/Telegram, Docker, OBS, FFmpeg and VLC may be detected, but detection alone does not make them callable tools. Git status, Python syntax/tests and Node syntax now have a separate workspace-scoped developer plugin; they are callable only after installation, capability grants and runtime preflight. Photoshop and Inkscape have raster image-handoff adapters, not full native project-format automation. Each optional capability still needs a reviewed adapter, workspace grant and runtime verification.
- Unknown or unsupported candidates remain disabled and should create an integration review request rather than launching arbitrary code.

**GitHub self-development (initial implementation)**
- `sovereign.github.developer` is registered as a trusted first-party plugin with repository inspection, bounded tree/source-file reading, CI check reading, isolated branch creation, bounded commits and draft pull-request creation.
- The Security Centre connects a fine-grained GitHub token and an explicit repository allowlist per workspace. The token is stored only in an approved native OS vault; plugin metadata stores account/allowlist only.
- Read operations are low risk. Branch creation and draft pull requests require durable approval; commits require high-risk approval. The plugin is installed disabled and receives no capability grant automatically.
- Mutations are restricted to `sovereignos/*` branches, non-force updates and bounded text files (40 KB per file, 48 KB total). Default-branch commits, credential/database files, workflow/action paths, merge, deployment and repository administration are not supported.
- Disconnect removes the local token, clears the allowlist, revokes workspace grants and disables the plugin.
- Live fine-grained token permissions, native vault availability and target-account acceptance remain external release checks. CI tests do not prove a live GitHub connection.
- See `docs/GITHUB_SELF_DEVELOPMENT.md` for setup, capability contracts and acceptance steps.

## 9. Workspace-specific action centres

- [ ] Confirm General remains project-neutral and provides personal research, planning, notes and document workflows.
- [ ] Confirm Nikolai Creative Studio exposes creative briefs, campaigns, brand content and production packages.
- [ ] Confirm Yard Truths exposes story pitches, source-led fact checks, editorial drafts and research dossiers.
- [ ] Confirm SmartFlow BW runs Thothi customer response, workflow design, triage and service-improvement workflows.
- [ ] Confirm Opportunity Finder supports opportunity discovery, validation, comparison and evidence-backed decision briefs.
- [ ] Confirm Social Lead Hunter supports ICP definition, public prospect research, qualification and human-reviewed outreach drafts.
- [ ] Confirm Hustle Pack BW supports business planning, offer creation, launch kits and low-cost validation.
- [ ] Confirm SovereignOS exposes engineering diagnosis, capability planning, integration review and release readiness.
- [ ] Confirm each workspace has distinct assistant operating rules, tool-family guidance and at least four quick actions.
- [ ] Create a user workspace from the command centre; confirm trimmed/case-insensitive duplicate handling, active user metadata and separate workspace context.
- [ ] Test a chat action end-to-end and a mission action through plan-first Agent Collaboration.
- [ ] Confirm document-oriented missions save artifacts only through approved workspace tools and verify the saved file.
- [ ] Confirm optional tool families are not presented as connected unless their trusted adapter and workspace grant are active.
- [ ] Confirm the workspace action centre reports installed plugin state, capability permission and adapter readiness without exposing configuration secrets.
- [ ] Confirm local Paint, LibreOffice, GIMP, Krita, Inkscape and Photoshop adapters report executable availability accurately; missing applications are blocked before an action is offered as ready.
- [ ] Confirm Paint, image editors and Office document launches report `opened` only after a visible window owned by the launched process contains the selected document name; otherwise report `launch_pending` and never claim the file is open.
- [ ] Switch workspaces while a profile request is in flight; confirm a late response cannot overwrite the newly selected workspace.
- [ ] Confirm unknown workspace IDs return 404 and cross-workspace memory/files/plugin grants remain inaccessible.
- [ ] Confirm no action card sends messages, publishes content, spends money, deletes data or actuates physical devices without the existing approval policy.

See `docs/WORKSPACE_ACTION_CENTRES.md` for the full capability and acceptance contract.


## 10. Workspace-local developer toolchain

- [ ] Confirm `sovereign.local.developer` v1.2.0 is registered as a first-party plugin with real adapters for Git status/init, Python syntax/unittest and Node syntax/tests.
- [ ] Confirm Git status is read-only, disables prompts/config hooks and rejects linked Git worktrees.
- [ ] Confirm Python syntax checks parse bounded source files without executing project code.
- [ ] Confirm Node syntax checks use only `node --check` on one workspace-relative JS/MJS/CJS file.
- [ ] Confirm Git initialization, Python unittest and Node test execution are high risk, create persisted Approval Centre requests and do not start before approval.
- [ ] Confirm Git initialization creates only local .git metadata; it does not add a remote, commit, push or access the network.
- [ ] Confirm Python and Node test execution use fixed runners, a reduced environment without inherited provider credentials, cancellation, a 180-second timeout and a 2 MB output ceiling. At least one test must be discovered; zero-test runs fail. Network isolation is not guaranteed and must be disclosed.
- [ ] Confirm all project paths resolve under the active workspace agent folder; absolute paths, traversal, symlinks and out-of-workspace paths are rejected.
- [ ] Confirm results are verified before a mission step is marked complete and failed checks remain failed rather than being reported as successful.
- [ ] Confirm Git/Python/Node detection alone does not grant capability; each workspace needs its own plugin installation, enablement and capability permissions.
- [ ] Confirm workspace `ready_for_execution` requires an adapter to be registered, preflight to be checked and `available=true`; unknown preflight is shown as pending, not ready.
- [ ] Confirm workspace-specific health checks cover workspace file storage, local inventory, browser/public reader, email handler-on-use, mailbox credential-vault connection, GitHub credential connection and local developer executables.
- [ ] Import a bounded project ZIP from Workspace Files; verify files land under the active workspace's `projects/<name>` folder and no code/dependencies are executed or installed.
- [ ] Confirm project import rejects traversal, symlinks, credentials/secrets, unsupported binaries, duplicate paths and oversized archives; skips .git, virtual environments, node_modules and build caches.
- [ ] Confirm Git status is only available for a normal in-workspace Git repository; ZIP import intentionally does not import .git metadata. Approved local Git initialization is available; remote clone/push is not.
- [ ] Confirm Python and Node dependency installs use separate workspace extension environments, persisted approval, pinned SHA-256/integrity locks and dependency verification.
- [ ] Confirm Python installs accept binary wheels only with --require-hashes; Node installs use npm ci --ignore-scripts and npm ls.
- [ ] Confirm dependency installation never imports extension code, executes npm lifecycle scripts or activates a third-party adapter.
- [ ] Confirm a reviewed trusted adapter and per-capability workspace grant are still required before any extension can execute.
- [ ] Confirm arbitrary Node build scripts remain future adapters. Docker, OBS and VS Code remain integration-request-only; FFmpeg and VLC are supported through the workspace media plugin.

See `docs/LOCAL_DEVELOPER_TOOLCHAIN.md` for exact operation schemas and acceptance steps.


## 11. Workspace media tools

- [ ] Confirm detected VLC and FFmpeg applications route to the active workspace's media missions only when their adapters, grants and preflight are ready.
- [ ] Confirm VLC accepts only a workspace-relative video under `media/`, disables network metadata lookups, and reports success only after its visible window is verified.
- [ ] Confirm FFmpeg requires persisted high-risk approval, uses the fixed 720p H.264/AAC profile, allows only local-file protocol, preserves the source, never overwrites an existing output, and verifies the published MP4.
- [ ] Confirm media input/output limits are enforced (100 MB source, 512 MB output, 10-minute duration, 180-second timeout and bounded diagnostics).
- [ ] Confirm video files are visible in Workspace Files but are not exposed as text-readable files.
- [ ] Confirm missing VLC/FFmpeg executables produce unavailable preflight and cannot be reported as ready.
- [ ] Confirm Docker, OBS and VS Code remain unready until trusted adapters are implemented; their detection only opens an integration request.

## 12. Workspace publishing integrations

- [ ] Confirm WordPress, Blogger and Facebook Page connections are stored independently per workspace.
- [ ] Confirm WordPress uses a public HTTPS site and verified Application Password, Blogger uses an OAuth refresh token and verified blog ID, and Facebook requires a Page ID and Page access token.
- [ ] Confirm credentials are stored only in an approved native OS credential vault and never in plugin configuration, browser storage, logs or agent prompts.
- [ ] Confirm a new publishing connection installs Sovereign Publishing Studio disabled; the user must separately enable it and grant exact capabilities.
- [ ] Confirm WordPress draft, publish and scheduled operations return a verified post ID, URL and state; featured images must be workspace-relative JPG, PNG or WebP files with matching file signatures.
- [ ] Confirm Blogger draft, publish and scheduled operations return a verified post ID and URL; scheduled posts must return a future publication timestamp.
- [ ] Confirm Facebook draft creation stores a local workspace draft and never claims it is a remote Facebook draft.
- [ ] Confirm Facebook Page publishing and scheduling require persisted approval, enforce the supported scheduling window and verify the returned post ID.
- [ ] Confirm provider timeouts and ambiguous responses are not reported as successful publication.
- [ ] Confirm disconnect removes the local credential, revokes publishing grants and disables the plugin without deleting remote content.
- [ ] Confirm Yard Truths publishes within the Nikolai Creative Studio Blogger setup and uses the Nikolai Creative Studio Facebook Page; no separate Yard Truths Facebook Page is created. Keep its editorial identity and logo distinct.
- [ ] Confirm the other known Facebook Page identity, Sephiri sa Masa, remains a separate destination and is connected only to an explicitly authorized workspace.
- [ ] Connect actual production websites and Pages only after the operator confirms CMS URLs, permissions and credentials.

See docs/PUBLISHING_AUTOMATION.md for provider and permission details.

## 13. Morning Intelligence background execution

- [ ] Confirm the desktop API lifespan starts the durable mission scheduler, mission worker and plugin worker together when background execution is enabled.
- [ ] Confirm all three services stop cleanly on API shutdown and durable leases/schedules recover after restart.
- [ ] Confirm /api/v1/runtime/workers is authenticated and reports scheduler, mission worker and plugin worker health without exposing payloads or credentials.
- [ ] Confirm Morning Intelligence shows the real worker health and warns when background execution is not running.
- [ ] Confirm recurring missions are promoted by the scheduler and actually executed by the mission/plugin workers.
- [ ] Confirm background work runs only while the computer is powered on and the SovereignOS runtime is active; do not promise execution while the machine is shut down or asleep.

See docs/MORNING_INTELLIGENCE_AUTOMATION.md for runtime behavior and recovery rules.
