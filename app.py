"""
<YOUR PROJECT NAME> -- a Flask web app (team project starter).

Content comes from an external API (see api_client.py). The only data stored
is user accounts and their favorites (see models.py). Authentication is
email + password with Flask sessions.

Run locally:   flask run --debug    ->   http://127.0.0.1:5000
"""
import logging
import os
from functools import wraps

from flask import (Flask, render_template, request, redirect, url_for,
                   session, flash, abort)
from werkzeug.security import generate_password_hash, check_password_hash

from models import db, User, Favorite
import api_client
from validators import validate_signup, validate_login
from validators import (PAGE_MAX, validate_query, validate_country,
                        validate_tag, validate_page, validate_uuid)
from continents import continent_of, group_by_continent

logger = logging.getLogger(__name__)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-change-me")


def database_uri():
    """PostgreSQL on Render (DATABASE_URL), else a local SQLite file."""
    url = os.environ.get("DATABASE_URL")
    if url:
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql://", 1)
        if url.startswith("postgresql://"):
            url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
        return url
    return "sqlite:///" + os.path.abspath("app.db")


app.config["SQLALCHEMY_DATABASE_URI"] = database_uri()
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db.init_app(app)
with app.app_context():
    db.create_all()


@app.context_processor
def inject_globals():
    """Make the logged-in user (and their favorite ids) available in templates."""
    user = None
    favorite_ids = set()
    if "user_id" in session:
        user = User.query.get(session["user_id"])
        if user:
            favorite_ids = {f.item_id for f in user.favorites}
    return {"current_user": user, "favorite_ids": favorite_ids}


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in first.")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


# ---------- content (from your API) --------------------------------
@app.route("/")
def home():
    # The start page should still load if the API is down: just skip the list.
    try:
        countries = api_client.popular_countries(8)
    except api_client.ApiError:
        countries = []
    return render_template("home.html", popular_countries=countries)


# ---------- search (Emmanuel) ---------------------------------------
MAX_TAGS_SHOWN = 5


def _tag_list(tags):
    """Turn the API's "rock,pop,news" string into ["rock", "pop", "news"]."""
    if not tags:
        return []
    return [t.strip() for t in tags.split(",") if t.strip()][:MAX_TAGS_SHOWN]


@app.route("/search")
def search():
    """GET /search?q=&country=&tag=&page="""
    # Raw input, used only to refill the form so the user sees what they typed.
    form = {
        "q": request.args.get("q", ""),
        "country": request.args.get("country", ""),
        "tag": request.args.get("tag", ""),
    }
    errors = []

    # q is optional (country-only and genre-only searches are allowed),
    # but when it is given it must pass validate_query.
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

    # Only fetch the country allow-list when a country was actually given.
    # If the API is down, get_countries() raises ApiError -> error page.
    country = None
    if form["country"].strip():
        country, error = validate_country(form["country"], api_client.get_countries())
        if error:
            errors.append(error)

    context = {
        "form": form,
        "errors": errors,
        "stations": None,      # None = no search run; [] = searched, nothing found
        "page": page or 1,
        "has_next": False,
        "prev_url": None,
        "next_url": None,
        "filters": {},
    }

    if errors:
        return render_template("search.html", **context), 400

    # Only the filters that were filled in; used to build pagination links.
    filters = {k: v for k, v in (("q", q), ("country", country), ("tag", tag)) if v}
    context["filters"] = filters

    if not filters:
        # Bare /search: show the form with a prompt, no API call.
        return render_template("search.html", **context)

    # Ask for one extra result: if it comes back, there is a next page.
    results = api_client.search_stations(
        name=q or "",
        countrycode=country or "",
        tag=tag or "",
        page=page,
        limit=api_client.PAGE_SIZE + 1,
    )
    has_next = len(results) > api_client.PAGE_SIZE and page < PAGE_MAX

    stations = results[:api_client.PAGE_SIZE]
    for item in stations:
        item["tag_list"] = _tag_list(item.get("tags"))

    context.update(
        stations=stations,
        has_next=has_next,
        prev_url=url_for("search", page=page - 1, **filters) if page > 1 else None,
        next_url=url_for("search", page=page + 1, **filters) if has_next else None,
    )
    return render_template("search.html", **context)


# ---------- countries and genres (Emmanuel) -------------------------
@app.route("/countries")
def countries():
    """GET /countries: every country with its station count, grouped by continent."""
    groups = group_by_continent(api_client.get_countries())
    total = sum(len(members) for _, members in groups)
    return render_template("countries.html", groups=groups, total=total)


@app.route("/country/<code>")
def country(code):
    """GET /country/<code>?page=: the stations of one country, 30 per page."""
    all_countries = api_client.get_countries()
    code, error = validate_country(code, all_countries)
    if error:
        abort(404)
    info = next(c for c in all_countries if c["iso_3166_1"] == code)

    context = {
        "country": info,                       # name, iso_3166_1, stationcount
        "continent": continent_of(code),
        "errors": [],
        "stations": [],
        "page": 1,
        "has_next": False,
        "prev_url": None,
        "next_url": None,
    }

    page, error = validate_page(request.args.get("page"))
    if error:
        context["errors"] = [error]
        return render_template("country.html", **context), 400

    # Ask for one extra result: if it comes back, there is a next page.
    results = api_client.search_stations(
        countrycode=code,
        page=page,
        limit=api_client.PAGE_SIZE + 1,
    )
    has_next = len(results) > api_client.PAGE_SIZE and page < PAGE_MAX

    stations = results[:api_client.PAGE_SIZE]
    for item in stations:
        item["tag_list"] = _tag_list(item.get("tags"))

    context.update(
        stations=stations,
        page=page,
        has_next=has_next,
        prev_url=url_for("country", code=code, page=page - 1) if page > 1 else None,
        next_url=url_for("country", code=code, page=page + 1) if has_next else None,
    )
    return render_template("country.html", **context)


@app.route("/genres")
def genres():
    """GET /genres: the 50 most popular genres, each linking to a search."""
    return render_template("genres.html", genres=api_client.get_genres())


# ---------- station page (Emmanuel) ---------------------------------
@app.route("/station/<uuid>")
def station(uuid):
    """GET /station/<uuid>: one station with a player."""
    station_id, error = validate_uuid(uuid)
    if error:
        abort(404)

    data = api_client.get_station(station_id)   # ApiError -> 503 page
    if not data:
        abort(404)

    data["tag_list"] = _tag_list(data.get("tags"))

    # Count a play when the page opens (Jad may move this to when play starts).
    # Never raises: failures are only logged.
    api_client.register_click(station_id)

    return render_template("station.html", station=data)


# ---------- error pages ----------------------------------------------
@app.errorhandler(api_client.ApiError)
def handle_api_error(exc):
    logger.error("Radio Browser API error: %s", exc)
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
# AUTHENTICATION  --  YOU BUILD THIS (sign-up, log-in, log-out, sessions)
# ===================================================================
# This is YOUR work. The routes below are stubs. Implement them using what
# you learned in the "Sessions & Login" slides. Tools already imported for
# you at the top: generate_password_hash, check_password_hash, session,
# and the validators validate_signup / validate_login.
#
# What each route should do:
#   signup (POST): validate the form; reject an email that already exists;
#                  hash the password; create the User; store session["user_id"];
#                  redirect home.
#   login  (POST): validate; find the user by email; check_password_hash;
#                  on success store session["user_id"]; else show an error.
#   logout        : session.clear(); redirect home.
# A worked version of favorites below shows how session["user_id"] is used.

@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        # TODO: implement sign-up (see the Sessions & Login slides).
        pass
    return render_template("signup.html", errors={}, data={})


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        # TODO: implement log-in (see the Sessions & Login slides).
        pass
    return render_template("login.html", errors={}, data={})


@app.route("/logout")
def logout():
    # TODO: end the session (hint: session.clear()), then redirect home.
    return redirect(url_for("home"))


# ---------- favorites (login required) -----------------------------
@app.route("/favorites")
@login_required
def favorites():
    items = Favorite.query.filter_by(user_id=session["user_id"]).all()
    return render_template("favorites.html", favorites=items)


@app.route("/favorites/add", methods=["POST"])
@login_required
def favorites_add():
    item_id = request.form.get("item_id", "").strip()
    if item_id:
        exists = Favorite.query.filter_by(
            user_id=session["user_id"], item_id=item_id).first()
        if exists:
            flash("Already in your favorites.")
        else:
            db.session.add(Favorite(
                user_id=session["user_id"], item_id=item_id,
                item_title=request.form.get("item_title", ""),
                item_image=request.form.get("item_image", "")))
            db.session.commit()
            flash("Saved to favorites.")
    return redirect(request.form.get("next") or url_for("favorites"))


@app.route("/favorites/remove", methods=["POST"])
@login_required
def favorites_remove():
    item_id = request.form.get("item_id", "").strip()
    fav = Favorite.query.filter_by(
        user_id=session["user_id"], item_id=item_id).first()
    if fav:
        db.session.delete(fav)
        db.session.commit()
        flash("Removed from favorites.")
    return redirect(request.form.get("next") or url_for("favorites"))


if __name__ == "__main__":
    app.run(debug=True)