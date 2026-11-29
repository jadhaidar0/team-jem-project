"""
api_client.py - Radio Passport (GIN446 Group 06)

Thin wrapper around the Radio Browser API (https://api.radio-browser.info).
Every public function returns plain dicts/lists containing only the fields
the app actually uses, so the rest of the app never touches raw API data.
"""

import logging

import requests

BASE_URL = "https://de1.api.radio-browser.info/json/"
TIMEOUT = 5  # seconds
HEADERS = {"User-Agent": "RadioPassport/1.0 (GIN446 Group 06)"}

PAGE_SIZE = 30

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
    return [_clean_station(s) for s in stations]


def get_countries():
    """Return countries sorted by station count, most stations first.

    Each item: {"name": str, "iso_3166_1": str, "stationcount": int}
    """
    return _get("countries", {"order": "stationcount", "reverse": "true"})


def get_genres():
    """Return the 50 most common tags (genres), most stations first.

    Each item: {"name": str, "stationcount": int}
    """
    return _get("tags", {
        "order": "stationcount",
        "reverse": "true",
        "hidebroken": "true",
        "limit": 50,
    })


def get_station(uuid):
    """Return one cleaned station dict, or None if the UUID isn't found."""
    if not uuid:
        return None
    results = _get(f"stations/byuuid/{uuid}")
    if not results:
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
    stations = _get("stations/search", {
        "is_https": "true",
        "hidebroken": "true",
        "order": "random",
        "limit": 1,
    })
    return _clean_station(stations[0]) if stations else None