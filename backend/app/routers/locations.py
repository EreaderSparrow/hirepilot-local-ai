"""Structured Location, Address & Postal Code Autocomplete Router.

Supports:
1. Official Google Maps Places Autocomplete & Place Details API (when GOOGLE_MAPS_API_KEY
   is set in .env or saved locally via PUT /api/locations/config).
2. Zero-key live hybrid geocoding combining:
   - Government of Canada Official City & Postal Code Solr endpoints (exact 6-char Canadian
     postal codes like H3B 4W5, FSAs like H2X, and all Québec/Canadian municipalities).
   - OpenStreetMap Nominatim & Komoot Photon address/street/postcode geocoding.
   - Instant built-in offline Canadian/Québec/US gazetteer fallback so autocomplete
     always works even offline.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import unicodedata
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Query
import httpx
from pydantic import BaseModel, Field

import backend.app.database as _db_module

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/locations", tags=["locations"])

HTTP_HEADERS = {
    "User-Agent": "HirePilot-Local-AI/1.0 (Local-Job-Discovery-Geocoder)",
    "Accept": "application/json",
}

CANADIAN_PROVINCES: dict[str, str] = {
    "QC": "Québec",
    "ON": "Ontario",
    "BC": "British Columbia",
    "AB": "Alberta",
    "MB": "Manitoba",
    "SK": "Saskatchewan",
    "NS": "Nova Scotia",
    "NB": "New Brunswick",
    "NL": "Newfoundland and Labrador",
    "PE": "Prince Edward Island",
    "NT": "Northwest Territories",
    "YT": "Yukon",
    "NU": "Nunavut",
}

PROVINCE_NAME_TO_CODE: dict[str, str] = {
    "quebec": "QC",
    "québec": "QC",
    "qc": "QC",
    "pq": "QC",
    "ontario": "ON",
    "on": "ON",
    "british columbia": "BC",
    "colombie-britannique": "BC",
    "colombie britannique": "BC",
    "bc": "BC",
    "alberta": "AB",
    "ab": "AB",
    "manitoba": "MB",
    "mb": "MB",
    "saskatchewan": "SK",
    "sk": "SK",
    "nova scotia": "NS",
    "nouvelle-écosse": "NS",
    "nouvelle ecosse": "NS",
    "ns": "NS",
    "new brunswick": "NB",
    "nouveau-brunswick": "NB",
    "nb": "NB",
    "newfoundland and labrador": "NL",
    "terre-neuve-et-labrador": "NL",
    "nl": "NL",
    "prince edward island": "PE",
    "île-du-prince-édouard": "PE",
    "pe": "PE",
    "pei": "PE",
    "northwest territories": "NT",
    "nt": "NT",
    "yukon": "YT",
    "yt": "YT",
    "nunavut": "NU",
    "nu": "NU",
}

US_STATE_NAME_TO_CODE: dict[str, str] = {
    "california": "CA",
    "new york": "NY",
    "texas": "TX",
    "washington": "WA",
    "massachusetts": "MA",
    "illinois": "IL",
    "florida": "FL",
    "colorado": "CO",
    "georgia": "GA",
    "virginia": "VA",
    "pennsylvania": "PA",
    "north carolina": "NC",
    "new jersey": "NJ",
    "oregon": "OR",
    "michigan": "MI",
    "ohio": "OH",
    "minnesota": "MN",
    "arizona": "AZ",
    "maryland": "MD",
    "utah": "UT",
    "district of columbia": "DC",
}

# Built-in fast gazetteer prioritizing Québec & Canada, plus major North American/Global hubs
BUILTIN_GAZETTEER: list[dict[str, Any]] = [
    {"city": "Montréal", "province_state": "Québec", "province_code": "QC", "country": "Canada", "country_code": "CA", "postal_code": "H3A", "latitude": 45.5017, "longitude": -73.5673, "jobbank_city_id": "22446"},
    {"city": "Québec", "province_state": "Québec", "province_code": "QC", "country": "Canada", "country_code": "CA", "postal_code": "G1R", "latitude": 46.8139, "longitude": -71.2080, "jobbank_city_id": "22437"},
    {"city": "Laval", "province_state": "Québec", "province_code": "QC", "country": "Canada", "country_code": "CA", "postal_code": "H7N", "latitude": 45.5631, "longitude": -73.7124, "jobbank_city_id": "22452"},
    {"city": "Longueuil", "province_state": "Québec", "province_code": "QC", "country": "Canada", "country_code": "CA", "postal_code": "J4H", "latitude": 45.5312, "longitude": -73.5181, "jobbank_city_id": "22445"},
    {"city": "Brossard", "province_state": "Québec", "province_code": "QC", "country": "Canada", "country_code": "CA", "postal_code": "J4Z", "latitude": 45.4584, "longitude": -73.4653, "jobbank_city_id": "22411"},
    {"city": "Gatineau", "province_state": "Québec", "province_code": "QC", "country": "Canada", "country_code": "CA", "postal_code": "J8X", "latitude": 45.4765, "longitude": -75.7013, "jobbank_city_id": "22418"},
    {"city": "Sherbrooke", "province_state": "Québec", "province_code": "QC", "country": "Canada", "country_code": "CA", "postal_code": "J1H", "latitude": 45.4042, "longitude": -71.8929, "jobbank_city_id": "22460"},
    {"city": "Trois-Rivières", "province_state": "Québec", "province_code": "QC", "country": "Canada", "country_code": "CA", "postal_code": "G9A", "latitude": 46.3432, "longitude": -72.5432, "jobbank_city_id": "22467"},
    {"city": "Lévis", "province_state": "Québec", "province_code": "QC", "country": "Canada", "country_code": "CA", "postal_code": "G6V", "latitude": 46.8032, "longitude": -71.1779, "jobbank_city_id": "22426"},
    {"city": "Saint-Laurent", "province_state": "Québec", "province_code": "QC", "country": "Canada", "country_code": "CA", "postal_code": "H4L", "latitude": 45.5088, "longitude": -73.6875, "jobbank_city_id": "22446"},
    {"city": "Dorval", "province_state": "Québec", "province_code": "QC", "country": "Canada", "country_code": "CA", "postal_code": "H9S", "latitude": 45.4488, "longitude": -73.7534, "jobbank_city_id": "22416"},
    {"city": "Pointe-Claire", "province_state": "Québec", "province_code": "QC", "country": "Canada", "country_code": "CA", "postal_code": "H9R", "latitude": 45.4487, "longitude": -73.8167, "jobbank_city_id": "22435"},
    {"city": "Boucherville", "province_state": "Québec", "province_code": "QC", "country": "Canada", "country_code": "CA", "postal_code": "J4B", "latitude": 45.5910, "longitude": -73.4360, "jobbank_city_id": "22410"},
    {"city": "Terrebonne", "province_state": "Québec", "province_code": "QC", "country": "Canada", "country_code": "CA", "postal_code": "J6W", "latitude": 45.7000, "longitude": -73.6333, "jobbank_city_id": "22465"},
    {"city": "Boisbriand", "province_state": "Québec", "province_code": "QC", "country": "Canada", "country_code": "CA", "postal_code": "J7G", "latitude": 45.6167, "longitude": -73.8333, "jobbank_city_id": "22409"},
    {"city": "Mirabel", "province_state": "Québec", "province_code": "QC", "country": "Canada", "country_code": "CA", "postal_code": "J7N", "latitude": 45.6500, "longitude": -74.0833, "jobbank_city_id": "22428"},
    {"city": "Saguenay", "province_state": "Québec", "province_code": "QC", "country": "Canada", "country_code": "CA", "postal_code": "G7H", "latitude": 48.4284, "longitude": -71.0686, "jobbank_city_id": "22414"},
    {"city": "Drummondville", "province_state": "Québec", "province_code": "QC", "country": "Canada", "country_code": "CA", "postal_code": "J2B", "latitude": 45.8833, "longitude": -72.4833, "jobbank_city_id": "22417"},
    {"city": "Saint-Jean-sur-Richelieu", "province_state": "Québec", "province_code": "QC", "country": "Canada", "country_code": "CA", "postal_code": "J3B", "latitude": 45.3071, "longitude": -73.2526, "jobbank_city_id": "22456"},
    {"city": "Toronto", "province_state": "Ontario", "province_code": "ON", "country": "Canada", "country_code": "CA", "postal_code": "M5H", "latitude": 43.6532, "longitude": -79.3832, "jobbank_city_id": "22437"},
    {"city": "Ottawa", "province_state": "Ontario", "province_code": "ON", "country": "Canada", "country_code": "CA", "postal_code": "K1P", "latitude": 45.4215, "longitude": -75.6972, "jobbank_city_id": "22409"},
    {"city": "Vancouver", "province_state": "British Columbia", "province_code": "BC", "country": "Canada", "country_code": "CA", "postal_code": "V6B", "latitude": 49.2827, "longitude": -123.1207},
    {"city": "Calgary", "province_state": "Alberta", "province_code": "AB", "country": "Canada", "country_code": "CA", "postal_code": "T2P", "latitude": 51.0447, "longitude": -114.0719},
    {"city": "Edmonton", "province_state": "Alberta", "province_code": "AB", "country": "Canada", "country_code": "CA", "postal_code": "T5J", "latitude": 53.5461, "longitude": -113.4938},
    {"city": "Waterloo", "province_state": "Ontario", "province_code": "ON", "country": "Canada", "country_code": "CA", "postal_code": "N2L", "latitude": 43.4643, "longitude": -80.5204},
    {"city": "Mississauga", "province_state": "Ontario", "province_code": "ON", "country": "Canada", "country_code": "CA", "postal_code": "L5B", "latitude": 43.5890, "longitude": -79.6441},
    {"city": "Winnipeg", "province_state": "Manitoba", "province_code": "MB", "country": "Canada", "country_code": "CA", "postal_code": "R3C", "latitude": 49.8951, "longitude": -97.1384},
    {"city": "Halifax", "province_state": "Nova Scotia", "province_code": "NS", "country": "Canada", "country_code": "CA", "postal_code": "B3J", "latitude": 44.6488, "longitude": -63.5752},
    {"city": "Victoria", "province_state": "British Columbia", "province_code": "BC", "country": "Canada", "country_code": "CA", "postal_code": "V8W", "latitude": 48.4284, "longitude": -123.3656},
    {"city": "New York", "province_state": "New York", "province_code": "NY", "country": "United States", "country_code": "US", "postal_code": "10001", "latitude": 40.7128, "longitude": -74.0060},
    {"city": "San Francisco", "province_state": "California", "province_code": "CA", "country": "United States", "country_code": "US", "postal_code": "94105", "latitude": 37.7749, "longitude": -122.4194},
    {"city": "Seattle", "province_state": "Washington", "province_code": "WA", "country": "United States", "country_code": "US", "postal_code": "98101", "latitude": 47.6062, "longitude": -122.3321},
    {"city": "Boston", "province_state": "Massachusetts", "province_code": "MA", "country": "United States", "country_code": "US", "postal_code": "02108", "latitude": 42.3601, "longitude": -71.0589},
    {"city": "Paris", "province_state": "Île-de-France", "province_code": "IDF", "country": "France", "country_code": "FR", "postal_code": "75001", "latitude": 48.8566, "longitude": 2.3522},
    {"city": "London", "province_state": "England", "province_code": "ENG", "country": "United Kingdom", "country_code": "GB", "postal_code": "EC1A", "latitude": 51.5072, "longitude": -0.1276},
]

# Canadian FSA prefix -> City/Province quick mapping
CANADIAN_FSA_PREFIX_HINTS: dict[str, tuple[str, str, str]] = {
    "H1": ("Montréal", "Québec", "QC"),
    "H2": ("Montréal", "Québec", "QC"),
    "H3": ("Montréal", "Québec", "QC"),
    "H4": ("Montréal", "Québec", "QC"),
    "H5": ("Montréal", "Québec", "QC"),
    "H7": ("Laval", "Québec", "QC"),
    "H8": ("Montréal", "Québec", "QC"),
    "H9": ("Montréal (West Island)", "Québec", "QC"),
    "J4": ("Longueuil / Brossard", "Québec", "QC"),
    "G1": ("Québec", "Québec", "QC"),
    "G2": ("Québec", "Québec", "QC"),
    "J8": ("Gatineau", "Québec", "QC"),
    "J9": ("Gatineau", "Québec", "QC"),
    "J1": ("Sherbrooke", "Québec", "QC"),
    "G9": ("Trois-Rivières", "Québec", "QC"),
    "M4": ("Toronto", "Ontario", "ON"),
    "M5": ("Toronto", "Ontario", "ON"),
    "M6": ("Toronto", "Ontario", "ON"),
    "K1": ("Ottawa", "Ontario", "ON"),
    "K2": ("Ottawa", "Ontario", "ON"),
    "V5": ("Vancouver", "British Columbia", "BC"),
    "V6": ("Vancouver", "British Columbia", "BC"),
    "T2": ("Calgary", "Alberta", "AB"),
    "T3": ("Calgary", "Alberta", "AB"),
    "T5": ("Edmonton", "Alberta", "AB"),
    "T6": ("Edmonton", "Alberta", "AB"),
}

CANADIAN_POSTAL_RE = re.compile(r"^[A-Za-z]\d[A-Za-z](?:\s*-?\s*\d[A-Za-z]\d)?$")


def fold_accents(text: str) -> str:
    """Normalize accented characters (e.g. 'Montréal, Québec' -> 'montreal, quebec')."""
    if not text:
        return ""
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower()


def format_canadian_postal(raw: str) -> str:
    """Format a 6-char Canadian postal code as 'A1A 1A1' or 3-char FSA as 'A1A'."""
    cleaned = re.sub(r"[^A-Za-z0-9]", "", (raw or "")).upper()
    if len(cleaned) == 6 and re.match(r"^[A-Z]\d[A-Z]\d[A-Z]\d$", cleaned):
        return f"{cleaned[:3]} {cleaned[3:]}"
    if len(cleaned) == 3 and re.match(r"^[A-Z]\d[A-Z]$", cleaned):
        return cleaned
    return (raw or "").strip().upper()


def _get_external_keys_path() -> Path:
    data_dir = Path(getattr(_db_module, "DATA_DIR"))
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir / "external_keys.json"


def load_external_keys() -> dict[str, str]:
    """Load persisted local API keys (off-Git) merged with environment variable fallbacks."""
    saved: dict[str, str] = {}
    path = _get_external_keys_path()
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if isinstance(v, str) and v.strip():
                        saved[k] = v.strip()
        except Exception:
            pass

    return {
        "google_maps_api_key": saved.get("google_maps_api_key")
        or os.getenv("GOOGLE_MAPS_API_KEY", "").strip()
        or os.getenv("VITE_GOOGLE_MAPS_API_KEY", "").strip(),
        "google_maps_key_source": (
            "saved"
            if saved.get("google_maps_api_key")
            else (
                "env"
                if (os.getenv("GOOGLE_MAPS_API_KEY", "").strip() or os.getenv("VITE_GOOGLE_MAPS_API_KEY", "").strip())
                else "none"
            )
        ),
        "jsearch_api_key": saved.get("jsearch_api_key") or os.getenv("JSEARCH_API_KEY", "").strip(),
        "adzuna_app_id": saved.get("adzuna_app_id") or os.getenv("ADZUNA_APP_ID", "").strip(),
        "adzuna_app_key": saved.get("adzuna_app_key") or os.getenv("ADZUNA_APP_KEY", "").strip(),
    }


def save_external_keys(updates: dict[str, Optional[str]]) -> dict[str, str]:
    """Update local external_keys.json without overwriting omitted keys."""
    path = _get_external_keys_path()
    current: dict[str, str] = {}
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                current = {str(k): str(v) for k, v in raw.items() if isinstance(v, str)}
        except Exception:
            current = {}

    for key in ("google_maps_api_key", "jsearch_api_key", "adzuna_app_id", "adzuna_app_key"):
        if key in updates and updates[key] is not None:
            val = updates[key].strip()  # type: ignore[union-attr]
            if val:
                current[key] = val
            else:
                current.pop(key, None)

    path.write_text(json.dumps(current, indent=2), encoding="utf-8")
    return load_external_keys()


class LocationSuggestion(BaseModel):
    place_id: str = ""
    label: str = ""
    street_address: str = ""
    city: str = ""
    province_state: str = ""
    province_code: str = ""
    country: str = ""
    country_code: str = ""
    postal_code: str = ""
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    provider: str = "canada_osm_hybrid"


class LocationAutocompleteResponse(BaseModel):
    provider: str
    google_maps_connected: bool
    suggestions: list[LocationSuggestion] = Field(default_factory=list)


class ExternalKeysConfigOut(BaseModel):
    has_google_maps_key: bool = False
    google_maps_key_source: str = "none"
    active_geocoder: str = "canada_osm_hybrid"
    has_jsearch_key: bool = False
    has_adzuna_keys: bool = False


class ExternalKeysConfigUpdate(BaseModel):
    google_maps_api_key: Optional[str] = None
    jsearch_api_key: Optional[str] = None
    adzuna_app_id: Optional[str] = None
    adzuna_app_key: Optional[str] = None


def _build_label(
    street: str,
    city: str,
    province_state: str,
    province_code: str,
    postal_code: str,
    country: str,
) -> str:
    parts: list[str] = []
    if street:
        parts.append(street)
    if city:
        parts.append(city)
    prov_display = province_code or province_state
    if prov_display and prov_display not in parts:
        parts.append(prov_display)
    if postal_code:
        parts.append(postal_code)
    if country and country not in parts:
        parts.append(country)
    return ", ".join(p for p in parts if p)


def _infer_province_code(country_code: str, state_name: str) -> tuple[str, str]:
    s_clean = (state_name or "").strip()
    if not s_clean:
        return "", ""
    s_low = s_clean.lower()
    cc = (country_code or "").upper()
    if cc == "CA" or s_low in PROVINCE_NAME_TO_CODE:
        code = PROVINCE_NAME_TO_CODE.get(s_low, s_clean[:2].upper() if len(s_clean) == 2 else "")
        canonical_name = CANADIAN_PROVINCES.get(code, s_clean)
        return canonical_name, code
    if cc == "US":
        if len(s_clean) == 2:
            return s_clean.upper(), s_clean.upper()
        code = US_STATE_NAME_TO_CODE.get(s_low, "")
        return s_clean, code
    return s_clean, ""


def _search_builtin_gazetteer(query: str, country_filter: str = "") -> list[LocationSuggestion]:
    q_fold = fold_accents(query.strip())
    if not q_fold:
        return []
    cc_filter = (country_filter or "").strip().upper()
    results: list[LocationSuggestion] = []

    # Check Canadian FSA prefix match (e.g. "H2X", "H3A 1B2")
    raw_alnum = re.sub(r"[^A-Za-z0-9]", "", query.strip()).upper()
    if len(raw_alnum) >= 2 and raw_alnum[:2] in CANADIAN_FSA_PREFIX_HINTS and (not cc_filter or cc_filter in {"CA", "CANADA"}):
        city, prov, prov_cd = CANADIAN_FSA_PREFIX_HINTS[raw_alnum[:2]]
        fmt_pc = format_canadian_postal(query)
        results.append(
            LocationSuggestion(
                place_id=f"ca_fsa:{fmt_pc}",
                label=_build_label("", city, prov, prov_cd, fmt_pc, "Canada"),
                city=city,
                province_state=prov,
                province_code=prov_cd,
                country="Canada",
                country_code="CA",
                postal_code=fmt_pc,
                provider="canada_postal_index",
            )
        )

    for entry in BUILTIN_GAZETTEER:
        if cc_filter and cc_filter not in {entry["country_code"].upper(), fold_accents(entry["country"]).upper()}:
            continue
        hay = fold_accents(
            f"{entry['city']} {entry['province_state']} {entry['province_code']} {entry['country']} {entry.get('postal_code', '')}"
        )
        tokens = [t for t in re.split(r"[\s,]+", q_fold) if t]
        if q_fold in hay or (tokens and all(tok in hay for tok in tokens)):
            results.append(
                LocationSuggestion(
                    place_id=f"gazetteer:{entry['country_code']}:{entry['province_code']}:{fold_accents(entry['city'])}",
                    label=_build_label(
                        "",
                        entry["city"],
                        entry["province_state"],
                        entry["province_code"],
                        "",
                        entry["country"],
                    ),
                    city=entry["city"],
                    province_state=entry["province_state"],
                    province_code=entry["province_code"],
                    country=entry["country"],
                    country_code=entry["country_code"],
                    postal_code=entry.get("postal_code", ""),
                    latitude=entry.get("latitude"),
                    longitude=entry.get("longitude"),
                    provider="builtin_gazetteer",
                )
            )
    return results


async def _fetch_google_places_autocomplete(
    client: httpx.AsyncClient,
    api_key: str,
    query: str,
    country_code: str = "",
    limit: int = 6,
) -> list[LocationSuggestion]:
    """Query official Google Maps Places Autocomplete + Details API when key is configured."""
    params: dict[str, Any] = {
        "input": query,
        "key": api_key,
    }
    if country_code and len(country_code) == 2:
        params["components"] = f"country:{country_code.lower()}"

    resp = await client.get(
        "https://maps.googleapis.com/maps/api/place/autocomplete/json",
        params=params,
    )
    if resp.status_code != 200:
        return []
    data = resp.json()
    if data.get("status") not in {"OK", "ZERO_RESULTS"}:
        logger.warning("Google Places Autocomplete status=%s (%s)", data.get("status"), data.get("error_message", ""))
        return []

    predictions = data.get("predictions") or []
    if not predictions:
        return []

    async def _enrich(pred: dict[str, Any]) -> Optional[LocationSuggestion]:
        pid = str(pred.get("place_id") or "").strip()
        desc = str(pred.get("description") or "").strip()
        if not pid:
            return None
        try:
            det_resp = await client.get(
                "https://maps.googleapis.com/maps/api/place/details/json",
                params={
                    "place_id": pid,
                    "fields": "address_components,formatted_address,geometry,name",
                    "key": api_key,
                },
            )
            if det_resp.status_code == 200 and det_resp.json().get("status") == "OK":
                return _parse_google_place_details(pid, det_resp.json().get("result", {}), fallback_label=desc)
        except Exception:
            pass
        return LocationSuggestion(place_id=pid, label=desc, provider="google_maps")

    enriched = await asyncio.gather(*(_enrich(p) for p in predictions[:limit]))
    return [item for item in enriched if item is not None]


def _parse_google_place_details(
    place_id: str,
    result: dict[str, Any],
    fallback_label: str = "",
) -> LocationSuggestion:
    street_num = ""
    route = ""
    city = ""
    province_state = ""
    province_code = ""
    country = ""
    country_code = ""
    postal_code = ""

    for comp in result.get("address_components") or []:
        if not isinstance(comp, dict):
            continue
        types = set(comp.get("types") or [])
        long_name = str(comp.get("long_name") or "").strip()
        short_name = str(comp.get("short_name") or "").strip()
        if "street_number" in types:
            street_num = long_name
        elif "route" in types:
            route = long_name
        elif "locality" in types or ("sublocality" in types and not city) or ("postal_town" in types and not city):
            city = long_name
        elif "administrative_area_level_1" in types:
            province_state = long_name
            province_code = short_name if len(short_name) <= 3 else ""
        elif "country" in types:
            country = long_name
            country_code = short_name.upper()
        elif "postal_code" in types:
            postal_code = long_name

    if not province_code and province_state:
        province_state, province_code = _infer_province_code(country_code, province_state)
    elif country_code == "CA" and province_code in CANADIAN_PROVINCES:
        province_state = CANADIAN_PROVINCES[province_code]

    street = f"{street_num} {route}".strip()
    geom = (result.get("geometry") or {}).get("location") or {}
    lat = float(geom["lat"]) if isinstance(geom.get("lat"), (int, float)) else None
    lng = float(geom["lng"]) if isinstance(geom.get("lng"), (int, float)) else None
    formatted = str(result.get("formatted_address") or fallback_label or "").strip()

    return LocationSuggestion(
        place_id=place_id,
        label=formatted or _build_label(street, city, province_state, province_code, postal_code, country),
        street_address=street,
        city=city,
        province_state=province_state,
        province_code=province_code,
        country=country,
        country_code=country_code,
        postal_code=format_canadian_postal(postal_code) if country_code == "CA" and postal_code else postal_code,
        latitude=lat,
        longitude=lng,
        provider="google_maps",
    )


async def _fetch_canada_jobbank_solr(
    client: httpx.AsyncClient,
    query: str,
    limit: int = 5,
) -> list[LocationSuggestion]:
    """Query Gov of Canada Job Bank Solr for exact Canadian postal codes & municipalities."""
    q_clean = query.strip()
    results: list[LocationSuggestion] = []
    try:
        if CANADIAN_POSTAL_RE.match(q_clean) or (
            len(q_clean) >= 3 and re.match(r"^[A-Za-z]\d[A-Za-z]", q_clean)
        ):
            compact = re.sub(r"[^A-Za-z0-9]", "", q_clean).upper()
            solr_q = f"{compact}*" if len(compact) < 6 else compact
            r = await client.get(
                "https://www.jobbank.gc.ca/core/ta-postalcode/select",
                params={"q": solr_q, "wt": "json", "rows": limit},
            )
            if r.status_code == 200:
                for doc in (r.json().get("response") or {}).get("docs") or []:
                    pc = format_canadian_postal(str(doc.get("postalcode") or ""))
                    city = str(doc.get("city_name") or "").strip()
                    prov_cd = str(doc.get("province_cd") or "").strip().upper()
                    prov_name = CANADIAN_PROVINCES.get(prov_cd, prov_cd)
                    results.append(
                        LocationSuggestion(
                            place_id=f"gc_postal:{pc}:{doc.get('city_id', '')}",
                            label=_build_label("", city, prov_name, prov_cd, pc, "Canada"),
                            city=city,
                            province_state=prov_name,
                            province_code=prov_cd,
                            country="Canada",
                            country_code="CA",
                            postal_code=pc,
                            latitude=float(doc["latitude"]) if isinstance(doc.get("latitude"), (int, float)) else None,
                            longitude=float(doc["longitude"]) if isinstance(doc.get("longitude"), (int, float)) else None,
                            provider="canada_gov_geocoder",
                        )
                    )
        else:
            r = await client.get(
                "https://www.jobbank.gc.ca/core/ta-cityprovsuggest_en/select",
                params={"q": q_clean, "fq": "NOT postalcode_cnt:0", "wt": "json", "rows": limit},
            )
            if r.status_code == 200:
                for doc in (r.json().get("response") or {}).get("docs") or []:
                    city = str(doc.get("name") or "").strip()
                    prov_cd = str(doc.get("province_cd") or "").strip().upper()
                    prov_name = CANADIAN_PROVINCES.get(prov_cd, str(doc.get("province_name") or prov_cd))
                    results.append(
                        LocationSuggestion(
                            place_id=f"gc_city:{doc.get('city_id', city)}",
                            label=_build_label("", city, prov_name, prov_cd, "", "Canada"),
                            city=city,
                            province_state=prov_name,
                            province_code=prov_cd,
                            country="Canada",
                            country_code="CA",
                            latitude=float(doc["latitude"]) if isinstance(doc.get("latitude"), (int, float)) else None,
                            longitude=float(doc["longitude"]) if isinstance(doc.get("longitude"), (int, float)) else None,
                            provider="canada_gov_geocoder",
                        )
                    )
    except Exception as exc:
        logger.debug("Canada Solr geocoder skipped: %s", exc)
    return results


async def _fetch_nominatim_and_photon(
    client: httpx.AsyncClient,
    query: str,
    country_code: str = "",
    limit: int = 6,
) -> list[LocationSuggestion]:
    """Query OpenStreetMap Nominatim & Komoot Photon for full street addresses, cities & postal codes."""
    results: list[LocationSuggestion] = []

    async def _run_nominatim() -> list[LocationSuggestion]:
        out: list[LocationSuggestion] = []
        try:
            params: dict[str, Any] = {
                "q": query,
                "format": "json",
                "addressdetails": 1,
                "limit": limit,
            }
            if country_code and len(country_code) == 2:
                params["countrycodes"] = country_code.lower()
            r = await client.get("https://nominatim.openstreetmap.org/search", params=params)
            if r.status_code != 200 or not isinstance(r.json(), list):
                return out
            for item in r.json():
                addr = item.get("address") if isinstance(item.get("address"), dict) else {}
                cc = str(addr.get("country_code") or "").upper()
                country = str(addr.get("country") or ("Canada" if cc == "CA" else "")).strip()
                house = str(addr.get("house_number") or "").strip()
                road = str(addr.get("road") or "").strip()
                street = f"{house} {road}".strip()
                city = str(
                    addr.get("city")
                    or addr.get("town")
                    or addr.get("municipality")
                    or addr.get("village")
                    or addr.get("suburb")
                    or item.get("name")
                    or ""
                ).strip()
                raw_state = str(addr.get("state") or addr.get("province") or addr.get("region") or "").strip()
                prov_name, prov_cd = _infer_province_code(cc, raw_state)
                iso_lvl = str(addr.get("ISO3166-2-lvl4") or "")
                if not prov_cd and "-" in iso_lvl:
                    prov_cd = iso_lvl.split("-", 1)[1].upper()
                raw_pc = str(addr.get("postcode") or "").strip()
                pc = format_canadian_postal(raw_pc) if cc == "CA" and raw_pc else raw_pc

                lat = float(item["lat"]) if item.get("lat") is not None else None
                lon = float(item["lon"]) if item.get("lon") is not None else None
                label = _build_label(street, city, prov_name, prov_cd, pc, country) or str(item.get("display_name") or "")
                if label:
                    out.append(
                        LocationSuggestion(
                            place_id=f"osm:{item.get('place_id', label)}",
                            label=label,
                            street_address=street,
                            city=city,
                            province_state=prov_name,
                            province_code=prov_cd,
                            country=country,
                            country_code=cc,
                            postal_code=pc,
                            latitude=lat,
                            longitude=lon,
                            provider="openstreetmap",
                        )
                    )
        except Exception as exc:
            logger.debug("Nominatim autocomplete skipped: %s", exc)
        return out

    async def _run_photon() -> list[LocationSuggestion]:
        out: list[LocationSuggestion] = []
        try:
            r = await client.get(
                "https://photon.komoot.io/api/",
                params={"q": query, "limit": limit},
            )
            if r.status_code != 200:
                return out
            for feat in (r.json().get("features") or []):
                props = feat.get("properties") if isinstance(feat.get("properties"), dict) else {}
                cc = str(props.get("countrycode") or "").upper()
                if country_code and len(country_code) == 2 and cc and cc != country_code.upper():
                    continue
                country = str(props.get("country") or "").strip()
                house = str(props.get("housenumber") or "").strip()
                road = str(props.get("street") or "").strip()
                street = f"{house} {road}".strip()
                city = str(props.get("city") or props.get("district") or props.get("name") or "").strip()
                raw_state = str(props.get("state") or "").strip()
                prov_name, prov_cd = _infer_province_code(cc, raw_state)
                raw_pc = str(props.get("postcode") or "").strip()
                pc = format_canadian_postal(raw_pc) if cc == "CA" and raw_pc else raw_pc
                coords = (feat.get("geometry") or {}).get("coordinates") or []
                lon = float(coords[0]) if len(coords) >= 2 and isinstance(coords[0], (int, float)) else None
                lat = float(coords[1]) if len(coords) >= 2 and isinstance(coords[1], (int, float)) else None
                label = _build_label(street, city, prov_name, prov_cd, pc, country)
                if label:
                    out.append(
                        LocationSuggestion(
                            place_id=f"photon:{props.get('osm_id', label)}",
                            label=label,
                            street_address=street,
                            city=city,
                            province_state=prov_name,
                            province_code=prov_cd,
                            country=country,
                            country_code=cc,
                            postal_code=pc,
                            latitude=lat,
                            longitude=lon,
                            provider="photon_osm",
                        )
                    )
        except Exception as exc:
            logger.debug("Photon autocomplete skipped: %s", exc)
        return out

    nom_res, pho_res = await asyncio.gather(_run_nominatim(), _run_photon())
    results.extend(nom_res)
    results.extend(pho_res)
    return results


@router.get("/config", response_model=ExternalKeysConfigOut)
def get_locations_and_sources_config() -> ExternalKeysConfigOut:
    """Return masked configuration status for Google Maps and optional job aggregator API keys."""
    keys = load_external_keys()
    has_gmaps = bool(keys["google_maps_api_key"])
    return ExternalKeysConfigOut(
        has_google_maps_key=has_gmaps,
        google_maps_key_source=keys["google_maps_key_source"],
        active_geocoder="google_maps" if has_gmaps else "canada_osm_hybrid",
        has_jsearch_key=bool(keys["jsearch_api_key"]),
        has_adzuna_keys=bool(keys["adzuna_app_id"] and keys["adzuna_app_key"]),
    )


@router.put("/config", response_model=ExternalKeysConfigOut)
def update_locations_and_sources_config(payload: ExternalKeysConfigUpdate) -> ExternalKeysConfigOut:
    """Save Google Maps Places API key and/or JSearch/Adzuna API keys locally off-Git."""
    save_external_keys(payload.model_dump(exclude_none=True))
    return get_locations_and_sources_config()


@router.get("/autocomplete", response_model=LocationAutocompleteResponse)
async def autocomplete_locations(
    q: str = Query(..., min_length=1, max_length=160),
    country: Optional[str] = Query(default=None),
    limit: int = Query(default=7, ge=1, le=15),
) -> LocationAutocompleteResponse:
    """Suggest structured addresses, cities, provinces/states, and postal codes."""
    query = q.strip()
    country_raw = (country or "").strip()
    cc = ""
    if country_raw:
        c_low = fold_accents(country_raw)
        if c_low in {"ca", "can", "canada"}:
            cc = "CA"
        elif c_low in {"us", "usa", "united states", "etats-unis"}:
            cc = "US"
        elif c_low in {"fr", "france"}:
            cc = "FR"
        elif c_low in {"gb", "uk", "united kingdom"}:
            cc = "GB"
        elif len(country_raw) == 2:
            cc = country_raw.upper()

    keys = load_external_keys()
    gmaps_key = keys["google_maps_api_key"]

    suggestions: list[LocationSuggestion] = []
    active_provider = "canada_osm_hybrid"

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(4.5, connect=2.5),
        headers=HTTP_HEADERS,
        follow_redirects=True,
    ) as client:
        if gmaps_key:
            gmaps_results = await _fetch_google_places_autocomplete(
                client,
                api_key=gmaps_key,
                query=query,
                country_code=cc,
                limit=limit,
            )
            if gmaps_results:
                suggestions.extend(gmaps_results)
                active_provider = "google_maps"

        if not suggestions:
            tasks: list[asyncio.Task[list[LocationSuggestion]]] = [
                asyncio.create_task(_fetch_nominatim_and_photon(client, query, country_code=cc, limit=limit)),
            ]
            if not cc or cc == "CA":
                tasks.append(asyncio.create_task(_fetch_canada_jobbank_solr(client, query, limit=5)))
            live_batches = await asyncio.gather(*tasks, return_exceptions=True)
            # Prioritize Canada gov exact matches when searching Canadian cities/postal codes
            for batch in reversed(live_batches):
                if isinstance(batch, list):
                    suggestions.extend(batch)

    # Always merge offline gazetteer matches so key Québec/Canada cities never miss
    gazetteer_matches = _search_builtin_gazetteer(query, country_filter=cc)
    suggestions.extend(gazetteer_matches)

    # Deduplicate by normalized (street, city, province_code, postal_code, country_code)
    deduped: list[LocationSuggestion] = []
    seen: set[str] = set()
    for item in suggestions:
        dedup_key = fold_accents(
            f"{item.street_address}|{item.city}|{item.province_code or item.province_state}|{item.postal_code}|{item.country_code or item.country}"
        )
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        deduped.append(item)
        if len(deduped) >= limit:
            break

    return LocationAutocompleteResponse(
        provider=active_provider,
        google_maps_connected=bool(gmaps_key),
        suggestions=deduped,
    )
