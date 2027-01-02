# SAI end-to-end local evaluation

This evaluates the authenticated SAI path: question -> bounded local knowledge
retrieval -> explicitly local model candidate -> answer, model identity and
source provenance. It is distinct from the direct llama.cpp benchmark.

## Prerequisites

- PR #156 grounding API is present in the running API.
- A local model is already configured and running.
- SOVEREIGN_KNOWLEDGE_DIR points to the intended local knowledge root, for
  example C:\\SovereignOS\\knowledge.
- The API bearer token is supplied through an environment variable.
- The endpoint is numeric loopback HTTP only. DNS names, HTTPS, credentials,
  query strings and fragments are rejected. Redirects and environment proxies
  are disabled.

## Run

PowerShell:

    $env:SOVEREIGN_API_TOKEN = "<existing local API token>"
    py -3.11 tools\sai_end_to_end_evaluation.py --url http://127.0.0.1:8765 --model-label qwen3-0.6b-q4_0-c512-t2 --case sai-definition --output artifacts\sai-e2e-qwen-definition.json

Then run the bounded full suite:

    py -3.11 tools\sai_end_to_end_evaluation.py --url http://127.0.0.1:8765 --model-label qwen3-0.6b-q4_0-c512-t2 --output artifacts\sai-e2e-qwen.json

Set the token from the existing local secret store or process environment;
never paste it into source control, reports, chat or shell history.

## Measurements

- Expected answer state: answered or insufficient_evidence.
- Required and prohibited answer phrases.
- Source provenance and expected source filename.
- Model identity for answered cases.
- Explicit cloud-candidate exclusion and conservative offline status.
- Grounding status and end-to-end API latency.
- Full answers and source excerpts retained for review.

The API does not currently expose generation timing, so this evaluator does
not invent tokens/second. Pair it with the direct llama.cpp benchmark using
the same model label and runtime settings for generation throughput.

Phrase checks are deterministic regression signals, not semantic entailment.
Human review of claims against returned excerpts remains required. Physical
network disconnection is separate; every report keeps offline_verified=false.

## Model/configuration comparison

Keep cases and knowledge root fixed. Test one already-configured local
candidate at a time. Record exact model file, quantisation, SHA-256, llama.cpp
build, context, threads, slots and available RAM. Change one variable per run.
Do not download or switch models in this evaluator. Never run concurrent model
servers on the 4 GB HP.

A full pass proves only that this API path returned the expected states,
local-only policy markers, model identity and provenance for these cases. It
does not prove every answer claim is entailed, workspace isolation, physical
offline operation, long-context reasoning or production quality.
