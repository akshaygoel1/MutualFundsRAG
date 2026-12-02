"""Stage 2 — Chunking (Phase P2).

Heading-aware recursive splitting: split on H2/H3 sections, pack paragraph/list
units to a token budget with within-section overlap, and attach stable metadata.
No chunk may span two schemes or two section headings.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from config.settings import Settings, get_settings
from pipeline.artifacts import Chunk, slugify, write_json, write_jsonl

TOKEN_RE = re.compile(r"\w+|[^\w\s]")
SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")

FACT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "expense_ratio": ("expense ratio", "ter"),
    "nav": ("nav", "net asset value"),
    "exit_load": ("exit load",),
    "min_sip": ("min. for sip", "minimum sip", "sip amount"),
    "lock_in": ("lock-in", "lock in"),
    "riskometer": ("riskometer", "risk level", "very high risk", "high risk"),
    "benchmark": ("benchmark",),
    "aum": ("fund size", "aum", "assets under management"),
    "fund_manager": ("fund manager", "fund managers", "managed by", "who manages"),
    "base_expense_ratio": ("base expense ratio", "base ter"),
    "min_investment": ("minimum investment", "minimum lumpsum", "lumpsum"),
    "min_withdrawal": ("minimum withdrawal", "withdrawal amount"),
    "launch_date": ("launch date", "date of launch", "inception date"),
    "groww_rating": ("groww rating", "fund rating"),
    "stamp_duty": ("stamp duty",),
    "holding_count": ("holdings (", "number of holdings"),
    "nav_date": ("nav date", "nav as of"),
    "objective": ("investment objective", "scheme seeks"),
    "return_summary": ("fund returns", "returns and rankings", "annualised returns"),
    "sip_return_1y": ("sip return", "1y"),
    "sip_return_3y": ("sip return", "3y"),
    "sip_return_5y": ("sip return", "5y"),
    "category_return_1y": ("category average", "1y"),
    "category_return_3y": ("category average", "3y"),
    "category_return_5y": ("category average", "5y"),
    "rank_1y": ("rank (", "1y"),
    "rank_3y": ("rank (", "3y"),
    "rank_5y": ("rank (", "5y"),
    "return_1y": ("1y",),
    "return_3y": ("3y",),
    "return_5y": ("5y",),
    "return_10y": ("10y",),
    "portfolio_turnover": ("portfolio turnover", "turnover ratio"),
    "alpha": ("alpha",),
    "beta": ("beta",),
    "sharpe_ratio": ("sharpe",),
    "sortino_ratio": ("sortino",),
    "information_ratio": ("information ratio",),
    "standard_deviation": ("standard deviation", "volatility"),
}


def count_tokens(text: str) -> int:
    """Deterministic lightweight token count (word/piece + punctuation)."""
    return len(TOKEN_RE.findall(text))


def _split_long_text(text: str, target: int) -> list[str]:
    """Split a text block into units no larger than the token budget."""
    units: list[str] = []
    for sentence in SENTENCE_RE.split(text.strip()):
        sentence = sentence.strip()
        if not sentence:
            continue
        if count_tokens(sentence) <= target:
            units.append(sentence)
            continue
        words = sentence.split()
        current: list[str] = []
        for word in words:
            candidate = current + [word]
            if current and count_tokens(" ".join(candidate)) > target:
                units.append(" ".join(current))
                current = [word]
            else:
                current = candidate
        if current:
            units.append(" ".join(current))
    return units


def make_sections(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Start a new section at every H2/H3 block; blocks before that are Overview."""
    sections: list[dict[str, Any]] = []
    current: dict[str, Any] = {"heading": "Overview", "blocks": []}

    for block in blocks:
        level = int(block.get("level") or 0)
        if level in (2, 3):
            if current["blocks"]:
                sections.append(current)
            current = {"heading": block.get("text", "Overview"), "blocks": [block]}
        else:
            current["blocks"].append(block)

    if current["blocks"]:
        sections.append(current)

    # An h1-only Overview carries no facts; fold it into the first real section
    # instead of emitting a 2-token orphan chunk.
    if len(sections) > 1 and sections[0]["heading"] == "Overview":
        overview_text = " ".join(block.get("text", "") for block in sections[0]["blocks"])
        if count_tokens(overview_text) < 80:
            sections[1]["blocks"] = sections[0]["blocks"] + sections[1]["blocks"]
            sections.pop(0)

    return sections


def pack_units(
    units: list[dict[str, Any]], target: int, overlap: int
) -> list[list[dict[str, Any]]]:
    """Greedily pack units into windows; carry a small overlap within a section."""
    windows: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    current_tokens = 0

    for unit in units:
        size = unit["tokens"]
        if current and current_tokens + size > target:
            windows.append(current)
            tail: list[dict[str, Any]] = []
            tail_tokens = 0
            for previous in reversed(current):
                if tail_tokens + previous["tokens"] > overlap:
                    break
                tail.insert(0, previous)
                tail_tokens += previous["tokens"]
            current = tail
            current_tokens = tail_tokens
            # A near-budget unit cannot share a window with carried overlap.
            if current_tokens + size > target:
                current = []
                current_tokens = 0
        current.append(unit)
        current_tokens += size

    if current:
        windows.append(current)

    # Merge an orphaned trailing fragment into the previous window only when
    # the result still fits the token budget.
    if len(windows) > 1 and sum(u["tokens"] for u in windows[-1]) < 80:
        previous_size = sum(u["tokens"] for u in windows[-2])
        trailing_size = sum(u["tokens"] for u in windows[-1])
        if previous_size + trailing_size <= target:
            windows[-2].extend(windows[-1])
            windows.pop()

    return windows


def _section_has_fact_value(
    heading: str, text: str, snapshot_facts: dict[str, str]
) -> bool:
    """True only when a fact's VALUE appears alongside its LABEL."""
    haystack = f"{heading} {text}".lower()
    for fact_type, value in snapshot_facts.items():
        cleaned = str(value).strip()
        if len(cleaned) < 2 or cleaned.lower() not in text.lower():
            continue
        keywords = FACT_KEYWORDS.get(fact_type, (fact_type,))
        if any(keyword in haystack for keyword in keywords):
            return True
    return False


def infer_fact_type(
    heading: str, unit_texts: list[str], snapshot_facts: dict[str, str]
) -> str | None:
    haystack = (heading + " " + " ".join(unit_texts[:5])).lower()
    for fact_type, keywords in FACT_KEYWORDS.items():
        if any(keyword in haystack for keyword in keywords):
            return fact_type
    for fact_type in snapshot_facts:
        if fact_type in haystack:
            return fact_type
    return None


def chunk_snapshot(snapshot: dict[str, Any], settings: Settings) -> list[dict[str, Any]]:
    """Chunk one raw snapshot into metadata-rich chunk records."""
    sections = make_sections(snapshot.get("blocks", []))
    chunks: list[dict[str, Any]] = []

    for section in sections:
        units: list[dict[str, Any]] = []
        for block in section["blocks"]:
            for text in _split_long_text(block.get("text", ""), settings.chunk_tokens):
                if text:
                    units.append({"text": text, "tokens": count_tokens(text)})
        if not units:
            continue

        unit_texts = [unit["text"] for unit in units]
        fact_type = infer_fact_type(
            section["heading"], unit_texts, snapshot.get("facts", {})
        )
        section_text = " ".join(unit_texts).lower()
        snapshot_facts = snapshot.get("facts", {})
        if count_tokens(section_text) < settings.min_section_tokens and not _section_has_fact_value(
            section["heading"], section_text, snapshot_facts
        ):
            # Skip bare headings, navigation lists and glossary fragments.
            # Labeled fact VALUES are still kept even in a short section.
            continue

        windows = pack_units(units, settings.chunk_tokens, settings.chunk_overlap)

        for index, window in enumerate(windows):
            text = "\n".join(unit["text"] for unit in window)
            if count_tokens(text) < settings.min_chunk_tokens:
                continue
            chunks.append(
                Chunk(
                    chunk_id=(
                        f"{snapshot['slug']}#{slugify(section['heading'])}#{index}"
                    ),
                    source_url=snapshot["url"],
                    page_role=snapshot["role"],
                    scheme_name=snapshot["scheme_name"],
                    section_heading=section["heading"],
                    fact_type=fact_type,
                    text=text,
                    token_count=count_tokens(text),
                    crawled_at=snapshot["crawled_at"],
                ).model_dump()
            )

    return chunks


def validate_chunks(
    chunks: list[dict[str, Any]],
    snapshots: list[dict[str, Any]],
    budget: int,
    min_tokens: int = 80,
) -> dict[str, Any]:
    """Run the boundary and budget assertions required by FR-2."""
    scheme_by_url = {snapshot["url"]: snapshot["scheme_name"] for snapshot in snapshots}
    headings_by_url = {
        snapshot["url"]: [
            block["text"]
            for block in snapshot.get("blocks", [])
            if int(block.get("level") or 0) in (2, 3)
        ]
        for snapshot in snapshots
    }

    no_cross_scheme = all(
        chunk["scheme_name"] == scheme_by_url.get(chunk["source_url"])
        for chunk in chunks
    )
    no_cross_heading = True
    for chunk in chunks:
        own_heading = chunk["section_heading"].lower()
        chunk_lines = {line.strip().lower() for line in chunk["text"].splitlines()}
        for heading in headings_by_url.get(chunk["source_url"], []):
            if heading.lower() == own_heading:
                continue
            # A heading counts only as a standalone line, not as words in prose.
            if len(heading) > 10 and heading.lower() in chunk_lines:
                no_cross_heading = False
                break

    identifiers = [chunk["chunk_id"] for chunk in chunks]
    unique_ids = len(identifiers) == len(set(identifiers))
    within_budget = all(0 < chunk["token_count"] <= budget for chunk in chunks)
    above_minimum = all(chunk["token_count"] >= min_tokens for chunk in chunks)

    return {
        "no_cross_scheme": no_cross_scheme,
        "no_cross_heading": no_cross_heading,
        "unique_chunk_ids": unique_ids,
        "within_token_budget": within_budget,
        "above_minimum_tokens": above_minimum,
    }


def build_report(
    chunks: list[dict[str, Any]],
    settings: Settings,
    assertions: dict[str, Any],
) -> dict[str, Any]:
    """Build the P2 report and fold the PRD mean-token exit check into it."""
    token_counts = [chunk["token_count"] for chunk in chunks]
    mean_tokens = round(sum(token_counts) / len(token_counts), 1) if token_counts else 0
    checks = dict(assertions)
    checks["mean_tokens_in_range"] = (
        settings.min_mean_tokens <= mean_tokens <= settings.max_mean_tokens
    )
    return {
        "total_chunks": len(chunks),
        "counts_by_scheme": dict(Counter(chunk["scheme_name"] for chunk in chunks)),
        "min_tokens": min(token_counts) if token_counts else 0,
        "mean_tokens": mean_tokens,
        "max_tokens": max(token_counts) if token_counts else 0,
        "tokenizer": "regex word/piece + punctuation (deterministic, no MiniLM download)",
        "chunk_tokens": settings.chunk_tokens,
        "chunk_overlap": settings.chunk_overlap,
        "min_section_tokens": settings.min_section_tokens,
        "min_chunk_tokens": settings.min_chunk_tokens,
        "mean_token_range": [settings.min_mean_tokens, settings.max_mean_tokens],
        "assertions": checks,
    }


def run(settings: Settings | None = None) -> list[dict[str, Any]]:
    """Read all raw snapshots, write chunks.jsonl and chunk_report.json."""
    settings = settings or get_settings()
    snapshot_files = sorted(settings.raw_dir.glob("*.json"))
    if not snapshot_files:
        raise FileNotFoundError(
            "[P2/chunking] no raw snapshots found — run 'python -m pipeline load' first"
        )

    snapshots: list[dict[str, Any]] = []
    for path in snapshot_files:
        snapshots.append(json.loads(path.read_text(encoding="utf-8")))

    chunks: list[dict[str, Any]] = []
    for snapshot in snapshots:
        produced = chunk_snapshot(snapshot, settings)
        chunks.extend(produced)
        print(f"[P2/chunking] {snapshot['slug']}: {len(produced)} chunks")

    assertions = validate_chunks(
        chunks, snapshots, settings.chunk_tokens, settings.min_chunk_tokens
    )
    report = build_report(chunks, settings, assertions)
    failures = [name for name, passed in report["assertions"].items() if not passed]
    if failures:
        raise ValueError(f"[P2/chunking] exit assertions failed: {failures}")

    write_jsonl(settings.chunks_path, chunks)

    report_path = settings.chunk_report_path
    write_json(report_path, report)

    print(
        f"[P2/chunking] done — {len(chunks)} chunks, "
        f"mean {report['mean_tokens']} tokens, report at {report_path}"
    )
    return chunks
