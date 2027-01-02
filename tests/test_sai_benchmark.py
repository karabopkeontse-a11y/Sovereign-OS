"""Unit tests for the bounded SAI local benchmark harness."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import sai_benchmark


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


class SaiBenchmarkTests(unittest.TestCase):
    def test_quality_score_requires_all_expected_phrases(self):
        case = {"must_contain": ["Sovereign Adaptive Intelligence", "local"], "must_not_contain": ["cloud"]}
        passed, missing, forbidden = sai_benchmark._score(
            "SAI means Sovereign Adaptive Intelligence and runs local.", case
        )
        self.assertTrue(passed)
        self.assertEqual(missing, [])
        self.assertEqual(forbidden, [])

    def test_quality_score_flags_missing_and_forbidden_phrases(self):
        case = {"must_contain": ["local"], "must_not_contain": ["cloud"]}
        passed, missing, forbidden = sai_benchmark._score("This uses cloud processing.", case)
        self.assertFalse(passed)
        self.assertEqual(missing, ["local"])
        self.assertEqual(forbidden, ["cloud"])

    def test_benchmark_rejects_non_loopback_before_network_access(self):
        with patch("tools.sai_benchmark.build_opener") as mocked:
            with self.assertRaises(ValueError):
                sai_benchmark.run_benchmark(
                    "http://127.0.0.1.attacker.example:8080",
                    Path("unused.json"), model_label="test",
                )
            mocked.assert_not_called()

    def test_benchmark_rejects_dns_names_and_credentials(self):
        for endpoint in ("http://localhost:8080", "http://user:pass@127.0.0.1:8080"):
            with self.subTest(endpoint=endpoint):
                with self.assertRaises(ValueError):
                    sai_benchmark._validate_endpoint(endpoint)

    def test_loopback_requests_ignore_environment_proxies(self):
        with patch("tools.sai_benchmark.build_opener") as mocked:
            mocked.return_value.open.return_value = FakeResponse({"status": "ok"})
            sai_benchmark._request_json("http://127.0.0.1:8080/health", None, 5)
            handlers = mocked.call_args.args
            self.assertTrue(any(
                isinstance(handler, sai_benchmark.ProxyHandler) and handler.proxies == {}
                for handler in handlers
            ))

    def test_loopback_server_redirects_are_never_followed(self):
        handler = sai_benchmark._NoRedirectHandler()
        request = sai_benchmark.Request("http://127.0.0.1:8080/health")
        self.assertIsNone(handler.redirect_request(
            request, None, 302, "Found", {}, "https://example.com/collect"
        ))

    def test_benchmark_checks_health_then_runs_selected_case_serially(self):
        dataset = [{
            "id": "one",
            "n_predict": 24,
            "prompt": "short evidence prompt",
            "must_contain": ["grounded answer"],
            "must_not_contain": [],
        }]
        calls = []

        def fake_urlopen(request, timeout):
            calls.append((request.full_url, request.method, timeout))
            if request.full_url.endswith("/health"):
                return FakeResponse({"status": "ok"})
            body = json.loads(request.data.decode("utf-8"))
            self.assertEqual(body["n_predict"], 24)
            self.assertFalse(body["stream"])
            return FakeResponse({
                "content": "A grounded answer.",
                "tokens_predicted": 4,
                "timings": {
                    "predicted_per_second": 1.2,
                    "prompt_n": 10,
                    "prompt_per_second": 2.0,
                },
            })

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "cases.json"
            path.write_text(json.dumps(dataset), encoding="utf-8")
            class FakeOpener:
                def open(self, request, timeout):
                    return fake_urlopen(request, timeout)

            with patch("tools.sai_benchmark.build_opener", return_value=FakeOpener()):
                results = sai_benchmark.run_benchmark(
                    "http://127.0.0.1:8080", path,
                    model_label="test-model", case_ids={"one"},
                    runs=1, max_tokens=48, timeout=30,
                )

        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0], "http://127.0.0.1:8080/health")
        self.assertEqual(calls[1][0], "http://127.0.0.1:8080/completion")
        self.assertTrue(results[0]["passed"])
        self.assertEqual(results[0]["model_label"], "test-model")
        self.assertEqual(results[0]["tokens_per_second"], 1.2)


if __name__ == "__main__":
    unittest.main()
