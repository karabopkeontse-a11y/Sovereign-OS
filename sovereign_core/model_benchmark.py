"""Reproducible, opt-in benchmark primitives for an already-running local model.

The harness never starts a model, downloads artifacts, opens network connections,
or executes model-produced tool calls. Callers supply an inference adapter.
"""
from __future__ import annotations

import json
import statistics
import time
from dataclasses import dataclass
from typing import Callable, Iterable


@dataclass(frozen=True)
class BenchmarkCase:
    case_id: str
    prompt: str
    expects_json: bool = False


def _process_metrics():
    """Return best-effort process metrics without adding a hard dependency."""
    try:
        import psutil
        process = psutil.Process()
        return process, int(process.memory_info().rss)
    except Exception:
        return None, None


def run_local_benchmark(
    infer: Callable[[str], str],
    cases: Iterable[BenchmarkCase],
    *,
    token_counter: Callable[[str], int] | None = None,
    task_validator: Callable[[BenchmarkCase, str], bool] | None = None,
) -> dict:
    """Run caller-supplied inference cases and return measurements, not a score.

    The first case is timed as cold-start only when the adapter is responsible
    for lazy initialization. No warm-up is silently added because that would
    change the observed cold-start measurement.
    """
    if not callable(infer):
        raise TypeError("infer must be a callable local inference adapter")
    items = tuple(cases)
    if not items:
        raise ValueError("At least one benchmark case is required")
    if any(not isinstance(case, BenchmarkCase) or not case.case_id or not case.prompt
           for case in items):
        raise ValueError("Each case needs a non-empty case_id and prompt")

    process, rss_before = _process_metrics()
    samples = []
    durations = []
    max_sampled_rss = rss_before
    process_cpu_seconds_before = None
    if process is not None:
        try:
            process_cpu_seconds_before = sum(process.cpu_times()[:2])
        except Exception:
            process = None

    for index, case in enumerate(items):
        started = time.perf_counter()
        output = infer(case.prompt)
        elapsed = max(time.perf_counter() - started, 1e-9)
        if not isinstance(output, str):
            raise TypeError("Inference adapter must return text")
        token_count = None
        if token_counter is not None:
            token_count = int(token_counter(output))
            if token_count < 0:
                raise ValueError("token_counter returned a negative count")
        json_valid = None
        if case.expects_json:
            try:
                json.loads(output)
                json_valid = True
            except (TypeError, ValueError):
                json_valid = False
        task_success = (bool(task_validator(case, output))
                        if task_validator is not None else None)
        rss_now = None
        if process is not None:
            try:
                rss_now = int(process.memory_info().rss)
                max_sampled_rss = max(max_sampled_rss or 0, rss_now)
            except Exception:
                process = None
        samples.append({
            "case_id": case.case_id,
            "elapsed_seconds": round(elapsed, 6),
            "output_characters": len(output),
            "output_tokens": token_count,
            "tokens_per_second": (round(token_count / elapsed, 3)
                                  if token_count is not None else None),
            "structured_json_valid": json_valid,
            "task_success": task_success,
            "process_rss_bytes_after_case": rss_now,
            "cold_start_sample": index == 0,
        })
        durations.append(elapsed)

    cpu_seconds = None
    if process is not None and process_cpu_seconds_before is not None:
        try:
            cpu_seconds = round(sum(process.cpu_times()[:2]) - process_cpu_seconds_before, 6)
        except Exception:
            pass
    token_rates = [sample["tokens_per_second"] for sample in samples
                   if sample["tokens_per_second"] is not None]
    task_results = [sample["task_success"] for sample in samples
                    if sample["task_success"] is not None]
    json_results = [sample["structured_json_valid"] for sample in samples
                    if sample["structured_json_valid"] is not None]
    return {
        "schema_version": 1,
        "benchmark_kind": "caller_supplied_local_inference",
        "case_count": len(samples),
        "cold_start_seconds": samples[0]["elapsed_seconds"],
        "mean_case_seconds": round(statistics.mean(durations), 6),
        "mean_tokens_per_second": (round(statistics.mean(token_rates), 3)
                                   if token_rates else None),
        "max_sampled_process_rss_bytes": max_sampled_rss,
        "process_cpu_seconds": cpu_seconds,
        "task_success_rate": (round(sum(task_results) / len(task_results), 4)
                              if task_results else None),
        "structured_json_validity_rate": (round(sum(json_results) / len(json_results), 4)
                                          if json_results else None),
        "offline_reliability": "not_verified_by_harness",
        "network_activity": "none_initiated_by_harness",
        "tool_execution": "disabled_by_harness",
        "samples": samples,
        "limitations": [
            "Cold start is only meaningful when the supplied adapter lazily initializes on its first call.",
            "Process RSS is sampled after each case and may miss short-lived memory peaks.",
            "Exact tokens/second requires a tokenizer-aware token_counter.",
            "Offline operation must be verified by the caller in a network-isolated test environment.",
            "Task success requires an explicit task_validator and a reviewed benchmark dataset.",
        ],
    }

def local_candidate_inference_adapter(candidate: object) -> Callable[[str], str]:
    """Build a benchmark callable from one explicitly selected local router candidate.

    The adapter reuses an already-registered client. It never constructs a
    router, probes an endpoint, starts a runtime, selects a fallback, binds
    tools, or changes provider configuration. Invocations are made only through
    the caller-supplied candidate's existing local client.
    """
    info = getattr(candidate, "info", None)
    client = getattr(candidate, "client", None)
    provider = str(getattr(info, "provider", "")).casefold()
    runtime = str(getattr(info, "runtime", "")).casefold()
    if runtime != "local" or provider not in {"llama.cpp", "ollama", "localai", "vllm"}:
        raise ValueError("Benchmark adapter requires an explicitly selected local model candidate")
    invoke = getattr(client, "invoke", None)
    if not callable(invoke):
        raise TypeError("Local model candidate does not expose a callable invoke method")

    def infer(prompt: str) -> str:
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("Benchmark prompts must be non-empty text")
        response = invoke(prompt)
        content = getattr(response, "content", None)
        if isinstance(content, str):
            return content
        if isinstance(response, str):
            return response
        raise TypeError("Local model client returned a non-text response")

    return infer

