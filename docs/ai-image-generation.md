# SovereignOS Image Studio

SovereignOS uses a provider-independent image workflow with a strict cost order:

1. **Free hosted Qwen:** Qwen-Image-2512 is attempted first, without a user key or per-image payment.
2. **Free hosted Pollinations:** if Qwen is unavailable, the no-key Pollinations Free API Classic Sana route is attempted. It is a shared, legacy/best-effort route with a published one-image-per-45-seconds-per-IP limit and a baked-in wordmark; it may be unavailable or change.
3. **Local/offline generation fallback:** if both hosted services fail and the approved request includes a validated local drawing specification, SovereignOS renders a deterministic Paint-compatible BMP on the device.
4. **Integrated desktop editing:** verified workspace images can be opened in Microsoft Paint, GIMP or Krita using a separate editable copy. These are editing tools, not falsely advertised as prompt-to-image AI models.
5. **Paid generation:** never invoked automatically. It remains a separate, explicitly configured and explicitly selected option.

## Hosted Qwen behaviour

- The default provider is Qwen-Image-2512 at a fixed public Gradio Space endpoint in application code.
- Prompt enhancement is disabled. The demo's optional enhancement path calls DashScope and requires a separate API key; SovereignOS sends the user's prompt directly to image inference.
- The public Space is a shared demo service, not a production SLA. It can queue, sleep, rate-limit, change its API, or become unavailable.
- If Qwen fails, SovereignOS tries Pollinations' no-key Free API Classic image route (Sana model). Official documentation describes a 768×768 maximum output area, no key/account/payment, and one image every 45 seconds per IP; the endpoint can be rate-limited and is not a production SLA.
- If both hosted providers fail and a local drawing specification was included in the exact approval-bound request, SovereignOS uses the local renderer. If no local fallback was supplied, it returns a clear free-provider error.
- Neither hosted-provider failure nor local-renderer failure can trigger a paid provider. The OpenAI adapter remains separate and is not registered as an automatic fallback.

## Local fallback payload

The optional `local_fallback` object is a bounded vector drawing plan with a simple BMP filename, canvas dimensions, background colour and a limited set of shapes (line, rectangle, circle and polygon). The plan is validated before any provider request. The renderer is deterministic, uses no model/API token, writes only inside the active workspace's `paint/` folder, refuses overwrites, and verifies the resulting file by reading it back and checking its SHA-256 digest.

The web capability also offers a guided local Paint Studio: choose an artwork title, one of three palettes (Midnight, Warm Sunrise or Forest), a layout (Layered Landscape or Orbital Emblem), and a BMP filename. SovereignOS constructs a bounded landscape plan locally; users do not need to write drawing JSON. This local route is suitable for logos, diagrams, simple illustrations, icons, geometric artwork and labelled layouts. It supports lines, rectangles, circles, polygons and short offline bitmap-font labels (letters, digits and basic punctuation), with strict canvas-bound checks. No font downloads or image libraries are needed. It is not represented as a substitute for photorealistic diffusion-model generation.

For offline-only work, install and enable the workspace's **Sovereign Workspace Operations** plugin and use its `workspace.draw_illustration` capability. That path does not contact Qwen, Pollinations or any other hosted service; it creates the validated BMP locally and still requires the workspace's normal approval.

## Controlled office-document lifecycle

Agent Collaboration supports version-checked document maintenance in the active workspace:

- `workspace.create_document` creates a new ODT or DOCX without overwriting an existing file.
- `workspace.update_document` updates one existing ODT or DOCX only when its server-captured version still matches. The previous bytes are archived in workspace history before atomic replacement.
- `workspace.archive_document` moves one selected office document into recoverable workspace trash. It is not a permanent erase.
- `workspace.restore_document` restores one selected recovery item only when its captured document and metadata version still match, and only when the original path is free.

The owner approves the exact filename/path and content or recovery action in the Approval Centre. The server captures the version hash before approval; if the file changes before execution, the operation is rejected and must be reviewed again. Recovery inventory lists notes and office documents without exposing their contents. Restores never overwrite an existing file.

## Approved desktop editor handoffs

Agent Collaboration can also open an existing workspace document or image in a fixed, installed desktop editor when the active workspace has the corresponding plugin installed, enabled and granted:

- `documents.open_workspace_odt` opens one existing workspace ODT, DOCX, XLSX or PPTX in LibreOffice.
- `paint.open_workspace_image` opens a separate editable copy in Microsoft Paint.
- `gimp.open_workspace_image` and `krita.open_workspace_image` open a separate editable copy in GIMP or Krita.

These are local, file-scoped handoffs, not general computer control. The plan must identify an exact workspace-relative path, and the owner must approve that exact step. The Approval Centre shows the path and fixed application. Image-editor adapters preserve the source image, create a separate copy, and return source/copy hashes; the verifier checks both files before the step can pass. Office-document handoffs verify the source document hash and the approved application launch result.

The tools do not grant arbitrary shell access, broad filesystem access, screen capture, keyboard/mouse control, or permission to launch an arbitrary application. If the chosen editor is not installed or the launch is not accepted, the step fails visibly rather than claiming that the file was opened. The application process ID confirms launch acceptance; it is not a guarantee that a human has finished editing the file.

## Agent Collaboration and Command Centre

The free Image Studio capability is also available to Agent Collaboration plans as `image.generate_cloud`, but only when the active workspace has the **Sovereign AI Image Generation (Free)** plugin installed, enabled and granted. The planner's authoritative tool list includes this capability only after that workspace grant is present.

This is a high-risk cloud capability. A general request to create an image does not authorize sending its prompt to hosted providers. The planner must ask for explicit cloud-processing consent when it is unclear. The resulting step carries `confirm_cloud_processing: true`, the exact prompt and a new filename. The Approval Centre displays the exact prompt and output path; the owner's approval of that step is the actual confirmation to transmit the prompt. Execution cannot begin before that persisted approval. The trusted plugin runtime then rechecks the workspace grant and consumes the persisted approval.

The server verifies the saved image and provenance sidecar before marking the step successful. The task receipt stores a bounded summary and evidence path; the raw prompt is not copied into the task activity summary. A failed generation or verification remains a failed/unknown execution and is handled by the normal recovery controls. No paid provider is introduced as an automatic fallback.

## Image provenance and version history

Every successfully generated image is accompanied by a private `.provenance.json` sidecar beside the image. SovereignOS treats these records as append-only in its application workflows and never overwrites an existing image or sidecar. The manifest records the workspace-relative asset path, provider, model, local/cloud runtime, prompt and prompt hash, format, dimensions, byte count, SHA-256 digest, timestamp, fallback reason, and cloud-processing/paid-provider flags. The sidecar is written exclusively, flushed, and read back; if provenance cannot be verified, the newly written image is removed rather than reported as a completed asset. SHA-256 checks detect asset changes against the recorded manifest, but this is not a cryptographic signature: a person with direct write access to workspace files can alter both files.

Image Studio exposes an authenticated workspace-scoped history endpoint:

`GET /api/v1/workspaces/{workspace_id}/images/provenance`

The endpoint lists only images whose sidecar path and SHA-256 digest still match the saved bytes. Tampered, missing, malformed, symlinked, or cross-workspace files are not presented as verified history.

To create a new version, provide `version_of` with the workspace-relative path of a previously generated image that has a valid provenance sidecar. Choose a new output filename. SovereignOS verifies the parent image and its manifest before contacting any provider, reuses the parent's asset ID, increments the version number, and records the parent path and digest. Existing image files and sidecars are never overwritten. Uploaded images without SovereignOS provenance can still be edited, but they cannot be used as a version parent until an explicit provenance workflow is established.

The Image Studio history panel lets the operator select a verified prior asset as the next version's parent. This history is workspace-local; the prompt and generation details are not exposed to other workspaces.

## Verified task completion and recovery

A task can enter **completed** only through a single transactional status change that checks every plan step has a passing verification record. If a step has an execution receipt, that receipt must also be in the **verified** state. The checks and status update share the same SQLite write transaction, preventing a stale step state or a concurrent update from bypassing verification. Failed or incomplete work remains recoverable through the existing blocked/failed task lifecycle; it is never relabelled as a verified outcome.

## Interrupted execution recovery

The workspace Agent API exposes a read-only execution recovery queue for receipts left in **prepared**, **executing**, **effect_applied**, or **unknown** states. Each entry identifies its task, step, tool, receipt fingerprint and current state, while excluding raw arguments and result payloads. The queue is workspace-scoped. It does not retry actions or assume that an external effect did or did not happen. An operator must inspect the external system and reconcile the outcome before any retry is considered.

## Council source provenance in Mission Control

When a completed Agent Council mission is handed to the workspace planner, the saved task records the original collaboration run ID as a durable workspace-scoped activity event. Mission Control exposes an **Open source Council mission** action that reopens the saved Leader report. The saved report also lists the workspace plans created from that mission, making provenance navigable in both directions. The API rejects missing or cross-workspace source runs and refuses to create a linked plan from a mission that has not completed. This provenance link is retained independently of the copied synthesis text.

## Agent execution evidence in Mission Control

Workspace task APIs expose a per-step execution history for the owning workspace: receipt state, the SHA-256 fingerprint of the exact tool input used for execution, bounded tool-run summaries, and every recorded verification criterion, method, result and evidence reference. The history deliberately excludes raw tool arguments and result payloads. Mission Control renders this audit trail beside task progress and verified file outputs. Cross-workspace task lookups remain not-found.

## Agent Council to approved creative plans

After a multi-agent mission completes, Agent Collaboration can pass the persisted Sovereign Lead synthesis to the workspace agent planner. The synthesis is treated as untrusted reference data; it cannot override the user's original mission or the planner's safety rules.

The handoff creates a saved, ordered workspace plan only. It does not execute drawing, document creation or other tools. Registered workspace capabilities are checked again by the server, consequential steps remain pending until explicit approval, and each executed step must pass server-side verification before it is marked complete. The user can review the resulting steps and approval requests in Mission Control and the Approval Centre.

## Hardware-aware local model readiness

The authenticated `GET /api/v1/system/hardware-profile` endpoint performs a read-only scan of platform, CPU, physical RAM and free disk space. Image Studio displays the measured RAM/disk values and a conservative local-model recommendation.

- Below 12 GiB RAM: local image models are marked **not recommended**.
- Below 20 GiB free disk: local image models are marked **not recommended**.
- With sufficient RAM and disk but no verified accelerator: a CPU-only experiment may be offered, not installed or started automatically.
- A verified accelerator is only a candidate; a compatible backend and smoke benchmark are still required.

Unknown measurements remain unknown; shared graphics memory is not treated as dedicated VRAM. The scan does not download model weights, install runtimes, access the network or start a background service. The current low-memory Celeron/4 GiB class of device should remain on the free hosted providers and deterministic local Paint renderer rather than attempting a heavy diffusion model.

## Integrated desktop tools

SovereignOS already registers workspace-scoped, approval-gated integrations for:

- **Microsoft Paint** — open one verified workspace BMP, PNG or JPEG for manual editing.
- **GIMP** — open a verified workspace image in a separate editable copy.
- **Krita** — open a verified workspace image in a separate editable copy.

The source image is preserved. The editor receives a separate copy; the integrations do not grant the application arbitrary workspace or host-filesystem access. These tools are post-generation editing routes, not hidden image-generation services.

## Workspace authorization and privacy

For each workspace that should use hosted generation:

1. Install Sovereign AI Image Generation from the workspace plugin registry.
2. Grant the high-risk image-generation capability and enable the plugin.
3. Submit a filename, prompt, and `confirm_cloud_processing: true`; include `local_fallback` when an offline fallback is desired.
4. Review and approve the exact request in the Approval Centre.

The confirmation means the prompt may be sent to the hosted Qwen service and, if Qwen is unavailable, to Pollinations. It does not mean the user will be charged. The approval binds to the exact submitted payload. The prompt is not retained in SovereignOS receipts.

## Output and safety

Qwen PNG and Pollinations JPEG output are written under `agent_workspace/<workspace-id>/paint/ai-generated/`. Local vector fallback output is written under `agent_workspace/<workspace-id>/paint/`. Existing files are never overwritten. PNG chunks, JPEG structure/dimensions, and local drawing specifications are validated. Files are workspace-confined, read back and SHA-256 verified. The Paint, GIMP and Krita integrations can open files from both Paint folders. Receipts contain provider/model and file metadata, not prompts or credentials.

The provider endpoint is fixed in code; callers cannot select arbitrary URLs. No Hugging Face token, Pollinations key, DashScope key, or OpenAI key is required for the Qwen default, Pollinations Free API Classic fallback, or local renderer.
