
"""Flask radio station application.

Radio content comes from api_client.py. The database stores user accounts,
favorite stations, journeys and journey stops. Authentication uses usernames
and passwords with Flask sessions.

Run locally: python -m flask run --debug
"""

import logging
import os
from functools import wraps

from flask import (Flask, render_template, request, redirect, url_for,
                   session, flash, abort)
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy.exc import IntegrityError

from models import db, User, FavoriteStation, Journey, JourneyStop
import api_client
from validators import (
    validate_signup,
    validate_login,
    validate_note,
    validate_rating
)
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


@app.context_processor
def inject_globals():
    """Make the logged-in user and saved station IDs available in templates."""

    user = None
    favorite_ids = set()

    if "user_id" in session:
        user = db.session.get(User, session["user_id"])

        if user:
            favorite_ids = {
                f.station_uuid for f in user.favorites
            }

    return {
        "current_user": user,
        "favorite_ids": favorite_ids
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

@app.route("/")
def home():
    # The start page should still load if the API is down.

    try:
        countries = api_client.popular_countries(8)

    except api_client.ApiError:
        countries = []

    return render_template(
        "home.html",
        popular_countries=countries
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

    if not filters:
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

    groups = group_by_continent(
        api_client.get_countries()
    )

    total = sum(
        len(members) for _, members in groups
    )

    return render_template(
        "countries.html",
        groups=groups,
        total=total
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

    context = {
        "country": info,
        "continent": continent_of(code),
        "errors": [],
        "stations": [],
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
        item["tag_list"] = _tag_list(
            item.get("tags")
        )

    context.update(
        stations=stations,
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


@app.route("/genres")
def genres():
    """Display the most popular radio genres."""

    return render_template(
        "genres.html",
        genres=api_client.get_genres()
    )


# ---------- station page (Emmanuel) ---------------------------------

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

    return render_template(
        "station.html",
        station=data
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


@app.route("/favorites")
@login_required
def favorites():

    items = FavoriteStation.query.filter_by(
        user_id=session["user_id"]
    ).order_by(
        FavoriteStation.id.desc()
    ).all()

    return render_template(
        "favorites.html",
        favorites=items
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



# ---------- Start application --------------------------------------

if __name__ == "__main__":
    app.run(debug=True)
