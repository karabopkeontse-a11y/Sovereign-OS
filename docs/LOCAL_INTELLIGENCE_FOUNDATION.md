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

## Next vertical slice

Add an authenticated, workspace-independent local-readiness API endpoint and
surface its evidence in the existing Intelligence / Model Health UI. Then add
a user-approved, bounded inference self-test for a detected local runtime.
