"""The country roster (the run's universe), its lookups, and each country's declared monetary regime.

Literals only, no backend imports, so any module can import it without a cycle.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Monetary regime: declared, since the IMF's AREAER classification exists only as a PDF table.
# ---------------------------------------------------------------------------
# The scorer is told it first, because a policy rate or a deficit reads differently under a peg.
#   regime       - what the exchange rate actually does
#   sovereignty  - full | constrained | none: whether the country can set policy for its own conditions

_EURO = {"regime": "shared currency (euro area)", "sovereignty": "none"}
_FLOAT = {"regime": "own currency, floating", "sovereignty": "full"}
_USD_PEG = {"regime": "conventional peg to the US dollar", "sovereignty": "constrained"}

MONETARY_REGIME: dict[str, dict[str, str]] = {
    # --- Euro area: the policy rate is set in Frankfurt for the whole area ---
    "AT": _EURO, "BE": _EURO, "DE": _EURO, "ES": _EURO, "FI": _EURO,
    "FR": _EURO, "GR": _EURO, "IE": _EURO, "IT": _EURO, "NL": _EURO,
    "PT": _EURO,

    # --- Pegged, to varying degrees of hardness -----------------------------
    # A currency board: the rate is defended mechanically, so there is no domestic policy rate.
    "HK": {"regime": "currency board (linked to the US dollar)", "sovereignty": "none"},
    # Conventional dollar pegs: the rate follows the Fed and fiscal policy carries the adjustment.
    "AE": _USD_PEG, "QA": _USD_PEG, "SA": _USD_PEG,
    # A basket peg with unpublished weights, an opacity the `information` reading also carries.
    "KW": {"regime": "peg to an undisclosed currency basket", "sovereignty": "constrained"},
    # ERM II's narrow band against the euro: it follows ECB decisions without a vote on them.
    "DK": {"regime": "peg to the euro (ERM II)", "sovereignty": "constrained"},
    # MAS targets a band for the trade-weighted dollar instead of setting an interest rate.
    "SG": {"regime": "managed exchange rate as the policy instrument",
           "sovereignty": "constrained"},
    # A managed float against an undisclosed basket, with capital controls.
    "CN": {"regime": "managed float against a basket, with capital controls",
           "sovereignty": "constrained"},

    # --- Own currency, own policy rate --------------------------------------
    # Includes heavily managed floats (Egypt, India, Türkiye): the instrument is still theirs.
    "AU": _FLOAT, "BR": _FLOAT, "CA": _FLOAT, "CH": _FLOAT, "CL": _FLOAT,
    "CO": _FLOAT, "CZ": _FLOAT, "EG": _FLOAT, "GB": _FLOAT, "HU": _FLOAT,
    "ID": _FLOAT, "IL": _FLOAT, "IN": _FLOAT, "JP": _FLOAT, "KR": _FLOAT,
    "MX": _FLOAT, "MY": _FLOAT, "NO": _FLOAT, "NZ": _FLOAT, "PE": _FLOAT,
    "PH": _FLOAT, "PL": _FLOAT, "RU": _FLOAT, "SE": _FLOAT, "TH": _FLOAT,
    "TR": _FLOAT, "TW": _FLOAT, "US": _FLOAT, "ZA": _FLOAT,
}

# ---------------------------------------------------------------------------
# Country roster: the only place countries are defined.
# ---------------------------------------------------------------------------
# Every country in the MSCI Developed and Emerging Markets indices, plus Russia: MSCI decides scope,
# not case-by-case judgement. Seeded into `country` every run (feeds.upsert_countries), which the frontend reads.
#   name    - display name, also written to country.name
#   iso2    - World Bank query code and the database primary key
#   iso3    - OWID / IMF join key
#   tier    - DM | EM | Special: why the entry is here
#   lat/lng - map marker position, seeded to country.lat/country.lng
# ---------------------------------------------------------------------------

COUNTRY_ROSTER: list[dict[str, str | float]] = [
    # --- MSCI Developed Markets (23) ---------------------------------------
    {"name": "Australia",             "iso2": "AU", "iso3": "AUS", "tier": "DM", "lat": -24.6809, "lng": 134.53},
    {"name": "Austria",               "iso2": "AT", "iso3": "AUT", "tier": "DM", "lat": 47.6082,  "lng": 14.3738},
    {"name": "Belgium",               "iso2": "BE", "iso3": "BEL", "tier": "DM", "lat": 50.6003,  "lng": 4.7},
    {"name": "Canada",                "iso2": "CA", "iso3": "CAN", "tier": "DM", "lat": 60.9215,  "lng": -108.007},
    {"name": "Denmark",               "iso2": "DK", "iso3": "DNK", "tier": "DM", "lat": 55.6761,  "lng": 10.5683},
    {"name": "Finland",               "iso2": "FI", "iso3": "FIN", "tier": "DM", "lat": 63.3,     "lng": 25.62},
    {"name": "France",                "iso2": "FR", "iso3": "FRA", "tier": "DM", "lat": 46.6,     "lng": 2.0},
    {"name": "Germany",               "iso2": "DE", "iso3": "DEU", "tier": "DM", "lat": 51.2,     "lng": 10.5},
    {"name": "Hong Kong SAR, China",  "iso2": "HK", "iso3": "HKG", "tier": "DM", "lat": 22.3193,  "lng": 114.1694},
    {"name": "Ireland",               "iso2": "IE", "iso3": "IRL", "tier": "DM", "lat": 52.8,     "lng": -8.0},
    {"name": "Israel",                "iso2": "IL", "iso3": "ISR", "tier": "DM", "lat": 31.0,     "lng": 35.0},
    {"name": "Italy",                 "iso2": "IT", "iso3": "ITA", "tier": "DM", "lat": 42.6,     "lng": 12.8},
    {"name": "Japan",                 "iso2": "JP", "iso3": "JPN", "tier": "DM", "lat": 36.5,     "lng": 139.2},
    {"name": "Netherlands",           "iso2": "NL", "iso3": "NLD", "tier": "DM", "lat": 52.25,    "lng": 5.7},
    {"name": "New Zealand",           "iso2": "NZ", "iso3": "NZL", "tier": "DM", "lat": -41.5,    "lng": 173.0},
    {"name": "Norway",                "iso2": "NO", "iso3": "NOR", "tier": "DM", "lat": 61.2,     "lng": 8.7},
    {"name": "Portugal",              "iso2": "PT", "iso3": "PRT", "tier": "DM", "lat": 39.7,     "lng": -8.0},
    {"name": "Singapore",             "iso2": "SG", "iso3": "SGP", "tier": "DM", "lat": 1.3521,   "lng": 103.8198},
    {"name": "Spain",                 "iso2": "ES", "iso3": "ESP", "tier": "DM", "lat": 39.4,     "lng": -4.8},
    {"name": "Sweden",                "iso2": "SE", "iso3": "SWE", "tier": "DM", "lat": 59.65,    "lng": 14.5},
    {"name": "Switzerland",           "iso2": "CH", "iso3": "CHE", "tier": "DM", "lat": 46.75,    "lng": 8.0},
    {"name": "United Kingdom",        "iso2": "GB", "iso3": "GBR", "tier": "DM", "lat": 54.75,    "lng": -3.5},
    {"name": "United States",         "iso2": "US", "iso3": "USA", "tier": "DM", "lat": 39.75,    "lng": -100.5},

    # --- MSCI Emerging Markets (24) ----------------------------------------
    {"name": "Brazil",                "iso2": "BR", "iso3": "BRA", "tier": "EM", "lat": -10.3,    "lng": -53.3},
    {"name": "Chile",                 "iso2": "CL", "iso3": "CHL", "tier": "EM", "lat": -31.8,    "lng": -71.1},
    {"name": "China",                 "iso2": "CN", "iso3": "CHN", "tier": "EM", "lat": 35.0,     "lng": 105.0},
    {"name": "Colombia",              "iso2": "CO", "iso3": "COL", "tier": "EM", "lat": 4.0,      "lng": -73.0},
    {"name": "Czechia",               "iso2": "CZ", "iso3": "CZE", "tier": "EM", "lat": 49.82,    "lng": 15.47},
    {"name": "Egypt",                 "iso2": "EG", "iso3": "EGY", "tier": "EM", "lat": 26.2,     "lng": 29.3},
    {"name": "Greece",                "iso2": "GR", "iso3": "GRC", "tier": "EM", "lat": 39.0,     "lng": 22.3},
    {"name": "Hungary",               "iso2": "HU", "iso3": "HUN", "tier": "EM", "lat": 47.15,    "lng": 19.5},
    {"name": "India",                 "iso2": "IN", "iso3": "IND", "tier": "EM", "lat": 22.35,    "lng": 78.5},
    {"name": "Indonesia",             "iso2": "ID", "iso3": "IDN", "tier": "EM", "lat": -2.5,     "lng": 118.0},
    {"name": "Kuwait",                "iso2": "KW", "iso3": "KWT", "tier": "EM", "lat": 29.31,    "lng": 47.48},
    {"name": "Malaysia",              "iso2": "MY", "iso3": "MYS", "tier": "EM", "lat": 4.5,      "lng": 102.2},
    {"name": "Mexico",                "iso2": "MX", "iso3": "MEX", "tier": "EM", "lat": 23.6,     "lng": -102.0},
    {"name": "Peru",                  "iso2": "PE", "iso3": "PER", "tier": "EM", "lat": -7.0,     "lng": -75.0},
    {"name": "Philippines",           "iso2": "PH", "iso3": "PHL", "tier": "EM", "lat": 13.0,     "lng": 122.5},
    {"name": "Poland",                "iso2": "PL", "iso3": "POL", "tier": "EM", "lat": 52.2297,  "lng": 19.0},
    {"name": "Qatar",                 "iso2": "QA", "iso3": "QAT", "tier": "EM", "lat": 25.2854,  "lng": 51.031},
    {"name": "Saudi Arabia",          "iso2": "SA", "iso3": "SAU", "tier": "EM", "lat": 25.56,    "lng": 42.35},
    {"name": "South Africa",          "iso2": "ZA", "iso3": "ZAF", "tier": "EM", "lat": -28.9,    "lng": 25.0},
    {"name": "South Korea",           "iso2": "KR", "iso3": "KOR", "tier": "EM", "lat": 36.6,     "lng": 127.83},
    {"name": "Taiwan",                "iso2": "TW", "iso3": "TWN", "tier": "EM", "lat": 23.7,     "lng": 120.96},
    {"name": "Thailand",              "iso2": "TH", "iso3": "THA", "tier": "EM", "lat": 15.0,     "lng": 101.0},
    {"name": "Turkey",                "iso2": "TR", "iso3": "TUR", "tier": "EM", "lat": 39.3,     "lng": 35.3},
    {"name": "United Arab Emirates",  "iso2": "AE", "iso3": "ARE", "tier": "EM", "lat": 24.0,     "lng": 54.0},

    # --- Outside both indices (1) ------------------------------------------
    # Unclassified by MSCI, kept for its weight in energy and commodity markets and its volume of
    # risk news; the news decides its conflict points and its UNINVESTABLE badge like any other country's.
    {"name": "Russia",                "iso2": "RU", "iso3": "RUS", "tier": "Special", "lat": 64.7, "lng": 97.7},
]

# Convenience lookups derived from the roster.
ISO3_BY_ISO2: dict[str, str] = {c["iso2"]: c["iso3"] for c in COUNTRY_ROSTER}
COUNTRY_NAME_BY_ISO2: dict[str, str] = {c["iso2"]: c["name"] for c in COUNTRY_ROSTER}
TIER_BY_ISO2: dict[str, str] = {c["iso2"]: c["tier"] for c in COUNTRY_ROSTER}

# The five countries `etl --test-set` runs, the ones the series were verified on (docs/series-integrity.md).
TEST_SET: tuple[str, ...] = ("US", "PT", "KW", "HK", "TW")
