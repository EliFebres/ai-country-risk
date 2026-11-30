"""Record the fetcher samples the suite parses, one trimmed request per source with a `.meta.json` sidecar. Run by hand.

Rerun when a source changes format, then fix the failing test; the FMP key is stripped and its absence checked.

    python backend/testing/record_fixtures.py            # every source
    python backend/testing/record_fixtures.py wb rsf     # some of them
"""

from __future__ import annotations

import datetime as dt
import io
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import requests

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.util import indicators  # noqa: E402
from backend.data_fetching import market_config

FIXTURES = Path(__file__).resolve().parent / "fixtures"
UA = {"User-Agent": "Mozilla/5.0 (compatible; fixture-recorder/1.0)"}
TODAY = dt.date.today().isoformat()


def _meta(name: str, *, url: str, trimmed: str, **extra: object) -> None:
    """Write the `<name>.meta.json` sidecar: where the sample came from, when, and what was cut."""
    meta = {"source_url": url, "fetched": TODAY, "trimmed": trimmed, **extra}
    (FIXTURES / f"{name}.meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")


def _strip_key(text: str, key: str | None) -> str:
    """Return `text` with the key's value and every `apikey=` parameter replaced by REDACTED."""
    if not key:
        return text
    text = text.replace(key, "REDACTED")
    return re.sub(r"apikey=[^&\s\"']+", "apikey=REDACTED", text)


# --- World Bank (WDI and SPI share the endpoint) ----------------------------

WB_CASES = (
    ("PRT", "NY.GDP.MKTP.KD.ZG"),
    ("KWT", "NY.GDP.MKTP.KD.ZG"),
    ("PRT", "IQ.SPI.OVRL"),
)


def record_wb() -> None:
    """Record the World Bank WDI and SPI samples."""
    for code, ind in WB_CASES:
        url = indicators.WB_ENDPOINT.format(code=code, ind=ind)
        params = {"format": "json", "per_page": "1000", "date": "2017:2025"}
        r = requests.get(url, params=params, headers=UA, timeout=30)
        r.raise_for_status()
        payload = r.json()
        name = f"wb_{code}_{ind}"
        (FIXTURES / f"{name}.json").write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")
        _meta(name, url=r.url, trimmed="none; the request itself asks for 2017:2025 only",
              rows=len(payload[1] or []) if isinstance(payload, list) and len(payload) > 1 else 0)


# --- IMF SDMX CPI -----------------------------------------------------------

IMF_CASES = ("PRT", "USA")
IMF_KEEP_OBS = 6


def record_imf() -> None:
    """Record the IMF CPI samples."""
    spec = indicators.IMF_RECENT_INDICATORS["Inflation (% y/y)"]
    for iso3 in IMF_CASES:
        url = f"{indicators.IMF_DATA_ENDPOINT}/{spec['dataflow']}/{spec['key'].format(iso3=iso3)}"
        start = str(dt.date.today().year - 2)
        r = requests.get(url, params={"startPeriod": start}, headers=UA, timeout=60)
        r.raise_for_status()
        # Register every namespace so the trimmed file keeps its prefixes.
        for _, (prefix, uri) in ET.iterparse(io.BytesIO(r.content), events=["start-ns"]):
            if prefix and not re.match(r"ns\d+$", prefix):
                ET.register_namespace(prefix, uri)
        root = ET.fromstring(r.content)
        total = 0
        for parent in root.iter():
            obs = [c for c in list(parent) if c.tag.rsplit("}", 1)[-1] == "Obs"]
            total += len(obs)
            for o in obs[:-IMF_KEEP_OBS]:
                parent.remove(o)
        name = f"imf_cpi_{iso3}"
        (FIXTURES / f"{name}.xml").write_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))
        _meta(name, url=r.url, trimmed=f"kept the last {IMF_KEEP_OBS} of {total} <Obs> elements")


# --- RSF --------------------------------------------------------------------

RSF_YEAR = 2026
#: The four spot-check countries `fetch_rsf` validates against, plus Kuwait.
RSF_KEEP = ("NOR", "PRT", "DEU", "USA", "KWT")


def record_rsf() -> None:
    """Record the RSF press-freedom sample."""
    from backend.data_fetching import curated_build

    url = curated_build.RSF_CSV_URL.format(year=RSF_YEAR)
    r = requests.get(url, headers=UA, timeout=60)
    r.raise_for_status()
    # Trimmed as bytes: the file is not UTF-8 throughout, and re-encoding it
    # would test a decode the real file never gets.
    lines = r.content.splitlines()
    header, body = lines[0], lines[1:]
    iso_col = header.lstrip(b"\xef\xbb\xbf").split(b";").index(b"ISO")
    kept = [ln for ln in body if ln.split(b";")[iso_col].strip().decode("ascii", "replace") in RSF_KEEP]
    name = f"rsf_{RSF_YEAR}"
    (FIXTURES / f"{name}.csv").write_bytes(b"\n".join([header, *kept]) + b"\n")
    _meta(name, url=url, trimmed=f"kept the header and {len(kept)} of {len(body)} rows: {', '.join(RSF_KEEP)} "
          "(the four spot checks fetch_rsf validates, plus Kuwait)")


# --- PISA -------------------------------------------------------------------

def record_pisa(saved: str | None = None) -> None:
    """Record PISA Table I.1: the first four columns, every row.

    `fetch_pisa` refuses a table without exactly `PISA_EXPECTED_ROWS` country rows and the OECD average,
    so rows cannot be trimmed. The OECD refuses scripted downloads, so `record_fixtures.py pisa=<path>`
    reads the statlink spreadsheet saved from a browser instead.

    Args:
        saved: The spreadsheet's local path, or None to download `PISA_XLSX_URL`.
    """
    import pandas as pd
    from openpyxl import Workbook

    from backend.data_fetching import curated_build

    if saved:
        raw, url = Path(saved).read_bytes(), curated_build.PISA_XLSX_URL
    else:
        r = requests.get(curated_build.PISA_XLSX_URL, headers=UA, timeout=60)
        r.raise_for_status()
        raw, url = r.content, r.url
    frame = pd.read_excel(io.BytesIO(raw), sheet_name=curated_build.PISA_SHEET, header=None)
    wb = Workbook()
    ws = wb.active
    ws.title = curated_build.PISA_SHEET
    for i in range(len(frame)):
        row = []
        for j in range(4):
            v = frame.iloc[i, j]
            row.append(None if (isinstance(v, float) and v != v) else (v.item() if hasattr(v, "item") else v))
        ws.append(row)
    name = f"pisa_{curated_build.PISA_ROUND}_table_I1"
    wb.save(FIXTURES / f"{name}.xlsx")
    _meta(name, url=url, trimmed=f"sheet {curated_build.PISA_SHEET!r} only, columns A-D only, all "
          f"{len(frame)} rows (fetch_pisa requires all {curated_build.PISA_EXPECTED_ROWS} country rows); "
          f"other sheets and columns dropped", **({"saved_from_browser": True} if saved else {}))


# --- FMP economic calendar --------------------------------------------------

def record_fmp() -> None:
    """Record the FMP economic calendar sample, the key stripped."""
    from dotenv import dotenv_values

    key = (dotenv_values(REPO_ROOT / "backend" / ".env").get("FMP_API_KEY") or "").strip()
    if not key:
        raise SystemExit("FMP_API_KEY is not in backend/.env")
    now = dt.datetime.now(dt.timezone.utc)
    params = {"from": now.strftime("%Y-%m-%d"),
              "to": (now + dt.timedelta(days=market_config.FMP_CALENDAR_DAYS_AHEAD)).strftime("%Y-%m-%d"),
              "apikey": key}
    r = requests.get(market_config.FMP_ECON_CALENDAR_ENDPOINT, params=params, headers=UA, timeout=30)
    r.raise_for_status()
    data = r.json()

    keep = market_config.FMP_CALENDAR_KEEP_IMPACTS
    allowed = set(market_config.FMP_CALENDAR_COUNTRIES)
    picks, wanted = [], [
        lambda e: e.get("impact") == "High" and e.get("country") in allowed,
        lambda e: e.get("impact") == "High" and e.get("country") in allowed,
        lambda e: e.get("impact") == "Medium" and e.get("country") in allowed,
        lambda e: e.get("impact") == "Low",
        lambda e: e.get("impact") in keep and e.get("country") not in allowed,
    ]
    for want in wanted:
        hit = next((e for e in data if want(e) and e not in picks), None)
        if hit is not None:
            picks.append(hit)
    name = "fmp_calendar"
    body = _strip_key(json.dumps(picks, indent=1), key)
    (FIXTURES / f"{name}.json").write_text(body + "\n", encoding="utf-8")
    _meta(name, url=_strip_key(r.url, key),
          trimmed=f"kept {len(picks)} of {len(data)} events: two High and one Medium in the allowlist, "
                  "one Low, one kept-impact event outside the allowlist")


# --- Google News RSS --------------------------------------------------------

GNEWS_QUERY = '"Portugal" economy'
GNEWS_KEEP = 5


def record_gnews() -> None:
    """Record the Google News feed sample for Portugal."""
    from backend.news_fetching import fetch_links

    url = fetch_links._gnews_url(GNEWS_QUERY)
    r = requests.get(url, headers=UA, timeout=30)
    r.raise_for_status()
    text = r.text
    items = re.findall(r"<item>.*?</item>", text, flags=re.S)
    kept = items[:GNEWS_KEEP]
    edits = []
    # One item with no date: Google omits pubDate rarely, so it is made here.
    if len(kept) > 1:
        kept[1] = re.sub(r"<pubDate>.*?</pubDate>", "", kept[1], flags=re.S)
        edits.append("item 2: <pubDate> removed")
    # One item whose link is already the publisher's URL, which resolves offline.
    if len(kept) > 2:
        kept[2] = re.sub(r"<link>.*?</link>", "<link>https://www.reuters.com/world/europe/portugal-fixture-article/</link>",
                         kept[2], count=1, flags=re.S)
        edits.append("item 3: <link> replaced with a publisher URL")
    head = text[: text.index("<item>")]
    tail = text[text.rindex("</item>") + len("</item>"):]
    name = "gnews_portugal"
    (FIXTURES / f"{name}.xml").write_text(head + "\n".join(kept) + tail, encoding="utf-8")
    _meta(name, url=url, trimmed=f"kept the first {len(kept)} of {len(items)} <item>s; " + "; ".join(edits))


RECORDERS = {"wb": record_wb, "imf": record_imf, "rsf": record_rsf, "pisa": record_pisa,
             "fmp": record_fmp, "gnews": record_gnews}


def _check_no_key() -> None:
    """Stop if the FMP key's value appears in any file under the fixtures folder."""
    from dotenv import dotenv_values

    key = (dotenv_values(REPO_ROOT / "backend" / ".env").get("FMP_API_KEY") or "").strip()
    if not key:
        return
    for path in FIXTURES.rglob("*"):
        if path.is_file() and key.encode() in path.read_bytes():
            raise SystemExit(f"the FMP key is in {path}; delete it and rerun")


def main(argv: list[str]) -> int:
    """Record the named sources (all by default), then check no key was written."""
    FIXTURES.mkdir(exist_ok=True)
    names = argv or list(RECORDERS)
    for arg in names:
        name, _, value = arg.partition("=")
        print(f"recording {name} ...")
        RECORDERS[name](*([value] if value else []))
    _check_no_key()
    print(f"done; {FIXTURES}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
