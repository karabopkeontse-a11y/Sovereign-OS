# Persistent Agent Responsibilities

SovereignOS uses workspace-scoped responsibility records to describe ongoing
agent work using the ROCKETS framework:

- **Responsibility** — the outcome the agent owns.
- **Operations and scope** — allowed sources, tools, workflows and boundaries.
- **Cadence and triggers** — when work should be considered due.
- **Key results** — measurable outcomes and evidence expectations.
- **Engagement** — update style, escalation conditions and human hand-offs.
- **Term** — explicit start and end dates for review and expiry.
- **Status** — active, paused, completed or archived.

## API

All routes require the existing bearer-token authentication.

- `GET /api/v1/workspaces/{workspace_id}/responsibilities`
- `POST /api/v1/workspaces/{workspace_id}/responsibilities`
- `PATCH /api/v1/workspaces/{workspace_id}/responsibilities/{responsibility_id}` (status only)
- `POST /api/v1/workspaces/{workspace_id}/responsibilities/{responsibility_id}/review`

Records are isolated by workspace. A responsibility cannot be read or changed
through another workspace's route.

## Safety and execution boundary

A responsibility is a durable statement of intent, not an execution grant.
The current implementation does not schedule agent runs, call a model, invoke
tools, send messages, publish content, spend money or control physical devices.
Declared sources and tools are descriptive scope only. Any future execution
must use the existing mission queue, workspace capability grants, approval
centre and audit trail.

External communication, publishing, purchases or paid compute, and physical
actuation always remain human-approval actions. Caller-supplied policy cannot
weaken those defaults.

## Independent review

The first review engine is deterministic and offline. It checks for a complete
responsibility, bounded operations, cadence/trigger, measurable key results,
escalation, finite term, approval boundaries and source-backed evidence
metadata. A clean result means **ready for human review**, not verified truth,
permission to execute, or autonomous approval. Evidence claims are not
independently authenticated in this first slice.

A later independent-model reviewer may add a second opinion, but must remain
separate from the executing agent, use a bounded rubric/iteration budget, cite
evidence, and escalate unresolved disagreement. It must not bypass the
deterministic and human approval gates.

## Cadence and event triggers

Responsibilities can now attach to the existing durable daily/weekly mission
scheduler. A schedule is bounded by the responsibility's start/end term and
uses an explicit IANA timezone and local wall-clock time. Weekly schedules
require explicit weekdays. Changing cadence creates a new idempotent schedule
before older schedules for that responsibility are disabled.

The API also accepts explicit trigger events. The event's trigger label must
exactly match one declared on the responsibility, and the caller must provide
a stable event ID. The mission queue's workspace-scoped idempotency key
suppresses duplicate delivery of the same event.

Routes:

- `GET /api/v1/workspaces/{workspace_id}/responsibilities/{responsibility_id}/schedules`
- `POST /api/v1/workspaces/{workspace_id}/responsibilities/{responsibility_id}/schedules`
- `POST /api/v1/workspaces/{workspace_id}/responsibilities/{responsibility_id}/triggers`

The API starts a lightweight responsibility-only promoter and review worker by
default, independently of the general agent and plugin execution workers. The
promoter advances only responsibility-owned recurring schedules, and the
worker performs deterministic responsibility review. It does not invoke the
named agent or execute the responsibility's declared tools. The review result
is stored in the mission queue as a completed review job. Other recurring
schedules are not promoted by this responsibility-specific promoter. The
review-only worker can be disabled explicitly for tests or controlled
deployments; enabling the general mission worker remains a separate setting.

Pausing a responsibility disables its cadence; resuming re-enables it.
Completing or archiving a responsibility cancels its cadence. Expired or
inactive responsibilities are skipped by the review worker.

The cadence worker is a review/check-in mechanism, not an autonomous employee
runtime. A future agent-runner must create a normal persisted task plan, pass
workspace capability checks, and use the existing approval and execution
receipt machinery before tools or external actions can run.


## Mission Control snapshot

The authenticated workspace endpoint
`GET /api/v1/workspaces/{workspace_id}/mission-control` returns a
privacy-bounded operational snapshot for the selected workspace: ROCKETS
lifecycle counts, enabled review schedules, pending review missions, the next
scheduled reviews and recent review-job status. It intentionally returns
metadata rather than copying mission payload details or evidence into a
dashboard response. The endpoint is workspace-scoped and always reports
`execution_authorized: false`. It is a read-only control-room data source;
it does not promote schedules or execute work.


## Human review dispositions in the Approval Centre

Completed `responsibility_due_review` missions with a stored deterministic review
result are surfaced in the existing authenticated `GET /api/v1/approvals`
response as `responsibility_review` items. The Approval Centre offers three
separate dispositions: accept the review, request changes, or reject the
review. Acceptance is limited to a review whose status is
`ready_for_human_review`; blocked or evidence-incomplete reviews cannot be
accepted.

Dispositions are append-only records scoped to the workspace and unique per
review mission. Repeated decisions are rejected. A disposition does not
approve a plan step, create a mission, grant a capability, call an agent, or
execute a tool. It records only the human's assessment of the review outcome.
The original plugin and agent-step approval flows retain their existing
semantics and remain separate.

## Human disposition of completed reviews

Completed deterministic review jobs can appear in Approval Centre as a separate
review-only item. The human can accept the review, reject it, or request
changes. These dispositions are recorded once per workspace/review mission in
a separate audit table. They do not create a new mission, approve a task step,
change tool permissions, or authorize execution. A later task plan must still
pass the ordinary workspace planner, approval and execution-receipt controls.

Workspace-file evidence is resolved only beneath the workspace agent
folder and only when `workspace://` is listed in the responsibility's allowed
sources. Traversal, drive-qualified and symbolic-link paths are rejected;
files must be regular UTF-8 text no larger than 1 MiB, and the observation must
match the file text exactly. External URLs and manual claims are not fetched
and remain unverified. A text match does not authenticate authorship, context
or truth.


## Bounded workspace evidence check

The deterministic reviewer now resolves only evidence explicitly declared as
`workspace://` in the responsibility's allowed sources. It rejects traversal
and symlink paths, accepts only regular UTF-8 files up to 1 MiB, and checks
whether the stated observation appears verbatim. External URLs and manual
claims are never fetched and remain **unverified**. A text match proves only
that the text exists in the scoped file; it does not authenticate authorship,
context or truth. The process allows one initial deterministic review and at most one
human-requested evidence follow-up. It never loops autonomously, invokes a
model, or executes a task. Unresolved evidence remains
a warning and cannot be accepted as a clean review.


## Human-requested re-review

A completed review can be sent back with **Request changes**. Only after that
human disposition is durably recorded can the user request one follow-up review
with revised evidence. The follow-up is a new review-only mission linked to its
parent review, carries an immutable evidence snapshot and uses an idempotency
key derived from the parent and evidence content. A review may receive at most
one follow-up cycle; there is no autonomous retry loop. The same request is
idempotent, a second revision is rejected, and the worker remains limited to
the deterministic workspace evidence checker. No task execution is authorized.


## Durable review history and recovery

Mission Control includes the workspace's recorded human review dispositions, their notes and timestamps, and any linked follow-up review mission. If a reviewer requests changes and leaves Approval Centre before submitting revised evidence, the original decision remains visible in Mission Control and the one permitted follow-up can be resumed there while the responsibility remains active. Once queued, the follow-up mission ID, status and evidence-item count remain visible in the history. The API returns metadata only; it does not expose evidence file contents, authorize execution, or create another follow-up cycle.
