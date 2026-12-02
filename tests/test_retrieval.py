"""P4 tests: router slots, metadata filters, fact-first retrieval, recall@5."""

from __future__ import annotations

import json
import zlib
from pathlib import Path
from typing import Any

import pytest

from app.router import SCHEME_NAMES, parse_query
from config.settings import Settings, get_settings
from pipeline import stage3_embed, stage4_retrieve
from pipeline.artifacts import write_json, write_jsonl


class FakeEmbedder:
    def __init__(self, dim: int) -> None:
        self.dim = dim

    def encode(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vector = [0.0] * self.dim
            for token in "".join(ch.lower() if ch.isalnum() else " " for ch in text).split():
                vector[zlib.crc32(token.encode("utf-8")) % self.dim] += 1.0
            norm = sum(value * value for value in vector) ** 0.5 or 1.0
            vectors.append([value / norm for value in vector])
        return vectors


def _settings(tmp_path: Path) -> Settings:
    base = get_settings()
    data_dir = tmp_path / "data"
    return base.model_copy(
        update={
            "artifacts_dir": str(data_dir),
            "chroma_path": str(data_dir / "chroma"),
            "embedding_model": "fake/router-model",
            "similarity_threshold": 0.9,
        }
    )


def _seed_corpus(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    settings = _settings(tmp_path)
    monkeypatch.setattr(
        stage3_embed,
        "get_embedder",
        lambda current=None: FakeEmbedder(current.embedding_dim if current else 384),
    )

    chunks: list[dict[str, Any]] = []
    for role, scheme_name in SCHEME_NAMES.items():
        if role == "amc_overview":
            continue
        chunks.append(
            {
                "chunk_id": f"{role}#prose#0",
                "source_url": f"https://groww.in/mutual-funds/{role}",
                "page_role": role,
                "scheme_name": scheme_name,
                "section_heading": "Fund Details",
                "fact_type": None,
                "text": f"{scheme_name} fund details and objective facts.",
                "token_count": 10,
                "crawled_at": "2026-11-29T10:12:00+00:00",
            }
        )
        write_json(
            settings.raw_dir / f"{role}.json",
            {
                "slug": role,
                "role": role,
                "scheme_name": scheme_name,
                "url": f"https://groww.in/mutual-funds/{role}",
                "crawled_at": "2026-11-29T10:12:00+00:00",
                "facts": {
                    "expense_ratio": "0.75%",
                    "nav": "₹232.01",
                    "exit_load": "Nil",
                    "min_sip": "₹500",
                    "lock_in": "3 years",
                    "riskometer": "Very High",
                    "benchmark": "NIFTY 500 Total Return Index",
                    "aum": "₹1,000 Cr",
                    "fund_manager": "Test Manager",
                    "return_summary": "6.9% over 1 year, 16.9% over 3 years and 18.8% over 5 years",
                    "return_3y": "16.9%",
                    "return_5y": "18.8%",
                    "sip_return_3y": "12.0%",
                    "category_return_3y": "12.8%",
                    "rank_3y": "7 out of 56",
                    "portfolio_turnover": "29%",
                },
            },
        )
    write_jsonl(settings.chunks_path, chunks)
    stage3_embed.run(settings)
    return settings


def test_parse_query_resolves_slots_and_ambiguity() -> None:
    resolved = parse_query("What is the expense ratio of HDFC Flexi Cap?")
    assert resolved.scheme == "flexi_cap"
    assert resolved.fact_type == "expense_ratio"
    assert resolved.ambiguous is False

    elss = parse_query("ELSS lock-in period?")
    assert elss.scheme == "elss"
    assert elss.fact_type == "lock_in"

    nav = parse_query("NAV of HDFC Mid Cap?")
    assert nav.scheme == "mid_cap"
    assert nav.fact_type == "nav"
    assert nav.fact_types == ("nav",)

    combined = parse_query("NAV and minimum SIP of HDFC Mid Cap?")
    assert combined.scheme == "mid_cap"
    assert combined.fact_type == "nav"  # primary slot stays stable
    assert combined.fact_types == ("nav", "min_sip")

    three_year = parse_query("What is the 3Y return of HDFC Flexi Cap?")
    assert three_year.scheme == "flexi_cap"
    assert three_year.fact_types == ("return_3y",)

    five_year = parse_query("What is the 5 year return of HDFC Mid Cap?")
    assert five_year.fact_types == ("return_5y",)

    summary = parse_query("What are the returns of HDFC Flexi Cap?")
    assert summary.fact_types == ("return_summary",)

    sip = parse_query("What is the 3Y SIP return of HDFC Large Cap?")
    assert sip.fact_types == ("sip_return_3y",)

    category = parse_query("What is the category average 3Y return of HDFC ELSS?")
    assert category.fact_types == ("category_return_3y",)

    rank = parse_query("What is the 3Y category rank of HDFC Flexi Cap?")
    assert rank.fact_types == ("rank_3y",)

    valuation = parse_query("What is the P/E ratio of HDFC Flexi Cap?")
    assert valuation.fact_types == ("pe_ratio",)

    for question in (
        "Fund manager of HDFC Mid Cap?",
        "Fund managers of HDFC Mid Cap?",
        "Who manages HDFC Mid Cap?",
        "Who is the manager of HDFC Mid Cap?",
    ):
        plan = parse_query(question)
        assert plan.scheme == "mid_cap"
        assert plan.fact_type == "fund_manager"

    ambiguous = parse_query("Compare large cap and mid cap exit load")
    assert ambiguous.ambiguous is True
    assert len(ambiguous.candidates) == 2


def test_build_filter_combines_scheme_and_fact() -> None:
    settings = get_settings()
    assert stage4_retrieve.build_filter("elss", "lock_in", settings) == {
        "$and": [
            {"scheme_name": {"$eq": SCHEME_NAMES["elss"]}},
            {"fact_type": {"$eq": "lock_in"}},
        ]
    }
    assert stage4_retrieve.build_filter(None, None, settings) is None


def test_search_prepends_labeled_fact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _seed_corpus(tmp_path, monkeypatch)

    result = stage4_retrieve.search(
        "Expense ratio of HDFC Flexi Cap?", settings=settings
    )

    assert result.ambiguous is False
    assert result.coverage_gap is False
    assert result.chunks
    assert result.chunks[0].chunk_id.startswith("fact://hdfc-flexi-cap#expense_ratio")
    assert result.chunks[0].text == "Expense Ratio: 0.75%"
    assert result.chunks[0].source_url == "https://groww.in/mutual-funds/flexi_cap"


def test_search_prepends_nav_fact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _seed_corpus(tmp_path, monkeypatch)

    result = stage4_retrieve.search("NAV of HDFC Mid Cap?", settings=settings)

    assert result.fact_types == ["nav"]
    assert result.chunks[0].chunk_id.startswith("fact://hdfc-mid-cap#nav")
    assert result.chunks[0].text == "Nav: ₹232.01"


def test_search_prepends_all_requested_facts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _seed_corpus(tmp_path, monkeypatch)

    result = stage4_retrieve.search(
        "NAV and minimum SIP of HDFC Mid Cap?", settings=settings
    )

    assert result.fact_types == ["nav", "min_sip"]
    hits = {chunk.fact_type: chunk for chunk in result.chunks if chunk.chunk_id.startswith("fact://")}
    assert hits["nav"].text == "Nav: ₹232.01"
    assert hits["min_sip"].text == "Min Sip: ₹500"
    assert result.chunks[:2] == [hits["nav"], hits["min_sip"]]


def test_search_prepends_period_return_fact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _seed_corpus(tmp_path, monkeypatch)

    result = stage4_retrieve.search(
        "What is the 3Y return of HDFC Flexi Cap?", settings=settings
    )

    assert result.fact_types == ["return_3y"]
    assert result.coverage_gap is False
    assert result.chunks[0].chunk_id.startswith("fact://hdfc-flexi-cap#return_3y")
    assert result.chunks[0].text == "Return 3Y: 16.9%"


def test_search_prepends_return_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _seed_corpus(tmp_path, monkeypatch)

    result = stage4_retrieve.search(
        "What are the returns of HDFC Flexi Cap?", settings=settings
    )

    assert result.fact_types == ["return_summary"]
    assert result.chunks[0].chunk_id.startswith("fact://hdfc-flexi-cap#return_summary")


def test_search_treats_missing_valuation_ratio_as_coverage_gap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _seed_corpus(tmp_path, monkeypatch)

    result = stage4_retrieve.search(
        "What is the P/E ratio of HDFC Flexi Cap?", settings=settings
    )

    assert result.fact_types == ["pe_ratio"]
    assert result.coverage_gap is True
    assert result.chunks == []


def test_recall_at_five_on_labeled_subset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _seed_corpus(tmp_path, monkeypatch)
    fact_types = ("expense_ratio", "exit_load", "min_sip")
    queries = [
        (scheme, fact, f"What is the {fact.replace('_', ' ')} of {name}?")
        for scheme, name in SCHEME_NAMES.items()
        if scheme != "amc_overview"
        for fact in fact_types
    ]

    hits = 0
    for scheme, fact_type, question in queries:
        result = stage4_retrieve.search(question, settings=settings)
        if any(
            chunk.fact_type == fact_type and chunk.scheme_name == SCHEME_NAMES[scheme]
            for chunk in result.chunks[:5]
        ):
            hits += 1

    assert len(queries) == 12
    assert hits / len(queries) >= 0.85


def test_facts_missing_does_not_break_vector_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _seed_corpus(tmp_path, monkeypatch)
    settings.facts_path.unlink()

    result = stage4_retrieve.search("Fund details of HDFC ELSS?", settings=settings)

    assert result.coverage_gap is False
    assert result.chunks
    assert all(not chunk.chunk_id.startswith("fact://") for chunk in result.chunks)
