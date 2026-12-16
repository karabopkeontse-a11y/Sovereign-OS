# SovereignOS Capability Register

**Product target:** at least 200 distinct, meaningful, working capabilities.
**Counting rule:** only capabilities in `VERIFIED` or `RELEASED` count, and only after their acceptance tests pass. Planned, implemented, and testing items do not count.
**Lifecycle:** `PLANNED → IN DEVELOPMENT → TESTING → VERIFIED → RELEASED`.

Each capability must have a real user outcome, permission model, online/offline classification, dependencies, verification strategy, and tests. Duplicate variants, decorative controls, and disconnected placeholders are excluded.

## Current count

| Measure | Count |
|---|---:|
| Verified / released | 21 |
| In development | 1 |
| In testing | 16 |
| Planned | 0 |
| Minimum product target | 200 |

Mission queue, scheduler, and worker capabilities are counted only where their focused acceptance suites have passed. MISSION-013 completed payload-kind isolation, worker recovery, and mission runtime acceptance (worker supervisor 11/11, registered-agent worker 4/4, mission runtime 23/23; user-reported local results on 2026-11-23). MISSION-014 is VERIFIED from the user's 2026-11-23 local acceptance report: all requested focused API/worker integration tests, API regression suite (33/33), Python syntax compilation, and JavaScript syntax check passed. The 200-capability target remains in progress.

## Mission runtime

MISSION-015 is in TESTING. The existing Specialist collective / Group Mission panel has been moved into the primary Agent Collaboration workspace beside the durable task queue, and the workspace now renders saved agent identities. Empty model responses no longer reach checkpoint persistence: orchestration tries one other configured candidate, then records a descriptive failed checkpoint if that response is also empty. Local syntax, regression and desktop smoke acceptance are pending; do not count MISSION-015 yet.

| Stable ID | Capability | User outcome | Permissions | Connectivity | Dependencies | Verification / tests | Status |
|---|---|---|---|---|---|---|---|
| MISSION-001 | Durable mission creation | Save a mission so it survives closing the browser or restarting the app | Workspace-scoped mission-create permission | Offline-capable | SQLite mission store | Reopen store and retrieve same mission | VERIFIED |
| MISSION-002 | Mission idempotency | Repeated submissions do not create duplicate jobs | Same workspace and idempotency key | Offline-capable | MISSION-001 | Replay same key; reject changed input | VERIFIED |
| MISSION-003 | Workspace-isolated mission records | Users see and operate only missions in the active workspace | Workspace membership | Offline-capable | Workspace store | Cross-workspace retrieval returns no record | VERIFIED |
| MISSION-004 | Scheduled eligibility | Future missions are not claimed before their due time | Mission-create permission | Offline-capable | Durable timestamps | Future-dated job remains unclaimed | VERIFIED |
| MISSION-005 | Priority-aware queue ordering | Higher-priority eligible work is claimed first | Worker permission | Offline-capable | MISSION-001 | Competing eligible jobs claim in priority order | VERIFIED |
| MISSION-006 | Atomic worker claims | Concurrent workers cannot execute the same queued mission | Worker identity | Offline-capable | SQLite transactional claim | Concurrent claim test yields one winner | VERIFIED |
| MISSION-007 | Worker lease and heartbeat | A worker can prove it is still responsible for a running mission | Lease-owner identity | Offline-capable | MISSION-006 | Heartbeat extends lease; foreign worker is rejected | VERIFIED |
| MISSION-008 | Expired-lease recovery | Work can be reclaimed after worker or process interruption | Worker identity | Offline-capable | MISSION-007 | Restart store and reclaim expired lease | VERIFIED |
| MISSION-009 | Bounded mission attempts | Interrupted work cannot retry forever | Mission policy | Offline-capable | MISSION-008 | Exhausted expired lease becomes failed | VERIFIED |
| MISSION-010 | Audited mission lifecycle | Pause, resume, completion, failure and cancellation have durable event history | Workspace-scoped mission control; running changes require lease owner | Offline-capable | MISSION-001 | Verify valid transitions and ordered event history | VERIFIED |

| MISSION-011 | Independent durable mission worker supervisor | Execute claimed missions outside API and browser lifetimes and persist verified outcomes | Workspace-scoped worker identity; explicit executor registration; lease-owner-only lifecycle updates | Offline-capable core; executor declares its own connectivity | MISSION-001 through MISSION-010; explicit executor interface | Result persistence, heartbeat, retry backoff, non-retryable failure, attempt exhaustion, shutdown, workspace isolation; latest user-reported local acceptance: 11/11 passed (2026-11-23), including heartbeat lease-loss protection and process-restart reclaim | VERIFIED |

| MISSION-012 | Permission-aware registered agent step execution and recovery | Execute approved workspace tools once, persist execution intent and reconcile interrupted file operations without overwriting conflicting data | Workspace-scoped task/step; persisted approval for non-read-only actions; registered tools only | Offline-capable workspace tools | MISSION-011; TaskStore; registered workspace tools | Atomic concurrent claim; receipt persistence and replay; crash after note creation; effect-applied recovery; conflicting-file protection; worker adapter approval enforcement and shutdown replay (4/4); worker heartbeat lease-loss and process-restart reclaim (11/11); service suite (9/9) | VERIFIED |

| MISSION-013 | Mission payload-type isolation | Run one registered mission family without consuming unrelated scheduled or future mission types | Worker claims are filtered by an explicit payload kind; workspace and lease rules remain unchanged | Offline-capable queue routing | MISSION-001 through MISSION-012 | User-reported local acceptance: worker supervisor 11/11 (including payload-kind isolation and unrelated expired-lease protection), registered-agent worker 4/4, mission runtime 23/23 | VERIFIED |
| MISSION-014 | Desktop-integrated registered-agent mission runtime | Queue approved workspace-tool steps from Agent Collaboration and continue verified safe steps in the background across browser disconnects | Workspace-scoped enqueue and status; registered-tool allowlist; persisted approval for non-read-only steps; explicit worker enablement | Offline-capable registered workspace tools | MISSION-011 through MISSION-013; API lifespan; desktop launcher; Agent Collaboration UI | User-reported local acceptance on 2026-11-23: focused API/worker integration suites passed; API regression 33/33; Python compile and JavaScript syntax checks passed. Covers durable enqueue/idempotency, ordered safe-step chaining, approval boundary, workspace isolation, background completion and shutdown | VERIFIED |
| MISSION-015 | Unified Agent Collaboration control centre | Manage durable missions, the persistent Agent Council, specialist discussion, registered task steps and verified progress from one primary workspace | Workspace-scoped identity, discussion, mission and task access; existing human approval gates retained | Offline-capable local mission/task controls; specialist model discussion requires configured model connectivity | MISSION-014; existing durable collaboration checkpoints; workspace agent identity API | Regression coverage for empty and fragmentary responses (below 80 characters) across the configured model fallback chain; live chronological multi-speaker transcript sourced from persisted discussion messages, with distinct agent names/roles, proposal/review/reply labels and Leader synthesis, alongside the stage-by-stage checkpoint feed; browser acceptance for first-class navigation, saved council roster, task queue and safe-step visibility; desktop reconnect/recovery smoke test | TESTING |

MISSION-012 is VERIFIED from the user's reported focused local acceptance results on 2026-11-23: execution service 9/9, registered-agent worker integration 4/4, and worker supervisor/recovery 11/11. The lease-loss test confirms a stale worker cannot persist its result after losing heartbeat ownership; the restart test confirms a new worker reclaims an expired lease and completes the existing mission. MISSION-013 is VERIFIED from the user's reported focused local acceptance results on 2026-11-23: worker supervisor 11/11, registered-agent worker 4/4, and mission runtime 23/23. These are focused acceptance results, not a full-repository test claim. MISSION-014 is VERIFIED from the user's 2026-11-23 local report: all requested focused API/worker integration tests and syntax checks passed, and the API regression suite passed 33/33. This is focused validation, not a full-repository test claim.

## Mission scheduling

| Stable ID | Capability | User outcome | Permissions | Connectivity | Dependencies | Verification / tests | Status |
|---|---|---|---|---|---|---|---|
| SCHED-001 | Durable one-time schedule definitions | Save a future mission schedule that survives application restarts | Workspace-scoped mission scheduling permission | Offline-capable | SQLite schedule store | Migration, persistence, workspace isolation, idempotent create | VERIFIED |
| SCHED-002 | Timezone-aware one-time scheduling | Schedule a mission using an explicit IANA timezone and UTC offset | Workspace-scoped mission scheduling permission | Offline-capable | SCHED-001; Python zoneinfo and tzdata | Reject naive, unknown, or mismatched timezone inputs; normalize due time to UTC | VERIFIED |
| SCHED-003 | Idempotent due-schedule promotion | Convert each due schedule into exactly one existing queue job | Workspace-scoped scheduler/queue permission | Offline-capable | SCHED-001; mission queue | Due gating, atomic concurrent promotion, queue linkage, audit events | VERIFIED |

| SCHED-004 | Durable recurring schedule definitions | Save daily or selected-weekday missions that survive restarts | Workspace-scoped scheduling permission | Offline-capable | Schema v8; IANA timezone database | Daily/weekly persistence, idempotency, workspace isolation, restart tests | VERIFIED |
| SCHED-005 | Explicit daylight-saving-time policies | Choose how nonexistent and ambiguous local times are handled | Schedule-owner configuration | Offline-capable | SCHED-004; Python zoneinfo | Spring-forward skip/shift and fall-back first/second-fold tests | VERIFIED |
| SCHED-006 | Idempotent recurring occurrence promotion | Catch up due occurrences without duplicate queue jobs after restart or concurrent scheduler workers | Workspace-scoped scheduler/queue permission | Offline-capable | SCHED-004; mission queue | Missed-run catch-up, unique occurrence keys, concurrent promotion and audit tests | VERIFIED |

| SCHED-007 | Independent mission scheduler supervisor | Promote due one-time and recurring schedules without relying on API requests or browser sessions | Workspace-scoped scheduler process; read/promote only | Offline-capable | SCHED-001 through SCHED-006; SQLite store | Multi-workspace promotion, repeated-cycle idempotency, failure isolation, health reporting, bounded loop and graceful stop; user-reported local acceptance: supervisor 5/5 and mission runtime 23/23 passed (2026-11-23) | VERIFIED |
| SCHED-008 | Workspace-scoped registered-step scheduling | Schedule one eligible persisted Agent Collaboration task step for a chosen local date and time | Authenticated active-workspace scheduling; read-only steps or persisted approval for effects; registered tools only | Offline-capable local worker; local timezone conversion in client | SCHED-001 through SCHED-007; MISSION-012 and MISSION-014; Agent Collaboration UI | API tests for exact payload contract, workspace ownership, predecessor ordering, approval boundary, duplicate/queued-step rejection and idempotency; frontend tests for local-time controls; consolidated Windows desktop acceptance pending | TESTING |

SCHED-007 is verified from the user's focused local acceptance results: scheduler supervisor 5/5 and mission runtime 23/23 passed (2026-11-23). This is not a full-repository test claim.

MISSION-011 is verified from the user's focused local acceptance result: worker supervisor 8/8 passed (2026-11-23), with worker/store syntax compilation also successful. The heartbeat test checks the persisted heartbeat during execution; terminal transitions correctly clear active heartbeat and lease fields. This is not a full-repository test claim.

## Morning Intelligence

| Stable ID | Capability | User outcome | Permissions | Connectivity | Dependencies | Verification / tests | Status |
|---|---|---|---|---|---|---|---|
| MORN-001 | Evidence-backed workspace morning briefing | Review saved mission outcomes, active/blocked tasks, pending approvals and recent verification activity in one concise workspace-scoped report | Authenticated workspace access; read-only aggregation; existing approval decisions remain separate | Offline-capable from local SQLite records | Mission runtime, TaskStore task timeline, Approval Centre, `sovereign_core.briefing` | Unit tests for counts, ordering, output bounds and sensitive-data exclusion; API tests for authentication, workspace isolation and persisted mission retrieval; Windows desktop presentation and local acceptance still required | TESTING |

MORN-001 intentionally reports persisted records only. It does not infer opportunity validity, revenue, or external action completion, and it excludes raw prompts, file contents, tool payloads, credentials and execution outputs. It is not counted toward the 200-capability target until the full acceptance path passes.

## Mission observability

| Stable ID | Capability | User outcome | Permissions | Connectivity | Dependencies | Verification / tests | Status |
|---|---|---|---|---|---|---|---|
| MISSION-018 | Persistent collaboration history and Leader report reopening | Browse completed workspace missions and reopen the saved Sovereign Lead synthesis after navigating away or restarting the client | Authenticated active-workspace access; read-only report retrieval | Offline-capable from persisted SQLite checkpoints | Durable collaboration run and checkpoint stores; workspace history API; Agent Collaboration UI | API tests cover authentication, workspace isolation and exclusion of memory context/request keys; frontend tests cover history loading and safe Leader synthesis rendering; desktop acceptance pending | TESTING |
| MISSION-019 | Strict registered-step execution ordering | Prevent direct API calls and scheduled workers from skipping unfinished or unsupported earlier plan steps | Workspace-scoped execution; registered tools only; existing persisted approval gates remain mandatory | Offline-capable | MISSION-012 through MISSION-014; registered agent execution service | Service regression tests cover direct later-step rejection, no skipping when the first step lacks a registered tool, unchanged step states and no execution receipt for rejected work; full GitHub CI and consolidated Windows acceptance pending | TESTING |
| MISSION-020 | Expired mission lease fencing | Prevent an expired worker from renewing ownership or writing stale completion, failure or retry state while another worker is entitled to recover the mission | Active workspace-scoped lease owner only; expired leases are read-only for the former worker | Offline-capable | MISSION-007 through MISSION-012; SQLite mission queue | Regression tests force lease expiry and verify heartbeat renewal and terminal result writes are rejected without changing job state or result; 252-test GitHub offline suite and API/workspace regression passed; consolidated Windows acceptance pending | TESTING |
| MISSION-021 | Full-candidate fallback for empty collaboration responses | Keep a collaboration stage moving when a model returns empty content by trying every remaining configured candidate before checkpoint failure | Workspace-scoped mission context; configured model candidates only; existing paid-provider opt-in rules remain in force | Online provider inference; no automatic paid fallback | MISSION-015; model router; durable collaboration checkpoints | Orchestration regression tests prove first and second candidates can return empty while a third candidate completes the same stage with unchanged prompt context; all-empty case fails the checkpoint with actionable diagnostics; full CI pending | TESTING |
| MISSION-017 | Authenticated one-time workspace mission scheduling API | Create, list, inspect and cancel a workspace-scoped future mission with explicit IANA timezone validation and idempotency | Authenticated workspace access; schedule creation and cancellation are explicit user actions | Offline-capable local SQLite scheduler | Mission schedule store; timezone database; independent scheduler supervisor | API tests cover authentication, workspace isolation, idempotent replay, invalid timezone timestamps, schedule history and cancellation; command-centre scheduling controls remain in development | IN DEVELOPMENT |
| MISSION-016 | Workspace mission lifecycle timeline inspector | Inspect a saved mission's immutable lifecycle events, timestamps and worker ownership from Morning Intelligence without exposing mission payloads or execution results | Authenticated active-workspace access; read-only | Offline-capable from local SQLite | Durable mission event store; authenticated mission detail API; Morning Intelligence UI | Frontend regression for workspace-scoped route, bounded event rendering and payload/detail exclusion; API endpoint already enforces workspace ownership; Windows desktop acceptance pending | TESTING |

## Model routing and health

| Stable ID | Capability | User outcome | Permissions | Connectivity | Dependencies | Verification / tests | Status |
|---|---|---|---|---|---|---|---|
| MODEL-001 | Context-preserving streamed model failover | Continue a partially streamed answer on the next eligible configured model without discarding the text already shown or repeating it | Configured candidate allowlist; workspace cloud-consent and paid-provider opt-in policies remain authoritative | Requires eligible inference connectivity; no silent paid upgrade | ModelRouter; chat streaming API; provider health/cooldown state | Regression test simulates a rate-limit failure after partial output and verifies the next model receives the exact partial assistant text plus a continuation instruction; 253-test GitHub Python suite and API/workspace regression passed; Windows desktop acceptance pending | TESTING |
| MODEL-002 | Freshness-aware provider health | Distinguish recently proven ready models from merely configured providers and confirmed connection failures | Credential-free health metadata only; no startup probe or unapproved provider request | Local/cloud status derived from recent successful calls and confirmed connection failures | ModelRouter health snapshot; Model health UI | Tests verify unprobed models show CONNECTED, readiness expires after five minutes, a refused connection is reported OFFLINE, and success on one model does not mark sibling models READY; desktop acceptance pending | TESTING |
| MODEL-003 | Open-source local inference runtime adapters | Connect optional llama.cpp, LocalAI and vLLM model servers as offline-capable inference choices without locking SovereignOS to one local runtime | Explicitly configured model and loopback endpoint; non-loopback endpoints are rejected as local and remain subject to cloud consent | Offline-capable on loopback; no automatic model download or server startup | ModelRouter OpenAI-compatible adapter; langchain-openai | Tests verify all three runtime adapters register as local and remote URLs cannot be mislabeled local; default routing prefers configured loopback runtimes before cloud candidates; hardware-fit and desktop acceptance pending | TESTING |

## Conversation environments

| Stable ID | Capability | User outcome | Permissions | Connectivity | Dependencies | Verification / tests | Status |
|---|---|---|---|---|---|---|---|
| CHAT-001 | Workspace-scoped conversation environment isolation | Keep Intelligence, Call Your Agent and Agent Collaboration histories separate so switching surfaces or models cannot cross-wire context | Active-workspace conversation access; each environment uses its own persisted conversation ID | Offline-capable when local API and store are available; model inference follows provider policy | Conversation API; browser client; workspace context store | Frontend regression/build checks for separate IDs, per-workspace persistence and model-switch continuity; browser acceptance across navigation, reload and provider changes pending | TESTING |

## Voice experience

| Stable ID | Capability | User outcome | Permissions | Connectivity | Dependencies | Verification / tests | Status |
|---|---|---|---|---|---|---|---|
| VOICE-001 | Reliable voice turn-taking and replay | Avoid false keyboard/transient interruptions, allow natural speaking pauses, and replay the exact last streamed answer | Explicit microphone/cloud speech consent; user-controlled interruption | Browser microphone and speech services; local speech output where available | Voice capture, VAD, streaming response queue, speech output | Regression/build checks for sustained-signal interruption threshold, longer end-of-turn silence, streamed replay buffer, en-ZA regional English and zh-CN Mandarin recognition with en-US/en-GB fallback; microphone acceptance across noise conditions and representative accents pending | TESTING |

## Local desktop applications

| Stable ID | Capability | User outcome | Permissions | Connectivity | Dependencies | Verification / tests | Status |
|---|---|---|---|---|---|---|---|
| DESKTOP-001 | Workspace-scoped AI Paint illustration canvas | Ask Sovereign to create an original illustration from a bounded set of vector primitives, save a new editable BMP inside the active workspace, and open the latest result in Microsoft Paint | Persisted human approval for agent-generated file creation; workspace agent-folder confinement; new file only; no existing personal files are read or changed | Offline-capable renderer; Windows Paint required for launch | Registered workspace agent tool; dependency-free BMP renderer; authenticated open-latest endpoint; workspace_root confinement; Microsoft Paint | Tests validate shape/input bounds, BMP structure and dimensions, workspace isolation, symlink escape rejection, no-overwrite behavior and latest-image selection; Windows acceptance must confirm Paint opens the generated image and user can edit/save it | TESTING |

## File intelligence

| Stable ID | Capability | User outcome | Permissions | Connectivity | Dependencies | Verification / tests | Status |
|---|---|---|---|---|---|---|---|
| FILE-001 | Workspace-scoped filename search | Find supported documents by filename within the active workspace without exposing file contents or other workspaces | Authenticated workspace task execution; read-only tool permission | Offline-capable | Workspace root isolation; registered agent tools | Tests for case-insensitive matching, nested paths, filename-only behavior, workspace isolation, symlink escape rejection, bounds and validation; desktop planner/UX acceptance pending | TESTING |
| FILE-002 | Approval-gated workspace note updates and recoverable deletion | Create, read, revise and remove Markdown notes in the active workspace's agent folder while preserving prior versions and recoverability | Read/list/search are read-only; create/update/delete require persisted human approval; update/delete use a server-captured SHA-256 version to reject stale writes | Offline-capable | FILE-001; MISSION-012; registered workspace agent tools | Unit tests cover update backups, stale-version rejection, trash recovery, symlink rejection and hidden recovery folders; API test covers plan → approval → execution for a version-checked update; consolidated desktop acceptance pending | TESTING |

FILE-001 searches filenames only; it does not index or inspect document contents. Results are limited to 50, filesystem traversal is bounded, and resolved paths outside the workspace are excluded. It is not counted toward the verified capability total until end-to-end acceptance passes.

## Local tools and security

| Stable ID | Capability | User outcome | Permissions | Connectivity | Dependencies | Verification / tests | Status |
|---|---|---|---|---|---|---|---|
| TOOL-001 | Safe local application discovery | Inventory known and unknown local applications at startup and on demand, with candidate capabilities and explicit unverified trust state | Authenticated local API; read-only discovery; no auto-launch, package installation, code loading or permission grants | Offline-capable | Platform-specific bounded discovery; trusted plugin runtime | Unit tests cover classification and inventory-only guarantees; API tests cover authentication and safe rescanning; Windows acceptance pending | TESTING |
| SEC-001 | Sovereign Security Centre inventory | Inspect detected local tools, trust state and capability candidates from a dedicated security destination | Authenticated local API; read-only UI | Offline-capable | TOOL-001; plugin lifecycle and audit | Frontend tests cover inventory and unknown-disabled display; consolidated security acceptance pending | TESTING |

TOOL-001 is a discovery inventory, not proof of application identity or safety. Unknown tools receive no capabilities. Detection alone never installs, launches, imports, configures or authorizes an application. Provider-specific account integrations and interactive desktop automation remain separate capabilities requiring their own trusted adapters and approval policies.

| TOOL-002 | Approval-gated local browser URL opening | Open one selected HTTP/HTTPS URL in the system default browser from a workspace plugin mission | Workspace-local install, capability grant, and durable human approval for every launch; credentials, file URLs, and non-web schemes rejected | Local/offline launch; destination website may require internet | First-party browser adapter using Python standard library | Adapter tests cover URL allowlist, credentials, malformed URLs, runtime grant gate; frontend exposes explicit approval request; end-to-end desktop acceptance pending | TESTING |

## Backlog policy

- Add a stable ID before implementation; never recycle IDs.
- Record new capabilities as `PLANNED`, move them through the lifecycle, and preserve the test evidence for every transition.
- Update the count only when a capability is verified or released.
- Keep capability definitions outcome-based and distinct. A UI surface does not count separately from the underlying working capability unless it independently delivers a meaningful user outcome.
- Expand the portfolio across all 12 capability families in `SOVEREIGNOS_NORTH_STAR.md`; do not inflate the count by splitting one operation into cosmetic subfeatures.
