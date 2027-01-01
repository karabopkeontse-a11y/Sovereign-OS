# Local Intelligence Foundation — Slice 1

This slice establishes honest, side-effect-free discovery before any model is
installed or configured.

## What it does

- Reports basic platform, CPU count, physical RAM, project-disk capacity and OS-confirmed SSE4.2/AVX/AVX2 availability where supported.
- Detects local inference executables already on PATH (Ollama, llama.cpp,
  LocalAI and vLLM).
- Recognises explicitly configured local endpoints from environment variables.
- Searches only explicit model directories and a short list of conventional
  model directories under the current user's home directory.
- Detects common model file formats without loading them.
- Reports every detected runtime/model as **unverified** until an actual
  inference self-test succeeds.

## What it deliberately does not do

- No network request or endpoint probing.
- No process launch, model download, installation or configuration change.
- No recursive scan of the whole computer.
- No claim that a model file is loadable or that inference works.

## API and interface

The read-only snapshot includes CPU instruction-set evidence so a future runtime installer can reject incompatible binaries before launch. The snapshot is exposed through the authenticated
`GET /api/v1/intelligence/local` endpoint and rendered in the existing Model
Health screen as the **Local brain · offline readiness** panel. It reports CPU,
physical memory, a conservative compute profile, detected runtimes, discovered
model files and the fact that inference remains unverified.

The endpoint does not require a selected workspace, because hardware and local
runtime readiness belong to the device rather than an individual workspace.

## Local inference self-test

The authenticated `POST /api/v1/intelligence/local/self-test` endpoint and
Model Health action run a tiny fixed diagnostic prompt through configured
local candidates only. It limits the response to 16 tokens and rejects the
request when no local candidate is configured. Cloud candidates are excluded
at the router call boundary; no fallback to a cloud model is possible.

A passing result proves that the configured local endpoint returned text for
this diagnostic prompt. It does not yet prove offline operation with the
network physically disconnected, long-context capability, sustained speed or
safe memory use under larger workloads.

## Next vertical slice

Implement an approved local runtime/model lifecycle with a hardware-aware
profile, measured resource limits, cancellation and process cleanup. Then
perform the offline question/answer acceptance test.
The test must cap memory/context/output, support cancellation and process
cleanup, and report measured latency and resource use. Only after that test
passes should SO expose an offline question/answer acceptance test. A discovered
binary or model file must never be labelled operational by itself.


## Low-resource target profile

The initial CPU-only acceptance hardware and a candidate tiny GGUF smoke-test
model are documented in [Low-resource offline model profile](LOW_RESOURCE_OFFLINE_MODEL_PROFILE.md).
This is an evaluation candidate only; no model or runtime is downloaded by the
readiness or self-test features.
