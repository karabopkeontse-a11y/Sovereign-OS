# Workspace AI image generation

SovereignOS uses the public Qwen-Image-2512 Hugging Face Space as its default hosted image generator. It requires no user API key, token, account setup, or per-image payment. The model is open-weight and the Space runs on shared ZeroGPU infrastructure.

## Provider behaviour

- The default provider is Qwen-Image-2512 at the fixed public Gradio Space endpoint in application code.
- Prompt enhancement is disabled. The demo's optional enhancement path calls DashScope and requires a separate API key; SovereignOS sends the user's prompt directly to image inference.
- The public Space is a shared demo service, not a production SLA. It can queue, sleep, rate-limit, change its API, or become unavailable.
- If Qwen is unavailable, the request fails with a clear free-provider message. SovereignOS does not silently switch to a paid provider.
- The existing OpenAI adapter remains optional provider code but is not registered as the default and is never automatically invoked. Paid generation must be separately configured and explicitly selected in a future provider settings workflow.

## Workspace authorization and privacy

For each workspace that should use the feature:

1. Install Sovereign AI Image Generation from the workspace plugin registry.
2. Grant the high-risk image generation capability and enable the plugin.
3. Submit a filename, prompt, and `confirm_cloud_processing: true`.
4. Review and approve the exact request in the Approval Centre.

The confirmation means the prompt will be sent to a remote hosted service; it does not mean the user will be charged. The approval binds to the exact submitted payload. The prompt is sent to Hugging Face's hosted Qwen Space, not retained in SovereignOS receipts.

## Output and safety

One PNG is written under `agent_workspace/<workspace-id>/paint/ai-generated/`. Existing files are never overwritten. The response is checked for PNG chunk integrity and safe dimensions, saved with restrictive file permissions where supported, then read back and SHA-256 verified. Receipts contain provider/model and file metadata, not the prompt or credentials.

The provider endpoint is fixed in code; callers cannot select arbitrary URLs. Result URLs are restricted to the official Qwen Space host and Gradio file routes. No Hugging Face token, DashScope key, or OpenAI key is required for the default provider.
