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
