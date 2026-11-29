#!/usr/bin/env python3
"""Medusa's own backend, run on Prince's Mac. Replaces Supabase for the TV app.

It answers the same paths the app already calls, so the app only needs a new base URL:
  GET  /rest/v1/app_titles | services | platforms                 catalogue (public, read only)
  GET  /rest/v1/account_profile_links | profiles | profile_titles  the signed-in account's own rows
  POST /rest/v1/account_profile_links | profile_events             link an account, record changes
  POST /auth/v1/token?grant_type=id_token | refresh_token | pkce    Google sign-in and sessions
  GET  /auth/v1/authorize, /auth/v1/callback                       Google web sign-in for the QR flow
  POST /functions/v1/tv-pair/start | poll, GET /functions/v1/tv-pair/<id>   QR phone sign-in

Google checks every sign-in (Google Cloud project "Medusa TV"); this server then gives the TV its own
short session (1 hour) and a refresh token. One SQLite file holds everything. Standard library only.

    python3 server/medusa_api.py serve            # start (launchd runs this at login, see docs/self-hosting.md)
    python3 server/medusa_api.py import DIR       # load a Supabase export (scripts/migrate/export_supabase.py)
    python3 server/medusa_api.py backup           # copy the database to ~/Desktop/Medusa/backups
    python3 server/medusa_api.py status           # row counts

Settings: ~/Library/Application Support/Medusa/medusa-api.env (see server/medusa-api.env.example).
"""
import base64
import gzip
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOME = os.path.expanduser(os.environ.get('MEDUSA_API_HOME', '~/Library/Application Support/Medusa'))
ENV_FILE = os.path.join(HOME, 'medusa-api.env')
DB_FILE = os.environ.get('MEDUSA_API_DB') or os.path.join(HOME, 'medusa-api.db')
SECRET_FILE = os.path.join(HOME, 'session-secret')

ACCESS_SECONDS = 3600
REFRESH_SECONDS = 180 * 86400          # the Mac may be off for weeks; a TV keeps its session that long
REFRESH_GRACE = 600                     # a rotated refresh token still works briefly (lost replies)
PAIR_SECONDS = 300
CODE_SECONDS = 300
STATE_SECONDS = 600
PAGE_MAX = 1000
ID_PATTERN = re.compile(r'^[A-Za-z0-9_-]{32}$')
SECRET_PATTERN = re.compile(r'^[A-Za-z0-9_-]{43}$')
UUID_PATTERN = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')
EVENT_KINDS = ('profile', 'delete_profile', 'watched', 'interested', 'progress')

SCHEMA = '''
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS services (code TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS platforms (slug TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS titles (id INTEGER PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, google_sub TEXT UNIQUE, email TEXT, name TEXT, picture TEXT,
  created_at TEXT NOT NULL, last_sign_in_at TEXT);
CREATE TABLE IF NOT EXISTS refresh_tokens (
  hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at INTEGER NOT NULL, replaced_at INTEGER);
CREATE TABLE IF NOT EXISTS oauth_states (state TEXT PRIMARY KEY, redirect_to TEXT NOT NULL,
  challenge TEXT NOT NULL, expires_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS auth_codes (hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, challenge TEXT NOT NULL,
  expires_at INTEGER NOT NULL, used INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS tv_login_pairs (id TEXT PRIMARY KEY, poll_hash TEXT NOT NULL, challenge TEXT NOT NULL,
  expires_at INTEGER NOT NULL, auth_code TEXT, consumed INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS account_profile_links (
  user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, profile_id TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS profile_aliases (old_id TEXT PRIMARY KEY, new_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS profiles (id TEXT PRIMARY KEY, name TEXT NOT NULL, avatar INTEGER NOT NULL DEFAULT 0,
  photo_url TEXT, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS profile_titles (
  profile_id TEXT NOT NULL REFERENCES profiles(id) ON UPDATE CASCADE ON DELETE CASCADE,
  title_id INTEGER NOT NULL,
  watched INTEGER NOT NULL DEFAULT 0, watched_at TEXT, interested INTEGER NOT NULL DEFAULT 0,
  prog_season INTEGER, prog_episode INTEGER, prog_at TEXT, updated_at TEXT NOT NULL,
  watched_updated_at TEXT, interested_updated_at TEXT, progress_updated_at TEXT,
  PRIMARY KEY (profile_id, title_id));
CREATE TABLE IF NOT EXISTS profile_events (id INTEGER PRIMARY KEY AUTOINCREMENT, profile_id TEXT NOT NULL,
  kind TEXT NOT NULL, title_id INTEGER, value TEXT NOT NULL DEFAULT '{}', device TEXT, created_at TEXT NOT NULL,
  user_id TEXT);
'''

PROFILE_TITLE_COLUMNS = ('profile_id', 'title_id', 'watched', 'watched_at', 'interested', 'prog_season',
                         'prog_episode', 'prog_at', 'updated_at', 'watched_updated_at', 'interested_updated_at',
                         'progress_updated_at')


# ---------------------------------------------------------------- small helpers

def now():
    return int(time.time())


def stamp(value=None):
    """Any ISO time (or now) -> one fixed UTC text form, so stored times compare correctly as text."""
    if value is None or value == '':
        d = datetime.now(timezone.utc)
    else:
        text = str(value).strip().replace('Z', '+00:00').replace(' ', 'T', 1)
        text = re.sub(r'\.(\d+)', lambda m: '.' + (m.group(1) + '000000')[:6], text)
        d = datetime.fromisoformat(text)
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f+00:00')


def sha256_hex(text):
    return hashlib.sha256(text.encode()).hexdigest()


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


def b64url_decode(text):
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def pkce_challenge(verifier):
    return b64url(hashlib.sha256(verifier.encode('ascii')).digest())


def load_env(path=ENV_FILE):
    env = {}
    if os.path.isfile(path):
        for line in open(path):
            if '=' in line and not line.lstrip().startswith('#'):
                k, v = line.strip().split('=', 1)
                env[k.strip()] = v.strip()
    env.update({k: v for k, v in os.environ.items() if k.startswith('MEDUSA_') or k.startswith('GOOGLE_')})
    return env


def session_secret(path=SECRET_FILE):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not os.path.isfile(path):
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(secrets.token_urlsafe(48))
    return open(path).read().strip().encode()


def connect(path=DB_FILE):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    db = sqlite3.connect(path, timeout=30, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA foreign_keys=ON')
    db.executescript(SCHEMA)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return db


# ---------------------------------------------------------------- catalogue

def _score(t):
    """The Mac app's hidden sort score, exactly as the old app_titles view computed it."""
    rt, imdb, votes, tmdb = t.get('rt_score'), t.get('imdb_rating'), t.get('imdb_votes'), t.get('tmdb_rating')
    if rt is None and imdb is None and tmdb is None:
        return None
    w = 2 if not votes else 4 * min(1, votes / 500.0)
    top = (rt * 4.0 if rt is not None else 0) + (imdb * 10 * w if imdb is not None else 0) \
        + (tmdb * 10 if tmdb is not None else 0) + 60
    bottom = (4 if rt is not None else 0) + (w if imdb is not None else 0) + (1 if tmdb is not None else 0) + 1
    return float(Decimal(repr(top / bottom)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP))


def app_title(t):
    row = dict(t)
    row['avail'] = (row.get('india_status') in ('streaming', 'rent') or len(row.get('services') or []) > 0
                    or len(row.get('watch') or []) > 0)
    row['score'] = _score(row)
    return row


def publish_catalogue(db, data):
    """Replace the catalogue with the Mac master's (build_catalogue.py catalogue() shape). Profiles are untouched."""
    titles = data.get('titles') or []
    if not titles:
        raise ValueError('Refusing to publish an empty catalogue')
    published = data.get('built_at') or stamp()
    with db:
        db.execute('DELETE FROM titles')
        db.executemany('INSERT INTO titles VALUES (?,?)',
                       ((int(t['id']), json.dumps(dict(t, published_at=t.get('published_at') or published),
                                                   ensure_ascii=False, separators=(',', ':'))) for t in titles))
        if 'services' in data:
            db.execute('DELETE FROM services')
            db.executemany('INSERT INTO services VALUES (?,?)',
                           ((s['code'], json.dumps(s, ensure_ascii=False)) for s in data['services']))
        if 'platforms' in data:
            db.execute('DELETE FROM platforms')
            db.executemany('INSERT INTO platforms VALUES (?,?)',
                           ((p['slug'], json.dumps(p, ensure_ascii=False)) for p in data['platforms']))
        db.execute("INSERT OR REPLACE INTO meta VALUES ('catalogue_version', ?)", (secrets.token_hex(8),))
    return len(titles)


class CatalogueCache:
    """The catalogue is read far more often than it changes: keep it in memory, reload when publish bumps the version."""
    def __init__(self):
        self.version, self.titles, self.services, self.platforms = None, [], [], []
        self.lock = threading.Lock()

    def get(self, db):
        v = db.execute("SELECT value FROM meta WHERE key='catalogue_version'").fetchone()
        v = v[0] if v else ''
        with self.lock:
            if v != self.version:
                self.titles = [app_title(json.loads(r[0])) for r in db.execute('SELECT data FROM titles ORDER BY id')]
                self.services = [json.loads(r[0]) for r in db.execute('SELECT data FROM services ORDER BY code')]
                self.platforms = [json.loads(r[0]) for r in db.execute('SELECT data FROM platforms ORDER BY slug')]
                self.version = v
            return self.titles, self.services, self.platforms


# ---------------------------------------------------------------- Google

class Google:
    """Talks to Google. Every ID token is checked by Google's tokeninfo endpoint (signature, expiry, audience)."""
    def __init__(self, env, fetch=None):
        self.web_id = env.get('GOOGLE_WEB_CLIENT_ID', '')
        self.web_secret = env.get('GOOGLE_WEB_CLIENT_SECRET', '')
        extra = [x.strip() for x in env.get('GOOGLE_EXTRA_CLIENT_IDS', '').split(',') if x.strip()]
        self.audiences = {x for x in [self.web_id] + extra if x}
        self.fetch = fetch or self._fetch

    @staticmethod
    def _fetch(url, data=None):
        req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode() if data else None,
                                     headers={'Content-Type': 'application/x-www-form-urlencoded'})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.loads(r.read() or b'{}')
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b'{}')
            except ValueError:
                return e.code, {}

    def verify(self, id_token):
        status, claims = self.fetch('https://oauth2.googleapis.com/tokeninfo?' + urllib.parse.urlencode({'id_token': id_token}))
        if status != 200 or not isinstance(claims, dict):
            raise PermissionError('Google did not accept the sign-in')
        if claims.get('aud') not in self.audiences:
            raise PermissionError('The sign-in is for a different app')
        if claims.get('iss') not in ('accounts.google.com', 'https://accounts.google.com'):
            raise PermissionError('The sign-in did not come from Google')
        if int(claims.get('exp', 0)) < now():
            raise PermissionError('The sign-in expired')
        if str(claims.get('email_verified', 'false')).lower() != 'true':
            raise PermissionError('The Google account email is not verified')
        return claims

    def authorize_url(self, redirect_uri, state):
        return 'https://accounts.google.com/o/oauth2/v2/auth?' + urllib.parse.urlencode({
            'client_id': self.web_id, 'redirect_uri': redirect_uri, 'response_type': 'code',
            'scope': 'openid email profile', 'state': state, 'prompt': 'select_account'})

    def exchange_code(self, code, redirect_uri):
        status, data = self.fetch('https://oauth2.googleapis.com/token', {
            'code': code, 'client_id': self.web_id, 'client_secret': self.web_secret,
            'redirect_uri': redirect_uri, 'grant_type': 'authorization_code'})
        if status != 200 or 'id_token' not in data:
            raise PermissionError('Google did not finish the sign-in')
        return self.verify(data['id_token'])


# ---------------------------------------------------------------- the app's backend

class HttpError(Exception):
    def __init__(self, status, body):
        super().__init__(status)
        self.status, self.body = status, body


class Medusa:
    def __init__(self, db, env, google=None, secret=None):
        self.db = db
        self.env = env
        self.public = env.get('MEDUSA_PUBLIC_URL', '').rstrip('/')
        self.google = google or Google(env)
        self.secret = secret or session_secret()
        self.cache = CatalogueCache()
        self.lock = threading.Lock()          # one writer at a time (SQLite)

    # ---- sessions

    def access_token(self, user_id):
        header = b64url(json.dumps({'alg': 'HS256', 'typ': 'JWT'}).encode())
        t = now()
        body = b64url(json.dumps({'sub': user_id, 'role': 'authenticated', 'iat': t, 'exp': t + ACCESS_SECONDS},
                                 separators=(',', ':')).encode())
        sig = b64url(hmac.new(self.secret, (header + '.' + body).encode(), hashlib.sha256).digest())
        return header + '.' + body + '.' + sig

    def user_from_token(self, token):
        try:
            header, body, sig = token.split('.')
            good = b64url(hmac.new(self.secret, (header + '.' + body).encode(), hashlib.sha256).digest())
            if not hmac.compare_digest(good, sig):
                return None
            claims = json.loads(b64url_decode(body))
            if int(claims.get('exp', 0)) < now():
                return None
            return claims.get('sub')
        except (ValueError, TypeError):
            return None

    def session(self, user_id):
        refresh = secrets.token_urlsafe(32)
        self.db.execute('INSERT INTO refresh_tokens VALUES (?,?,?,NULL)', (sha256_hex(refresh), user_id, now() + REFRESH_SECONDS))
        u = self.db.execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone()
        meta = {'full_name': u['name'], 'name': u['name'], 'avatar_url': u['picture'], 'picture': u['picture']}
        return {'access_token': self.access_token(user_id), 'token_type': 'bearer', 'expires_in': ACCESS_SECONDS,
                'refresh_token': refresh,
                'user': {'id': user_id, 'email': u['email'], 'user_metadata': {k: v for k, v in meta.items() if v}}}

    def upsert_user(self, claims):
        sub, email = claims['sub'], (claims.get('email') or '').lower() or None
        row = self.db.execute('SELECT id FROM users WHERE google_sub=?', (sub,)).fetchone()
        if row is None and email:
            # An account imported from Supabase without its Google id: match the verified email once.
            row = self.db.execute('SELECT id FROM users WHERE google_sub IS NULL AND lower(email)=?', (email,)).fetchone()
        if row is None:
            user_id = str(uuid.uuid4())
            self.db.execute('INSERT INTO users VALUES (?,?,?,?,?,?,?)',
                            (user_id, sub, email, claims.get('name'), claims.get('picture'), stamp(), stamp()))
        else:
            user_id = row['id']
            self.db.execute('UPDATE users SET google_sub=?, email=?, name=coalesce(?,name), picture=coalesce(?,picture),'
                            ' last_sign_in_at=? WHERE id=?',
                            (sub, email, claims.get('name'), claims.get('picture'), stamp(), user_id))
        return user_id

    # ---- auth

    def token(self, grant, body):
        if grant == 'id_token':
            if body.get('provider', 'google') != 'google' or not body.get('id_token'):
                raise HttpError(400, {'error': 'invalid_request'})
            try:
                claims = self.google.verify(body['id_token'])   # network: outside the write lock
            except PermissionError as e:
                raise HttpError(400, {'error': 'invalid_grant', 'error_description': str(e)})
            nonce = body.get('nonce')
            if claims.get('nonce') or nonce:
                if not nonce or claims.get('nonce') not in (sha256_hex(nonce), nonce):
                    raise HttpError(400, {'error': 'invalid_grant', 'error_description': 'Nonce mismatch'})
            with self.lock, self.db:
                return self.session(self.upsert_user(claims))
        with self.lock, self.db:
            if grant == 'refresh_token':
                token = body.get('refresh_token') or ''
                row = self.db.execute('SELECT * FROM refresh_tokens WHERE hash=?', (sha256_hex(token),)).fetchone()
                t = now()
                if row is None or row['expires_at'] < t or (row['replaced_at'] is not None and t - row['replaced_at'] > REFRESH_GRACE):
                    raise HttpError(400, {'error': 'invalid_grant', 'error_description': 'Invalid Refresh Token'})
                self.db.execute('UPDATE refresh_tokens SET replaced_at=coalesce(replaced_at,?) WHERE hash=?', (t, row['hash']))
                self.db.execute('DELETE FROM refresh_tokens WHERE expires_at<? OR (replaced_at IS NOT NULL AND replaced_at<?)',
                                (t, t - REFRESH_GRACE))
                return self.session(row['user_id'])
            if grant == 'pkce':
                code, verifier = body.get('auth_code') or '', body.get('code_verifier') or ''
                row = self.db.execute('SELECT * FROM auth_codes WHERE hash=?', (sha256_hex(code),)).fetchone()
                if (row is None or row['used'] or row['expires_at'] < now() or not verifier
                        or not hmac.compare_digest(pkce_challenge(verifier), row['challenge'])):
                    raise HttpError(400, {'error': 'invalid_grant'})
                self.db.execute('UPDATE auth_codes SET used=1 WHERE hash=?', (row['hash'],))
                return self.session(row['user_id'])
            raise HttpError(400, {'error': 'unsupported_grant_type'})

    def pair_url(self):
        return self.public + '/functions/v1/tv-pair'

    def authorize(self, q):
        redirect_to, challenge = q.get('redirect_to', ''), q.get('code_challenge', '')
        if q.get('provider') != 'google' or q.get('code_challenge_method', '').lower() != 's256' \
                or not SECRET_PATTERN.match(challenge) or not redirect_to.startswith(self.pair_url() + '/'):
            raise HttpError(400, {'error': 'invalid_request'})
        state = secrets.token_urlsafe(24)
        with self.lock, self.db:
            self.db.execute('DELETE FROM oauth_states WHERE expires_at<?', (now(),))
            self.db.execute('INSERT INTO oauth_states VALUES (?,?,?,?)', (state, redirect_to, challenge, now() + STATE_SECONDS))
        return self.google.authorize_url(self.public + '/auth/v1/callback', state)

    def callback(self, q):
        with self.lock, self.db:
            row = self.db.execute('SELECT * FROM oauth_states WHERE state=?', (q.get('state', ''),)).fetchone()
            if row is None or row['expires_at'] < now():
                raise HttpError(410, 'This sign-in link has expired. Please try again on your TV.')
            self.db.execute('DELETE FROM oauth_states WHERE state=?', (row['state'],))
        target = row['redirect_to']
        if q.get('error') or not q.get('code'):
            return target + '?error=access_denied'
        try:
            claims = self.google.exchange_code(q['code'], self.public + '/auth/v1/callback')
        except PermissionError:
            return target + '?error=server_error'
        code = secrets.token_urlsafe(32)
        with self.lock, self.db:
            user_id = self.upsert_user(claims)
            self.db.execute('DELETE FROM auth_codes WHERE expires_at<?', (now(),))
            self.db.execute('INSERT INTO auth_codes VALUES (?,?,?,?,0)', (sha256_hex(code), user_id, row['challenge'], now() + CODE_SECONDS))
        return target + '?code=' + urllib.parse.quote(code)

    # ---- QR pairing (same rules as the old Supabase tv-pair function)

    def pair_start(self, body):
        pid, secret, challenge = body.get('id'), body.get('secret'), body.get('challenge')
        if not all(isinstance(x, str) for x in (pid, secret, challenge)) or not ID_PATTERN.match(pid) \
                or not SECRET_PATTERN.match(secret) or not SECRET_PATTERN.match(challenge):
            raise HttpError(400, {'error': 'invalid_request'})
        with self.lock, self.db:
            self.db.execute('DELETE FROM tv_login_pairs WHERE expires_at<?', (now(),))
            try:
                self.db.execute('INSERT INTO tv_login_pairs VALUES (?,?,?,?,NULL,0)', (pid, sha256_hex(secret), challenge, now() + PAIR_SECONDS))
            except sqlite3.IntegrityError:
                raise HttpError(409, {'error': 'conflict'})
        return 201, {'url': self.pair_url() + '/' + pid, 'expires_in': PAIR_SECONDS}

    def pair_poll(self, body):
        pid, secret = body.get('id'), body.get('secret')
        if not isinstance(pid, str) or not isinstance(secret, str) or not ID_PATTERN.match(pid) or not SECRET_PATTERN.match(secret):
            raise HttpError(400, {'error': 'invalid_request'})
        with self.lock, self.db:
            row = self.db.execute('SELECT * FROM tv_login_pairs WHERE id=?', (pid,)).fetchone()
            if row is None or not hmac.compare_digest(row['poll_hash'], sha256_hex(secret)) or row['consumed'] or row['expires_at'] <= now():
                raise HttpError(404, {'error': 'not_found'})
            if not row['auth_code']:
                return 202, {'status': 'pending'}
            self.db.execute('UPDATE tv_login_pairs SET consumed=1 WHERE id=?', (pid,))
            return 200, {'code': row['auth_code']}

    def pair_page(self, pid, q):
        """The phone's page: send it to Google, then take the result back. Returns (status, text) or a redirect URL."""
        if not ID_PATTERN.match(pid):
            raise HttpError(404, {'error': 'not_found'})
        with self.lock, self.db:
            row = self.db.execute('SELECT * FROM tv_login_pairs WHERE id=?', (pid,)).fetchone()
            if row is None or row['consumed'] or row['expires_at'] <= now():
                return 410, 'This sign-in link has expired. Please try again on your TV.'
            if 'error' in q or 'error_code' in q:
                return 400, 'Sign-in was not completed. Please try again on your TV.'
            code = q.get('code')
            if code:
                if len(code) > 2048 or row['auth_code']:
                    return 410, 'This sign-in link has expired or has already been used.'
                self.db.execute('UPDATE tv_login_pairs SET auth_code=? WHERE id=?', (code, pid))
                return 200, 'Sign-in complete. You can return to your TV.'
            if row['auth_code']:
                return 410, 'This sign-in link has already been used.'
        return self.public + '/auth/v1/authorize?' + urllib.parse.urlencode({
            'provider': 'google', 'redirect_to': self.pair_url() + '/' + pid,
            'code_challenge': row['challenge'], 'code_challenge_method': 's256'})

    # ---- REST (only the queries the app makes)

    def owned(self, user_id, profile_id):
        return self.db.execute('SELECT 1 FROM account_profile_links WHERE user_id=? AND profile_id=?',
                               (user_id, profile_id)).fetchone() is not None

    def rest_get(self, table, q, user_id):
        limit = min(int(q.get('limit', PAGE_MAX)), PAGE_MAX)
        offset = max(int(q.get('offset', 0)), 0)
        eq = lambda k: q[k][3:] if q.get(k, '').startswith('eq.') else None
        if table in ('app_titles', 'titles', 'services', 'platforms'):
            titles, services, platforms = self.cache.get(self.db)
            rows = {'app_titles': titles, 'titles': titles, 'services': services, 'platforms': platforms}[table]
            return rows[offset:offset + limit]
        if user_id is None:
            raise HttpError(401, {'code': 'PGRST301', 'message': 'JWT expired or missing'})
        if table == 'account_profile_links':
            if eq('user_id') not in (None, user_id):
                return []
            r = self.db.execute('SELECT user_id, profile_id, created_at FROM account_profile_links WHERE user_id=?', (user_id,)).fetchall()
            return [dict(x) for x in r]
        if table == 'profiles':
            pid = eq('id')
            if pid is None or not self.owned(user_id, pid):
                return []
            return [dict(x) for x in self.db.execute('SELECT * FROM profiles WHERE id=?', (pid,))]
        if table == 'profile_titles':
            pid = eq('profile_id')
            if pid is None or not self.owned(user_id, pid):
                return []
            rows = self.db.execute('SELECT ' + ','.join(PROFILE_TITLE_COLUMNS) + ' FROM profile_titles WHERE profile_id=?'
                                   ' ORDER BY title_id LIMIT ? OFFSET ?', (pid, limit, offset)).fetchall()
            out = []
            for x in rows:
                d = dict(x)
                d['watched'], d['interested'] = bool(d['watched']), bool(d['interested'])
                out.append(d)
            return out
        raise HttpError(404, {'message': 'Unknown table'})

    def link_account(self, body, user_id):
        if user_id is None:
            raise HttpError(401, {'message': 'JWT expired or missing'})
        if isinstance(body, list):
            body = body[0] if len(body) == 1 else {}
        if body.get('user_id') != user_id or body.get('profile_id') != 'g' + user_id.replace('-', ''):
            raise HttpError(403, {'code': '42501', 'message': 'new row violates row-level security policy'})
        with self.lock, self.db:
            try:
                self.db.execute('INSERT INTO account_profile_links VALUES (?,?,?)', (user_id, body['profile_id'], stamp()))
            except sqlite3.IntegrityError:
                raise HttpError(409, {'code': '23505', 'message': 'duplicate key value'})
        return 201

    def apply_event(self, e):
        """The old Postgres trigger, ported: per-field clocks, the newest change wins, never older over newer."""
        pid, kind, created, v = e['profile_id'], e['kind'], e['created_at'], e['value']
        if kind == 'profile':
            name = (v.get('name') or 'Profile')[:20]
            self.db.execute('INSERT INTO profiles VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,'
                            ' avatar=excluded.avatar, photo_url=excluded.photo_url, updated_at=excluded.updated_at'
                            ' WHERE profiles.updated_at < excluded.updated_at',
                            (pid, name, int(v.get('avatar') or 0), v.get('photo_url'), created))
            return
        if kind == 'delete_profile':
            return   # kept as history only, as before: a TV sign-out never deletes the account's data
        if e['title_id'] is None:
            raise HttpError(400, {'message': 'Unsupported profile event'})
        if not self.db.execute('SELECT 1 FROM profiles WHERE id=?', (pid,)).fetchone():
            raise HttpError(400, {'message': 'Profile must exist before recording title changes'})
        tid = int(e['title_id'])
        self.db.execute('INSERT INTO profile_titles (profile_id,title_id,updated_at) VALUES (?,?,?) ON CONFLICT DO NOTHING', (pid, tid, created))
        if kind == 'watched':
            on = bool(v.get('on'))
            self.db.execute('UPDATE profile_titles SET watched=?, watched_at=?, watched_updated_at=?, updated_at=max(updated_at,?)'
                            ' WHERE profile_id=? AND title_id=? AND (watched_updated_at IS NULL OR watched_updated_at<?)',
                            (int(on), stamp(v['at']) if on and v.get('at') else None, created, created, pid, tid, created))
        elif kind == 'interested':
            self.db.execute('UPDATE profile_titles SET interested=?, interested_updated_at=?, updated_at=max(updated_at,?)'
                            ' WHERE profile_id=? AND title_id=? AND (interested_updated_at IS NULL OR interested_updated_at<?)',
                            (int(bool(v.get('on'))), created, created, pid, tid, created))
        else:
            self.db.execute('UPDATE profile_titles SET prog_season=?, prog_episode=?, prog_at=?, progress_updated_at=?,'
                            ' updated_at=max(updated_at,?) WHERE profile_id=? AND title_id=?'
                            ' AND (progress_updated_at IS NULL OR progress_updated_at<?)',
                            (v.get('season'), v.get('episode'), stamp(v['at']) if v.get('at') else None,
                             created, created, pid, tid, created))

    def record_events(self, body, user_id):
        if user_id is None:
            raise HttpError(401, {'message': 'JWT expired or missing'})
        items = body if isinstance(body, list) else [body]
        if not items or len(items) > 5000:
            raise HttpError(400, {'message': 'Expected events'})
        with self.lock, self.db:
            for item in items:
                if not isinstance(item, dict) or item.get('kind') not in EVENT_KINDS:
                    raise HttpError(400, {'message': 'Unsupported profile event'})
                pid = str(item.get('profile_id') or '')
                alias = self.db.execute('SELECT new_id FROM profile_aliases WHERE old_id=?', (pid,)).fetchone()
                if alias:
                    pid = alias[0]
                if not self.owned(user_id, pid):
                    raise HttpError(403, {'code': '42501', 'message': 'Account does not own this profile'})
                value = item.get('value') if isinstance(item.get('value'), dict) else {}
                try:
                    e = {'profile_id': pid, 'kind': item['kind'], 'title_id': item.get('title_id'), 'value': value,
                         'created_at': stamp(item.get('created_at'))}
                except ValueError:
                    raise HttpError(400, {'message': 'Bad created_at'})
                self.db.execute('INSERT INTO profile_events (profile_id,kind,title_id,value,device,created_at,user_id)'
                                ' VALUES (?,?,?,?,?,?,?)', (pid, e['kind'], e['title_id'], json.dumps(value),
                                                            str(item.get('device') or '')[:40] or None, e['created_at'], user_id))
                self.apply_event(e)
        return 201


# ---------------------------------------------------------------- HTTP

def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        server_version = 'Medusa'
        sys_version = ''

        def log_message(self, fmt, *args):
            # Never log query strings: they can hold one-time sign-in codes.
            sys.stderr.write('%s %s %s\n' % (self.log_date_time_string(), self.command, self.path.split('?')[0]))

        def send(self, status, body, content_type='application/json'):
            data = body if isinstance(body, bytes) else (
                json.dumps(body, ensure_ascii=False, separators=(',', ':')) if content_type == 'application/json' else body).encode()
            gz = len(data) > 1024 and 'gzip' in (self.headers.get('Accept-Encoding') or '')
            if gz:
                data = gzip.compress(data, 6)
            self.send_response(status)
            self.send_header('Content-Type', content_type + ('; charset=utf-8' if content_type.startswith('text') else ''))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('X-Content-Type-Options', 'nosniff')
            if gz:
                self.send_header('Content-Encoding', 'gzip')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def redirect(self, url):
            self.send_response(302)
            self.send_header('Location', url)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', '0')
            self.end_headers()

        def user(self):
            auth = self.headers.get('Authorization') or ''
            return app.user_from_token(auth[7:].strip()) if auth.lower().startswith('bearer ') else None

        def body(self):
            n = int(self.headers.get('Content-Length') or 0)
            if n > 5_000_000:
                raise HttpError(413, {'message': 'Too large'})
            try:
                return json.loads(self.rfile.read(n) or b'null')
            except ValueError:
                raise HttpError(400, {'error': 'invalid_request'})

        def route(self, method):
            u = urllib.parse.urlsplit(self.path)
            q = dict(urllib.parse.parse_qsl(u.query, keep_blank_values=True))
            parts = [p for p in u.path.split('/') if p]
            try:
                if parts == ['health']:
                    return self.send(200, {'ok': True})
                if parts[:2] == ['rest', 'v1'] and len(parts) == 3:
                    table = parts[2]
                    if method == 'GET':
                        return self.send(200, app.rest_get(table, q, self.user()))
                    if method == 'POST' and table == 'account_profile_links':
                        return self.send(app.link_account(self.body(), self.user()), b'')
                    if method == 'POST' and table == 'profile_events':
                        return self.send(app.record_events(self.body(), self.user()), b'')
                if parts == ['auth', 'v1', 'token'] and method == 'POST':
                    return self.send(200, app.token(q.get('grant_type', ''), self.body() or {}))
                if parts == ['auth', 'v1', 'authorize'] and method == 'GET':
                    return self.redirect(app.authorize(q))
                if parts == ['auth', 'v1', 'callback'] and method == 'GET':
                    return self.redirect(app.callback(q))
                if parts[:3] == ['functions', 'v1', 'tv-pair'] and len(parts) == 4:
                    if method == 'POST' and parts[3] == 'start':
                        return self.send(*app.pair_start(self.body() or {}))
                    if method == 'POST' and parts[3] == 'poll':
                        return self.send(*app.pair_poll(self.body() or {}))
                    if method == 'GET':
                        r = app.pair_page(parts[3], q)
                        if isinstance(r, str):
                            return self.redirect(r)
                        return self.send(r[0], 'MEDUSA\n\n' + r[1], 'text/plain')
                raise HttpError(404, {'message': 'Not found'})
            except HttpError as e:
                if isinstance(e.body, str):
                    return self.send(e.status, 'MEDUSA\n\n' + e.body, 'text/plain')
                return self.send(e.status, e.body)
            except (ValueError, KeyError, TypeError):
                return self.send(400, {'error': 'invalid_request'})
            except Exception as e:   # keep serving; the TV retries later
                sys.stderr.write('error: %r\n' % e)
                return self.send(503, {'error': 'service_unavailable'})

        def do_GET(self):
            self.route('GET')

        def do_POST(self):
            self.route('POST')

    return Handler


def serve():
    env = load_env()
    missing = [k for k in ('MEDUSA_PUBLIC_URL', 'GOOGLE_WEB_CLIENT_ID', 'GOOGLE_WEB_CLIENT_SECRET') if not env.get(k)]
    if missing:
        raise SystemExit('Set %s in %s' % (', '.join(missing), ENV_FILE))
    app = Medusa(connect(), env)
    host, port = env.get('MEDUSA_BIND', '127.0.0.1'), int(env.get('MEDUSA_PORT', '8787'))
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    print('Medusa API on http://%s:%d (public: %s)' % (host, port, app.public), flush=True)
    httpd.serve_forever()


# ---------------------------------------------------------------- import, backup, status

def import_export(db, folder):
    """Load a Supabase export. Safe to run again with a newer export: newer rows win, nothing is deleted."""
    def rows(name):
        path = os.path.join(folder, name + '.json')
        return json.load(open(path)) if os.path.isfile(path) else []
    counts = {}
    with db:
        users = rows('users')
        for u in users:
            if not UUID_PATTERN.match(u.get('id', '')):
                continue
            db.execute('INSERT OR IGNORE INTO users VALUES (?,?,?,?,?,?,?)',
                       (u['id'], u.get('google_sub'), (u.get('email') or '').lower() or None, u.get('display_name'),
                        u.get('avatar_url'), stamp(u.get('created_at')), stamp(u['last_sign_in_at']) if u.get('last_sign_in_at') else None))
        known = {r[0] for r in db.execute('SELECT id FROM users')}
        for r in rows('profiles'):
            db.execute('INSERT INTO profiles VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,'
                       ' avatar=excluded.avatar, photo_url=excluded.photo_url, updated_at=excluded.updated_at'
                       ' WHERE excluded.updated_at > profiles.updated_at',
                       (r['id'], r.get('name') or 'Profile', int(r.get('avatar') or 0), r.get('photo_url'), stamp(r.get('updated_at'))))
        for r in rows('account_profile_links'):
            if r['user_id'] in known:
                db.execute('INSERT OR IGNORE INTO account_profile_links VALUES (?,?,?)', (r['user_id'], r['profile_id'], stamp(r.get('created_at'))))
        profiles = {r[0] for r in db.execute('SELECT id FROM profiles')}
        n = 0
        for r in rows('profile_titles'):
            if r['profile_id'] not in profiles:
                continue
            opt = lambda k: stamp(r[k]) if r.get(k) else None
            # A newer export (taken again at switch-over) updates rows that changed since the first import.
            db.execute('INSERT INTO profile_titles VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(profile_id,title_id) DO UPDATE SET'
                       ' watched=excluded.watched, watched_at=excluded.watched_at, interested=excluded.interested,'
                       ' prog_season=excluded.prog_season, prog_episode=excluded.prog_episode, prog_at=excluded.prog_at,'
                       ' updated_at=excluded.updated_at, watched_updated_at=excluded.watched_updated_at,'
                       ' interested_updated_at=excluded.interested_updated_at, progress_updated_at=excluded.progress_updated_at'
                       ' WHERE excluded.updated_at > profile_titles.updated_at',
                       (r['profile_id'], int(r['title_id']), int(bool(r.get('watched'))), opt('watched_at'),
                        int(bool(r.get('interested'))), r.get('prog_season'), r.get('prog_episode'), opt('prog_at'),
                        stamp(r.get('updated_at')), opt('watched_updated_at') or stamp(r.get('updated_at')),
                        opt('interested_updated_at') or stamp(r.get('updated_at')), opt('progress_updated_at') or stamp(r.get('updated_at'))))
            n += 1
        for r in rows('profile_events'):
            db.execute('INSERT OR IGNORE INTO profile_events (id,profile_id,kind,title_id,value,device,created_at) VALUES (?,?,?,?,?,?,?)',
                       (int(r['id']), r['profile_id'], r['kind'], r.get('title_id'), json.dumps(r.get('value') or {}),
                        r.get('device'), stamp(r.get('created_at'))))
        for r in rows('profile_aliases'):
            db.execute('INSERT OR IGNORE INTO profile_aliases VALUES (?,?)', (r['old_id'], r['new_id']))
        counts.update(users=len(users), profiles=len(profiles), profile_titles=n)
    titles = rows('titles')
    if titles and not db.execute('SELECT 1 FROM titles LIMIT 1').fetchone():
        counts['titles'] = publish_catalogue(db, {'titles': titles, 'services': rows('services'), 'platforms': rows('platforms')})
    return counts


def backup(db):
    folder = os.path.expanduser('~/Desktop/Medusa/backups')
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, 'medusa-api-%s.db' % datetime.now().strftime('%Y%m%d-%H%M'))
    out = sqlite3.connect(path)
    db.backup(out)
    out.close()
    os.chmod(path, 0o600)
    return path


def status(db):
    return {t: db.execute('SELECT count(*) FROM ' + t).fetchone()[0]
            for t in ('titles', 'services', 'platforms', 'users', 'account_profile_links', 'profiles', 'profile_titles', 'profile_events')}


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'serve'
    if cmd == 'serve':
        serve()
    elif cmd == 'import' and len(sys.argv) == 3:
        print('Imported:', import_export(connect(), os.path.expanduser(sys.argv[2])))
    elif cmd == 'backup':
        print('Saved', backup(connect()))
    elif cmd == 'status':
        print(json.dumps(status(connect()), indent=1))
    else:
        raise SystemExit('Usage: medusa_api.py serve | import DIR | backup | status')
