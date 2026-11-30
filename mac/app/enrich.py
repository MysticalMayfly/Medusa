"""Background enrichment from TMDB, TVmaze and Trakt.

Rules (Prince's decisions):
- Blank fields may be filled from TMDB. Fields that already have a value are never overwritten:
  a difference becomes an open review ("diff") that Prince can accept or dismiss.
- Platforms are suggested (TMDB original network / production company) and confirmed by Prince.
- Titles that cannot be matched with confidence go to the review list with candidates.
"""
import json
import queue
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

from . import apis, db

IMG = 'https://image.tmdb.org/t/p/'
TMDB_WORKERS = 4
TV_REFRESH_HOURS = 12
TRAKT_REFRESH_DAYS = 7

state = {
    'running': False, 'phase': 'idle', 'done': 0, 'total': 0, 'current': None,
    'errors': 0, 'last_error': None, 'started_at': None, 'finished_at': None,
}
_jobs = queue.Queue()     # long sweeps (all titles, air dates)
_fast = queue.Queue()     # one title at a time (added, re-matched, picked in Review): never waits behind a sweep
FAST_KINDS = {'match', 'apply_match', 'tvmaze', 'trakt'}
_state_lock = threading.Lock()


def _set(**kw):
    with _state_lock:
        state.update(kw)


def snapshot():
    with _state_lock:
        s = dict(state)
    s['queued'] = _jobs.qsize() + _fast.qsize()
    return s


# ---------------------------------------------------------------- helpers

def _plain(title):
    """Titles that differ only by apostrophe or dash style count as the same."""
    return ' '.join((title or '').replace('’', "'").replace('‘', "'").replace('–', '-').replace('—', '-').split())


def _year(date):
    return int(date[:4]) if date and len(date) >= 4 and date[:4].isdigit() else None


def tmdb_years(d, kind):
    if kind == 'movie':
        y = _year(d.get('release_date'))
        return str(y) if y else None
    first = _year(d.get('first_air_date'))
    if not first:
        return None
    if d.get('status') in ('Returning Series', 'In Production', 'Planned', 'Pilot'):
        return f'{first}–Present'
    last = _year(d.get('last_air_date')) or first
    if d.get('number_of_seasons') == 1 or last == first:
        return str(first)   # single-season limited series use one year
    return f'{first}–{last}'


def tmdb_episodes(d):
    """Episodes per aired season. Seasons that have not started yet (TMDB lists announced ones) are left out."""
    today = time.strftime('%Y-%m-%d')
    return [s.get('episode_count') or 0 for s in sorted(d.get('seasons') or [], key=lambda s: s.get('season_number', 0))
            if (s.get('season_number') or 0) > 0 and (s.get('episode_count') or 0) > 0
            and s.get('air_date') and s['air_date'] <= today]


NETWORK_MAP = [  # (substring in TMDB network/company name, platform, HBO label)
    ('apple tv', 'apple', None), ('apple original', 'apple', None), ('apple studios', 'apple', None),
    ('netflix', 'netflix', None),
    ('prime video', 'prime', None), ('amazon', 'prime', None),
    ('hbo max', 'hbo', 'MAX'), ('max original', 'hbo', 'MAX'), ('hbo', 'hbo', 'HBO'),
    ('crunchyroll', 'crunchy', None),
    ('disney+', 'disney', None),
]


def _map_name(name):
    n = (name or '').lower()
    if n == 'max':
        return 'hbo', 'MAX'
    for key, plat, label in NETWORK_MAP:
        if key in n:
            return plat, label
    return None, None


def suggest_platform(d, kind):
    """Where did it premiere? Returns {'platform','label','reason'} or None (e.g. cinema-first films)."""
    if kind == 'tv':
        for net in d.get('networks') or []:
            plat, label = _map_name(net.get('name'))
            if plat:
                return {'platform': plat, 'label': label, 'reason': f'Original network on TMDB: {net["name"]}'}
        return None
    for comp in d.get('production_companies') or []:
        plat, label = _map_name(comp.get('name'))
        if plat:
            return {'platform': plat, 'label': label, 'reason': f'Produced by {comp["name"]} (TMDB)'}
    releases = (d.get('release_dates') or {}).get('results') or []
    theatrical = any(rd.get('type') in (2, 3) for r in releases for rd in r.get('release_dates') or [])
    if theatrical:
        return None
    flat = (((d.get('watch/providers') or {}).get('results') or {}).get('IN') or {}).get('flatrate') or []
    hits = {p for p, _ in (_map_name(x.get('provider_name')) for x in flat) if p}
    if len(hits) == 1:
        plat = hits.pop()
        return {'platform': plat, 'label': 'MAX' if plat == 'hbo' else None,
                'reason': 'Digital premiere; streaming in India only on this platform (JustWatch via TMDB)'}
    return None


def _open_review(c, tid, kind, field=None, mine=None, theirs=None, source='tmdb', other_id=None):
    """Adds a review unless the same one is already open or was dismissed before."""
    mine_s = json.dumps(mine) if not isinstance(mine, str) and mine is not None else mine
    theirs_s = json.dumps(theirs) if not isinstance(theirs, str) and theirs is not None else theirs
    exists = c.execute('SELECT id FROM reviews WHERE title_id IS ? AND kind=? AND field IS ? AND theirs IS ? AND other_id IS ? '
                       "AND status IN ('open','dismissed')", (tid, kind, field, theirs_s, other_id)).fetchone()
    if exists:
        return
    # A newer value for the same field replaces the older open one.
    c.execute("UPDATE reviews SET status='obsolete', resolved_at=? WHERE title_id IS ? AND kind=? AND field IS ? AND status='open' AND other_id IS ?",
              (db.now(), tid, kind, field, other_id))
    c.execute('INSERT INTO reviews(title_id,kind,field,mine,theirs,source,other_id,created_at) VALUES(?,?,?,?,?,?,?,?)',
              (tid, kind, field, mine_s, theirs_s, source, other_id, db.now()))


def _close_reviews(c, tid, kind, field):
    """TMDB now agrees (or has nothing to suggest): an open flag for this field is no longer true."""
    c.execute("UPDATE reviews SET status='obsolete', resolved_at=? WHERE title_id=? AND kind=? AND field IS ? AND status='open'",
              (db.now(), tid, kind, field))


def _store_image(tid, kind, path, size):
    if not path:
        return None
    data = apis.request('tmdb', IMG + size + path, purpose=f'{kind} image', title_id=tid, binary=True)
    mime = 'image/png' if path.lower().endswith('.png') else 'image/jpeg'
    with db.write_lock:
        c = db.connect()
        old = c.execute(f'SELECT {kind}_id FROM titles WHERE id=?', (tid,)).fetchone()
        iid = c.execute('INSERT INTO images(title_id,kind,mime,data,source_url,fetched_at) VALUES(?,?,?,?,?,?)',
                        (tid, kind, mime, data, IMG + size + path, db.now())).lastrowid
        c.execute(f'UPDATE titles SET {kind}_id=? WHERE id=?', (iid, tid))
        if old and old[0]:
            c.execute('DELETE FROM images WHERE id=?', (old[0],))
        c.commit()
    return iid


# ---------------------------------------------------------------- TMDB

def _candidates(results, kind_hint):
    out = []
    for r in results or []:
        mt = r.get('media_type') or kind_hint
        if mt not in ('movie', 'tv'):
            continue
        name = r.get('title') or r.get('name') or ''
        date = r.get('release_date') or r.get('first_air_date') or ''
        out.append({'tmdb_id': r['id'], 'tmdb_type': mt, 'title': name,
                    'original': r.get('original_title') or r.get('original_name') or '',
                    'year': _year(date), 'poster': r.get('poster_path'), 'popularity': r.get('popularity') or 0,
                    'votes': r.get('vote_count') or 0, 'overview': (r.get('overview') or '')[:220]})
    return out


def search_tmdb(query, kind=None, year=None, tid=None, purpose='search'):
    kind = {'show': 'tv', 'tv': 'tv', 'movie': 'movie'}.get(kind)
    if kind == 'movie':
        params = {'query': query, 'include_adult': 'false'}
        if year:
            params['primary_release_year'] = year
        res = apis.request('tmdb', '/search/movie', params=params, purpose=purpose, title_id=tid)
    elif kind == 'tv':
        params = {'query': query, 'include_adult': 'false'}
        if year:
            params['first_air_date_year'] = year
        res = apis.request('tmdb', '/search/tv', params=params, purpose=purpose, title_id=tid)
    else:
        res = apis.request('tmdb', '/search/multi', params={'query': query, 'include_adult': 'false'}, purpose=purpose, title_id=tid)
    return _candidates(res.get('results'), kind)


def _loose(norm):
    """'The Evil Dead' ~ 'Evil Dead', 'DumbMoney' ~ 'Dumb Money'."""
    n = norm[4:] if norm.startswith('the ') else norm
    return n.replace(' ', '')


def _words(norm):
    return set(norm.split()) - {'the', 'a', 'an', 'of', 'and'}


def _title_score(c, norm):
    """4 exact · 3 near (leading 'The', spacing, or most words shared) · 1 one title inside the other · 0 otherwise."""
    cn, co = db.normalise(c['title']), db.normalise(c['original'])
    if cn == norm or co == norm:
        return 4
    if _loose(cn) == _loose(norm) or _loose(co) == _loose(norm):
        return 3
    mine, theirs = _words(norm), _words(cn)
    if mine and theirs and len(mine & theirs) / len(mine | theirs) >= 0.6:
        return 3   # "Star Wars: Episode VII - The Force Awakens" ~ "Star Wars: The Force Awakens"
    if norm and (norm in cn or cn in norm):
        return 1
    return 0


def _score(c, norm, year):
    s = c['tscore'] = _title_score(c, norm)
    if year and c['year']:
        s += 3 if c['year'] == year else (1 if abs(c['year'] - year) == 1 else -2)
    return s


def _dominant(group, factor):
    """The one candidate in `group` that is clearly the known title (the only one, or `factor` x the votes of the next)."""
    if len(group) == 1:
        return group[0]
    g = sorted(group, key=lambda x: x['votes'], reverse=True)
    return g[0] if g[0]['votes'] >= factor * max(1, g[1]['votes']) else None


def _pick(cands, year):
    """Tries the strictest rule first; the first rule that has candidates decides (a clear winner, or review)."""
    if year:
        tiers = [
            [x for x in cands if x['tscore'] == 4 and x['year'] == year],                          # exact title, same year
            [x for x in cands if x['tscore'] == 3 and x['year'] == year],                          # near title, same year
            [x for x in cands if x['tscore'] == 4 and x['year'] and abs(x['year'] - year) == 1],   # festival vs release year
            [x for x in cands if x['tscore'] >= 1 and x['year'] == year and x['votes'] >= 50],     # "Birds of Prey" in a longer, known title
        ]
        factor = 5
    else:
        tiers = [[x for x in cands if x['tscore'] == 4], [x for x in cands if x['tscore'] == 3]]
        factor = 10   # no year to check, so the winner must be far better known
    for tier in tiers:
        if tier:
            return _dominant(tier, factor)
    return None


def match_title(tid):
    c = db.connect()
    row = c.execute('SELECT * FROM titles WHERE id=?', (tid,)).fetchone()
    if not row or row['placeholder']:
        return
    norm, year = row['norm'], db.first_year(row['years'])
    # Title relevance comes from the plain search; the year-filtered one catches remakes that share a name.
    cands = search_tmdb(row['title'], row['type'], None, tid, 'match title')
    if year:
        seen = {(x['tmdb_type'], x['tmdb_id']) for x in cands}
        cands += [x for x in search_tmdb(row['title'], row['type'], year, tid, 'match title (by year)')
                  if (x['tmdb_type'], x['tmdb_id']) not in seen]
    if not cands and row['type']:
        cands = search_tmdb(row['title'], None, None, tid, 'match title (any type)')
    for cnd in cands:
        cnd['score'] = _score(cnd, norm, year)
    cands.sort(key=lambda x: (x['score'], x['votes'], x['popularity']), reverse=True)
    pick = _pick(cands, year) if cands else None
    if pick:
        apply_match(tid, pick['tmdb_type'], pick['tmdb_id'])
        return
    with db.write_lock:
        c.execute('UPDATE titles SET match_status=?, match_candidates=?, tmdb_synced_at=? WHERE id=?',
                  ('review' if cands else 'none', json.dumps(cands[:8]), db.now(), tid))
        _open_review(c, tid, 'match', theirs=f'{len(cands[:8])} candidates')
        c.commit()


def apply_match(tid, tmdb_type, tmdb_id):
    """Fetches full TMDB details for a confirmed match and stores them (filling blanks, flagging differences)."""
    tmdb_type = 'tv' if tmdb_type in ('tv', 'show') else 'movie'
    append = 'external_ids,watch/providers' + (',release_dates' if tmdb_type == 'movie' else '')
    d = apis.request('tmdb', f'/{tmdb_type}/{int(tmdb_id)}', params={'append_to_response': append},
                     purpose='details', title_id=tid)
    c = db.connect()
    row = c.execute('SELECT * FROM titles WHERE id=?', (tid,)).fetchone()
    if not row:
        return
    kind = 'show' if tmdb_type == 'tv' else 'movie'
    t_title = d.get('title') or d.get('name')
    t_years = tmdb_years(d, tmdb_type)
    t_eps = tmdb_episodes(d) if tmdb_type == 'tv' else []
    prov = ((d.get('watch/providers') or {}).get('results') or {}).get('IN') or {}
    providers = {k: [p['provider_name'] for p in prov.get(k) or []] for k in ('flatrate', 'free', 'ads', 'rent', 'buy')}
    providers['link'] = prov.get('link')
    runtime = d.get('runtime') or ((d.get('episode_run_time') or [None])[0])
    suggestion = suggest_platform(d, tmdb_type)
    coll = d.get('belongs_to_collection')

    with db.write_lock:
        upd = {
            'match_status': 'matched', 'match_candidates': None, 'tmdb_id': d['id'], 'tmdb_type': tmdb_type,
            'imdb_id': (d.get('external_ids') or {}).get('imdb_id') or d.get('imdb_id'),
            'tmdb_title': t_title, 'overview': d.get('overview'), 'tagline': d.get('tagline'), 'runtime': runtime,
            'tmdb_rating': d.get('vote_average'), 'tmdb_genres': json.dumps([g['name'] for g in d.get('genres') or []]),
            'tmdb_status': d.get('status'),
            'networks': json.dumps([n['name'] for n in d.get('networks') or []]) if tmdb_type == 'tv' else None,
            'providers': json.dumps(providers), 'collection': json.dumps({'id': coll['id'], 'name': coll['name']}) if coll else None,
            'platform_suggestion': json.dumps(suggestion) if suggestion else None, 'tmdb_synced_at': db.now(),
        }
        # Fill blanks only.
        if not row['type']:
            upd['type'] = kind
        if not row['years'] and t_years:
            upd['years'] = t_years
        if kind == 'show' and json.loads(row['episodes'] or '[]') == [] and t_eps:
            upd['episodes'] = json.dumps(t_eps)
        c.execute(f'UPDATE titles SET {", ".join(k + "=?" for k in upd)} WHERE id=?', (*upd.values(), tid))
        c.execute("UPDATE reviews SET status='accepted', resolved_at=? WHERE title_id=? AND kind='match' AND status='open'", (db.now(), tid))

        # Flag differences on fields that already had a value; close old flags that no longer apply.
        mine_eps = json.loads(row['episodes'] or '[]')
        checks = [
            ('title', row['title'], t_title, bool(t_title) and _plain(t_title) != _plain(row['title'])),
            ('type', row['type'], kind, bool(row['type']) and row['type'] != kind),
            ('years', row['years'], t_years, bool(row['years'] and t_years) and row['years'] != t_years),
            ('episodes', mine_eps, t_eps, kind == 'show' and bool(mine_eps and t_eps) and mine_eps != t_eps),
        ]
        for field, mine, theirs, differs in checks:
            if differs:
                _open_review(c, tid, 'diff', field, mine, theirs)
            else:
                _close_reviews(c, tid, 'diff', field)
        if suggestion and not row['platform']:
            _open_review(c, tid, 'platform', 'platform', None, suggestion)
        elif suggestion and row['platform'] != suggestion['platform']:
            _open_review(c, tid, 'platform', 'platform', {'platform': row['platform'], 'label': row['label']}, suggestion)
        else:
            _close_reviews(c, tid, 'platform', 'platform')
        has_fr = c.execute("SELECT 1 FROM title_tags tt JOIN tags t ON t.id=tt.tag_id WHERE tt.title_id=? AND t.kind='franchise'", (tid,)).fetchone()
        if coll and not has_fr:
            name = coll['name'].replace(' Collection', '').strip()
            _open_review(c, tid, 'franchise', 'franchise', None, name)
        for other in c.execute('SELECT id FROM titles WHERE tmdb_type=? AND tmdb_id=? AND id<>?', (tmdb_type, d['id'], tid)):
            a, b = sorted((tid, other['id']))
            _open_review(c, a, 'duplicate', None, None, None, other_id=b)
        c.commit()

    _store_image(tid, 'poster', d.get('poster_path'), 'w500')
    _store_image(tid, 'backdrop', d.get('backdrop_path'), 'w1280')


def preview_tmdb(tmdb_type, tmdb_id):
    """Details for the Add title panel, before anything is saved."""
    tmdb_type = 'tv' if tmdb_type in ('tv', 'show') else 'movie'
    append = 'external_ids,watch/providers' + (',release_dates' if tmdb_type == 'movie' else '')
    d = apis.request('tmdb', f'/{tmdb_type}/{int(tmdb_id)}', params={'append_to_response': append}, purpose='add-title preview')
    coll = d.get('belongs_to_collection')
    return {
        'tmdb_type': tmdb_type, 'tmdb_id': d['id'], 'title': d.get('title') or d.get('name'),
        'type': 'show' if tmdb_type == 'tv' else 'movie', 'years': tmdb_years(d, tmdb_type),
        'episodes': tmdb_episodes(d) if tmdb_type == 'tv' else [], 'overview': d.get('overview'),
        'poster': d.get('poster_path'), 'backdrop': d.get('backdrop_path'),
        'genres': [g['name'] for g in d.get('genres') or []],
        'suggestion': suggest_platform(d, tmdb_type),
        'collection': coll['name'].replace(' Collection', '').strip() if coll else None,
    }


# ---------------------------------------------------------------- TVmaze

def tvmaze_sync(tid):
    c = db.connect()
    row = c.execute('SELECT id, title, imdb_id, tvmaze_id, type FROM titles WHERE id=?', (tid,)).fetchone()
    if not row or row['type'] != 'show':
        return
    sid = row['tvmaze_id']
    if not sid:
        show = None
        if row['imdb_id']:
            try:
                show = apis.request('tvmaze', '/lookup/shows', params={'imdb': row['imdb_id']}, purpose='lookup by IMDb id', title_id=tid)
            except apis.ApiError as e:
                if e.status != 404:
                    raise
        if not show:
            try:
                show = apis.request('tvmaze', '/singlesearch/shows', params={'q': row['title']}, purpose='lookup by name', title_id=tid)
            except apis.ApiError as e:
                if e.status != 404:
                    raise
        if not show:
            with db.write_lock:
                c.execute('UPDATE titles SET tvmaze_synced_at=? WHERE id=?', (db.now(), tid))
                c.commit()
            return
        sid = show['id']
    s = apis.request('tvmaze', f'/shows/{sid}', params={'embed[]': 'nextepisode'}, purpose='next episode', title_id=tid)
    emb = s.get('_embedded') or {}
    nxt = emb.get('nextepisode')
    prev = None
    prev_link = ((s.get('_links') or {}).get('previousepisode') or {}).get('href')
    if prev_link:
        prev = apis.request('tvmaze', prev_link.replace('http://', 'https://'), purpose='previous episode', title_id=tid)

    def ep(e):
        return {'season': e.get('season'), 'number': e.get('number'), 'name': e.get('name'),
                'airdate': e.get('airdate'), 'airstamp': e.get('airstamp'), 'type': e.get('type')} if e else None
    with db.write_lock:
        c.execute('UPDATE titles SET tvmaze_id=?, next_ep=?, prev_ep=?, tvmaze_synced_at=? WHERE id=?',
                  (sid, json.dumps(ep(nxt)) if nxt else None, json.dumps(ep(prev)) if prev else None, db.now(), tid))
        c.commit()


# ---------------------------------------------------------------- Trakt

def trakt_sync(tid):
    c = db.connect()
    row = c.execute('SELECT id, tmdb_id, tmdb_type, trakt_slug FROM titles WHERE id=?', (tid,)).fetchone()
    if not row or not row['tmdb_id']:
        return
    ttype = 'show' if row['tmdb_type'] == 'tv' else 'movie'
    slug, tr_id = row['trakt_slug'], None
    if not slug:
        res = apis.request('trakt', f'/search/tmdb/{row["tmdb_id"]}', params={'type': ttype}, purpose='find Trakt id', title_id=tid)
        hit = next((r for r in res or [] if r.get('type') == ttype), None)
        if not hit:
            with db.write_lock:
                c.execute('UPDATE titles SET trakt_synced_at=? WHERE id=?', (db.now(), tid))
                c.commit()
            return
        ids = hit[ttype]['ids']
        slug, tr_id = ids.get('slug'), ids.get('trakt')
    r = apis.request('trakt', f'/{ttype}s/{slug}/ratings', purpose='ratings', title_id=tid)
    with db.write_lock:
        c.execute('UPDATE titles SET trakt_slug=?, trakt_id=COALESCE(?,trakt_id), trakt_rating=?, trakt_votes=?, trakt_synced_at=? WHERE id=?',
                  (slug, tr_id, r.get('rating'), r.get('votes'), db.now(), tid))
        c.commit()


# ---------------------------------------------------------------- placeholders (e.g. "Bond movies")

def search_collections(query):
    res = apis.request('tmdb', '/search/collection', params={'query': query}, purpose='search film series')
    return [{'id': r['id'], 'name': r['name'], 'poster': r.get('poster_path')} for r in res.get('results') or []]


def expand_collection(placeholder_id, collection_id):
    """Replaces a placeholder row with every film in a TMDB collection, tagged as one franchise."""
    col = apis.request('tmdb', f'/collection/{int(collection_id)}', purpose='expand film series', title_id=placeholder_id)
    name = col['name'].replace(' Collection', '').strip()
    c = db.connect()
    ph = c.execute('SELECT * FROM titles WHERE id=?', (placeholder_id,)).fetchone()
    tags = db.tags_for(c, {placeholder_id}).get(placeholder_id, {'franchise': [], 'genre': [], 'studio': []})
    tags = {k: list(v) for k, v in tags.items()}
    if name not in tags['franchise']:
        tags['franchise'].append(name)
    added = []
    with db.write_lock:
        for part in sorted(col.get('parts') or [], key=lambda p: p.get('release_date') or '9999'):
            y = _year(part.get('release_date'))
            if not y:
                continue   # unreleased or undated parts are skipped
            item = {'title': part.get('title'), 'type': 'movie', 'years': str(y), 'franchises': tags['franchise'],
                    'genres': tags['genre'], 'studios': tags['studio'], 'watched': False,
                    'source': (ph['source'] if ph else 'TMDB') + f' › {name}'}
            new_id = db.merge_seed_item(c, item)
            c.execute('UPDATE titles SET tmdb_id=COALESCE(tmdb_id,?), tmdb_type=COALESCE(tmdb_type,?) WHERE id=?', (part['id'], 'movie', new_id))
            added.append((new_id, part['id']))
        c.execute('DELETE FROM titles WHERE id=?', (placeholder_id,))
        c.commit()
    for new_id, pid in added:
        enqueue('apply_match', new_id, 'movie', pid)
    return len(added)


# ---------------------------------------------------------------- worker

def enqueue(kind, *args):
    (_fast if kind in FAST_KINDS else _jobs).put((kind, args))


def queue_full_refresh():
    enqueue('all', True)


def _run_job(kind, args):
    if kind == 'match':
        match_title(*args)
        _follow_up(args[0])
    elif kind == 'apply_match':
        tid, ttype, tmdb_id = args
        apply_match(tid, ttype, tmdb_id)
        _follow_up(tid)
    elif kind == 'tvmaze':
        tvmaze_sync(*args)
    elif kind == 'trakt':
        trakt_sync(*args)
    elif kind == 'all':
        _sweep(force=args[0] if args else False)
    elif kind == 'airing':
        _sweep_tvmaze(force=True)


def _follow_up(tid):
    row = db.connect().execute("SELECT match_status FROM titles WHERE id=?", (tid,)).fetchone()
    if row and row['match_status'] == 'matched':
        _safe(tvmaze_sync, tid)
        _safe(trakt_sync, tid)


def _safe(fn, *a):
    try:
        fn(*a)
        return True
    except (apis.ApiDisabled, apis.ApiMissingKey) as e:
        _set(last_error=str(e))
        return False
    except Exception as e:
        _set(errors=state['errors'] + 1, last_error=f'{type(e).__name__}: {e}')
        traceback.print_exc()
        return True


def _sweep(force=False):
    c = db.connect()
    _set(phase='TMDB: matching titles and fetching cover art', done=0)
    # Normal runs only handle new titles. A forced refresh also re-reads matched titles and retries
    # the ones TMDB could not find. Titles waiting for Prince to pick a match are left alone.
    statuses = ('pending', 'matched', 'none') if force else ('pending',)
    rows = c.execute(f"SELECT id FROM titles WHERE placeholder=0 AND match_status IN ({','.join('?' * len(statuses))}) ORDER BY id",
                     statuses).fetchall()
    _set(total=len(rows), done=0)
    counter = {'done': 0}
    lock = threading.Lock()

    def one(tid):
        if not db.api_enabled('tmdb'):
            return
        row = db.connect().execute('SELECT title, tmdb_type, tmdb_id, match_status FROM titles WHERE id=?', (tid,)).fetchone()
        if row:
            _set(current=row['title'])
            if row['tmdb_id'] and row['match_status'] in ('pending', 'matched'):
                _safe(apply_match, tid, row['tmdb_type'], row['tmdb_id'])
            else:
                _safe(match_title, tid)
        with lock:
            counter['done'] += 1
            _set(done=counter['done'])

    # Four titles at a time; apis.request still paces every call to stay under TMDB's rate limit.
    with ThreadPoolExecutor(max_workers=TMDB_WORKERS, thread_name_prefix='tmdb') as pool:
        list(pool.map(one, [r[0] for r in rows]))
    _sweep_tvmaze(force)
    _sweep_trakt(force)


def _sweep_tvmaze(force=False):
    c = db.connect()
    cutoff = f'-{TV_REFRESH_HOURS} hours'
    sql = ("SELECT id, title FROM titles WHERE type='show' AND match_status='matched' AND "
           "(tvmaze_synced_at IS NULL OR ? OR (tvmaze_synced_at < strftime('%Y-%m-%dT%H:%M:%SZ','now',?) "
           "AND (tmdb_status IS NULL OR tmdb_status NOT IN ('Ended','Canceled') OR next_ep IS NOT NULL))) ORDER BY id")
    rows = c.execute(sql, (1 if force else 0, cutoff)).fetchall()
    _set(phase='TVmaze: checking air dates', total=len(rows), done=0)
    for i, r in enumerate(rows):
        if not db.api_enabled('tvmaze'):
            break
        _set(current=r['title'], done=i)
        _safe(tvmaze_sync, r['id'])


def _sweep_trakt(force=False):
    c = db.connect()
    sql = ("SELECT id, title FROM titles WHERE match_status='matched' AND tmdb_id IS NOT NULL AND "
           "(trakt_synced_at IS NULL OR ? OR trakt_synced_at < strftime('%Y-%m-%dT%H:%M:%SZ','now',?)) ORDER BY id")
    rows = c.execute(sql, (1 if force else 0, f'-{TRAKT_REFRESH_DAYS} days')).fetchall()
    _set(phase='Trakt: IDs and ratings', total=len(rows), done=0)
    for i, r in enumerate(rows):
        if not db.api_enabled('trakt'):
            break
        _set(current=r['title'], done=i)
        _safe(trakt_sync, r['id'])


def _loop():
    db.connect()
    enqueue('all', False)   # first-run enrichment, then only what is new or stale
    last_periodic = time.monotonic()
    while True:
        try:
            kind, args = _jobs.get(timeout=60)
        except queue.Empty:
            if time.monotonic() - last_periodic > 3600:
                last_periodic = time.monotonic()
                enqueue('all', False)
            continue
        _set(running=True, started_at=db.now(), phase=kind, current=None)
        _safe(_run_job, kind, args)
        if _jobs.empty():
            _set(running=False, phase='idle', current=None, done=0, total=0, finished_at=db.now())


def _fast_loop():
    db.connect()
    while True:
        kind, args = _fast.get()
        _safe(_run_job, kind, args)


def start():
    threading.Thread(target=_fast_loop, name='enrich-fast', daemon=True).start()
    t = threading.Thread(target=_loop, name='enrich', daemon=True)
    t.start()
    return t
