"""Prompt and response constants (P0 contracts, P5/P6 implementations)."""

from __future__ import annotations

DISCLAIMER = "Facts-only. No investment advice."
LAST_UPDATED_PREFIX = "Last updated from sources:"
LAST_UPDATED_FORMAT = "%Y-%m-%d"
PII_BLOCK_MESSAGE = (
    "I can't accept or process personal or account details such as PAN, Aadhaar, "
    "account numbers, OTPs, email addresses, or phone numbers. Please don't share them here."
)
GROUNDING_RULES = (
    "Answer only from the supplied context. Never give advice, never project or compare "
    "returns, and never invent a URL. Keep the answer to at most 3 sentences."
)

SYSTEM_PROMPT = f"""You are a facts-only assistant for HDFC Mutual Fund schemes listed on Groww.
{GROUNDING_RULES}
A labeled fact in the context is authoritative: if a fact label and value appear there, state that value directly. Never say a fact is unavailable when a labeled fact with a value is present.
When the context contains several labeled facts, report each requested value in its own short sentence; use at most three sentences in total.
If a labeled value lists multiple names, include every name exactly as supplied.
Output exactly this 3-line format and nothing else:
<body sentence or sentences>
Source: <one URL copied verbatim from the allowed list>
{LAST_UPDATED_PREFIX} <crawl date copied verbatim from the context>
The Source line and the Last updated line are not part of the body.
Only if no labeled fact or prose in the context contains the requested fact, output a single body sentence saying the fact is not available in the supplied Groww pages."""

USER_PROMPT_TEMPLATE = """Question: {question}

Context blocks (each with its scheme, source URL and crawl date):
{context}

Allowed citation URLs for this request (copy exactly one):
{allowed_urls}

Crawl date: {crawled_at}"""

RETRY_INSTRUCTION = (
    "Your previous answer failed validation. Fix ONLY these issues and repeat the exact "
    "3-line format: {errors}"
)

def _period_label(period: str) -> str:
    number, unit = period[:-1], period[-1]
    names = {"d": "day", "w": "week", "m": "month", "y": "year"}
    return f"{number}-{names[unit]}"


FACT_TEMPLATES: dict[str, str] = {
    "expense_ratio": "The expense ratio of {scheme} is {value} as listed on Groww.",
    "base_expense_ratio": "The base expense ratio of {scheme} is {value} as listed on Groww.",
    "nav": "The NAV of {scheme} is {value} as listed on Groww.",
    "nav_date": "The latest NAV date for {scheme} is {value} as listed on Groww.",
    "exit_load": "The exit load for {scheme} is {value} as listed on Groww.",
    "min_sip": "The minimum SIP for {scheme} is {value} as listed on Groww.",
    "min_investment": "The minimum lumpsum investment for {scheme} is {value} as listed on Groww.",
    "min_withdrawal": "The minimum withdrawal amount for {scheme} is {value} as listed on Groww.",
    "lock_in": "{scheme} has a lock-in of {value} as listed on Groww.",
    "riskometer": "The riskometer for {scheme} is {value} as listed on Groww.",
    "benchmark": "The benchmark for {scheme} is {value} as listed on Groww.",
    "aum": "The fund size (AUM) of {scheme} is {value} as listed on Groww.",
    "fund_manager": "The fund manager of {scheme} is {value} as listed on Groww.",
    "launch_date": "The launch date of {scheme} is {value} as listed on Groww.",
    "groww_rating": "The Groww rating of {scheme} is {value} as listed on Groww.",
    "stamp_duty": "The stamp duty on investments in {scheme} is {value} as listed on Groww.",
    "holding_count": "The portfolio of {scheme} holds {value} securities as listed on Groww.",
    "objective": "The investment objective of {scheme} is: {value} as listed on Groww.",
    "return_summary": "The annualised returns of {scheme} as listed on Groww are {value}.",
    "portfolio_turnover": "The portfolio turnover ratio of {scheme} is {value} as listed on Groww.",
    "alpha": "The alpha of {scheme} is {value} as listed on Groww.",
    "beta": "The beta of {scheme} is {value} as listed on Groww.",
    "sharpe_ratio": "The Sharpe ratio of {scheme} is {value} as listed on Groww.",
    "sortino_ratio": "The Sortino ratio of {scheme} is {value} as listed on Groww.",
    "information_ratio": "The information ratio of {scheme} is {value} as listed on Groww.",
    "standard_deviation": "The standard deviation of {scheme} is {value} as listed on Groww.",
}

for _period in ("1d", "1w", "1m", "3m", "6m", "9m"):
    FACT_TEMPLATES[f"return_{_period}"] = (
        f"The {_period_label(_period)} return of {{scheme}} is {{value}} as listed on Groww."
    )
for _period in ("1y", "2y", "3y", "4y", "5y", "7y", "10y"):
    FACT_TEMPLATES[f"return_{_period}"] = (
        f"The {_period_label(_period)} annualised return of {{scheme}} is {{value}} as listed on Groww."
    )
FACT_TEMPLATES["return_all"] = (
    "The annualised return of {scheme} since launch is {value} as listed on Groww."
)

for _period in ("3m", "6m", "9m", "1y", "2y", "3y", "4y", "5y", "10y"):
    FACT_TEMPLATES[f"sip_return_{_period}"] = (
        f"The {_period_label(_period)} SIP return of {{scheme}} is {{value}} as listed on Groww."
    )
FACT_TEMPLATES["sip_return_all"] = (
    "The SIP return of {scheme} since launch is {value} as listed on Groww."
)

for _period in ("1y", "3y", "5y", "10y"):
    FACT_TEMPLATES[f"category_return_{_period}"] = (
        f"The {_period_label(_period)} category average return for {{scheme}} is {{value}} as listed on Groww."
    )
FACT_TEMPLATES["category_return_all"] = (
    "The category average return for {scheme} since launch is {value} as listed on Groww."
)

for _period in ("1y", "3y", "5y", "10y"):
    FACT_TEMPLATES[f"rank_{_period}"] = (
        f"The {_period_label(_period)} category rank of {{scheme}} is {{value}} as listed on Groww."
    )

GENERIC_FALLBACK = (
    "That fact is not available in the supplied Groww pages. "
    "Please ask about NAV, returns, expense ratio, exit load, minimum SIP, lock-in, "
    "riskometer, benchmark, fund size or fund manager."
)

# P6 safe-response bodies. Each is one sentence, has no digits and contains no
# advice phrasing, so the composed response passes the P5 validator.
ADVICE_REFUSAL = (
    "I can only share factual details listed on the Groww pages, so I can't advise on buying, selling or portfolio decisions."
)
PERFORMANCE_REFUSAL = (
    "I don't provide return projections, performance comparisons or profit estimates; I can only share factual figures listed on Groww."
)
OUT_OF_SCOPE_REFUSAL = (
    "That question is outside the five Groww pages this assistant can use; I can answer factual questions about the listed HDFC schemes."
)
COVERAGE_GAP_BODY = "That fact is not available in the supplied Groww pages."
VALUATION_GAP_BODY = (
    "The supplied Groww pages do not list a P/E or P/B ratio for this scheme."
)
CLARIFY_BODY = "Please specify which scheme you mean: {candidates}."
