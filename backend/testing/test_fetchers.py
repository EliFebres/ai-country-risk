"""The fetchers, from the side of the pipeline that reads what they parse, on recorded samples (`record_fixtures.py`).

The right value for the right period, a missing value as missing, and a source's own validation refusing a bad file.
"""

from __future__ import annotations

import datetime as dt
import io
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

import support
from backend.data_fetching import curated_build, world_bank, fmp_calendar_fetch, imf_macro_fetch
from backend.news_fetching import fetch_links

FIX = support.FIXTURES


class Response:
    """A `requests` response over a recorded body."""

    def __init__(self, body: bytes, status: int = 200, url: str = "https://fixture.example/") -> None:
        self.content = body
        self.text = body.decode("utf-8")
        self.status_code = status
        self.url = url

    def json(self) -> Any:
        """Return the decoded body."""
        return json.loads(self.text)

    def raise_for_status(self) -> None:
        """Raise `requests.HTTPError` for a 4xx or 5xx status."""
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(response=self)


def _serve(monkeypatch: pytest.MonkeyPatch, module: ModuleType, path: Path | None, status: int = 200) -> None:
    """Answer every `requests.get` in `module` with the recorded file at `path` (empty if None)."""
    body = path.read_bytes() if path else b""
    monkeypatch.setattr(module.requests, "get", lambda url, **kw: Response(body, status, url))


# --- World Bank (WDI and SPI) -------------------------------------------------

def test_a_world_bank_series_is_read_year_by_year_with_gaps_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, world_bank, FIX / "wb_PRT_NY.GDP.MKTP.KD.ZG.json")
    got = dict(world_bank.wb_series("PRT", "NY.GDP.MKTP.KD.ZG"))
    assert got[2020] == pytest.approx(-8.20463159324387)
    assert got[2025] == pytest.approx(1.86448007464475)
    assert sorted(got) == list(range(2017, 2026))

    _serve(monkeypatch, world_bank, FIX / "wb_PRT_IQ.SPI.OVRL.json")
    spi = dict(world_bank.wb_series("PRT", "IQ.SPI.OVRL"))
    assert spi[2025] is None                       # not yet published: missing, not 0
    assert spi[2024] == pytest.approx(90.7079166666667)


def test_a_world_bank_no_data_answer_is_an_empty_series_not_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, world_bank, FIX / "wb_KWT_NY.GDP.MKTP.KD.ZG.json", status=404)
    assert world_bank.wb_series("KWT", "NY.GDP.MKTP.KD.ZG") == []


def test_a_spurious_world_bank_400_is_retried_five_times_then_read_as_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    import tenacity
    monkeypatch.setattr(world_bank._wb_request.retry, "wait", tenacity.wait_none())
    calls = []
    body = (FIX / "wb_KWT_NY.GDP.MKTP.KD.ZG.json").read_bytes()
    monkeypatch.setattr(world_bank.requests, "get", lambda url, **kw: calls.append(1) or Response(body, 400))
    assert world_bank.wb_series("KWT", "NY.GDP.MKTP.KD.ZG") == []
    assert len(calls) == 5


# --- IMF CPI ----------------------------------------------------------------

def test_the_imf_series_gives_its_latest_month_at_month_end(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, imf_macro_fetch, FIX / "imf_cpi_PRT.xml")
    got = imf_macro_fetch.fetch_recent_indicators("PRT")["Inflation (% y/y)"]
    assert got["period"] == dt.date(2026, 7, 31)
    assert got["value"] == 3.04
    assert got["freq"] == "M" and got["source"] == "IMF"


def test_an_imf_failure_is_no_refresh_rather_than_a_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, imf_macro_fetch, FIX / "imf_cpi_USA.xml", status=500)
    assert imf_macro_fetch.fetch_recent_indicators("USA") == {}


# --- RSF and PISA -------------------------------------------------------------

def test_rsf_is_read_for_the_year_assessed_and_spot_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(curated_build, "_get", lambda url: (FIX / "rsf_2026.csv").read_bytes())
    got = curated_build.fetch_rsf(years=(2026,))
    assert got["PRT"] == {2025: 83.71}             # the 2026 index assesses 2025
    assert got["KWT"] == {2025: 40.44}
    assert got["USA"] == {2025: 62.61}


def test_rsf_refuses_a_file_whose_spot_checks_moved(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = (FIX / "rsf_2026.csv").read_bytes().replace(b"PRT;83,71", b"PRT;80,00")
    monkeypatch.setattr(curated_build, "_get", lambda url: raw)
    with pytest.raises(ValueError, match="PRT"):
        curated_build.fetch_rsf(years=(2026,))


def test_pisa_is_read_from_table_i1_and_validated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(curated_build, "_get", lambda url: (FIX / "pisa_2025_table_I1.xlsx").read_bytes())
    got = curated_build.fetch_pisa()
    assert (got["PT"]["mathematics"], got["PT"]["reading"], got["PT"]["science"]) == (459.94, 462.03, 481.72)
    assert got["PT"]["mean"] == round((got["PT"]["mathematics"] + got["PT"]["reading"] + got["PT"]["science"]) / 3, 2)
    assert "CN" not in got and "KW" not in got     # B-S-J-Z is not China; Kuwait did not sit PISA 2025


def test_pisa_reads_a_spreadsheet_saved_from_a_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(curated_build, "_get", lambda url: pytest.fail("downloaded although a file was given"))
    assert curated_build.fetch_pisa(FIX / "pisa_2025_table_I1.xlsx")["SG"]["mathematics"] == 562.9


def test_pisa_refuses_a_table_whose_domain_columns_are_swapped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(curated_build, "PISA_COLUMNS", {"mathematics": 1, "reading": 2, "science": 3})
    with pytest.raises(ValueError, match="OECD average"):
        curated_build.fetch_pisa(FIX / "pisa_2025_table_I1.xlsx")


def test_pisa_refuses_a_table_with_a_row_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    from openpyxl import load_workbook
    wb = load_workbook(FIX / "pisa_2025_table_I1.xlsx")
    ws = wb.active
    for row in ws.iter_rows():
        if row[0].value and str(row[0].value).strip().rstrip("*") == "Portugal":
            ws.delete_rows(row[0].row)
            break
    buf = io.BytesIO()
    wb.save(buf)
    monkeypatch.setattr(curated_build, "_get", lambda url: buf.getvalue())
    with pytest.raises(ValueError):
        curated_build.fetch_pisa()


# --- FMP economic calendar ------------------------------------------------------

def test_the_calendar_keeps_allowlisted_events_with_utc_times_and_impact_codes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FMP_API_KEY", "test-key")
    _serve(monkeypatch, fmp_calendar_fetch, FIX / "fmp_calendar.json")
    got = fmp_calendar_fetch.fetch_economic_calendar()
    assert [(e["country_code"], e["event"], e["importance"]) for e in got] == [
        ("US", "CPI s.a (Nov)", "h"),
        ("US", "Initial Jobless Claims (Dec/05)", "h"),
        ("JP", "Tankan Large Manufacturers Index (Q4)", "m"),
        ("JP", "Tankan Large Non-Manufacturing Index (Q4)", "l"),
    ]                                               # Latvia is not on the allowlist
    assert got[0]["event_time"] == dt.datetime(2026, 12, 10, 13, 30, tzinfo=dt.timezone.utc)
    assert got[0]["previous"] == 337.476 and got[0]["actual"] is None
    assert got[3]["estimate"] == 37.0


def test_no_calendar_key_is_no_fetch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fmp_calendar_fetch.requests, "get", lambda *a, **kw: pytest.fail("fetched"))
    assert fmp_calendar_fetch.fetch_economic_calendar() == []


# --- Google News ------------------------------------------------------------

def _feed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Serve the recorded Portugal Google News feed to every `feedparser.parse`."""
    parse = fetch_links.feedparser.parse
    raw = (FIX / "gnews_portugal.xml").read_bytes()
    monkeypatch.setattr(fetch_links.feedparser, "parse", lambda url: parse(raw))


def test_google_news_items_carry_title_source_date_and_publisher_link(monkeypatch: pytest.MonkeyPatch) -> None:
    _feed(monkeypatch)
    got = fetch_links.gnews_rss('"Portugal" economy', expand=False, build_summary=False, max_age_days=None)
    assert len(got) == 5
    assert got[0]["title"].startswith("Portugal economy set to grow faster than expected")
    assert got[0]["source"] == "The Portugal News"
    assert got[0]["published"] == "2026-11-21T00:59:24Z"
    assert got[1]["published"] is None             # the item with no date
    assert got[2]["publisher_link"] == "https://www.reuters.com/world/europe/portugal-fixture-article/"
    assert all("<" not in g["snippet"] for g in got)


def test_google_news_drops_an_undated_item_when_an_age_limit_applies(monkeypatch: pytest.MonkeyPatch) -> None:
    _feed(monkeypatch)
    got = fetch_links.gnews_rss('"Portugal" economy', expand=False, build_summary=False, max_age_days=3650)
    assert len(got) == 4 and all(g["published"] for g in got)


def test_google_news_second_page_skips_the_first_results(monkeypatch: pytest.MonkeyPatch) -> None:
    _feed(monkeypatch)
    first = fetch_links.gnews_rss("q", expand=False, build_summary=False, max_age_days=None, max_results=2)
    second = fetch_links.gnews_rss("q", expand=False, build_summary=False, max_age_days=None, max_results=2, skip=2)
    assert [g["title"] for g in first + second] == [
        g["title"] for g in fetch_links.gnews_rss("q", expand=False, build_summary=False, max_age_days=None,
                                                   max_results=4)]
