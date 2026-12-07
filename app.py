
"""Flask radio station application.

Radio content comes from api_client.py. The database stores user accounts,
favorite stations, journeys and journey stops. Authentication uses usernames
and passwords with Flask sessions.

Run locally: python -m flask run --debug
"""

import logging
import os
import random
import secrets
from functools import wraps
from urllib.parse import urlparse

from flask import (Flask, render_template, request, redirect, url_for,
                   session, flash, abort, jsonify)
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy.exc import IntegrityError

from models import (db, User, FavoriteStation, Journey, JourneyStop,
                    ListenSession, Stamp, utcnow)
import api_client
from validators import (
    validate_signup,
    validate_login,
    validate_note,
    validate_rating,
    validate_journey_title,
    validate_journey_description,
    validate_move_direction
)
from validators import (PAGE_MAX, validate_query, validate_country,
                        validate_tag, validate_page, validate_uuid)
from continents import continent_of, group_by_continent

logger = logging.getLogger(__name__)

app = Flask(__name__)

# Render sets this; a laptop does not.
IS_PRODUCTION = bool(os.environ.get("DATABASE_URL"))

# The session cookie is signed with this key. If it were the same for
# everyone, anyone could forge a cookie and sign in as any user, so the
# deployed app refuses to start without a real one of its own.
if IS_PRODUCTION and not os.environ.get("SECRET_KEY"):
    raise RuntimeError(
        "SECRET_KEY is missing. Set it in the Render environment."
    )

app.secret_key = os.environ.get("SECRET_KEY", "dev-only-not-a-secret")

# Only send the cookie over https, keep it away from JavaScript, and do
# not send it when another site links into ours with a form.
app.config.update(
    SESSION_COOKIE_SECURE=IS_PRODUCTION,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)


def database_uri():
    """PostgreSQL on Render (DATABASE_URL), else a local SQLite file."""

    url = os.environ.get("DATABASE_URL")

    if url:
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql://", 1)

        if url.startswith("postgresql://"):
            url = url.replace(
                "postgresql://", "postgresql+psycopg2://", 1
            )

        return url

    return "sqlite:///" + os.path.abspath("app.db")


app.config["SQLALCHEMY_DATABASE_URI"] = database_uri()
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)

with app.app_context():
    db.create_all()


# ---------- CSRF protection ------------------------------------------
#
# Every form on this site is a POST sent with the session cookie, and a
# browser attaches that cookie to a request no matter which site asked
# for it. Without a check, another page could submit our forms on behalf
# of someone who is logged in: delete their journeys, log them out, and
# so on. The fix is a secret value kept in the session and repeated in a
# hidden field: another site cannot read the session, so it cannot send
# the matching value.


def csrf_token():
    """The token for this session, made once and kept in the session."""

    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)

    return session["csrf_token"]


# Makes csrf_token() callable inside every template.
app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def check_csrf():
    """Refuse any POST whose token is missing or does not match."""

    if request.method != "POST":
        return None

    sent = request.form.get("csrf_token", "")
    expected = session.get("csrf_token", "")

    # compare_digest: a plain == leaks how much of the token matched by
    # how long it takes to answer.
    if not expected or not secrets.compare_digest(sent, expected):
        abort(400)

    return None


@app.context_processor
def inject_globals():

    user = None
    favorite_ids = set()
    user_journeys = []

    if "user_id" in session:

        user = db.session.get(
            User, session["user_id"]
        )

        if user:

            favorite_ids = {
                f.station_uuid for f in user.favorites
            }

            user_journeys = Journey.query.filter_by(
                user_id=user.id
            ).order_by(
                Journey.id.desc()
            ).all()

    # Real numbers for the sign up panel. The country list is cached for a
    # day, so this costs nothing after the first page of a visit.
    try:
        countries = api_client.get_countries()
        numbers = {
            "countries": len(countries),
            "stations": sum(c["stationcount"] for c in countries)
        }
    except api_client.ApiError:
        numbers = None

    return {
        "current_user": user,
        "favorite_ids": favorite_ids,
        "user_journeys": user_journeys,
        "numbers": numbers
    }
def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):

        user_id = session.get("user_id")

        if user_id is None or db.session.get(User, user_id) is None:
            session.clear()
            flash("Please log in first.")
            return redirect(url_for("login"))

        return view(*args, **kwargs)

    return wrapped


# ---------- content (from your API) --------------------------------

# How many stamps the home page shows before the "View all" button.
HOME_STAMPS = 12


@app.route("/")
def home():
    # The start page should still load if the API is down.

    try:
        countries = api_client.get_countries()

    except api_client.ApiError:
        countries = []

    # The list is sorted by station count, so the first few are the busiest.
    popular = countries[:8]

    # Logged in: show how full the passport is, with a link to it.
    progress = None
    user_id = session.get("user_id")

    if user_id and countries:

        stamps = Stamp.query.filter_by(
            user_id=user_id
        ).order_by(
            Stamp.earned_at.desc()
        ).all()

        progress = {
            "collected": len(stamps),
            "total": len(countries),
            "percent": round(100 * len(stamps) / len(countries)),
            # Only the newest few go on the home page; the rest live
            # on the passport page behind the "View all" button.
            "stamps": stamps[:HOME_STAMPS],
            "has_more": len(stamps) > HOME_STAMPS
        }

    return render_template(
        "home.html",
        popular_countries=popular,
        progress=progress
    )


# ---------- search (Emmanuel) ---------------------------------------

MAX_TAGS_SHOWN = 5


def _tag_list(tags):
    """Turn the API's 'rock,pop,news' string into a list."""

    if not tags:
        return []

    return [
        t.strip() for t in tags.split(",") if t.strip()
    ][:MAX_TAGS_SHOWN]


# How many genre chips to offer before anything has been searched.
SEARCH_SUGGESTIONS = 12


def filter_chips(filters):
    """One chip per active filter: what it says, and the link that removes
    only that one and keeps the others."""

    labels = {
        "q": lambda v: v,
        "tag": lambda v: v,
        "country": lambda v: api_client.get_country_name(v) or v,
    }

    chips = []

    for key, value in filters.items():

        rest = {k: v for k, v in filters.items() if k != key}

        chips.append({
            "key": key,
            "label": labels[key](value),
            "remove_url": url_for("search", **rest)
        })

    return chips


def search_phrase(filters):
    """A readable description of a search, for example jazz in Lebanon."""

    parts = []

    if filters.get("tag"):
        parts.append(filters["tag"])

    if filters.get("q"):
        parts.append(filters["q"])

    phrase = " ".join(parts)

    if filters.get("country"):
        name = api_client.get_country_name(filters["country"]) or filters["country"]
        phrase = (phrase + " in " + name) if phrase else name

    return phrase


@app.route("/search")
def search():
    """GET /search?q=&country=&tag=&page="""

    form = {
        "q": request.args.get("q", ""),
        "country": request.args.get("country", ""),
        "tag": request.args.get("tag", ""),
    }

    errors = []

    # Search query is optional.
    q = None

    if form["q"].strip():
        q, error = validate_query(form["q"])

        if error:
            errors.append(error)

    tag, error = validate_tag(form["tag"])

    if error:
        errors.append(error)

    page, error = validate_page(request.args.get("page"))

    if error:
        errors.append(error)

    # Only fetch countries if a country was provided.
    country = None

    if form["country"].strip():
        country, error = validate_country(
            form["country"],
            api_client.get_countries()
        )

        if error:
            errors.append(error)

    context = {
        "form": form,
        "errors": errors,
        "stations": None,
        "page": page or 1,
        "has_next": False,
        "prev_url": None,
        "next_url": None,
        "filters": {},
        "chips": [],
        "suggestions": [],
        "phrase": "",
    }

    if errors:
        return render_template(
            "search.html", **context
        ), 400

    filters = {
        k: v for k, v in (
            ("q", q),
            ("country", country),
            ("tag", tag)
        ) if v
    }

    context["filters"] = filters

    # One chip per filter, each with the link that drops just that one.
    context["chips"] = filter_chips(filters)
    context["phrase"] = search_phrase(filters)

    if not filters:

        # Nothing searched yet: offer the busiest genres to start from.
        try:
            context["suggestions"] = api_client.get_genres()[:SEARCH_SUGGESTIONS]
        except api_client.ApiError:
            context["suggestions"] = []

        return render_template(
            "search.html", **context
        )

    # Fetch one additional result to detect the next page.
    results = api_client.search_stations(
        name=q or "",
        countrycode=country or "",
        tag=tag or "",
        page=page,
        limit=api_client.PAGE_SIZE + 1,
    )

    has_next = (
        len(results) > api_client.PAGE_SIZE
        and page < PAGE_MAX
    )

    stations = results[:api_client.PAGE_SIZE]

    for item in stations:
        item["tag_list"] = _tag_list(item.get("tags"))
        item["art"] = artwork(item)

    context.update(
        stations=stations,
        has_next=has_next,
        prev_url=url_for(
            "search", page=page - 1, **filters
        ) if page > 1 else None,
        next_url=url_for(
            "search", page=page + 1, **filters
        ) if has_next else None,
    )

    return render_template("search.html", **context)


# ---------- countries and genres (Emmanuel) -------------------------

@app.route("/countries")
def countries():
    """Display countries grouped by continent."""

    all_countries = api_client.get_countries()
    groups = group_by_continent(all_countries)

    # The codes already in the passport, so the page doubles as progress.
    stamped = set()

    if "user_id" in session:
        stamped = {
            s.country_code
            for s in Stamp.query.filter_by(user_id=session["user_id"]).all()
        }

    # One entry per continent, carrying its own share of the passport.
    continents = []

    for name, members in groups:

        collected = len([
            c for c in members
            if c["iso_3166_1"] in stamped
        ])

        continents.append({
            "name": name,
            "slug": name.lower().replace(" ", "-"),
            "countries": members,
            "collected": collected,
            "total": len(members),
            "percent": round(100 * collected / len(members))
        })

    total = len(all_countries)

    return render_template(
        "countries.html",
        continents=continents,
        stamped=stamped,
        total=total,
        collected=len(stamped),
        percent=round(100 * len(stamped) / total) if total else 0,
        stations=sum(c["stationcount"] for c in all_countries)
    )


# The country page leads with this many stations as wide cards.
TOP_STATIONS = 4

# How many genre chips and neighbouring countries to show.
COUNTRY_GENRES = 10
NEIGHBOURS = 12


def flag_url(code, size="w320"):
    """The flag picture for a country code."""
    return "https://flagcdn.com/" + size + "/" + code.lower() + ".png"


def popular_tags(stations, limit=COUNTRY_GENRES):
    """The genres that come back most often in a list of stations.

    The API has no "genres of this country" call, so this counts the tags
    on the stations already fetched: no extra request.
    """
    counts = {}

    for s in stations:
        for tag in s.get("tag_list", []):
            counts[tag] = counts.get(tag, 0) + 1

    ordered = sorted(
        counts.items(),
        key=lambda pair: pair[1],
        reverse=True
    )

    return [tag for tag, _ in ordered[:limit]]


def neighbours_of(code, limit=NEIGHBOURS):
    """Other countries on the same continent, busiest first."""

    continent = continent_of(code)

    same = [
        c for c in api_client.get_countries()
        if c["iso_3166_1"] != code
        and continent_of(c["iso_3166_1"]) == continent
        and c["stationcount"] > 0
    ]

    return same[:limit]


@app.route("/country/<code>/spin")
def country_spin(code):
    """Jump to a random station inside one country."""

    code, error = validate_country(code, api_client.get_countries())

    if error:
        abort(404)

    stations = api_client.search_stations(
        countrycode=code, order="random", limit=1
    )

    if not stations:
        flash("No station from this country is answering right now.")
        return redirect(url_for("country", code=code))

    return redirect(
        url_for("station", uuid=stations[0]["stationuuid"])
    )


@app.route("/country/<code>")
def country(code):
    """Display radio stations for one country."""

    all_countries = api_client.get_countries()

    code, error = validate_country(
        code, all_countries
    )

    if error:
        abort(404)

    info = next(
        c for c in all_countries
        if c["iso_3166_1"] == code
    )

    # The stamp for this country, when the visitor has one.
    stamp = None

    if "user_id" in session:
        stamp = Stamp.query.filter_by(
            user_id=session["user_id"],
            country_code=code
        ).first()

    context = {
        "country": info,
        "continent": continent_of(code),
        "stamp": stamp,
        "flag": flag_url(code),
        "neighbours": neighbours_of(code),
        "errors": [],
        "stations": [],
        "top": [],
        "genres": [],
        "page": 1,
        "has_next": False,
        "prev_url": None,
        "next_url": None,
    }

    page, error = validate_page(
        request.args.get("page")
    )

    if error:
        context["errors"] = [error]

        return render_template(
            "country.html", **context
        ), 400

    results = api_client.search_stations(
        countrycode=code,
        page=page,
        limit=api_client.PAGE_SIZE + 1,
    )

    has_next = (
        len(results) > api_client.PAGE_SIZE
        and page < PAGE_MAX
    )

    stations = results[:api_client.PAGE_SIZE]

    for item in stations:
        item["tag_list"] = _tag_list(item.get("tags"))
        item["art"] = artwork(item)
        item["wash"] = wash(item)

    # The first few are the most voted for, so they lead the page as wide
    # cards. Later pages are just the grid.
    top = stations[:TOP_STATIONS] if page == 1 else []
    rest = stations[TOP_STATIONS:] if page == 1 else stations

    context.update(
        stations=rest,
        top=top,
        genres=popular_tags(stations),
        page=page,
        has_next=has_next,
        prev_url=url_for(
            "country", code=code, page=page - 1
        ) if page > 1 else None,
        next_url=url_for(
            "country", code=code, page=page + 1
        ) if has_next else None,
    )

    return render_template(
        "country.html", **context
    )


@app.route("/legal")
def legal():
    """Where the station data comes from and what this site does not own."""

    return render_template("legal.html")


# The eight biggest genres get a tile; the rest are chips underneath.
GENRE_TILES = 8

# Tile colours. A genre keeps the same one forever because the colour is
# picked from its name, not from its position in the list.
# Every one of these is dark enough for white text to pass the 4.5:1
# contrast rule, which the brand red on its own does not.
GENRE_COLOURS = (
    "#10243F", "#A1372F", "#19595A", "#794D24",
    "#50325F", "#2A5234", "#8A3A38", "#27456E",
)


def genre_colour(name):
    """Always the same colour for the same genre name."""
    return GENRE_COLOURS[sum(ord(letter) for letter in name) % len(GENRE_COLOURS)]


@app.route("/genres")
def genres():
    """Display the most popular radio genres."""

    found = api_client.get_genres()

    tiles = []
    taken = set()

    for genre in found[:GENRE_TILES]:

        # Start at the colour the name asks for, then step forward until
        # a free one is found, so no two tiles repeat a colour.
        start = GENRE_COLOURS.index(genre_colour(genre["name"]))

        for step in range(len(GENRE_COLOURS)):
            colour = GENRE_COLOURS[(start + step) % len(GENRE_COLOURS)]

            if colour not in taken:
                break

        taken.add(colour)

        tiles.append({
            "name": genre["name"],
            "stationcount": genre["stationcount"],
            "colour": colour
        })

    return render_template(
        "genres.html",
        tiles=tiles,
        rest=found[GENRE_TILES:]
    )


@app.route("/genres/surprise")
def genre_surprise():
    """Throw the visitor into a random genre."""

    found = api_client.get_genres()

    if not found:
        flash("The genre list is unavailable right now.")
        return redirect(url_for("genres"))

    return redirect(
        url_for("search", tag=random.choice(found)["name"])
    )


# ---------- station page (Emmanuel) ---------------------------------

# How many other stations from the same country to show underneath.
NEARBY_STATIONS = 6


# Some stations use a social network's favicon as their logo. Loading one
# sets that network's cookies on our visitors, so those are refused and the
# station gets our own tile instead.
TRACKING_HOSTS = (
    "instagram.com", "facebook.com", "fbcdn.net", "twitter.com", "x.com",
    "tiktok.com", "youtube.com", "google.com", "doubleclick.net",
)


def usable_logo(favicon):
    """True if the address is https and not one of the hosts above."""

    if not favicon.startswith("https://"):
        return False

    host = urlparse(favicon).hostname or ""

    return not any(
        host == bad or host.endswith("." + bad)
        for bad in TRACKING_HOSTS
    )


def artwork(station):
    """The picture to use for a station: its own logo when we can use it,
    otherwise our default tile."""

    favicon = (station.get("favicon") or "").strip()

    if usable_logo(favicon):
        return favicon

    return url_for("static", filename="img/station-art.webp")


def wash(station):
    """The picture used blurred behind a station: its own logo, or its
    country's flag when it has no logo, so pages and cards keep some
    colour of their own instead of all being the same navy."""

    favicon = (station.get("favicon") or "").strip()

    if usable_logo(favicon):
        return favicon

    code = (station.get("countrycode") or "").lower()

    if code:
        return "https://flagcdn.com/w320/" + code + ".png"

    return url_for("static", filename="img/station-art.webp")


@app.route("/station/<uuid>")
def station(uuid):
    """Display one radio station with a player."""

    station_id, error = validate_uuid(uuid)

    if error:
        abort(404)

    data = api_client.get_station(station_id)

    if not data:
        abort(404)

    data["tag_list"] = _tag_list(
        data.get("tags")
    )

    # Count a play when the station page opens.
    api_client.register_click(station_id)

    # A few more stations from the same country, for the strip at the
    # bottom. The station being shown is taken out of the list.
    nearby = []

    if data["countrycode"]:

        found = api_client.search_stations(
            countrycode=data["countrycode"],
            limit=NEARBY_STATIONS + 1
        )

        nearby = [
            s for s in found
            if s["stationuuid"] != station_id
        ][:NEARBY_STATIONS]

    # Each card shows its own artwork, so work it out once here.
    for s in nearby:
        s["art"] = artwork(s)
        s["wash"] = wash(s)

    return render_template(
        "station.html",
        station=data,
        art=artwork(data),
        art_wash=wash(data),
        nearby=nearby
    )



# ---------- passport: listening and stamps ---------------------------

# A stamp is earned after this many seconds of listening.
STAMP_SECONDS = 30

# The player starts its own count a moment before the server writes the row
# below, and the claim takes time to travel back, so the server would see
# about 29.6 seconds for a full 30 second listen. These two seconds cover
# that gap. The check still stops anyone claiming a stamp straight away.
TIMING_ALLOWANCE = 2


@app.route("/listen/start", methods=["POST"])
def listen_start():
    """The player calls this when audio starts. The server records the
    time itself, so the browser can never decide how long you listened."""

    user_id = session.get("user_id")

    if user_id is None:
        return jsonify(error="Please log in to collect stamps."), 401

    station_uuid, error = validate_uuid(
        request.form.get("station_uuid", "")
    )

    if error:
        return jsonify(error=error), 400

    # The browser sends only the station id. We look the country up here,
    # so nobody can claim a country by typing it into the request.
    station = api_client.get_station(station_uuid)

    if station is None:
        return jsonify(error="Station not found."), 404

    listen = ListenSession(
        user_id=user_id,
        station_uuid=station_uuid,
        station_name=station["name"],
        country_code=(station["countrycode"] or "").upper(),
        country_name=station["country"] or ""
    )

    db.session.add(listen)
    db.session.commit()

    return jsonify(session_id=listen.id)


@app.route("/listen/stamp", methods=["POST"])
def listen_stamp():
    """Called once the player has been running for 30 seconds. The server
    checks the clock and the country against its own listen session."""

    user_id = session.get("user_id")

    if user_id is None:
        return jsonify(error="Please log in to collect stamps."), 401

    # filter_by user_id as well as id: you can only claim your own session.
    listen = ListenSession.query.filter_by(
        id=request.form.get("session_id", type=int),
        user_id=user_id
    ).first()

    if listen is None:
        return jsonify(error="No listening session found."), 404

    seconds = (utcnow() - listen.started_at).total_seconds()

    if seconds < STAMP_SECONDS - TIMING_ALLOWANCE:
        return jsonify(earned=False, reason="too_soon")

    if not listen.country_code:
        return jsonify(earned=False, reason="no_country")

    stamp = Stamp(
        user_id=user_id,
        country_code=listen.country_code,
        country_name=listen.country_name,
        station_name=listen.station_name
    )

    db.session.add(stamp)

    try:
        db.session.commit()
    except IntegrityError:
        # The unique constraint refused it: this country is already stamped.
        db.session.rollback()
        return jsonify(earned=False, reason="already")

    return jsonify(
        earned=True,
        country_code=stamp.country_code,
        country_name=stamp.country_name
    )


# ---------- passport: the page -----------------------------------------

# Badges earned by collecting this many countries.
COUNTRY_BADGES = (5, 10, 25)


def passport_mrz(username, collected, total):
    """The two monospace lines across the bottom of a passport. A real one
    packs the holder and the document numbers into 44 characters padded
    with chevrons, which is what this copies."""

    name = "".join(
        letter for letter in username.upper() if letter.isalnum()
    )[:24]

    holder = ("P<RPT" + name + "<<").ljust(44, "<")[:44]
    figures = ("RP{:03d}{:03d}RADIOPASSPORT".format(collected, total)).ljust(44, "<")[:44]

    return [holder, figures]


@app.route("/continent/<slug>/spin")
@login_required
def continent_spin(slug):
    """Jump to a station in a country of this continent the visitor has
    not stamped yet."""

    stamped = {
        st.country_code
        for st in Stamp.query.filter_by(user_id=session["user_id"]).all()
    }

    choices = [
        c for c in api_client.get_countries()
        if c["stationcount"] > 0
        and continent_of(c["iso_3166_1"]).lower().replace(" ", "-") == slug
        and c["iso_3166_1"] not in stamped
    ]

    if not choices:
        abort(404)

    for choice in random.sample(choices, min(ROULETTE_TRIES, len(choices))):

        stations = api_client.search_stations(
            countrycode=choice["iso_3166_1"], order="random", limit=1
        )

        if stations:
            return redirect(
                url_for("station", uuid=stations[0]["stationuuid"])
            )

    flash("No station from that continent answered. Try again.")
    return redirect(url_for("passport"))


@app.route("/passport")
@login_required
def passport():
    """The passport: the data page, the stamps, and what is still missing."""

    user = db.session.get(User, session["user_id"])

    # Newest stamp first for the page; the oldest is the issue date.
    stamps = Stamp.query.filter_by(
        user_id=user.id
    ).order_by(
        Stamp.earned_at.desc()
    ).all()

    stamped = {s.country_code for s in stamps}

    groups = group_by_continent(api_client.get_countries())
    total = sum(len(members) for _, members in groups)

    # One card per continent: how much of it is collected, and what is left.
    continents = []

    for name, members in groups:

        missing = [
            c for c in members
            if c["iso_3166_1"] not in stamped
        ]

        collected = len(members) - len(missing)

        continents.append({
            "name": name,
            "slug": name.lower().replace(" ", "-"),
            "collected": collected,
            "total": len(members),
            "percent": round(100 * collected / len(members)),
            "missing": missing,
            # The continent badge needs one station anywhere on it.
            "badge_earned": collected > 0
        })

    badges = [
        {"label": str(number) + " countries", "earned": len(stamped) >= number}
        for number in COUNTRY_BADGES
    ]

    badges += [
        {"label": c["name"], "earned": c["badge_earned"]}
        for c in continents
    ]

    return render_template(
        "passport.html",
        holder=user.username,
        issued=stamps[-1].earned_at if stamps else None,
        stamps=stamps,
        continents=continents,
        badges=badges,
        collected=len(stamped),
        total=total,
        mrz=passport_mrz(user.username, len(stamped), total)
    )


# ---------- roulette ---------------------------------------------------

# How many countries the roulette tries before giving up on a new country.
ROULETTE_TRIES = 5

# How many slices each wheel has.
WHEEL_COUNTRIES = 20
WHEEL_STATIONS = 8


def roulette_countries():
    """Countries the roulette may land on: the ones with stations, minus
    the ones already stamped, unless every country is stamped."""

    choices = [
        c for c in api_client.get_countries()
        if c["stationcount"] > 0
    ]

    user_id = session.get("user_id")

    if user_id is None:
        return choices, False

    stamped = {
        s.country_code
        for s in Stamp.query.filter_by(user_id=user_id).all()
    }

    missing = [
        c for c in choices
        if c["iso_3166_1"] not in stamped
    ]

    # No countries left to collect: spin the whole world instead.
    if not missing:
        return choices, True

    return missing, False


@app.route("/roulette")
def roulette():
    """Send the listener straight to a random station, preferring a country
    they have not stamped yet. This is what happens without JavaScript;
    with it, the wheel below does the choosing."""

    choices, passport_full = roulette_countries()

    if passport_full:
        flash("Your passport is full. Spinning anywhere now.")

    # A country can advertise stations that the search then drops, because
    # the search only keeps working HTTPS ones. So try a few countries.
    tries = random.sample(
        choices, min(ROULETTE_TRIES, len(choices))
    )

    for choice in tries:

        stations = api_client.search_stations(
            countrycode=choice["iso_3166_1"],
            order="random",
            limit=1
        )

        if stations:
            return redirect(
                url_for(
                    "station",
                    uuid=stations[0]["stationuuid"]
                )
            )

    # Those countries gave nothing: ask the API for any random station.
    station = api_client.get_random_station()

    if station:
        return redirect(
            url_for(
                "station",
                uuid=station["stationuuid"]
            )
        )

    flash("The roulette could not find a station. Please try again.")

    return redirect(url_for("home"))


@app.route("/roulette/countries")
def roulette_wheel_countries():
    """The slices for the first wheel: countries the user still needs."""

    choices, passport_full = roulette_countries()

    picked = random.sample(
        choices, min(WHEEL_COUNTRIES, len(choices))
    )

    return jsonify(
        passport_full=passport_full,
        countries=[
            {"code": c["iso_3166_1"], "name": c["name"]}
            for c in picked
        ]
    )


@app.route("/roulette/stations")
def roulette_wheel_stations():
    """The slices for the second wheel: stations inside the country the
    first wheel landed on."""

    all_countries = api_client.get_countries()

    code, error = validate_country(
        request.args.get("code", ""), all_countries
    )

    if error:
        return jsonify(error=error), 400

    stations = api_client.search_stations(
        countrycode=code,
        order="random",
        limit=WHEEL_STATIONS
    )

    return jsonify(
        stations=[
            {
                "uuid": s["stationuuid"],
                "name": s["name"],
                "favicon": s["favicon"] or ""
            }
            for s in stations
        ]
    )


# ---------- error pages ----------------------------------------------

@app.errorhandler(api_client.ApiError)
def handle_api_error(exc):

    logger.error(
        "Radio Browser API error: %s", exc
    )

    return render_template(
        "error.html",
        status_code=503,
        error="We couldn't reach the radio directory right now. "
              "Please try again in a moment.",
    ), 503


@app.errorhandler(404)
def handle_not_found(exc):

    return render_template(
        "error.html",
        status_code=404,
        error="We couldn't find that page or station.",
    ), 404


# ===================================================================
# AUTHENTICATION - Michael
# ===================================================================


# ---------- Signup -------------------------------------------------

@app.route("/signup", methods=["GET", "POST"])
def signup():

    errors = {}
    data = {}

    if request.method == "POST":

        username = request.form.get(
            "username", ""
        ).strip()

        password = request.form.get(
            "password", ""
        )

        confirm = request.form.get(
            "confirm", ""
        )

        data["username"] = username

        # Validate username and password.
        valid, error = validate_signup(
            username, password
        )

        if not valid:

            if error.startswith("Username"):
                errors["username"] = error

            else:
                errors["password"] = error

        # Check that both passwords match.
        if password != confirm:
            errors["confirm"] = "Passwords do not match."

        # Check whether the username already exists.
        if "username" not in errors:

            existing_user = User.query.filter_by(
                username=username
            ).first()

            if existing_user:
                errors["username"] = "Username already exists."

        # Redisplay the signup form if validation fails.
        if errors:

            return render_template(
                "signup.html",
                errors=errors,
                data=data
            ), 400

        # Create a new user with a securely hashed password.
        new_user = User(
            username=username,
            password_hash=generate_password_hash(password)
        )

        # Save the new user to the database.
        try:

            db.session.add(new_user)
            db.session.commit()

        except IntegrityError:

            db.session.rollback()

            errors["username"] = "Unable to create account."

            return render_template(
                "signup.html",
                errors=errors,
                data=data
            ), 400

        # Automatically log in the new user.
        session.clear()
        session["user_id"] = new_user.id

        flash("Account created successfully!")

        return redirect(url_for("home"))

    return render_template(
        "signup.html",
        errors=errors,
        data=data
    )


# ---------- Login --------------------------------------------------

@app.route("/login", methods=["GET", "POST"])
def login():

    errors = {}
    data = {}

    if request.method == "POST":

        username = request.form.get(
            "username", ""
        ).strip()

        password = request.form.get(
            "password", ""
        )

        data["username"] = username

        # Validate the submitted login information.
        valid, error = validate_login(
            username, password
        )

        if not valid:

            errors["password"] = "Invalid username or password."

            return render_template(
                "login.html",
                errors=errors,
                data=data
            ), 400

        # Find the user by username.
        user = User.query.filter_by(
            username=username
        ).first()

        # Verify the user's password.
        if user is None or not check_password_hash(
            user.password_hash, password
        ):

            errors["password"] = "Invalid username or password."

            return render_template(
                "login.html",
                errors=errors,
                data=data
            ), 400

        # Create an authenticated session.
        session.clear()
        session["user_id"] = user.id

        flash("Logged in successfully!")

        return redirect(url_for("home"))

    return render_template(
        "login.html",
        errors=errors,
        data=data
    )


# ---------- Logout -------------------------------------------------

@app.route("/logout", methods=["POST"])
def logout():

    session.clear()

    return redirect(url_for("home"))


# ---------- Favorites (login required) -----------------------------


def decorate_saved(items):
    """Add the picture and the country name to saved stations and stops.

    Favorites and journey stops both keep only a favicon and a country
    code in the database, so the page needs the same two extras.
    """
    for item in items:

        item.art = artwork({
            "favicon": item.favicon,
            "countrycode": item.country_code
        })

        item.country_name = (
            api_client.get_country_name(item.country_code)
            if item.country_code else ""
        )

    return items


@app.route("/favorites")
@login_required
def favorites():

    items = decorate_saved(
        FavoriteStation.query.filter_by(
            user_id=session["user_id"]
        ).order_by(
            FavoriteStation.id.desc()
        ).all()
    )

    # One chip per country, so a long list can be narrowed down.
    countries = sorted(
        {i.country_code for i in items if i.country_code}
    )

    # ?country=LB keeps only that country's stations.
    chosen = request.args.get("country", "").upper()

    shown = [
        i for i in items
        if i.country_code == chosen
    ] if chosen in countries else items

    return render_template(
        "favorites.html",
        favorites=shown,
        total=len(items),
        countries=countries,
        chosen=chosen if chosen in countries else ""
    )


@app.route("/favorites/shuffle")
@login_required
def favorites_shuffle():
    """Open one of the saved stations at random."""

    items = FavoriteStation.query.filter_by(
        user_id=session["user_id"]
    ).all()

    if not items:
        flash("Save a station first and the shuffle will have something to pick.")
        return redirect(url_for("favorites"))

    return redirect(
        url_for("station", uuid=random.choice(items).station_uuid)
    )



@app.route("/favorites/add", methods=["POST"])
@login_required
def favorites_add():

    station_uuid = request.form.get("station_uuid", "")

    # Validate the station UUID.
    station_uuid, error = validate_uuid(station_uuid)

    if error:
        abort(404)

    # Check whether the station is already saved.
    existing = FavoriteStation.query.filter_by(
        user_id=session["user_id"],
        station_uuid=station_uuid
    ).first()

    if existing is not None:
        flash("This station is already in your favorites.")
        return redirect(url_for("favorites"))

    # Verify that the station exists in the API.
    station_data = api_client.get_station(station_uuid)

    if not station_data:
        abort(404)

    # Create a new favorite station.
    favorite = FavoriteStation(
        user_id=session["user_id"],
        station_uuid=station_uuid,
        station_name=(
            station_data.get("name") or "Unknown station"
        )[:255],
        country_code=(
            station_data.get("countrycode") or ""
        )[:2],
        favicon=station_data.get("favicon") or "",
        note="",
        rating=None
    )

    # Save the station to the database.
    try:
        db.session.add(favorite)
        db.session.commit()

    except IntegrityError:
        db.session.rollback()

        existing = FavoriteStation.query.filter_by(
            user_id=session["user_id"],
            station_uuid=station_uuid
        ).first()

        if existing is not None:
            flash("This station is already in your favorites.")
            return redirect(url_for("favorites"))

        raise

    flash("Station added to your favorites successfully!")

    return redirect(url_for("favorites"))




@app.route("/favorites/remove", methods=["POST"])
@login_required
def favorites_remove():

    station_uuid = request.form.get("station_uuid", "")

    station_uuid, error = validate_uuid(station_uuid)

    if error:
        abort(404)

    favorite = FavoriteStation.query.filter_by(
        user_id=session["user_id"],
        station_uuid=station_uuid
    ).first_or_404()

    db.session.delete(favorite)
    db.session.commit()

    flash("Station removed from your favorites.")

    return redirect(url_for("favorites"))

@app.route("/favorites/<int:favorite_id>/edit", methods=["POST"])
@login_required
def favorites_edit(favorite_id):

    # Retrieve a favorite belonging to the current user.
    favorite = FavoriteStation.query.filter_by(
        id=favorite_id,
        user_id=session["user_id"]
    ).first_or_404()

    # Retrieve the submitted information.
    note = request.form.get("note", "")
    rating = request.form.get("rating", "")

    # Validate the note and rating.
    note, note_error = validate_note(note)
    rating, rating_error = validate_rating(rating)

    # Handle validation errors.
    if note_error or rating_error:

        errors = {}

        if note_error:
            errors["note"] = note_error
            flash(note_error)

        if rating_error:
            errors["rating"] = rating_error
            flash(rating_error)

        items = FavoriteStation.query.filter_by(
            user_id=session["user_id"]
        ).order_by(
            FavoriteStation.id.desc()
        ).all()

        return render_template(
            "favorites.html",
            favorites=items,
            edit_errors=errors,
            edit_id=favorite.id,
            edit_data={
                "note": request.form.get("note", ""),
                "rating": request.form.get("rating", "")
            }
        ), 400

    # Update the favorite.
    favorite.note = note
    favorite.rating = rating

    db.session.commit()

    flash("Favorite updated successfully!")

    return redirect(url_for("favorites"))


# ---------- Journeys (login required) -----------------------------


@app.route("/journeys")
@login_required
def journeys():

    items = Journey.query.filter_by(
        user_id=session["user_id"]
    ).order_by(
        Journey.id.desc()
    ).all()

    # The flag strip on each card: the countries it visits, in order,
    # without repeating one that follows itself.
    for journey in items:

        codes = []

        for stop in journey.stops:
            if stop.country_code and stop.country_code not in codes:
                codes.append(stop.country_code)

        journey.flags = codes

    return render_template(
        "journeys.html",
        journeys=items,
        errors={},
        data={}
    )

@app.route("/journeys/create", methods=["POST"])
@login_required
def journeys_create():

    errors = {}

    raw_title = request.form.get("title", "")
    raw_description = request.form.get("description", "")

    title, title_error = validate_journey_title(raw_title)

    description, description_error = (
        validate_journey_description(raw_description)
    )

    if title_error:
        errors["title"] = title_error

    if description_error:
        errors["description"] = description_error

    if errors:

        items = Journey.query.filter_by(
            user_id=session["user_id"]
        ).order_by(
            Journey.id.desc()
        ).all()

        return render_template(
            "journeys.html",
            journeys=items,
            errors=errors,
            data={
                "title": raw_title,
                "description": raw_description
            }
        ), 400

    journey = Journey(
        user_id=session["user_id"],
        title=title,
        description=description
    )

    db.session.add(journey)
    db.session.commit()

    flash("Journey created successfully!")

    return redirect(
        url_for("journey_detail", journey_id=journey.id)
    )

@app.route("/journeys/<int:journey_id>")
@login_required
def journey_detail(journey_id):

    journey = Journey.query.filter_by(
        id=journey_id,
        user_id=session["user_id"]
    ).first_or_404()

    stops = decorate_saved(
        JourneyStop.query.filter_by(
            journey_id=journey.id
        ).order_by(
            JourneyStop.position.asc(),
            JourneyStop.id.asc()
        ).all()
    )

    return render_template(
        "journey.html",
        journey=journey,
        stops=stops,
        countries=len({s.country_code for s in stops if s.country_code}),
        errors={},
        data={
            "title": journey.title,
            "description": journey.description or ""
        }
    )

@app.route("/journeys/<int:journey_id>/edit", methods=["POST"])
@login_required
def journeys_edit(journey_id):

    journey = Journey.query.filter_by(
        id=journey_id,
        user_id=session["user_id"]
    ).first_or_404()

    errors = {}

    raw_title = request.form.get("title", "")
    raw_description = request.form.get("description", "")

    title, title_error = validate_journey_title(raw_title)

    description, description_error = (
        validate_journey_description(raw_description)
    )

    if title_error:
        errors["title"] = title_error

    if description_error:
        errors["description"] = description_error

    if errors:

        stops = JourneyStop.query.filter_by(
            journey_id=journey.id
        ).order_by(
            JourneyStop.position.asc(),
            JourneyStop.id.asc()
        ).all()

        return render_template(
            "journey.html",
            journey=journey,
            stops=stops,
            errors=errors,
            data={
                "title": raw_title,
                "description": raw_description
            }
        ), 400

    journey.title = title
    journey.description = description

    db.session.commit()

    flash("Journey updated successfully!")

    return redirect(
        url_for("journey_detail", journey_id=journey.id)
    )

@app.route("/journeys/<int:journey_id>/delete", methods=["POST"])
@login_required
def journeys_delete(journey_id):

    journey = Journey.query.filter_by(
        id=journey_id,
        user_id=session["user_id"]
    ).first_or_404()

    db.session.delete(journey)
    db.session.commit()

    flash("Journey deleted successfully.")

    return redirect(url_for("journeys"))

@app.route("/journeys/add-station", methods=["POST"])
@login_required
def journeys_add_station():

    journey_id = request.form.get("journey_id", type=int)

    if journey_id is None:
        abort(404)

    # Verify journey ownership.
    journey = Journey.query.filter_by(
        id=journey_id,
        user_id=session["user_id"]
    ).first_or_404()

    # Validate the station UUID.
    station_uuid = request.form.get("station_uuid", "")

    station_uuid, error = validate_uuid(station_uuid)

    if error:
        abort(404)

    # Prevent duplicate stations.
    existing = JourneyStop.query.filter_by(
        journey_id=journey.id,
        station_uuid=station_uuid
    ).first()

    if existing is not None:

        flash("This station is already in your journey.")

        return redirect(
            url_for("journey_detail", journey_id=journey.id)
        )

    # Verify that the station exists in the API.
    station_data = api_client.get_station(station_uuid)

    if not station_data:
        abort(404)

    # Determine the position of the new stop.
    last_stop = JourneyStop.query.filter_by(
        journey_id=journey.id
    ).order_by(
        JourneyStop.position.desc(),
        JourneyStop.id.desc()
    ).first()

    if last_stop is None:
        next_position = 1
    else:
        next_position = last_stop.position + 1

    # Create the new journey stop.
    stop = JourneyStop(
        journey_id=journey.id,
        station_uuid=station_uuid,
        station_name=(
            station_data.get("name") or "Unknown station"
        )[:255],
        country_code=(
            station_data.get("countrycode") or ""
        )[:2],
        favicon=station_data.get("favicon") or "",
        position=next_position
    )

    db.session.add(stop)
    db.session.commit()

    flash("Station added to your journey successfully!")

    return redirect(
        url_for("journey_detail", journey_id=journey.id)
    )

@app.route(
    "/journeys/<int:journey_id>/stops/<int:stop_id>/remove",
    methods=["POST"]
)
@login_required
def journeys_remove_stop(journey_id, stop_id):

    # Verify journey ownership.
    journey = Journey.query.filter_by(
        id=journey_id,
        user_id=session["user_id"]
    ).first_or_404()

    # Verify that the stop belongs to this journey.
    stop = JourneyStop.query.filter_by(
        id=stop_id,
        journey_id=journey.id
    ).first_or_404()

    db.session.delete(stop)
    db.session.flush()

    # Retrieve the remaining stops.
    remaining_stops = JourneyStop.query.filter_by(
        journey_id=journey.id
    ).order_by(
        JourneyStop.position.asc(),
        JourneyStop.id.asc()
    ).all()

    # Renumber the remaining positions.
    for position, item in enumerate(remaining_stops, start=1):
        item.position = position

    db.session.commit()

    flash("Station removed from your journey.")

    return redirect(
        url_for("journey_detail", journey_id=journey.id)
    )

@app.route(
    "/journeys/<int:journey_id>/stops/<int:stop_id>/move",
    methods=["POST"]
)
@login_required
def journeys_move_stop(journey_id, stop_id):

    # Verify journey ownership.
    journey = Journey.query.filter_by(
        id=journey_id,
        user_id=session["user_id"]
    ).first_or_404()

    # Verify that the stop belongs to the journey.
    stop = JourneyStop.query.filter_by(
        id=stop_id,
        journey_id=journey.id
    ).first_or_404()

    # Validate the movement direction.
    direction = request.form.get("direction", "")

    direction, error = validate_move_direction(direction)

    if error:
        abort(400, description=error)

    # Retrieve all stops in their current order.
    stops = JourneyStop.query.filter_by(
        journey_id=journey.id
    ).order_by(
        JourneyStop.position.asc(),
        JourneyStop.id.asc()
    ).all()

    current_index = next(
        i for i, item in enumerate(stops)
        if item.id == stop.id
    )

    if direction == "up":
        new_index = current_index - 1
    else:
        new_index = current_index + 1

    # Prevent movement beyond the journey boundaries.
    if new_index < 0 or new_index >= len(stops):

        flash("The station cannot be moved further.")

        return redirect(
            url_for("journey_detail", journey_id=journey.id)
        )

    # Exchange the positions.
    stops[current_index], stops[new_index] = (
        stops[new_index], stops[current_index]
    )

    # Save the new order.
    for position, item in enumerate(stops, start=1):
        item.position = position

    db.session.commit()

    flash("Journey order updated successfully!")

    return redirect(
        url_for("journey_detail", journey_id=journey.id)
    )



# ---------- Start application --------------------------------------

if __name__ == "__main__":
    app.run(debug=True)
