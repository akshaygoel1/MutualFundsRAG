"""Rule-based query understanding for scheme and fact slots (P4)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class QueryPlan:
    scheme: str | None
    fact_type: str | None
    ambiguous: bool = False
    candidates: list[str] = field(default_factory=list)
    # All fact slots found in one question; ``fact_type`` stays the primary one
    # for the existing artifact/trace contracts.
    fact_types: tuple[str, ...] = ()


SCHEME_NAMES: dict[str, str] = {
    "large_cap": "HDFC Large Cap Fund - Direct Growth",
    "flexi_cap": "HDFC Flexi Cap Fund - Direct Plan Growth",
    "elss": "HDFC ELSS Tax Saver Fund - Direct Plan Growth",
    "mid_cap": "HDFC Mid Cap Fund - Direct Growth",
    "amc_overview": "HDFC Mutual Fund",
}

SCHEME_ALIASES: dict[str, str] = {
    "hdfc large cap": "large_cap",
    "large cap": "large_cap",
    "large-cap": "large_cap",
    "largecap": "large_cap",
    "hdfc flexi cap": "flexi_cap",
    "flexi cap": "flexi_cap",
    "flexi-cap": "flexi_cap",
    "flexicap": "flexi_cap",
    "flexi": "flexi_cap",
    "hdfc equity": "flexi_cap",
    "hdfc elss": "elss",
    "elss": "elss",
    "tax saver": "elss",
    "tax-saver": "elss",
    "tax saver fund": "elss",
    "hdfc mid cap": "mid_cap",
    "mid cap": "mid_cap",
    "mid-cap": "mid_cap",
    "midcap": "mid_cap",
    "hdfc mutual fund": "amc_overview",
    "hdfc mf": "amc_overview",
    "amc overview": "amc_overview",
    "fund house": "amc_overview",
}

FACT_PATTERNS: dict[str, re.Pattern[str]] = {
    "expense_ratio": re.compile(
        r"\b(expense\s*ratio|ter|expense|fees?)\b", re.IGNORECASE
    ),
    "nav": re.compile(r"\b(nav|net\s+asset\s+value)\b", re.IGNORECASE),
    "exit_load": re.compile(r"\b(exit\s*load|redemption\s*charge)\b", re.IGNORECASE),
    "min_sip": re.compile(
        r"\b(min(?:imum)?\s*(?:sip|investment)|sip\s*amount|sip\s*minimum)\b",
        re.IGNORECASE,
    ),
    "lock_in": re.compile(
        r"\b(lock[\s-]?in|statutory\s+lock|3\s*year\s*lock)\b", re.IGNORECASE
    ),
    "riskometer": re.compile(r"\b(riskometer|risk\s*level|risk\s*profile)\b", re.IGNORECASE),
    "benchmark": re.compile(r"\bbenchmark\b", re.IGNORECASE),
    "aum": re.compile(
        r"\b(aum|fund\s*size|assets\s+under\s+management)\b", re.IGNORECASE
    ),
    "fund_manager": re.compile(
        r"\b(fund\s*managers?|managed\s*by|fund\s*management|who\s+manages?|manager)\b",
        re.IGNORECASE,
    ),
    "statement_download": re.compile(
        r"\b(statement|account\s*statement|download\s*statement)\b", re.IGNORECASE
    ),
}


def _detect_schemes(question: str) -> list[tuple[str, str]]:
    lowered = question.lower()
    matches: list[tuple[str, str]] = []
    for alias, scheme in SCHEME_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", lowered):
            matches.append((alias, scheme))
    if not matches:
        return []

    # Prefer the longest alias so "hdfc elss" beats a bare "elss", then dedupe.
    # Keep the most specific alias per scheme, then compare distinct schemes.
    best_by_scheme: dict[str, int] = {}
    for alias, scheme in matches:
        best_by_scheme[scheme] = max(best_by_scheme.get(scheme, 0), len(alias))
    return [
        (alias, scheme)
        for alias, scheme in sorted(matches, key=lambda item: len(item[0]), reverse=True)
        if len(alias) == best_by_scheme[scheme]
    ]


def _detect_facts(question: str) -> list[str]:
    """Return every requested fact slot, in the order defined by FACT_PATTERNS."""
    return [
        fact_type
        for fact_type, pattern in FACT_PATTERNS.items()
        if pattern.search(question)
    ]


def _detect_fact(question: str) -> str | None:
    facts = _detect_facts(question)
    return facts[0] if facts else None


def parse_query(question: str) -> QueryPlan:
    """Resolve scheme/fact slots; flag ambiguity instead of guessing."""
    matches = _detect_schemes(question)
    schemes: list[str] = []
    for _, scheme in matches:
        if scheme not in schemes:
            schemes.append(scheme)

    facts = tuple(_detect_facts(question))
    primary = facts[0] if facts else None

    if len(schemes) > 1:
        candidates = [SCHEME_NAMES[scheme] for scheme in schemes]
        return QueryPlan(
            scheme=None,
            fact_type=primary,
            ambiguous=True,
            candidates=candidates,
            fact_types=facts,
        )

    return QueryPlan(
        scheme=schemes[0] if schemes else None,
        fact_type=primary,
        fact_types=facts,
    )
