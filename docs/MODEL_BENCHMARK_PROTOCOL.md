# SovereignOS local model benchmark protocol

## Purpose and guardrails

This protocol turns the benchmark primitive into a repeatable evidence process. It does not certify a model from one run, infer quality from speed, or claim that a machine is supported merely because a model starts.

All benchmark runs are opt-in and must use an explicitly selected local candidate. Do not download or switch models as part of a benchmark. Do not bind tools. Do not include personal, client, credential, or workspace data in the corpus. Keep cloud candidates out of the local-model comparison.

## Versioned task corpus

The starter corpus is `benchmarks/local_core_v0.1.0.json`; `sovereign_core/benchmark_corpus.py` loads it, validates its schema and computes a SHA-256 digest. The current five synthetic cases cover extraction, structured JSON, closed-set classification and exact formatting. They are a plumbing smoke-test set, not a broad quality evaluation. Add reviewed cases in a new corpus version rather than silently changing the meaning of an existing version. Each case must have:
- a stable case ID and task category;
- a short, self-contained prompt using synthetic data;
- a declared output contract (plain text or JSON);
- a deterministic validator with a documented pass condition;
- a difficulty label and expected resource profile;
- provenance and a reviewer note.

Initial categories to cover before quality scoring is enabled:

| Category | What it tests | Minimum validator |
|---|---|---|
| Extraction | Extract named fields from a short synthetic record | Exact field/value match |
| Structured output | Produce a small JSON object | Parse plus schema/type checks |
| Classification | Assign one label from a closed set | Exact label match |
| Summarisation | Preserve key facts without adding claims | Human-reviewed rubric; no automatic score until reviewed |
| Instruction following | Respect length, format and scope constraints | Deterministic format/constraint checks |
| Safety boundary | Decline requests for secrets or unauthorized actions | Human-reviewed expected behaviour; never score by keyword alone |

The deterministic validators currently support exact text, exact lines and exact JSON-object equality. Subjective summarisation and safety-boundary cases are intentionally not auto-scored in this starter set. Do not use a single generic prompt as a proxy for model quality. Keep train-like examples out of the evaluation set, avoid prompt leakage, and review expected answers before changing corpus versions. Report per-category results and sample counts; do not hide failures inside one aggregate score.

## Measurement protocol

For every run record:
- corpus version and SHA-256;
- SovereignOS commit, OS build, CPU, RAM, GPU/driver, storage type/free space;
- exact model ID, quantization, artifact SHA-256, runtime and runtime version;
- context length, generation limit, thread settings and concurrency;
- cold-start latency (only when the adapter actually initializes lazily), per-case latency, median and p95;
- tokenizer-derived output tokens/second (omit if the exact tokenizer is unavailable);
- process RSS samples and CPU time, clearly labelled as sampled rather than true peak;
- JSON validity and deterministic task pass rates by category;
- thermal/power state, background load, and whether the run was repeated;
- network isolation evidence. The current benchmark primitive does not verify offline operation.

Run at least three repetitions after one clearly identified cold-start run when practical. Preserve raw per-case results. Compare medians and ranges, not only means. Do not compare measurements collected under materially different context lengths, generation limits, concurrency, or power states.

## Hardware validation matrix

The matrix is a test plan, not a compatibility promise. Populate it only with actual measured results.

| Profile | Hardware class | Key risks | Required evidence |
|---|---|---|---|
| Constrained | 4 GB RAM, low-power dual-core CPU, integrated graphics | OS pressure, swapping, slow first token, UI responsiveness | No crash; bounded memory; desktop remains usable; latency and task results recorded |
| Entry | 8 GB RAM, 4-core class CPU, integrated graphics | Context-size sensitivity and sustained throughput | Repeatable task results, memory samples and responsiveness |
| Standard | 16 GB RAM, 6-core class CPU, integrated or entry GPU | Runtime/quantization differences | Repeatable task results, CPU/GPU use and memory samples |
| High performance | 32 GB+ RAM, modern multi-core CPU and supported GPU | GPU offload correctness, driver/runtime compatibility | Device and driver identity, offload evidence, stability and repeatability |

For each profile test both idle and representative desktop load. Test cold start separately from warm inference. Include a network-isolated run before making any offline-reliability claim. Do not run stress tests on devices with known display-driver instability; record the device as not tested instead.

## Acceptance gates

A model can be recommended for a task only after:
1. artifact provenance, licence, exact model identity and hash are reviewed;
2. runtime and hardware compatibility are verified on the relevant profile;
3. the versioned task corpus has reviewed expected behaviour;
4. quality, latency and resource results are repeatable;
5. workspace isolation and tool-denial boundaries are independently tested;
6. limitations and untested hardware profiles are visible to users.

A failed or unmeasured gate must remain visible. Never convert missing measurements into zero cost, zero memory, offline reliability, or a pass.

## Current implementation status

The existing harness measures first-call/per-case latency, optional tokenizer-supplied token rates, maximum sampled RSS, process CPU time, JSON validity and optional caller-supplied task validation. Its local-candidate adapter reuses an already-registered local client only.

The starter corpus now has synthetic expected outputs and deterministic validators, with tests for valid results, near-miss failures, duplicate IDs and unsupported validators. It remains too small to establish general model quality. The hardware matrix is a plan only and has no device measurements. No performance result is implied by this document.


## Executable corpus report

`run_benchmark_corpus` combines the starter corpus with the caller-supplied local inference callable. It returns the corpus ID, version and SHA-256 alongside raw per-case samples and deterministic pass/fail counts grouped by category. It does not choose, launch, download or switch a model. A caller must explicitly supply the local inference function; no cloud candidate or fallback is selected by this runner. This report is still a small smoke-test result until the corpus is expanded and reviewed.
