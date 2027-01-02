#!/usr/bin/env python3
"""End-to-end SAI evaluator for the authenticated local-knowledge API."""
from __future__ import annotations
import argparse, ipaddress, json, os, sys, time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

DEFAULT_DATASET = Path(__file__).with_name("sai_end_to_end_cases.json")

class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def validate_endpoint(base_url: str):
    parsed = urlsplit(base_url)
    try:
        address = ipaddress.ip_address(parsed.hostname or "")
        parsed.port
    except ValueError as exc:
        raise ValueError("Endpoint must use a numeric loopback IP and valid port.") from exc
    if (parsed.scheme != "http" or not address.is_loopback or parsed.username
            or parsed.password or parsed.query or parsed.fragment):
        raise ValueError("Endpoint must be credential-free HTTP on a numeric loopback IP.")
    return parsed

def request_json(url: str, token: str, payload: dict, timeout: int):
    request = Request(url, data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        method="POST")
    opener = build_opener(ProxyHandler({}), _NoRedirectHandler)
    started = time.perf_counter()
    with opener.open(request, timeout=timeout) as response:
        result = json.loads(response.read().decode("utf-8"))
    return result, time.perf_counter() - started

def evaluate_response(response: dict, case: dict) -> dict:
    failures = []
    expected_status = case.get("expected_status", "answered")
    status = response.get("status")
    if status != expected_status:
        failures.append(f"status expected {expected_status!r}, received {status!r}")
    answer = str(response.get("answer", "")).strip()
    normalized = answer.casefold()
    for phrase in case.get("must_contain", []):
        if phrase.casefold() not in normalized:
            failures.append("missing required answer phrase: " + phrase)
    for phrase in case.get("must_not_contain", []):
        if phrase.casefold() in normalized:
            failures.append("contains prohibited answer phrase: " + phrase)
    if response.get("cloud_candidates_allowed") is not False:
        failures.append("cloud candidates were not explicitly excluded")
    if response.get("offline_verified") is not False:
        failures.append("offline status was not conservatively marked unverified")
    sources = response.get("sources")
    if not isinstance(sources, list):
        failures.append("sources field is missing or malformed")
        sources = []
    if expected_status == "answered":
        if not answer:
            failures.append("answered response is empty")
        if not sources:
            failures.append("answered response has no provenance sources")
        if not isinstance(response.get("model"), dict):
            failures.append("answered response has no model identity")
        if response.get("mode") != "local":
            failures.append("answered response is not marked local")
        if response.get("grounding") != "retrieved_evidence_supplied_not_independently_verified":
            failures.append("grounding status is missing or overclaims verification")
        expected_source = case.get("source_contains")
        if expected_source and not any(expected_source.casefold() in str(s.get("file", "")).casefold()
                                       for s in sources if isinstance(s, dict)):
            failures.append("expected provenance source not returned: " + expected_source)
    else:
        if sources:
            failures.append("insufficient-evidence response unexpectedly returned sources")
        if response.get("model"):
            failures.append("model was invoked for an insufficient-evidence case")
    return {"passed": not failures, "failures": failures, "status": status,
            "answer": answer, "model": response.get("model"), "sources": sources}

def run_evaluation(base_url, token, dataset_path, *, model_label, case_ids=None,
                   runs=1, max_tokens=48, max_passages=3, timeout=240):
    validate_endpoint(base_url)
    cases = json.loads(dataset_path.read_text(encoding="utf-8"))
    if not isinstance(cases, list) or not cases:
        raise ValueError("Evaluation dataset must be a non-empty JSON array.")
    selected = [c for c in cases if case_ids is None or c["id"] in case_ids]
    if not selected:
        raise ValueError("No evaluation cases matched the requested IDs.")
    results = []
    for case in selected:
        for run_number in range(1, runs + 1):
            payload = {"question": case["question"],
                       "max_tokens": min(max_tokens, int(case.get("max_tokens", max_tokens))),
                       "max_passages": max_passages}
            try:
                response, elapsed = request_json(base_url.rstrip("/") +
                    "/api/v1/intelligence/local/ask", token, payload, timeout)
                checked = evaluate_response(response, case)
                result = {"model_label": model_label, "case_id": case["id"],
                          "run": run_number, "elapsed_seconds": round(elapsed, 3), **checked}
            except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
                result = {"model_label": model_label, "case_id": case["id"],
                          "run": run_number, "elapsed_seconds": None, "passed": False,
                          "failures": [type(exc).__name__ + ": " + str(exc)],
                          "status": "request_failed", "answer": "", "model": None, "sources": []}
            results.append(result)
            print(f"{case['id']} run {run_number}/{runs}: "
                  f"{'PASS' if result['passed'] else 'FAIL'} | {result['elapsed_seconds']}s")
    return results

def write_report(results, output, model_label):
    passed = sum(bool(x["passed"]) for x in results)
    latencies = [x["elapsed_seconds"] for x in results
                 if isinstance(x.get("elapsed_seconds"), (int, float))]
    report = {"report_type": "sai_end_to_end_local_knowledge_evaluation",
        "model_label": model_label, "cases": len(results), "passed": passed,
        "failed": len(results)-passed,
        "accuracy_percent": round(100*passed/len(results), 2) if results else 0,
        "mean_latency_seconds": round(sum(latencies)/len(latencies), 3) if latencies else None,
        "max_latency_seconds": round(max(latencies), 3) if latencies else None,
        "offline_verified": False,
        "interpretation": "This measures the authenticated SAI retrieval-to-local-model API. "
          "Phrase and provenance checks are regression signals, not independent proof of entailment. "
          "Physical offline operation is not tested.", "results": results}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument("--token-env", default="SOVEREIGN_API_TOKEN")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--model-label", default="unspecified-local-model")
    parser.add_argument("--case", action="append", dest="case_ids")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--max-tokens", type=int, default=48)
    parser.add_argument("--max-passages", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument("--output", type=Path, default=Path("sai-end-to-end-report.json"))
    args = parser.parse_args(argv)
    if not 1 <= args.runs <= 3: parser.error("--runs must be between 1 and 3.")
    if not 16 <= args.max_tokens <= 96: parser.error("--max-tokens must be between 16 and 96.")
    if not 1 <= args.max_passages <= 5: parser.error("--max-passages must be between 1 and 5.")
    if not 30 <= args.timeout <= 600: parser.error("--timeout must be between 30 and 600.")
    try: validate_endpoint(args.url)
    except ValueError as exc: parser.error(str(exc))
    token = os.environ.get(args.token_env, "").strip()
    if not token: parser.error("Required bearer token environment variable is not set.")
    try:
        results = run_evaluation(args.url, token, args.dataset, model_label=args.model_label,
            case_ids=set(args.case_ids) if args.case_ids else None, runs=args.runs,
            max_tokens=args.max_tokens, max_passages=args.max_passages, timeout=args.timeout)
        write_report(results, args.output, args.model_label)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"SAI EVALUATION FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    passed = sum(bool(x["passed"]) for x in results)
    print(f"\nSAI END-TO-END CHECKS: {passed}/{len(results)}")
    print(f"REPORT: {args.output.resolve()}")
    return 0 if passed == len(results) else 1

if __name__ == "__main__":
    raise SystemExit(main())
