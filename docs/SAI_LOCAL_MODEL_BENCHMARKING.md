# SAI local model benchmark protocol

## Goal

Compare model candidates and runtime settings using the same short, evidence-backed
questions. Record quality and speed together; tokens/second alone is not a quality
measure.

## Safety and resource controls

- The benchmark client talks only to an explicitly supplied loopback HTTP URL.
- It never launches or stops a model server, downloads a model, edits settings, or
  contacts a cloud provider.
- Requests are serial: one generation finishes before the next begins.
- Default run is one pass; repeats are capped at three.
- Each case has a bounded output-token limit. The CLI caps output at 96 tokens.
- Start with one case on low-memory devices. Do not run a full suite while the
  machine is already under memory pressure.
- Never run two model servers concurrently on the 4 GB HP test machine.

## Running the benchmark

From the repository root, with an already-running llama.cpp server:

```powershell
py -3.11 tools\sai_benchmark.py --url http://127.0.0.1:8080 --model-label qwen3-0.6b-q4_0-c512-t2 --case sai-definition --output artifacts\sai-bench-qwen06-definition.json
```

Run the full five-case suite only after the single-case run completes without
memory pressure:

```powershell
py -3.11 tools\sai_benchmark.py --url http://127.0.0.1:8080 --model-label qwen3-0.6b-q4_0-c512-t2 --output artifacts\sai-bench-qwen06.json
```

The tool writes JSON and CSV results. Preserve these files when comparing
configurations. A quality check is a deterministic phrase-presence check, not
proof that the model reasoned correctly; inspect the recorded answer and source
excerpt for every failed or surprising result.

## What is measured

- Answer checks: expected phrases present and prohibited phrases absent.
- Wall-clock request duration.
- Generated token count and generation tokens/second reported by llama.cpp.
- Prompt token count and prompt processing tokens/second when reported.
- Model label supplied by the operator.

The harness does not estimate RAM or infer model identity. Record the model file,
SHA-256, llama.cpp build, context size, thread count, slot count, quantisation,
available RAM before/after, and whether the machine was otherwise idle alongside
each result. Do not label a run with a model/configuration that was not actually
used.

## Configuration experiment order

Change one variable at a time and keep the evaluation cases constant.

1. Baseline on the existing test machine: Qwen3-0.6B Q4_0, context 512,
   two CPU threads, one slot. This is the known tested setup; repeat it once
   after the harness is installed.
2. Thread comparison: same model, context and slot count; compare one versus
   two threads. Keep the faster configuration only if quality is unchanged and
   the system remains responsive.
3. Context comparison: only after baseline stability, compare 512 against 768
   tokens. Do not jump directly to a large context on the 4 GB laptop.
4. Model-size comparison: test a larger quantised model only on a machine with
   enough physical RAM to leave a safe reserve for Windows and other processes.
   A larger model file is not a promise that it will fit in RAM.
5. Stronger-machine tiers: evaluate 1B–2B, 3B–4B and 7B–8B quantised candidates
   on appropriately provisioned machines. These are experiment bands, not
   certified model recommendations or performance promises.

## 4 GB HP acceptance guardrails

The current Qwen3-0.6B server process used roughly 493 MB working set while the
machine reported about 659 MB available RAM. That is already a constrained
operating point. Keep the 512-token context and one slot for the baseline.
Stop the experiment if available RAM drops below 500 MB, the API stops
responding, Windows begins sustained paging, or the desktop becomes unstable.
Do not test GPU acceleration on the known unstable Intel graphics driver.

## Interpretation

A model passes this small benchmark only when it supplies the required facts
without prohibited claims. Compare factual accuracy first, then latency and
resource use. A small model that is fast but hallucinates fails the task.
A larger model that answers better but makes the machine unusable also fails
the target-device acceptance test.

The benchmark is a measurement tool, not a model selector and not an automatic
upgrade mechanism. All model downloads, runtime changes and deployment actions
remain separate, checksum-verified and explicitly approved.
