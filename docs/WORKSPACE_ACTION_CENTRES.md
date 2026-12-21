# Workspace action centres and specialist operating profiles

## Product contract

Each workspace is a distinct work environment with its own operating directive, capabilities, relevant tool families, quick actions and mission templates. The shared SovereignOS engine remains common; workspace data, memory, conversations, files, grants and execution records remain scoped to the selected workspace.

The authenticated endpoint `GET /api/v1/workspaces/{workspace_id}/capabilities` returns the selected workspace's profile. Unknown workspace IDs return 404. The web client loads the profile after API authentication and refreshes it when the selected workspace changes.

## Workspace responsibilities

| Workspace | Primary responsibility | Example starting actions |
|---|---|---|
| General | Project-neutral personal work | Plan something, research a question, create a document, review work |
| Nikolai Creative Studio | Creative strategy and production | Creative brief, campaign, brand content, production package |
| Yard Truths | Evidence-aware editorial work | Story pitch, fact-check, editorial draft, topic investigation |
| SmartFlow BW | Thothi customer experience and workflow support | Customer response, workflow design, support triage, service improvement |
| Opportunity Finder | Discover and validate business opportunities | Opportunity discovery, idea validation, comparison, decision brief |
| Social Lead Hunter | Public business prospect research and qualification | Ideal-customer profile, prospect research, lead qualification, outreach draft |
| Hustle Pack BW | Practical business-building and operations | Business plan, offer, launch kit, low-cost validation |
| SovereignOS | Platform engineering and operations | Diagnose issue, plan capability, review integration, release readiness |

Opportunity Finder and Social Lead Hunter are deliberately separate. Opportunity Finder evaluates markets, problems and business opportunities. Social Lead Hunter researches organisations and professional prospects against a defined ideal-customer profile. Neither may invent leads, demand, revenue or contact details. Outreach is drafted for human review and is never sent automatically.

## Workspace creation

The command centre provides an authenticated create-workspace flow. Names are trimmed and matched case-insensitively; duplicate names reuse the existing workspace rather than creating ambiguous duplicates. New workspaces receive active user-owned metadata and begin with the project-neutral General operating profile until a dedicated profile is defined. Their workspace ID remains the isolation boundary for conversations, memory, files, plugins and mission records.

## Workspace deletion and recovery

- The workspace "delete" action is a recoverable archive, not immediate data destruction.
- Archiving removes the workspace from the active selector and blocks normal workspace API access, new tasks and plugin installation.
- Running missions, collaboration runs, agent steps and elevated plugin invocations must finish or stop before archive; the archive operation refuses to race active execution.
- Queued/scheduled missions and collaboration runs remain retained but workers cannot claim them while the workspace is archived. They become eligible again after restore.
- Unclaimed plugin approvals remain retained but cannot be approved or executed while archived. Executing approvals block archive.
- Workspace ID, conversations, files, memory, agent tasks, discussions, plugin grants and audit history remain retained.
- The Recovery Vault lists archived workspaces and restores the original workspace ID and retained state.
- Core workspaces (General and SovereignOS) cannot be archived, and the final active workspace cannot be archived.
- A workspace name remains reserved while archived; restore the existing workspace rather than creating a second workspace with the same name.
- Permanent erasure is intentionally not part of this flow. It requires a separate, explicitly designed retention and confirmation policy.

## How quick actions work

- Chat actions submit a workspace-specific prompt to the authenticated workspace chat.
- Mission actions open Agent Collaboration and submit the action as a mission-planning request. The user sees the plan and its clarifying questions before approving consequential execution.
- Mission prompts request concrete deliverables. When a reusable document or record is the outcome, the planner is instructed to use the existing workspace document/note tools, require the applicable approval and verify the saved artifact.
- If a required tool or permission is unavailable, the mission must remain visibly blocked and may provide a draft; it must not claim the file was saved.
- External publication, sending, financial operations, destructive changes and physical device control remain approval-gated or disabled according to their existing policy.

## Tool availability and trust

The API also returns an `installed_plugins` inventory for the selected workspace, including plugin state, capability IDs, explicit permission state and trusted-adapter registration. The command centre shows whether each capability is actually ready for runtime policy checks, needs a workspace grant, is disabled, or has no adapter. Configuration values and secrets are never returned.

Local application adapters expose a non-invasive executable preflight where supported. Missing Paint, LibreOffice, GIMP, Krita, Inkscape or Photoshop executables are reported as unavailable instead of being labelled ready. Adapters without a preflight are identified as registered and checked at invocation.

The profile's `tool_families` are workspace-relevant capability groups, not proof that every optional integration is connected. The plugin registry, workspace-specific grant and trusted adapter remain authoritative at execution. A profile cannot grant permissions, load arbitrary code or bypass the runtime.

The Agent Council receives the workspace operating directive and tool-family context in specialist prompts. Chat, streaming chat and mission planning also receive the directive. This keeps General project-neutral, Thothi customer-focused, Yard Truths evidence-led, Opportunity Finder validation-led, Social Lead Hunter prospect-focused, and SovereignOS reliability-focused.

## Acceptance checks

1. Each of the eight seeded workspaces returns a distinct profile with at least four actions.
2. Both chat and mission action modes are represented.
3. A profile request for an unknown workspace returns 404.
4. Changing workspace reloads the matching action centre; a late response from a previous workspace is ignored.
5. Chat actions submit through the selected workspace's existing conversation context.
6. Mission actions use the existing plan-first Agent Collaboration flow.
7. Mission outputs are not reported as complete until their tool steps and deliverables are verified.
8. A workspace cannot use another workspace's memory, files, conversations, plugin grants or execution records.
9. Tool-family labels never imply optional external accounts are connected.
10. No action card sends email, publishes content, spends money, deletes data or actuates a device without the established approval policy.
