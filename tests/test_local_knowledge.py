"""Tests for bounded local knowledge retrieval."""
from pathlib import Path

from sovereign_core.local_knowledge import resolve_knowledge_dir, retrieve_passages


def test_retrieval_returns_relevant_passage_with_source_and_heading(tmp_path):
    root = tmp_path / "knowledge"
    root.mkdir()
    (root / "core.txt").write_text(
        "IDENTITY\nSovereignOS is a desktop-first workspace and intelligence platform.\n\n"
        "INTELLIGENCE\nSAI means Sovereign Adaptive Intelligence.\n"
        "SAI is the intelligence layer of SovereignOS.\n",
        encoding="utf-8",
    )

    results = retrieve_passages("What does SAI stand for?", root)

    assert results
    assert results[0]["source"] == "core.txt"
    assert results[0]["heading"] == "INTELLIGENCE"
    assert "Sovereign Adaptive Intelligence" in results[0]["text"]


def test_retrieval_returns_empty_for_unknown_information(tmp_path):
    root = tmp_path / "knowledge"
    root.mkdir()
    (root / "core.md").write_text(
        "# Identity\nSovereignOS is a desktop-first workspace.\n",
        encoding="utf-8",
    )

    assert retrieve_passages("What is the company launch date?", root) == []


def test_entity_match_does_not_answer_unsupported_ownership_question(tmp_path):
    root = tmp_path / "knowledge"
    root.mkdir()
    (root / "core.txt").write_text(
        "# Identity\\nSovereignOS is a desktop-first workspace and intelligence platform.\\n",
        encoding="utf-8",
    )

    assert retrieve_passages("Who owns SovereignOS?", root) == []


def test_retrieval_is_bounded_by_count_and_characters(tmp_path):
    root = tmp_path / "knowledge"
    root.mkdir()
    for index in range(8):
        (root / f"topic-{index}.txt").write_text(
            f"# Sovereign topic {index}\nSovereign intelligence workspace topic details.\n",
            encoding="utf-8",
        )

    results = retrieve_passages("Sovereign intelligence workspace", root, top_k=2, max_chars=240)

    assert len(results) <= 2
    assert sum(len(item["text"]) for item in results) <= 240


def test_symlinked_knowledge_file_is_not_read(tmp_path):
    root = tmp_path / "knowledge"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("# Secret\nSovereign private secret data.\n", encoding="utf-8")
    link = root / "linked.txt"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        return

    assert retrieve_passages("Sovereign private secret", root) == []


def test_knowledge_directory_can_be_explicitly_configured(tmp_path):
    configured = tmp_path / "custom-knowledge"
    configured.mkdir()

    assert resolve_knowledge_dir(tmp_path, {"SOVEREIGN_KNOWLEDGE_DIR": str(configured)}) == configured.resolve()
