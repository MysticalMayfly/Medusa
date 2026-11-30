"""Ratings and trailers for every title.

- IMDb rating and votes: IMDb's free daily dataset (title.ratings.tsv.gz), matched on imdb_id.
- Rotten Tomatoes Tomatometer: the film's RT page, found through Wikidata (property P1258),
  then read from the page's own score block. Replaces older hand-entered scores when found.
- Trailer: TMDB's videos list (official YouTube trailer first).

Usage: python3 -m app.ratings [--only imdb,rt,trailers] [--limit N]
Safe to rerun; RT pages and trailers are skipped when checked in the last 7 days.
"""
import argparse, gzip, io, json, re, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

from . import apis, db

UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36'
log = lambda *a: print(datetime.now().strftime('%H:%M:%S'), *a, flush=True)


def get(url, headers=None, timeout=40):
    req = urllib.request.Request(url, headers={'User-Agent': UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def imdb(c):
    log('IMDb: downloading ratings dataset')
    raw = gzip.decompress(get('https://datasets.imdbws.com/title.ratings.tsv.gz', timeout=120)).decode()
    want = {r['imdb_id']: r['id'] for r in c.execute("SELECT id, imdb_id FROM titles WHERE imdb_id LIKE 'tt%'")}
    n = 0
    for line in raw.splitlines()[1:]:
        tid, rating, votes = line.split('\t')
        if tid in want:
            with db.write_lock:
                c.execute('UPDATE titles SET imdb_rating=?, imdb_votes=? WHERE id=?', (float(rating), int(votes), want[tid]))
            n += 1
    c.commit()
    log(f'IMDb: {n} of {len(want)} titles with an IMDb id have a rating')


def wikidata_rt(c):
    rows = c.execute("SELECT id, imdb_id FROM titles WHERE imdb_id LIKE 'tt%' AND rt_url IS NULL").fetchall()
    log(f'Wikidata: looking up Rotten Tomatoes pages for {len(rows)} titles')
    found = 0
    for i in range(0, len(rows), 300):
        chunk = rows[i:i + 300]
        q = 'SELECT ?imdb ?rt WHERE { VALUES ?imdb {%s} ?i wdt:P345 ?imdb. ?i wdt:P1258 ?rt }' % ' '.join(f'"{r["imdb_id"]}"' for r in chunk)
        for attempt in range(6):
            try:
                data = json.loads(get('https://query.wikidata.org/sparql?' + urllib.parse.urlencode({'query': q}),
                                      {'Accept': 'application/sparql-results+json', 'User-Agent': 'medusa-ratings/1.0 (personal use)'}))
                break
            except Exception as e:
                log('Wikidata busy, waiting a minute:', e); time.sleep(65)
        else:
            continue
        by = {r['imdb_id']: r['id'] for r in chunk}
        with db.write_lock:
            for b in data['results']['bindings']:
                rt = b['rt']['value'].strip('/')
                if rt.startswith(('m/', 'tv/')):
                    c.execute('UPDATE titles SET rt_url=? WHERE id=? AND rt_url IS NULL', (rt, by[b['imdb']['value']]))
                    found += 1
        c.commit()
        log(f'Wikidata: {min(i + 300, len(rows))}/{len(rows)} looked up, {found} pages so far')
        time.sleep(62)
    log(f'Wikidata: {found} Rotten Tomatoes pages found')


def slug(t):
    t = t.lower().replace('&', 'and')
    t = re.sub(r"['’.]", '', t)
    return re.sub(r'[^a-z0-9]+', '_', t).strip('_')


def guess_rt(c, limit=None):
    """For titles Wikidata doesn't know: try RT's usual addresses and keep one whose title and year match."""
    rows = c.execute("SELECT id, title, years, type FROM titles WHERE rt_url IS NULL AND rt_synced_at IS NULL AND placeholder=0 ORDER BY id").fetchall()[:limit]
    log(f'Rotten Tomatoes: guessing pages for {len(rows)} titles')
    hit = 0
    for r in rows:
        y = (r['years'] or '')[:4]
        base = ('tv/' if r['type'] == 'show' else 'm/') + slug(r['title'])
        url = None
        for cand in ([base + '_' + y] if y else []) + [base]:
            try:
                h = get('https://www.rottentomatoes.com/' + cand).decode('utf-8', 'replace')
            except Exception:
                time.sleep(0.8); continue
            m = re.search(r'"releaseYear":"?(\d{4})', h) or re.search(r'"dateCreated":"(\d{4})', h) or re.search(r'"startDate":"(\d{4})', h)
            ok_year = not y or not m or abs(int(m.group(1)) - int(y)) <= 1
            if ok_year:
                url = cand; break
            time.sleep(0.8)
        with db.write_lock:
            if url:
                c.execute('UPDATE titles SET rt_url=? WHERE id=?', (url, r['id'])); hit += 1
            else:
                c.execute('UPDATE titles SET rt_synced_at=? WHERE id=?', (db.now(), r['id']))
            c.commit()
        time.sleep(0.8)
    log(f'Rotten Tomatoes: guessed {hit} pages')


def rt_scores(c, limit=None):
    week = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    rows = c.execute('SELECT id, title, rt_url FROM titles WHERE rt_url IS NOT NULL AND (rt_synced_at IS NULL OR rt_synced_at < ?) ORDER BY id',
                     (week,)).fetchall()[:limit]
    log(f'Rotten Tomatoes: reading {len(rows)} pages')
    ok = miss = 0
    for i, r in enumerate(rows):
        score = None
        try:
            h = get('https://www.rottentomatoes.com/' + r['rt_url']).decode('utf-8', 'replace')
            m = re.search(r'"criticsScore":\{[^}]*?"scorePercent":"(\d+)%"', h) or re.search(r'"criticsScore":\{[^}]*?"score":"(\d+)"', h)
            score = int(m.group(1)) if m else None
        except urllib.error.HTTPError as e:
            if e.code == 429:
                log('Rotten Tomatoes: slowing down'); time.sleep(60); continue
        except Exception:
            pass
        with db.write_lock:
            if score is not None:
                c.execute('UPDATE titles SET rt_score=?, rt_synced_at=? WHERE id=?', (score, db.now(), r['id'])); ok += 1
            else:
                c.execute('UPDATE titles SET rt_synced_at=? WHERE id=?', (db.now(), r['id'])); miss += 1
            c.commit()
        if i % 50 == 0:
            log(f'Rotten Tomatoes: {i}/{len(rows)} ({ok} scores)')
        time.sleep(1.2)
    log(f'Rotten Tomatoes: {ok} scores, {miss} pages without a Tomatometer yet')


def trailers(c, limit=None):
    week = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    rows = c.execute('SELECT id, title, tmdb_id, tmdb_type FROM titles WHERE tmdb_id IS NOT NULL AND trailer_key IS NULL '
                     'AND (trailer_synced_at IS NULL OR trailer_synced_at < ?) ORDER BY id', (week,)).fetchall()[:limit]
    log(f'Trailers: checking {len(rows)} titles on TMDB')
    n = 0
    for r in rows:
        kind = 'tv' if r['tmdb_type'] == 'tv' else 'movie'
        key = None
        try:
            vids = apis.request('tmdb', f'/{kind}/{r["tmdb_id"]}/videos', purpose='trailer', title_id=r['id'],
                                params={'include_video_language': 'en,null'}).get('results', [])
            yt = [v for v in vids if v.get('site') == 'YouTube']
            rank = lambda v: ({'Trailer': 0, 'Teaser': 1}.get(v.get('type'), 2), not v.get('official'), v.get('published_at') or '')
            yt.sort(key=rank)
            if yt and yt[0].get('type') in ('Trailer', 'Teaser', 'Clip'):
                key = yt[0]['key']
        except Exception as e:
            log('Trailers:', r['title'], e)
        with db.write_lock:
            c.execute('UPDATE titles SET trailer_key=?, trailer_synced_at=? WHERE id=?', (key, db.now(), r['id']))
            c.commit()
        n += bool(key)
    log(f'Trailers: {n} of {len(rows)} titles have one')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', default='imdb,rt,trailers'); ap.add_argument('--limit', type=int)
    a = ap.parse_args()
    c = db.connect()
    with db.write_lock:
        db.migrate(c); c.commit()
    parts = a.only.split(',')
    if 'trailers' in parts: trailers(c, a.limit)
    if 'imdb' in parts: imdb(c)
    if 'rt' in parts: wikidata_rt(c); guess_rt(c, a.limit); rt_scores(c, a.limit)
    with db.write_lock:
        # The open app reloads when MAX(updated_at) changes, so nudge one row.
        c.execute('UPDATE titles SET updated_at=? WHERE id=(SELECT MAX(id) FROM titles)', (db.now(),))
        c.commit()
    log('Done')


if __name__ == '__main__':
    main()
