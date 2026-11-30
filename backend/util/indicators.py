"""The indicator registry, everything derived from it, and where its series come from.

Literals only, no backend imports, so any module can import it without a cycle.
"""

from __future__ import annotations

from typing import Any

# ---------------------------------------------------------------------------
# External data source
# ---------------------------------------------------------------------------

WB_ENDPOINT: str = ("https://api.worldbank.org/v2/country/{code}/indicator/{ind}")

# ---------------------------------------------------------------------------
# The indicator registry: the one map every consumer reads.
# ---------------------------------------------------------------------------
# Keyed by the source's own code, which outlives any friendly name; a code not here is read by nothing.
#   label      - display name, also what the payload calls it
#   unit       - how to read the number
#   ledger     - friction | order | information | edge: the payload section it appears under
#   source     - who publishes it; also what `vintage` dates it by
#   freq       - A | Q | M, the series' own cadence, which staleness is measured against
#   panel_col  - its column in the World Bank parquet panel, or None for a series that arrives otherwise
#   scored     - whether the data half reads it; False for an economy's shape (Gini, unemployment,
#                growth) or a duplicate of a scored series. Unscored series are still fetched and shown.
#   risk_scale - for a scored series, {"zero_at", "hundred_at", "transform"}: linear between the ends,
#                clamped to 0-100, so a value scores the same whatever the roster looks like.
#                `transform` is None or "abs_from_2" (inflation: distance from 2%, so deflation counts).
#                Every scale runs in the stress direction: edge's 0 is the most vitality.
#   max_age_years - optional: an older value is dropped as no longer the country's position
#
# The four ledgers, and what each asks:
#   friction     - what is taken, and how well it converts
#   order        - doubt about the load-bearing rules
#   information  - whether the country's own instruments can be trusted
#   edge         - whether the system is learning
# `security` is absent: it is a retrieval theme with its own query; conflict reaches the score through `order`.

INDICATOR_REGISTRY: dict[str, dict[str, Any]] = {
    # --- friction: what is taken, and how well it converts ------------------
    "FP.CPI.TOTL.ZG": {
        "label": "Inflation (% y/y)", "unit": "% y/y",
        "ledger": "friction", "source": "World Bank WDI", "freq": "A",
        "panel_col": "INFLATION",
        "scored": True, "risk_scale": {"zero_at": 1.0, "hundred_at": 25.0, "transform": "abs_from_2"},
    },
    "SI.POV.GINI": {
        "label": "Income inequality (Gini)", "unit": "index",
        "ledger": "friction", "source": "World Bank WDI", "freq": "A",
        "panel_col": "GINI_INDEX",
        "scored": False,
    },
    "GC.XPN.INTP.RV.ZS": {
        "label": "Interest payments (% revenue)", "unit": "% revenue",
        "ledger": "friction", "source": "World Bank WDI", "freq": "A",
        "panel_col": "INT_PAYM_PCT_REV",
        "scored": True, "risk_scale": {"zero_at": 2.0, "hundred_at": 30.0, "transform": None},
        # Published with a ~2-year lag; older than five years is no longer the country's fiscal position.
        "max_age_years": 5,
    },
    "OWID.VDEM.CORRUPTION": {
        "label": "Political corruption index (0-1, higher = more corrupt)",
        "unit": "index (0-1)",
        "ledger": "friction", "source": "V-Dem via OWID", "freq": "A",
        "panel_col": "POL_CORRUPTION",
        "scored": False,
    },

    "GOV_WGI_RQ.EST": {
        "label": "Regulatory quality (z-score)", "unit": "z-score",
        "ledger": "friction", "source": "World Bank WGI", "freq": "A",
        "panel_col": "REG_QUALITY",
        "scored": True, "risk_scale": {"zero_at": 2.0, "hundred_at": -2.0, "transform": None},
    },
    "GOV_WGI_CC.EST": {
        "label": "Control of corruption (z-score)", "unit": "z-score",
        "ledger": "friction", "source": "World Bank WGI", "freq": "A",
        "panel_col": "CONTROL_CORRUPTION",
        "scored": True, "risk_scale": {"zero_at": 2.0, "hundred_at": -2.0, "transform": None},
    },
    # --- order: doubt about the load-bearing rules --------------------------
    "GOV_WGI_PV.EST": {
        "label": "Political stability (z-score)", "unit": "z-score",
        "ledger": "order", "source": "World Bank WGI", "freq": "A",
        "panel_col": "POL_STABILITY",
        "scored": True, "risk_scale": {"zero_at": 1.5, "hundred_at": -2.5, "transform": None},
    },
    "GOV_WGI_RL.EST": {
        "label": "Rule of law (z-score)", "unit": "z-score",
        "ledger": "order", "source": "World Bank WGI", "freq": "A",
        "panel_col": "RULE_OF_LAW",
        "scored": True, "risk_scale": {"zero_at": 2.0, "hundred_at": -2.0, "transform": None},
    },
    "SL.UEM.TOTL.ZS": {
        "label": "Unemployment (% labour force)", "unit": "%",
        "ledger": "order", "source": "World Bank WDI", "freq": "A",
        "panel_col": "UNEMPLOYMENT",
        "scored": False,
    },
    "NY.GDP.PCAP.KD.ZG": {
        "label": "GDP per-capita growth (% y/y)", "unit": "% y/y",
        "ledger": "order", "source": "World Bank WDI", "freq": "A",
        "panel_col": "GDP_PC_GROWTH",
        "scored": False,
    },

    "GOV_WGI_GE.EST": {
        "label": "Government effectiveness (z-score)", "unit": "z-score",
        "ledger": "order", "source": "World Bank WGI", "freq": "A",
        "panel_col": "GOV_EFFECTIVENESS",
        "scored": True, "risk_scale": {"zero_at": 2.0, "hundred_at": -2.0, "transform": None},
    },
    # --- information: can the country's own instruments be trusted ----------
    # Several series so the ledger can disagree with itself; RSF is curated because RSF publishes no API.
    "IQ.SPI.OVRL": {
        "label": "Statistical performance (0-100)", "unit": "score",
        "ledger": "information", "source": "World Bank SPI", "freq": "A",
        "panel_col": "STAT_PERFORMANCE",
        "scored": True, "risk_scale": {"zero_at": 90.0, "hundred_at": 40.0, "transform": None},
    },
    "RSF.PRESS.SCORE": {
        "label": "Press freedom (0-100, higher = freer)", "unit": "score",
        "ledger": "information", "source": "RSF World Press Freedom Index",
        "freq": "A", "panel_col": None,
        "scored": True, "risk_scale": {"zero_at": 85.0, "hundred_at": 25.0, "transform": None},
    },

    "GOV_WGI_VA.EST": {
        "label": "Voice and accountability (z-score)", "unit": "z-score",
        "ledger": "information", "source": "World Bank WGI", "freq": "A",
        "panel_col": "VOICE_ACCOUNT",
        "scored": True, "risk_scale": {"zero_at": 1.5, "hundred_at": -2.0, "transform": None},
    },
    # --- edge: is the system learning ---------------------------------------
    "BX.KLT.DINV.WD.GD.ZS": {
        "label": "FDI inflow (% GDP)", "unit": "% GDP",
        "ledger": "edge", "source": "World Bank WDI", "freq": "A",
        "panel_col": "FDI_PCT_GDP",
        "scored": True, "risk_scale": {"zero_at": 5.0, "hundred_at": 0.0, "transform": None},
    },
    "SE.XPD.TOTL.GD.ZS": {
        "label": "Education spending (% GDP)", "unit": "% GDP",
        "ledger": "edge", "source": "World Bank WDI", "freq": "A",
        "panel_col": "EDU_SPEND_PCT_GDP",
        "scored": True, "risk_scale": {"zero_at": 6.0, "hundred_at": 2.0, "transform": None},
    },
    "OECD.PISA.MEAN": {
        "label": "PISA mean score (maths/reading/science)", "unit": "score",
        "ledger": "edge", "source": "OECD PISA", "freq": "A",
        "panel_col": None,
        "scored": True, "risk_scale": {"zero_at": 525.0, "hundred_at": 400.0, "transform": None},
    },
}

LEDGERS: tuple[str, ...] = ("friction", "order", "information", "edge")

# Panel column -> World Bank code, derived so the fetch loop cannot disagree with the registry.
INDICATORS: dict[str, str] = {
    spec["panel_col"]: code
    for code, spec in INDICATOR_REGISTRY.items()
    if spec["panel_col"] and spec["source"].startswith("World Bank")
}

# Non-World-Bank panel columns, merged in after the WB fetch (panel_writer.merge_extra_indicators);
# the value is a sentinel never sent to the WB API.
EXTRA_INDICATORS: dict[str, str] = {
    "POL_CORRUPTION": "OWID:political-corruption-index",
}

# The full set the read side uses (panel_reader, feeds); the fetch side uses INDICATORS alone.
ALL_INDICATORS: dict[str, str] = {**INDICATORS, **EXTRA_INDICATORS}

# Codes that reach the payload from `backend/data/curated.csv` rather than from a panel column.
CURATED_CODES: tuple[str, ...] = tuple(
    code for code, spec in INDICATOR_REGISTRY.items() if spec["panel_col"] is None
)

# Display label -> registry code, which turns `IMF_RECENT_INDICATORS`' label keys back into codes.
CODE_BY_LABEL: dict[str, str] = {
    spec["label"]: code for code, spec in INDICATOR_REGISTRY.items()
}

# panel column -> registry code, for the payload builder.
CODE_BY_PANEL_COL: dict[str, str] = {
    spec["panel_col"]: code
    for code, spec in INDICATOR_REGISTRY.items()
    if spec["panel_col"]
}

# Display maps, derived from the registry so a label lives in exactly one place.
NICE_NAME: dict[str, str] = {
    spec["panel_col"]: spec["label"]
    for spec in INDICATOR_REGISTRY.values()
    if spec["panel_col"]
}
UNITS: dict[str, str] = {
    spec["label"]: spec["unit"] for spec in INDICATOR_REGISTRY.values()
}

# ---------------------------------------------------------------------------
# IMF higher-frequency refresh (new IMF Data API, SDMX 2.1)
# ---------------------------------------------------------------------------
# The WB series are annual with a 1-2 year lag, so the few that the IMF publishes monthly or quarterly
# are refreshed into `indicator_series` at their own period, beside the annual series.
# The IMF Data API is SDMX 2.1: ISO-3 country codes, SDMX-ML responses, CPI series keys ordered
#   COUNTRY.INDEX_TYPE.COICOP_1999.TYPE_OF_TRANSFORMATION.FREQUENCY
# with the y/y percent change pre-computed (YOY_PCH_PA_PT).
IMF_DATA_ENDPOINT: str = "https://api.imf.org/external/sdmx/2.1/data"

# WB display name (the NICE_NAME label) -> IMF query spec:
#   dataflow - SDMX dataflow id (dataset)
#   key      - dot-separated series key with an "{iso3}" placeholder
#   freq     - observation frequency code stored alongside the value ('M'|'Q'|'A')
#   unit     - unit string persisted to indicator_series
# Only inflation: IMF GDP (QGDP_WCA, NA_MAIN) and unemployment have no clean per-country series.
IMF_RECENT_INDICATORS: dict[str, dict[str, str]] = {
    "Inflation (% y/y)": {
        "dataflow": "CPI",                          # IMF.STA Consumer Price Index dataset
        "key": "{iso3}.CPI._T.YOY_PCH_PA_PT.M",     # headline (CPI), all-items (_T), y/y %, monthly
        "freq": "M",
        "unit": "% y/y",
    },
}

# The edition each hand-built series should hold, and when the next one is due; raised by hand when it is built.
#   expected      - the latest published edition (RSF: the index year; PISA: the assessment round)
#   period_offset - edition minus the stored period (RSF's index of May N assesses year N-1)
#   next, next_due - the following edition and the day it is due (None: not yet announced)
CURATED_EDITIONS: dict[str, dict[str, Any]] = {
    "RSF.PRESS.SCORE": {"expected": 2026, "period_offset": 1, "next": 2027, "next_due": "2027-05-03"},
    # PISA 2025 was published on 2026-09-08; PISA 2029 results have no announced date.
    "OECD.PISA.MEAN": {"expected": 2025, "period_offset": 0, "next": 2029, "next_due": None},
}

# Which of inflation's two series the data half scores: the IMF's monthly y/y value when its month ends
# strictly after the World Bank annual value's year, else the annual value. Inside `DATA_VERSION`.
INFLATION_SOURCE_RULE: dict[str, Any] = {
    "code": "FP.CPI.TOTL.ZG",
    "candidates": [
        {"source": "IMF", "freq": "M"},
        {"source": "World Bank WDI", "freq": "A"},
    ],
    "take": "the IMF value when its period ends strictly after the annual value's, else the annual value",
    "lag_source": "IMF",
}

# The registry fields that decide what the data half scores; `DATA_VERSION` hashes these, not labels.
DATA_VERSION_FIELDS: tuple[str, ...] = (
    "ledger", "source", "freq", "panel_col", "scored", "risk_scale", "max_age_years",
)
