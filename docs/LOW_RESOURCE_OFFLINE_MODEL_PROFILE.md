# Low-resource offline model profile

## Goal

Prove that SovereignOS can answer a short question using a model running on a
small CPU-only Windows laptop, with no network connection. This is a smoke-test
profile, not a promise of desktop-class answer quality or speed.

## Known acceptance hardware

The initial target device is an HP laptop with:
- 4 GiB physical RAM.
- Intel Celeron N3060, 2 cores / 2 threads, 1.60 GHz base and up to 2.48 GHz.
- Integrated Intel HD graphics; do not assume GPU inference is usable.
- Windows 11.

Intel lists the N3060 as a two-core/two-thread processor with a 1.60 GHz base
frequency and 2.48 GHz burst frequency. Its published maximum memory support
is 8 GB, subject to the laptop motherboard and installed memory configuration.

## Candidate smoke-test model

Candidate for evaluation only: **Qwen3.5-0.8B in GGUF Q4_0** from ggml-org.

- Model size shown by the GGUF repository: 0.8B parameters.
- Q4_0 file size shown by the repository: approximately 563 MB.
- Model licence: Apache 2.0.
- Pinned artifact candidate (not yet activated or downloaded):
  - Repository: `ggml-org/Qwen3.5-0.8B-GGUF`
  - File: `Qwen3.5-0.8B-Q4_0.gguf`
  - Immutable revision: `4c11520cef475dd40ed72ec4a1e68b26721bd769`
  - Expected size: `563036064` bytes
  - SHA-256: `57d1997790d1744fba5b40a7317df71ea5e2acee28c47e78f0cce39c0703f8cf`
  - Pinned HTTPS URL: `https://huggingface.co/ggml-org/Qwen3.5-0.8B-GGUF/resolve/4c11520cef475dd40ed72ec4a1e68b26721bd769/Qwen3.5-0.8B-Q4_0.gguf`
  - These values are taken from the upstream Hugging Face file page and must
    still be re-verified at download time against the downloaded bytes.
- The upstream model card describes this scale as suited to prototyping,
  task-specific fine-tuning and research/development. Do not market this tiny
  model as a full replacement for a large general-purpose assistant.
- Use a short context and one concurrent request. Do not enable its enormous
  advertised context window on this device.

The model file size is not the runtime RAM requirement. Runtime buffers, KV
cache, Windows, SovereignOS and other open applications consume additional
memory. A successful file download or model load is not proof of acceptable
performance.

## Runtime compatibility gate

Use llama.cpp / GGUF as the first runtime path to evaluate, not an assumption
that every Ollama or AVX2 binary supports this CPU.

The N3060 is an older Airmont-generation processor. Do not assume AVX or AVX2
support. Before choosing a Windows binary:
1. Detect the actual CPU instruction-set features on the device.
2. Select a compatible CPU build (or build a conservative SSE-compatible
   variant if a suitable prebuilt binary is unavailable).
3. Verify the binary starts and reports its build/runtime information.
4. Run a short prompt with a low output limit.
5. Measure load time, first-token latency, generation speed, peak RAM and
   whether Windows remains responsive.

Never run a binary compiled for an unsupported instruction set. Avoid GPU
acceleration on the current target until separately proven stable.

## Safety and resource policy

- No automatic model or runtime downloads.
- No paid inference services, remote endpoints or cloud fallback.
- Explicit user approval before any model/runtime download or installation.
- Store models in a dedicated SovereignOS model directory, not inside a
  workspace or the application installation tree.
- Verify the model file checksum and record its source and licence.
- One inference at a time; short context and output; cancellation and process
  cleanup are mandatory.
- Keep existing workspace data and app configuration untouched.
- Report measured performance honestly. If this machine cannot run the model
  comfortably, keep deterministic offline functions useful and test the model
  on a stronger machine rather than destabilising the laptop.

## Artifact lifecycle foundation

The `sovereign_core.local_model_lifecycle` module provides validation primitives
for a future explicit model-management action:

- A manifest must declare a pinned source revision, HTTPS source, licence,
  expected file size and SHA-256 checksum.
- Filenames are restricted to plain filenames; path traversal is rejected.
- Preflight checks free disk space, declared RAM minimums and required CPU
  instruction features without creating directories or files.
- Existing artifacts can be checked for exact size and SHA-256 before loading.
- The `sovereign_core.local_model_download` module adds a separately callable,
consent-gated artifact download path. It refuses to run without an explicit
`user_approved=True` supplied by the caller, re-runs CPU/disk/RAM preflight,
requires HTTPS without cross-host redirects, enforces the pinned byte count,
streams into a temporary staging directory, verifies the final SHA-256, and
atomically publishes without overwriting an existing destination. Cancellation
and failed downloads clean up the staging directory. It never launches a
runtime or loads a model. No UI currently invokes this path, and no download
has been initiated by adding this code.

The module does not download, install, load, launch or delete anything.

No production model manifest is activated until its exact upstream revision,
licence and checksum have been independently verified. The Qwen candidate
remains evaluation-only, and model/runtime downloads still require explicit
user approval.

## Offline acceptance test

A future acceptance run must:
1. Record the installed runtime, exact model file and checksum.
2. Confirm the configured endpoint is loopback only.
3. Physically disconnect Wi-Fi/Ethernet (not merely switch off cloud consent).
4. Ask a fixed, previously unseen question.
5. Confirm the response is from the local runtime and is non-empty.
6. Record latency, output tokens, peak memory and process exit/cleanup.
7. Reconnect only after the test and preserve the evidence.

The current local inference self-test only proves that a configured loopback
model endpoint can answer a tiny prompt. It deliberately reports
`offline_verified: false` until the physical-disconnection test passes.

## References

- Intel N3060 specifications:
  https://www.intel.com/content/www/us/en/products/sku/91832/intel-celeron-processor-n3060-2m-cache-up-to-2-48-ghz/specifications.html
- Qwen3.5-0.8B model card and licence:
  https://huggingface.co/Qwen/Qwen3.5-0.8B
- ggml-org Qwen3.5-0.8B GGUF model card and quantisation files:
  https://huggingface.co/ggml-org/Qwen3.5-0.8B-GGUF
- llama.cpp:
  https://github.com/ggml-org/llama.cpp
