"""Offline, workspace-scoped knowledge curation and retrieval evaluation.

This is a local knowledge workflow, not neural-network fine-tuning. Imported
examples become unverified Memory Vault records until a person reviews them.
No network, model provider, API key, or optional dependency is required.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Iterable

from .workspaces import WorkspaceService

MAX_DATASET_BYTES = 5 * 1024 * 1024
MAX_RECORDS = 5000
MAX_CONTENT_CHARS = 4000
ALLOWED_KINDS = {"fact", "preference", "decision", "procedure", "context"}


class OfflineKnowledgeError(ValueError):
    """Invalid offline knowledge input or evaluation case."""


def load_jsonl(path: str | Path) -> list[dict]:
    source_path = Path(path)
    if not source_path.is_file():
        raise OfflineKnowledgeError("Dataset file does not exist.")
    if source_path.stat().st_size > MAX_DATASET_BYTES:
        raise OfflineKnowledgeError("Dataset exceeds the 5 MB safety limit.")
    records: list[dict] = []
    with source_path.open("r", encoding="utf-8-sig") as handle:
        for line_number, raw in enumerate(handle, start=1):
            if not raw.strip():
                continue
            if len(records) >= MAX_RECORDS:
                raise OfflineKnowledgeError("Dataset exceeds the 5,000-record limit.")
            try:
                item = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise OfflineKnowledgeError(
                    f"Invalid JSON on dataset line {line_number}."
                ) from exc
            if not isinstance(item, dict):
                raise OfflineKnowledgeError(
                    f"Dataset line {line_number} must be a JSON object."
                )
            content = item.get("content")
            kind = item.get("kind", "procedure")
            confidence = item.get("confidence", 0.8)
            if not isinstance(content, str) or not content.strip():
                raise OfflineKnowledgeError(
                    f"Dataset line {line_number} requires non-empty content."
                )
            if len(content.strip()) > MAX_CONTENT_CHARS:
                raise OfflineKnowledgeError(
                    f"Dataset line {line_number} exceeds 4,000 characters."
                )
            if kind not in ALLOWED_KINDS:
                raise OfflineKnowledgeError(
                    f"Dataset line {line_number} has an unsupported kind."
                )
            if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
                raise OfflineKnowledgeError(
                    f"Dataset line {line_number} has invalid confidence."
                )
            if not 0.0 <= float(confidence) <= 1.0:
                raise OfflineKnowledgeError(
                    f"Dataset line {line_number} confidence must be between 0 and 1."
                )
            records.append({
                "content": content.strip(),
                "kind": kind,
                "confidence": float(confidence),
            })
    return records


def import_dataset(service: WorkspaceService, workspace_id: str,
                   records: Iterable[dict], dataset_name: str) -> dict:
    """Import curated records without trusting or verifying them automatically."""
    workspace = service.get_workspace(workspace_id)
    existing = {
        (item.kind, " ".join(item.content.casefold().split()))
        for item in service.list_memories(workspace.id)
    }
    imported = 0
    duplicates = 0
    for item in records:
        key = (item["kind"], " ".join(item["content"].casefold().split()))
        if key in existing:
            duplicates += 1
            continue
        service.remember(
            workspace.id,
            item["content"],
            kind=item["kind"],
            source=("offline dataset: " + dataset_name)[:160],
            confidence=float(item["confidence"]),
            verified=False,
        )
        existing.add(key)
        imported += 1
    return {
        "workspace_id": workspace.id,
        "workspace_name": workspace.name,
        "imported": imported,
        "duplicates_skipped": duplicates,
        "verified_automatically": 0,
        "review_required": imported,
    }


def export_workspace(service: WorkspaceService, workspace_id: str,
                     include_inactive: bool = False) -> str:
    """Export portable JSONL while retaining provenance and trust state."""
    workspace = service.get_workspace(workspace_id)
    records = service.list_memories(
        workspace.id, include_inactive=include_inactive
    )
    lines = []
    for item in records:
        lines.append(json.dumps({
            "content": item.content,
            "kind": item.kind,
            "source": item.source,
            "confidence": item.confidence,
            "verified": item.verified,
            "status": item.status,
            "revision": item.revision,
        }, ensure_ascii=False, sort_keys=True))
    return "\n".join(lines) + ("\n" if lines else "")


def evaluate_retrieval(service: WorkspaceService, workspace_id: str,
                       cases: list[dict]) -> dict:
    """Score deterministic retrieval against human-labelled expected phrases."""
    workspace = service.get_workspace(workspace_id)
    if not isinstance(cases, list) or len(cases) > 500:
        raise OfflineKnowledgeError("Evaluation must contain at most 500 cases.")
    results = []
    passed = 0
    for index, case in enumerate(cases, start=1):
        if not isinstance(case, dict):
            raise OfflineKnowledgeError(f"Evaluation case {index} must be an object.")
        query = case.get("query")
        expected = case.get("expected_contains", [])
        if not isinstance(query, str) or not query.strip():
            raise OfflineKnowledgeError(f"Evaluation case {index} requires a query.")
        if not isinstance(expected, list) or not all(
            isinstance(value, str) and value.strip() for value in expected
        ):
            raise OfflineKnowledgeError(
                f"Evaluation case {index} expected_contains must be a list of phrases."
            )
        hits = service.search(
            workspace.id, query, limit=20,
            verified_only=bool(case.get("verified_only", True)),
        )
        combined = "\n".join(item.content.casefold() for item in hits)
        missing = [
            phrase for phrase in expected if phrase.casefold() not in combined
        ]
        ok = not missing
        passed += int(ok)
        results.append({
            "case": index,
            "query": query,
            "passed": ok,
            "retrieved": len(hits),
            "missing_expected_phrases": missing,
        })
    total = len(cases)
    return {
        "workspace_id": workspace.id,
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate": round(passed / total, 4) if total else 1.0,
        "results": results,
    }


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Curate and evaluate SovereignOS offline workspace knowledge."
    )
    parser.add_argument(
        "--database", default="sovereign_workspace/sovereign_tasks.sqlite3",
        help="Path to the existing local SovereignOS SQLite database.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("import", help="Import curated JSONL examples as unverified memories.")
    add.add_argument("--workspace-id", required=True)
    add.add_argument("--dataset", required=True)
    export = sub.add_parser("export", help="Export workspace knowledge as portable JSONL.")
    export.add_argument("--workspace-id", required=True)
    export.add_argument("--output", required=True)
    evaluate = sub.add_parser("evaluate", help="Evaluate retrieval against labelled JSON cases.")
    evaluate.add_argument("--workspace-id", required=True)
    evaluate.add_argument("--cases", required=True)
    args = parser.parse_args(argv)
    service = WorkspaceService(args.database)
    try:
        if args.command == "import":
            records = load_jsonl(args.dataset)
            result = import_dataset(
                service, args.workspace_id, records, Path(args.dataset).name
            )
        elif args.command == "export":
            output = Path(args.output)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(
                export_workspace(service, args.workspace_id), encoding="utf-8"
            )
            result = {"exported_to": str(output)}
        else:
            cases_path = Path(args.cases)
            if cases_path.stat().st_size > MAX_DATASET_BYTES:
                raise OfflineKnowledgeError("Evaluation file exceeds the 5 MB safety limit.")
            cases = json.loads(cases_path.read_text(encoding="utf-8-sig"))
            result = evaluate_retrieval(service, args.workspace_id, cases)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
