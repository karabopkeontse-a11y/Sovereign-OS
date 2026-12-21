# Morning Intelligence and background execution

Morning Intelligence is the briefing and recovery surface. Durable schedules, mission workers and plugin workers perform the actual work.

## Runtime services

When the desktop launcher starts the authenticated API with background execution enabled, the API lifespan starts three supervised services that share a shutdown event:

- Mission scheduler: polls durable workspace schedules and promotes due one-time and recurring schedules into the mission queue.
- Mission worker: claims registered Agent Collaboration steps, renews leases, executes, records outcomes and retries only when safe.
- Plugin worker: claims queued plugin invocations and dispatches them through the same workspace permission and approval checks.

The API exposes /api/v1/runtime/workers for authenticated health inspection. If background execution is disabled or a worker is not running, scheduled work must not be described as executing.

## Morning workflows

Yard Truths and Nikolai Creative Studio can use recurring missions to prepare morning packages:
- Yard Truths: public-interest leads, source updates, corroboration gaps, editorial drafts, right-of-reply reminders and a review queue.
- Nikolai Creative Studio: brand and campaign opportunities, channel-ready copy, creative asset checklists and publishing calendar.
- Both workspaces: website and Facebook Page destination status, pending drafts, approved scheduled posts, publishing receipts and failures requiring attention.

The mission scheduler only promotes work. The workers execute it. Morning Intelligence summarizes persisted mission outcomes and recovery steps; it is not a substitute for worker health or execution evidence.

## Publication rules

- Draft creation may be automated only within the exact workspace grants.
- External publishing and scheduling require a separate persisted approval for the exact destination and content.
- Platform-native scheduled posts must be verified from the provider response.
- If the provider cannot confirm the post ID or scheduled state, the mission remains failed/uncertain and the briefing must show the recovery action.
- A failed job is not silently marked complete. Retry is bounded and must account for uncertain external side effects.

## Opt-in and shutdown

Background services run only when explicitly enabled by the desktop runtime configuration. They stop with the API lifespan on normal shutdown. Durable leases and schedule records permit recovery after restart; a hidden, detached process is not required.
