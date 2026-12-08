"""Server-side input validation for Radio Passport.

Every validator returns a tuple (value, error):
    - value: the cleaned value to use (stripped, converted, normalised),
             or None when the input is invalid
    - error: None when the input is valid, otherwise a short message
             that can be shown to the user

Usage in a route:
    q, error = validate_query(request.args.get("q"))
    if error:
        return render_template("search.html", error=error), 400
"""

import uuid #python uuid library
import re #python's regular expression module
QUERY_MIN_LENGTH = 1 #search is at least one character long
QUERY_MAX_LENGTH = 60 #search is at most 60 charac
TAG_MAX_LENGTH = 30 #tag (genre) max length is 30
PAGE_MIN = 1 #minimum page number
PAGE_MAX = 50 #maximum page number
PAGE_DEFAULT = 1 #default page number


def validate_query(q):
    """Search text: 1-60 characters after stripping spaces."""
    if q is None:
        return None, "Please enter a search term."
    q = str(q).strip()
    if len(q) < QUERY_MIN_LENGTH:
        return None, "Please enter a search term."
    if len(q) > QUERY_MAX_LENGTH:
        return None, f"Search text must be {QUERY_MAX_LENGTH} characters or fewer."
    return q, None
#this function validates the length of a search query: if none and in between min and max range

def validate_country(code, countries):
    """Country code: must be in the list returned by get_countries().

    An empty code means "no country filter" and returns (None, None).
    `countries` may be a list of dicts from the API (with an
    "iso_3166_1" key) or a plain list of code strings.
    """
    if code is None or str(code).strip() == "":
        return None, None
    code = str(code).strip().upper() #if empty, returns none

    # Format check first: exactly two ASCII letters (ISO 3166-1 alpha-2).
    if len(code) != 2 or not all("A" <= ch <= "Z" for ch in code):
        return None, "Country code must be 2 letters." #checks the country code format first

    # If the API was down, the list is empty: say so instead of
    # wrongly calling every code unknown.
    if not countries:
        return None, "Country list unavailable, please try again later."

    allowed = set() #build the set of allowed codes
    for country in countries or []:
        if isinstance(country, dict):
            iso = country.get("iso_3166_1") #get the country code from the dictionary
        else:
            iso = country #or use the country code itself 
        if iso:
            allowed.add(str(iso).upper()) #add it to allowed

    if code not in allowed:
        return None, "Unknown country code."
    return code, None #check if the code entered as attribute is in the list of allowed codes


def validate_tag(tag):
    """Genre tag: up to 30 characters. Empty means "no genre filter"."""
    if tag is None:
        return None, None
    tag = str(tag).strip().lower()
    if tag == "":
        return None, None
    if len(tag) > TAG_MAX_LENGTH:
        return None, f"Genre must be {TAG_MAX_LENGTH} characters or fewer."
    return tag, None
#checks if none and if within range of min and max

def validate_page(page):
    """Page number: a whole number from 1 to 50, default 1."""
    if page is None or (isinstance(page, str) and page.strip() == ""):
        return PAGE_DEFAULT, None #return none if none or empty string, or spaces only string
    if isinstance(page, bool):
        return None, "Page must be a whole number." #treating boolean to not think it is a page number (1)
    if isinstance(page, int):
        number = page #if page is already an integer, return it as it is
    else:
        text = str(page).strip()
        # Only ASCII 0-9: str.isdigit() also accepts "²" (crashes int())
        # and other scripts' digits such as "٣".
        if not text or not all("0" <= ch <= "9" for ch in text):
            return None, "Page must be a whole number." #check if it is between 0 and 9, every digit
        number = int(text)
    if number < PAGE_MIN or number > PAGE_MAX: #check if it is between min and max
        return None, f"Page must be between {PAGE_MIN} and {PAGE_MAX}."
    return number, None #if all is clear, return the number


def validate_uuid(value):
    """Station id: must parse with Python's uuid.UUID.

    Returns the canonical lowercase string form on success.
    """
    if value is None:
        return None, "Invalid station id." #if none, return invalid station
    try:
        parsed = uuid.UUID(str(value).strip()) #read as UUID, the stripped value of the string
    except (ValueError, AttributeError, TypeError):
        return None, "Invalid station id." #catch value error (invalid UUID), Or attribute error (int value has no replace value), Or Type error (none)
    return str(parsed), None #return parsed string


# Michael: account, favourite and journey validators go below, same (value, error) style

def validate_username(username):
    if not isinstance(username, str):
        return False

    if not re.fullmatch(r"[A-Za-z0-9_]{3,20}", username):
        return False

    return True


def validate_password(password):
    if not isinstance(password, str):
        return False

    if len(password) < 8:
        return False

    if not re.search(r"[0-9]", password):
        return False

    if not re.search(r"[!@#$%^&*()_+\-={}\[\]:;\"'<>,.?/\\|`~]", password):
        return False

    return True


def validate_signup(username, password):
    if not validate_username(username):
        return False, "Username must contain 3 to 20 letters, numbers or underscores."

    if not validate_password(password):
        return False, "Password must contain at least 8 characters, one number and one special character."

    return True, None


def validate_login(username, password):
    if not validate_username(username):
        return False, "Invalid username."

    if not validate_password(password):
        return False, "Invalid password."

    return True, None

def validate_note(note):
    """Validate a favorite station note."""

    if not isinstance(note, str):
        return None, "Invalid note."

    note = note.strip()

    if len(note) > 300:
        return None, "Note must not exceed 300 characters."

    return note, None
def validate_rating(rating):
    """Validate an optional rating from 1 to 5."""

    if rating is None or rating == "":
        return None, None

    if not isinstance(rating, str):
        return None, "Invalid rating."

    rating = rating.strip()

    if rating not in ("1", "2", "3", "4", "5"):
        return None, "Rating must be between 1 and 5."

    return int(rating), None

# ---------- Journey validators ----------


def validate_journey_title(title):
    """Validate the title of a journey."""

    if not isinstance(title, str):
        return None, "Invalid journey title."

    title = title.strip()

    if not title:
        return None, "Journey title is required."

    if len(title) > 80:
        return None, "Journey title must not exceed 80 characters."

    return title, None


def validate_journey_description(description):
    """Validate an optional journey description."""

    if not isinstance(description, str):
        return None, "Invalid journey description."

    description = description.strip()

    if len(description) > 500:
        return None, "Description must not exceed 500 characters."

    return description, None


def validate_move_direction(direction):
    """Validate the direction used to reorder a stop."""

    if direction not in ("up", "down"):
        return None, "Invalid movement direction."

    return direction, None
