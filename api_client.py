"""
api_client.py - Radio Passport (GIN446 Group 06)

Thin wrapper around the Radio Browser API (https://api.radio-browser.info).
Every public function returns plain dicts/lists containing only the fields
the app actually uses, so the rest of the app never touches raw API data.
"""

import logging
import time

import requests

BASE_URL = "https://de1.api.radio-browser.info/json/"
TIMEOUT = 5  # seconds
HEADERS = {"User-Agent": "RadioPassport/1.0 (GIN446 Group 06)"}

PAGE_SIZE = 30
CACHE_SECONDS = 24 * 60 * 60  # country and genre lists rarely change

# Countries whose stations are never shown, listed or played anywhere in the app
# (Antarctica, Bouvet Island, French Southern Territories).
BLOCKED_COUNTRY_CODES = {"AQ", "BV", "TF"}

# Only these fields are passed on to the rest of the app.
STATION_FIELDS = (
    "stationuuid",
    "name",
    "url_resolved",
    "favicon",
    "country",
    "countrycode",
    "tags",
    "language",
    "codec",
    "bitrate",
    "votes",
    "clickcount",
    "lastcheckok",
    "homepage",
)

logger = logging.getLogger(__name__)

# In-memory cache: key -> (time saved, data). Lives as long as the server runs.
_cache = {}


class ApiError(Exception):
    """Raised when the Radio Browser API can't be reached or returns an error."""


# --------------------------------------------------------------------------- #
# Internal helpers
# --------------------------------------------------------------------------- #
def _get(path, params=None):
    """GET BASE_URL + path and return the decoded JSON.

    Raises ApiError on timeouts, connection problems, HTTP errors
    or invalid JSON.
    """
    url = BASE_URL + path.lstrip("/")
    try:
        response = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.Timeout as exc:
        raise ApiError(f"Radio Browser timed out after {TIMEOUT}s ({path})") from exc
    except requests.exceptions.HTTPError as exc:
        raise ApiError(f"Radio Browser returned HTTP {response.status_code} ({path})") from exc
    except requests.exceptions.RequestException as exc:
        raise ApiError(f"Could not reach Radio Browser ({path}): {exc}") from exc
    except ValueError as exc:  # response.json() failed
        raise ApiError(f"Radio Browser sent invalid JSON ({path})") from exc


def _clean_station(raw):
    """Keep only the fields the app uses from a raw station dict."""
    return {field: raw.get(field) for field in STATION_FIELDS}


def is_blocked(station):
    """True if a station belongs to a blocked country (by code or by name)."""
    code = (station.get("countrycode") or "").strip().upper()
    name = (station.get("country") or "").lower()
    return code in BLOCKED_COUNTRY_CODES or "antarctic" in name


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def search_stations(name="", countrycode="", tag="", page=1,
                    order="votes", reverse=True, limit=PAGE_SIZE):
    """Search stations, 30 per page. Empty filters are ignored.

    `limit` defaults to PAGE_SIZE. Routes may pass PAGE_SIZE + 1 to find
    out whether a next page exists; the offset always uses PAGE_SIZE.

    Returns a list of cleaned station dicts (possibly empty).
    """
    page = max(int(page or 1), 1)
    params = {
        "is_https": "true",
        "hidebroken": "true",
        "limit": limit,
        "offset": (page - 1) * PAGE_SIZE,
        "order": order,
        "reverse": "true" if reverse else "false",
    }
    if name:
        params["name"] = name
    if countrycode:
        params["countrycode"] = countrycode.upper()
    if tag:
        params["tag"] = tag

    stations = _get("stations/search", params)
    return [_clean_station(s) for s in stations if not is_blocked(s)]


def _cached(key, loader):
    """Return cached data for `key`, calling loader() when missing or expired.

    If the API fails but an older copy exists, the older copy is used,
    so the lists keep working during a short outage.
    """
    now = time.time()
    hit = _cache.get(key)
    if hit and now - hit[0] < CACHE_SECONDS:
        return hit[1]
    try:
        data = loader()
    except ApiError:
        if hit:
            logger.warning("Radio Browser unavailable, using older %s list", key)
            return hit[1]
        raise
    if data:  # never cache an empty list for 24 hours
        _cache[key] = (now, data)
    return data


def clear_cache():
    """Empty the cache (useful in tests or after changing CACHE_SECONDS)."""
    _cache.clear()


def _load_countries():
    raw = _get("countries", {"order": "stationcount", "reverse": "true"})
    countries, seen = [], set()
    for c in raw:
        code = (c.get("iso_3166_1") or "").strip().upper()
        name = (c.get("name") or "").strip()
        if (len(code) != 2 or not name or code in seen
                or code in BLOCKED_COUNTRY_CODES):
            continue
        seen.add(code)
        countries.append({
            "name": name,
            "iso_3166_1": code,
            "stationcount": c.get("stationcount") or 0,
        })
    return countries


def get_countries():
    """Return countries sorted by station count, most stations first (cached).

    Each item: {"name": str, "iso_3166_1": str, "stationcount": int}
    """
    return _cached("countries", _load_countries)


def popular_countries(n=8):
    """Return the n countries with the most stations (from the cached list)."""
    return get_countries()[:n]


def get_country_name(code):
    """Return the country name for a 2-letter code, or None if unknown."""
    code = (code or "").upper()
    for c in get_countries():
        if c["iso_3166_1"] == code:
            return c["name"]
    return None


def _load_genres():
    raw = _get("tags", {
        "order": "stationcount",
        "reverse": "true",
        "hidebroken": "true",
        "limit": 50,
    })
    return [
        {"name": t["name"].strip(), "stationcount": t.get("stationcount") or 0}
        for t in raw
        if (t.get("name") or "").strip()
    ]


def get_genres():
    """Return the 50 most common tags (genres), most stations first (cached).

    Each item: {"name": str, "stationcount": int}
    """
    return _cached("genres", _load_genres)


def get_station(uuid):
    """Return one cleaned station dict, or None if the UUID isn't found."""
    if not uuid:
        return None
    results = _get(f"stations/byuuid/{uuid}")
    if not results or is_blocked(results[0]):
        return None
    return _clean_station(results[0])


def register_click(uuid):
    """Tell Radio Browser a station was played (counts toward clickcount).

    Failures are logged only, never raised, because the user
    shouldn't notice if this fails.
    """
    try:
        _get(f"url/{uuid}")
    except ApiError as exc:
        logger.warning("register_click failed for %s: %s", uuid, exc)


def get_random_station():
    """Return one random working HTTPS station for the roulette feature.

    Returns a cleaned station dict with the keys in STATION_FIELDS
    (stationuuid, name, url_resolved, favicon, country, ...), or None
    if the API returned nothing. Raises ApiError if the API is unreachable.
    """
    # Ask for a few, so one from a blocked country can be skipped.
    stations = _get("stations/search", {
        "is_https": "true",
        "hidebroken": "true",
        "order": "random",
        "limit": 5,
    })
    for s in stations:
        if not is_blocked(s):
            return _clean_station(s)
    return None