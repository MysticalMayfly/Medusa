"""Outbound HTTP for TMDB, TVmaze and Trakt.

Every request goes through `request()`, which checks the on/off switch in Settings,
paces calls per API, and writes one row to `api_calls` for the API monitor.
Keys are read from config/keys.env and are never logged or sent to the browser.
"""
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import db

KEYS_FILE = db.ROOT / 'config' / 'keys.env'
USER_AGENT = 'Medusa/1.0 (personal, localhost)'

API_INFO = {
    'tmdb': {
        'name': 'TMDB', 'site': 'https://www.themoviedb.org',
        'role': 'Matches titles, posters and backdrops, seasons and episodes, original network, India watch providers.',
        'key': 'TMDB_READ_TOKEN', 'base': 'https://api.themoviedb.org/3', 'min_gap': 0.06,
    },
    'tvmaze': {
        'name': 'TVmaze', 'site': 'https://www.tvmaze.com',
        'role': 'Next and previous episode air dates for the "Airing now" cards.',
        'key': None, 'base': 'https://api.tvmaze.com', 'min_gap': 0.55,   # 20 calls per 10 s limit
    },
    'trakt': {
        'name': 'Trakt', 'site': 'https://trakt.tv',
        'role': 'Trakt IDs and community ratings. Sign-in and watch-history sync come later.',
        'key': 'TRAKT_CLIENT_ID', 'base': 'https://api.trakt.tv', 'min_gap': 1.0,    # stays well under Trakt's firewall limit
    },
}


class ApiDisabled(Exception):
    pass


class ApiMissingKey(Exception):
    pass


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def read_keys():
    keys = {}
    try:
        for line in KEYS_FILE.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                keys[k.strip()] = v.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return keys


def key_for(api):
    name = API_INFO[api]['key']
    return read_keys().get(name, '') if name else None


def key_state(api):
    """'none-needed' | 'missing' | 'present' (the value itself never leaves the server)."""
    if API_INFO[api]['key'] is None:
        return 'none-needed'
    return 'present' if key_for(api) else 'missing'


_pace_lock = {api: threading.Lock() for api in API_INFO}
_last_call = {api: 0.0 for api in API_INFO}


def _pace(api):
    with _pace_lock[api]:
        wait = API_INFO[api]['min_gap'] - (time.monotonic() - _last_call[api])
        if wait > 0:
            time.sleep(wait)
        _last_call[api] = time.monotonic()


def _log(api, method, endpoint, status, ms, size, error, purpose, title_id):
    with db.write_lock:
        c = db.connect()
        c.execute('INSERT INTO api_calls(ts,api,method,endpoint,status,ms,bytes,error,purpose,title_id) VALUES(?,?,?,?,?,?,?,?,?,?)',
                  (db.now(), api, method, endpoint, status, ms, size, error, purpose, title_id))
        c.commit()


def request(api, url, *, purpose='', title_id=None, binary=False, params=None, retries=3, log_endpoint=None):
    """GET `url` (absolute, or a path under the API base). Returns parsed JSON, or bytes when binary=True."""
    if not db.api_enabled(api):
        raise ApiDisabled(f'{API_INFO[api]["name"]} is switched off in Settings')
    headers = {'User-Agent': USER_AGENT, 'Accept': 'application/json'}
    if api == 'tmdb' and not binary:
        token = key_for('tmdb')
        if not token:
            raise ApiMissingKey('TMDB token missing in config/keys.env')
        headers['Authorization'] = f'Bearer {token}'
    if api == 'trakt':
        cid = key_for('trakt')
        if not cid:
            raise ApiMissingKey('Trakt Client ID missing in config/keys.env')
        headers.update({'trakt-api-version': '2', 'trakt-api-key': cid, 'Content-Type': 'application/json'})
    if not url.startswith('http'):
        url = API_INFO[api]['base'] + url
    if params:
        url += ('&' if '?' in url else '?') + urllib.parse.urlencode(params)
    parsed = urllib.parse.urlsplit(url)
    endpoint = log_endpoint or (parsed.netloc + parsed.path + (('?' + parsed.query) if parsed.query else ''))

    attempt = 0
    while True:
        attempt += 1
        _pace(api)
        started = time.monotonic()
        status, size, error, retry_after = None, None, None, None
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=25) as resp:
                body = resp.read()
                status, size = resp.status, len(body)
            ms = int((time.monotonic() - started) * 1000)
            _log(api, 'GET', endpoint, status, ms, size, None, purpose, title_id)
            return body if binary else json.loads(body or b'null')
        except urllib.error.HTTPError as e:
            status = e.code
            try:
                retry_after = int(e.headers.get('Retry-After') or 0) or None
            except ValueError:
                retry_after = None
            try:
                error = e.read()[:300].decode('utf-8', 'replace')
            except Exception:
                error = str(e)
        except Exception as e:   # network down, timeout, bad JSON
            error = f'{type(e).__name__}: {e}'
        ms = int((time.monotonic() - started) * 1000)
        _log(api, 'GET', endpoint, status, ms, size, error, purpose, title_id)
        if status == 404:
            raise ApiError(404, 'Not found')
        if attempt <= retries and (status is None or status == 429 or status >= 500):
            # Rate limited: wait as long as the API asks (capped at 2 minutes), and hold back other calls too.
            wait = min(retry_after or 15 * attempt, 120) if status == 429 else 2 * attempt
            with _pace_lock[api]:
                _last_call[api] = time.monotonic() + wait
            time.sleep(wait)
            continue
        raise ApiError(status, error or f'HTTP {status}')


# ---------------------------------------------------------------- monitor queries

def monitor(window='24h', api=None, limit=200):
    """Aggregates for the Settings > API monitor charts."""
    c = db.connect()
    spans = {'1h': ('-1 hour', '%Y-%m-%dT%H:%M', 60), '24h': ('-1 day', '%Y-%m-%dT%H', 24), '7d': ('-7 days', '%Y-%m-%d', 7)}
    since_mod, fmt, buckets = spans.get(window, spans['24h'])
    since = c.execute("SELECT strftime('%Y-%m-%dT%H:%M:%SZ','now',?)", (since_mod,)).fetchone()[0]
    where, args = 'ts >= ?', [since]
    if api:
        where += ' AND api = ?'
        args.append(api)
    series = [dict(r) for r in c.execute(
        f"SELECT strftime('{fmt}', ts) AS bucket, api, COUNT(*) n, "
        f"SUM(CASE WHEN status BETWEEN 200 AND 399 THEN 0 ELSE 1 END) errors "
        f'FROM api_calls WHERE {where} GROUP BY bucket, api ORDER BY bucket', args)]
    per_api = {}
    for r in c.execute(f'SELECT api, COUNT(*) n, AVG(ms) avg_ms, MAX(ts) last_ts, SUM(bytes) bytes, '
                       f'SUM(CASE WHEN status BETWEEN 200 AND 399 THEN 1 ELSE 0 END) ok FROM api_calls WHERE {where} GROUP BY api', args):
        per_api[r['api']] = dict(r)
    for a in list(per_api):
        lat = [x[0] for x in c.execute(f'SELECT ms FROM api_calls WHERE {where} AND api=? AND ms IS NOT NULL ORDER BY ms', args + [a])]
        per_api[a]['p50'] = lat[len(lat) // 2] if lat else None
        per_api[a]['p95'] = lat[min(len(lat) - 1, int(len(lat) * 0.95))] if lat else None
    statuses = [dict(r) for r in c.execute(
        f"SELECT api, CASE WHEN status IS NULL THEN 'network' WHEN status < 300 THEN '2xx' WHEN status < 400 THEN '3xx' "
        f"WHEN status = 429 THEN '429' WHEN status < 500 THEN '4xx' ELSE '5xx' END AS cls, COUNT(*) n "
        f'FROM api_calls WHERE {where} GROUP BY api, cls', args)]
    purposes = [dict(r) for r in c.execute(
        f"SELECT api, COALESCE(NULLIF(purpose,''),'other') purpose, COUNT(*) n FROM api_calls WHERE {where} "
        f'GROUP BY api, purpose ORDER BY n DESC LIMIT 24', args)]
    recent = [dict(r) for r in c.execute(
        f'SELECT a.id, a.ts, a.api, a.method, a.endpoint, a.status, a.ms, a.bytes, a.error, a.purpose, a.title_id, t.title '
        f'FROM api_calls a LEFT JOIN titles t ON t.id=a.title_id WHERE {where.replace("ts", "a.ts").replace("api =", "a.api =")} '
        f'ORDER BY a.id DESC LIMIT ?', args + [limit])]
    total = c.execute('SELECT COUNT(*) FROM api_calls').fetchone()[0]
    return {'window': window, 'since': since, 'bucket_format': fmt, 'buckets': buckets, 'series': series,
            'per_api': per_api, 'statuses': statuses, 'purposes': purposes, 'recent': recent, 'total_logged': total}


def api_overview():
    c = db.connect()
    out = []
    for api, info in API_INFO.items():
        last = c.execute('SELECT ts, status, error FROM api_calls WHERE api=? ORDER BY id DESC LIMIT 1', (api,)).fetchone()
        day = c.execute("SELECT COUNT(*) n, SUM(CASE WHEN status BETWEEN 200 AND 399 THEN 1 ELSE 0 END) ok, AVG(ms) avg_ms "
                        "FROM api_calls WHERE api=? AND ts >= strftime('%Y-%m-%dT%H:%M:%SZ','now','-1 day')", (api,)).fetchone()
        enabled = db.api_enabled(api)
        ks = key_state(api)
        if not enabled:
            state = 'disabled'
        elif ks == 'missing':
            state = 'no-key'
        elif last and (last['status'] is None or last['status'] >= 400) and last['status'] != 404:
            state = 'error'
        else:
            state = 'connected'
        out.append({'api': api, 'name': info['name'], 'site': info['site'], 'role': info['role'], 'enabled': enabled,
                    'key_state': ks, 'key_name': info['key'], 'state': state,
                    'last_call': dict(last) if last else None,
                    'calls_24h': day['n'], 'ok_24h': day['ok'] or 0, 'avg_ms_24h': round(day['avg_ms']) if day['avg_ms'] else None})
    return out


def test_api(api):
    """One cheap call to prove the key and network work."""
    probe = {'tmdb': '/configuration', 'tvmaze': '/shows/1', 'trakt': '/movies/trending?limit=1'}[api]
    request(api, probe, purpose='connection test')
    return True
