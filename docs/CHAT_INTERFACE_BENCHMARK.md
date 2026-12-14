# SovereignOS chat and workbench benchmark

**Date:** 2026-12-14  
**Mission:** Issue #40 — dependable, empowering agentic desktop and intelligence experience.

This is a product-pattern benchmark, not a pixel-copy exercise. The goal is to identify interaction patterns that reduce friction and make useful work editable, reusable and verifiable.

## Reference products and useful patterns

| Product | Observed pattern | What SovereignOS should learn |
|---|---|---|
| ChatGPT Projects | Long-running work is grouped into projects with chats, files and project instructions; users can resume across devices and use tools within the project context. | Workspace context must be the durable unit. Chats, files, instructions, models and artifacts should remain attached to the active workspace, not a provider session. |
| Claude Artifacts / Docs / Slides / Design | A substantial deliverable opens beside the conversation; users can edit the artifact directly, ask the assistant to revise it, return to saved work, share privately or by link, and export to common formats. | Treat important responses as first-class artifacts. Keep the conversation and artifact synchronized, provide direct editing, version history and export/share controls. |
| Gemini Canvas | A work surface sits alongside chat for creating and editing documents, apps, slides and code; users can select parts of a draft and request targeted edits. | Provide selection-aware refinement and a persistent workbench for structured outputs instead of forcing users to regenerate whole answers. |

Official references:
- ChatGPT Projects: https://help.openai.com/en/articles/10169521-projects-in-chatgpt
- Claude Artifacts: https://support.claude.com/en/articles/17153992-what-are-artifacts-and-how-do-i-use-them
- Claude product overview: https://claude.com/features/artifacts
- Gemini Canvas: https://support.google.com/gemini/answer/16047321

## SovereignOS design decisions

### 1. Conversation plus artifact workbench

- Keep the conversation as the reasoning and instruction history.
- Open substantial outputs in a neighboring workbench: document, code, spreadsheet, slide deck, image/illustration or interactive app.
- Make the workbench optional/collapsible so the 4 GB desktop target is not forced to render multiple heavy panels.
- Keep every artifact workspace-scoped and provider-neutral. Model switching changes the inference engine, never the artifact owner or conversation identity.
- Store artifact source and versions locally first; sharing/export is an explicit action.

### 2. Message actions

Every user and assistant message should support appropriate actions:
- Copy full message or selected text.
- Edit a user message and resubmit from that point without losing the prior conversation branch.
- Edit an assistant draft in place as a local working copy, then save as a new artifact/version.
- Share/export with a preview of exactly what leaves the device.
- Regenerate, continue, or ask for a targeted rewrite of selected text.
- Save a response to the active workspace as a reusable document or note.

Do not mutate the immutable source message when editing an artifact. Preserve provenance between original answer, edited artifact and later revisions.

### 3. Rich content rendering

- Render headings, paragraphs, lists, blockquotes, code fences, inline code, links and tables as structured elements.
- Provide code-language labels, copy-code and download/save actions.
- Render tables as accessible tables with horizontal overflow on narrow screens.
- Preview images and supported video formats safely; use click-to-load for heavy media.
- Preview web links with title/domain and an explicit open action.
- Render app previews in a sandboxed, permission-limited frame; never execute untrusted scripts in the privileged desktop shell.
- Keep raw Markdown/source available for copying and editing.

### 4. Workspace and conversation isolation

- Intelligence, Call Your Agent and Agent Collaboration are separate environments with distinct histories and interaction state.
- Every environment is scoped to the active workspace.
- Workspace switching restores the correct conversation and artifacts.
- Model/provider changes preserve the canonical conversation, attachments, artifact references and task context.
- The artifact library is browsable by workspace and links back to its originating conversation and mission.

### 5. Agent Collaboration

- Show actual persisted specialist contributions as they arrive, not a synthetic single assistant message.
- Display clear agent name, role, provider/model, stage and status.
- Separate proposals, peer review, direct agent replies and Sovereign Lead synthesis.
- Distinguish stage-level checkpoint progress from token-level streaming or simultaneous group chat; label the interaction honestly.
- Keep the discussion feed separate from Intelligence and Call Your Agent.

### 6. Accessibility, performance and trust

- Keyboard navigation, visible focus, screen-reader labels and responsive layouts.
- Lightweight rendering on low-memory machines; defer image/video/app previews until requested.
- No arbitrary response truncation. Long content should stream, remain navigable and be saved without loss.
- Never silently upload local files or invoke paid providers. Show local/cloud state and obtain consent at the correct boundary.
- Show save status, version, export destination and execution receipt for every consequential operation.

## Implementation order

1. Complete separate conversation identity and context restoration (in progress).
2. Add safe rich-text/Markdown/table/code rendering and message copy/edit actions.
3. Add a workspace-scoped artifact record, versioning and artifact library.
4. Add split-pane workbench with direct edits and targeted selection refinement.
5. Add safe previews for images, video, links and sandboxed apps.
6. Add share/export flows with explicit destination and privacy preview.
7. Add regression tests for persistence, editing, version lineage, workspace isolation and untrusted-content handling.

## Acceptance gates

- A user can switch models and continue without repeating the task or losing history.
- A user can edit a generated document/code artifact, save a new version, close the app and reopen it.
- The original assistant message remains attributable and is not silently overwritten.
- Tables and code render correctly on desktop and narrow screens.
- Images/video/app previews do not block initial chat rendering or execute privileged code.
- Workspace A artifacts and conversations cannot be retrieved from Workspace B.
- Local/cloud and sharing consent are visible and testable.
