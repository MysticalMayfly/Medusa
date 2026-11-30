"""SQLite storage: schema, first-run seed, and the data rules from HANDOFF.md."""
import json
import re
import sqlite3
import threading
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / 'data'
DB_PATH = DATA / 'medusa.db'
SCHEMA_VERSION = 2

PLATFORMS = [
    # slug, name, colour, icon file, icon is single-colour (rendered with the text colour)
    ('apple', 'Apple TV+', '#F2F2F7', 'apple.svg', 1),
    ('netflix', 'Netflix', '#E50914', 'netflix.svg', 0),
    ('prime', 'Prime Video', '#1FA3FF', 'prime.svg', 0),
    ('hbo', 'HBO & Max', '#A06BFF', 'hbo.svg', 1),
    ('crunchy', 'Crunchyroll', '#F78B24', 'crunchy.svg', 0),
    ('disney', 'Disney+', '#2F7BFF', 'disney.svg', 0),
    # Added with the Notion import of 2026-11-16. Icons from dashboardicons.com (hulu, paramount-plus, peacock).
    ('hulu', 'Hulu', '#1CE783', 'hulu.svg', 0),
    ('paramount', 'Paramount+', '#0064FF', 'paramount.svg', 0),
    ('peacock', 'Peacock', '#F5C518', 'peacock.svg', 0),
]
TAG_KINDS = ('franchise', 'genre', 'studio')
TAG_COLOURS = {
    'MCU': '#E23636', 'DCU': '#0476F2', 'Star Wars': '#FFE81F', 'Conjuring': '#B98B5E',
    'Insidious': '#8E44AD', 'Final Destination': '#E67E22', 'Evil Dead': '#C0392B',
    'Horror': '#FF5D73', 'Business': '#3DDC97', 'Studio Ghibli': '#7CC4FF',
}
APIS = ('tmdb', 'tvmaze', 'trakt')

# Upcoming dates from HANDOFF.md, used until TVmaze reports its own.
MANUAL_AIRING = {
    'Slow Horses': ('2026-10-21', 'Season 6 finale'),
    'Dark Matter': ('2026-10-30', 'Season 2 finale'),
    'The Rings of Power': ('2026-11-11', 'Season 3 premiere'),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS platforms (
  slug TEXT PRIMARY KEY, name TEXT NOT NULL, colour TEXT NOT NULL,
  icon TEXT, icon_mono INTEGER NOT NULL DEFAULT 0, sort INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS titles (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  norm TEXT NOT NULL,
  type TEXT CHECK (type IN ('movie','show')),
  platform TEXT REFERENCES platforms(slug) ON UPDATE CASCADE ON DELETE SET NULL,
  label TEXT,
  years TEXT,
  episodes TEXT NOT NULL DEFAULT '[]',
  notes TEXT NOT NULL DEFAULT '',
  watched INTEGER NOT NULL DEFAULT 0,
  watched_at TEXT,
  airing_date TEXT,
  airing_note TEXT,
  placeholder INTEGER NOT NULL DEFAULT 0,
  source TEXT NOT NULL DEFAULT 'user',
  -- external data (filled by enrichment, never overwrites the fields above)
  match_status TEXT NOT NULL DEFAULT 'pending',
  match_candidates TEXT,
  tmdb_id INTEGER, tmdb_type TEXT, imdb_id TEXT, tvmaze_id INTEGER,
  trakt_id INTEGER, trakt_slug TEXT, trakt_rating REAL, trakt_votes INTEGER,
  tmdb_title TEXT, overview TEXT, tagline TEXT, runtime INTEGER, tmdb_rating REAL,
  tmdb_genres TEXT, tmdb_status TEXT, networks TEXT, providers TEXT, collection TEXT,
  poster_id INTEGER, backdrop_id INTEGER,
  next_ep TEXT, prev_ep TEXT,
  platform_suggestion TEXT,
  tmdb_synced_at TEXT, tvmaze_synced_at TEXT, trakt_synced_at TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS titles_norm ON titles(norm);
CREATE INDEX IF NOT EXISTS titles_tmdb ON titles(tmdb_type, tmdb_id);
CREATE TABLE IF NOT EXISTS tags (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('franchise','genre','studio')),
  name TEXT NOT NULL, colour TEXT, UNIQUE (kind, name)
);
CREATE TABLE IF NOT EXISTS title_tags (
  title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
  tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
  PRIMARY KEY (title_id, tag_id)
);
CREATE TABLE IF NOT EXISTS images (
  id INTEGER PRIMARY KEY, title_id INTEGER REFERENCES titles(id) ON DELETE CASCADE,
  kind TEXT NOT NULL, mime TEXT NOT NULL, data BLOB NOT NULL, source_url TEXT, fetched_at TEXT NOT NULL
);
-- Things for Prince to confirm: differences, suggestions, possible duplicates, unmatched titles.
CREATE TABLE IF NOT EXISTS reviews (
  id INTEGER PRIMARY KEY,
  title_id INTEGER REFERENCES titles(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,           -- diff | platform | franchise | duplicate | match | placeholder
  field TEXT,
  mine TEXT, theirs TEXT, source TEXT,
  other_id INTEGER REFERENCES titles(id) ON DELETE CASCADE,
  status TEXT NOT NULL DEFAULT 'open',   -- open | accepted | dismissed (you kept yours) | obsolete (no longer true)
  created_at TEXT NOT NULL, resolved_at TEXT
);
CREATE INDEX IF NOT EXISTS reviews_open ON reviews(status, kind);
CREATE TABLE IF NOT EXISTS api_settings (api TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS api_calls (
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, api TEXT NOT NULL, method TEXT NOT NULL,
  endpoint TEXT NOT NULL, status INTEGER, ms INTEGER, bytes INTEGER, error TEXT,
  purpose TEXT, title_id INTEGER
);
CREATE INDEX IF NOT EXISTS api_calls_ts ON api_calls(ts);
-- Indian streaming services (from Horror.html). free = free with ads.
CREATE TABLE IF NOT EXISTS services (
  code TEXT PRIMARY KEY, name TEXT NOT NULL, colour TEXT,
  free INTEGER NOT NULL DEFAULT 0, sort INTEGER NOT NULL DEFAULT 0
);
-- Curated lists, e.g. the yearly horror lists. A title can be on any number of lists.
CREATE TABLE IF NOT EXISTS lists (
  id INTEGER PRIMARY KEY, slug TEXT NOT NULL UNIQUE, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'custom',
  year INTEGER, genre TEXT, meta TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS list_items (
  list_id INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
  title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
  position INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'streaming',   -- streaming | not_yet (not streaming in India yet)
  note TEXT,
  PRIMARY KEY (list_id, title_id)
);
CREATE INDEX IF NOT EXISTS list_items_title ON list_items(title_id);
"""

# Columns added after the first release. ALTER TABLE runs once per missing column.
TITLE_COLUMNS_V2 = (
    ('rt_score', 'INTEGER'),                          # Rotten Tomatoes Tomatometer, 0-100
    ('interested', 'INTEGER NOT NULL DEFAULT 0'),     # Notion's "Interested" flag
    ('india', 'TEXT'),                                # JSON: where it streams in India (Horror.html)
    # Where you are in a show: the last episode you finished (season and episode, 1-based).
    ('prog_season', 'INTEGER'),
    ('prog_episode', 'INTEGER'),
    ('prog_at', 'TEXT'),
    # Ratings and trailers (app/ratings.py)
    ('imdb_rating', 'REAL'),
    ('imdb_votes', 'INTEGER'),
    ('rt_url', 'TEXT'),                               # Rotten Tomatoes page, e.g. m/the_black_phone
    ('rt_synced_at', 'TEXT'),
    ('trailer_key', 'TEXT'),                          # YouTube video id of the official trailer
    ('trailer_synced_at', 'TEXT'),
    # Where to watch it in India, with a link straight to the title on each service (app/watchlinks.py, from JustWatch)
    ('watch', 'TEXT'),                                # JSON list: {code, name, type, url}
    ('watch_synced_at', 'TEXT'),
    # Trailer you checked in Review: 0 = you marked it broken (not used), 1 = you kept it, NULL = not reviewed
    ('trailer_ok', 'INTEGER'),
)


def migrate(c):
    have = {r['name'] for r in c.execute('PRAGMA table_info(titles)')}
    for name, decl in TITLE_COLUMNS_V2:
        if name not in have:
            c.execute(f'ALTER TABLE titles ADD COLUMN {name} {decl}')
    # Every time the carousel tried a trailer (app/trailers.py decides what, if anything, goes to Review).
    c.execute('CREATE TABLE IF NOT EXISTS trailer_attempts (id INTEGER PRIMARY KEY, title_id INTEGER REFERENCES titles(id) ON DELETE CASCADE, '
              'key TEXT, at TEXT, day TEXT, outcome TEXT, code INTEGER)')
    # What a Review decision changed, so it can be undone.
    if 'undo' not in {r['name'] for r in c.execute('PRAGMA table_info(reviews)')}:
        c.execute('ALTER TABLE reviews ADD COLUMN undo TEXT')
    c.execute("INSERT INTO meta(key,value) VALUES('schema_version',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
              (str(SCHEMA_VERSION),))

_local = threading.local()
write_lock = threading.RLock()


def now():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def connect():
    """One connection per thread."""
    conn = getattr(_local, 'conn', None)
    if conn is None:
        DATA.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(DB_PATH, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('PRAGMA busy_timeout=30000')
        _local.conn = conn
    return conn


def normalise(title):
    """Comparison key: case, accents, apostrophes, '&' and punctuation do not matter. 'The' does."""
    t = unicodedata.normalize('NFKD', title or '').encode('ascii', 'ignore').decode()
    t = t.lower().replace('&', ' and ')
    t = re.sub(r'[^a-z0-9]+', ' ', t)
    return ' '.join(t.split())


def first_year(years):
    m = re.match(r'\s*(\d{4})', years or '')
    return int(m.group(1)) if m else None


def tidy_years(years):
    """Applies the handoff format: 'YYYY–Present', 'YYYY–YYYY' or 'YYYY'."""
    if years is None:
        return None
    y = str(years).strip()
    if not y:
        return None
    y = re.sub(r'\s*[-–—]\s*', '–', y)
    y = re.sub(r'–\s*(present|now|ongoing)$', '–Present', y, flags=re.I)
    if not re.fullmatch(r'\d{4}(–(\d{4}|Present))?', y):
        raise ValueError('Years must look like 2024, 2019–2023 or 2022–Present')
    return y


def clean_episodes(eps):
    if isinstance(eps, str):
        eps = json.loads(eps or '[]')
    out = []
    for e in eps or []:
        n = int(e)
        if n < 0 or n > 999:
            raise ValueError('Episode counts must be between 0 and 999')
        out.append(n)
    return out


# ---------------------------------------------------------------- settings

def get_setting(key, default=None):
    row = connect().execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
    return json.loads(row['value']) if row else default


def set_setting(key, value):
    with write_lock:
        c = connect()
        c.execute('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                  (key, json.dumps(value)))
        c.commit()


def api_enabled(api):
    row = connect().execute('SELECT enabled FROM api_settings WHERE api=?', (api,)).fetchone()
    return bool(row['enabled']) if row else True


def set_api_enabled(api, enabled):
    if api not in APIS:
        raise ValueError('Unknown API')
    with write_lock:
        c = connect()
        c.execute('INSERT INTO api_settings(api,enabled) VALUES(?,?) ON CONFLICT(api) DO UPDATE SET enabled=excluded.enabled',
                  (api, 1 if enabled else 0))
        c.commit()


# ---------------------------------------------------------------- tags

def tag_id(c, kind, name):
    name = name.strip()
    if kind not in TAG_KINDS or not name:
        raise ValueError('Bad tag')
    row = c.execute('SELECT id FROM tags WHERE kind=? AND name=? COLLATE NOCASE', (kind, name)).fetchone()
    if row:
        return row['id']
    return c.execute('INSERT INTO tags(kind,name,colour) VALUES(?,?,?)', (kind, name, TAG_COLOURS.get(name))).lastrowid


def set_tags(c, title_id, tags):
    """tags: {'franchise': [...], 'genre': [...], 'studio': [...]}"""
    c.execute('DELETE FROM title_tags WHERE title_id=?', (title_id,))
    for kind in TAG_KINDS:
        for name in tags.get(kind, []) or []:
            if name and name.strip():
                c.execute('INSERT OR IGNORE INTO title_tags(title_id,tag_id) VALUES(?,?)', (title_id, tag_id(c, kind, name)))


def add_tags(c, title_id, tags):
    for kind in TAG_KINDS:
        for name in tags.get(kind, []) or []:
            c.execute('INSERT OR IGNORE INTO title_tags(title_id,tag_id) VALUES(?,?)', (title_id, tag_id(c, kind, name)))


def tags_for(c, ids=None):
    sql = 'SELECT tt.title_id, t.kind, t.name FROM title_tags tt JOIN tags t ON t.id=tt.tag_id'
    out = {}
    for r in c.execute(sql):
        if ids is None or r['title_id'] in ids:
            out.setdefault(r['title_id'], {k: [] for k in TAG_KINDS})[r['kind']].append(r['name'])
    return out


# ---------------------------------------------------------------- titles

EDITABLE = ('title', 'type', 'platform', 'label', 'years', 'episodes', 'notes', 'watched',
            'airing_date', 'airing_note', 'interested', 'rt_score', 'prog_season', 'prog_episode')


def validate(c, data, existing_id=None):
    """Checks and normalises an add/edit payload. Raises ValueError with a readable message."""
    out = {}
    if 'title' in data:
        t = (data['title'] or '').strip()
        if not t:
            raise ValueError('Title is required')
        out['title'] = t
        out['norm'] = normalise(t)
    if 'type' in data:
        if data['type'] not in ('movie', 'show', None):
            raise ValueError('Type must be movie or show')
        out['type'] = data['type']
    if 'platform' in data:
        p = data['platform'] or None
        if p and not c.execute('SELECT 1 FROM platforms WHERE slug=?', (p,)).fetchone():
            raise ValueError('Unknown platform')
        out['platform'] = p
    if 'label' in data:
        out['label'] = (data['label'] or None)
    if 'years' in data:
        out['years'] = tidy_years(data['years'])
    if 'episodes' in data:
        out['episodes'] = json.dumps(clean_episodes(data['episodes']))
    if 'notes' in data:
        out['notes'] = (data['notes'] or '').strip()
    if 'watched' in data:
        out['watched'] = 1 if data['watched'] else 0
        out['watched_at'] = now() if data['watched'] else None
    if 'airing_date' in data:
        d = data['airing_date'] or None
        if d and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', d):
            raise ValueError('Airing date must be YYYY-MM-DD')
        out['airing_date'] = d
    if 'interested' in data:
        out['interested'] = 1 if data['interested'] else 0
    if 'airing_note' in data:
        out['airing_note'] = (data['airing_note'] or '').strip() or None
    if 'rt_score' in data:
        v = data['rt_score']
        if v in (None, ''):
            out['rt_score'] = None
        else:
            v = int(v)
            if not 0 <= v <= 100:
                raise ValueError('Tomatometer must be between 0 and 100')
            out['rt_score'] = v
    for k in ('prog_season', 'prog_episode'):
        if k in data:
            v = data[k]
            out[k] = None if v in (None, '', 0, '0') else int(v)
            if out[k] is not None and not 1 <= out[k] <= 999:
                raise ValueError('Season and episode must be between 1 and 999')
    if 'prog_season' in out or 'prog_episode' in out:
        out['prog_at'] = now() if out.get('prog_season') or out.get('prog_episode') else None
    # HBO is the only platform with a label (HBO or MAX).
    plat = out.get('platform') if 'platform' in out else (
        c.execute('SELECT platform FROM titles WHERE id=?', (existing_id,)).fetchone()['platform'] if existing_id else None)
    if plat != 'hbo':
        out['label'] = None
    elif out.get('label') not in (None, 'HBO', 'MAX'):
        raise ValueError('HBO label must be HBO or MAX')
    if plat == 'hbo' and 'label' not in out and not existing_id:
        out['label'] = 'MAX'
    # No duplicates: one row per title (same name and same first year).
    if 'norm' in out:
        year = first_year(out.get('years')) if 'years' in out else (
            first_year(c.execute('SELECT years FROM titles WHERE id=?', (existing_id,)).fetchone()['years']) if existing_id else None)
        for r in c.execute('SELECT id, title, years FROM titles WHERE norm=? AND id IS NOT ?', (out['norm'], existing_id)):
            ry = first_year(r['years'])
            if year is None or ry is None or year == ry:
                raise ValueError(f'"{r["title"]}" is already in your collection')
    return out


def insert_title(c, data, source='user', tags=None):
    v = validate(c, data)
    v.setdefault('episodes', '[]')
    v['source'] = source
    v['placeholder'] = 1 if data.get('placeholder') else 0
    if v['placeholder']:
        v['match_status'] = 'placeholder'
    v['created_at'] = v['updated_at'] = now()
    cols = ', '.join(v)
    tid = c.execute(f'INSERT INTO titles ({cols}) VALUES ({", ".join("?" * len(v))})', tuple(v.values())).lastrowid
    if tags:
        set_tags(c, tid, tags)
    if v['placeholder']:
        c.execute("INSERT INTO reviews(title_id,kind,mine,source,created_at) VALUES(?,'placeholder',?,?,?)",
                  (tid, v['title'], source, now()))
    return tid


def update_title(c, tid, data):
    v = validate(c, {k: data[k] for k in EDITABLE if k in data}, existing_id=tid)
    if v:
        v['updated_at'] = now()
        c.execute(f'UPDATE titles SET {", ".join(k + "=?" for k in v)} WHERE id=?', (*v.values(), tid))
    if 'tags' in data:
        set_tags(c, tid, data['tags'])
    if 'title' in v or 'years' in v or 'type' in v:
        # The user changed identity fields; open diffs for those fields are stale.
        c.execute("UPDATE reviews SET status='obsolete', resolved_at=? WHERE title_id=? AND status='open' AND kind='diff' AND field IN ('title','years','type')",
                  (now(), tid))


def row_to_dict(r, tags=None):
    d = dict(r)
    d['episodes'] = json.loads(d['episodes'] or '[]')
    for k in ('match_candidates', 'tmdb_genres', 'networks', 'providers', 'next_ep', 'prev_ep', 'collection', 'platform_suggestion', 'india', 'watch'):
        d[k] = json.loads(d[k]) if d.get(k) else None
    d['watched'] = bool(d['watched'])
    d['placeholder'] = bool(d['placeholder'])
    d['interested'] = bool(d.get('interested'))
    d['seasons'] = len(d['episodes'])
    d['total_episodes'] = sum(d['episodes'])
    d['tags'] = (tags or {}).get(d['id'], {k: [] for k in TAG_KINDS})
    d.pop('norm', None)
    return d


# TMDB's India provider names -> Horror.html service codes. Amazon/Apple "channels" are paid add-ons, so left out.
OTT_CODES = {'Netflix': 'NF', 'Netflix Kids': 'NF', 'JioHotstar': 'JH', 'Amazon Prime Video': 'PV',
             'Amazon Prime Video with Ads': 'PV', 'Sony Liv': 'SL', 'Apple TV': 'AP', 'Zee5': 'Z5',
             'Lionsgate Play': 'LP', 'MUBI': 'MU'}


def ott_codes(providers_json):
    if not providers_json:
        return []
    d = json.loads(providers_json)
    out = []
    for k in ('flatrate', 'free', 'ads'):
        for name in d.get(k) or []:
            code = OTT_CODES.get(name)
            if code and code not in out:
                out.append(code)
    return out


def score(r):
    """One hidden 0-100 score for sorting: a weighted average of the ratings a title has.
    Rotten Tomatoes and IMDb count most; IMDb counts less while it has few votes. TMDB and Trakt count a little.
    None when a title has no rating at all (it sorts last)."""
    votes = r['imdb_votes'] or 0
    parts = [(r['rt_score'], 4),
             (r['imdb_rating'] and r['imdb_rating'] * 10, 4 * min(1, votes / 500) if votes else 2),
             (r['tmdb_rating'] and r['tmdb_rating'] * 10, 1),
             (r['trakt_rating'] and r['trakt_rating'] * 10, 1)]
    parts = [(v, w) for v, w in parts if v is not None and w > 0]
    if not parts:
        return None
    parts.append((60, 1))   # a neutral baseline, so one thin rating (a 10/10 from a handful of votes) can't top the list
    total = sum(w for _, w in parts)
    return round(sum(v * w for v, w in parts) / total, 1) if total else None


def available(r, india):
    """True when a title can be streamed, watched free, rented or bought in India, by any source the app has."""
    if r['watch'] and json.loads(r['watch']):
        return True
    if india and ((india.get('status') == 'streaming' and india.get('subs')) or india.get('rent')):
        return True
    p = json.loads(r['providers']) if r['providers'] else {}
    return any(p.get(k) for k in ('flatrate', 'free', 'ads', 'rent', 'buy'))


def list_titles(c):
    tags = tags_for(c)
    open_reviews = {}
    for r in c.execute("SELECT title_id, COUNT(*) n FROM reviews WHERE status='open' GROUP BY title_id"):
        open_reviews[r['title_id']] = r['n']
    out = []
    for r in c.execute('SELECT * FROM titles ORDER BY created_at DESC, id'):
        d = row_to_dict(r, tags)
        d['open_reviews'] = open_reviews.get(d['id'], 0)
        d['ott'] = ott_codes(r['providers'])   # where it streams in India, per TMDB
        d['score'] = score(r)                  # hidden: used only for sorting, never shown
        d['avail'] = available(r, d.get('india'))   # False: nowhere to watch, so it lives on the More page
        for k in ('overview', 'match_candidates', 'providers', 'networks'):
            d.pop(k, None)   # kept for the detail view; the grid does not need them
        out.append(d)
    return out


def get_title(c, tid):
    r = c.execute('SELECT * FROM titles WHERE id=?', (tid,)).fetchone()
    if not r:
        return None
    d = row_to_dict(r, tags_for(c, {tid}))
    d['reviews'] = [dict(x) for x in c.execute(
        "SELECT * FROM reviews WHERE title_id=? AND status='open' ORDER BY id", (tid,))]
    return d


# ---------------------------------------------------------------- first-run seed

def init():
    c = connect()
    with write_lock:
        c.executescript(SCHEMA)
        for i, (slug, name, colour, icon, mono) in enumerate(PLATFORMS):
            c.execute('INSERT OR IGNORE INTO platforms(slug,name,colour,icon,icon_mono,sort) VALUES(?,?,?,?,?,?)',
                      (slug, name, colour, icon, mono, i))
        for api in APIS:
            c.execute('INSERT OR IGNORE INTO api_settings(api,enabled) VALUES(?,1)', (api,))
        migrate(c)
        seeded = c.execute("SELECT value FROM meta WHERE key='seeded_at'").fetchone()
        if not seeded:
            seed(c)
            c.execute("INSERT INTO meta(key,value) VALUES('seeded_at',?)", (now(),))
        c.commit()
    return not seeded


def seed(c):
    """Runs once, on the very first start. Later runs never touch user data."""
    base = json.loads((ROOT / 'collection.json').read_text())
    for it in base['items']:
        tid = insert_title(c, {
            'title': it['title'], 'type': it['type'], 'platform': it['platform'], 'label': it.get('label'),
            'years': it.get('years'), 'episodes': it.get('episodes_per_season') or [], 'notes': it.get('notes') or '',
            'watched': it.get('watched'),
        }, source='Notion: Entertainment (collection.json)')
        if it['title'] in MANUAL_AIRING:
            d, note = MANUAL_AIRING[it['title']]
            c.execute('UPDATE titles SET airing_date=?, airing_note=? WHERE id=?', (d, note, tid))
    extra_path = ROOT / 'seed' / 'notion_extra.json'
    if extra_path.exists():
        for it in json.loads(extra_path.read_text())['items']:
            merge_seed_item(c, it)


def merge_seed_item(c, it):
    """Adds a Notion row, or merges it into an existing row with the same title (and year, when both have one)."""
    tags = {'franchise': it.get('franchises', []), 'genre': it.get('genres', []), 'studio': it.get('studios', [])}
    norm = normalise(it['title'])
    year = first_year(it.get('years'))
    for r in c.execute('SELECT * FROM titles WHERE norm=?', (norm,)).fetchall():
        ry = first_year(r['years'])
        if year is None or ry is None or year == ry:
            add_tags(c, r['id'], tags)
            notes = r['notes']
            if bool(r['watched']) != bool(it.get('watched')) and r['source'].startswith('Notion:'):
                extra = 'Listed as both watched and unwatched in Notion'
                notes = (notes + ' · ' if notes else '') + extra if extra not in notes else notes
            c.execute('UPDATE titles SET watched=MAX(watched,?), notes=?, years=COALESCE(years,?), type=COALESCE(type,?), updated_at=? WHERE id=?',
                      (1 if it.get('watched') else 0, notes, tidy_years(it.get('years')), it.get('type'), now(), r['id']))
            if it.get('notes') and it['notes'] not in (notes or ''):
                c.execute("UPDATE titles SET notes=CASE WHEN notes='' THEN ? ELSE notes||' · '||? END WHERE id=?",
                          (it['notes'], it['notes'], r['id']))
            return r['id']
    return insert_title(c, {
        'title': it['title'], 'type': it.get('type'), 'years': it.get('years'), 'notes': it.get('notes') or '',
        'watched': it.get('watched'), 'placeholder': it.get('placeholder'),
    }, source=it.get('source') or 'Notion', tags=tags)
