"""P5 tests: five validator checks, retry/fallback, and /chat integration."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.validator import parse_answer, split_sentences, validate
from config.prompts import LAST_UPDATED_PREFIX
from config.settings import get_settings
from pipeline import stage5_generate
from pipeline.artifacts import RetrievedChunk
from pipeline.stage4_retrieve import RetrievalResult

URL = "https://groww.in/mutual-funds/hdfc-equity-fund-direct-growth"
CONTEXT = [
    f"{URL}\nExpense Ratio: 0.74%\nExit Load: Nil",
]
ALLOWED = get_settings().allowed_urls


def _snapshot_day(slug: str = "hdfc-flexi-cap") -> str:
    """Use the built snapshot's crawl date so the suite survives a rebuild."""
    path = get_settings().raw_dir / f"{slug}.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    return str(payload["crawled_at"])[:10]


class FakeGroqClient:
    """Returns scripted raw responses without a network call."""

    def __init__(self, responses: list[str]) -> None:
        self.responses = list(responses)
        self.calls = 0

    def generate(self, system: str, user: str) -> str:
        self.calls += 1
        return self.responses.pop(0)

    def generate_with_retry(self, system: str, user: str, errors: list[str]) -> str:
        self.calls += 1
        return self.responses.pop(0)


def _retrieval() -> RetrievalResult:
    return RetrievalResult(
        scheme="flexi_cap",
        scheme_name="HDFC Flexi Cap Fund - Direct Plan Growth",
        fact_type="expense_ratio",
        chunks=[
            RetrievedChunk(
                chunk_id="fact://hdfc-flexi-cap#expense_ratio",
                text="Expense Ratio: 0.74%",
                source_url=URL,
                scheme_name="HDFC Flexi Cap Fund - Direct Plan Growth",
                score=1.0,
                page_role="flexi_cap",
                section_heading="Labeled Fact",
                fact_type="expense_ratio",
            )
        ],
    )


def _valid() -> str:
    return (
        "The expense ratio is 0.74%.\n"
        f"Source: {URL}\n{LAST_UPDATED_PREFIX} 2026-11-29"
    )


def test_valid_answer_passes_all_five_checks() -> None:
    ok, errors = validate(_valid(), CONTEXT, ALLOWED)
    assert ok, errors


def test_sentence_splitter_handles_decimals() -> None:
    sentences = split_sentences("The ratio is 0.74%. It is listed on Groww. OK.")
    assert len(sentences) == 3
    assert "0.74%" in sentences[0]


def test_rejects_four_sentences() -> None:
    raw = "One. Two. Three. Four.\n" + _valid().split("\n", 1)[1]
    ok, errors = validate(raw, CONTEXT, ALLOWED)
    assert not ok
    assert any("4 sentences" in error for error in errors)


def test_rejects_fabricated_url() -> None:
    raw = _valid().replace(URL, "https://example.com/fake")
    ok, errors = validate(raw, CONTEXT, ALLOWED)
    assert not ok
    assert any("allow-list" in error for error in errors)


def test_rejects_url_absent_from_context() -> None:
    other_allowed = next(url for url in ALLOWED if url != URL)
    raw = _valid().replace(URL, other_allowed)
    ok, errors = validate(raw, CONTEXT, ALLOWED)
    assert not ok
    assert any("retrieved context" in error for error in errors)


def test_rejects_missing_or_malformed_last_updated_line() -> None:
    raw = _valid().replace("2026-11-29", "29 Nov 2026")
    ok, errors = validate(raw, CONTEXT, ALLOWED)
    assert not ok
    assert any("Last updated" in error for error in errors)


def test_rejects_advice_phrasing() -> None:
    raw = "You should buy this fund.\n" + _valid().split("\n", 1)[1]
    ok, errors = validate(raw, CONTEXT, ALLOWED)
    assert not ok
    assert any("advice" in error for error in errors)


def test_rejects_fabricated_number() -> None:
    raw = _valid().replace("0.74%", "1.99%")
    ok, errors = validate(raw, CONTEXT, ALLOWED)
    assert not ok
    assert any("1.99" in error for error in errors)


def test_parse_answer_extracts_all_three_parts() -> None:
    parsed = parse_answer(_valid())
    assert parsed.body == "The expense ratio is 0.74%."
    assert parsed.citation == URL
    assert parsed.last_updated == "2026-11-29"


def test_generate_retries_once_then_accepts_valid_answer() -> None:
    bad = _valid().replace("0.74%", "9.99%")
    client = FakeGroqClient([bad, _valid()])
    result = stage5_generate.generate("Expense ratio?", _retrieval(), client=client)

    assert client.calls == 2
    assert result.type == "answer"
    assert result.citation.url == URL
    assert result.trace.stages["generation"]["attempts"] == 2
    assert result.trace.stages["generation"]["validation"] == "passed"
    ok, errors = validate(result.answer, [" ".join([URL, "Expense Ratio: 0.74%"])], ALLOWED)
    assert ok, errors


def test_generate_falls_back_after_two_invalid_responses() -> None:
    bad = _valid().replace("0.74%", "9.99%")
    client = FakeGroqClient([bad, bad])
    result = stage5_generate.generate("Expense ratio?", _retrieval(), client=client)

    assert client.calls == 2
    assert result.trace.stages["generation"]["validation"] == "fallback_template"
    assert "0.74%" in result.answer
    assert result.citation.url == URL
    assert result.answer.rstrip().endswith(_snapshot_day())
    ok, errors = validate(result.answer, [f"{URL}\nExpense Ratio: 0.74%"], ALLOWED)
    assert ok, errors
    assert result.trace.stages["generation"]["final_validation"] == "passed"


def test_deterministic_answer_includes_every_requested_fact(tmp_path: Path) -> None:
    base = get_settings()
    settings = base.model_copy(update={"artifacts_dir": str(tmp_path / "data")})
    source = next(item for item in settings.sources if item.role == "mid_cap")
    scheme_name = source.scheme_name

    settings.raw_dir.mkdir(parents=True)
    write_json = lambda path, payload: path.write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    write_json(
        settings.raw_dir / "hdfc-mid-cap.json",
        {
            "url": source.url,
            "scheme_name": scheme_name,
            "crawled_at": "2026-11-29T10:12:00+00:00",
        },
    )
    facts = [
        {
            "scheme_name": scheme_name,
            "fact_type": "nav",
            "value": "₹232.01",
            "source_url": source.url,
            "crawled_at": "2026-11-29",
        },
        {
            "scheme_name": scheme_name,
            "fact_type": "min_sip",
            "value": "₹100",
            "source_url": source.url,
            "crawled_at": "2026-11-29",
        },
    ]
    write_json(settings.facts_path, facts)

    retrieval = RetrievalResult(
        scheme="mid_cap",
        scheme_name=scheme_name,
        fact_type="nav",
        fact_types=["nav", "min_sip"],
        chunks=[
            RetrievedChunk(
                chunk_id="fact://hdfc-mid-cap#nav",
                text="Nav: ₹232.01",
                source_url=source.url,
                scheme_name=scheme_name,
                score=1.0,
                page_role="mid_cap",
                section_heading="Labeled Fact",
                fact_type="nav",
            ),
            RetrievedChunk(
                chunk_id="fact://hdfc-mid-cap#min_sip",
                text="Min Sip: ₹100",
                source_url=source.url,
                scheme_name=scheme_name,
                score=1.0,
                page_role="mid_cap",
                section_heading="Labeled Fact",
                fact_type="min_sip",
            ),
        ],
    )

    answer = stage5_generate.deterministic_answer(
        "NAV and minimum SIP of HDFC Mid Cap?", retrieval, settings
    )

    assert "₹232.01" in answer
    assert "₹100" in answer
    assert answer.count("Source: ") == 1
    assert answer.rstrip().endswith("2026-11-29")
    assert len(split_sentences(answer.split("\n", 1)[0])) == 2
    ok, errors = validate(answer, [f"{source.url}\nNav: ₹232.01\nMin Sip: ₹100"], ALLOWED)
    assert ok, errors

    # A single-fact model answer must not satisfy a multi-fact question.
    partial = (
        f"The NAV of {scheme_name} is ₹232.01.\n"
        f"Source: {source.url}\n{LAST_UPDATED_PREFIX} 2026-11-29"
    )
    client = FakeGroqClient([partial, partial])
    result = stage5_generate.generate(
        "NAV and minimum SIP of HDFC Mid Cap?",
        retrieval,
        settings=settings,
        client=client,
    )
    assert client.calls == 2
    assert result.trace.stages["generation"]["validation"] == "fallback_template"
    assert "₹232.01" in result.answer
    assert "₹100" in result.answer


def test_fund_manager_template_pluralizes_multiple_names() -> None:
    sentence = stage5_generate._fact_sentence(
        "HDFC Mid Cap Fund - Direct Growth",
        "fund_manager",
        "Chirag Setalvad and Dhruv Muchhal",
    )

    assert sentence == (
        "The fund managers of HDFC Mid Cap Fund - Direct Growth are "
        "Chirag Setalvad and Dhruv Muchhal as listed on Groww."
    )


def test_generate_handles_missing_groq_key_without_network(monkeypatch: pytest.MonkeyPatch) -> None:
    class NoKeyClient:
        def generate(self, system: str, user: str) -> str:
            from config.settings import ConfigurationError

            raise ConfigurationError("GROQ_API_KEY is missing")

        def generate_with_retry(self, system: str, user: str, errors: list[str]) -> str:
            raise AssertionError("no retry without a key")

    result = stage5_generate.generate(
        "Expense ratio?", _retrieval(), client=NoKeyClient()  # type: ignore[arg-type]
    )
    assert result.type == "answer"
    assert result.trace.stages["generation"]["validation"] == "fallback_template"


def test_chat_endpoint_returns_cited_answer() -> None:
    from app.main import app

    client = TestClient(app)
    response = client.post(
        "/api/v1/chat", json={"question": "What is the expense ratio of HDFC Flexi Cap?"}
    )
    assert response.status_code == 200
    payload: dict[str, Any] = response.json()
    assert payload["type"] == "answer"
    assert payload["citation"]["url"] in ALLOWED
    assert payload["answer"].rstrip().endswith(_snapshot_day())
    assert set(payload["trace"]["stages"]) == {
        "loading",
        "chunking",
        "embedding",
        "retrieval",
        "generation",
    }
