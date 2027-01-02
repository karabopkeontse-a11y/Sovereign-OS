"""Tests for SAI end-to-end evaluation policy and report generation."""
import json, tempfile, unittest
from pathlib import Path
from tools import sai_end_to_end_evaluation as evaluation

class SaiEndToEndEvaluationTests(unittest.TestCase):
    def test_endpoint_requires_numeric_loopback_http(self):
        for value in ("http://localhost:8765", "https://127.0.0.1:8765",
                      "http://user:pass@127.0.0.1:8765",
                      "http://127.0.0.1.attacker.example:8765"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    evaluation.validate_endpoint(value)

    def test_ipv4_and_ipv6_loopback_are_accepted(self):
        evaluation.validate_endpoint("http://127.0.0.1:8765")
        evaluation.validate_endpoint("http://[::1]:8765")

    def test_answered_case_requires_model_provenance_and_local_only_flags(self):
        case = {"expected_status":"answered",
                "must_contain":["Sovereign Adaptive Intelligence"],
                "source_contains":"sovereignos-core.txt"}
        response = {"status":"answered","mode":"local",
          "answer":"SAI means Sovereign Adaptive Intelligence.",
          "model":{"provider":"llama.cpp","name":"Qwen3-0.6B"},
          "sources":[{"file":"sovereignos-core.txt","section":"Identity"}],
          "cloud_candidates_allowed":False,"offline_verified":False,
          "grounding":"retrieved_evidence_supplied_not_independently_verified"}
        result = evaluation.evaluate_response(response, case)
        self.assertTrue(result["passed"], result["failures"])

    def test_missing_sources_or_cloud_exclusion_fails(self):
        case = {"expected_status":"answered","must_contain":["answer"]}
        response = {"status":"answered","mode":"local","answer":"answer",
          "model":{"provider":"local","name":"test"},"sources":[],
          "cloud_candidates_allowed":True,"offline_verified":False,
          "grounding":"retrieved_evidence_supplied_not_independently_verified"}
        result = evaluation.evaluate_response(response, case)
        self.assertFalse(result["passed"])
        self.assertTrue(any("provenance" in x for x in result["failures"]))
        self.assertTrue(any("cloud" in x for x in result["failures"]))

    def test_insufficient_evidence_must_not_call_model_or_return_sources(self):
        case = {"expected_status":"insufficient_evidence",
                "must_contain":["does not contain enough information"]}
        response = {"status":"insufficient_evidence",
          "answer":"The local knowledge base does not contain enough information to answer that.",
          "sources":[],"cloud_candidates_allowed":False,"offline_verified":False}
        self.assertTrue(evaluation.evaluate_response(response, case)["passed"])
        response["model"] = {"provider":"local","name":"test"}
        self.assertFalse(evaluation.evaluate_response(response, case)["passed"])

    def test_report_has_measurable_accuracy_and_never_claims_offline(self):
        results = [{"passed":True,"elapsed_seconds":2.0,"case_id":"a"},
                   {"passed":False,"elapsed_seconds":4.0,"case_id":"b"}]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"report.json"
            evaluation.write_report(results, path, "qwen-local")
            report = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(report["accuracy_percent"], 50.0)
        self.assertFalse(report["offline_verified"])
        self.assertEqual(report["mean_latency_seconds"], 3.0)

if __name__ == "__main__":
    unittest.main()
