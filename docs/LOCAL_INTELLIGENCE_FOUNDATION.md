# Local Intelligence Foundation — Slice 1

This slice establishes honest, side-effect-free discovery before any model is
installed or configured.

## What it does

- Reports basic platform, CPU count, physical RAM and project-disk capacity.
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

The read-only snapshot is exposed through the authenticated
`GET /api/v1/intelligence/local` endpoint and rendered in the existing Model
Health screen as the **Local brain · offline readiness** panel. It reports CPU,
physical memory, a conservative compute profile, detected runtimes, discovered
model files and the fact that inference remains unverified.

The endpoint does not require a selected workspace, because hardware and local
runtime readiness belong to the device rather than an individual workspace.

## Next vertical slice

Add a user-approved, bounded inference self-test for a detected local runtime.
The test must cap memory/context/output, support cancellation and process
cleanup, and report measured latency and resource use. Only after that test
passes should SO expose an offline question/answer acceptance test. A discovered
binary or model file must never be labelled operational by itself.
