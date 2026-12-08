"""
api_client.py - Radio Passport (GIN446 Group 06)

Thin wrapper around the Radio Browser API (https://api.radio-browser.info).
Every public function returns plain dicts/lists containing only the fields
the app actually uses, so the rest of the app never touches raw API data.
"""

import logging #logging writes warnings into a log in the terminal where the server is running instead of crashing or showing errors to the user
import random #it is used to pick a random backup mirror
import time #imported to detect time and compare it to cache_seconds
from urllib.parse import urlparse #pulls the host name (de1.api.radio-browser.info) from the base url

import requests #python library to be able to talk to the API

BASE_URL = "https://de1.api.radio-browser.info/json/" #this is the API's base URL 
TIMEOUT = 5  # a 5 second timeout rule for connection or reply, 
HEADERS = {"User-Agent": "RadioPassport/1.0 (GIN446 Group 06)"} #header information sent to server to identify us.

# Backup mirrors, used when the live list (/json/servers) can't be fetched.
FALLBACK_SERVERS = (
    "de1.api.radio-browser.info",
    "de2.api.radio-browser.info",
    "fi1.api.radio-browser.info",
)

PAGE_SIZE = 30 #30 results per page
CACHE_SECONDS = 24 * 60 * 60  # country and genre lists rarely change, 24 hour cache

# Countries whose stations are never shown, listed or played anywhere in the app
# (Antarctica, Bouvet Island, French Southern Territories).
BLOCKED_COUNTRY_CODES = {"AQ", "BV", "TF","IL"} #Antarctica had inappropriate content from the server API so it was blocked. IL was also blocked

# Only these fields are passed on to the rest of the app.
STATION_FIELDS = (
    "stationuuid", #the server returns a unique id from every station called the uuid
    "name", #station name
    "url_resolved", #the direct audio stream address as https://../live.mp3
    "favicon", #logo image of the station, sometimes it comes back as empty
    "country", #full country name
    "countrycode", #2-letter ISO code, ex: LB, CA...
    "tags", #comma-separated genres
    "language", #comma separated languages
    "codec", #audio format as MP3 or AAC
    "bitrate", #sound quality in kbps
    "votes", #upvotes on radio browser
    "clickcount", #upvotes on radio browser
    "lastcheckok", #this removes the broken links, it is actually useless since we always search using hidebroken=true
    "homepage", #the station's website
)

logger = logging.getLogger(__name__)

# In-memory cache: key -> (time saved, data). Lives as long as the server runs.
_cache = {}
# since the cache memory is for 24 hours, the first request calls the API and stores a timestamp and a three keys: countries genres and servers, used later in get servers...
# the information stay in cache for 24 hours, any request in within will refer to cache
# after 24 hours, the memory remains in cache, but now it becomes older than cache_seconds, the API is called again, it either returns with an answer or if the API is down it is used as backup



# The server currently in use. None = the one in BASE_URL. After a mirror
# answers, the app keeps using that mirror until it fails too.
_current_host = None


class ApiError(Exception):
    """Raised when the Radio Browser API can't be reached or returns an error."""


# --------------------------------------------------------------------------- #
# Internal helpers
# --------------------------------------------------------------------------- #
def _base_host():
    """The host name in BASE_URL, e.g. "de1.api.radio-browser.info"."""
    return urlparse(BASE_URL).hostname
#this function parses the hostname from the base url

def _fetch(host, path, params=None):
    """One GET to one server. Raises requests exceptions or ValueError."""
    url = f"https://{host}/json/{path}"
    response = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    return response.json()
#this function is a fetch call from the API server. It sends an HTTP get request, while requesting to turns the dictionary into a query string and handles encoding (such as arabic letters and spacing)
#if a status 200-399 reply comes back nothing happens, if a status 400 or 599 error returns, it raises requests.exceptions.HTTPError


def get_servers():
    """Return the known mirror names: the cached live list, then the backups.

    Never calls the network, so it also works while the API is down.
    """
    hit = _cache.get("servers")
    live = hit[1] if hit else []
    return list(dict.fromkeys(live + list(FALLBACK_SERVERS)))
#this function returns the list of radio browser mirror hostnames the client can try, it doesnt make a network request so it works when API is unreachable
#hit = _cache.get("servers") looks up the "servers" entry in your in-memory cache. .get() returns None instead of raising an error if nothing has been cached yet, for example right after the app starts.
#hit[1] is the cached list of server names. If nothing is cached, live is an empty list.
#return list(dict.fromkeys(live + list(FALLBACK_SERVERS))) combines the two servers, those live along with the hardcoded fallback servers

def _refresh_servers(host):
    """Fetch /json/servers from a server that just worked, at most once a day.

    Failures are only logged: the backup list is still there.
    """
    hit = _cache.get("servers")
    if hit and time.time() - hit[0] < CACHE_SECONDS: #hit[0] is the timestamp from the last refresh. If a list exists and is younger than a day, the function stops there, so most calls make no extra request.
        return
    try: #fetches from the host its list of servers, if the server took too long to reply, or it returned invalid response (ex: invalid JSON), it returns a server error or value error
        raw = _fetch(host, "servers")
    except (requests.exceptions.RequestException, ValueError) as exc:
        logger.warning("Could not refresh the mirror list from %s: %s", host, exc)
        return
    names = []
    for server in raw: #the response is then cleaned keeping only valid names
        name = (server.get("name") or "").strip().lower()
        # Use names, not IPs (HTTPS needs the name); skip duplicates.
        if name.endswith(".api.radio-browser.info") and name not in names:
            names.append(name)
    if names:
        _cache["servers"] = (time.time(), names) #the valid, clean names are added to cache


def _get(path, params=None): #every api function uses _get instead of calling requests directly
    #It asks a server for data, and if that server is having problems, it tries the other mirrors one by one until one answers or none are left.
    global _current_host
    path = path.lstrip("/")
    first = _current_host or _base_host() #tries the current host first
    host = first
    tried = [] #adds the already tried servers
    last_error = None #for logging the last error

    while True: #keeps looping until something either returns (success) or raises (give up)
        tried.append(host)
        try:
            data = _fetch(host, path, params)
        except requests.exceptions.Timeout: #if server timeout?
            last_error = f"timed out after {TIMEOUT}s" #log a server timeout error
        except requests.exceptions.ConnectionError: #connection error?
            last_error = "could not connect" # return couldn't connect
        except requests.exceptions.HTTPError as exc: #server error? example 500-502-503(overload)?
            status = exc.response.status_code if exc.response is not None else 0
            if not 500 <= status < 600:
                raise ApiError(f"Radio Browser returned HTTP {status} ({path})") from exc #return server error
            last_error = f"HTTP {status}"
        except requests.exceptions.RequestException as exc: #It's the catch-all for any other problem from the requests library that the earlier except blocks didn't already catch.
            raise ApiError(f"Could not reach Radio Browser ({path}): {exc}") from exc
        except ValueError as exc:  # response.json() failed
            raise ApiError(f"Radio Browser sent invalid JSON ({path})") from exc
        else: #if no errors have been detected
            if host != first:
                logger.warning("Switched Radio Browser server: %s -> %s", first, host)#a server succeeded but different from the original one?
            _current_host = host #set the current host as the new one
            if path != "servers":
                _refresh_servers(host) #use this new one in refresh servers for api calls
            return data

        # This server failed: pick a random mirror we haven't tried yet.
        remaining = [h for h in get_servers() if h not in tried]
        if not remaining:
            raise ApiError(
                f"All Radio Browser servers failed ({path}); last: {host} {last_error}") #no more servers remaining, return that all servers failed
        next_host = random.choice(remaining) #try randomly out of the remaining servers
        logger.warning("Radio Browser %s failed (%s), trying %s", host, last_error, next_host)
        host = next_host #switch th host to the functioning new one


def _clean_station(raw):
    """Keep only the fields the app uses from a raw station dict."""
    return {field: raw.get(field) for field in STATION_FIELDS}
#keep only the fields required and set in station fields at the beginning

def is_blocked(station):
    """True if a station belongs to a blocked country (by code or by name)."""
    code = (station.get("countrycode") or "").strip().upper()
    name = (station.get("country") or "").lower()
    return code in BLOCKED_COUNTRY_CODES or "antarctic" in name
#check if a station is blocked by either its name or code

# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def search_stations(name="", countrycode="", tag="", page=1,
                    order="votes", reverse=True, limit=PAGE_SIZE): #search_stations is called by the route /search, showing 30 stations per page
    page = max(int(page or 1), 1) #make sure the page number is sensible (no empty, returned as integer, never go below 1)
    params = {
        "is_https": "true", #only secure streams
        "hidebroken": "true", #only stations that are not broken by passing the API's online check
        "limit": limit, #how many stations to return 
        "offset": (page - 1) * PAGE_SIZE, #how many to skip, if offset=0, show 1-30, if offset=1, show 31-60...
        "order": order, #sort by votes, most popular first
        "reverse": "true" if reverse else "false",
    }
    if name: #if the user entered a name, add the name to the parameters
        params["name"] = name
    if countrycode: #if the user entered a country code, add it to the parameters
        params["countrycode"] = countrycode.upper()
    if tag: #tag is the genre, if the user searched by genre, add it to the parameters
        params["tag"] = tag 

    stations = _get("stations/search", params) #use the function _get we created to search the API for stations with those parameters
    return [_clean_station(s) for s in stations if not is_blocked(s)] #keeps only unblocked and clean stations


def _cached(key, loader):
    now = time.time() #current time
    hit = _cache.get(key)
    if hit and now - hit[0] < CACHE_SECONDS: #is there a saved copy? is it less than 24 hours old?
        return hit[1] #if yes, return the saved data (hit[1]) and stop, no API call
    try: #else,
        data = loader() #calls the function passed as input (ex: get_genres or get_countries), the function itself calls the api
    except ApiError:
        if hit:
            logger.warning("Radio Browser unavailable, using older %s list", key) #browser unavailable, using old data
            return hit[1] 
        raise
    if data:  # never cache an empty list for 24 hours
        _cache[key] = (now, data) #Saves the new data in the cache together with the time, so later calls can check its age.
    return data #returns the fresh data


def clear_cache():
    """Empty the cache and go back to the main server (useful in tests)."""
    global _current_host
    _cache.clear()
    _current_host = None
#clear the cache and go back to the main server

def _load_countries(): #This is the loader for the country list. It asks the API for every country, cleans up the answer, and returns a tidy list. It's the function get_countries() hands to _cached, so it only actually runs about once a day.
    raw = _get("countries", {"order": "stationcount", "reverse": "true"}) #Asks the API for all countries, sorted by number of stations, most first.
    countries, seen = [], set() #two lists, countries: the clean country list and seen to avoid duplicates
    for c in raw: #for every country, 
        code = (c.get("iso_3166_1") or "").strip().upper()#we get its code
        name = (c.get("name") or "").strip()#name
        if (len(code) != 2 or not name or code in seen
                or code in BLOCKED_COUNTRY_CODES):
            continue #if invalid name or code or block, skip the country
        seen.add(code) #add the code to the list of seen countries
        countries.append({
            "name": name,
            "iso_3166_1": code,
            "stationcount": c.get("stationcount") or 0,
        }) #append the name, iso code and station ocunt
    return countries #return the clean country list


def get_countries():
    """Return countries sorted by station count, most stations first (cached).

    Each item: {"name": str, "iso_3166_1": str, "stationcount": int}
    """
    return _cached("countries", _load_countries) #use _cached to get the countries from cached list based on loaded data or from API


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


def _load_genres(): #same as load_countries, it is the loader list for the genres
    raw = _get("tags", {
        "order": "stationcount",
        "reverse": "true",
        "hidebroken": "true",
        "limit": 50,
    }) #go through the tags one by one
    return [
        {"name": t["name"].strip(), "stationcount": t.get("stationcount") or 0}
        for t in raw
        if (t.get("name") or "").strip()
    ]# for each tag kept, leave the name, strip spaces, and a station count


def get_genres():
    """Return the 50 most common tags (genres), most stations first (cached).

    Each item: {"name": str, "stationcount": int}
    """
    return _cached("genres", _load_genres) #from _cached to fetch the genres with these loaded details, either from cache or from API


def get_station(uuid):
    """Return one cleaned station dict, or None if the UUID isn't found."""
    if not uuid:
        return None
    results = _get(f"stations/byuuid/{uuid}")
    if not results or is_blocked(results[0]):
        return None
    return _clean_station(results[0]) 
#searching by UUID, if not found return none, else return one station as a list of one element

def register_click(uuid):
    """Tell Radio Browser a station was played (counts toward clickcount).

    Failures are logged only, never raised, because the user
    shouldn't notice if this fails.
    """
    try:
        _get(f"url/{uuid}")
    except ApiError as exc:
        logger.warning("register_click failed for %s: %s", uuid, exc)
#a click register is kept, adding everytime a station is clicked to determine popularity. if it fails a warning is logged and not raised to the user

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
    }) #asks the API for 5 random stations
    for s in stations:
        if not is_blocked(s): 
            return _clean_station(s) #return the first one that isnt blocked
    return None