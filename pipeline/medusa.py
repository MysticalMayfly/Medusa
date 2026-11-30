#!/opt/homebrew/bin/python3
"""
Medusa: weekly JustWatch India crawler (horror movies + shows), enriched from TMDB and Wikidata.

Open Update.app (in this folder): its window shows progress per worker, countdown, steps, schedule,
log, Run / Pause / Retry, the 10% review (Approve / Reject) and the Review tab (review flags).
Opening it also sets up the hourly launchd check and makes Update.app open at login.

Command line (Homebrew Python, standard library only):
  python3 medusa.py              Run now in this terminal (resumes an unfinished run)
  python3 medusa.py --app        Page server behind Update.app's window (started by the app)
  python3 medusa.py --scheduled  What launchd runs hourly: resume an interrupted run silently, or,
                                 once the last fetch is 7+ days old, ask Run now / Postpone (1 hour)
  python3 medusa.py --approve    Save a run that is waiting for review (list changed > 10%)
  python3 medusa.py --reject     Discard a run that is waiting for review
  python3 medusa.py --build-app  (Re)create Update.app
  python3 medusa.py --uninstall  Remove the launchd check and the login item

Fetch lists: movies 10k, movies 25k, shows 10k, shows 25k (see LISTS).

One run = independent workers that start as soon as JustWatch delivers titles:
  JustWatch lists (every run, 100 titles per request, 1.1 s apart: membership, scores, offers, play links and
                   every title-page field — IDs, genres, countries, age rating, poster, backdrops, trailer list)
  TMDB (new titles + missing data / open flags; a constant 40 requests per second)
  Wikidata (English names, franchise fallback; batches of 50)
  Offer link checker (new/changed links; all links once a week; small window for some providers)
  Trailer checker (new trailers only; always 20 at a time, notification when YouTube asks "are you a bot"; YouTube metadata via yt-dlp: plays without login?
                  English audio?; borders from YouTube's storyboard images via ffmpeg cropdetect)
Everything is kept in Medusa_temp.db and reaches Medusa.db in one push at the end, after a backup.

Medusa.db tables
  titles     movies; medusa_id MD000001… (permanent)
  shows      TV shows; medusa_id MS000001… (permanent); no seasons/episodes
  platforms  provider list; platform_id PF01… (permanent); justwatch_tags maps JustWatch codes
  offers     India offers from the provider list; linked by medusa_id + platform_ids; link checks
  posters, backdrops, trailers   linked by medusa_id; position = JustWatch's order (1, 2, …);
             images are JustWatch templates for https://images.justwatch.com ({profile}, {format})
  franchises franchise_id FR0001… (permanent); titles/shows point to it
  review_flags  things for you to decide in Update.app (open / auto-fixed / resolved)

Other files (all inside this folder): .tmdb_key (TMDB Read Access Token, never logged),
.bin/ (Update.app build files), Medusa_temp.db, Backups/, logs/.
Link checks for JioHotstar, Crunchyroll, Lionsgate Play, SonyLiv and Zee5 run in a panel at the bottom of
Update.app's window. .work/ holds storyboard images for a moment while a trailer is measured.
"""
import argparse
import collections
import concurrent.futures as cf
import datetime as dt
import fcntl
import hashlib
import http.client
import json
import logging
import math
import os
import re
import sqlite3
import statistics
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

# ---------------------------------------------------------------- settings
BASE = Path(__file__).resolve().parent
SCRIPT = BASE / "medusa.py"
DB = BASE / "Medusa.db"
TEMP = BASE / "Medusa_temp.db"
BACKUPS = BASE / "Backups"
LOGS = BASE / "logs"
LOG_FILE = LOGS / "medusa.log"
STATUS = LOGS / "status.json"      # live run status, read by the control page
SCHED = LOGS / "schedule.json"     # last check, postpone, last run totals, last full link check
LOCK = BASE / ".medusa.lock"       # held by the process doing a run
PAUSE = BASE / ".pause"            # present = user pressed Pause
APP = BASE / "Update.app"
TMDB_KEY_FILE = BASE / ".tmdb_key"

PROVIDERS = "PROVIDER_LIST"   # replaced at run time by every JustWatch tag in the platforms table
LISTS = {   # name: (kind, JustWatch link) — the filters are taken from the link itself
    "movies 10k": ("movie", "https://www.justwatch.com/in/movies?providers_type=all&genres=hrr&min_runtime=45&release_year_from=2000&votes_imdb=10000&exclude_production_countries=IN&providers=" + PROVIDERS + "&monetization_types=flatrate,free,ads,rent,buy"),
    "movies 25k": ("movie", "https://www.justwatch.com/in/movies?providers_type=all&genres=hrr&min_runtime=45&release_year_from=2000&votes_imdb=25000&exclude_production_countries=IN"),
    "shows 10k": ("show", "https://www.justwatch.com/in/tv-shows?providers_type=all&exclude_genres=rma&release_year_from=2000&votes_imdb=10000&exclude_production_countries=IN&providers=" + PROVIDERS + "&monetization_types=flatrate,free,ads,rent,buy"),
    "shows 25k": ("show", "https://www.justwatch.com/in/tv-shows?providers_type=all&exclude_genres=rma&release_year_from=2000&votes_imdb=25000&exclude_production_countries=IN"),
}
KINDS = {"movie": {"table": "titles", "prefix": "MD", "label": "movies"},
         "show": {"table": "shows", "prefix": "MS", "label": "shows"}}

# Seeded into the platforms table; platform_id never changes. New tags here are added to existing rows
# (union, never removed). A channel tag belongs to both the brand and the host.
PLATFORMS = [
    ("PF01", "Prime Video",      "prv,pva,aim,amz,amp,mgp,lga,sol,app,pep,mse,asa,amu,mni,cra,avl,aam,abp,adp,ani,cnr"),
    ("PF02", "Netflix",          "nfx,nfk,nfa"),
    ("PF03", "JioHotstar",       "jhs"),
    ("PF04", "MGM+",             "mgp,epx"),
    ("PF05", "Lionsgate Play",   "lgp,lga,lpa"),
    ("PF06", "SonyLiv",          "snl,sol"),
    ("PF07", "Zee5",             "zee"),
    ("PF08", "AppleTV+",         "atp,itu,lpa,ppa,avl"),
    ("PF09", "Movie Sphere+",    "mov,mse"),
    ("PF10", "Crunchyroll",      "cru,cra"),
    ("PF11", "Paramount+",       "ppp,ppe,ppa,app"),
    ("PF12", "Peacock+",         "pct,pcp,pep"),
    ("PF13", "Hulu",             "hlu"),
    ("PF14", "AirtelXtreamPlay", ""),
    ("PF15", "HBO",              "mxx"),
    ("PF16", "Disney",           "dnp,dnw"),
]
HOSTS = {"PF01", "PF08"}  # Prime Video, AppleTV+: for a channel, the main platform is the brand
# TMDB show networks / movie production companies → provider list (network_ids)
NETWORK_RULES = [
    (r"\bhbo\b|^max$|\bhbo max\b", "PF15"), (r"disney", "PF16"), (r"\bhulu\b", "PF13"),
    (r"peacock", "PF12"), (r"paramount", "PF11"), (r"\bmgm\b|metro-goldwyn|\bepix\b", "PF04"),
    (r"netflix", "PF02"), (r"amazon|prime video", "PF01"), (r"\bapple\b", "PF08"),
    (r"crunchyroll", "PF10"), (r"lionsgate", "PF05"), (r"sony ?liv", "PF06"), (r"\bzee5\b", "PF07"),
    (r"hotstar", "PF03"),
]

API = "https://apis.justwatch.com/graphql"
HEADERS = {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0 (Macintosh) medusa-crawler"}
BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 (KHTML, like Gecko) "
              "Version/17.0 Safari/605.1.15")
MIN_GAP = 1.1          # seconds between JustWatch requests
RETRIES = 6            # attempts per request; back-off 2, 4, 8, 16, 32 s
PAGE_SIZE = 100
CHANGE_LIMIT = 0.10    # > 10% change in list size -> manual review before saving (movies, shows separately)
LINK_RECHECK = dt.timedelta(days=6, hours=12)   # "all links once a week"
TMDB_RATE_LIMIT = 40.0   # requests/s, constant
TMDB_THREADS = 48     # enough requests in flight to actually reach 40/s (TMDB answers in ~0.8 s)
RUN_EVERY = dt.timedelta(days=7)
CHECK_EVERY = 3600     # launchd check interval (seconds)
POSTPONE = dt.timedelta(minutes=55)  # "Postpone" = ask again at the next hourly check
PORT = int(os.environ.get("MEDUSA_PORT", "8787"))
PYTHON = "/opt/homebrew/bin/python3"
LABEL = "com.pipeline.medusa"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
TS = "%Y-%m-%d %H:%M:%S"

COMMON_COLUMNS = [
    "justwatch_id", "page_link", "title", "year", "runtime", "imdb_score", "imdb_votes",
    "tmdb_score", "tmdb_popularity", "rotten_tomatoes", "main_platform_id", "platform_ids",
    "original_title", "release_date", "imdb_id", "wikidata_id", "tmdb_id", "genres", "countries",
    "age_rating", "summary", "tagline",
]
TABLE_COLUMNS = {
    "titles": ["medusa_id", *COMMON_COLUMNS, "director", "network_ids", "franchise_id", "franchise_position",
               "updated_at"],
    "shows": ["medusa_id", *COMMON_COLUMNS, "network", "network_ids", "franchise_id", "franchise_position",
              "updated_at"],
}
KEEP_IF_EMPTY = {"original_title", "release_date", "imdb_id", "wikidata_id", "tmdb_id", "genres", "countries",
                 "age_rating"}   # title-page fields: a missing value this run keeps the stored one
OFFER_COLUMNS = [
    "medusa_id", "justwatch_tag", "justwatch_platform", "platform_ids", "type", "quality",
    "price", "price_value", "currency", "link", "deeplink", "link_status", "link_final_url",
    "deeplink_status", "deeplink_final_url", "checked_at", "updated_at",
]
TRAILER_COLUMNS = [
    "medusa_id", "position", "title", "type", "language", "youtube_id", "youtube_url",
    "plays_without_login", "failure_reason", "english_audio", "content_aspect", "crop", "include",
    "status", "checked_at", "updated_at",
]


def _create(name, columns, extra):
    types = collections.defaultdict(lambda: "TEXT", {
        "year": "INTEGER", "runtime": "INTEGER", "imdb_score": "REAL", "imdb_votes": "INTEGER",
        "tmdb_score": "REAL", "tmdb_popularity": "REAL", "rotten_tomatoes": "INTEGER",
        "franchise_position": "INTEGER", "price_value": "REAL", "position": "INTEGER",
        "content_aspect": "REAL"})
    cols = ", ".join(f"{c} {types[c]}" for c in columns)
    return f"CREATE TABLE IF NOT EXISTS {name}({cols}{', ' + extra if extra else ''})"


SCHEMA = {
    "platforms": "CREATE TABLE IF NOT EXISTS platforms(platform_id TEXT PRIMARY KEY, platform_name TEXT NOT NULL, justwatch_tags TEXT)",
    "titles": _create("titles", TABLE_COLUMNS["titles"], "PRIMARY KEY(medusa_id), UNIQUE(justwatch_id)"),
    "shows": _create("shows", TABLE_COLUMNS["shows"], "PRIMARY KEY(medusa_id), UNIQUE(justwatch_id)"),
    "offers": _create("offers", OFFER_COLUMNS, "PRIMARY KEY(medusa_id, justwatch_tag, type, quality, link)"),
    "posters": "CREATE TABLE IF NOT EXISTS posters(medusa_id TEXT PRIMARY KEY, poster_url TEXT, updated_at TEXT)",
    "backdrops": "CREATE TABLE IF NOT EXISTS backdrops(medusa_id TEXT NOT NULL, position INTEGER NOT NULL, backdrop_url TEXT, updated_at TEXT, PRIMARY KEY(medusa_id, position))",
    "trailers": _create("trailers", TRAILER_COLUMNS, "PRIMARY KEY(medusa_id, position)"),
    "franchises": "CREATE TABLE IF NOT EXISTS franchises(franchise_id TEXT PRIMARY KEY, name TEXT, tmdb_collection_id TEXT, wikidata_id TEXT, source TEXT, updated_at TEXT)",
    "review_flags": "CREATE TABLE IF NOT EXISTS review_flags(medusa_id TEXT, field TEXT, justwatch_value TEXT, other_value TEXT, source TEXT, reason TEXT, status TEXT, created_at TEXT)",
}
INDEXES = ["CREATE INDEX IF NOT EXISTS offers_by_title ON offers(medusa_id)",
           "CREATE INDEX IF NOT EXISTS trailers_by_youtube ON trailers(youtube_id)",
           "CREATE INDEX IF NOT EXISTS flags_by_title ON review_flags(medusa_id, status)"]
# poster_url / backdrop_url are JustWatch templates: https://images.justwatch.com + the template with
# {profile} (e.g. s718, s1920) and {format} (webp or jpg) filled in.

LIST_QUERY = """
query List($country: Country!, $language: Language!, $first: Int!, $after: String, $filter: TitleFilter, $packages: [String!]) {
  popularTitles(country: $country, first: $first, after: $after, filter: $filter, sortBy: POPULAR) {
    totalCount
    pageInfo { endCursor hasNextPage }
    edges { node { id
      content(country: $country, language: $language) {
        title fullPath originalReleaseYear runtime
        scoring { imdbScore imdbVotes tmdbScore tmdbPopularity tomatoMeter }
        originalTitle originalReleaseDate
        externalIds { imdbId wikidataId tmdbId }
        genres { translation(language: $language) }
        productionCountries ageCertification
        posterUrl
        backdrops { backdropUrl }
        clipsV2(input: {types: [TRAILER], languages: ["en"], sourceTypes: [YOUTUBE]}) {
          title type language sources { youtube { externalId } } }
      }
      watchNowOffer(country: $country, platform: WEB) { package { clearName shortName } }
      offers(country: $country, platform: WEB, filter: {packages: $packages}) {
        monetizationType presentationType retailPrice(language: $language) retailPriceValue currency
        standardWebURL deeplinkURL(platform: WEB) package { clearName shortName }
      }
    } }
  }
}"""

WORKERS = ["JustWatch lists", "TMDB", "Wikidata", "Link checker", "Trailer checker"]
STEPS = [*LISTS, "TMDB", "Wikidata", "Link checks", "Trailer checks",
         "Change check", "Backing up", "Updating Medusa.db", "Done"]
STEP = {name: i for i, name in enumerate(STEPS)}
TEMP_VERSION = "3"   # Medusa_temp.db layout; a temp db from another version is discarded, never saved

# ---------------------------------------------------------------- logging
LOGS.mkdir(exist_ok=True)
log = logging.getLogger("medusa")
log.setLevel(logging.INFO)
_fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", TS)
for _h in (logging.FileHandler(LOG_FILE), logging.StreamHandler(sys.stdout)):
    _h.setFormatter(_fmt)
    log.addHandler(_h)


def read_json(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def write_json(path, data):
    tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data))
    os.replace(tmp, path)


_sched_lock = threading.Lock()


def update_sched(**kw):
    with _sched_lock:
        s = read_json(SCHED, {})
        s.update(kw)
        write_json(SCHED, s)


def now_ts():
    return dt.datetime.now().strftime(TS)


# ---------------------------------------------------------------- live status (written by the run)
STATE = {}
_state_lock = threading.Lock()
_last_write = 0.0


def set_state(force=True, **kw):
    global _last_write
    with _state_lock:
        STATE.update(kw, pid=os.getpid(), ts=time.time())
        if force or time.time() - _last_write > 0.5:
            write_json(STATUS, STATE)
            _last_write = time.time()


def set_worker(name, **kw):
    with _state_lock:
        w = STATE.setdefault("workers", {}).setdefault(name, {"status": "waiting", "done": 0, "total": 0})
        w.update(kw)
    set_state(force=False)


class Rate:
    """Average seconds per finished item, for the countdown."""
    def __init__(self):
        self.times = collections.deque(maxlen=30)

    def tick(self):
        self.times.append(time.monotonic())

    def eta(self, remaining, default):
        per = ((self.times[-1] - self.times[0]) / (len(self.times) - 1)) if len(self.times) >= 3 else default
        return round(remaining * per)


# ---------------------------------------------------------------- errors, pause, stop
class GraphQLError(RuntimeError):
    pass


class Paused(Exception):
    pass


STOP = threading.Event()        # set when a worker fails or Pause is pressed: all workers stop


def check_pause():
    if PAUSE.exists():
        STOP.set()
        raise Paused()
    if STOP.is_set():
        raise Paused()


# ---------------------------------------------------------------- JustWatch
_jw_lock = threading.Lock()
_last_request = 0.0


def gql(query, variables, worker="JustWatch lists"):
    """One JustWatch GraphQL request: at least MIN_GAP seconds after the previous one (all JustWatch
    workers share this), retried with back-off."""
    global _last_request
    payload = json.dumps({"query": query, "variables": variables}).encode()
    for attempt in range(1, RETRIES + 1):
        check_pause()
        with _jw_lock:
            wait = MIN_GAP - (time.monotonic() - _last_request)
            if wait > 0:
                time.sleep(wait)
            try:
                req = urllib.request.Request(API, data=payload, headers=HEADERS)
                with urllib.request.urlopen(req, timeout=60) as r:
                    body = json.load(r)
                err = None
            except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError) as e:
                body, err = None, e
            finally:
                _last_request = time.monotonic()   # gap counted from the end of the previous request
        if body is not None and body.get("errors"):
            err = GraphQLError("GraphQL: " + str(body["errors"][0].get("message")))
        if err is None:
            return body["data"]
        if attempt == RETRIES:
            log.error("%s: request failed %d times, giving up: %s", worker, RETRIES, err)
            raise err
        delay = 2 ** attempt
        log.warning("%s: problem: %s. Retrying in %ss (attempt %d of %d)", worker, err, delay, attempt + 1, RETRIES)
        set_worker(worker, retrying=f"{err} · retry {attempt + 1}/{RETRIES} in {delay}s")
        time.sleep(delay)
        set_worker(worker, retrying=None)


def link_to_filter(url):
    """Translate a JustWatch list link into the same filter the page sends. Unknown params stop the run."""
    u = urlparse(url)
    country, kind = u.path.strip("/").split("/")[:2]
    types = {"movies": "MOVIE", "tv-shows": "SHOW"}
    if kind not in types:
        raise ValueError(f"Expected a /movies or /tv-shows link: {url}")
    f = {"objectTypes": [types[kind]]}
    for k, (v,) in parse_qs(u.query).items():
        if k == "providers_type":      # display option on the page; not a title filter
            continue
        elif k == "genres":
            f["genres"] = v.split(",")
        elif k == "exclude_genres":
            f["excludeGenres"] = v.split(",")
        elif k == "min_runtime":
            f["runtime"] = {"min": int(v)}
        elif k == "release_year_from":
            f["releaseYear"] = {"min": int(v)}
        elif k == "votes_imdb":
            f["imdbVotes"] = {"min": int(v)}
        elif k == "exclude_production_countries":
            f["excludeProductionCountries"] = v.split(",")
        elif k == "providers":
            f["packages"] = v.split(",")
        elif k == "monetization_types":
            f["monetizationTypes"] = [x.upper() for x in v.split(",")]
        else:
            raise ValueError(f"Unknown filter '{k}' in link: {url}")
    return country.upper(), f


# ---------------------------------------------------------------- providers
def platform_map(rows):
    """{justwatch_tag: [platform_id, ...]} from (platform_id, justwatch_tags) rows."""
    m = collections.defaultdict(list)
    for pid, tags in rows:
        for tag in filter(None, (x.strip() for x in (tags or "").split(","))):
            if pid not in m[tag]:
                m[tag].append(pid)
    return m


def merged_platform_rows():
    """Provider rows as they will be after this build's tags are added (DB tags ∪ PLATFORMS tags)."""
    tags = {pid: set(filter(None, t.split(","))) for pid, _, t in PLATFORMS}
    if DB.exists():
        con = sqlite3.connect(DB)
        try:
            for pid, t in con.execute("SELECT platform_id, justwatch_tags FROM platforms"):
                tags.setdefault(pid, set()).update(filter(None, (t or "").split(",")))
        except sqlite3.OperationalError:
            pass
        con.close()
    return [(pid, ",".join(sorted(t))) for pid, t in tags.items()]


def main_platform(ids):
    brands = [i for i in ids if i not in HOSTS]
    if not brands and len(ids) > 1:            # e.g. avl = Apple TV through Amazon: Apple is the brand
        brands = [i for i in ids if i != "PF01"]
    return (brands or ids or [None])[0]


def join_ids(ids):
    return ",".join(sorted(set(ids))) or None


def network_ids(names):
    out = set()
    for n in names:
        for pat, pid in NETWORK_RULES:
            if re.search(pat, n.lower()):
                out.add(pid)
    return join_ids(out)


# ---------------------------------------------------------------- temp db (resume)
def open_temp():
    t = sqlite3.connect(TEMP, timeout=60, check_same_thread=False)
    t.execute("PRAGMA journal_mode=WAL")
    t.execute("PRAGMA busy_timeout=60000")
    t.executescript("""
        CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE IF NOT EXISTS lists(name TEXT PRIMARY KEY, total INTEGER, cursor TEXT, done INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS list_titles(name TEXT, justwatch_id TEXT, PRIMARY KEY(name, justwatch_id));
        CREATE TABLE IF NOT EXISTS items(justwatch_id TEXT PRIMARY KEY, kind TEXT, list_data TEXT,
            need_tmdb INTEGER DEFAULT 0, tmdb_data TEXT, tmdb_done INTEGER DEFAULT 0,
            wd_data TEXT, wd_done INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS links(url TEXT PRIMARY KEY, titles TEXT, result TEXT, done INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS trailer_checks(youtube_id TEXT PRIMARY KEY, result TEXT, done INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS checker_jobs(id INTEGER PRIMARY KEY, kind TEXT, payload TEXT, state TEXT,
                                                result TEXT, taken_at REAL);
    """)
    return t


def meta(t, k, v=None):
    if v is not None:
        with t:
            t.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, v))
        return v
    r = t.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    return r[0] if r else None


def temp_meta(k):
    if not TEMP.exists():
        return None
    t = sqlite3.connect(TEMP, timeout=30)
    try:
        r = t.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    except sqlite3.OperationalError:
        r = None
    t.close()
    return r[0] if r else None


def remove_temp():
    for suffix in ("", "-journal", "-wal", "-shm"):
        Path(str(TEMP) + suffix).unlink(missing_ok=True)


# ---------------------------------------------------------------- Medusa.db snapshot (read-only during a run)
def medusa_snapshot():
    """What the run needs to know about Medusa.db: per JustWatch ID its medusa_id, IDs, whether TMDB data
    is there and open flags; plus known links and checked / never-checked trailers."""
    snap = {"items": {}, "links": {}, "checked_trailers": set(), "trailer_ids": collections.defaultdict(set),
            "unchecked_trailers": set()}
    if not DB.exists():
        return snap
    con = sqlite3.connect(DB)
    try:
        flags = {r[0] for r in con.execute("SELECT medusa_id FROM review_flags WHERE status='open'")}
    except sqlite3.OperationalError:
        flags = set()
    for table in ("titles", "shows"):
        cols = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
        if not cols:
            continue
        sel = ", ".join(c if c in cols else "NULL" for c in ("medusa_id", "justwatch_id", "imdb_id", "tmdb_id", "summary", "wikidata_id"))
        for mid, jw, imdb, tmdb, summary, wd in con.execute(f"SELECT {sel} FROM {table}"):
            snap["items"][jw] = {"medusa_id": mid, "imdb_id": imdb, "tmdb_id": tmdb, "summary": summary, "wikidata_id": wd,
                                 "flagged": mid in flags}
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(offers)")}
        if "link_status" in cols:
            for link, ls, deeplink, ds in con.execute("SELECT link, link_status, deeplink, deeplink_status FROM offers"):
                if link and ls:
                    snap["links"][link] = ls
                if deeplink and ds:
                    snap["links"][deeplink] = ds
        tcols = {r[1] for r in con.execute("PRAGMA table_info(trailers)")}
        for mid, yid, chk in con.execute(f"SELECT medusa_id, youtube_id, {'checked_at' if 'checked_at' in tcols else 'NULL'} FROM trailers"):
            snap["trailer_ids"][mid].add(yid)
            if chk:
                snap["checked_trailers"].add(yid)
            elif yid:
                snap["unchecked_trailers"].add(yid)
    except sqlite3.OperationalError:
        pass
    con.close()
    return snap


# ---------------------------------------------------------------- log lines
def _n(v, fmt="{}"):
    return "–" if v is None else fmt.format(v)


def describe(c, extra=""):
    s = c.get("scoring") or {}
    return (f"{c.get('title')} ({_n(c.get('originalReleaseYear'))}, {_n(c.get('runtime'))} min) | "
            f"IMDb {_n(s.get('imdbScore'))} · {_n(int(s['imdbVotes']) if s.get('imdbVotes') else None, '{:,}')} votes | "
            f"TMDB {_n(s.get('tmdbScore'))} · pop {_n(s.get('tmdbPopularity'))} | "
            f"RT {_n(s.get('tomatoMeter'), '{}%')}{extra}")


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return " ".join(re.findall(r"[a-z0-9]+", s))


# ---------------------------------------------------------------- worker: JustWatch lists
def worker_lists(t, snap, pm):
    name_w = "JustWatch lists"
    packages = sorted(pm)
    full_links = needs_full_link_check()
    total_pages = 0
    progress_lists(t)                       # a resumed run skips finished lists: show them straight away
    for name, (kind, url) in LISTS.items():
        r = t.execute("SELECT cursor, done FROM lists WHERE name=?", (name,)).fetchone()
        if r and r[1]:
            continue
        country, filt = link_to_filter(url)
        if "packages" in filt:   # the 10k lists: the provider list's tags
            filt["packages"] = packages
        cursor = r[0] if r else None
        log.info("%s: %s", name, "resuming" if cursor else "starting")
        while True:
            check_pause()
            data = gql(LIST_QUERY, {"country": country, "language": "en", "first": PAGE_SIZE, "after": cursor,
                                    "filter": filt, "packages": packages}, name_w)["popularTitles"]
            edges = data["edges"]
            with t:
                for e in edges:
                    n = e["node"]
                    jw = n["id"]
                    known = snap["items"].get(jw)
                    need_tmdb = (not known) or (not known["summary"]) or known["flagged"]
                    t.execute("INSERT INTO items(justwatch_id, kind, list_data, need_tmdb) VALUES(?,?,?,?) "
                              "ON CONFLICT(justwatch_id) DO UPDATE SET list_data=excluded.list_data",
                              (jw, kind, json.dumps(n), int(need_tmdb)))
                    for c in n["content"].get("clipsV2") or []:          # trailers never checked before
                        yid = ((c.get("sources") or {}).get("youtube") or {}).get("externalId")
                        if yid and yid not in snap["checked_trailers"]:
                            t.execute("INSERT OR IGNORE INTO trailer_checks(youtube_id) VALUES(?)", (yid,))
                    t.execute("INSERT OR IGNORE INTO list_titles VALUES(?,?)", (name, jw))
                    titles = [n["content"]["title"]]
                    for o in n.get("offers") or []:
                        for u in (o.get("standardWebURL"), o.get("deeplinkURL")):
                            if u and not any(h in urlparse(u).netloc for h in APPLE_HOSTS) and (full_links or u not in snap["links"]):
                                t.execute("INSERT OR IGNORE INTO links(url, titles) VALUES(?,?)", (u, json.dumps(titles)))
                cursor = data["pageInfo"]["endCursor"] or cursor
                t.execute("INSERT INTO lists(name,total,cursor) VALUES(?,?,?) ON CONFLICT(name) "
                          "DO UPDATE SET total=excluded.total, cursor=excluded.cursor", (name, data["totalCount"], cursor))
            count = t.execute("SELECT COUNT(*) FROM list_titles WHERE name=?", (name,)).fetchone()[0]
            for i, e in enumerate(edges, count - len(edges) + 1):
                n = e["node"]
                pkg = (n.get("watchNowOffer") or {}).get("package") or {}
                main = main_platform(pm.get(pkg.get("shortName"), [])) if pkg else None
                log.info("%s [%d/%d] %s", name, i, data["totalCount"],
                         describe(n["content"], f" | {len(n.get('offers') or [])} offers | main {main or '–'}"))
            total_pages += 1
            progress_lists(t)
            if not data["pageInfo"]["hasNextPage"] or not edges:
                break
        with t:
            t.execute("UPDATE lists SET done=1 WHERE name=?", (name,))
        collected = t.execute("SELECT COUNT(*) FROM list_titles WHERE name=?", (name,)).fetchone()[0]
        if collected == data["totalCount"]:
            log.info("%s done: %d titles, matches JustWatch total", name, collected)
        else:
            log.warning("%s: collected %d, JustWatch total %d (mismatch, saved anyway)", name, collected, data["totalCount"])
        progress_lists(t)
    meta(t, "lists_done", "1")
    if full_links:
        meta(t, "full_link_check", "1")


def progress_lists(t):
    qs, done_all = {}, True
    for name in LISTS:
        r = t.execute("SELECT total, done FROM lists WHERE name=?", (name,)).fetchone()
        n = t.execute("SELECT COUNT(*) FROM list_titles WHERE name=?", (name,)).fetchone()[0]
        qs[name] = {"total": r[0] if r else None, "done": bool(r and r[1]), "collected": n}
        done_all &= bool(r and r[1])
    last = read_json(SCHED, {}).get("last_totals", {})
    pages_left = sum(math.ceil(max(0, (v["total"] or last.get(k) or 0) - v["collected"]) / PAGE_SIZE)
                     for k, v in qs.items() if not v["done"])
    set_worker("JustWatch lists", status="done" if done_all else "running",
               done=sum(v["collected"] for v in qs.values()),
               total=sum((v["total"] or last.get(k) or 0) for k, v in qs.items()),
               eta=round(pages_left * (MIN_GAP + 0.8)))
    kinds = dict(t.execute("SELECT kind, COUNT(*) FROM items GROUP BY kind").fetchall())
    with _state_lock:
        STATE["queries"] = qs
        STATE["kinds"] = {"movie": kinds.get("movie", 0), "show": kinds.get("show", 0)}


def needs_full_link_check():
    last = read_json(SCHED, {}).get("last_full_link_check")
    return not last or dt.datetime.now() - dt.datetime.strptime(last, TS) > LINK_RECHECK


# ---------------------------------------------------------------- worker: TMDB
def rolling(threads, fetch, fn, finished, status, key=lambda r: r[0]):
    """Keep `threads` items in flight; start the next one the moment any finishes (no batch barriers).
    fetch(n) returns up to n unfinished rows (in-flight ones included); finished() says no more will come."""
    inflight = {}
    with cf.ThreadPoolExecutor(threads) as pool:
        while True:
            check_pause()
            for f in [f for f in inflight if f.done()]:
                inflight.pop(f)
                f.result()                                   # a failure stops the worker (run resumes later)
            busy = set(inflight.values())
            for r in fetch(len(busy) + threads - len(inflight)):
                if len(inflight) >= threads:
                    break
                if key(r) not in busy:
                    inflight[pool.submit(fn, r)] = key(r)
                    busy.add(key(r))
            status(len(inflight))
            if not inflight:
                if finished():
                    return
                time.sleep(1)
                continue
            cf.wait(list(inflight), timeout=1, return_when=cf.FIRST_COMPLETED)


class ConstantRate:
    """A constant TMDB_RATE_LIMIT requests per second, never lowered. A 429 makes only that request wait as long
    as TMDB asks, then retry."""
    def __init__(self):
        self.rate, self.lock, self.next = TMDB_RATE_LIMIT, threading.Lock(), 0.0

    def wait(self):
        with self.lock:
            slot = max(time.monotonic(), self.next)
            self.next = slot + 1.0 / self.rate
        time.sleep(max(0, slot - time.monotonic()))


TMDB_RATE = ConstantRate()


def tmdb_token():
    try:
        return TMDB_KEY_FILE.read_text().strip()
    except OSError:
        return None


_tmdb_conn = threading.local()   # one open connection per TMDB thread (no new TLS handshake per request)


def _tmdb_request(path_q, hdr):
    conn = getattr(_tmdb_conn, "c", None)
    if conn is None:
        conn = _tmdb_conn.c = http.client.HTTPSConnection("api.themoviedb.org", timeout=30)
    try:
        conn.request("GET", path_q, headers=hdr)
        r = conn.getresponse()
        return r.status, r.getheader("Retry-After"), r.read()
    except Exception:
        conn.close()
        _tmdb_conn.c = None      # reconnect on the next try
        raise


def tmdb_get(path, params=None):
    """GET https://api.themoviedb.org/3/<path>. None on 404. Retries 429 / 5xx / network errors."""
    path_q = "/3/" + path + ("?" + urllib.parse.urlencode(params) if params else "")
    hdr = {"Authorization": "Bearer " + tmdb_token(), "accept": "application/json", "Connection": "keep-alive"}
    attempt, fresh = 0, False
    while attempt < RETRIES:
        attempt += 1
        check_pause()
        TMDB_RATE.wait()
        try:
            try:
                status, retry_after, body = _tmdb_request(path_q, hdr)
            except (http.client.RemoteDisconnected, BrokenPipeError, ConnectionResetError):
                if fresh:
                    raise
                fresh = True                       # the server closed an idle connection: retry at once
                status, retry_after, body = _tmdb_request(path_q, hdr)
            fresh = False
            if status == 200:
                return json.loads(body)
            if status == 404:
                return None
            if status == 429:
                wait = float(retry_after or 1)
                log.warning("TMDB: 429 Too Many Requests; this request waits %.0f s and retries (speed stays 40/s)", wait)
                for _ in range(max(1, int(wait))):
                    check_pause()
                    time.sleep(1)
                attempt -= 1                       # a 429 never uses up a try
                continue
            if status == 401:
                raise RuntimeError("TMDB rejected the token in .tmdb_key (401)")
            err = RuntimeError(f"TMDB answered HTTP {status}")
        except RuntimeError as e:
            if "401" in str(e):
                raise
            err = e
        except (OSError, http.client.HTTPException, ValueError) as e:
            err = e
        if attempt == RETRIES:
            raise err
        log.warning("TMDB: problem: %s. Retrying in %ss (attempt %d of %d)", err, 2 ** attempt, attempt + 1, RETRIES)
        time.sleep(2 ** attempt)


def tmdb_year(d):
    s = d.get("release_date") or d.get("first_air_date") or ""
    return int(s[:4]) if s[:4].isdigit() else None


def tmdb_details(kind, tid):
    if kind == "movie":
        return tmdb_get(f"movie/{tid}", {"language": "en-US", "append_to_response": "external_ids,credits"})
    return tmdb_get(f"tv/{tid}", {"language": "en-US", "append_to_response": "external_ids"})


def tmdb_match(kind, jw_tmdb, imdb, title, year, wd_qid=None):
    """Matching chain: JustWatch's TMDB ID → IMDb ID → title + director + year (director from Wikidata).
    Returns {"data", "how", "gap"} or {"flag": reason, ...}."""
    def gap(d):
        y = tmdb_year(d)
        return None if (y is None or year is None) else abs(y - year)

    def ok(d):
        imdb_t = (d.get("external_ids") or {}).get("imdb_id")
        return d and not (imdb and imdb_t and imdb_t != imdb) and (gap(d) is None or gap(d) <= 1)

    far = None
    if jw_tmdb:
        d = tmdb_details(kind, jw_tmdb)
        if d and ok(d):
            return {"data": d, "how": "justwatch", "gap": gap(d)}
        if d and gap(d) and gap(d) > 1:
            far = d
    if imdb:
        f = tmdb_get(f"find/{imdb}", {"external_source": "imdb_id"}) or {}
        hit = (f.get("movie_results" if kind == "movie" else "tv_results") or [None])[0]
        if hit:
            d = tmdb_details(kind, hit["id"])
            if d and ok(d):
                return {"data": d, "how": "imdb", "gap": gap(d)}
            if d and gap(d) and gap(d) > 1:
                far = far or d
    if title:
        p = {"query": title, "language": "en-US"}
        res = (tmdb_get("search/movie" if kind == "movie" else "search/tv", p) or {}).get("results") or []
        cands = [r for r in res[:8] if year is None or (tmdb_year(r) is not None and abs(tmdb_year(r) - year) <= 1)]
        if len(cands) == 1:
            d = tmdb_details(kind, cands[0]["id"])
            if d and ok(d):
                return {"data": d, "how": "search", "gap": gap(d)}
        if len(cands) > 1:
            wd_dirs = set()
            if wd_qid and kind == "movie":   # director from Wikidata (JustWatch has none); rare, so not batched
                try:
                    ent = wikidata([wd_qid]).get(wd_qid) or {}
                    ids = claim_ids(ent, "P57")
                    wd_dirs = {norm(((e.get("labels") or {}).get("en") or {}).get("value")) for e in wikidata(ids, "labels").values()} if ids else set()
                except Exception as e:
                    log.warning("Wikidata director lookup failed (%s); candidates go to review", e)
            names, same = [], []
            for c in cands[:4]:
                d = tmdb_details(kind, c["id"]) or {}
                dirs = [x["name"] for x in (d.get("credits") or {}).get("crew") or [] if x.get("job") == "Director"]
                if wd_dirs and {norm(x) for x in dirs} & wd_dirs and ok(d):
                    same.append(d)
                names.append(f"{c['id']}: {c.get('title') or c.get('name')} ({tmdb_year(c)}) dir. {', '.join(dirs) or '?'}")
            if len(same) == 1:
                return {"data": same[0], "how": "title+director+year", "gap": gap(same[0])}
            return {"flag": "several TMDB candidates: " + " | ".join(names)}
    if far:
        return {"flag": f"TMDB year {tmdb_year(far)} is more than 1 year from JustWatch {year}", "far": far}
    return {"flag": "no TMDB match"}


def worker_tmdb(t, snap):
    name_w, rate = "TMDB", Rate()
    if not tmdb_token():
        log.warning("TMDB: no token in .tmdb_key; TMDB enrichment skipped this run")
        set_worker(name_w, status="skipped (no .tmdb_key)")
        meta(t, "tmdb_skipped", "1")
        return
    lock = threading.Lock()

    def one(jw, kind, ld):
        n = json.loads(ld)
        ext = n["content"].get("externalIds") or {}
        known = snap["items"].get(jw) or {}
        res = tmdb_match(kind, ext.get("tmdbId") or known.get("tmdb_id"), ext.get("imdbId") or known.get("imdb_id"),
                         n["content"]["title"], n["content"].get("originalReleaseYear"), ext.get("wikidataId") or known.get("wikidata_id"))
        with lock, t:
            t.execute("UPDATE items SET tmdb_data=?, tmdb_done=1 WHERE justwatch_id=?", (json.dumps(res), jw))
        rate.tick()
        what = (f"{res['how']} match, {res['data'].get('title') or res['data'].get('name')}"
                if "data" in res else f"review: {res['flag']}")
        log.info("[TMDB] %s | %s → %s", known.get("medusa_id", "new"), n["content"]["title"], what)

    def fetch(n):
        with lock:
            return t.execute("SELECT justwatch_id, kind, list_data FROM items WHERE need_tmdb=1 AND tmdb_done=0 "
                             "LIMIT ?", (n,)).fetchall()

    def status(active):
        with lock:
            left = t.execute("SELECT COUNT(*) FROM items WHERE need_tmdb=1 AND tmdb_done=0").fetchone()[0]
            done = t.execute("SELECT COUNT(*) FROM items WHERE need_tmdb=1 AND tmdb_done=1").fetchone()[0]
        set_worker(name_w, status="running" if active else "waiting", done=done, total=done + left,
                   eta=rate.eta(left, 1.0 / TMDB_RATE.rate), speed=round(TMDB_RATE.rate, 1))

    rolling(TMDB_THREADS, fetch, lambda r: one(*r), lambda: bool(meta(t, "lists_done")) and not fetch(1), status)
    set_worker(name_w, status="done", eta=0)


# ---------------------------------------------------------------- worker: Wikidata
def wikidata(ids, props="labels|claims"):
    out = {}
    for i in range(0, len(ids), 50):
        check_pause()
        q = urllib.parse.urlencode({"action": "wbgetentities", "ids": "|".join(ids[i:i + 50]), "props": props,
                                    "languages": "en", "format": "json"})
        for attempt in range(1, RETRIES + 1):
            try:
                req = urllib.request.Request("https://www.wikidata.org/w/api.php?" + q,
                                             headers={"User-Agent": "medusa-pipeline/1.0"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    out.update(json.load(r).get("entities") or {})
                break
            except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError) as e:
                if attempt == RETRIES:
                    raise
                wait = 2 ** attempt
                if isinstance(e, urllib.error.HTTPError) and e.code == 429:
                    wait = max(wait, int(e.headers.get("Retry-After") or 30))   # Wikidata says how long to wait
                log.warning("Wikidata: problem: %s. Retrying in %ss", e, wait)
                time.sleep(wait)
        time.sleep(3.0)                         # gentle pace: Wikidata answers 429 when pushed
    return out


def claim_ids(ent, prop):
    return [c["mainsnak"]["datavalue"]["value"]["id"] for c in (ent.get("claims") or {}).get(prop) or []
            if c.get("mainsnak", {}).get("datavalue")]


def worker_wikidata(t, snap):
    name_w = "Wikidata"
    while True:
        check_pause()
        rows = t.execute("SELECT justwatch_id, list_data, tmdb_data FROM items WHERE need_tmdb=1 AND wd_done=0 "
                         "AND (tmdb_done=1 OR ? IS NOT NULL) LIMIT 50", (meta(t, "tmdb_skipped"),)).fetchall()
        left = t.execute("SELECT COUNT(*) FROM items WHERE need_tmdb=1 AND wd_done=0").fetchone()[0]
        done = t.execute("SELECT COUNT(*) FROM items WHERE need_tmdb=1 AND wd_done=1").fetchone()[0]
        set_worker(name_w, status="running" if rows else "waiting", done=done, total=done + left,
                   eta=math.ceil(left / 50) * 3)
        if not rows:
            tm = STATE.get("workers", {}).get("TMDB", {}).get("status", "")
            if meta(t, "lists_done") and (tm == "done" or tm.startswith("skipped")) and not left:
                break
            time.sleep(1)
            continue
        qid = {}
        for jw, td, tm in rows:
            ext = (json.loads(td)["content"].get("externalIds") or {}) if td else {}
            tmd = (json.loads(tm) if tm else {}).get("data") or {}
            q = ext.get("wikidataId") or (tmd.get("external_ids") or {}).get("wikidata_id")
            if q:
                qid[jw] = q
        ents = wikidata(sorted(set(qid.values()))) if qid else {}
        series = sorted({s for e in ents.values() for s in claim_ids(e, "P179") + claim_ids(e, "P8345")})
        labels = {k: ((v.get("labels") or {}).get("en") or {}).get("value") for k, v in wikidata(series, "labels").items()} if series else {}
        with t:
            for jw, _, _ in rows:
                e = ents.get(qid.get(jw)) or {}
                langs = claim_ids(e, "P364")
                data = {"qid": qid.get(jw), "label_en": ((e.get("labels") or {}).get("en") or {}).get("value"),
                        "non_english": bool(langs) and "Q1860" not in langs,
                        "series": [{"id": s, "label": labels.get(s)} for s in claim_ids(e, "P179") + claim_ids(e, "P8345")]}
                t.execute("UPDATE items SET wd_data=?, wd_done=1 WHERE justwatch_id=?", (json.dumps(data), jw))
        log.info("[Wikidata] %d titles: %d with an English label, %d in a series", len(rows),
                 sum(1 for jw, _, _ in rows if ((ents.get(qid.get(jw)) or {}).get("labels") or {}).get("en")),
                 sum(1 for jw, _, _ in rows if claim_ids(ents.get(qid.get(jw)) or {}, "P179") + claim_ids(ents.get(qid.get(jw)) or {}, "P8345")))
    set_worker(name_w, status="done", eta=0)


# ---------------------------------------------------------------- checks run inside Update.app


def app_is_polling():
    try:
        return time.time() - float((LOGS / "checker_seen").read_text()) < 15
    except (OSError, ValueError):
        return False


_open_lock, _last_open = threading.Lock(), [0.0]


def in_app_check(payload, timeout=600):
    """Hand one check to Update.app's built-in panel and wait for its result. Opens the app if needed."""
    c = sqlite3.connect(TEMP, timeout=60)
    c.execute("PRAGMA busy_timeout=60000")
    with c:
        jid = c.execute("INSERT INTO checker_jobs(kind, payload, state) VALUES('link', ?, 'pending')",
                        (json.dumps(payload),)).lastrowid
    start = time.time()
    try:
        while True:
            check_pause()
            r = c.execute("SELECT state, result, taken_at FROM checker_jobs WHERE id=?", (jid,)).fetchone()
            if r[0] == "done":
                return json.loads(r[1])
            if r[0] == "taken" and time.time() - (r[2] or 0) > 120:       # app closed mid-check: hand it out again
                with c:
                    c.execute("UPDATE checker_jobs SET state='pending' WHERE id=?", (jid,))
            if not app_is_polling():
                with _open_lock:
                    if time.time() - _last_open[0] > 60:
                        _last_open[0] = time.time()
                        log.info("Opening Update.app to run link checks")
                        subprocess.run(["/usr/bin/open", str(APP)], check=False)
            if time.time() - start > timeout:
                return {"error": "Update.app did not run the check in time"}
            time.sleep(0.5)
    finally:
        c.close()


# ---------------------------------------------------------------- worker: offer link checker
PLAIN_HOSTS = ("primevideo.com", "amazon.", "netflix.com")
APPLE_HOSTS = ("apple.com",)   # Apple links count as working; not checked
HOME_PATHS = {"", "/", "/in", "/in/", "/in/home", "/home", "/in/browse", "/browse"}


def check_link(url, titles):
    host = urlparse(url).netloc
    wanted = [norm(x) for x in titles if x]
    if any(h in host for h in PLAIN_HOSTS):
        for attempt in range(3):   # network hiccups are retried; a 404 is an answer
            res = _plain_check(url)
            if not res["status"].startswith("error") or attempt == 2:
                return res
            time.sleep(2 ** (attempt + 1))
    return _window_check(url, titles, wanted)


def _plain_check(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": BROWSER_UA}), timeout=30) as r:
            final = r.geturl()
        home = urlparse(final).path.rstrip("/") in HOME_PATHS   # a link that only reaches the home page
        return {"status": "broken" if home else "working", "final_url": final}
    except urllib.error.HTTPError as e:
        return {"status": "broken" if e.code in (404, 410) else f"error {e.code}", "final_url": e.url}
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        return {"status": f"error: {e}", "final_url": None}


def _window_check(url, titles, wanted):
    r = in_app_check({"url": url})
    if r.get("error") and "final_url" not in r:
        return {"status": f"error: {r['error']}", "final_url": None}
    final = r.get("final_url")
    home = urlparse(final or "").path.rstrip("/") in HOME_PATHS
    found = any(w and (w in norm(r.get("page_title")) or w in norm(r.get("text"))) for w in wanted)
    path = urlparse(final or "").path.lower()
    if re.search(r"login|signin|sign-in|auth", path):
        return {"status": "broken", "final_url": final}
    found = found or any(len(w) >= 5 and w.replace(" ", "-") in path for w in wanted)   # landed on the title's own page
    ids = re.findall(r"\d{6,}", url)
    if not found and "paywall" in path and any(i in (final or "") for i in ids):
        return {"status": "working", "final_url": final}       # subscribe screen for this title: the content is there
    status = r.get("http_status")
    if status and status >= 400:
        return {"status": "broken", "final_url": final}
    return {"status": "working" if found and not home else "broken", "final_url": final}


def worker_links(t):
    name_w, rate = "Link checker", Rate()
    host_last, hl = collections.defaultdict(float), threading.Lock()
    lock = threading.Lock()

    def one(url, titles):
        host = urlparse(url).netloc
        with hl:   # at most 1 request per second per website
            wait = 1.0 - (time.monotonic() - host_last[host])
            host_last[host] = time.monotonic() + max(0, wait)
        time.sleep(max(0, wait))
        res = check_link(url, json.loads(titles))
        res["checked_at"] = now_ts()
        with lock, t:
            t.execute("UPDATE links SET result=?, done=1 WHERE url=?", (json.dumps(res), url))
        rate.tick()
        if res["status"] != "working":
            log.warning("[link] %s → %s", url[:90], res["status"])

    window = lambda u: not any(h in urlparse(u).netloc for h in PLAIN_HOSTS)
    with cf.ThreadPoolExecutor(3) as plain, cf.ThreadPoolExecutor(1) as win:
        while True:
            check_pause()
            with lock:
                rows = t.execute("SELECT url, titles FROM links WHERE done=0 LIMIT 30").fetchall()
                left = t.execute("SELECT COUNT(*) FROM links WHERE done=0").fetchone()[0]
                done = t.execute("SELECT COUNT(*) FROM links WHERE done=1").fetchone()[0]
            set_worker(name_w, status="running" if rows else "waiting", done=done, total=done + left,
                       eta=rate.eta(left, 4.0))
            if not rows:
                if meta(t, "lists_done") and not left:
                    break
                time.sleep(1)
                continue
            futs = [(win if window(u) else plain).submit(one, u, ti) for u, ti in rows]
            for f in futs:
                f.result()
    set_worker(name_w, status="done", eta=0)


# ---------------------------------------------------------------- worker: trailer checker
# Each new trailer: YouTube's metadata via yt-dlp (plays without login? English audio? storyboard links; nothing
# downloaded but metadata) → YouTube's storyboard preview images → ffmpeg cropdetect → content shape + crop.
YTDLP, FFMPEG = "/opt/homebrew/bin/yt-dlp", "/opt/homebrew/bin/ffmpeg"
TRAILER_WORKERS = 20          # trailers checked at the same time, always
STANDARD_SHAPES = [1.33, 1.66, 1.78, 1.85, 2.0, 2.2, 2.39, 2.76]
WORK = BASE / ".work"         # storyboard images, deleted right after each trailer


class BotCheck(Exception):
    """YouTube asked to 'confirm you're not a bot': our request rate, not the trailer."""


class Gate:
    """Always exactly TRAILER_WORKERS trailers at a time (no scaling up or down). When YouTube asks
    "confirm you're not a bot", only that trailer waits a minute and retries; a notification is sent each time
    YouTube starts asking (once per bout, not once per trailer)."""
    BOUT_GAP = 120     # seconds without a bot check before the next one counts as a new bout

    def __init__(self, limit):
        self.limit, self.running, self.last_bot = limit, 0, 0.0
        self.cv = threading.Condition()

    def __enter__(self):
        check_pause()
        with self.cv:
            while self.running >= self.limit:
                self.cv.wait(timeout=1)
                check_pause()
            self.running += 1

    def __exit__(self, *a):
        with self.cv:
            self.running -= 1
            self.cv.notify_all()

    def pushback(self, yid):
        with self.cv:
            new_bout = time.time() - self.last_bot > self.BOUT_GAP
            self.last_bot = time.time()
        log.warning("YouTube asked to confirm we're not a bot (trailer %s): it waits 60 s and retries", yid)
        if new_bout:
            notify("YouTube started asking if Medusa is a bot. Trailer checks keep going; affected ones retry.")


def youtube_metadata(yid):
    """yt-dlp metadata. Returns (data, None) or (None, reason why it doesn't play without login)."""
    r = subprocess.run([YTDLP, "-j", "--skip-download", "--no-warnings", "--ignore-config",
                        "--cache-dir", str(BASE / ".bin" / "yt-dlp-cache"), f"https://www.youtube.com/watch?v={yid}"],
                       capture_output=True, text=True, timeout=90)
    if r.returncode == 0 and r.stdout.strip():
        return json.loads(r.stdout), None
    err = (r.stderr or "").lower()
    if any(x in err for x in ("not a bot", "try again later", "rate-limit", "rate limit", "http error 429", "too many requests")):
        raise BotCheck()                       # YouTube throttling us, not a fact about the trailer
    if re.search(r"http error 5\d\d", err):
        raise RuntimeError("YouTube server error")
    for needle, why in (("premieres in", "not released yet"), ("will begin", "not released yet"),
                        ("confirm your age", "age-restricted (sign-in needed)"), ("age-restricted", "age-restricted (sign-in needed)"),
                        ("private video", "private"), ("in your country", "blocked in India"),
                        ("members-only", "members only (sign-in needed)"), ("sign in", "sign-in needed"),
                        ("unavailable", "removed or unavailable"), ("not available", "removed or unavailable"),
                        ("removed", "removed or unavailable")):
        if needle in err:
            return None, why
    raise RuntimeError((r.stderr or "yt-dlp failed").strip().splitlines()[-1][:200])


def storyboard_shape(d, yid):
    """Most common picture area across YouTube's storyboard frames (ffmpeg cropdetect), as width / height."""
    sb = {f["format_id"]: f for f in d.get("formats") or [] if str(f.get("format_id", "")).startswith("sb")}
    f = sb.get("sb1") or sb.get("sb0") or sb.get("sb2")
    if not f or not f.get("fragments"):
        return None, None
    cols, rows = f["columns"], f["rows"]
    vw, vh = d.get("width"), d.get("height")     # frames are made in the video's own shape, not always 16:9
    WORK.mkdir(exist_ok=True)
    crops, fw, fh = collections.Counter(), None, None
    for k, fr in enumerate(f["fragments"]):
        check_pause()
        img = WORK / f"{yid}_{k}.jpg"
        try:
            req = urllib.request.Request(fr["url"], headers={"User-Agent": BROWSER_UA})
            img.write_bytes(urllib.request.urlopen(req, timeout=30).read())
            dims = subprocess.run(["/usr/bin/sips", "-g", "pixelWidth", "-g", "pixelHeight", str(img)],
                                  capture_output=True, text=True, timeout=30).stdout
            W, H = (int(x) for x in re.findall(r"pixel(?:Width|Height): (\d+)", dims))
            fw = W // cols
            fh = round(fw * vh / vw) if vw and vh else H // rows
            here = min(rows, H // max(1, fh))               # the last sheet can be partly filled
            if here < 1:
                continue
            out = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "info", "-i", str(img), "-vf",
                                  f"format=yuv444p,crop={fw * cols}:{fh * here}:0:0,untile={cols}x{here},"   # odd frame sizes need 4:4:4
                                  "cropdetect=limit=24:round=2:reset=1", "-f", "null", "-"],
                                 capture_output=True, text=True, timeout=60).stderr
        finally:
            img.unlink(missing_ok=True)
        for w, h in re.findall(r"crop=(\d+):(\d+):\d+:\d+", out):
            w, h = int(w), int(h)
            if w >= fw * 0.4 and h >= fh * 0.4:      # skip black or nearly black frames (fades, title cards)
                crops[(w, h)] += 1
    if not crops or not fw or not fh:
        return None, None
    (w, h), _ = crops.most_common(1)[0]
    shape = w / h
    near = min(STANDARD_SHAPES, key=lambda x: abs(x - shape))
    shape = near if abs(near - shape) <= 0.06 else round(shape, 2)
    crop = "yes" if (fh - h) / fh > 0.04 or (fw - w) / fw > 0.04 else "no"   # borders over ~2% on each side
    return shape, crop


def trailer_result(yid, gate):
    attempt, bots = 0, 0
    while True:
        attempt += 1
        try:
            with gate:
                d, why = youtube_metadata(yid)
                res = {"plays_without_login": "no", "failure_reason": why, "english_audio": "unknown",
                       "content_aspect": None, "crop": None, "checked_at": now_ts()}
                if d:
                    if d.get("playable_in_embed") is False:
                        res["failure_reason"] = "embedding not allowed"
                    elif (d.get("age_limit") or 0) >= 18:
                        res["failure_reason"] = "age-restricted (sign-in needed)"
                    elif d.get("availability") in ("needs_auth", "subscriber_only", "premium_only"):
                        res["failure_reason"] = "sign-in needed"
                    else:
                        res["plays_without_login"] = "yes"
                    langs = {(x.get("language") or "").lower() for x in d.get("formats") or []
                             if x.get("acodec") not in (None, "none")} - {""}
                    if langs:
                        res["english_audio"] = "yes" if any(x.startswith("en") for x in langs) else "no"
                    if res["plays_without_login"] == "yes":
                        try:
                            res["content_aspect"], res["crop"] = storyboard_shape(d, yid)
                        except Paused:
                            raise
                        except Exception as e:   # storyboard missing or unreadable: shape stays empty
                            log.warning("Trailer %s: no shape (%s)", yid, e)
            res["include"] = res["plays_without_login"]
            return res
        except BotCheck:
            attempt -= 1                       # throttling doesn't use up a try
            bots += 1
            gate.pushback(yid)
            if bots > 60:                      # about an hour of pushback: leave it for the next run
                log.warning("Trailer %s: YouTube kept asking for an hour; will be checked again next run", yid)
                return {"plays_without_login": None, "failure_reason": "YouTube bot check kept repeating",
                        "english_audio": None, "content_aspect": None, "crop": None, "include": None,
                        "checked_at": None}
            for _ in range(60):                # this trailer waits a minute outside the gate (its place is free)
                check_pause()
                time.sleep(1)
        except (RuntimeError, subprocess.TimeoutExpired, urllib.error.URLError, OSError, ValueError) as e:
            if attempt >= RETRIES:             # keeps failing: leave it unchecked, it is tried again next run
                log.warning("Trailer %s: check failed (%s); will be checked again next run", yid, e)
                return {"plays_without_login": None, "failure_reason": f"check failed: {e}"[:200],
                        "english_audio": None, "content_aspect": None, "crop": None, "include": None,
                        "checked_at": None}
            log.warning("Trailer %s: problem: %s. Retrying in %ss (attempt %d of %d)", yid, e, 2 ** attempt, attempt + 1, RETRIES)
            time.sleep(2 ** attempt)


def worker_trailers(t):
    name_w, rate, gate, lock = "Trailer checker", Rate(), Gate(TRAILER_WORKERS), threading.Lock()
    for old in WORK.glob("*.jpg"):             # leftovers from a run that was killed mid-download
        old.unlink(missing_ok=True)
    snap = medusa_snapshot()
    with lock, t:                              # trailers saved before but never checked count as new
        t.executemany("INSERT OR IGNORE INTO trailer_checks(youtube_id) VALUES(?)",
                      [(y,) for y in snap["unchecked_trailers"] - snap["checked_trailers"]])
    counter = [0]

    def one(yid):
        res = trailer_result(yid, gate)
        with lock, t:
            t.execute("UPDATE trailer_checks SET result=?, done=1 WHERE youtube_id=?", (json.dumps(res), yid))
            counter[0] += 1
            n = counter[0]
        rate.tick()
        log.info("[trailer %d] %s | plays without login %s%s | English %s | shape %s | crop %s", n, yid,
                 res["plays_without_login"], f" ({res['failure_reason']})" if res["failure_reason"] else "",
                 res["english_audio"], _n(res["content_aspect"]), _n(res["crop"]))

    def fetch(n):
        with lock:
            return t.execute("SELECT youtube_id FROM trailer_checks WHERE done=0 LIMIT ?", (n,)).fetchall()

    def status(active):
        with lock:
            left = t.execute("SELECT COUNT(*) FROM trailer_checks WHERE done=0").fetchone()[0]
            done = t.execute("SELECT COUNT(*) FROM trailer_checks WHERE done=1").fetchone()[0]
        set_worker(name_w, status="running" if active else "waiting", done=done, total=done + left,
                   eta=rate.eta(left, 3.0 / gate.limit), parallel=gate.limit)

    # threads > gate: a trailer sleeping out a bot check holds a thread but not one of the 20 places
    rolling(TRAILER_WORKERS * 3, fetch, lambda r: one(r[0]), lambda: bool(meta(t, "lists_done")) and not fetch(1), status)
    set_worker(name_w, status="done", eta=0)


# ---------------------------------------------------------------- Medusa.db
def last_fetch(table=None):
    """Fetch time of the newest data in Medusa.db (or in one table), or None."""
    if not DB.exists():
        return None
    con = sqlite3.connect(DB)
    best = None
    for tb in ([table] if table else ["titles", "shows", "films"]):
        try:
            r = con.execute(f"SELECT MAX(updated_at) FROM {tb}").fetchone()[0]
        except sqlite3.OperationalError:
            continue
        if r and (best is None or r > best):
            best = r
    con.close()
    return dt.datetime.strptime(best, TS) if best else None


def backup():
    fetched = last_fetch()
    if not fetched:
        return
    BACKUPS.mkdir(exist_ok=True)
    stem = fetched.strftime("%Y_%m_%d")
    dest, i = BACKUPS / f"{stem}.db", 2
    while dest.exists():
        dest, i = BACKUPS / f"{stem}_{i}.db", i + 1
    src, out = sqlite3.connect(DB), sqlite3.connect(dest)
    src.backup(out)
    out.close()
    src.close()
    log.info("Backup written: %s", dest.relative_to(BASE))


def rebuild_table(con, name, columns):
    """Recreate an existing table whose columns differ from the current layout, keeping its data."""
    have = [r[1] for r in con.execute(f"PRAGMA table_info({name})")]
    if not have or have == columns:
        return
    con.execute(SCHEMA[name].replace(f"IF NOT EXISTS {name}(", f"{name}_new("))
    common = ", ".join(c for c in columns if c in have)
    con.execute(f"INSERT INTO {name}_new({common}) SELECT {common} FROM {name}")
    con.execute(f"DROP TABLE {name}")
    con.execute(f"ALTER TABLE {name}_new RENAME TO {name}")
    log.info("Updated the %s table layout (%s)", name, ", ".join(c for c in columns if c not in have) or "column order")


def ensure_schema(con):
    """Bring Medusa.db to the current layout. Runs inside the save transaction (after the backup)."""
    rebuild_table(con, "titles", TABLE_COLUMNS["titles"])
    rebuild_table(con, "offers", OFFER_COLUMNS)
    rebuild_table(con, "trailers", TRAILER_COLUMNS)
    for sql in SCHEMA.values():
        con.execute(sql)
    for sql in INDEXES:
        con.execute(sql)
    con.executemany("INSERT OR IGNORE INTO platforms VALUES(?,?,?)", PLATFORMS)   # platform_id never changes
    changed = False
    for pid, tags in merged_platform_rows():                                        # add new tags, keep yours
        old = con.execute("SELECT justwatch_tags FROM platforms WHERE platform_id=?", (pid,)).fetchone()
        if old and set(filter(None, (old[0] or "").split(","))) != set(tags.split(",")):
            con.execute("UPDATE platforms SET justwatch_tags=? WHERE platform_id=?", (tags, pid))
            changed = True
    if changed:   # re-map existing offers and titles to the new tags
        pm = platform_map(con.execute("SELECT platform_id, justwatch_tags FROM platforms"))
        for rowid, tag in con.execute("SELECT rowid, justwatch_tag FROM offers").fetchall():
            con.execute("UPDATE offers SET platform_ids=? WHERE rowid=?", (join_ids(pm.get(tag, [])), rowid))
        for table in ("titles", "shows"):
            for (mid,) in con.execute(f"SELECT medusa_id FROM {table}").fetchall():
                set_platform_ids(con, table, mid)
        log.info("Provider tags updated; existing offers re-mapped")


def set_platform_ids(con, table, mid):
    ids = [p for (v,) in con.execute("SELECT platform_ids FROM offers WHERE medusa_id=? AND platform_ids IS NOT NULL",
                                     (mid,)) for p in v.split(",")]
    con.execute(f"UPDATE {table} SET platform_ids=? WHERE medusa_id=?", (join_ids(ids), mid))


def flag(con, mid, field, jw_value, other, source, reason, status):
    con.execute("INSERT INTO review_flags VALUES(?,?,?,?,?,?,?,?)",
                (mid, field, None if jw_value is None else str(jw_value), None if other is None else str(other),
                 source, reason, status, now_ts()))


def franchise_for(con, name, tmdb_cid, wd_id, source):
    """Find or create a franchise (matched by TMDB collection, Wikidata ID or name); returns franchise_id."""
    key = norm(re.sub(r"\s+collection$", "", name or "", flags=re.I))
    if not key:
        return None
    for fid, fname, tc, wd in con.execute("SELECT franchise_id, name, tmdb_collection_id, wikidata_id FROM franchises"):
        if (tmdb_cid and tc == str(tmdb_cid)) or (wd_id and wd == wd_id) or norm(fname) == key:
            if tmdb_cid and not tc:
                con.execute("UPDATE franchises SET tmdb_collection_id=? WHERE franchise_id=?", (str(tmdb_cid), fid))
            if wd_id and not wd:
                con.execute("UPDATE franchises SET wikidata_id=? WHERE franchise_id=?", (wd_id, fid))
            return fid
    last = con.execute("SELECT MAX(franchise_id) FROM franchises").fetchone()[0]
    fid = f"FR{(int(last[2:]) + 1 if last else 1):04d}"
    clean = re.sub(r"\s+collection$", "", name, flags=re.I).strip()
    con.execute("INSERT INTO franchises VALUES(?,?,?,?,?,?)", (fid, clean, str(tmdb_cid) if tmdb_cid else None,
                                                                wd_id, source, now_ts()))
    return fid


def build_record(item, pm, fetched_at):
    """Values for one title/show from its saved list page (list fields and every title-page field), its offers,
    media (poster, backdrops, trailer list), and TMDB / Wikidata results if it was enriched this run."""
    jw, ld, tm, wd = item
    n = json.loads(ld)
    c, s = n.get("content") or {}, (n.get("content") or {}).get("scoring") or {}
    pkg = (n.get("watchNowOffer") or {}).get("package") or {}
    v = {"justwatch_id": jw,
         "page_link": "https://www.justwatch.com" + c["fullPath"] if c.get("fullPath") else None,
         "title": c.get("title"), "year": c.get("originalReleaseYear"), "runtime": c.get("runtime"),
         "imdb_score": s.get("imdbScore"), "imdb_votes": s.get("imdbVotes"), "tmdb_score": s.get("tmdbScore"),
         "tmdb_popularity": s.get("tmdbPopularity"), "rotten_tomatoes": s.get("tomatoMeter"),
         "main_platform_id": main_platform(pm.get(pkg.get("shortName"), [])), "updated_at": fetched_at}
    offers = [{"tag": o["package"]["shortName"], "platform": o["package"]["clearName"], "type": o["monetizationType"],
               "quality": o["presentationType"], "price": o.get("retailPrice"), "price_value": o.get("retailPriceValue"),
               "currency": o.get("currency"), "link": o.get("standardWebURL"), "deeplink": o.get("deeplinkURL")}
              for o in n.get("offers") or []]
    ext = c.get("externalIds") or {}          # the list page carries every title-page field
    v.update({"original_title": c.get("originalTitle"), "release_date": c.get("originalReleaseDate"),
              "imdb_id": ext.get("imdbId"), "wikidata_id": ext.get("wikidataId"), "tmdb_id": ext.get("tmdbId"),
              "genres": ", ".join(g["translation"] for g in c.get("genres") or []) or None,
              "countries": ", ".join(c.get("productionCountries") or []) or None,
              "age_rating": c.get("ageCertification")})
    media = {"poster": c.get("posterUrl"),
             "backdrops": [b["backdropUrl"] for b in c.get("backdrops") or [] if b.get("backdropUrl")],
             "trailers": [{"title": x.get("title"), "type": x.get("type"), "language": x.get("language"),
                           "youtube_id": ((x.get("sources") or {}).get("youtube") or {}).get("externalId")}
                          for x in c.get("clipsV2") or []]}
    return v, offers, media, (json.loads(tm) if tm else None), (json.loads(wd) if wd else None)


def apply_enrichment(con, kind, table, mid, v, existing, tm, wd, new):
    """TMDB + Wikidata: auto-fixes (year within 1, wrong TMDB ID, English name), gap filling, extras, franchise,
    review flags. Changes v in place."""
    cur = lambda f: v[f] if v.get(f) is not None else (existing or {}).get(f)
    jw_year = cur("year")
    tdata = (tm or {}).get("data")
    if tm and "flag" in tm:
        far = tm.get("far") or {}
        if not con.execute("SELECT 1 FROM review_flags WHERE medusa_id=? AND status='open' AND reason=?",
                           (mid, tm["flag"])).fetchone():
            flag(con, mid, "year" if far else "tmdb_id", jw_year if far else cur("tmdb_id"),
                 tmdb_year(far) if far else None, "tmdb", tm["flag"], "open")
    if tdata:
        ty = tmdb_year(tdata)
        if ty and jw_year and ty != jw_year and abs(ty - jw_year) == 1 and min(ty, jw_year) != jw_year:
            v["year"] = min(ty, jw_year)
            flag(con, mid, "year", jw_year, v["year"], "tmdb", "1 year apart: earlier year kept", "auto-fixed")
        if str(tdata["id"]) != str(cur("tmdb_id") or ""):
            if cur("tmdb_id"):
                flag(con, mid, "tmdb_id", cur("tmdb_id"), tdata["id"], "tmdb",
                     f"JustWatch TMDB ID replaced ({tm['how']} match)", "auto-fixed")
            v["tmdb_id"] = str(tdata["id"])
        ext = tdata.get("external_ids") or {}
        for f, val in (("imdb_id", ext.get("imdb_id")), ("wikidata_id", ext.get("wikidata_id")),
                       ("release_date", tdata.get("release_date") or tdata.get("first_air_date"))):
            if val and not cur(f):
                v[f] = val
        v["summary"] = tdata.get("overview") or None
        v["tagline"] = tdata.get("tagline") or None
        if kind == "movie":
            v["director"] = ", ".join(x["name"] for x in (tdata.get("credits") or {}).get("crew") or []
                                      if x.get("job") == "Director") or None
            v["network_ids"] = network_ids([p["name"] for p in tdata.get("production_companies") or []])
        else:
            nets = [x["name"] for x in tdata.get("networks") or []]
            v["network"] = ", ".join(nets) or None
            v["network_ids"] = network_ids(nets)
    # English name: title = original title, original not English, English name differs → replace
    title, orig = cur("title"), cur("original_title")
    non_english = (tdata.get("original_language") not in (None, "en")) if tdata else bool((wd or {}).get("non_english"))
    english, src = (tdata.get("title") or tdata.get("name"), "tmdb") if tdata else (None, None)
    if (not english or norm(english) == norm(orig)) and wd and wd.get("label_en"):   # Wikidata as backup
        english, src = wd["label_en"], "wikidata"
    if english and non_english and title and orig and norm(title) == norm(orig) and norm(english) != norm(title):
        v["title"] = english
        flag(con, mid, "title", title, english, src, "non-English original name replaced with the English name",
             "auto-fixed")
    # franchise: only when this title is being enriched (new titles and shows); never rechecked otherwise
    ex = existing or {}
    first = new or not any(ex.get(f) for f in ("summary", "tagline", "director", "network", "network_ids", "franchise_id"))
    if first and (tm is not None or wd is not None):
        coll = (tdata or {}).get("belongs_to_collection")
        fid = None
        if coll:
            fid = franchise_for(con, coll["name"], coll["id"], None, "tmdb")
        elif wd and wd.get("series"):
            sr = wd["series"][0]
            fid = franchise_for(con, sr.get("label"), None, sr["id"], "wikidata")
        if fid:
            v["franchise_id"] = fid


def write_offers(con, mid, offers, pm, links, fetched_at):
    """Replace a title's offers (provider list only); link-check results from this run or kept from before."""
    old = {}
    for link, ls, lf, deeplink, ds, df, chk in con.execute(
            "SELECT link, link_status, link_final_url, deeplink, deeplink_status, deeplink_final_url, checked_at "
            "FROM offers WHERE medusa_id=?", (mid,)):
        if link:
            old[link] = (ls, lf, chk)
        if deeplink:
            old[deeplink] = (ds, df, chk)
    con.execute("DELETE FROM offers WHERE medusa_id=?", (mid,))
    n = 0
    for o in offers:
        if o["tag"] not in pm:
            continue
        def status(u):
            if u and any(h in urlparse(u).netloc for h in APPLE_HOSTS):
                return "working", None, None                     # Apple links count as working; not checked
            if u in links:
                r = links[u]
                return r["status"], r.get("final_url"), r["checked_at"]
            return old.get(u, (None, None, None))
        ls, lf, lc = status(o["link"])
        ds, df, dc = status(o["deeplink"])
        con.execute(f"INSERT OR REPLACE INTO offers({', '.join(OFFER_COLUMNS)}) VALUES({', '.join('?' * len(OFFER_COLUMNS))})",
                    (mid, o["tag"], o["platform"], join_ids(pm.get(o["tag"], [])), o["type"], o["quality"], o["price"],
                     o["price_value"], o["currency"], o["link"], o["deeplink"], ls, lf, ds, df,
                     max(filter(None, [lc, dc]), default=None), fetched_at))
        n += 1
    return n


def write_media(con, mid, media, trailer_results, fetched_at):
    """Every run: poster and backdrops replaced when JustWatch returns them (kept otherwise); trailers: new ones
    appended, dropped ones marked gone, checked ones never touched."""
    if media["poster"]:
        con.execute("INSERT OR REPLACE INTO posters VALUES(?,?,?)", (mid, media["poster"], fetched_at))
    if media["backdrops"]:
        con.execute("DELETE FROM backdrops WHERE medusa_id=?", (mid,))
        con.executemany("INSERT INTO backdrops VALUES(?,?,?,?)",
                        [(mid, i, url, fetched_at) for i, url in enumerate(media["backdrops"], 1)])
    have = {y: p for p, y in con.execute("SELECT position, youtube_id FROM trailers WHERE medusa_id=?", (mid,))}
    now_ids = [x["youtube_id"] for x in media["trailers"] if x["youtube_id"]]
    pos = max(have.values(), default=0)
    for x in media["trailers"]:
        y = x["youtube_id"]
        if not y or y in have:
            continue
        pos += 1
        con.execute(f"INSERT INTO trailers({', '.join(TRAILER_COLUMNS)}) VALUES({', '.join('?' * len(TRAILER_COLUMNS))})",
                    (mid, pos, x["title"], x["type"], x["language"], y, f"https://www.youtube.com/watch?v={y}",
                     None, None, None, None, None, None, "active", None, fetched_at))
        have[y] = pos
    for y in have:
        con.execute("UPDATE trailers SET status=? WHERE medusa_id=? AND youtube_id=?",
                    ("active" if y in now_ids else "gone", mid, y))


def apply_trailer_checks(con, results):
    for y, r in results.items():
        con.execute("UPDATE trailers SET plays_without_login=?, failure_reason=?, english_audio=?, content_aspect=?, "
                    "crop=?, include=?, checked_at=? WHERE youtube_id=?",
                    (r["plays_without_login"], r["failure_reason"], r["english_audio"], r["content_aspect"],
                     r["crop"], r["include"], r["checked_at"], y))


def franchise_positions(con):
    for (fid,) in con.execute("SELECT franchise_id FROM franchises").fetchall():
        members = con.execute("SELECT 'titles', medusa_id, year, release_date FROM titles WHERE franchise_id=? UNION ALL "
                              "SELECT 'shows', medusa_id, year, release_date FROM shows WHERE franchise_id=?",
                              (fid, fid)).fetchall()
        for i, (tb, mid, _, _) in enumerate(sorted(members, key=lambda m: (m[3] or f"{m[2] or 9999}-99-99")), 1):
            con.execute(f"UPDATE {tb} SET franchise_position=? WHERE medusa_id=?", (i, mid))


def upsert(con, t, snap, fetched_at):
    """Write every title/show of this run. Never deletes titles or shows."""
    pm = platform_map(con.execute("SELECT platform_id, justwatch_tags FROM platforms"))
    links = {u: json.loads(r) for u, r in t.execute("SELECT url, result FROM links WHERE done=1")}
    trailers = {y: json.loads(r) for y, r in t.execute("SELECT youtube_id, result FROM trailer_checks WHERE done=1")}
    con.execute("CREATE TEMP TABLE IF NOT EXISTS run_ids(id TEXT PRIMARY KEY)")
    con.execute("DELETE FROM run_ids")
    con.executemany("INSERT OR IGNORE INTO run_ids VALUES(?)", t.execute("SELECT justwatch_id FROM items"))
    counts = collections.Counter()
    for kind, k in KINDS.items():
        table, prefix = k["table"], k["prefix"]
        cols = TABLE_COLUMNS[table]
        last = con.execute(f"SELECT MAX(medusa_id) FROM {table}").fetchone()[0]
        nxt = int(last[2:]) + 1 if last else 1
        for item in t.execute("SELECT justwatch_id, list_data, tmdb_data, wd_data FROM items WHERE kind=? "
                              "ORDER BY rowid", (kind,)).fetchall():
            v, offers, media, tm, wd = build_record(item, pm, fetched_at)
            hit = con.execute(f"SELECT * FROM {table} WHERE justwatch_id=?", (v["justwatch_id"],)).fetchone()
            if not hit and v.get("imdb_id"):   # JustWatch ID changed: same IMDb ID keeps its medusa_id
                hit = con.execute(f"SELECT * FROM {table} WHERE imdb_id=? AND justwatch_id NOT IN (SELECT id FROM run_ids) "
                                  "ORDER BY medusa_id LIMIT 1", (v["imdb_id"],)).fetchone()
                if hit:
                    counts["moved"] += 1
                    log.info("JustWatch ID changed for %s (%s): keeping %s", v["title"], v["imdb_id"], hit[0])
            existing = dict(zip(cols, hit)) if hit else None
            mid = hit[0] if hit else f"{prefix}{nxt:06d}"
            if not hit:
                nxt += 1
                counts[f"new {k['label']}"] += 1
            locked = {f for (f,) in con.execute(   # fixed in earlier runs: JustWatch must not undo them
                "SELECT field FROM review_flags WHERE medusa_id=? AND (status='auto-fixed' OR reason LIKE '%used other value')",
                (mid,))} if hit else set()
            before = dict(v)
            apply_enrichment(con, kind, table, mid, v, existing, tm, wd, not hit)
            locked -= {f for f in v if v.get(f) != before.get(f)}   # changed by enrichment this run: write it
            if hit:
                keep = [c for c in v if c in cols and c not in locked     # fixes stay; empty values never
                        and not (v[c] is None and existing.get(c) is not None and c in KEEP_IF_EMPTY)]   # wipe stored ones
                con.execute(f"UPDATE {table} SET {', '.join(f'{c}=?' for c in keep)} WHERE medusa_id=?",
                            (*(v[c] for c in keep), mid))
            else:
                con.execute(f"INSERT INTO {table}(medusa_id, {', '.join(c for c in v if c in cols)}) "
                            f"VALUES(?{', ?' * len([c for c in v if c in cols])})", (mid, *(v[c] for c in v if c in cols)))
            counts["offers"] += write_offers(con, mid, offers, pm, links, fetched_at)
            write_media(con, mid, media, trailers, fetched_at)   # refreshed every run
            set_platform_ids(con, table, mid)
    apply_trailer_checks(con, trailers)
    franchise_positions(con)
    log.info("Saved: %s", ", ".join(f"{n} {k}" for k, n in counts.items()) or "no changes")


def change_check(t):
    """Review details if a kind's list size changed by more than CHANGE_LIMIT (movies and shows separately)."""
    out = {}
    for kind, k in KINDS.items():
        fetched = last_fetch(k["table"])
        if not fetched:
            continue
        con = sqlite3.connect(DB)
        prev = dict(con.execute(f"SELECT justwatch_id, title || ' (' || IFNULL(year,'?') || ')' FROM {k['table']} "
                                "WHERE updated_at=?", (fetched.strftime(TS),)))
        con.close()
        now = {}
        for jw, ld in t.execute("SELECT justwatch_id, list_data FROM items WHERE kind=?", (kind,)):
            c = json.loads(ld)["content"]
            now[jw] = f"{c['title']} ({c.get('originalReleaseYear') or '?'})"
        if not prev:
            continue
        change = abs(len(now) - len(prev)) / len(prev)
        log.info("%s: previous run %d, this run %d (%.1f%% change)", k["label"], len(prev), len(now), change * 100)
        if change > CHANGE_LIMIT:
            out[k["label"]] = {"previous": len(prev), "now": len(now), "change": round(change * 100, 1),
                               "new": sorted(now[x] for x in now.keys() - prev.keys()),
                               "missing": sorted(prev[x] for x in prev.keys() - now.keys())}
    if not out:
        return None
    out["message"] = ("List size changed by more than 10% for " + " and ".join(x for x in out) +
                      ". Medusa.db not changed until you Approve in Update.app.")
    return out


def start_firebase_publisher():
    """Publish asynchronously after a successful Pipeline update, if configured."""
    python = BASE / '.venv-firebase' / 'bin' / 'python'
    publisher = BASE / 'firebase_publisher.py'
    if not python.exists() or not publisher.exists():
        log.warning('Firebase publisher is not configured; the local catalogue is safe.')
        return False
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env['PATH'] = '/opt/homebrew/bin:/usr/local/bin:' + env.get('PATH', '/usr/bin:/bin')
        with (LOGS / 'firebase-publisher.log').open('ab') as output:
            subprocess.Popen([str(python), str(publisher), '--apply', '--firebase-cli', '--max-writes', '3000'],
                             stdout=output, stderr=subprocess.STDOUT, env=env, start_new_session=True)
        return True
    except OSError as exc:
        log.warning('Could not start Firebase publication: %s', exc)
        return False


def save(t):
    fetched_at = meta(t, "fetched_at")
    snap = medusa_snapshot()
    meta(t, "stage", "saving")
    set_state(status="saving", step=STEP["Backing up"], eta=None)
    backup()
    set_state(step=STEP["Updating Medusa.db"])
    con = sqlite3.connect(DB)
    with con:
        con.execute("BEGIN")   # schema changes + data in one transaction: all or nothing
        ensure_schema(con)
        upsert(con, t, snap, fetched_at)
    meta(t, "stage", "saved")  # if killed before the temp file is removed, next start just removes it
    counts = {x: con.execute(f"SELECT COUNT(*) FROM {x}").fetchone()[0] for x in ("titles", "shows", "offers", "trailers")}
    con.close()
    totals = {name: t.execute("SELECT COUNT(*) FROM list_titles WHERE name=?", (name,)).fetchone()[0] for name in LISTS}
    full = meta(t, "full_link_check")
    t.close()
    remove_temp()
    PAUSE.unlink(missing_ok=True)
    update_sched(last_totals=totals, **({"last_full_link_check": fetched_at} if full else {}))
    log.info("Medusa.db now has %s. Temp db removed.", ", ".join(f"{n} {k}" for k, n in counts.items()))
    start_firebase_publisher()
    set_state(status="finished", step=STEP["Done"], review=None, message="Saved to Medusa.db")


# ---------------------------------------------------------------- run control
def notify(text):
    subprocess.run(["/usr/bin/osascript", "-e",
                    f'display notification {json.dumps(text)} with title "Medusa"'], check=False)


def run():
    t = open_temp()
    if not meta(t, "fetched_at"):
        meta(t, "fetched_at", now_ts())
        meta(t, "version", TEMP_VERSION)
        log.info("New run, fetch time %s", meta(t, "fetched_at"))
    else:
        log.info("Resuming run started %s", meta(t, "fetched_at"))
    meta(t, "stage", "crawling")
    STOP.clear()
    STATE.clear()
    set_state(status="running", step=0, steps=STEPS, fetched_at=meta(t, "fetched_at"), started=now_ts(),
              message=None, review=None, workers={w: {"status": "waiting", "done": 0, "total": 0} for w in WORKERS})
    snap = medusa_snapshot()
    pm = platform_map(merged_platform_rows())
    errors = []

    def go(name, fn, *a):
        own = sqlite3.connect(TEMP, timeout=60, check_same_thread=False)
        own.execute("PRAGMA busy_timeout=60000")
        try:
            fn(own, *a)
        except Paused:
            set_worker(name, status="paused")
        except Exception as e:   # one worker failing stops the run; progress is kept for the next start
            log.exception("%s stopped: %s", name, e)
            errors.append(f"{name}: {e}")
            set_worker(name, status="stopped")
            STOP.set()
        finally:
            own.close()

    jobs = [("JustWatch lists", worker_lists, snap, pm),
            ("TMDB", worker_tmdb, snap), ("Wikidata", worker_wikidata, snap),
            ("Link checker", worker_links), ("Trailer checker", worker_trailers)]
    threads = [threading.Thread(target=go, args=j, name=j[0]) for j in jobs]
    for th in threads:
        th.start()
    while any(th.is_alive() for th in threads):
        time.sleep(1)
        ws = STATE.get("workers", {})
        etas = [w.get("eta") or 0 for w in ws.values() if w.get("status") == "running"]
        set_state(force=False, eta=max(etas) if etas else None)
    if PAUSE.exists() and not errors:
        log.info("Paused. Progress is kept; press Retry (or Run) to continue.")
        set_state(status="paused", eta=None, message="Paused by you")
        return 0
    if errors:
        log.error("Run stopped: %s. Progress kept in Medusa_temp.db; it resumes at the next hourly check, "
                  "or press Retry.", "; ".join(errors))
        set_state(status="stopped", eta=None, message="; ".join(errors))
        notify("Run stopped; it will resume at the next check.")
        return 1
    set_state(step=STEP["Change check"], eta=None)
    review = change_check(t)
    if review:
        meta(t, "stage", "review")
        meta(t, "review", json.dumps(review))
        PAUSE.unlink(missing_ok=True)
        log.warning(review["message"])
        set_state(status="review", review=review, message=review["message"])
        notify("List changed by more than 10%. Review it in Update.app.")
        return 0
    save(t)
    notify("Run finished and saved to Medusa.db.")
    return 0


def ask_run():
    last = last_fetch()
    when = last.strftime("%d %b %Y") if last else "never"
    script = (f'display dialog {json.dumps("Medusa: the last JustWatch fetch was " + when + ". Start the weekly run now?")} '
              'buttons {"Postpone", "Run now"} default button "Run now" with title "Medusa" giving up after 1800')
    r = subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, text=True)
    return "button returned:Run now" in r.stdout


def scheduled():
    """Hourly launchd check (and at login)."""
    checked = dt.datetime.now()
    update_sched(last_check=checked.strftime(TS))
    stage = temp_meta("stage")
    if stage == "review" or (stage and PAUSE.exists()):
        return 0
    PAUSE.unlink(missing_ok=True)   # stale pause with no run behind it
    if stage:                                       # interrupted run: resume without asking
        log.info("Scheduled check: resuming the interrupted run")
        return run()
    last = last_fetch()
    if last and dt.datetime.now() - last < RUN_EVERY:
        return 0
    until = read_json(SCHED, {}).get("postponed_until")
    if until and dt.datetime.now() < dt.datetime.strptime(until, TS):
        return 0
    if not ask_run():
        update_sched(postponed_until=(checked + POSTPONE).strftime(TS))
        log.info("Weekly run postponed; asking again at the next hourly check.")
        return 0
    update_sched(postponed_until=None)
    subprocess.run(["/usr/bin/open", str(APP)], check=False)   # show the window while it runs
    return run()


def acquire_lock(wait=0.0):
    f = open(LOCK, "w")
    end = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except BlockingIOError:
            if time.monotonic() >= end:
                f.close()
                return None
            time.sleep(0.2)


def is_running():
    f = acquire_lock()
    if f:
        f.close()   # closing releases the lock
        return False
    return True


def spawn(*args):
    out = open(LOGS / "background.log", "a")
    subprocess.Popen([PYTHON, str(SCRIPT), *args], cwd=BASE, stdout=out, stderr=out,
                     stdin=subprocess.DEVNULL, start_new_session=True)


# ---------------------------------------------------------------- launchd, login item, Update.app
def plist_text():
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>{LABEL}</string>
  <key>ProgramArguments</key><array>
    <string>{PYTHON}</string><string>{SCRIPT}</string><string>--scheduled</string>
  </array>
  <key>WorkingDirectory</key><string>{BASE}</string>
  <key>RunAtLoad</key><true/>
  <key>StartInterval</key><integer>{CHECK_EVERY}</integer>
  <key>StandardOutPath</key><string>{LOGS / 'background.log'}</string>
  <key>StandardErrorPath</key><string>{LOGS / 'background.log'}</string>
</dict></plist>
"""


def ensure_launchd():
    uid = os.getuid()
    loaded = subprocess.run(["/bin/launchctl", "print", f"gui/{uid}/{LABEL}"], capture_output=True).returncode == 0
    if PLIST.exists() and PLIST.read_text() == plist_text() and loaded:
        return
    if is_running():   # reloading launchd would stop a scheduled run that is going
        return
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    PLIST.write_text(plist_text())
    subprocess.run(["/bin/launchctl", "bootout", f"gui/{uid}/{LABEL}"], capture_output=True)
    subprocess.run(["/bin/launchctl", "bootstrap", f"gui/{uid}", str(PLIST)], capture_output=True)
    log.info("Hourly launchd check installed (%s)", PLIST)


def ensure_login_item():
    if not APP.exists():
        return
    names = subprocess.run(["/usr/bin/osascript", "-e",
                            'tell application "System Events" to get the name of every login item'],
                           capture_output=True, text=True)
    if names.returncode != 0:
        update_sched(login_item=False)
        return
    if "Update" not in [x.strip() for x in names.stdout.split(",")]:
        r = subprocess.run(["/usr/bin/osascript", "-e",
                            f'tell application "System Events" to make login item at end with properties '
                            f'{{path:{json.dumps(str(APP))}, hidden:false}}'], capture_output=True, text=True)
        if r.returncode == 0:
            log.info("Update.app set to open at login")
    update_sched(login_item=True)


SWIFT_APP = r'''
import Cocoa
import WebKit

let base = Bundle.main.bundleURL.deletingLastPathComponent()
let pageURL = URL(string: "http://localhost:__PORT__/")!

func api(_ path: String, post: [String: Any]? = nil, done: @escaping ([String: Any]?) -> Void) {
    var req = URLRequest(url: URL(string: path, relativeTo: pageURL)!)
    req.timeoutInterval = 5
    if let body = post {
        req.httpMethod = "POST"
        req.setValue("1", forHTTPHeaderField: "X-Medusa")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: body)
    }
    URLSession.shared.dataTask(with: req) { d, _, _ in
        let j = d.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] } ?? nil
        DispatchQueue.main.async { done(j) }
    }.resume()
}

// The link checker panel inside the window: opens an offer link like a browser and reports where it landed.
final class Panel: NSObject, WKNavigationDelegate {
    var web: WKWebView!
    let label = NSTextField(labelWithString: "")
    var busy = false, job = 0, gen = 0, sent = false
    var status: Int?

    override init() {
        super.init()
        web = WKWebView(frame: NSRect(x: 0, y: 0, width: 480, height: 270), configuration: WKWebViewConfiguration())
        web.navigationDelegate = self
        web.customUserAgent = "__UA__"
        label.font = .systemFont(ofSize: 11)
        idle()
    }
    func idle() { label.stringValue = "Link check · idle"; web.loadHTMLString("<body style='margin:0;background:#111'></body>", baseURL: nil) }

    func poll() {
        if busy { return }
        busy = true
        api("api/checker/next") { j in
            guard let j = j, let id = j["id"] as? Int, let p = j["payload"] as? [String: Any] else { self.busy = false; return }
            self.job = id; self.gen += 1; self.sent = false
            self.link(p["url"] as? String ?? "")
        }
    }
    func send(_ r: [String: Any]) {
        if sent { return }; sent = true
        api("api/checker/result", post: ["id": job, "result": r]) { _ in self.busy = false; self.idle() }
    }
    func link(_ url: String) {
        status = nil
        label.stringValue = "Link check · \(url)"
        guard let u = URL(string: url) else { return send(["error": "bad url"]) }
        let g = gen
        web.load(URLRequest(url: u, timeoutInterval: 30))
        DispatchQueue.main.asyncAfter(deadline: .now() + 35) { if g == self.gen { self.report("timed out") } }
    }
    func webView(_ w: WKWebView, decidePolicyFor r: WKNavigationResponse, decisionHandler h: @escaping (WKNavigationResponsePolicy) -> Void) {
        if r.isForMainFrame, let hr = r.response as? HTTPURLResponse { status = hr.statusCode }; h(.allow)
    }
    func webView(_ w: WKWebView, didFinish n: WKNavigation!) {
        let g = gen
        DispatchQueue.main.asyncAfter(deadline: .now() + 6) { if g == self.gen { self.report(nil) } }   // let scripts render
    }
    func webView(_ w: WKWebView, didFail n: WKNavigation!, withError e: Error) { report(e.localizedDescription) }
    func webView(_ w: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) { report(e.localizedDescription) }
    func report(_ error: String?) {
        if sent || !busy { return }
        web.evaluateJavaScript("[document.title, (document.body ? document.body.innerText : '').slice(0, 20000)]") { v, _ in
            let a = v as? [String] ?? ["", ""]
            var r: [String: Any] = ["final_url": self.web.url?.absoluteString ?? "", "page_title": a[0], "text": a[1]]
            if let s = self.status { r["http_status"] = s }
            if let e = error { r["error"] = e }
            self.send(r)
        }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKUIDelegate {
    var window: NSWindow!
    var web: WKWebView!
    let link = Panel()

    func applicationDidFinishLaunching(_ note: Notification) {
        // start the Python page server (it exits by itself if one is already running)
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "__PYTHON__")
        p.arguments = [base.appendingPathComponent("medusa.py").path, "--app"]
        p.currentDirectoryURL = base
        var env = ProcessInfo.processInfo.environment
        if "__PORT__" != "8787" { env["MEDUSA_PORT"] = "__PORT__" }   // test copies use another port
        p.environment = env
        try? p.run()

        web = WKWebView(frame: .zero, configuration: WKWebViewConfiguration())
        web.uiDelegate = self
        func box(_ panel: Panel) -> NSView {
            panel.web.translatesAutoresizingMaskIntoConstraints = false
            panel.web.widthAnchor.constraint(equalToConstant: 480).isActive = true
            panel.web.heightAnchor.constraint(equalToConstant: 270).isActive = true
            let v = NSStackView(views: [panel.label, panel.web])
            v.orientation = .vertical; v.alignment = .leading; v.spacing = 4
            v.edgeInsets = NSEdgeInsets(top: 8, left: 16, bottom: 10, right: 16)
            return v
        }
        let panel = box(link)
        let root = NSStackView(views: [web, panel])
        root.orientation = .vertical; root.spacing = 0; root.alignment = .centerX
        web.translatesAutoresizingMaskIntoConstraints = false
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1120, height: 980),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "Medusa Update"
        window.contentView = root
        web.widthAnchor.constraint(equalTo: root.widthAnchor).isActive = true
        window.minSize = NSSize(width: 1010, height: 600)
        window.center()
        window.setFrameAutosaveName("MedusaUpdate")
        window.delegate = self
        window.makeKeyAndOrderFront(nil)
        buildMenu()
        NSApp.activate(ignoringOtherApps: true)
        load(attempt: 0)
        Timer.scheduledTimer(withTimeInterval: 1.0, repeats: true) { _ in self.link.poll() }
    }

    func load(attempt: Int) {   // wait until the server answers, then show the page
        var req = URLRequest(url: pageURL.appendingPathComponent("api/ping"))
        req.timeoutInterval = 1
        URLSession.shared.dataTask(with: req) { _, resp, _ in
            DispatchQueue.main.async {
                if (resp as? HTTPURLResponse)?.statusCode == 200 { self.web.load(URLRequest(url: pageURL)) }
                else if attempt < 60 { DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { self.load(attempt: attempt + 1) } }
                else { self.web.loadHTMLString("<p style='font:14px -apple-system;padding:20px'>Could not start the Medusa page server. See logs/background.log in the Pipeline folder.</p>", baseURL: nil) }
            }
        }.resume()
    }

    func buildMenu() {
        let main = NSMenu()
        let appItem = NSMenuItem(); main.addItem(appItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "Reload", action: #selector(reload), keyEquivalent: "r")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Quit Update", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu
        let editItem = NSMenuItem(); main.addItem(editItem)
        let edit = NSMenu(title: "Edit")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = edit
        NSApp.mainMenu = main
    }

    @objc func reload() { web.reload() }

    func applicationShouldTerminateAfterLastWindowClosed(_ app: NSApplication) -> Bool { true }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let a = NSAlert(); a.messageText = message; a.runModal(); completionHandler()
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let a = NSAlert(); a.messageText = message
        a.addButton(withTitle: "OK"); a.addButton(withTitle: "Cancel")
        completionHandler(a.runModal() == .alertFirstButtonReturn)
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
'''

APP_PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Update</string>
  <key>CFBundleDisplayName</key><string>Update</string>
  <key>CFBundleIdentifier</key><string>com.pipeline.medusa.update</string>
  <key>CFBundleExecutable</key><string>Update</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
"""


def build_app():
    """Build Update.app: a native window (Swift + WebKit) showing the control page."""
    import shutil
    shutil.rmtree(APP, ignore_errors=True)
    (APP / "Contents" / "MacOS").mkdir(parents=True)
    (APP / "Contents" / "Info.plist").write_text(APP_PLIST)
    (BASE / ".bin").mkdir(exist_ok=True)             # compiled inside the Pipeline folder
    src = BASE / ".bin" / "Update.swift"
    src.write_text(SWIFT_APP.replace("__PORT__", str(PORT)).replace("__PYTHON__", PYTHON)
                   .replace("__UA__", BROWSER_UA))
    subprocess.run(["/usr/bin/swiftc", "-O", str(src), "-o", str(APP / "Contents" / "MacOS" / "Update")], check=True)
    src.unlink(missing_ok=True)
    subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", str(APP)], check=True)
    print(f"Built {APP}")


def uninstall():
    subprocess.run(["/bin/launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], capture_output=True)
    PLIST.unlink(missing_ok=True)
    subprocess.run(["/usr/bin/osascript", "-e", 'tell application "System Events" to delete login item "Update"'],
                   capture_output=True)
    update_sched(login_item=False)
    print("Removed the launchd check and the login item")


# ---------------------------------------------------------------- control page
PAGE = r"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Medusa Update</title>
<style>
:root{--bg:#f5f5f7;--fg:#1d1d1f;--mute:#6e6e73;--card:#fff;--line:#e3e3e8;--accent:#c0262d;--ok:#1f8a4c;--warn:#b25d00;--err:#c0262d;
  --btn:#1d1d1f;--btnfg:#fff;--chip:#ececf0}
@media (prefers-color-scheme:dark){:root{--bg:#1c1c1e;--fg:#f5f5f7;--mute:#98989d;--card:#2c2c2e;--line:#3a3a3c;--accent:#ff5257;--ok:#4cd27e;
  --warn:#ffb340;--err:#ff6961;--btn:#f5f5f7;--btnfg:#1c1c1e;--chip:#3a3a3c}}
*{box-sizing:border-box}html,body{height:100%}
body{margin:0;background:var(--bg);color:var(--fg);font:13px/1.45 -apple-system,BlinkMacSystemFont,system-ui,sans-serif;display:flex;flex-direction:column}
header{display:flex;align-items:center;gap:14px;padding:14px 20px 10px}
h1{font-size:17px;margin:0;font-weight:650;letter-spacing:-.01em}
.sub{color:var(--mute);font-size:12px;margin-top:1px}
.pill{display:inline-flex;align-items:center;gap:6px;padding:3px 10px;border-radius:99px;font-size:12px;font-weight:600;background:var(--chip);color:var(--fg)}
.pill i{width:7px;height:7px;border-radius:50%;background:var(--mute)}
.pill.running i,.pill.saving i{background:#0a84ff;animation:pulse 1.4s infinite}.pill.paused i{background:var(--warn)}
.pill.stopped i,.pill.interrupted i{background:var(--err)}.pill.review i{background:#a259ff}.pill.finished i{background:var(--ok)}
@keyframes pulse{50%{opacity:.35}}
.spacer{flex:1}
.btns{display:flex;gap:8px}
button{font:inherit;font-weight:600;padding:6px 14px;border-radius:7px;border:1px solid var(--line);background:var(--card);color:var(--fg);cursor:pointer}
button.primary{background:var(--btn);color:var(--btnfg);border-color:var(--btn)}
button.sm{padding:3px 9px;font-size:12px}
button:disabled{opacity:.35;cursor:default}
nav{display:flex;gap:2px;padding:0 20px;border-bottom:1px solid var(--line)}
nav button{border:0;border-radius:0;background:none;padding:7px 12px;color:var(--mute);border-bottom:2px solid transparent;font-weight:600}
nav button.on{color:var(--fg);border-bottom-color:var(--accent)}
nav .count{display:inline-block;min-width:18px;padding:0 5px;margin-left:4px;border-radius:9px;background:var(--accent);color:#fff;font-size:11px}
main{flex:1;min-height:0;overflow:auto;padding:14px 20px 0}
.alert{padding:9px 12px;border-radius:8px;margin-bottom:10px;font-weight:500;background:color-mix(in srgb,var(--warn) 14%,transparent);color:var(--warn)}
.alert.err{background:color-mix(in srgb,var(--err) 14%,transparent);color:var(--err)}
.alert.rev{background:color-mix(in srgb,#a259ff 14%,transparent);color:#a259ff}
.tiles{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin-bottom:12px}
.tile{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 14px;min-width:0}
.tile .k{color:var(--mute);font-size:11px;text-transform:uppercase;letter-spacing:.04em;font-weight:600}
.tile .v{font-size:22px;font-weight:650;font-variant-numeric:tabular-nums;margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tile .s{color:var(--mute);font-size:12px}
@media(max-width:760px){.tiles{grid-template-columns:1fr 1fr}}
/* terminal */
.term{background:#0f1013;color:#d7dae0;border-radius:10px;border:1px solid #23252b;font:12px/1.55 "SF Mono",ui-monospace,Menlo,monospace;overflow:hidden;margin-bottom:12px}
.term .bar{display:flex;align-items:center;gap:10px;padding:7px 12px;background:#17181c;border-bottom:1px solid #23252b;color:#8b8f98;font:11px -apple-system,system-ui,sans-serif}
.term .bar b{color:#c9ccd3;font-weight:600}
.term .bar label{display:flex;gap:5px;align-items:center;cursor:pointer}
.steps{padding:10px 14px 8px;border-bottom:1px solid #23252b;white-space:pre}
.st{display:grid;grid-template-columns:14px 210px 27ch 118px 62px 70px;gap:12px;align-items:center;min-height:21px}
.st .ic{color:#5c606b}.st.pause .ic,.st.pause .left{color:#ffb340}.st.done .ic{color:#4cd27e}.st.run .ic{color:#5ac8fa}.st.warn .ic,.st.stop .ic{color:#ff6961}.st.wait{color:#6b6f78}
.st .name{overflow:hidden;text-overflow:ellipsis}
.st .gauge{color:#2c2f36;overflow:hidden}.st .gauge span{color:#5ac8fa}.st.done .gauge span{color:#4cd27e}.st.warn .gauge span{color:#ffb340}
.st .num,.st .rate,.st .left{text-align:right;font-variant-numeric:tabular-nums;color:#9aa0aa}.st.run .left{color:#d7dae0}
.st .warnmsg{grid-column:2 / -1;color:#ffb340;white-space:normal}
.log{height:300px;overflow:auto;padding:8px 14px 12px}
.ln{display:grid;grid-template-columns:62px 44px 1fr;gap:10px;white-space:pre-wrap;word-break:break-word}
.ln .t{color:#5c606b}.ln .l{color:#5c606b;font-size:10.5px;padding-top:1px}.ln .sep{color:#4a4e57}
.ln.W .l,.ln.W .m{color:#ffb340}.ln.E .l,.ln.E .m{color:#ff6961}.ln .tag{color:#5ac8fa}
footer{display:flex;flex-wrap:wrap;gap:6px 18px;padding:8px 20px 10px;color:var(--mute);font-size:12px;border-top:1px solid var(--line);background:var(--bg)}
footer b{color:var(--fg);font-weight:600}
/* review */
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin-bottom:12px}
.card h2{font-size:14px;margin:0 0 4px}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:8px}.cols ul{margin:4px 0;padding-left:18px;max-height:170px;overflow:auto}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--mute);font-weight:600;font-size:11px;text-transform:uppercase;letter-spacing:.04em}
.muted{color:var(--mute)}
.empty{padding:30px;text-align:center;color:var(--mute)}
</style></head><body>
<header>
  <div><h1>Medusa</h1><div class="sub" id="sub">Connecting…</div></div>
  <span class="pill" id="pill"><i></i><span id="pilltext">…</span></span>
  <div class="spacer"></div>
  <div class="btns">
    <button class="primary" id="b-run" onclick="act('run')" title="Start a new run now">Run now</button>
    <button id="b-pause" onclick="act('pause')" title="Stop after the current requests; progress is kept">Pause</button>
    <button id="b-retry" onclick="act('retry')" title="Continue a paused or stopped run">Resume</button>
  </div>
</header>
<nav><button id="t-run" class="on" onclick="tab('run')">Progress</button><button id="t-flags" onclick="tab('flags')">Review<span class="count" id="nflags" style="display:none"></span></button></nav>
<main>
<div id="p-run">
  <div id="alerts"></div>
  <div id="review"></div>
  <div class="tiles">
    <div class="tile"><div class="k">Time left</div><div class="v" id="eta">–</div><div class="s" id="etas">&nbsp;</div></div>
    <div class="tile"><div class="k">Slowest step</div><div class="v" id="now">–</div><div class="s" id="nows">&nbsp;</div></div>
    <div class="tile"><div class="k">Movies · Shows</div><div class="v" id="counts">–</div><div class="s">titles found this run</div></div>
    <div class="tile"><div class="k">To review</div><div class="v" id="flagsn">0</div><div class="s">open review flags</div></div>
  </div>
  <div class="term">
    <div class="bar"><b>medusa.py</b><span id="termstate">—</span><span class="spacer"></span>
      <label><input type="checkbox" id="only"> problems only</label><label><input type="checkbox" id="follow" checked> follow</label></div>
    <div class="steps" id="steps"></div>
    <div class="log" id="log"></div>
  </div>
</div>
<div id="p-flags" style="display:none">
  <div class="card"><div style="display:flex;align-items:center"><h2>Review flags</h2><span class="spacer"></span>
    <label class="muted"><input type="checkbox" id="showall"> also show auto-fixed and resolved</label></div>
    <div class="muted">Things the run could not decide on its own. Use the other source's value, keep the current one, or dismiss. Medusa.db is backed up before any value changes.</div>
    <div id="flags" style="margin-top:8px"></div></div>
</div>
</main>
<footer id="foot"></footer>
<script>
const $=id=>document.getElementById(id); let S=null, etaBase=null;
const esc=s=>String(s??'').replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
const num=n=>n==null?'–':Number(n).toLocaleString('en-IN');
function fmt(sec){ if(sec==null) return '–'; sec=Math.max(0,Math.round(sec)); const h=Math.floor(sec/3600),m=Math.floor(sec%3600/60),s=sec%60;
  return h?`${h}h ${String(m).padStart(2,'0')}m`:`${m}:${String(s).padStart(2,'0')}`; }
function when(ts){ if(!ts) return '–'; const d=new Date(ts.replace(' ','T')); return d.toLocaleString('en-GB',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}); }
const WORDS={idle:'Ready',running:'Running',saving:'Saving to Medusa.db',paused:'Paused',stopped:'Stopped',interrupted:'Interrupted',
  review:'Needs your review',finished:'Up to date'};
const STEPNAME={'TMDB':'TMDB details','Wikidata':'Wikidata names & franchises',
  'Link checker':'Offer links','Trailer checker':'Trailers','Change check':'Size check (10% rule)','Backing up':'Backup',
  'Updating Medusa.db':'Save to Medusa.db'};
const WORKER={'TMDB':'TMDB','Wikidata':'Wikidata','Link checks':'Link checker','Trailer checks':'Trailer checker'};
function tab(t){ $('p-run').style.display=t==='run'?'':'none'; $('p-flags').style.display=t==='flags'?'':'none';
  $('t-run').className=t==='run'?'on':''; $('t-flags').className=t==='flags'?'on':''; if(t==='flags') flags(); }
async function post(path){ const r=await fetch(path,{method:'POST',headers:{'X-Medusa':'1'}}); return r.json(); }
async function act(a){ if(a==='reject'&&!confirm('Discard this run? Medusa.db stays as it is.')) return;
  const j=await post('/api/'+a); if(!j.ok) alert(j.message); tick(); }
async function fact(id,a){ const j=await post(`/api/flag/${id}/${a}`); if(!j.ok) alert(j.message); flags(); tick(); }
async function flags(){
  const F=await (await fetch('/api/flags'+($('showall').checked?'?all=1':''),{cache:'no-store'})).json();
  $('flags').innerHTML=F.length?`<table><tr><th>Title</th><th>Field</th><th>Now</th><th>Other source</th><th>Why</th><th></th></tr>${F.map(f=>`<tr>
   <td><b>${esc(f.title)}</b><div class="muted">${esc(f.medusa_id)}</div></td><td>${esc(f.field)}</td><td>${esc(f.justwatch_value)}</td>
   <td>${esc(f.other_value)}<div class="muted">${esc(f.source)}</div></td><td>${esc(f.reason)}${f.status!=='open'?`<div class="muted">${esc(f.status)}</div>`:''}</td>
   <td>${f.status==='open'?`<div class="btns"><button class="sm primary" ${f.other_value==null?'disabled':''} onclick="fact(${f.id},'use')">Use ${esc(f.source)}</button>
   <button class="sm" onclick="fact(${f.id},'keep')">Keep</button><button class="sm" onclick="fact(${f.id},'dismiss')">Dismiss</button></div>`:''}</td></tr>`).join('')}</table>`
   :'<div class="empty">Nothing to review.</div>'; }
function gauge(done,total,width=26){ if(!total) return '░'.repeat(width); const f=Math.min(width,Math.round(width*done/total));
  return `<span>${'█'.repeat(f)}</span>${'░'.repeat(width-f)}`; }
function stepRows(){
  const st=S.status||'idle', W=S.workers||{}, Q=S.queries||{}, cur=S.step??-1, busy=S.running, steps=S.steps||[];
  const ci=steps.indexOf('Change check');
  return steps.filter(n=>n!=='Done').map((n,i)=>{
    let state='wait', done=0, total=0, rate='', left='', note='';
    const q=Q[n], w=W[WORKER[n]];
    if(q){ done=q.collected; total=q.total||0; state=q.done?'done':(q.collected?(busy?'run':'pause'):'wait');
      if(q.done&&q.total!==q.collected) note=`JustWatch says ${num(q.total)}, collected ${num(q.collected)} (saved anyway)`; }
    else if(w){ done=w.done||0; total=w.total||0; state=w.status==='done'?'done':w.status==='running'?(busy?'run':'pause'):w.status==='paused'?'pause':(w.status==='stopped'?'stop':'wait');
      if(w.speed) rate=`${w.speed}/s`; if(w.parallel) rate=`×${w.parallel}`;
      if(state==='run'&&w.eta!=null) left=fmt(w.eta); if(w.retrying) { note='retrying: '+w.retrying; state='warn'; }
      if(w.status&&w.status.startsWith('skipped')) { state='warn'; note=w.status; } }
    else { const k=steps.indexOf(n); state=st==='finished'||(cur>k)?'done':(cur===k&&busy?'run':'wait'); done=state==='done'?1:0; total=1;
      if(n==='Change check'&&st==='review'){ state='warn'; note='waiting for your Approve or Discard'; } }
    if(st==='finished') state='done';
    const ic={done:'✓',run:'▸',wait:'·',warn:'!',stop:'✕',pause:'‖'}[state];
    const label=STEPNAME[n]||n, cnt=total>1||q||w?`${num(done)}/${num(total||null)}`:'';
    const tl={done:'done',wait:'waiting',pause:'paused',stop:'stopped'}[state]??left;
    return `<div class="st ${state}"><span class="ic">${ic}</span><span class="name">${esc(label)}</span><span class="gauge">${gauge(done,total)}</span>
      <span class="num">${cnt}</span><span class="rate">${esc(rate)}</span><span class="left">${tl}</span>${note?`<span class="warnmsg">${esc(note)}</span>`:''}</div>`; }).join('');
}
function logLine(l){
  const m=l.match(/^\d{4}-\d\d-\d\d (\d\d:\d\d:\d\d) (\w+) (.*)$/); if(!m) return `<div class="ln"><span></span><span></span><span class="m">${esc(l)}</span></div>`;
  const lv=m[2]==='WARNING'?'W':m[2]==='ERROR'?'E':'', label=m[2]==='WARNING'?'warn':m[2]==='ERROR'?'error':'info';
  let msg=esc(m[3]).replace(/^(\[[^\]]+\]|(?:movies|shows) \d+k(?: \[\d+\/\d+\])?)/,'<span class="tag">$1</span>').replace(/ \| /g,'<span class="sep"> · </span>');
  return `<div class="ln ${lv}"><span class="t">${m[1]}</span><span class="l">${label}</span><span class="m">${msg}</span></div>`; }
async function tick(){
  try{ S=await (await fetch('/api/status',{cache:'no-store'})).json(); }catch(e){ $('sub').textContent='The page server stopped. Quit and reopen Update.app.'; return; }
  const st=S.status||'idle', busy=S.running, rev=st==='review';
  $('pill').className='pill '+st; $('pilltext').textContent=WORDS[st]||st;
  $('sub').textContent=S.started?`Run started ${when(S.started)} · data as of ${when(S.fetched_at)}`:(S.schedule&&S.schedule.last_fetch?`Last saved run ${when(S.schedule.last_fetch)}`:'No run yet');
  $('b-run').disabled=busy||rev; $('b-pause').disabled=!busy||st==='saving'; $('b-retry').disabled=busy||rev||!S.temp;
  $('nflags').style.display=S.open_flags?'':'none'; $('nflags').textContent=S.open_flags||''; $('flagsn').textContent=num(S.open_flags||0);
  let al=''; if(['stopped','interrupted'].includes(st)) al+=`<div class="alert err">${esc(S.message||'The run stopped')}. Progress is kept — press Resume, or it continues at the next hourly check.</div>`;
  if(st==='paused') al+=`<div class="alert">Paused. Progress is kept — press Resume to continue.</div>`;
  $('alerts').innerHTML=al;
  const R=S.review; $('review').innerHTML=rev&&R?`<div class="card" style="border-color:#a259ff"><div style="display:flex;align-items:center;gap:10px"><h2>The list size changed by more than 10%</h2><span class="spacer"></span>
    <button class="primary" onclick="act('approve')">Approve & save</button><button onclick="act('reject')">Discard run</button></div>
    <div class="muted">Medusa.db stays unchanged until you approve. Nothing is ever deleted from Medusa.db.</div>
    ${Object.entries(R).filter(([k])=>k!=='message').map(([k,x])=>`<div style="margin-top:10px"><b>${esc(k)}: ${x.change}% change</b> <span class="muted">(last run ${num(x.previous)} · this run ${num(x.now)})</span>
    <div class="cols"><div><b>New (${x.new.length})</b><ul>${x.new.map(y=>`<li>${esc(y)}</li>`).join('')}</ul></div>
    <div><b>Not in this run (${x.missing.length})</b><ul>${x.missing.map(y=>`<li>${esc(y)}</li>`).join('')}</ul></div></div></div>`).join('')}</div>`
    :rev?`<div class="card" style="border-color:#a259ff"><div style="display:flex;align-items:center;gap:10px"><h2>A run is waiting for review, but its details are missing</h2><span class="spacer"></span>
    <button onclick="act('reject')">Discard run</button></div><div class="muted">Discard it and press Run now to fetch again. Medusa.db stays as it is.</div></div>`:'';
  const W=S.workers||{}, running=Object.entries(W).filter(([,w])=>w.status==='running');
  const slow=running.slice().sort((a,b)=>(b[1].eta||0)-(a[1].eta||0))[0];
  $('now').textContent=st==='finished'?'Saved':busy?(slow?(STEPNAME[slow[0]]||slow[0]):'Starting…'):(WORDS[st]||'Ready');
  $('nows').textContent=busy&&running.length>1?`+ ${running.length-1} more step${running.length>2?'s':''} running`:' ';
  const K=S.kinds; $('counts').textContent=K?`${num(K.movie)} · ${num(K.show)}`:'–';
  $('termstate').textContent=WORDS[st]||st;
  $('steps').innerHTML=stepRows();
  etaBase=busy&&S.eta!=null?{eta:S.eta,at:S.ts}:null; showEta();
  const c=S.schedule||{};
  $('foot').innerHTML=[['Last saved run',when(c.last_fetch)],['Next run due',c.due?when(c.due):'now (asks first)'],
    c.postponed_until?['Postponed until',when(c.postponed_until)]:null,['Next hourly check',when(c.next_check)],
    ['Hourly check',c.launchd?'on':'off'],['Opens at login',c.login_item?'yes':'no']].filter(Boolean).map(([a,b])=>`<span>${a} <b>${esc(b)}</b></span>`).join('');
  const box=$('log'), only=$('only').checked;
  box.innerHTML=(S.log||[]).filter(l=>!only||/ (WARNING|ERROR) /.test(l)||!/^\d{4}-\d\d-\d\d /.test(l)).slice(-500).map(logLine).join('');
  if($('follow').checked) box.scrollTop=box.scrollHeight;
}
function showEta(){ $('eta').textContent=etaBase?fmt(etaBase.eta-(Date.now()/1000-etaBase.at)):(S&&S.status==='finished'?'Done':'–');
  $('etas').textContent=etaBase?'until saved':' '; }
setInterval(showEta,1000); $('only').onchange=tick; $('showall').onchange=flags; tick(); setInterval(tick,1500);
</script></body></html>"""


def list_flags(all_=False):
    if not DB.exists():
        return []
    con = sqlite3.connect(DB)
    try:
        rows = con.execute(
            "SELECT f.rowid, f.medusa_id, COALESCE(t.title, s.title), f.field, f.justwatch_value, f.other_value, "
            "f.source, f.reason, f.status, f.created_at FROM review_flags f LEFT JOIN titles t ON t.medusa_id=f.medusa_id "
            "LEFT JOIN shows s ON s.medusa_id=f.medusa_id " + ("" if all_ else "WHERE f.status='open' ") +
            "ORDER BY f.status='open' DESC, f.created_at DESC LIMIT 1000").fetchall()
    except sqlite3.OperationalError:
        rows = []
    con.close()
    keys = ["id", "medusa_id", "title", "field", "justwatch_value", "other_value", "source", "reason", "status", "created_at"]
    return [dict(zip(keys, r)) for r in rows]


FLAG_FIELDS = {"year", "tmdb_id", "title", "imdb_id", "wikidata_id", "release_date"}


def checker_next():
    """Update.app's panel asks for its next check (marks the app as present)."""
    (LOGS / "checker_seen").write_text(str(time.time()))
    if not TEMP.exists():
        return {}
    c = sqlite3.connect(TEMP, timeout=10)
    try:
        with c:
            r = c.execute("SELECT id, payload FROM checker_jobs WHERE state='pending' ORDER BY id LIMIT 1").fetchone()
            if not r:
                return {}
            c.execute("UPDATE checker_jobs SET state='taken', taken_at=? WHERE id=?", (time.time(), r[0]))
        return {"id": r[0], "payload": json.loads(r[1])}
    except sqlite3.OperationalError:
        return {}
    finally:
        c.close()


def checker_result(body):
    c = sqlite3.connect(TEMP, timeout=10)
    try:
        with c:
            c.execute("UPDATE checker_jobs SET state='done', result=? WHERE id=?", (json.dumps(body["result"]), int(body["id"])))
    finally:
        c.close()
    return True, "ok"


def flag_action(fid, action):
    """Review tab buttons: use the other value (after a backup), keep current, or dismiss."""
    if is_running():
        return False, "A run is going; try again when it has finished."
    con = sqlite3.connect(DB)
    r = con.execute("SELECT medusa_id, field, other_value, status FROM review_flags WHERE rowid=?", (fid,)).fetchone()
    if not r or r[3] != "open":
        con.close()
        return False, "This flag is no longer open."
    mid, field, other, _ = r
    if action == "use":
        if field not in FLAG_FIELDS or other is None:
            con.close()
            return False, "There is no value to use for this flag."
        con.close()
        backup()
        con = sqlite3.connect(DB)
        table = "shows" if mid.startswith("MS") else "titles"
        with con:
            con.execute(f"UPDATE {table} SET {field}=? WHERE medusa_id=?", (int(other) if field == "year" else other, mid))
            con.execute("UPDATE review_flags SET status='resolved', reason=reason || ' · used other value' WHERE rowid=?", (fid,))
        log.info("Review: %s %s set to %s", mid, field, other)
    elif action in ("keep", "dismiss"):
        with con:
            con.execute("UPDATE review_flags SET status='resolved', reason=reason || ? WHERE rowid=?",
                        (" · kept current" if action == "keep" else " · dismissed", fid))
    con.close()
    return True, "Done"


def log_tail(n=600):
    try:
        with open(LOG_FILE, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 300_000))
            return f.read().decode("utf-8", "replace").splitlines()[-n:]
    except OSError:
        return []


def app_status():
    st = read_json(STATUS, {})
    running = is_running()
    stage = temp_meta("stage")
    if not running:
        st["retrying"] = None
        st["eta"] = None
        for w in (st.get("workers") or {}).values():
            w["retrying"] = None
            if w.get("status") == "running":
                w["status"] = "stopped"
        if st.get("status") in ("running", "saving"):
            st["status"], st["message"] = "interrupted", "The run was interrupted (closed, crashed or the Mac restarted)"
        if PAUSE.exists() and stage and st.get("status") != "stopped":
            st["status"] = "paused"
    if stage == "review":
        st["status"] = "review"
        st["review"] = json.loads(temp_meta("review") or "null")
    st["steps"] = STEPS   # always the current steps (an old status.json may list removed ones)
    sch, last = read_json(SCHED, {}), last_fetch()
    lc = sch.get("last_check")
    st["schedule"] = {
        "last_fetch": last.strftime(TS) if last else None,
        "due": (last + RUN_EVERY).strftime(TS) if last else None,
        "postponed_until": sch.get("postponed_until"),
        "last_check": lc,
        "next_check": (dt.datetime.strptime(lc, TS) + dt.timedelta(seconds=CHECK_EVERY)).strftime(TS) if lc else None,
        "launchd": PLIST.exists(), "login_item": sch.get("login_item"),
    }
    st["open_flags"] = len(list_flags())
    st.update(running=running, temp=bool(stage) and stage != "review", log=log_tail())
    return st


def do_action(a):
    running, stage = is_running(), temp_meta("stage")
    if a in ("run", "retry"):
        if running:
            return False, "A run is already going."
        if stage == "review":
            return False, "A run is waiting for review: Approve or Reject it first."
        if a == "retry" and not stage:
            return False, "Nothing to retry. Press Run to start a new run."
        PAUSE.unlink(missing_ok=True)
        log.info("%s pressed on the Update page", a.capitalize())
        spawn("--run")
        return True, "Started"
    if a == "pause":
        if not running:
            return False, "No run is going."
        PAUSE.touch()
        log.info("Pause pressed: stopping after the current request")
        return True, "Pausing"
    if a in ("approve", "reject"):
        if stage != "review" or running:
            return False, "No run is waiting for review."
        spawn(f"--{a}")
        return True, a
    return False, "Unknown action"


class _Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _host_ok(self):   # only this Mac's own address (blocks DNS-rebinding pages)
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, b"forbidden", "text/plain")
        if self.path == "/":
            self._send(200, PAGE.encode(), "text/html; charset=utf-8")
        elif self.path.startswith("/api/status"):
            self._send(200, json.dumps(app_status()).encode(), "application/json")
        elif self.path.startswith("/api/checker/next"):
            self._send(200, json.dumps(checker_next()).encode(), "application/json")
        elif self.path.startswith("/api/flags"):
            self._send(200, json.dumps(list_flags("all=1" in self.path)).encode(), "application/json")
        elif self.path == "/api/ping":
            self._send(200, b'"medusa"', "application/json")
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):
        if self.headers.get("X-Medusa") != "1" or not self._host_ok():   # blocks other websites
            return self._send(403, b"forbidden", "text/plain")
        parts = self.path.strip("/").split("/")
        if self.path == "/api/checker/result":
            n = int(self.headers.get("Content-Length") or 0)
            ok, msg = checker_result(json.loads(self.rfile.read(n) or b"{}"))
        elif len(parts) == 4 and parts[1] == "flag" and parts[2].isdigit():
            ok, msg = flag_action(int(parts[2]), parts[3])
        else:
            ok, msg = do_action(parts[-1])
        self._send(200, json.dumps({"ok": ok, "message": msg}).encode(), "application/json")

    def log_message(self, *a):
        pass


def page_alive():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/ping", timeout=2) as r:
            return r.read() == b'"medusa"'
    except OSError:
        return False


def app():
    """Page server for Update.app's window. Stops when the app that started it quits."""
    if page_alive():
        return 0
    if "MEDUSA_PORT" not in os.environ:   # test copies (other port) never touch launchd or login items
        ensure_launchd()
        ensure_login_item()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), _Handler)
    parent = os.getppid()

    def watchdog():
        while True:
            time.sleep(3)
            if os.getppid() != parent:   # Update.app was closed
                srv.shutdown()
                return

    threading.Thread(target=watchdog, daemon=True).start()
    srv.serve_forever()
    return 0


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="Medusa JustWatch crawler")
    g = ap.add_mutually_exclusive_group()
    for flag in ("--run", "--app", "--scheduled", "--approve", "--reject", "--build-app", "--uninstall"):
        g.add_argument(flag, action="store_true")
    a = ap.parse_args()

    if a.app:
        return app()
    if a.build_app:
        return build_app()
    if a.uninstall:
        return uninstall()

    lock = acquire_lock(wait=5)   # the page's brief running-check must not make a real run quit
    if not lock:
        print("Another Medusa run is already going.")
        return 0
    if temp_meta("stage") == "saved":
        remove_temp()
    if TEMP.exists() and temp_meta("version") != TEMP_VERSION:
        log.warning("Discarding an unfinished run from an older version of medusa.py (Medusa.db unchanged)")
        remove_temp()
    stage = temp_meta("stage")

    if a.approve or a.reject:
        if stage != "review":
            print("No run is waiting for review.")
            return 1
        if a.reject:
            remove_temp()
            log.info("Review rejected: temp run discarded, Medusa.db unchanged.")
            set_state(status="idle", review=None, message="Review rejected", eta=None)
            return 0
        log.info("Review approved.")
        save(open_temp())
        return 0
    if a.scheduled:
        return scheduled()
    if stage == "review":
        print("A run is waiting for review: open Update.app (or use --approve / --reject).")
        return 0
    PAUSE.unlink(missing_ok=True)
    return run()


if __name__ == "__main__":
    sys.exit(main() or 0)
