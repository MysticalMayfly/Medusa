"""Watch links: for every title, the page on each Indian streaming service where it can be watched.

Source: JustWatch (the same data TMDB shows as "Where to watch"). Each title is searched by name and only kept when
JustWatch's entry has the same TMDB id (or IMDb id), so a link is never attached to a different film with a similar name.
Stored in titles.watch as a JSON list of {code, name, type, url}: code is the services table code when the service
is one of yours (NF, JH, PV...), type is flatrate, free, ads, rent or buy.

Usage: python3 -m app.watchlinks [--limit N] [--all]
Safe to rerun: titles checked in the last 7 days are skipped unless --all.
"""
import argparse, json, time, urllib.request
from datetime import datetime, timedelta, timezone

from . import db

URL = 'https://apis.justwatch.com/graphql'
Q = """query S($country: Country!, $language: Language!, $first: Int!, $filter: TitleFilter) {
  popularTitles(country: $country, first: $first, filter: $filter) { edges { node { objectType
    content(country: $country, language: $language) { title originalReleaseYear externalIds { imdbId tmdbId } }
    offers(country: $country, platform: WEB) { monetizationType standardWebURL package { clearName technicalName } } } } } }"""
# JustWatch package -> your services table code
CODE = {'netflix': 'NF', 'netflixbasicwithads': 'NF', 'hotstar': 'JH', 'jiohotstar': 'JH', 'amazonprime': 'PV', 'amazonprimevideo': 'PV',
        'primevideo': 'PV', 'amazonprimevideowithads': 'PV', 'sonyliv': 'SL', 'appletvplus': 'AP', 'appletv': 'AP', 'zee5': 'Z5',
        'lionsgateplay': 'LP', 'netflixkids': 'NF', 'amazonimdbtv': 'PV', 'mubi': 'MU',}
SKIP = {'plex', 'plexplayer', 'foundtv', 'bloodstream'}
TYPES = {'FLATRATE': 'flatrate', 'FREE': 'free', 'ADS': 'ads', 'RENT': 'rent', 'BUY': 'buy'}
log = lambda *a: print(datetime.now().strftime('%H:%M:%S'), *a, flush=True)


def search(title, year=None):
    body = {'query': Q, 'variables': {'country': 'IN', 'language': 'en', 'first': 8, 'filter': {'searchQuery': title}}}
    req = urllib.request.Request(URL, data=json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json', 'User-Agent': 'Mozilla/5.0 (Macintosh) Medusa/1.0'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return [e['node'] for e in json.loads(r.read())['data']['popularTitles']['edges']]


def offers_for(node):
    out, seen = [], set()
    for o in node.get('offers') or []:
        pkg = o.get('package') or {}
        tech, name = pkg.get('technicalName') or '', pkg.get('clearName') or ''
        if tech in SKIP or name.lower() in ('plex', 'found tv', 'bloodstream'):   # small indie services: not tracked
            continue
        if 'channel' in name.lower():   # "X Amazon Channel" add-ons duplicate the service's own page
            continue
        kind = TYPES.get(o.get('monetizationType'))
        url = o.get('standardWebURL')
        if not kind or not url or (tech, kind) in seen:
            continue
        seen.add((tech, kind))
        out.append({'code': CODE.get(tech), 'pkg': tech, 'name': name, 'type': kind, 'url': url})
    order = {'flatrate': 0, 'free': 1, 'ads': 2, 'rent': 3, 'buy': 4}
    return sorted(out, key=lambda x: order[x['type']])


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--limit', type=int); ap.add_argument('--all', action='store_true')
    a = ap.parse_args()
    c = db.connect()
    with db.write_lock:
        db.migrate(c); c.commit()
    week = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    rows = c.execute("SELECT id, title, tmdb_title, years, tmdb_id, tmdb_type, imdb_id FROM titles WHERE placeholder=0 AND tmdb_id IS NOT NULL"
                     + ('' if a.all else ' AND (watch_synced_at IS NULL OR watch_synced_at < ?)') + ' ORDER BY id',
                     () if a.all else (week,)).fetchall()[:a.limit]
    log(f'Watch links: checking {len(rows)} titles on JustWatch (India)')
    found = linked = 0
    unknown = {}
    for i, r in enumerate(rows):
        node = None
        for name in dict.fromkeys(filter(None, [r['tmdb_title'], r['title']])):
            try:
                nodes = search(name)
            except Exception as e:
                log('JustWatch busy, waiting:', e); time.sleep(30)
                try: nodes = search(name)
                except Exception: nodes = []
            want_type = 'SHOW' if r['tmdb_type'] == 'tv' else 'MOVIE'
            for n in nodes:
                ids = (n.get('content') or {}).get('externalIds') or {}
                if n.get('objectType') == want_type and (str(ids.get('tmdbId') or '') == str(r['tmdb_id']) or (r['imdb_id'] and ids.get('imdbId') == r['imdb_id'])):
                    node = n; break
            if node: break
            time.sleep(0.4)
        offers = offers_for(node) if node else []
        for o in offers:
            if not o['code']: unknown[o['pkg']] = o['name']
        with db.write_lock:
            c.execute('UPDATE titles SET watch=?, watch_synced_at=? WHERE id=?', (json.dumps(offers) if node else None, db.now(), r['id']))
            c.commit()
        found += bool(node); linked += bool(offers)
        if i % 100 == 0:
            log(f'Watch links: {i}/{len(rows)}, {found} found on JustWatch, {linked} with a place to watch')
        time.sleep(0.6)
    with db.write_lock:
        c.execute('UPDATE titles SET updated_at=? WHERE id=(SELECT MAX(id) FROM titles)', (db.now(),)); c.commit()
    log(f'Watch links: {found} of {len(rows)} found on JustWatch, {linked} streamable or rentable in India')
    log('Services not among yours:', json.dumps(unknown))


if __name__ == '__main__':
    main()
