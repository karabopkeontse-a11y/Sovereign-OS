# SovereignOS Image Studio

SovereignOS uses a provider-independent image workflow with a strict cost order:

1. **Free hosted open-model generation:** public Qwen-Image-2512 is the default hosted provider. It requires no user API key, token, account setup, or per-image payment.
2. **Local/offline generation fallback:** if Qwen is unavailable and the approved request includes a validated local drawing specification, SovereignOS renders a deterministic Paint-compatible BMP on the device.
3. **Integrated desktop editing:** verified workspace images can be opened in Microsoft Paint, GIMP or Krita using a separate editable copy. These are editing tools, not falsely advertised as prompt-to-image AI models.
4. **Paid generation:** never invoked automatically. It remains a separate, explicitly configured and explicitly selected option.

## Hosted Qwen behaviour

- The default provider is Qwen-Image-2512 at a fixed public Gradio Space endpoint in application code.
- Prompt enhancement is disabled. The demo's optional enhancement path calls DashScope and requires a separate API key; SovereignOS sends the user's prompt directly to image inference.
- The public Space is a shared demo service, not a production SLA. It can queue, sleep, rate-limit, change its API, or become unavailable.
- If Qwen fails and a local drawing specification was included in the exact approval-bound request, SovereignOS uses the local renderer. If no local fallback was supplied, it returns a clear free-provider error.
- Neither Qwen failure nor local-renderer failure can trigger a paid provider. The OpenAI adapter remains separate and is not registered as an automatic fallback.

## Local fallback payload

The optional `local_fallback` object is a bounded vector drawing plan with a simple BMP filename, canvas dimensions, background colour and a limited set of shapes (line, rectangle, circle and polygon). The plan is validated before any provider request. The renderer is deterministic, uses no model/API token, writes only inside the active workspace's `paint/` folder, refuses overwrites, and verifies the resulting file by reading it back and checking its SHA-256 digest.

This local route is suitable for logos, diagrams, simple illustrations, icons and geometric artwork. It is not represented as a substitute for photorealistic diffusion-model generation.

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

The confirmation means the prompt may be sent to a remote hosted service; it does not mean the user will be charged. The approval binds to the exact submitted payload. The prompt is not retained in SovereignOS receipts.

## Output and safety

Hosted Qwen output is written under `agent_workspace/<workspace-id>/paint/ai-generated/`. Local vector fallback output is written under `agent_workspace/<workspace-id>/paint/`. Existing files are never overwritten. PNG chunks, image dimensions, and local drawing specifications are validated. Files are workspace-confined, read back and SHA-256 verified. Receipts contain provider/model and file metadata, not prompts or credentials.

The provider endpoint is fixed in code; callers cannot select arbitrary URLs. No Hugging Face token, DashScope key, or OpenAI key is required for the default hosted provider or the local renderer.
