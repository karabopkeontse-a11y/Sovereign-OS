"""Versioned synthetic benchmark corpus loading and deterministic validation."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sovereign_core.model_benchmark import BenchmarkCase


@dataclass(frozen=True)
class CorpusItem:
    case: BenchmarkCase
    category: str
    difficulty: str
    validator: str
    expected: Any


@dataclass(frozen=True)
class BenchmarkCorpus:
    corpus_id: str
    corpus_version: str
    sha256: str
    items: tuple[CorpusItem, ...]

    @property
    def cases(self) -> tuple[BenchmarkCase, ...]:
        return tuple(item.case for item in self.items)

    def validate(self, case_id: str, output: str) -> bool:
        item = next((entry for entry in self.items if entry.case.case_id == case_id), None)
        if item is None:
            raise KeyError(f"Unknown benchmark case: {case_id}")
        return validate_output(item, output)


def validate_output(item: CorpusItem, output: str) -> bool:
    """Apply a declared deterministic validator; never score subjective tasks."""
    if not isinstance(output, str):
        return False
    if item.validator == "exact_text":
        return output.strip() == item.expected
    if item.validator == "exact_lines":
        return output.strip().splitlines() == item.expected
    if item.validator == "json_exact":
        try:
            parsed = json.loads(output)
        except (TypeError, ValueError):
            return False
        return parsed == item.expected and isinstance(parsed, dict)
    raise ValueError(f"Unsupported benchmark validator: {item.validator}")


def load_benchmark_corpus(path: str | Path | None = None) -> BenchmarkCorpus:
    """Load the bundled starter corpus or an explicitly supplied corpus file."""
    source = (Path(path) if path is not None else
              Path(__file__).resolve().parent.parent / "benchmarks" / "local_core_v0.1.0.json")
    raw = source.read_bytes()
    document = json.loads(raw.decode("utf-8"))
    if document.get("schema_version") != 1:
        raise ValueError("Unsupported benchmark corpus schema version")
    corpus_id = document.get("corpus_id")
    corpus_version = document.get("corpus_version")
    raw_items = document.get("cases")
    if not isinstance(corpus_id, str) or not corpus_id.strip():
        raise ValueError("Benchmark corpus requires a corpus_id")
    if not isinstance(corpus_version, str) or not corpus_version.strip():
        raise ValueError("Benchmark corpus requires a corpus_version")
    if not isinstance(raw_items, list) or not raw_items:
        raise ValueError("Benchmark corpus requires at least one case")

    items = []
    seen_ids = set()
    for entry in raw_items:
        if not isinstance(entry, dict):
            raise ValueError("Benchmark cases must be objects")
        case_id = entry.get("case_id")
        prompt = entry.get("prompt")
        category = entry.get("category")
        difficulty = entry.get("difficulty")
        validator = entry.get("validator")
        if not all(isinstance(value, str) and value.strip()
                   for value in (case_id, prompt, category, difficulty, validator)):
            raise ValueError("Benchmark case metadata and prompt must be non-empty text")
        if case_id in seen_ids:
            raise ValueError(f"Duplicate benchmark case_id: {case_id}")
        if validator not in {"exact_text", "exact_lines", "json_exact"}:
            raise ValueError(f"Unsupported benchmark validator: {validator}")
        if "expected" not in entry:
            raise ValueError(f"Benchmark case {case_id} is missing expected output")
        expected = entry["expected"]
        if validator == "exact_text" and not isinstance(expected, str):
            raise ValueError(f"Case {case_id} requires a text expected value")
        if validator == "exact_lines" and (not isinstance(expected, list) or
                                            not all(isinstance(line, str) for line in expected)):
            raise ValueError(f"Case {case_id} requires a list of expected lines")
        if validator == "json_exact" and not isinstance(expected, dict):
            raise ValueError(f"Case {case_id} requires an object expected value")
        seen_ids.add(case_id)
        items.append(CorpusItem(
            case=BenchmarkCase(case_id=case_id, prompt=prompt,
                               expects_json=(validator == "json_exact")),
            category=category,
            difficulty=difficulty,
            validator=validator,
            expected=expected,
        ))

    return BenchmarkCorpus(
        corpus_id=corpus_id,
        corpus_version=corpus_version,
        sha256=hashlib.sha256(raw).hexdigest(),
        items=tuple(items),
    )


def run_benchmark_corpus(
    infer,
    corpus: BenchmarkCorpus | None = None,
    *,
    token_counter=None,
) -> dict:
    """Run a supplied local inference callable against a versioned corpus.

    This function does not select or start a model. The caller must explicitly
    supply an already-authorized local inference callable.
    """
    from sovereign_core.model_benchmark import run_local_benchmark

    selected = corpus if corpus is not None else load_benchmark_corpus()
    result = run_local_benchmark(
        infer,
        selected.cases,
        token_counter=token_counter,
        task_validator=lambda case, output: selected.validate(case.case_id, output),
    )
    by_id = {item.case.case_id: item for item in selected.items}
    categories = {}
    for sample in result["samples"]:
        category = by_id[sample["case_id"]].category
        summary = categories.setdefault(category, {"passed": 0, "failed": 0, "cases": []})
        passed = sample["task_success"] is True
        summary["passed" if passed else "failed"] += 1
        summary["cases"].append(sample["case_id"])
    result["corpus"] = {
        "id": selected.corpus_id,
        "version": selected.corpus_version,
        "sha256": selected.sha256,
    }
    result["category_results"] = categories
    return result
