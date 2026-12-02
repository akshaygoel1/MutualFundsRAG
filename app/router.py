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

RETURN_WORD = r"(?:returns?|cagr|annuali[sz]ed|performance)"
RETURN_PERIODS = (
    "1d",
    "1w",
    "1m",
    "3m",
    "6m",
    "9m",
    "1y",
    "2y",
    "3y",
    "4y",
    "5y",
    "7y",
    "10y",
    "all",
)
SIP_RETURN_PERIODS = ("3m", "6m", "9m", "1y", "2y", "3y", "4y", "5y", "10y", "all")
CATEGORY_RETURN_PERIODS = ("1y", "3y", "5y", "10y", "all")
RANK_PERIODS = ("1y", "3y", "5y", "10y")


def _period_token(period: str) -> str:
    if period == "all":
        return r"(?:all|since\s+(?:launch|inception|created))"
    number, unit = period[:-1], period[-1]
    if unit == "y":
        return rf"{number}[\s-]*(?:y|yr|years?)"
    if unit == "m":
        return rf"{number}[\s-]*(?:m|mo|months?)"
    if unit == "w":
        return rf"{number}[\s-]*(?:w|wk|weeks?)"
    return rf"{number}[\s-]*(?:d|days?)"


def _all_of(*parts: str) -> re.Pattern[str]:
    """Compile a pattern that requires every token to appear in the question."""
    return re.compile(
        "".join(rf"(?=.*\b{part}\b)" for part in parts), re.IGNORECASE
    )


def _return_pattern(period: str) -> re.Pattern[str]:
    return _all_of(RETURN_WORD, _period_token(period))


def _sip_return_pattern(period: str) -> re.Pattern[str]:
    return _all_of("sip", RETURN_WORD, _period_token(period))


def _category_return_pattern(period: str) -> re.Pattern[str]:
    return _all_of("category", RETURN_WORD, _period_token(period))


def _rank_pattern(period: str) -> re.Pattern[str]:
    return _all_of(r"rank(?:ing|s)?", _period_token(period))


FACT_PATTERNS: dict[str, re.Pattern[str]] = {
    "expense_ratio": re.compile(
        r"\b(expense\s*ratio|ter|expense|fees?)\b", re.IGNORECASE
    ),
    "base_expense_ratio": re.compile(
        r"\b(base\s+expense\s*ratio|base\s+ter)\b", re.IGNORECASE
    ),
    "nav": re.compile(r"\b(nav|net\s+asset\s+value)\b", re.IGNORECASE),
    "nav_date": re.compile(
        r"\b(nav\s+date|date\s+of\s+nav|nav\s+as\s+of)\b", re.IGNORECASE
    ),
    "exit_load": re.compile(r"\b(exit\s*load|redemption\s*charge)\b", re.IGNORECASE),
    "min_sip": re.compile(
        r"\b(min(?:imum)?\s*sip|sip\s*(?:amount|minimum))\b", re.IGNORECASE
    ),
    "min_investment": re.compile(
        r"\b(min(?:imum)?\s*(?:investment|lumpsum)|lumpsum\s*(?:minimum|amount))\b",
        re.IGNORECASE,
    ),
    "min_withdrawal": re.compile(
        r"\b(min(?:imum)?\s*withdrawal|withdrawal\s*(?:amount|minimum))\b",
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
    "launch_date": re.compile(
        r"\b(launch\s*date|date\s+of\s+launch|inception\s+date|when\s+was\s+.*\blaunched)\b",
        re.IGNORECASE,
    ),
    "groww_rating": re.compile(
        r"\b(groww\s+rating|fund\s+rating|rating)\b", re.IGNORECASE
    ),
    "stamp_duty": re.compile(r"\bstamp\s*duty\b", re.IGNORECASE),
    "holding_count": re.compile(
        r"\b(number\s+of\s+holdings|holdings?\s+count|how\s+many\s+(?:stocks|holdings|securities))\b",
        re.IGNORECASE,
    ),
    "objective": re.compile(
        r"\b(investment\s+objective|scheme\s+objective|objective|what\s+does\s+.*\binvest\s+in)\b",
        re.IGNORECASE,
    ),
    "portfolio_turnover": re.compile(
        r"\b(portfolio\s+turnover|turnover\s*ratio|turnover)\b", re.IGNORECASE
    ),
    "alpha": re.compile(r"\balpha\b", re.IGNORECASE),
    "beta": re.compile(r"\bbeta\b", re.IGNORECASE),
    "sharpe_ratio": re.compile(r"\b(sharpe(?:\s+ratio)?)\b", re.IGNORECASE),
    "sortino_ratio": re.compile(r"\b(sortino(?:\s+ratio)?)\b", re.IGNORECASE),
    "information_ratio": re.compile(r"\b(information\s+ratio)\b", re.IGNORECASE),
    "standard_deviation": re.compile(
        r"\b(standard\s+deviation|volatility)\b", re.IGNORECASE
    ),
    "pe_ratio": re.compile(
        r"\b(?:p\s*/\s*e|pe)\s*(?:ratio)?\b|price\s*(?:/|to)\s*earnings?(?:\s*ratio)?",
        re.IGNORECASE,
    ),
    "pb_ratio": re.compile(
        r"\b(?:p\s*/\s*b|pb)\s*(?:ratio)?\b|price\s*(?:/|to)\s*book(?:\s*ratio)?",
        re.IGNORECASE,
    ),
    "statement_download": re.compile(
        r"\b(statement|account\s*statement|download\s*statement)\b", re.IGNORECASE
    ),
    "return_summary": re.compile(rf"\b{RETURN_WORD}\b", re.IGNORECASE),
    **{f"return_{period}": _return_pattern(period) for period in RETURN_PERIODS},
    **{
        f"sip_return_{period}": _sip_return_pattern(period)
        for period in SIP_RETURN_PERIODS
    },
    **{
        f"category_return_{period}": _category_return_pattern(period)
        for period in CATEGORY_RETURN_PERIODS
    },
    **{f"rank_{period}": _rank_pattern(period) for period in RANK_PERIODS},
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
    facts = [
        fact_type
        for fact_type, pattern in FACT_PATTERNS.items()
        if pattern.search(question)
    ]

    # A generic "returns" slot is only used when no period-specific slot matched.
    specific_returns = [
        fact_type
        for fact_type in facts
        if fact_type != "return_summary"
        and fact_type.startswith(
            ("return_", "sip_return_", "category_return_", "rank_")
        )
    ]
    if specific_returns:
        facts = [fact_type for fact_type in facts if fact_type != "return_summary"]

    # "SIP 3Y return" / "category 3Y return" / "3Y rank" should not also emit
    # the plain fund-return slot for the same period.
    special_returns = [
        fact_type
        for fact_type in facts
        if fact_type.startswith(("sip_return_", "category_return_", "rank_"))
    ]
    if special_returns:
        periods = {fact_type.rsplit("_", 1)[-1] for fact_type in special_returns}
        facts = [
            fact_type
            for fact_type in facts
            if not (
                fact_type.startswith("return_")
                and fact_type != "return_summary"
                and fact_type.rsplit("_", 1)[-1] in periods
            )
        ]

    # "Base expense ratio" is not the same slot as the headline expense ratio.
    if "base_expense_ratio" in facts and "expense_ratio" in facts:
        facts.remove("expense_ratio")
    # "NAV date" is not the NAV value.
    if "nav_date" in facts and "nav" in facts:
        facts.remove("nav")
    # "Risk rating" is the riskometer, not Groww's star rating.
    if "riskometer" in facts and "groww_rating" in facts:
        facts.remove("groww_rating")
    return facts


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
