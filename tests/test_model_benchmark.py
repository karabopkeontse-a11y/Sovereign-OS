"""Offline tests for the opt-in local inference benchmark harness."""
import json
import unittest
from unittest.mock import patch

from types import SimpleNamespace\nfrom unittest.mock import Mock\n\nfrom sovereign_core.model_benchmark import (\n    BenchmarkCase, local_candidate_inference_adapter, run_local_benchmark,\n)


class ModelBenchmarkTests(unittest.TestCase):
    def test_reports_cold_start_and_exact_token_rate_when_counter_is_supplied(self):
        outputs = iter(['{"ok": true}', '{"ok": false}'])
        result = run_local_benchmark(
            lambda prompt: next(outputs),
            [BenchmarkCase("valid", "return JSON", expects_json=True),
             BenchmarkCase("invalid", "return JSON", expects_json=True)],
            token_counter=lambda output: 4,
            task_validator=lambda case, output: json.loads(output)["ok"],
        )
        self.assertEqual(result["case_count"], 2)
        self.assertTrue(result["samples"][0]["cold_start_sample"])
        self.assertFalse(result["samples"][1]["cold_start_sample"])
        self.assertIsNotNone(result["cold_start_seconds"])
        self.assertIsNotNone(result["mean_tokens_per_second"])
        self.assertEqual(result["structured_json_validity_rate"], 1.0)
        self.assertEqual(result["task_success_rate"], 0.5)
        self.assertEqual(result["tool_execution"], "disabled_by_harness")
        self.assertEqual(result["network_activity"], "none_initiated_by_harness")
        self.assertEqual(result["offline_reliability"], "not_verified_by_harness")

    def test_missing_token_counter_does_not_fabricate_tokens_per_second(self):
        result = run_local_benchmark(lambda prompt: "answer", [BenchmarkCase("one", "prompt")])
        self.assertIsNone(result["mean_tokens_per_second"])
        self.assertIsNone(result["samples"][0]["output_tokens"])
        self.assertIsNone(result["samples"][0]["task_success"])

    def test_invalid_json_is_reported_without_failing_the_benchmark(self):
        result = run_local_benchmark(
            lambda prompt: "not-json",
            [BenchmarkCase("json", "prompt", expects_json=True)],
        )
        self.assertEqual(result["structured_json_validity_rate"], 0.0)
        self.assertFalse(result["samples"][0]["structured_json_valid"])

    def test_requires_cases_and_text_output(self):
        with self.assertRaises(ValueError):
            run_local_benchmark(lambda prompt: "x", [])
        with self.assertRaises(TypeError):
            run_local_benchmark(lambda prompt: 42, [BenchmarkCase("one", "prompt")])

    def test_does_not_claim_peak_memory_when_process_metrics_unavailable(self):
        with patch("sovereign_core.model_benchmark._process_metrics", return_value=(None, None)):
            result = run_local_benchmark(lambda prompt: "ok", [BenchmarkCase("one", "prompt")])
        self.assertIsNone(result["max_sampled_process_rss_bytes"])


if __name__ == "__main__":
    unittest.main()

    def test_adapter_reuses_only_explicit_local_candidate_without_tools(self):
        client = Mock()
        client.invoke.return_value = SimpleNamespace(content="local answer")
        candidate = SimpleNamespace(
            info=SimpleNamespace(provider="llama.cpp", runtime="local"),
            client=client,
        )
        infer = local_candidate_inference_adapter(candidate)
        self.assertEqual(infer("hello"), "local answer")
        client.invoke.assert_called_once_with("hello")
        self.assertFalse(hasattr(client, "bind_tools"))

    def test_adapter_rejects_cloud_or_unknown_candidates(self):
        for provider, runtime in (("Groq", "cloud"), ("custom", "local")):
            candidate = SimpleNamespace(
                info=SimpleNamespace(provider=provider, runtime=runtime),
                client=Mock(),
            )
            with self.subTest(provider=provider, runtime=runtime):
                with self.assertRaises(ValueError):
                    local_candidate_inference_adapter(candidate)

    def test_adapter_rejects_empty_prompt_and_non_text_response(self):
        client = Mock()
        client.invoke.return_value = SimpleNamespace(content=[{"type": "text", "text": "x"}])
        candidate = SimpleNamespace(
            info=SimpleNamespace(provider="llama.cpp", runtime="local"),
            client=client,
        )
        infer = local_candidate_inference_adapter(candidate)
        with self.assertRaises(ValueError):
            infer(" ")
        with self.assertRaises(TypeError):
            infer("hello")

