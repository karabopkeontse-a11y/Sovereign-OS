# Sovereign Adaptive Intelligence: model registry foundation

## Purpose

SovereignOS owns the model lifecycle and orchestration boundary. Models are
replaceable engines; workspaces, memory, permissions, approvals, tools and
user data remain governed by SovereignOS.

The first implementation slice is deliberately read-only:

- Detect physical and currently available memory, CPU logical-core count,
  architecture, operating system and (when supplied) selected-workspace free
  space.
- Classify the machine into a broad resource tier.
- Evaluate reviewed model manifests against conservative resource gates.
- Recommend only a model with a reviewed manifest and compatible task tags.
- Return a plain-data intelligence summary for later onboarding/dashboard use.
- Expose the hardware profile and recommendations as additive fields on the authenticated `/api/v1/models/health` response.

## Current catalogue

The only built-in entry is the existing installer-pinned
**Qwen3.5 0.8B Q4_0** model. Its source revision, SHA-256 and published artifact
size are copied from the existing local-model installer contract. This is not
a new model download or a claim that inference has been benchmarked on every
supported PC.

The memory thresholds in the manifest are conservative admission heuristics.
They must be validated against measured peak resident memory, context length,
tokens/second and concurrent desktop load on a hardware test matrix before
being presented as performance guarantees.

Video-mentioned models and other third-party recommendations are not
automatically added to the installable catalogue. Each candidate must first
pass provenance, exact model-ID, licence, quantization, artifact-hash,
runtime-compatibility, resource and task-quality review.

## Safety and product boundaries

This module does not:

- download, install, execute or update model artifacts;
- start or stop a local model server;
- activate a cloud provider or incur charges;
- silently change the configured model;
- grant model output access to tools or workspaces;
- weaken the existing approval, privacy or security controls.

Unknown model IDs, unknown memory measurements, unsupported CPU architectures
and unverified workspace free space fail closed. An already-installed model
does not need free download space to pass the disk gate.

Paid providers remain explicit opt-in through the existing model-router
configuration. The deterministic planner remains available when no model is
eligible or the machine is offline.

## Next implementation gates

1. Extend the device summary into the full live hardware dashboard and first-run onboarding. The first dashboard increment now reports sampled CPU load, memory pressure, workspace storage totals/usage, GPU adapter identity, network-link state and local measurement time; internet reachability remains explicitly untested.
2. Expand the reviewed manifest format to cover signed or pinned provenance, licence metadata, artifact size/hash, quantization, runtime and task tags.
3. Add an opt-in local inference benchmark primitive in `sovereign_core/model_benchmark.py`. It measures first-call latency, per-case latency, tokenizer-supplied tokens/second, maximum sampled process RSS, process CPU time, JSON validity and optional task-validator results. `local_candidate_inference_adapter` reuses only an explicitly supplied, already-registered local router candidate; it rejects cloud/unknown candidates and never creates a router, starts a runtime, probes an endpoint, binds tools or selects a fallback. The caller's local client invocation does make requests to that local endpoint. The harness itself does not start a model, download files, make network requests or execute tool calls. True peak RAM, offline reliability and tool-call safety still require an isolated runtime harness and reviewed test dataset; the primitive reports those limits explicitly.
4. Use `docs/MODEL_BENCHMARK_PROTOCOL.md` for the versioned synthetic task corpus, measurement rules and hardware validation matrix. It is a protocol only: expected outputs and device measurements must be reviewed and populated before quality or compatibility claims are made.\n5. Add specialist routing only after each model has task-specific evidence.
6. Add model download/repair only after disk-space checks, resumable staging, checksum verification, rollback and explicit user consent are implemented.

A higher model freedom setting must never bypass SovereignOS's independent
workspace isolation, capability checks, user approvals or safety policy.
