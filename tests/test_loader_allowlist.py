"""P1 tests: allow-list enforcement, extraction, gaps, snapshot writes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from config.settings import CorpusViolation, SourceSpec, get_settings
from pipeline import stage1_load
from pipeline.artifacts import RawPage

FIXTURES = Path(__file__).parent / "fixtures"
SCHEME_HTML = (FIXTURES / "hdfc_scheme.html").read_text(encoding="utf-8")
AMC_HTML = (FIXTURES / "amc_overview.html").read_text(encoding="utf-8")

ELSS = SourceSpec(
    slug="hdfc-elss",
    role="elss",
    scheme_name="HDFC ELSS Tax Saver Fund - Direct Plan Growth",
    url="https://groww.in/mutual-funds/hdfc-elss-tax-saver-fund-direct-plan-growth",
)


def test_fetch_rejects_url_outside_allowlist_without_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden_request(*args: object, **kwargs: object) -> None:
        raise AssertionError("no HTTP request may be made for a disallowed URL")

    monkeypatch.setattr(stage1_load.httpx, "get", forbidden_request)

    with pytest.raises(CorpusViolation, match="not in the 5-page allow-list"):
        stage1_load.fetch("https://example.com/mutual-funds/hdfc-elss", get_settings())


def test_extraction_produces_labeled_facts_from_fixture() -> None:
    page = stage1_load.extract(SCHEME_HTML, ELSS, crawled_at="2026-11-29T10:12:00+00:00")

    assert page.facts["expense_ratio"] == "1.05%"
    assert page.facts["exit_load"] == "Nil"
    assert page.facts["min_sip"] == "₹500 per month"
    assert page.facts["lock_in"] == "3 years"
    assert page.facts["riskometer"] == "Very High"
    assert page.facts["benchmark"] == "Nifty 500 TRI"
    assert page.render_mode == "static"
    assert page.title.startswith("HDFC ELSS Tax Saver")
    assert page.url == ELSS.url


def test_fund_manager_cards_are_extracted_from_dom() -> None:
    html = """
    <html><body><main>
      <h3 class="fundManagement_heading">Fund management</h3>
      <div class="fundManagement_container">
        <div class="fundManagement_accordionHeader">CS Chirag Setalvad Jan 2013 - Present View details</div>
        <div class="fundManagement_accordionHeader">DM Dhruv Muchhal Jun 2023 - Present View details</div>
      </div>
    </main></body></html>
    """
    page = stage1_load.extract(html, ELSS, crawled_at="2026-11-30T10:12:00+00:00")

    assert page.facts["fund_manager"] == "Chirag Setalvad and Dhruv Muchhal"


def test_fund_manager_falls_back_to_about_paragraph() -> None:
    html = """
    <html><body><main>
      <p>Chirag Setalvad is the Current Fund Manager of HDFC ELSS fund.</p>
    </main></body></html>
    """
    page = stage1_load.extract(html, ELSS, crawled_at="2026-11-30T10:12:00+00:00")

    assert page.facts["fund_manager"] == "Chirag Setalvad"


def test_structured_returns_and_metrics_are_extracted_from_next_data() -> None:
    payload = {
        "props": {
            "pageProps": {
                "mfServerSideData": {
                    "return_stats": [
                        {
                            "return1y": 6.94,
                            "return3y": 16.94,
                            "return5y": 18.8,
                            "return10y": 17.15,
                            "return_since_created": 16.34,
                            "cat_return1y": 3.67,
                            "cat_return3y": 12.8,
                            "cat_return5y": 12.17,
                            "cat_return10y": 14.74,
                            "cat_return_since_launch": 14.35,
                            "rank1yr": 21,
                            "rank3yr": 7,
                            "rank5yr": 1,
                            "rank10yr": 2,
                            "rank_count1yr": 72,
                            "rank_count3yr": 56,
                            "rank_count5yr": 40,
                            "rank_count10yr": 22,
                            "alpha": 6.12,
                            "beta": 0.85,
                            "sharpe_ratio": 0.82,
                            "sortino_ratio": 1.02,
                            "information_ratio": 1.13,
                            "standard_deviation": 14.4,
                        }
                    ],
                    "sip_return": {"return1y": 23.16, "return3y": 12.02, "return5y": 17.25},
                    "portfolio_turnover": 29,
                    "expense_ratio": "0.74",
                    "base_expense_ratio": "0.56",
                    "aum": 110441.27,
                    "nav": 2440.975,
                    "nav_date": "01-Dec-2026",
                    "min_investment_amount": 100,
                    "min_withdrawal": 100,
                    "launch_date": "01-Jan-2013",
                    "groww_rating": 5,
                    "stamp_duty": "0.005% (from July 1st, 2020)",
                    "benchmark_name": "NIFTY 500 Total Return Index",
                    "holdings": [{"company_name": "A"}, {"company_name": "B"}],
                    "description": "The scheme seeks to generate capital appreciation.",
                    "lock_in": {"years": 3, "months": None, "days": None},
                }
            }
        }
    }
    html = (
        "<html><body><main><h1>HDFC ELSS</h1><p>Scheme details.</p></main>"
        f"<script id='__NEXT_DATA__' type='application/json'>{json.dumps(payload)}</script>"
        "</body></html>"
    )

    page = stage1_load.extract(html, ELSS, crawled_at="2026-12-02T10:12:00+00:00")

    assert page.facts["return_1y"] == "6.9%"
    assert page.facts["return_3y"] == "16.9%"
    assert page.facts["return_5y"] == "18.8%"
    assert page.facts["return_10y"] == "17.1%"
    assert page.facts["return_all"] == "16.3%"
    assert "16.9% over 3 years" in page.facts["return_summary"]
    assert page.facts["sip_return_3y"] == "12.0%"
    assert page.facts["category_return_3y"] == "12.8%"
    assert page.facts["rank_3y"] == "7 out of 56"
    assert page.facts["portfolio_turnover"] == "29%"
    assert page.facts["base_expense_ratio"] == "0.56%"
    assert page.facts["min_investment"] == "₹100"
    assert page.facts["holding_count"] == "2"
    assert page.facts["lock_in"] == "3 years"


def test_disclaimer_is_moved_out_of_answer_blocks() -> None:
    page = stage1_load.extract(SCHEME_HTML, ELSS)
    block_text = " ".join(block["text"] for block in page.blocks)

    assert "subject to market risks" not in block_text.lower()
    assert "subject to market risks" in page.disclaimer_text.lower()
    assert "Another Fund Direct Growth" not in block_text  # similar-fund section dropped


def test_missing_facts_record_gaps_and_flag_render_mode() -> None:
    source = SourceSpec(
        slug="hdfc-large-cap",
        role="large_cap",
        scheme_name="HDFC Large Cap Fund - Direct Growth",
        url="https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth",
    )
    page = stage1_load.extract(AMC_HTML, source)

    assert page.facts == {}
    assert len(page.extraction_gaps) == len(stage1_load.FACT_RULES)
    assert page.render_mode == "static_incomplete"


def test_amc_overview_has_no_expected_fact_gaps() -> None:
    source = SourceSpec(
        slug="hdfc-amc-overview",
        role="amc_overview",
        scheme_name="HDFC Mutual Fund",
        url="https://groww.in/mutual-funds/amc/hdfc-mutual-funds",
    )
    page = stage1_load.extract(AMC_HTML, source)

    assert page.facts == {}
    assert page.extraction_gaps == []
    assert any("download" in block["text"].lower() for block in page.blocks)


def test_run_writes_exactly_five_snapshots_without_following_links(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    requested: list[str] = []

    def fake_fetch(url: str, current_settings: object = None) -> str:
        requested.append(url)
        return AMC_HTML if url.endswith("/amc/hdfc-mutual-funds") else SCHEME_HTML

    monkeypatch.setattr(stage1_load, "fetch", fake_fetch)

    snapshots = stage1_load.run(settings=settings, raw_dir=tmp_path)
    files = sorted(path.name for path in tmp_path.glob("*.json"))

    assert len(snapshots) == 5
    assert len(files) == 5
    assert requested == list(settings.allowed_urls)
    assert "sixth-url" not in " ".join(files)

    for path in tmp_path.glob("*.json"):
        payload = json.loads(path.read_text(encoding="utf-8"))
        RawPage.model_validate(payload)
        assert payload["crawled_at"]
        assert payload["blocks"]


def test_redirect_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeResponse:
        status_code = 302
        is_redirect = True
        headers = {"location": "https://other.example.com/page"}

    monkeypatch.setattr(stage1_load, "robots_disallows", lambda url: False)
    monkeypatch.setattr(stage1_load.httpx, "get", lambda *a, **k: FakeResponse())

    with pytest.raises(stage1_load.FetchError, match="redirect"):
        stage1_load.fetch(get_settings().allowed_urls[0], get_settings())
