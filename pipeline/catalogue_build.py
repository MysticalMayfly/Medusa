"""Builds the catalogue exactly as the TV shows it, from Medusa.db. All cataloguing happens here, on the Mac.

The TV app does no catalogue work: it stores these records as they are and applies the changes listed in each
publication's change manifest (meta/changes-<revision>). Read-only on Medusa.db.

    records = build_records(path)   # {medusa_id: ready record}
    meta = build_meta(path, records)  # providers, horror year lists, franchise/genre counts
"""
import datetime
import re
import sqlite3
from pathlib import Path
from urllib.parse import quote

SCHEMA_VERSION = 2

# The order a provider's offers are preferred in: streaming first, then free, ads, rent, buy.
TYPE_RANK = {'flatrate': 0, 'free': 1, 'ads': 2, 'rent': 3, 'buy': 4}
STREAMING = {'flatrate', 'free', 'ads'}
IMAGE_PATH = re.compile(r'^/(poster|backdrop)/[a-zA-Z0-9_./{}%\-]+$')
MEDUSA_ID = re.compile(r'^(MD|MS)([0-9]+)$')


def local_id(medusa_id):
    """The app's integer id (PipelineId.kt): MD000123 -> 246, MS000123 -> 247."""
    m = MEDUSA_ID.match(medusa_id or '')
    if not m:
        return None
    number = int(m.group(2))
    # The app maps ids back (PipelineId.toRemote) with 6-digit padding; anything else would not round-trip.
    if not 1 <= number <= 1_073_741_823 or f'{m.group(1)}{number:06d}' != medusa_id:
        return None
    return number * 2 + (1 if m.group(1) == 'MS' else 0)


def providers_of(platform_ids):
    """The providers an offer counts for. A channel counts for both the store that sells it and its own brand when
    that brand is one of the 16 (Prince, 2026-12-08): 'Lionsgate Play Amazon Channel' (PF01, PF05) shows under
    Prime Video and under Lionsgate Play."""
    return [p.strip() for p in (platform_ids or '').split(',') if p.strip()]


def score(row):
    def number(key):
        value = row.get(key)
        return float(value) if isinstance(value, (int, float)) else None
    votes = number('imdb_votes') or 0.0
    parts = []
    if number('rotten_tomatoes') is not None:
        parts.append((number('rotten_tomatoes'), 4.0))
    if number('imdb_score') is not None:
        parts.append((number('imdb_score') * 10, 4 * min(1.0, votes / 500) if votes > 0 else 2.0))
    if number('tmdb_score') is not None:
        parts.append((number('tmdb_score') * 10, 1.0))
    parts = [p for p in parts if p[1] > 0]
    if not parts:
        return None
    weighted = sum(v * w for v, w in parts) + 60
    return round(weighted / (sum(w for _, w in parts) + 1) * 10) / 10


def image_url(path, size):
    if not isinstance(path, str) or not IMAGE_PATH.match(path):
        return None
    return 'https://images.justwatch.com' + path.replace('{profile}', size).replace('{format}', 'webp')


def _open(path):
    uri = 'file:' + quote(str(Path(path).resolve()), safe='/') + '?mode=ro'
    db = sqlite3.connect(uri, uri=True)
    db.row_factory = sqlite3.Row
    return db


def providers(path):
    with _open(path) as db:
        return [{'code': r['platform_id'], 'name': r['platform_name']}
                for r in db.execute('SELECT platform_id, platform_name FROM platforms ORDER BY platform_id')]


def build_records(path):
    with _open(path) as db:
        names = {r['platform_id']: r['platform_name'] for r in db.execute('SELECT * FROM platforms')}
        franchises = {r['franchise_id']: r['name'] for r in db.execute('SELECT * FROM franchises')}
        seasons = {}
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='show_seasons'").fetchone():
            import json
            seasons = {r['medusa_id']: json.loads(r['episodes']) for r in db.execute('SELECT * FROM show_seasons')}
        def children(sql, mid):
            return [dict(r) for r in db.execute(sql, (mid,))]
        records = {}
        for table, kind in (('titles', 'movie'), ('shows', 'show')):
            for row in db.execute(f'SELECT * FROM "{table}"'):
                row = dict(row)
                mid = row['medusa_id']
                tid = local_id(mid)
                title = (row.get('title') or '').strip()
                if tid is None or not title:
                    continue
                genres = [g.strip() for g in (row.get('genres') or '').split(',') if g.strip()]
                # One entry per provider: its best offer (streaming before rent or buy), with a working https link.
                best = {}
                # Same type: an offer of the brand itself (one provider) wins over a channel sold in a store.
                offers = sorted(children('SELECT * FROM offers WHERE medusa_id=? ORDER BY justwatch_tag, type, link', mid),
                                key=lambda o: len(providers_of(o.get('platform_ids'))))
                for o in offers:
                    kind_ = (o.get('type') or '').lower()
                    link = o.get('link') or ''
                    if kind_ not in TYPE_RANK or not link.startswith('https://') or o.get('link_status') == 'broken':
                        continue
                    for pid in providers_of(o.get('platform_ids')):
                        if pid in names and (pid not in best or TYPE_RANK[kind_] < TYPE_RANK[best[pid]['type']]):
                            best[pid] = {'code': pid, 'pkg': pid, 'name': names[pid], 'type': kind_, 'url': link}
                watch = sorted(best.values(), key=lambda w: (TYPE_RANK[w['type']], w['code']))
                streaming = [w for w in watch if w['type'] in STREAMING]
                trailers = sorted(children('SELECT * FROM trailers WHERE medusa_id=?', mid), key=lambda t: t.get('position') or 0)
                trailer = next((t for t in trailers if t.get('include') == 'yes' and t.get('status') == 'active' and t.get('youtube_id')), None)
                poster = next(iter(children('SELECT poster_url FROM posters WHERE medusa_id=?', mid)), {}).get('poster_url')
                backdrop = next(iter(children('SELECT backdrop_url FROM backdrops WHERE medusa_id=? ORDER BY position', mid)), {}).get('backdrop_url')
                tmdb = row.get('tmdb_id')
                records[mid] = {
                    'id': tid, 'pipeline_id': mid, 'title': title, 'kind': kind,
                    'year': row.get('year'), 'runtime': row.get('runtime'), 'platform': row.get('main_platform_id'),
                    'seasons': [int(n) for n in seasons.get(mid, [])],
                    'imdb_id': row.get('imdb_id'), 'tmdb_id': int(tmdb) if str(tmdb or '').isdigit() else None,
                    'original_title': row.get('original_title'), 'overview': row.get('summary'), 'tagline': row.get('tagline'),
                    'imdb_rating': row.get('imdb_score'), 'imdb_votes': row.get('imdb_votes'), 'tmdb_rating': row.get('tmdb_score'),
                    'rt_score': row.get('rotten_tomatoes'), 'genres': genres, 'horror': 'Horror' in genres,
                    'franchise': franchises.get(row.get('franchise_id')),
                    'poster': image_url(poster, 's718'), 'backdrop': image_url(backdrop, 's1920'),
                    'trailer_key': trailer['youtube_id'] if trailer else None,
                    'watch': watch, 'avail': bool(watch),
                    'services': [w['code'] for w in streaming],
                    'service_names': [w['name'] for w in streaming],
                    'rent_buy': [w['code'] for w in watch if w['type'] not in STREAMING],
                    # Set by stamp_first_seen: when the title first appeared. updated_at changes on every refetch.
                    'watch_page': row.get('page_link'), 'published_at': None,
                    'score': score(row),
                }
        return records


def build_meta(path, records, today=None):
    """Everything the TV used to work out from the whole catalogue: providers, horror walls by year, tag counts."""
    year = (today or datetime.date.today()).year
    lists = []
    for y in range(year, year - 6, -1):
        ids = [r['id'] for r in sorted(records.values(), key=lambda r: -(r['score'] if r['score'] is not None else -1.0))
               if r['year'] == y and r['horror']]
        if ids:
            lists.append({'id': y, 'name': f'Horror {y}', 'kind': 'year', 'year': y, 'genre': 'Horror', 'items': ids})
    def counts(key):
        out = {}
        for r in records.values():
            for name in ([r['franchise']] if key == 'franchise' else r['genres']):
                if name:
                    out[name] = out.get(name, 0) + 1
        return [{'kind': key, 'name': n, 'count': out[n]} for n in sorted(out)]
    plist = []
    for i, p in enumerate(providers(path)):
        kinds = [w['type'] for r in records.values() for w in r['watch'] if w['code'] == p['code'] and w['type'] in STREAMING]
        plist.append({**p, 'free': bool(kinds) and all(k in ('free', 'ads') for k in kinds), 'sort': i})
    return {'providers': plist, 'lists': lists, 'tags': counts('franchise') + counts('genre')}


def stamp_first_seen(state, records):
    """Sets each record's published_at to the day it was first published (kept in the publisher's state DB), so
    refetching a title never changes it. Titles already published before this table existed take today."""
    import datetime as _dt
    state.execute('CREATE TABLE IF NOT EXISTS title_first_seen (id TEXT PRIMARY KEY, first_seen TEXT NOT NULL)')
    known = dict(state.execute('SELECT id, first_seen FROM title_first_seen'))
    now = _dt.datetime.now(_dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    new = [(k, now) for k in records if k not in known]
    if new:
        with state:
            state.executemany('INSERT OR IGNORE INTO title_first_seen VALUES (?,?)', new)
        known.update(new)
    for k, r in records.items():
        r['published_at'] = known[k]
