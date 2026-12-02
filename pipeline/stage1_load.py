"""Stage 1 — Loading (Phase P1).

Fetch ONLY the five allow-listed Groww pages, extract clean content and labeled
facts, and persist one reproducible snapshot per URL. This stage never follows
internal links and never runs inside the web server.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

from config.settings import CorpusViolation, Settings, SourceSpec, get_settings
from pipeline.artifacts import RawPage, utc_now_iso, write_json

USER_AGENT = (
    "Mozilla/5.0 (compatible; GrowwMFFAQDemo/0.1; facts-only research prototype)"
)
REQUEST_TIMEOUT_S = 15.0
MIN_SECONDS_BETWEEN_REQUESTS = 2.0

DROP_SELECTORS = (
    "script, style, noscript, iframe, form, nav, footer, aside",
    "[aria-hidden='true']",
    "[class*='advert'], [id*='advert'], [class*='banner'], [id*='banner']",
    "[class*='app-download'], [id*='app-download']",
    "[class*='similar'], [id*='similar'], [class*='related-fund'], [id*='related']",
)
BLOCK_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "tr"}
DISCLAIMER_MARKERS = (
    "subject to market risks",
    "read all scheme related documents",
    "past performance",
    "risk disclaimer",
    "disclaimer",
)

# (fact_type, label pattern, value pattern)
FACT_RULES: list[tuple[str, re.Pattern[str], re.Pattern[str]]] = [
    (
        "expense_ratio",
        re.compile(r"(?:expense\s*ratio|\bTER\b)", re.IGNORECASE),
        re.compile(r"(\d+(?:\.\d+)?\s*%)"),
    ),
    (
        "nav",
        re.compile(r"\bNAV\b", re.IGNORECASE),
        re.compile(r"(₹\s*\d[\d,]*(?:\.\d+)?)"),
    ),
    (
        "exit_load",
        re.compile(r"exit\s*load", re.IGNORECASE),
        re.compile(r"([^\n]{1,120})"),
    ),
    (
        "min_sip",
        re.compile(
            r"(?:minimum\s+sip|min\.?\s*sip|minimum\s+investment|sip\s+amount)",
            re.IGNORECASE,
        ),
        re.compile(r"([₹\d][^\n]{1,80})"),
    ),
    (
        "lock_in",
        re.compile(r"(?:lock[\s-]?in(?:\s+period)?|statutory\s+lock)", re.IGNORECASE),
        re.compile(r"([^\n]{1,100})"),
    ),
    (
        "riskometer",
        re.compile(r"riskometer", re.IGNORECASE),
        re.compile(r"([A-Za-z][A-Za-z\s-]{1,60})"),
    ),
    (
        "benchmark",
        re.compile(r"benchmark", re.IGNORECASE),
        re.compile(r"([^\n]{1,100})"),
    ),
    (
        "aum",
        re.compile(r"(?:AUM|assets\s+under\s+management)", re.IGNORECASE),
        re.compile(r"([₹\d][^\n]{1,60})"),
    ),
    (
        "fund_manager",
        re.compile(r"(?:fund\s+manager|managed\s+by)", re.IGNORECASE),
        re.compile(r"([A-Z][^\n]{1,100})"),
    ),
]

LABEL_ALIASES: dict[str, tuple[str, ...]] = {
    "expense_ratio": ("expense ratio", "ter"),
    "nav": ("nav", "latest nav", "nav as of"),
    "exit_load": ("exit load",),
    "min_sip": ("min for sip", "minimum sip", "min sip", "sip amount", "minimum investment"),
    "lock_in": ("lock in", "lock in period"),
    "riskometer": ("riskometer", "risk level"),
    "benchmark": ("benchmark",),
    "aum": ("fund size aum", "aum", "assets under management"),
    "fund_manager": ("fund manager", "managed by"),
}

RISK_LEVELS = (
    "moderately high",
    "moderately low",
    "very high",
    "high",
    "moderate",
    "low",
)

_last_request_at: float | None = None


class FetchError(RuntimeError):
    """Raised when an allow-listed page cannot be fetched safely."""


def assert_allowlisted(url: str, allowed_urls: tuple[str, ...]) -> None:
    if url not in allowed_urls:
        raise CorpusViolation(
            f"[P1/loading] URL is not in the 5-page allow-list: {url}"
        )


def _throttle() -> None:
    global _last_request_at
    now = time.monotonic()
    if _last_request_at is not None:
        elapsed = now - _last_request_at
        if elapsed < MIN_SECONDS_BETWEEN_REQUESTS:
            time.sleep(MIN_SECONDS_BETWEEN_REQUESTS - elapsed)
    _last_request_at = time.monotonic()


def robots_disallows(url: str) -> bool:
    """Honour robots.txt; an unreachable/missing robots.txt means no rule."""
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        response = httpx.get(
            robots_url,
            headers={"User-Agent": USER_AGENT},
            timeout=REQUEST_TIMEOUT_S,
            follow_redirects=False,
        )
    except httpx.HTTPError as exc:
        print(f"[P1/loading] WARN: could not read {robots_url}: {exc}")
        return False
    if response.status_code >= 400:
        return False
    parser = RobotFileParser()
    parser.parse(response.text.splitlines())
    return not parser.can_fetch(USER_AGENT, url)


def fetch(url: str, settings: Settings | None = None) -> str:
    """Fetch one approved URL. No redirects, no link following."""
    settings = settings or get_settings()
    assert_allowlisted(url, settings.allowed_urls)

    if robots_disallows(url):
        raise FetchError(f"[P1/loading] robots.txt disallows {url}")

    _throttle()
    try:
        response = httpx.get(
            url,
            headers={"User-Agent": USER_AGENT},
            timeout=REQUEST_TIMEOUT_S,
            follow_redirects=False,
        )
    except httpx.HTTPError as exc:
        raise FetchError(f"[P1/loading] failed to fetch {url}: {exc}") from exc

    if response.is_redirect or response.status_code in {301, 302, 303, 307, 308}:
        location = response.headers.get("location", "unknown")
        raise FetchError(
            f"[P1/loading] redirect from {url} to {location} is outside the allow-list"
        )
    if response.status_code != 200:
        raise FetchError(
            f"[P1/loading] {url} returned HTTP {response.status_code}"
        )
    return response.text


def _content_root(soup: BeautifulSoup) -> Any:
    root = (
        soup.find("main")
        or soup.find("article")
        or soup.find(attrs={"role": "main"})
        or soup.body
        or soup
    )
    for selector in DROP_SELECTORS:
        for node in root.select(selector):
            node.decompose()
    return root


def _inside_another_block(tag: Any, root: Any) -> bool:
    parent = tag.parent
    while parent is not None and parent is not root:
        if parent.name in BLOCK_TAGS:
            return True
        parent = parent.parent
    return False


def _is_disclaimer(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in DISCLAIMER_MARKERS)


def _clean_value(raw: str, fact_type: str) -> str:
    value = " ".join(raw.split())
    value = re.sub(r"^[\s:;\-–—|]+", "", value)
    value = re.sub(r"^(?:is|of|at)\s+", "", value, flags=re.IGNORECASE)
    value = value.rstrip(" .;,-–—|")
    if fact_type == "nav":
        # Groww prints "NAV: 27 Nov '26 ₹232.01"; keep only the rupee figure.
        rupee = re.search(r"₹\s*(\d[\d,]*(?:\.\d+)?)", value)
        if rupee:
            return f"₹{rupee.group(1)}"
        if re.fullmatch(r"\d[\d,]*(?:\.\d+)?", value):
            return f"₹{value}"
    if fact_type == "lock_in":
        match = re.search(r"\d+\s*(?:years?|months?)", value, re.IGNORECASE)
        if match:
            return match.group(0)
    return value.strip()


def _normalise_label(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


_LOCK_IN_PATTERN = re.compile(
    r"(?:(\d+)\s*(years?|months?|y)\s*lock[\s-]?in"
    r"|lock[\s-]?in(?:\s+period)?\s*[:\-]?\s*(\d+)\s*(years?|months?|y))",
    re.IGNORECASE,
)


def _lock_in_from_text(text: str) -> str | None:
    """Read a lock-in duration only when the label is explicitly present.

    Groww renders ELSS lock-in as ``3Y Lock-in``. A bare ``1 year`` elsewhere
    on the page is a returns-table bucket, not a lock-in, so it is ignored.
    """
    match = _LOCK_IN_PATTERN.search(text)
    if not match:
        return None
    amount = match.group(1) or match.group(3)
    unit = (match.group(2) or match.group(4) or "years").lower()
    singular = "month" if unit.startswith("m") else "year"
    suffix = "" if amount == "1" else "s"
    return f"{amount} {singular}{suffix}"


_FUND_MANAGER_HEADER_RE = re.compile(
    r"^(?:[A-Z]{1,3}\s+)?"
    r"(?P<name>[A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+)+?)\s+"
    r"(?:[A-Z][a-z]{2}\s+\d{4})\s*[-–—]\s*"
    r"(?:Present|[A-Z][a-z]{2}\s+\d{4})$"
)


def _parse_fund_manager_header(text: str) -> str | None:
    """Turn "CS Chirag Setalvad Jan 2013 - Present" into "Chirag Setalvad"."""
    cleaned = re.sub(r"\s*View details\s*$", "", text, flags=re.IGNORECASE).strip()
    match = _FUND_MANAGER_HEADER_RE.match(cleaned)
    return match.group("name").strip() if match else None


def _fund_managers_from_dom(root: Any) -> list[str]:
    """Read all manager cards; Groww renders them outside normal block tags."""
    names: list[str] = []
    headers = root.select("[class*='fundManagement_accordionHeader']")
    for header in headers:
        name = _parse_fund_manager_header(
            " ".join(header.get_text(" ", strip=True).split())
        )
        if name and name not in names:
            names.append(name)
    if names:
        return names

    # Fallback for markup changes: the About paragraph names the current manager.
    for node in root.find_all(string=re.compile(r"Current Fund Manager", re.IGNORECASE)):
        text = " ".join(node.parent.get_text(" ", strip=True).split())
        match = re.search(
            r"([A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+)+)\s+is\s+the\s+Current\s+Fund\s+Manager",
            text,
        )
        if match:
            names.append(match.group(1))
            break
    return names


def _format_fund_managers(names: list[str]) -> str:
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return f"{', '.join(names[:-1])} and {names[-1]}"


def _direct_text(tag: Any) -> str:
    """Text owned directly by a tag (not by its children) — avoids parent noise."""
    parts = []
    for node in tag.find_all(string=True, recursive=False):
        value = str(node).strip()
        if value:
            parts.append(value)
    return " ".join(parts)


def _valid_value(fact_type: str, value: str) -> bool:
    if not value:
        return False
    lowered = value.lower()
    if fact_type == "expense_ratio":
        return bool(re.fullmatch(r"\d+(?:\.\d+)?\s*%", value))
    if fact_type == "nav":
        return bool(re.fullmatch(r"₹\d[\d,]*(?:\.\d+)?", value))
    if fact_type == "min_sip":
        return bool(re.search(r"[₹\d]", value)) and len(value) < 80
    if fact_type == "exit_load":
        return len(value) < 80 and (
            lowered == "nil" or "%" in value or "year" in lowered or "redeem" in lowered
        )
    if fact_type == "lock_in":
        return bool(re.search(r"\d+\s*(?:years?|months?)", value, re.IGNORECASE))
    if fact_type == "riskometer":
        return any(level in lowered for level in RISK_LEVELS)
    if fact_type == "benchmark":
        return 2 < len(value) <= 100 and "benchmark" not in lowered
    if fact_type == "aum":
        return bool(re.search(r"\d", value)) and len(value) < 80
    if fact_type == "fund_manager":
        return 2 < len(value) <= 200 and "manager" not in lowered
    return True


def _dom_facts(root: Any, role: str) -> dict[str, str]:
    """Read Groww's label/value DOM pairs (label div + adjacent value div)."""
    candidates: dict[str, list[str]] = {fact: [] for fact in LABEL_ALIASES}
    short_texts: list[str] = []

    for tag in root.find_all(True):
        whole = " ".join(tag.get_text(" ", strip=True).split())
        if whole and len(whole) < 120:
            short_texts.append(whole)

        direct = _direct_text(tag)
        if not direct or len(direct) > 80:
            continue
        normalised = _normalise_label(direct)
        # Word boundaries prevent "nav" from matching "Navneet" in holdings.
        matched = [
            fact_type
            for fact_type, aliases in LABEL_ALIASES.items()
            if any(
                re.search(rf"\b{re.escape(alias)}\b", normalised) for alias in aliases
            )
        ]
        if not matched:
            continue
        sibling = tag.find_next_sibling()
        if sibling is None:
            continue
        sibling_text = " ".join(sibling.get_text(" ", strip=True).split())
        if not sibling_text or len(sibling_text) > 160:
            continue
        for fact_type in matched:
            candidates[fact_type].append(sibling_text)

    facts: dict[str, str] = {}
    for fact_type, values in candidates.items():
        for raw in values:
            cleaned = _clean_value(raw, fact_type)
            if _valid_value(fact_type, cleaned):
                facts[fact_type] = cleaned
                break

    if "riskometer" not in facts:
        risk_pattern = "|".join(RISK_LEVELS)
        for text in short_texts:
            match = re.search(rf"({risk_pattern})\s+risk", text, re.IGNORECASE)
            if match:
                facts["riskometer"] = match.group(1).title()
                break

    if "lock_in" not in facts:
        for text in short_texts:
            candidate = _lock_in_from_text(text)
            if candidate and _valid_value("lock_in", candidate):
                facts["lock_in"] = candidate
                break

    if "fund_manager" not in facts:
        managers = _fund_managers_from_dom(root)
        if managers:
            candidate = _format_fund_managers(managers)
            if _valid_value("fund_manager", candidate):
                facts["fund_manager"] = candidate

    return facts


def _format_percent(value: Any, digits: int = 1) -> str | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return f"{number:.{digits}f}%"


def _format_decimal(value: Any, digits: int = 2) -> str | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return f"{number:.{digits}f}"


def _indian_group(whole: str) -> str:
    """Group digits the way Groww prints rupee amounts (1,10,441)."""
    if len(whole) <= 3:
        return whole
    head, tail = whole[:-3], whole[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join(groups + [tail])


def _format_rupees(value: Any) -> str | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    whole, _, fraction = f"{number:.2f}".partition(".")
    grouped = _indian_group(whole)
    if fraction == "00":
        return f"₹{grouped}"
    return f"₹{grouped}.{fraction}"


def _format_inr_crore(value: Any) -> str | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    whole, _, fraction = f"{number:.2f}".partition(".")
    return f"₹{_indian_group(whole)}.{fraction} Cr"


def _join_phrases(parts: list[str]) -> str | None:
    if not parts:
        return None
    if len(parts) == 1:
        return parts[0]
    return f"{', '.join(parts[:-1])} and {parts[-1]}"


def _first_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, list) and value and isinstance(value[0], dict):
        return value[0]
    if isinstance(value, dict):
        return value
    return {}


def _structured_facts(soup: Any, role: str) -> dict[str, str]:
    """Read the return/metric fields Groww embeds in ``__NEXT_DATA__``.

    The rendered page rounds these values (for example 3Y 16.9%) and the same
    figures live in ``mfServerSideData.return_stats``. Using the structured
    source keeps answers aligned with the visible table while also exposing
    periods the table does not render as separate rows.
    """
    if role == "amc_overview":
        return {}

    script = soup.find("script", id="__NEXT_DATA__")
    if script is None:
        return {}
    raw = script.string or script.get_text()
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
        data = payload["props"]["pageProps"]["mfServerSideData"]
    except (KeyError, TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}

    facts: dict[str, str] = {}
    returns = _first_dict(data.get("return_stats")) or _first_dict(
        data.get("simple_return")
    )

    for period, key in (
        ("1d", "return1d"),
        ("1w", "return1w"),
        ("1m", "return1m"),
        ("3m", "return3m"),
        ("6m", "return6m"),
        ("9m", "return9m"),
        ("1y", "return1y"),
        ("2y", "return2y"),
        ("3y", "return3y"),
        ("4y", "return4y"),
        ("5y", "return5y"),
        ("7y", "return7y"),
        ("10y", "return10y"),
    ):
        value = _format_percent(returns.get(key))
        if value:
            facts[f"return_{period}"] = value

    since_launch = _format_percent(
        returns.get("return_since_created") or returns.get("return_default")
    )
    if since_launch:
        facts["return_all"] = since_launch

    summary_parts = [
        f"{_format_percent(returns.get(key))} over {label}"
        for label, key in (
            ("1 year", "return1y"),
            ("3 years", "return3y"),
            ("5 years", "return5y"),
            ("10 years", "return10y"),
        )
        if _format_percent(returns.get(key))
    ]
    if since_launch:
        summary_parts.append(f"{since_launch} since launch")
    summary = _join_phrases(summary_parts)
    if summary:
        facts["return_summary"] = summary

    sip = _first_dict(data.get("sip_return"))
    for period, key in (
        ("3m", "return3m"),
        ("6m", "return6m"),
        ("9m", "return9m"),
        ("1y", "return1y"),
        ("2y", "return2y"),
        ("3y", "return3y"),
        ("4y", "return4y"),
        ("5y", "return5y"),
        ("10y", "return10y"),
    ):
        value = _format_percent(sip.get(key))
        if value:
            facts[f"sip_return_{period}"] = value
    sip_all = _format_percent(sip.get("return_since_created"))
    if sip_all:
        facts["sip_return_all"] = sip_all

    for period, key in (
        ("1y", "cat_return1y"),
        ("3y", "cat_return3y"),
        ("5y", "cat_return5y"),
        ("10y", "cat_return10y"),
    ):
        value = _format_percent(returns.get(key))
        if value:
            facts[f"category_return_{period}"] = value
    category_all = _format_percent(returns.get("cat_return_since_launch"))
    if category_all:
        facts["category_return_all"] = category_all

    for period, rank_key, count_key in (
        ("1y", "rank1yr", "rank_count1yr"),
        ("3y", "rank3yr", "rank_count3yr"),
        ("5y", "rank5yr", "rank_count5yr"),
        ("10y", "rank10yr", "rank_count10yr"),
    ):
        rank = returns.get(rank_key)
        if rank is None:
            continue
        count = returns.get(count_key)
        facts[f"rank_{period}"] = (
            f"{int(rank)} out of {int(count)}" if count else str(int(rank))
        )

    turnover = data.get("portfolio_turnover")
    if turnover is not None:
        facts["portfolio_turnover"] = f"{int(float(turnover))}%"
    for fact_type, key, digits in (
        ("alpha", "alpha", 2),
        ("beta", "beta", 2),
        ("sharpe_ratio", "sharpe_ratio", 2),
        ("sortino_ratio", "sortino_ratio", 2),
        ("information_ratio", "information_ratio", 2),
    ):
        value = _format_decimal(returns.get(key), digits)
        if value:
            facts[fact_type] = value
    deviation = _format_percent(returns.get("standard_deviation"), 2)
    if deviation:
        facts["standard_deviation"] = deviation

    expense = _format_percent(data.get("expense_ratio"), 2)
    if expense:
        facts["expense_ratio"] = expense
    base_expense = _format_percent(data.get("base_expense_ratio"), 2)
    if base_expense:
        facts["base_expense_ratio"] = base_expense

    aum = _format_inr_crore(data.get("aum"))
    if aum:
        facts["aum"] = aum
    nav = _format_rupees(data.get("nav"))
    if nav:
        facts["nav"] = nav
    nav_date = data.get("nav_date")
    if nav_date:
        facts["nav_date"] = str(nav_date)

    minimum_investment = _format_rupees(data.get("min_investment_amount"))
    if minimum_investment:
        facts["min_investment"] = minimum_investment
    minimum_withdrawal = _format_rupees(data.get("min_withdrawal"))
    if minimum_withdrawal:
        facts["min_withdrawal"] = minimum_withdrawal

    launch_date = data.get("launch_date")
    if launch_date:
        facts["launch_date"] = str(launch_date)
    rating = data.get("groww_rating")
    if rating is not None:
        facts["groww_rating"] = f"{int(float(rating))} out of 5"
    stamp_duty = data.get("stamp_duty")
    if stamp_duty:
        facts["stamp_duty"] = str(stamp_duty)

    holdings = data.get("holdings")
    if isinstance(holdings, list) and holdings:
        facts["holding_count"] = str(len(holdings))

    benchmark = data.get("benchmark_name")
    if benchmark:
        facts["benchmark"] = str(benchmark)
    description = data.get("description")
    if description:
        facts["objective"] = " ".join(str(description).split())

    lock_in = data.get("lock_in")
    if isinstance(lock_in, dict):
        for unit in ("years", "months", "days"):
            amount = lock_in.get(unit)
            if amount:
                singular = unit[:-1]
                facts["lock_in"] = (
                    f"{int(amount)} {singular}" if int(amount) == 1 else f"{int(amount)} {unit}"
                )
                break

    risk = data.get("risk") or returns.get("risk")
    if risk:
        facts["riskometer"] = str(risk)

    return facts


def extract_facts(
    blocks: list[dict[str, Any]],
    role: str,
    root: Any | None = None,
    structured: dict[str, str] | None = None,
) -> tuple[dict[str, str], list[str]]:
    """Extract labeled facts by DOM proximity first, then text-line proximity.

    Never guesses a value: unmatched facts are returned as explicit gaps.
    """
    if role == "amc_overview":
        return {}, []

    facts: dict[str, str] = dict(structured or {})
    if root is not None:
        # DOM values are what the page actually displays (NAV rounding, manager
        # cards, and so on), so they take precedence over the embedded payload.
        facts.update(_dom_facts(root, role))
    lines = [block["text"] for block in blocks]

    for fact_type, label_pattern, value_pattern in FACT_RULES:
        if fact_type in facts:
            continue
        for line in lines:
            label_match = label_pattern.search(line)
            if not label_match:
                continue
            value_match = value_pattern.search(line[label_match.end() :])
            if not value_match:
                continue
            candidate = _clean_value(value_match.group(1), fact_type)
            if candidate and _valid_value(fact_type, candidate):
                facts[fact_type] = candidate
                break

    gaps = [fact_type for fact_type, _, _ in FACT_RULES if fact_type not in facts]
    return facts, gaps


def extract(html: str, source: SourceSpec, crawled_at: str | None = None) -> RawPage:
    """Parse HTML into a RawPage with clean blocks, facts and disclaimers."""
    soup = BeautifulSoup(html, "lxml")
    title = soup.title.get_text(" ", strip=True) if soup.title else source.scheme_name
    # Read the embedded payload before _content_root() decomposes <script> tags.
    structured = _structured_facts(soup, source.role)
    root = _content_root(soup)

    blocks: list[dict[str, Any]] = []
    disclaimers: list[str] = []
    seen_text: set[str] = set()
    current_heading = "Overview"
    in_disclaimer_section = False

    for tag in root.find_all(BLOCK_TAGS):
        if _inside_another_block(tag, root):
            continue
        text = " ".join(tag.get_text(" ", strip=True).split())
        if len(text) < 3 or text in seen_text:
            continue
        seen_text.add(text)

        kind = tag.name
        if kind in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            current_heading = text
            in_disclaimer_section = _is_disclaimer(text)

        if in_disclaimer_section or _is_disclaimer(text):
            disclaimers.append(text)
            continue

        heading_lower = current_heading.lower()
        if "similar fund" in heading_lower or "related fund" in heading_lower:
            continue

        level = int(kind[1]) if kind.startswith("h") else 0
        blocks.append(
            {
                "heading": current_heading,
                "level": level,
                "kind": kind,
                "text": text,
            }
        )

    # Facts may live in the page header (e.g. the risk pill), while answer
    # blocks come from <main>. Use the cleaned body only for fact extraction.
    fact_root = soup.body or soup
    facts, gaps = extract_facts(blocks, source.role, fact_root, structured)
    render_mode = "static"
    if source.role != "amc_overview" and len(gaps) == len(FACT_RULES):
        render_mode = "static_incomplete"

    return RawPage(
        slug=source.slug,
        role=source.role,
        scheme_name=source.scheme_name,
        url=source.url,
        title=title,
        crawled_at=crawled_at or utc_now_iso(),
        blocks=blocks,
        facts=facts,
        disclaimer_text="\n".join(disclaimers),
        extraction_gaps=gaps,
        render_mode=render_mode,
    )


def run(settings: Settings | None = None, raw_dir: Path | None = None) -> list[RawPage]:
    """Load all five pages and write one snapshot per URL.

    A failure aborts the stage; previously written snapshots are left untouched.
    """
    settings = settings or get_settings()
    output_dir = Path(raw_dir) if raw_dir is not None else settings.raw_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    snapshots: list[RawPage] = []

    for index, source in enumerate(settings.sources, start=1):
        print(f"[P1/loading] ({index}/{len(settings.sources)}) {source.slug}: {source.url}")
        html = fetch(source.url, settings)
        snapshot = extract(html, source)
        target = output_dir / f"{source.slug}.json"
        write_json(target, snapshot.model_dump())
        snapshots.append(snapshot)
        print(
            f"[P1/loading]   facts={len(snapshot.facts)} "
            f"gaps={len(snapshot.extraction_gaps)} mode={snapshot.render_mode}"
        )

    print(f"[P1/loading] done — {len(snapshots)} snapshots in {output_dir}")
    return snapshots
