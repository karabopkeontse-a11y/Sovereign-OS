# SovereignOS 2070 — Cumulative Roadmap and Decision Log

**Repository:** `karabopkeontse-a11y/Sovereign-OS`  
**Purpose:** Preserve cumulative architecture decisions, delivery gates, and requested improvements across implementation sessions.

## Product boundary

SovereignOS is the central intelligence, coordination, and execution platform. Desktop, web, PWA, Android, SmartFlow BW/Thothi, Nikolai Creative Studio, and other projects are clients or isolated workspaces using shared platform capabilities through stable interfaces.

Shared intelligence does not mean shared private data. Workspace data remains isolated unless a user explicitly authorizes a narrowly scoped share.

## Non-negotiable architecture decisions

1. Preserve the current working desktop shell, web client, API contracts, workspace service, memory store, model router, voice path, and plugin registry foundation. Extend; do not replace.
2. Conversations, memory, files, agent tasks, identities, discussions, plugin configuration/permissions, and UI state are workspace-scoped.
3. Enforce authorization on the server for every read/write, retrieval, background job, voice session, tool hand-off, cache, and plugin callback.
4. Shared models and orchestration services may be reused, but private workspace context must never leak between workspaces.
5. External messages, publication, financial activity, destructive operations, permission elevation, and physical/IoT actions require policy checks and human approval.
6. Evidence over claims: distinguish simulated, locally tested, CI-tested, and live/device-verified behaviour.
7. Work incrementally on feature branches, add regression tests, retain rollback paths, and merge only after required checks pass.
8. Agents may propose patches; human-controlled review and release govern production changes.

## First-class Agent Collaboration

Promote **Agent Collaboration** to a primary navigation destination. Absorb the existing Group Mission capability into this unified area. Do not create a competing discussion system or delete existing Group Mission functionality.

The unified panel must include:

- **Mission Control:** goals, owners, scope, milestones, blockers, status, and approval gates.
- **Persistent Agent Council:** named roster, roles, capabilities, availability, assignments, and workspace membership.
- **Live agent-to-agent discussion:** distinct identities, threaded/event-backed discussion, timestamps, references, and workspace scoping.
- **Task coordination:** assignment, delegation, dependencies, hand-offs, cancellation, retries, and status transitions.
- **Evidence and verification:** source links, tool outputs, test results, limitations, and reviewer decisions attached to tasks.
- **Private Leader briefings:** confidential reports for the human leader, with approval before consequential actions.
- **Audit trail:** assignments, approvals, tool actions, and outcomes.

Remove Group Mission from its hidden bottom position only after migration and regression tests prove that its capabilities and data are preserved.

## Workspace isolation acceptance

- Every persistent record has explicit workspace scope and owner scope where applicable.
- Server authorization rejects missing, mismatched, or unauthorized workspace context.
- Negative tests prove workspace A cannot read, search, mutate, export, or infer workspace B records.
- Background jobs, voice, agent hand-offs, caches, vector retrieval, and plugin callbacks preserve originating scope.
- Cross-workspace sharing is explicit, scoped, revocable, and auditable.
- Migrations preserve existing records; never silently move private records into global scope.

## Plugin lifecycle and permissions

Preserve the existing `plugins`, `plugin_capabilities`, `workspace_metadata`, and `workspace_plugins` foundation. Continue extending it rather than introducing a parallel registry.

Required lifecycle: discover/register metadata → install disabled per workspace → configure → grant/revoke individual capabilities → enable/disable → invoke through a policy-enforced adapter → audit → upgrade/rollback/uninstall.

- Installation and connection do not grant permissions.
- Grants are least-privilege and workspace-local.
- Missing, revoked, or insufficient permission fails closed.
- Revocation blocks future calls and queued retries.
- Secrets remain in an approved secret store, never plugin metadata, browser state, source, or logs.
- Consequential actions require explicit human approval.
- Plugin output is untrusted and cannot alter actor/workspace scope or expand its own permissions.
- Runtime execution is not complete until every invocation path enforces the same policy and has isolation/revocation tests.

## Voice and multi-agent participation

Preserve the current working voice path and latency improvements. Add agents as distinct named call participants. A leader coordinates turns, prevents overlapping speech, supports interruption/cancellation/recovery, and produces a consolidated response. Keep transcript, participant identity, tool activity, and workspace scope distinct. Test queue ordering, duplicate turns, cancellation, reconnect, leader failure, and no-overlap scheduling, then run a real-device smoke test.

## Durable online brain and device continuity

Do not call memory cross-device persistent until authenticated durable storage and restart behaviour are implemented and tested. Define versioned memory with owner/workspace scope, provenance, timestamp, confidence, verification state, and revision. Implement approved create/retrieve/correct/export/delete, deterministic retrieval filters, encrypted sync, conflict handling, and restart tests. No unauthenticated shared memory writes; model output is not verified memory.

## Provider and tool governance

- Provider-neutral interfaces for local/cloud models.
- Explicit provider choice, limits, and cost visibility; no hidden paid calls.
- Local deterministic capabilities remain usable offline.
- Credentials stay in OS secure storage or approved server-side secret management.
- Tool discovery, install, configuration, permissions, invocation, cancellation, health, audit, and rollback share one lifecycle.
- Validate schemas, apply policy, timeouts, size limits, and provenance. Tool results are untrusted data, not instructions.

## Delivery gates

| Priority | Workstream | Exit criteria |
|---|---|---|
| P0 | Baseline and regression protection | Current tests pass; branch and rollback plan |
| P1 | Workspace authorization | Cross-workspace negative tests across all persistence/retrieval paths |
| P2 | Plugin lifecycle | Lifecycle, permission, revocation, audit, and isolation tests |
| P3 | Agent Collaboration | Mission, roster, discussion, tasks, evidence, Leader briefings; Group Mission data preserved |
| P4 | Durable memory and identity | Restart persistence, owner/workspace isolation, export/delete verified |
| P5 | Multi-agent voice | Coordinated turns and real-device smoke test |
| P6 | Cross-device and IoT clients | Versioned contract, security review, offline/online and device tests |

## Cumulative backlog

- [ ] Preserve workspace isolation across conversations, memory, files, tasks, identities, discussions, plugins, and UI state.
- [ ] Complete plugin lifecycle and permission enforcement using the existing registry foundation, including queued-retry revocation, upgrade/rollback, and approved secret-store integration.
- [x] Connect elevated-risk plugin calls to the existing persistent Approval Centre; bind approval to the exact request and consume it once at dispatch.
- [x] Add workspace-scoped plugin catalogue and lifecycle controls to the command centre; expose install, least-privilege grants/revocation, enable/disable, uninstall, audit and trusted-adapter readiness without executing registry metadata.
- [x] Fail closed on plugin activation when no trusted adapter is registered for a granted capability; surface readiness per capability in the UI.
- [x] Route approved plugin actions into the workspace-scoped durable mission queue; dispatch only through the trusted runtime adapter allowlist, recheck permissions at execution, and disable blind retries for one-time approvals.
- [x] Pass durable-worker cancellation into trusted adapters and enforce bounded cooperative execution budgets; adapters must call `context.check_cancelled()` during long-running work. One-time approved actions remain terminal on cancellation/failure and are never blindly retried.
- [ ] Promote Agent Collaboration and absorb Group Mission without losing data or capabilities.
- [ ] Implement persistent Agent Council and live agent-to-agent discussion.
- [ ] Implement Mission Control, task coordination, evidence/verification, and private Leader briefings.
- [ ] Add multi-agent voice participation with coordinated turns and no overlapping speech.
- [ ] Complete authenticated durable memory and cross-device synchronization.
- [ ] Keep SmartFlow BW/Thothi and NCS as separate workspaces on shared Sovereign capabilities.
- [ ] Maintain a cumulative decision log and regression suite.

## Current milestone notes

- The current integration branch contains a permissioned agent planner, workspace-confined file tools, persistent approval events, Specialist collective, and voice reliability work. These features still require target-machine smoke testing.
- Plugin lifecycle integration adds metadata registration, workspace installation, configuration, explicit capability grants/revocation, enable/disable/uninstall, audit events, and a fail-closed capability authorization gate. Secret-like fields are rejected in plugin configuration, manifests, and capability contracts.
- A first trusted runtime adapter boundary is implemented: in-process allowlisted adapters only, workspace/capability reauthorization before dispatch, fail-closed target matching, bounded JSON payloads/results, secret-field rejection, and redacted execution audit events. No manifest-driven imports, arbitrary plugin package execution, external runtime, queue/retry worker, or public invocation API is enabled.
- Plugin elevated-risk approvals now use the existing Approval Centre and `/api/v1/approvals` workflow. Schema v9 adds durable, workspace-scoped plugin approval requests; the queue displays the exact payload, plugin, capability, risk and expiry. Approval/rejection is persisted and does not itself execute an action.
- Approved plugin actions are now materialized as idempotent `plugin_runtime_invocation` missions. A dedicated worker claims only that payload kind, invokes the trusted runtime with the one-time approval ID, and rechecks workspace grants immediately before adapter dispatch. Plugin mission failures are terminal (`max_attempts=1`) to avoid replaying side effects after an uncertain worker/lease outcome. This is a worker boundary, not a general-purpose external plugin host; trusted built-in adapters still must be registered by application code.
- Runtime dispatch can consume an approved request once, bound to the original workspace, plugin, capability, plugin version, execution target, risk, payload hash and contract hash. Expired, rejected, replayed, modified, cross-workspace, or permission-revoked requests fail closed. Successful dispatch marks the request consumed; adapter errors mark it failed.
- The API initializes the trusted runtime with the persistent approval store, but no public plugin invocation endpoint or automatic adapter activation is enabled. The UI only reviews and decides; execution remains a separate trusted runtime call.
- Plugin worker reliability now passes the worker cancellation check into trusted adapters and gives each invocation a bounded execution deadline. `PluginExecutionContext.check_cancelled()` lets adapters cooperatively observe shutdown, lease loss, and deadline expiry; runtime checks before and after adapter dispatch as well. This is deliberately cooperative: Python cannot safely kill an arbitrary in-process adapter thread, so adapters that block without polling cannot be forcibly stopped. A timeout detected after a side effect is still treated as an uncertain terminal failure, not a retry signal.
- Remaining plugin work: adapter readiness/health reporting, enforceable isolation for untrusted or blocking code (separate process/service), approved secret-store integration, upgrade/rollback, and broader failure/recovery tests. Do not claim hard execution termination or automatic recovery of side-effecting jobs.
- A passing GitHub Actions run is CI evidence, not proof of a live desktop, Android, voice-device, or external connector workflow.
