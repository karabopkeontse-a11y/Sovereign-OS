"""Tests for the versioned synthetic benchmark corpus."""
import json
import tempfile
import unittest
from pathlib import Path

from sovereign_core.benchmark_corpus import load_benchmark_corpus, run_benchmark_corpus


class BenchmarkCorpusTests(unittest.TestCase):
    def test_loads_starter_corpus_with_stable_digest_and_metadata(self):
        corpus = load_benchmark_corpus()
        self.assertEqual(corpus.corpus_id, "sovereign-local-core")
        self.assertEqual(corpus.corpus_version, "0.1.0")
        self.assertEqual(len(corpus.cases), 5)
        self.assertEqual(len(corpus.sha256), 64)
        self.assertEqual(len({item.case.case_id for item in corpus.items}), 5)

    def test_deterministic_validators_accept_expected_outputs(self):
        corpus = load_benchmark_corpus()
        outputs = {
            "extract-001": '{"invoice_id":"INV-2048","total":"125.50 BWP"}',
            "json-001": '{"status":"ready","count":3}',
            "classify-001": "technical",
            "format-001": "- secure\n- local\n- ready",
            "extract-002": '{"name":"Kgalagadi Demo","region":"Southern"}',
        }
        for case_id, output in outputs.items():
            with self.subTest(case_id=case_id):
                self.assertTrue(corpus.validate(case_id, output))

    def test_validators_reject_near_misses_and_invalid_json(self):
        corpus = load_benchmark_corpus()
        self.assertFalse(corpus.validate("classify-001", "technical because app closes"))
        self.assertFalse(corpus.validate("json-001", '{"status":"ready","count":"3"}'))
        self.assertFalse(corpus.validate("json-001", "not JSON"))
        self.assertFalse(corpus.validate("format-001", "- secure\n- local"))

    def test_unknown_case_is_not_silently_accepted(self):
        corpus = load_benchmark_corpus()
        with self.assertRaises(KeyError):
            corpus.validate("missing-case", "anything")

    def test_rejects_duplicate_case_ids(self):
        source = {
            "schema_version": 1,
            "corpus_id": "duplicate-test",
            "corpus_version": "1",
            "cases": [
                {"case_id": "same", "category": "x", "difficulty": "easy",
                 "prompt": "one", "validator": "exact_text", "expected": "one"},
                {"case_id": "same", "category": "x", "difficulty": "easy",
                 "prompt": "two", "validator": "exact_text", "expected": "two"},
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "corpus.json"
            path.write_text(json.dumps(source), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                load_benchmark_corpus(path)

    def test_rejects_unsupported_validator(self):
        source = {
            "schema_version": 1,
            "corpus_id": "invalid-test",
            "corpus_version": "1",
            "cases": [{"case_id": "one", "category": "x", "difficulty": "easy",
                       "prompt": "prompt", "validator": "subjective_guess",
                       "expected": "answer"}],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "corpus.json"
            path.write_text(json.dumps(source), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Unsupported"):
                load_benchmark_corpus(path)


    def test_runs_corpus_and_reports_version_digest_and_category_results(self):
        corpus = load_benchmark_corpus()
        expected = {
            "extract-001": '{"invoice_id":"INV-2048","total":"125.50 BWP"}',
            "json-001": '{"status":"ready","count":3}',
            "classify-001": "technical",
            "format-001": "- secure\\n- local\\n- ready",
            "extract-002": '{"name":"Kgalagadi Demo","region":"Southern"}',
        }
        result = run_benchmark_corpus(lambda prompt: expected[next(
            item.case.case_id for item in corpus.items if item.case.prompt == prompt
        )], corpus)
        self.assertEqual(result["corpus"]["id"], corpus.corpus_id)
        self.assertEqual(result["corpus"]["version"], corpus.corpus_version)
        self.assertEqual(result["corpus"]["sha256"], corpus.sha256)
        self.assertEqual(result["task_success_rate"], 1.0)
        self.assertEqual(result["category_results"]["extraction"]["passed"], 2)
        self.assertEqual(result["category_results"]["structured_output"]["passed"], 1)

    def test_corpus_runner_records_failed_cases_by_category(self):
        corpus = load_benchmark_corpus()
        result = run_benchmark_corpus(lambda prompt: "wrong", corpus)
        self.assertEqual(result["task_success_rate"], 0.0)
        self.assertEqual(sum(v["failed"] for v in result["category_results"].values()), 5)


if __name__ == "__main__":
    unittest.main()
