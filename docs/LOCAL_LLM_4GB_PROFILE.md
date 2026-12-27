# SovereignOS lightweight local LLM

## Default model

SovereignOS 4 GB profile uses Qwen3.5-0.8B Q4_0 GGUF from the official ggml-org/Qwen3.5-0.8B-GGUF repository.

- 0.8 billion parameters; approximately 563 MB on disk.
- Apache-2.0 model license (see upstream model card).
- Pinned revision: 9447f74101aeb4e93621884dfa36ee8effb8831b.
- SHA-256: 57d1997790d1744fba5b40a7317df71ea5e2acee28c47e78f0cce39c0703f8cf.
- CPU inference through the pinned llama.cpp Windows x64 CPU build (b13638); the package contains runtime-selected CPU variants and does not require Vulkan or CUDA. GPU offload is explicitly disabled.

This is a compact offline assistant, not a replacement for larger reasoning models. It is intended for short conversation, simple drafting, basic classification and offline continuity. Complex coding, deep research and high-stakes decisions need a stronger model when available and explicitly permitted.

## Install

Run from the SovereignOS project directory:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Install-SovereignOS-LocalModel.ps1
```

The installer stores the model under sovereign_workspace\models (or SOVEREIGN_WORKSPACE_ROOT\models), downloads from a pinned upstream revision, verifies SHA-256 before promotion, downloads the pinned llama.cpp Windows CPU archive, verifies its GitHub-published SHA-256, extracts it into the workspace runtime directory, checks `llama-server.exe --version`, and configures the loopback endpoint. No Vulkan/GPU runtime or machine-wide PATH change is required. The model is not stored in Git and is preserved with workspace data. A failed download is removed; an existing invalid file is left untouched.

## Run

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Start-SovereignOS-LocalModel.ps1
```

Start the local server first and leave its terminal open, then launch (or restart) SovereignOS so the API process reads the user environment variables. The desktop launcher checks `http://127.0.0.1:8080/health` and only registers the local model when the server is healthy; if it is not running, the local candidate is omitted and routing fails closed rather than silently sending prompts to a cloud provider. The installer sets `SOVEREIGN_MODEL_ORDER=llamacpp`, so an unavailable local server fails closed instead of silently sending prompts to a cloud provider. Cloud fallback is not enabled by local-model setup. Only if you explicitly want remote fallback, run `[Environment]::SetEnvironmentVariable("SOVEREIGN_MODEL_ORDER", "llamacpp,groq,openrouter", "User")` yourself; each provider still requires its own credentials and may have separate usage terms or charges. The server listens only on 127.0.0.1:8080, not the LAN or internet. Setup generates a per-install random API key in the current user's environment; the launcher passes it to llama.cpp without placing it on the command line, and the model router uses the same key. The public health endpoint is used only to determine readiness. Setup checks free disk space before starting downloads or extraction and refuses to proceed if the workspace volume is too full. The runtime is kept at `sovereign_workspace\\runtime\\llama.cpp\\b13638` and is preserved with workspace data.

## Resource safeguards

- CPU-only execution; no GPU changes or driver installation.
- One inference slot, two CPU threads, a 2,048-token context and a 512-token default output cap (the router clamps local output to at most 2,048 tokens).
- Server starts on demand in a visible terminal, not as a hidden background service. The Windows CPU build selects a compatible CPU backend at runtime; this is important for older processors without AVX2.
- Model weights use roughly 563 MB of disk; runtime RAM is higher and depends on the backend and cache. On a 4 GB PC, close heavy applications and treat performance as a real-device acceptance test, not a guarantee.
- The 0.8B model has limited reasoning capacity and must not be presented as equivalent to larger models.

## Upstream

- Model: https://huggingface.co/ggml-org/Qwen3.5-0.8B-GGUF
- Pinned file: https://huggingface.co/ggml-org/Qwen3.5-0.8B-GGUF/blob/9447f74101aeb4e93621884dfa36ee8effb8831b/Qwen3.5-0.8B-Q4_0.gguf
- llama.cpp Windows CPU runtime: https://github.com/ggml-org/llama.cpp/releases/tag/b13638
- Runtime archive SHA-256: `a95433848762a7c73f20f34df741c4b537e4b4b64b7807c09fd927f0ff731079`
- llama.cpp setup: https://huggingface.co/docs/hub/en/gguf-llamacpp