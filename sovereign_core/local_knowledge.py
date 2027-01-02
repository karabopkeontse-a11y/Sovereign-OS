"""Bounded, dependency-free retrieval over local SovereignOS knowledge files.

This module performs lexical retrieval only: no embeddings, model calls, network
access, file writes, or whole-disk scans. Returned passages retain source paths
and headings so callers can cite the evidence supplied to a local model.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
from typing import Iterable

_WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_'-]{1,}")
_HEADING_RE = re.compile(r"^#{1,6}\s+(.+?)\s*$")
_MAX_FILES = 80
_MAX_FILE_BYTES = 512 * 1024
_MAX_TOTAL_BYTES = 4 * 1024 * 1024
_MAX_DEPTH = 3
_DEFAULT_TOP_K = 3
_DEFAULT_MAX_CHARS = 1800
_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "does", "do", "for",
    "from", "how", "i", "in", "is", "it", "of", "on", "or", "the", "this",
    "to", "was", "were", "what", "when", "where", "which", "who", "why",
    "with", "you", "your",
}


@dataclass(frozen=True)
class Passage:
    source: str
    heading: str
    text: str
    score: float


def resolve_knowledge_dir(project_root: str | Path, env: dict[str, str] | None = None) -> Path:
    """Resolve an explicitly configured directory, otherwise project/knowledge."""
    environment = os.environ if env is None else env
    configured = str(environment.get("SOVEREIGN_KNOWLEDGE_DIR", "")).strip()
    candidate = Path(configured).expanduser() if configured else Path(project_root) / "knowledge"
    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError):
        return candidate.resolve()
    if not resolved.is_dir():
        return candidate.resolve()
    return resolved


def _words(value: str) -> list[str]:
    return [word.casefold() for word in _WORD_RE.findall(value)]


def _iter_files(root: Path) -> Iterable[Path]:
    """Yield bounded text files while refusing symlinks and escaping paths."""
    if not root.is_dir():
        return
    seen = 0
    total = 0
    for current, dirs, files in os.walk(root, followlinks=False):
        current_path = Path(current)
        try:
            depth = len(current_path.relative_to(root).parts)
        except ValueError:
            dirs[:] = []
            continue
        dirs[:] = sorted(
            name for name in dirs
            if depth < _MAX_DEPTH and not (current_path / name).is_symlink()
        )
        for name in sorted(files):
            path = current_path / name
            if path.is_symlink() or path.suffix.casefold() not in {".txt", ".md", ".rst"}:
                continue
            try:
                resolved = path.resolve(strict=True)
                resolved.relative_to(root)
                size = resolved.stat().st_size
            except (OSError, RuntimeError, ValueError):
                continue
            if size <= 0 or size > _MAX_FILE_BYTES or total + size > _MAX_TOTAL_BYTES:
                continue
            yield resolved
            seen += 1
            total += size
            if seen >= _MAX_FILES or total >= _MAX_TOTAL_BYTES:
                return


def _split_passages(text: str) -> list[tuple[str, str]]:
    """Split on headings and blank lines; keep small adjacent paragraphs together."""
    heading = "General"
    chunks: list[tuple[str, str]] = []
    paragraphs: list[str] = []

    def flush() -> None:
        nonlocal paragraphs
        if paragraphs:
            value = "\n".join(paragraphs).strip()
            if value:
                chunks.append((heading, value[:2400]))
            paragraphs = []

    for raw in text.splitlines():
        line = raw.strip()
        match = _HEADING_RE.match(line)
        if match:
            flush()
            heading = match.group(1)[:160]
        elif not line:
            flush()
        else:
            if paragraphs and sum(len(part) for part in paragraphs) + len(line) > 1800:
                flush()
            paragraphs.append(line)
    flush()
    return chunks


def _score(query_terms: list[str], query: str, heading: str, text: str) -> float:
    terms = set(term for term in query_terms if term not in _STOP_WORDS)
    if not terms:
        return 0.0
    body_terms = _words(text)
    heading_terms = set(_words(heading))
    body_set = set(body_terms)
    overlap = terms & body_set
    if not overlap:
        return 0.0
    # Term frequency is capped to avoid rewarding repetitive or keyword-stuffed files.
    frequency = sum(min(body_terms.count(term), 3) for term in overlap)
    coverage = len(overlap) / len(terms)
    heading_bonus = 0.35 * len(terms & heading_terms)
    phrase_bonus = 1.25 if len(query.strip()) >= 5 and query.casefold() in text.casefold() else 0.0
    return round(coverage * 3.0 + frequency * 0.12 + heading_bonus + phrase_bonus, 4)


def _intent_supported(query: str, text: str) -> bool:
    """Reject passages that match an entity but lack the requested answer type."""
    question = query.casefold()
    evidence = text.casefold()
    intent_markers = (
        (r"\\b(?:who\\s+owns|owner(?:ship)?|owned\\s+by)\\b",
         ("owner is", "owned by", "ownership belongs to")),
        (r"\\b(?:who\\s+founded|founder|founded\\s+by|created\\s+by)\\b",
         ("founder is", "founded by", "created by")),
        (r"\\b(?:when|launch\\s+date|release\\s+date|what\\s+year)\\b",
         ("launch date is", "launched in", "launched on", "released in", "released on")),
        (r"\\b(?:where|what\\s+country|what\\s+city|location)\\b",
         ("located in", "based in", "headquartered in", "address:", "city:", "country:")),
    )
    for pattern, markers in intent_markers:
        if re.search(pattern, question) and not any(marker in evidence for marker in markers):
            return False
    if re.search(r"\\b(?:when|launch\\s+date|release\\s+date|what\\s+year)\\b", question):
        if not re.search(r"\\b(?:19|20|21)\\d{2}\\b", evidence):
            return False
    if re.search(r"\\bhow\\s+many\\b", question):
        if not re.search(r"\\b\\d+\\b|\\b(one|two|three|four|five|six|seven|eight|nine|ten)\\b", evidence):
            return False
    if re.search(r"\\b(?:stand\\s+for|stands\\s+for|define|definition)\\b", question):
        if not any(marker in evidence for marker in (" means ", " stands for ", " is defined as ")):
            return False
    return True


def retrieve_passages(
    query: str,
    knowledge_dir: str | Path,
    *,
    top_k: int = _DEFAULT_TOP_K,
    max_chars: int = _DEFAULT_MAX_CHARS,
) -> list[dict[str, str | float]]:
    """Return the best matching local passages, capped by count and total chars."""
    clean_query = str(query or "").strip()
    if not clean_query:
        return []
    top_k = max(1, min(int(top_k), 5))
    max_chars = max(200, min(int(max_chars), 6000))
    try:
        root = Path(knowledge_dir).expanduser().resolve(strict=True)
    except (OSError, RuntimeError):
        return []
    if not root.is_dir():
        return []

    query_terms = _words(clean_query)
    ranked: list[Passage] = []
    for path in _iter_files(root):
        try:
            content = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        for heading, passage_text in _split_passages(content):
            if not _intent_supported(clean_query, passage_text):
                continue
            score = _score(query_terms, clean_query, heading, passage_text)
            if score > 0:
                ranked.append(Passage(
                    source=path.relative_to(root).as_posix(),
                    heading=heading,
                    text=passage_text,
                    score=score,
                ))

    ranked.sort(key=lambda item: (-item.score, item.source.casefold(), item.heading.casefold()))
    results: list[dict[str, str | float]] = []
    used_chars = 0
    for item in ranked:
        remaining = max_chars - used_chars
        if remaining <= 0 or len(results) >= top_k:
            break
        excerpt = item.text[:remaining].strip()
        if not excerpt:
            continue
        results.append({
            "source": item.source,
            "heading": item.heading,
            "text": excerpt,
            "score": item.score,
        })
        used_chars += len(excerpt)
    return results
