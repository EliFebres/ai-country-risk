"""
The indicator registry, everything derived from it, and where its series come from.

Only literals—no runtime imports—to avoid circular dependencies.
"""

# ---------------------------------------------------------------------------
# External data source
# ---------------------------------------------------------------------------

WB_ENDPOINT: str = ("https://api.worldbank.org/v2/country/{code}/indicator/{ind}")

# ---------------------------------------------------------------------------
# The indicator registry — the one map every consumer reads.
# ---------------------------------------------------------------------------
# Keyed by the SOURCE'S OWN CODE, because that is the identifier that survives:
# a friendly name is ours to change, `FP.CPI.TOTL.ZG` is the World Bank's and
# means the same thing in five years. A code that is not in this registry is a
# code nothing reads.
#
# Each entry carries:
#   label      — display name, also what the payload calls it
#   unit       — how to read the number
#   ledger     — friction | order | information | edge; which section of the
#                evidence payload this indicator appears under
#   source     — who publishes it; also what `vintage` uses to date it
#   freq       — A | Q | M, the series' own cadence, which is what staleness is
#                measured against
#   panel_col  — the column it occupies in the World Bank parquet panel, or None
#                for a series that arrives some other way
#   scored     — whether the data half of the score reads it. False for series
#                that describe an economy's shape rather than the risk of holding
#                assets in it (Gini, unemployment, growth) or that duplicate a
#                scored series (V-Dem corruption against WGI control of
#                corruption). Unscored series are still fetched, stored and shown.
#   risk_scale — for a scored series, the fixed absolute scale the data half
#                maps the value onto: {"zero_at", "hundred_at", "transform"}.
#                The score is linear between the two ends and clamped to
#                0–100, so a value maps to the same score whatever the rest of
#                the roster looks like. `transform` is None or "abs_from_2"
#                (inflation: risk is the distance from 2%, so deflation counts).
#                Edge scales run in the stress direction like the others: 0 is
#                the most vitality, 100 the least.
#
# The four ledgers, and what each is asking:
#   friction     — what is taken, and how well it converts
#   order        — doubt about the load-bearing rules
#   information  — whether the country's own instruments can be trusted
#   edge         — whether the system is learning
#
# `security` is deliberately absent. It is a retrieval theme, because security
# reporting needs its own query; conflict reaches the score through `order`.

INDICATOR_REGISTRY: dict[str, dict] = {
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
        # WDI publishes this with a ~2-year lag. Older than five years is no
        # longer the country's fiscal position: drops RU (2020, no fresher
        # source on the WB or IMF path), EG (2015) and ID (2009); CN and PE
        # (2021) stay (step 6, 2026-11-28).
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
    # This ledger was the thinnest, and a ledger with one indicator is a ledger
    # that cannot disagree with itself. SPI is a World Bank series and costs
    # nothing to add; RSF is curated because RSF publishes no API.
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

# Derived, so the fetch loop and the registry cannot disagree about which codes
# are World Bank codes. The panel column is the key because that is what the
# parquet panel and `prepare_llm_payload_pretty` use.
INDICATORS: dict[str, str] = {
    spec["panel_col"]: code
    for code, spec in INDICATOR_REGISTRY.items()
    if spec["panel_col"] and spec["source"].startswith("World Bank")
}

# Non-World-Bank indicators that still arrive through the panel. The value is a
# sentinel and is never sent to the WB API; these are merged into each country's
# panel after the WB fetch (see data_fetching/political_corruption_fetch.py and
# panel_writer.merge_extra_indicators).
EXTRA_INDICATORS: dict[str, str] = {
    "POL_CORRUPTION": "OWID:political-corruption-index",
}

# Full set used by the read/DB side (panel_reader + feeds). The fetch side
# uses INDICATORS (WB-only) so the WB loop never tries to fetch the sentinel.
ALL_INDICATORS: dict[str, str] = {**INDICATORS, **EXTRA_INDICATORS}

# Codes that reach the payload from `backend/data/curated.csv` rather than from
# a panel column.
CURATED_CODES: tuple[str, ...] = tuple(
    code for code, spec in INDICATOR_REGISTRY.items() if spec["panel_col"] is None
)

# Display label -> registry code. `IMF_RECENT_INDICATORS` is keyed by the
# World Bank display name, which is how the sub-annual refresh used to join to
# the retired `recent_indicator` table; this is what turns that name back into a
# code the series can be keyed on.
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
# The World Bank series above are ANNUAL and published with a 1–2 year lag, so a
# country in the middle of a fast-moving shock (e.g. Argentina inflation) shows a
# badly stale headline. A handful of those indicators DO exist at monthly/quarterly
# frequency from the IMF, so we refresh just those into `indicator_series` at
# their own monthly or quarterly period, beside the WB annual series.
#
# NOTE: the legacy IFS SDMX host (dataservices.imf.org) was RETIRED. The current
# IMF Data API is SDMX 2.1 at api.imf.org/external/sdmx/2.1, where the country
# dimension is ISO-3 (e.g. ARG, USA — see COUNTRY_ROSTER iso3) and data is returned
# as SDMX-ML. Series key order for the CPI dataset is
#   COUNTRY.INDEX_TYPE.COICOP_1999.TYPE_OF_TRANSFORMATION.FREQUENCY
# and IMF PRE-COMPUTES the year-over-year percent change (YOY_PCH_PA_PT), so no
# manual y/y math is needed.
IMF_DATA_ENDPOINT: str = "https://api.imf.org/external/sdmx/2.1/data"

# Map of WB display name (the NICE_NAME label) -> IMF query spec:
#   dataflow — SDMX dataflow id (dataset)
#   key      — dot-separated series key with an "{iso3}" placeholder
#   freq     — observation frequency code stored alongside the value ('M'|'Q'|'A')
#   unit     — unit string persisted to indicator_series
# Only Inflation is wired today. GDP and Unemployment are deliberately NOT included:
# IMF quarterly GDP (QGDP_WCA) is a group-based, multi-attribute cube with no
# pre-computed y/y and patchy emerging-market coverage, and annual national
# accounts (NA_MAIN) is a 14-dimension cube — neither is a clean per-country fetch.
# They can be added here once a dependable series is chosen; the rest of the
# pipeline is indicator-agnostic.
IMF_RECENT_INDICATORS: dict[str, dict[str, str]] = {
    "Inflation (% y/y)": {
        "dataflow": "CPI",                          # IMF.STA Consumer Price Index dataset
        "key": "{iso3}.CPI._T.YOY_PCH_PA_PT.M",     # headline (CPI), all-items (_T), y/y %, monthly
        "freq": "M",
        "unit": "% y/y",
    },
}
