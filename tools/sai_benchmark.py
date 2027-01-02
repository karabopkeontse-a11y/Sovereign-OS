#!/usr/bin/env python3
"""Serial, low-resource benchmark client for a running llama.cpp server.

The tool never starts/stops a model, downloads files, changes server settings,
or contacts anything except the explicitly supplied loopback HTTP endpoint.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path
import ipaddress
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from urllib.parse import urlsplit


DEFAULT_DATASET = Path(__file__).with_name("sai_benchmark_cases.json")
DEFAULT_TIMEOUT = 240


class _NoRedirectHandler(HTTPRedirectHandler):
    """Never let a loopback benchmark endpoint redirect requests elsewhere."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _validate_endpoint(base_url: str):
    parsed = urlsplit(base_url)
    try:
        address = ipaddress.ip_address(parsed.hostname or "")
        parsed.port  # Validate malformed ports before any network operation.
    except ValueError as exc:
        raise ValueError("Benchmark endpoint must use a numeric loopback IP and valid port.") from exc
    if (
        parsed.scheme != "http"
        or not address.is_loopback
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Benchmark endpoint must be credential-free HTTP on a numeric loopback IP.")
    return parsed


def _request_json(url: str, payload: dict | None, timeout: int) -> dict:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"} if data is not None else {},
        method="POST" if data is not None else "GET",
    )
    opener = build_opener(ProxyHandler({}), _NoRedirectHandler)
    with opener.open(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _score(text: str, case: dict) -> tuple[bool, list[str], list[str]]:
    normalized = text.casefold()
    missing = [
        phrase for phrase in case.get("must_contain", [])
        if phrase.casefold() not in normalized
    ]
    forbidden = [
        phrase for phrase in case.get("must_not_contain", [])
        if phrase.casefold() in normalized
    ]
    return not missing and not forbidden, missing, forbidden


def run_benchmark(
    base_url: str,
    dataset_path: Path,
    *,
    model_label: str,
    case_ids: set[str] | None = None,
    runs: int = 1,
    max_tokens: int = 48,
    timeout: int = DEFAULT_TIMEOUT,
) -> list[dict]:
    _validate_endpoint(base_url)
    base_url = base_url.rstrip("/")
    health = _request_json(base_url + "/health", None, min(timeout, 15))
    if str(health.get("status", "")).casefold() != "ok":
        raise RuntimeError("Model server health check did not return status=ok.")

    cases = json.loads(dataset_path.read_text(encoding="utf-8"))
    if not isinstance(cases, list) or not cases:
        raise ValueError("Benchmark dataset must be a non-empty JSON array.")
    selected = [case for case in cases if case_ids is None or case["id"] in case_ids]
    if not selected:
        raise ValueError("No benchmark cases matched the requested case IDs.")

    results: list[dict] = []
    for case in selected:
        for run_number in range(1, runs + 1):
            payload = {
                "prompt": case["prompt"],
                "n_predict": min(int(case.get("n_predict", max_tokens)), max_tokens),
                "temperature": 0.1,
                "stream": False,
            }
            started = time.perf_counter()
            response = _request_json(
                base_url + "/completion", payload, timeout
            )
            elapsed = time.perf_counter() - started
            answer = str(response.get("content", "")).strip()
            passed, missing, forbidden = _score(answer, case)
            timings = response.get("timings") or {}
            results.append({
                "model_label": model_label,
                "case_id": case["id"],
                "run": run_number,
                "passed": passed,
                "elapsed_seconds": round(elapsed, 3),
                "tokens_predicted": response.get("tokens_predicted"),
                "tokens_per_second": timings.get("predicted_per_second"),
                "prompt_tokens": timings.get("prompt_n"),
                "prompt_tokens_per_second": timings.get("prompt_per_second"),
                "missing_expected": missing,
                "forbidden_found": forbidden,
                "answer": answer,
            })
            print(
                f"{case['id']} run {run_number}/{runs}: "
                f"{'PASS' if passed else 'CHECK'} | "
                f"{response.get('tokens_predicted', '?')} tokens | "
                f"{timings.get('predicted_per_second', '?')} tok/s | "
                f"{elapsed:.1f}s"
            )
    return results


def write_results(results: list[dict], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(results, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    csv_path = output_path.with_suffix(".csv")
    columns = [
        "model_label", "case_id", "run", "passed", "elapsed_seconds",
        "tokens_predicted", "tokens_per_second", "prompt_tokens",
        "prompt_tokens_per_second", "missing_expected", "forbidden_found", "answer",
    ]
    with csv_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for result in results:
            row = dict(result)
            row["missing_expected"] = "; ".join(row["missing_expected"])
            row["forbidden_found"] = "; ".join(row["forbidden_found"])
            writer.writerow(row)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8080",
                        help="Explicit local llama.cpp server URL (default: loopback:8080).")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--model-label", default="unspecified-model",
                        help="Human-readable label for this run; never inferred.")
    parser.add_argument("--case", action="append", dest="case_ids",
                        help="Run only this case ID; may be repeated.")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--max-tokens", type=int, default=48)
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    parser.add_argument("--output", type=Path, default=Path("sai-benchmark-results.json"))
    args = parser.parse_args(argv)

    if not 1 <= args.runs <= 3:
        parser.error("--runs must be between 1 and 3 to keep the test bounded.")
    if not 16 <= args.max_tokens <= 96:
        parser.error("--max-tokens must be between 16 and 96.")
    if not 30 <= args.timeout <= 600:
        parser.error("--timeout must be between 30 and 600 seconds.")
    try:
        _validate_endpoint(args.url)
    except ValueError as exc:
        parser.error(str(exc))

    try:
        results = run_benchmark(
            args.url, args.dataset, model_label=args.model_label,
            case_ids=set(args.case_ids) if args.case_ids else None,
            runs=args.runs, max_tokens=args.max_tokens, timeout=args.timeout,
        )
        write_results(results, args.output)
    except (OSError, ValueError, RuntimeError, HTTPError, URLError, TimeoutError) as exc:
        print(f"BENCHMARK FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    passed = sum(1 for result in results if result["passed"])
    print(f"\nQUALITY CHECKS: {passed}/{len(results)}")
    print(f"JSON: {args.output.resolve()}")
    print(f"CSV:  {args.output.with_suffix('.csv').resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
