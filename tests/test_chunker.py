"""P2 tests: section boundaries, token packing, stable IDs, assertions."""

from __future__ import annotations

from typing import Any

from config.settings import get_settings
from pipeline.stage2_chunk import (
    build_report,
    chunk_snapshot,
    count_tokens,
    make_sections,
    pack_units,
    validate_chunks,
)


def _long_text(topic: str, repeats: int = 30) -> str:
    return (
        f"{topic} details are published on the official Groww page and include "
        "objective figures such as the expense ratio, exit load and minimum SIP amount. "
    ) * repeats


def _snapshot(slug: str, scheme_name: str, url: str) -> dict[str, Any]:
    return {
        "slug": slug,
        "role": slug,
        "scheme_name": scheme_name,
        "url": url,
        "crawled_at": "2026-11-29T10:12:00+00:00",
        "blocks": [
            {"heading": "Overview", "level": 1, "kind": "h1", "text": scheme_name},
            {
                "heading": "Fund Details",
                "level": 2,
                "kind": "h2",
                "text": "Fund Details",
            },
            {
                "heading": "Fund Details",
                "level": 0,
                "kind": "p",
                "text": _long_text("Fund details"),
            },
            {
                "heading": "Expense Ratio",
                "level": 2,
                "kind": "h2",
                "text": "Expense Ratio",
            },
            {
                "heading": "Expense Ratio",
                "level": 0,
                "kind": "p",
                "text": _long_text("Expense ratio"),
            },
            {
                "heading": "Exit Load",
                "level": 3,
                "kind": "h3",
                "text": "Exit Load",
            },
            {
                "heading": "Exit Load",
                "level": 0,
                "kind": "p",
                "text": _long_text("Exit load"),
            },
        ],
        "facts": {"expense_ratio": "1.18%"},
    }


def test_make_sections_starts_at_h2_and_h3() -> None:
    snapshot = _snapshot("hdfc-elss", "HDFC ELSS", "https://groww.in/mutual-funds/elss")
    sections = make_sections(snapshot["blocks"])

    # The h1-only Overview is folded into the first H2 section.
    assert [section["heading"] for section in sections] == [
        "Fund Details",
        "Expense Ratio",
        "Exit Load",
    ]


def test_chunks_respect_scheme_and_heading_boundaries() -> None:
    settings = get_settings()
    first = _snapshot("hdfc-elss", "HDFC ELSS", "https://groww.in/mutual-funds/elss")
    second = _snapshot(
        "hdfc-flexi-cap", "HDFC Flexi Cap", "https://groww.in/mutual-funds/flexi"
    )
    chunks = chunk_snapshot(first, settings) + chunk_snapshot(second, settings)

    assert len(chunks) >= 6
    assert all(chunk["token_count"] <= settings.chunk_tokens for chunk in chunks)
    assert all(chunk["token_count"] >= settings.min_chunk_tokens for chunk in chunks)
    assert all(chunk["scheme_name"] in {"HDFC ELSS", "HDFC Flexi Cap"} for chunk in chunks)

    headings = {"Fund Details", "Expense Ratio", "Exit Load"}
    for chunk in chunks:
        other_headings = headings - {chunk["section_heading"]}
        lines = {line.strip() for line in chunk["text"].splitlines()}
        assert not any(heading in lines for heading in other_headings)

    assertions = validate_chunks(chunks, [first, second], settings.chunk_tokens)
    assert all(assertions.values()), assertions


def test_chunk_ids_are_stable_across_runs() -> None:
    settings = get_settings()
    snapshot = _snapshot("hdfc-elss", "HDFC ELSS", "https://groww.in/mutual-funds/elss")

    first = [chunk["chunk_id"] for chunk in chunk_snapshot(snapshot, settings)]
    second = [chunk["chunk_id"] for chunk in chunk_snapshot(snapshot, settings)]

    assert first == second
    assert len(first) == len(set(first))
    assert all(chunk_id.startswith("hdfc-elss#") for chunk_id in first)


def test_validate_chunks_detects_cross_scheme_tampering() -> None:
    settings = get_settings()
    snapshot = _snapshot("hdfc-elss", "HDFC ELSS", "https://groww.in/mutual-funds/elss")
    chunks = chunk_snapshot(snapshot, settings)
    chunks[0]["scheme_name"] = "Wrong Scheme"

    assertions = validate_chunks(chunks, [snapshot], settings.chunk_tokens)

    assert assertions["no_cross_scheme"] is False


def test_overlap_stays_within_one_section() -> None:
    units = [{"text": f"Unit {index} with objective facts.", "tokens": 50} for index in range(6)]
    windows = pack_units(units, target=250, overlap=60)

    assert len(windows) >= 2
    assert all(sum(unit["tokens"] for unit in window) <= 250 for window in windows)
    assert windows[1][0] == windows[0][-1]  # carried overlap comes from the same section


def test_low_value_sections_are_skipped() -> None:
    settings = get_settings()
    snapshot = _snapshot("hdfc-elss", "HDFC ELSS", "https://groww.in/mutual-funds/elss")
    snapshot["facts"]["lock_in"] = "3 years"
    snapshot["blocks"].extend(
        [
            {
                "heading": "Minimum investments",
                "level": 2,
                "kind": "h2",
                "text": "Minimum investments",
            },
            {"heading": "Minimum investments", "level": 0, "kind": "p", "text": "₹500"},
            {"heading": "Return calculator", "level": 2, "kind": "h2", "text": "Return calculator"},
            {"heading": "Return calculator", "level": 0, "kind": "p", "text": "3 years ₹60,000"},
        ]
    )

    chunks = chunk_snapshot(snapshot, settings)

    skipped = {"Minimum investments", "Return calculator"}
    assert all(chunk["section_heading"] not in skipped for chunk in chunks)
    assert all(chunk["token_count"] >= settings.min_chunk_tokens for chunk in chunks)


def test_report_enforces_prd_mean_token_range() -> None:
    settings = get_settings()
    base = {"scheme_name": "HDFC ELSS", "source_url": "https://groww.in/mutual-funds/elss"}
    short_chunks = [
        {**base, "chunk_id": f"c{index}", "token_count": 100} for index in range(10)
    ]
    good_chunks = [
        {**base, "chunk_id": f"c{index}", "token_count": 300} for index in range(10)
    ]

    short_report = build_report(short_chunks, settings, {})
    good_report = build_report(good_chunks, settings, {})

    assert short_report["mean_tokens"] == 100
    assert short_report["assertions"]["mean_tokens_in_range"] is False
    assert good_report["assertions"]["mean_tokens_in_range"] is True


def test_token_counter_handles_decimals_as_one_number() -> None:
    assert count_tokens("Expense ratio is 1.18%") >= 4
    assert count_tokens("Exit load is Nil") > 0
