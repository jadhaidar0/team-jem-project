# Radio Passport

Travel the world through live radio. Radio Passport is a Flask web app for
searching and listening to live radio stations from around the world, using the
free [Radio Browser API](https://api.radio-browser.info). GIN446 Group 06.

## Run locally

Requirements: Python 3.10 or newer and git.

1. Clone the repository and open the project folder:
   ```bash
   git clone <repository-url>
   cd team-jem-project
   ```
2. Create and activate a virtual environment:
   ```bash
   python -m venv venv
   venv\Scripts\activate          # Windows (PowerShell)
   source venv/bin/activate       # macOS / Linux
   ```
3. Install the dependencies:
   ```bash
   pip install -r requirements.txt
   ```
4. Optional: set environment variables (see `.env.example`). Without them the
   app uses a development secret key and a local SQLite file (`app.db`).
   - `SECRET_KEY`: session secret
   - `DATABASE_URL`: PostgreSQL URL (used on Render)
5. Start the app:
   ```bash
   flask run --debug
   ```
   Then open http://127.0.0.1:5000

## Browsing and API

Station data comes live from Radio Browser; nothing about stations is stored in
our database. All API calls live in `api_client.py`, so the data source can be
changed in one place.

### Pages

| Route | What it shows |
|---|---|
| `/` | Search box and the most popular countries |
| `/search?q=&country=&tag=&page=` | Search by name, country code and/or genre, 30 results per page |
| `/station/<uuid>` | One station: details and a player |
| `/countries` | All countries grouped by continent, with station counts |
| `/country/<code>?page=` | The stations of one country, 30 per page |
| `/genres` | The 50 most popular genres, each linking to a search |

### How the API is used

- **Only working, secure stations:** every search asks for `is_https=true` and
  `hidebroken=true`.
- **Responsible use:** every request sends the User-Agent
  `RadioPassport/1.0 (GIN446 Group 06)` and has a 5-second timeout. Opening a
  station page registers one click (`/json/url/<uuid>`), as the API asks.
- **Caching:** the country and genre lists are kept in memory for 24 hours. If
  the API is down when they expire, the older lists keep being used.
- **Mirror fallback:** if a Radio Browser server times out, can't be reached or
  returns a 5xx error, the app tries the other mirrors (from `/json/servers`,
  plus a built-in backup list) in random order and keeps using the first one
  that answers.
- **Errors:** if no server answers, the user sees a friendly error page (503)
  instead of a crash. Unknown pages and stations show a 404 page.
- **Blocked countries:** stations from Antarctica and its territories
  (`AQ`, `BV`, `TF`) are never listed, searched, shown or played
  (`BLOCKED_COUNTRY_CODES` in `api_client.py`).

### Input validation

All search input is checked on the server (`validators.py`):

| Parameter | Rule |
|---|---|
| `q` | 1–60 characters after trimming spaces (optional) |
| `country` | Must be a code from the API's country list |
| `tag` | Up to 30 characters |
| `page` | A whole number from 1 to 50 |
| station id | Must be a valid UUID |

Invalid input shows a message on the page with status 400.

### Files

| File | Purpose |
|---|---|
| `api_client.py` | All Radio Browser calls, caching, mirrors, blocked countries |
| `validators.py` | Server-side input checks |
| `continents.py` | Country code to continent, for `/countries` |
| `app.py` | Routes and error pages |
| `templates/` | `search.html`, `station.html`, `countries.html`, `country.html`, `genres.html`, `home.html`, `error.html` |


