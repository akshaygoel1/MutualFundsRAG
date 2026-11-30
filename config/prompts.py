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
    "Answer only from the supplied context. Never give advice, never compute or compare "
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

FACT_TEMPLATES: dict[str, str] = {
    "expense_ratio": "The expense ratio of {scheme} is {value} as listed on Groww.",
    "nav": "The NAV of {scheme} is {value} as listed on Groww.",
    "exit_load": "The exit load for {scheme} is {value} as listed on Groww.",
    "min_sip": "The minimum SIP for {scheme} is {value} as listed on Groww.",
    "lock_in": "{scheme} has a lock-in of {value} as listed on Groww.",
    "riskometer": "The riskometer for {scheme} is {value} as listed on Groww.",
    "benchmark": "The benchmark for {scheme} is {value} as listed on Groww.",
    "aum": "The fund size (AUM) of {scheme} is {value} as listed on Groww.",
    "fund_manager": "The fund manager of {scheme} is {value} as listed on Groww.",
}

GENERIC_FALLBACK = (
    "That fact is not available in the supplied Groww pages. "
    "Please ask about NAV, expense ratio, exit load, minimum SIP, lock-in, riskometer, benchmark, fund size or fund manager."
)

# P6 safe-response bodies. Each is one sentence, has no digits and contains no
# advice phrasing, so the composed response passes the P5 validator.
ADVICE_REFUSAL = (
    "I can only share factual details listed on the Groww pages, so I can't advise on buying, selling or portfolio decisions."
)
PERFORMANCE_REFUSAL = (
    "I don't provide return figures, performance comparisons or profit estimates; I can only share factual scheme details listed on Groww."
)
OUT_OF_SCOPE_REFUSAL = (
    "That question is outside the five Groww pages this assistant can use; I can answer factual questions about the listed HDFC schemes."
)
COVERAGE_GAP_BODY = "That fact is not available in the supplied Groww pages."
CLARIFY_BODY = "Please specify which scheme you mean: {candidates}."
