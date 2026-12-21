# Workspace AI image generation

SovereignOS keeps deterministic Paint rendering separate from provider-backed image generation. The built-in `sovereign.ai-image-generation` plugin is cloud-only and is not installed or granted automatically in any workspace.

## Local provider configuration

Set these values on the machine running the SovereignOS API, or place them in the local, untracked `.env.local` file beside the project entry point:

```dotenv
OPENAI_API_KEY=your-project-api-key
SOVEREIGN_OPENAI_IMAGE_GENERATION_ENABLED=true
SOVEREIGN_OPENAI_IMAGE_MODEL=gpt-image-2.5-flare
```

Never commit `.env.local`, put the key in a workspace plugin configuration, or send it in a capability payload. The API loads `.env.local` at startup; restart SovereignOS after changing provider settings.

Supported model values are `gpt-image-2.5-flare` and `gpt-image-2.5-sunburst`. The default is Flare. The provider endpoint is fixed in application code; callers cannot select a URL, model outside this allowlist, or credential.

## Workspace authorization

For each workspace that should use the feature:

1. Install `Sovereign AI Image Generation` from the workspace plugin registry.
2. Grant the `image.generate_cloud` capability and enable the plugin.
3. Submit a generation request with a filename, prompt, and `confirm_cloud_processing: true`.
4. Review and approve the exact request in the Approval Centre. Approval binds to the submitted payload; edits require a new approval.

The prompt is sent to OpenAI. This is a separately billed API service; ChatGPT plan access does not provide API credits. If provider opt-in or credentials are missing, the operation fails closed. Quota, timeout, and transport failures are not automatically retried.

## Output and safety

One PNG is written under `agent_workspace/<workspace-id>/paint/ai-generated/`. Existing files are never overwritten. The response is checked for PNG chunk integrity and safe dimensions, saved with restrictive file permissions where supported, then read back and SHA-256 verified. Receipts contain provider/model and file metadata, not the prompt or API key.

This capability does not edit existing images. Deterministic Paint and image-editor plugins remain separate capabilities with their existing controls.
