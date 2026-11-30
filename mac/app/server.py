"""Medusa: local web server (Python standard library only).

Run by Start-Medusa.command:  python3 -m app.server --port 4321 --parent-pid <pid>
"""
import argparse
import json
import mimetypes
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
import uuid
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import apis, db, enrich, trailers
from .firebase_accounts import AccountStore
from .firebase_auth import FirebaseSessions, FirebaseTokenClient, Keychain, LoginRequests
from .firebase_catalogue import build_catalogue, load_pipeline
from .firebase_marks import FirestoreMarks, FirestoreTransport
from .firebase_profile_state import ProfileState
from .pipeline_catalogue import remote_id

PUBLIC = db.ROOT / 'public'
BACKUPS = db.DATA / 'backups'
AUTO_BACKUPS_KEPT = 10
ROUTES = []
firebase_requests = LoginRequests()
firebase_config_path = db.ROOT / 'app' / 'firebase_project.json'
firebase_config = json.loads(firebase_config_path.read_text()) if firebase_config_path.exists() else {}
firebase_sessions = FirebaseSessions(firebase_requests, FirebaseTokenClient(firebase_config['apiKey']), Keychain()) if firebase_config.get('apiKey') else None
firebase_accounts = AccountStore(db.DATA / 'firebase-accounts.json')
_firebase_state = None
_firebase_state_lock = threading.Lock()
_firebase_watcher = None
_firebase_watcher_lock = threading.Lock()
_firebase_background_uids = set()
_firebase_background_lock = threading.Lock()


def route(method, pattern):
    rx = re.compile('^' + pattern + '$')

    def deco(fn):
        ROUTES.append((method, rx, fn))
        return fn
    return deco


class HttpError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def need(cond, status=400, message='Bad request'):
    if not cond:
        raise HttpError(status, message)


def firebase_state():
    global _firebase_state
    with _firebase_state_lock:
        if _firebase_state is None:
            _firebase_state = ProfileState(db.DATA / 'firebase-state.db')
        return _firebase_state


def firebase_active_uid():
    uid = firebase_accounts.read().get('active')
    need(bool(uid), 401, 'Sign in to a Medusa profile first')
    return uid


def firebase_mode():
    return bool(firebase_accounts.read().get('enabled'))


def firebase_write_allowed(method, path):
    if path.startswith('/api/firebase/'):
        return True
    if method == 'POST' and path == '/api/settings':
        return True
    if method == 'PATCH' and re.fullmatch(r'/api/titles/\d+', path):
        return True
    return method == 'POST' and re.fullmatch(r'/api/titles/\d+/(watched|progress)', path) is not None


def start_firebase_watcher(uid):
    global _firebase_watcher
    Keychain._uid(uid)
    python = Path.home() / 'Desktop/Medusa/Pipeline/.venv-firebase/bin/python'
    with _firebase_watcher_lock:
        if _firebase_watcher is not None:
            _firebase_watcher.terminate()
            _firebase_watcher = None
        if not python.exists():
            return False
        try:
            db.DATA.mkdir(parents=True, exist_ok=True)
            with (db.DATA / 'firebase-watch.log').open('ab') as output:
                _firebase_watcher = subprocess.Popen([str(python), '-m', 'app.firebase_watch', uid, '--parent-pid', str(os.getpid())],
                                                     cwd=str(db.ROOT), stdout=output, stderr=subprocess.STDOUT)
            return True
        except OSError:
            return False


def stop_firebase_watcher():
    global _firebase_watcher
    with _firebase_watcher_lock:
        if _firebase_watcher is not None:
            _firebase_watcher.terminate()
            _firebase_watcher = None


def firebase_background(uid, full=False):
    with _firebase_background_lock:
        if uid in _firebase_background_uids:
            return
        _firebase_background_uids.add(uid)
    def run():
        completed_cleanly = False
        try:
            remote = FirestoreMarks(uid, FirestoreTransport(lambda: firebase_sessions.id_token(uid)))
            for attempt in range(5):
                if not any(item['uid'] == uid for item in firebase_accounts.read()['accounts']):
                    return
                try:
                    if full and attempt == 0:
                        firebase_state().sync(uid, remote)
                    else:
                        firebase_state().flush(uid, remote)
                    if not firebase_state().pending(uid):
                        completed_cleanly = True
                        return
                except Exception:
                    # The durable outbox remains queued if the network is unavailable.
                    if not firebase_state().pending(uid):
                        return
                if attempt < 4:
                    time.sleep(min(10 * 2 ** attempt, 120))
        finally:
            with _firebase_background_lock:
                _firebase_background_uids.discard(uid)
                again = completed_cleanly and bool(firebase_state().pending(uid))
            if again:
                firebase_background(uid)
    threading.Thread(target=run, daemon=True).start()


@route('POST', '/api/firebase/login')
def firebase_login(h, q):
    need(firebase_sessions is not None, 503, 'Firebase sign-in is not configured')
    url, _ = firebase_requests.start(h.server.server_port)
    need(webbrowser.open(url, new=2), 503, 'Could not open the system browser')
    return {'ok': True, 'url': url}


@route('POST', '/api/firebase/callback')
def firebase_callback(h, q):
    need(firebase_sessions is not None, 503, 'Firebase sign-in is not configured')
    body = h.json()
    profile = firebase_sessions.complete(body.get('state'), h.server.server_port, body.get('uid'),
                                         body.get('idToken'), body.get('refreshToken'))
    firebase_accounts.add(profile)
    start_firebase_watcher(profile['uid'])
    return {'ok': True}


@route('GET', '/api/firebase/accounts')
def firebase_account_list(h, q):
    result = firebase_accounts.read()
    uid = result.get('active')
    result['pending'] = len(firebase_state().pending(uid)) if uid else 0
    result['watching'] = bool(_firebase_watcher is not None and _firebase_watcher.poll() is None)
    return result


@route('POST', '/api/firebase/select')
def firebase_account_select(h, q):
    uid = h.json().get('uid')
    firebase_accounts.select(uid)
    start_firebase_watcher(uid)
    return {'ok': True}


@route('POST', '/api/firebase/signout')
def firebase_signout(h, q):
    uid = h.json().get('uid')
    data = firebase_accounts.read()
    need(any(item['uid'] == uid for item in data['accounts']), 404, 'Account not found')
    firebase_sessions.sign_out(uid)
    firebase_accounts.remove(uid)
    active = firebase_accounts.read().get('active')
    if active:
        start_firebase_watcher(active)
    else:
        stop_firebase_watcher()
    return {'ok': True}


@route('GET', '/api/firebase/marks')
def firebase_marks(h, q):
    return firebase_state().marks(firebase_active_uid())


@route('GET', '/api/firebase/catalogue')
def firebase_catalogue(h, q):
    uid = firebase_accounts.read().get('active')
    marks = firebase_state().marks(uid) if uid else {}
    result = build_catalogue(load_pipeline(), marks, theme=db.get_setting('theme', 'dark'))
    result['firebase_mode'] = True
    return result


@route('GET', r'/api/firebase/titles/(\d+)')
def firebase_title(h, q, tid):
    title = next((item for item in firebase_catalogue(h, q)['titles'] if item['id'] == int(tid)), None)
    need(title is not None, 404, 'Title not found')
    return title


@route('POST', '/api/firebase/sync')
def firebase_sync(h, q):
    firebase_background(firebase_active_uid(), full=True)
    return {'ok': True}


@route('POST', '/api/firebase/mark')
def firebase_mark(h, q):
    uid = firebase_active_uid()
    body = h.json()
    field, value = body.get('field'), body.get('value')
    need(field in ('watched', 'interested', 'progress'), 400, 'Invalid profile mark')
    if field in ('watched', 'interested'):
        need(isinstance(value, bool), 400, 'A true or false value is required')
    else:
        need(value is None or isinstance(value, dict), 400, 'Invalid progress')
        if value is not None:
            need(set(value) <= {'season', 'episode', 'at'}, 400, 'Invalid progress')
            for key, maximum in (('season', 10000), ('episode', 100000)):
                number = value.get(key)
                need(number is None or (type(number) is int and 0 <= number <= maximum), 400, 'Invalid progress')
            need(value.get('at') is None or (isinstance(value['at'], str) and len(value['at']) <= 64), 400, 'Invalid progress')
    queue_firebase_mark(uid, body.get('title'), field, value)
    return {'ok': True}


def queue_firebase_mark(uid, title, field, value):
    now = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
    firebase_state().change(uid, title, field, value, now, str(uuid.uuid4()), now if field == 'watched' and value else None)
    firebase_background(uid)


# ---------------------------------------------------------------- titles

@route('GET', '/api/bootstrap')
def bootstrap(h, q):
    if firebase_mode():
        return firebase_catalogue(h, q)
    c = db.connect()
    return {
        'platforms': [dict(r) for r in c.execute('SELECT * FROM platforms ORDER BY sort, name')],
        'tags': [dict(r) for r in c.execute(
            'SELECT t.id, t.kind, t.name, t.colour, COUNT(tt.title_id) n FROM tags t LEFT JOIN title_tags tt ON tt.tag_id=t.id '
            'GROUP BY t.id ORDER BY t.kind, t.name')],
        'titles': db.list_titles(c),
        'theme': db.get_setting('theme', 'dark'),
        'reviews_open': c.execute("SELECT COUNT(*) FROM reviews WHERE status='open'").fetchone()[0],
        'enrich': enrich.snapshot(),
        'today': datetime.now().strftime('%Y-%m-%d'),
        'services': [dict(r) for r in c.execute('SELECT * FROM services ORDER BY sort, name')],
        'lists': [dict(r, meta=json.loads(r['meta'] or '{}')) for r in c.execute('SELECT * FROM lists ORDER BY year, name')],
        # [list_id, title_id, position, status, note] keeps the payload small
        'list_items': [list(r) for r in c.execute('SELECT list_id, title_id, position, status, note FROM list_items ORDER BY list_id, position')],
    }


@route('GET', '/api/titles')
def titles(h, q):
    if firebase_mode():
        return firebase_catalogue(h, q)['titles']
    return db.list_titles(db.connect())


@route('GET', r'/api/titles/(\d+)')
def title_get(h, q, tid):
    if firebase_mode():
        return firebase_title(h, q, tid)
    t = db.get_title(db.connect(), int(tid))
    need(t, 404, 'Title not found')
    return t


@route('POST', '/api/titles')
def title_add(h, q):
    need(not firebase_mode(), 409, 'Add catalogue titles through Pipeline')
    body = h.json()
    tmdb = body.pop('tmdb', None)
    tags = body.pop('tags', None)
    with db.write_lock:
        c = db.connect()
        tid = db.insert_title(c, body, source='Added in app', tags=tags)
        if tmdb and tmdb.get('id'):
            _remember_pick(c, tid, tmdb.get('type'), tmdb['id'])
        c.commit()
    if tmdb and tmdb.get('id'):
        enrich.enqueue('apply_match', tid, tmdb.get('type'), tmdb['id'])
    else:
        enrich.enqueue('match', tid)
    return db.get_title(db.connect(), tid)


@route('PATCH', r'/api/titles/(\d+)')
def title_edit(h, q, tid):
    tid = int(tid)
    body = h.json()
    if firebase_mode():
        need(set(body) == {'interested'} and isinstance(body['interested'], bool), 409, 'Edit catalogue details through Pipeline')
        mid = remote_id(tid)
        need(mid is not None, 404, 'Title not found')
        queue_firebase_mark(firebase_active_uid(), mid, 'interested', body['interested'])
        return firebase_title(h, q, str(tid))
    with db.write_lock:
        c = db.connect()
        need(c.execute('SELECT 1 FROM titles WHERE id=?', (tid,)).fetchone(), 404, 'Title not found')
        db.update_title(c, tid, body)
        c.commit()
    return db.get_title(db.connect(), tid)


@route('DELETE', r'/api/titles/(\d+)')
def title_delete(h, q, tid):
    need(not firebase_mode(), 409, 'Remove catalogue titles through Pipeline')
    with db.write_lock:
        c = db.connect()
        c.execute('DELETE FROM images WHERE title_id=?', (int(tid),))
        n = c.execute('DELETE FROM titles WHERE id=?', (int(tid),)).rowcount
        c.commit()
    need(n, 404, 'Title not found')
    return {'deleted': int(tid)}


@route('POST', r'/api/titles/(\d+)/watched')
def title_watched(h, q, tid):
    body = h.json()
    if firebase_mode():
        need(isinstance(body.get('watched'), bool), 400, 'A true or false value is required')
        mid = remote_id(int(tid))
        need(mid is not None, 404, 'Title not found')
        queue_firebase_mark(firebase_active_uid(), mid, 'watched', body['watched'])
        return {'id': int(tid), 'watched': body['watched']}
    with db.write_lock:
        c = db.connect()
        db.update_title(c, int(tid), {'watched': bool(body.get('watched'))})
        c.commit()
    return {'id': int(tid), 'watched': bool(body.get('watched'))}


@route('POST', r'/api/titles/(\d+)/progress')
def title_progress(h, q, tid):
    """Where you are in a show. action: next (one more episode), set (season + episode), clear.
    Finishing the last episode of the last season marks the show watched."""
    tid = int(tid)
    body = h.json()
    action = body.get('action', 'set')
    if firebase_mode():
        uid = firebase_active_uid()
        mid = remote_id(tid)
        need(mid is not None, 404, 'Title not found')
        title = firebase_title(h, q, str(tid))
        need(title.get('type') == 'show', 400, 'Progress applies to shows')
        episodes = title.get('episodes') or []
        old = firebase_state().marks(uid).get(mid, {})
        previous = old.get('progress') or {}
        s, e = previous.get('season') or 0, previous.get('episode') or 0
        if action == 'clear':
            s, e = 0, 0
        elif action == 'next':
            if not s:
                s, e = 1, 1
            else:
                e += 1
                if episodes and s <= len(episodes) and e > (episodes[s - 1] or 0):
                    if s < len(episodes):
                        s, e = s + 1, 1
                    else:
                        e -= 1
        elif action == 'set':
            s, e = int(body.get('season') or 0), int(body.get('episode') or 0)
            if s and not e:
                e = 1
        else:
            raise HttpError(400, 'Unknown action')
        need(0 <= s <= 10000 and 0 <= e <= 100000, 400, 'Invalid season or episode')
        if episodes and s:
            need(s <= len(episodes), 400, 'Season exceeds the available episode counts')
            if episodes[s - 1]:
                need(e <= episodes[s - 1], 400, 'Episode exceeds the season length')
        now = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
        progress = {'season': s, 'episode': e, 'at': now} if s else None
        done = bool(episodes and s == len(episodes) and e and episodes[-1] and e >= episodes[-1])
        queue_firebase_mark(uid, mid, 'progress', progress)
        if done:
            queue_firebase_mark(uid, mid, 'watched', True)
        return {'id': tid, 'prog_season': s or None, 'prog_episode': e or None,
                'prog_at': now if s else None, 'watched': bool(done or old.get('watched')), 'finished': done}
    with db.write_lock:
        c = db.connect()
        r = c.execute('SELECT * FROM titles WHERE id=?', (tid,)).fetchone()
        need(r, 404, 'Title not found')
        eps = json.loads(r['episodes'] or '[]')
        s, e = r['prog_season'] or 0, r['prog_episode'] or 0
        if action == 'clear':
            s, e = 0, 0
        elif action == 'next':
            if not s:
                s, e = 1, 1
            else:
                e += 1
                if eps and s <= len(eps) and e > (eps[s - 1] or 0):
                    if s < len(eps):
                        s, e = s + 1, 1
                    else:
                        e -= 1   # already on the last episode
        elif action == 'set':
            s, e = int(body.get('season') or 0), int(body.get('episode') or 0)
            if s and not e:
                e = 1
        else:
            raise HttpError(400, 'Unknown action')
        if eps and s:
            need(s <= len(eps), 400, f'This show has {len(eps)} season{"s" if len(eps) != 1 else ""}')
            if eps[s - 1]:
                need(e <= eps[s - 1], 400, f'Season {s} has {eps[s - 1]} episodes')
        done = bool(eps and s == len(eps) and e and e >= (eps[-1] or 0) and eps[-1])
        upd = {'prog_season': s or None, 'prog_episode': e or None}
        if done:
            upd['watched'] = True
        db.update_title(c, tid, upd)
        c.commit()
        row = c.execute('SELECT prog_season, prog_episode, prog_at, watched FROM titles WHERE id=?', (tid,)).fetchone()
    return {'id': tid, 'prog_season': row['prog_season'], 'prog_episode': row['prog_episode'],
            'prog_at': row['prog_at'], 'watched': bool(row['watched']), 'finished': done}


@route('POST', r'/api/titles/(\d+)/rematch')
def title_rematch(h, q, tid):
    tid = int(tid)
    body = h.json()
    with db.write_lock:
        c = db.connect()
        c.execute("UPDATE titles SET match_status='pending', placeholder=0 WHERE id=?", (tid,))
        if body.get('tmdb_id'):
            _remember_pick(c, tid, body.get('tmdb_type'), body['tmdb_id'])
        c.commit()
    if body.get('tmdb_id'):
        enrich.enqueue('apply_match', tid, body.get('tmdb_type'), int(body['tmdb_id']))
    else:
        enrich.enqueue('match', tid)
    return {'queued': True}


@route('POST', r'/api/titles/(\d+)/refresh')
def title_refresh(h, q, tid):
    tid = int(tid)
    row = db.connect().execute('SELECT tmdb_type, tmdb_id FROM titles WHERE id=?', (tid,)).fetchone()
    need(row, 404, 'Title not found')
    if row['tmdb_id']:
        enrich.enqueue('apply_match', tid, row['tmdb_type'], row['tmdb_id'])
    else:
        enrich.enqueue('match', tid)
    return {'queued': True}


@route('POST', r'/api/titles/(\d+)/expand')
def title_expand(h, q, tid):
    body = h.json()
    need(body.get('collection_id'), 400, 'Pick a film series first')
    n = enrich.expand_collection(int(tid), int(body['collection_id']))
    return {'added': n}


def _remember_pick(c, tid, tmdb_type, tmdb_id):
    """Stores Prince's TMDB choice at once, so a restart before the fetch finishes cannot lose it."""
    c.execute('UPDATE titles SET tmdb_type=?, tmdb_id=? WHERE id=?', ('tv' if tmdb_type in ('tv', 'show') else 'movie', int(tmdb_id), tid))


@route('GET', r'/img/(\d+)')
def image(h, q, iid):
    row = db.connect().execute('SELECT mime, data FROM images WHERE id=?', (int(iid),)).fetchone()
    need(row, 404, 'Image not found')
    h.send_bytes(row['data'], row['mime'], cache=True)
    return None


# ---------------------------------------------------------------- TMDB lookups for the Add panel

@route('GET', '/api/tmdb/search')
def tmdb_search(h, q):
    query = (q.get('q') or '').strip()
    need(query, 400, 'Type a title to search')
    year = q.get('year')
    return enrich.search_tmdb(query, q.get('type') or None, int(year) if year and year.isdigit() else None, purpose='add-title search')


@route('GET', '/api/tmdb/preview')
def tmdb_preview(h, q):
    need(q.get('id'), 400, 'Missing id')
    return enrich.preview_tmdb(q.get('type'), int(q['id']))


@route('GET', '/api/tmdb/collections')
def tmdb_collections(h, q):
    need((q.get('q') or '').strip(), 400, 'Type a series name')
    return enrich.search_collections(q['q'].strip())


# ---------------------------------------------------------------- review list

@route('GET', '/api/reviews')
def reviews(h, q):
    c = db.connect()
    with db.write_lock:
        # A franchise suggestion is already answered once the title belongs to a franchise.
        c.execute("UPDATE reviews SET status='obsolete', resolved_at=? WHERE status='open' AND kind='franchise' AND EXISTS ("
                  "SELECT 1 FROM title_tags tt JOIN tags g ON g.id=tt.tag_id WHERE tt.title_id=reviews.title_id AND g.kind='franchise')",
                  (db.now(),))
        c.commit()
    out = []
    for r in c.execute(
            "SELECT r.*, t.title, t.type, t.years, t.platform, t.label, t.poster_id, t.match_candidates, t.platform_suggestion, "
            "o.title AS other_title, o.years AS other_years, o.platform AS other_platform, o.watched AS other_watched, t.watched "
            "FROM reviews r LEFT JOIN titles t ON t.id=r.title_id LEFT JOIN titles o ON o.id=r.other_id "
            "WHERE r.status='open' ORDER BY CASE r.kind WHEN 'match' THEN 0 WHEN 'placeholder' THEN 1 WHEN 'duplicate' THEN 2 "
            "WHEN 'platform' THEN 3 WHEN 'diff' THEN 4 ELSE 5 END, r.field, t.title"):
        d = dict(r)
        for k in ('mine', 'theirs', 'match_candidates', 'platform_suggestion'):
            if d.get(k) and d[k][:1] in '[{"':
                try:
                    d[k] = json.loads(d[k])
                except ValueError:
                    pass
        out.append(d)
    return out


def _resolve(c, rid, action, payload):
    r = c.execute('SELECT * FROM reviews WHERE id=?', (rid,)).fetchone()
    need(r and r['status'] == 'open', 404, 'This item was already handled')
    tid = r['title_id']
    after = None
    t = c.execute('SELECT * FROM titles WHERE id=?', (tid,)).fetchone()
    undo = {'action': action}   # what to put back if this decision is undone; None = cannot be undone
    if action == 'accept':
        theirs = r['theirs']
        if r['kind'] == 'diff':
            f = r['field']
            undo['value'] = json.loads(t['episodes'] or '[]') if f == 'episodes' else t[f]
            # Changing title, years or type closes the title's other open differences on those fields.
            undo['siblings'] = [x['id'] for x in c.execute(
                "SELECT id FROM reviews WHERE title_id=? AND status='open' AND kind='diff' AND field IN ('title','years','type') AND id<>?",
                (tid, rid))] if f in ('title', 'years', 'type') else []
            val = json.loads(theirs) if f == 'episodes' else theirs
            db.update_title(c, tid, {f: val})
        elif r['kind'] == 'platform':
            undo.update(platform=t['platform'], label=t['label'])
            s = json.loads(theirs)
            db.update_title(c, tid, {'platform': s['platform'], 'label': s.get('label')})
        elif r['kind'] == 'franchise':
            undo['had'] = bool(c.execute(
                "SELECT 1 FROM title_tags tt JOIN tags g ON g.id=tt.tag_id WHERE tt.title_id=? AND g.kind='franchise' AND g.name=? COLLATE NOCASE",
                (tid, theirs)).fetchone())
            undo['new_tag'] = not c.execute("SELECT 1 FROM tags WHERE kind='franchise' AND name=? COLLATE NOCASE", (theirs,)).fetchone()
            db.add_tags(c, tid, {'franchise': [theirs]})
        elif r['kind'] == 'duplicate':
            undo = None   # a merge deletes one of the two rows
            keep = int(payload.get('keep') or tid)
            drop = r['other_id'] if keep == tid else tid
            _merge(c, keep, drop)
        elif r['kind'] == 'match':
            undo = None   # TMDB data is filled in afterwards; use "Change TMDB match" instead
            need(payload.get('tmdb_id'), 400, 'Pick one of the matches')
            c.execute("UPDATE titles SET match_status='pending' WHERE id=?", (tid,))
            _remember_pick(c, tid, payload.get('tmdb_type'), payload['tmdb_id'])
            after = ('apply_match', tid, payload.get('tmdb_type'), int(payload['tmdb_id']))
        elif r['kind'] == 'placeholder':
            raise HttpError(400, 'Use "Expand into films" or edit the title instead')
        elif r['kind'] == 'trailer':   # Mark broken: the carousel stops using it and drops its trailer bonus
            undo['trailer_ok'] = t['trailer_ok']
            c.execute('UPDATE titles SET trailer_ok=0 WHERE id=?', (tid,))
    elif r['kind'] == 'match':
        undo['match_status'] = t['match_status']
        c.execute("UPDATE titles SET match_status='skipped' WHERE id=?", (tid,))
    elif r['kind'] == 'trailer':   # Keep: you checked it and it is fine
        undo['trailer_ok'] = t['trailer_ok']
        c.execute('UPDATE titles SET trailer_ok=1 WHERE id=?', (tid,))
    c.execute('UPDATE reviews SET status=?, resolved_at=?, undo=? WHERE id=?',
              ('accepted' if action == 'accept' else 'dismissed', db.now(), json.dumps(undo) if undo else None, rid))
    return after


def _undo(c, rid):
    """Puts back what a Review decision changed and reopens it."""
    r = c.execute('SELECT * FROM reviews WHERE id=?', (rid,)).fetchone()
    need(r and r['status'] != 'open' and r['undo'], 400, 'This one cannot be undone')
    u = json.loads(r['undo'])
    tid = r['title_id']
    need(c.execute('SELECT 1 FROM titles WHERE id=?', (tid,)).fetchone(), 404, 'Title not found')
    if u['action'] == 'accept':
        if r['kind'] == 'diff':
            db.update_title(c, tid, {r['field']: u['value']})
        elif r['kind'] == 'platform':
            db.update_title(c, tid, {'platform': u['platform'], 'label': u['label']})
        elif r['kind'] == 'franchise' and not u.get('had'):
            c.execute("DELETE FROM title_tags WHERE title_id=? AND tag_id IN (SELECT id FROM tags WHERE kind='franchise' AND name=? COLLATE NOCASE)",
                      (tid, r['theirs']))
            if u.get('new_tag'):   # the series was created by that decision; don't leave an empty universe behind
                c.execute("DELETE FROM tags WHERE kind='franchise' AND name=? COLLATE NOCASE "
                          'AND NOT EXISTS (SELECT 1 FROM title_tags tt WHERE tt.tag_id=tags.id)', (r['theirs'],))
    elif r['kind'] == 'match':
        c.execute('UPDATE titles SET match_status=? WHERE id=?', (u.get('match_status') or 'review', tid))
    if r['kind'] == 'trailer':
        c.execute('UPDATE titles SET trailer_ok=? WHERE id=?', (u.get('trailer_ok'), tid))
    ids = [rid] + [int(x) for x in u.get('siblings') or []]
    c.execute(f"UPDATE reviews SET status='open', resolved_at=NULL, undo=NULL WHERE id IN ({','.join('?' * len(ids))})", ids)


def _merge(c, keep, drop):
    k = c.execute('SELECT * FROM titles WHERE id=?', (keep,)).fetchone()
    d = c.execute('SELECT * FROM titles WHERE id=?', (drop,)).fetchone()
    need(k and d, 404, 'Title not found')
    c.execute('INSERT OR IGNORE INTO title_tags(title_id, tag_id) SELECT ?, tag_id FROM title_tags WHERE title_id=?', (keep, drop))
    notes = k['notes']
    if d['notes'] and d['notes'] not in notes:
        notes = (notes + ' · ' if notes else '') + d['notes']
    c.execute('UPDATE titles SET watched=MAX(watched,?), notes=?, platform=COALESCE(platform,?), '
              'rt_score=COALESCE(rt_score,?), interested=MAX(interested,?), india=COALESCE(india,?), updated_at=? WHERE id=?',
              (d['watched'], notes, d['platform'], d['rt_score'], d['interested'], d['india'], db.now(), keep))
    # Keep the dropped title's places on lists.
    c.execute('UPDATE OR IGNORE list_items SET title_id=? WHERE title_id=?', (keep, drop))
    c.execute('DELETE FROM titles WHERE id=?', (drop,))


@route('POST', r'/api/reviews/(\d+)/(accept|dismiss)')
def review_resolve(h, q, rid, action):
    payload = h.json()
    with db.write_lock:
        c = db.connect()
        after = _resolve(c, int(rid), action, payload)
        row = c.execute('SELECT undo FROM reviews WHERE id=?', (int(rid),)).fetchone()   # gone after a merge removed its title
        can_undo = bool(row and row['undo'])
        c.commit()
    if after:
        enrich.enqueue(*after)
    return {'ok': True, 'undo': can_undo}


@route('POST', '/api/reviews/bulk')
def review_bulk(h, q):
    body = h.json()
    action = body.get('action')
    need(action in ('accept', 'dismiss'), 400, 'Unknown action')
    done, failed = 0, []
    with db.write_lock:
        c = db.connect()
        ids = []
        for rid in body.get('ids') or []:
            try:
                _resolve(c, int(rid), action, {})
                done += 1
                ids.append(int(rid))
            except (HttpError, ValueError) as e:
                failed.append({'id': rid, 'error': str(e)})
        c.commit()
    return {'done': done, 'failed': failed, 'ids': ids}


@route('POST', '/api/reviews/undo')
def review_undo(h, q):
    body = h.json()
    done, failed = 0, []
    with db.write_lock:
        c = db.connect()
        for rid in reversed(body.get('ids') or []):
            try:
                _undo(c, int(rid))
                done += 1
            except (HttpError, ValueError) as e:
                failed.append({'id': rid, 'error': str(e)})
        c.commit()
    return {'done': done, 'failed': failed}


# ---------------------------------------------------------------- settings, APIs, monitor

def _backups():
    BACKUPS.mkdir(parents=True, exist_ok=True)
    return [{'name': p.name, 'bytes': p.stat().st_size, 'kind': 'full' if p.suffix == '.db' else 'json'}
            for p in sorted(BACKUPS.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True) if p.suffix in ('.db', '.json')]


@route('GET', '/api/settings')
def settings(h, q):
    c = db.connect()
    counts = c.execute("SELECT COUNT(*) n, SUM(watched) w, SUM(match_status='matched') matched, SUM(poster_id IS NOT NULL) posters "
                       'FROM titles').fetchone()
    img = c.execute('SELECT COUNT(*) n, COALESCE(SUM(LENGTH(data)),0) bytes FROM images').fetchone()
    return {
        'theme': db.get_setting('theme', 'dark'),
        'apis': apis.api_overview(),
        'enrich': enrich.snapshot(),
        'db': {'path': str(db.DB_PATH), 'bytes': db.DB_PATH.stat().st_size if db.DB_PATH.exists() else 0,
               'titles': counts['n'], 'watched': counts['w'] or 0, 'matched': counts['matched'] or 0,
               'posters': counts['posters'] or 0, 'images': img['n'], 'image_bytes': img['bytes']},
        'backups': _backups(),
        'platforms': [dict(r) for r in c.execute(
            'SELECT p.*, COUNT(t.id) n FROM platforms p LEFT JOIN titles t ON t.platform=p.slug GROUP BY p.slug ORDER BY p.sort, p.name')],
        'tags': [dict(r) for r in c.execute(
            'SELECT t.id, t.kind, t.name, t.colour, COUNT(tt.title_id) n FROM tags t LEFT JOIN title_tags tt ON tt.tag_id=t.id '
            'GROUP BY t.id ORDER BY t.kind, t.name')],
    }


@route('POST', '/api/settings')
def settings_save(h, q):
    body = h.json()
    if 'theme' in body:
        need(body['theme'] in ('dark', 'light'), 400, 'Theme must be dark or light')
        db.set_setting('theme', body['theme'])
    return {'ok': True}


@route('POST', r'/api/apis/(tmdb|tvmaze|trakt)/enabled')
def api_enable(h, q, api):
    db.set_api_enabled(api, bool(h.json().get('enabled')))
    return {'api': api, 'enabled': db.api_enabled(api)}


@route('POST', r'/api/apis/(tmdb|tvmaze|trakt)/test')
def api_test(h, q, api):
    started = time.monotonic()
    try:
        apis.test_api(api)
        return {'ok': True, 'ms': int((time.monotonic() - started) * 1000)}
    except (apis.ApiDisabled, apis.ApiMissingKey, apis.ApiError) as e:
        return {'ok': False, 'error': str(e)}


@route('GET', '/api/monitor')
def monitor(h, q):
    return apis.monitor(q.get('window') or '24h', q.get('api') or None, int(q.get('limit') or 200))


@route('DELETE', '/api/monitor')
def monitor_clear(h, q):
    with db.write_lock:
        c = db.connect()
        n = c.execute('DELETE FROM api_calls').rowcount
        c.commit()
    return {'cleared': n}


@route('POST', '/api/sync')
def sync(h, q):
    what = h.json().get('what', 'all')
    need(what in ('all', 'new', 'airing'), 400, 'Unknown sync')
    if what == 'all':
        enrich.queue_full_refresh()
    elif what == 'new':
        enrich.enqueue('all', False)
    else:
        enrich.enqueue('airing')
    return {'queued': what}


@route('GET', '/api/status')
def status(h, q):
    if firebase_mode():
        paths = (Path.home() / 'Desktop/Medusa/Pipeline/Medusa.db', db.DATA / 'firebase-state.db', db.DATA / 'firebase-accounts.json')
        version = ':'.join(str(path.stat().st_mtime_ns if path.exists() else 0) for path in paths)
        return {'enrich': enrich.snapshot(), 'reviews_open': 0, 'version': version, 'images': 0}
    c = db.connect()
    return {'enrich': enrich.snapshot(),
            'reviews_open': c.execute("SELECT COUNT(*) FROM reviews WHERE status='open'").fetchone()[0],
            'version': c.execute('SELECT MAX(updated_at) FROM titles').fetchone()[0],
            'images': c.execute('SELECT COUNT(*) FROM images').fetchone()[0]}


# ---------------------------------------------------------------- platforms and tags

@route('POST', '/api/platforms')
def platform_add(h, q):
    body = h.json()
    name = (body.get('name') or '').strip()
    need(name, 400, 'Platform name is required')
    slug = re.sub(r'[^a-z0-9]+', '-', (body.get('slug') or name).lower()).strip('-')
    colour = body.get('colour') or '#9AA0B4'
    need(re.fullmatch(r'#[0-9A-Fa-f]{6}', colour), 400, 'Colour must look like #A06BFF')
    icon = _fetch_platform_icon(slug, body.get('icon_slug') or slug)
    with db.write_lock:
        c = db.connect()
        need(not c.execute('SELECT 1 FROM platforms WHERE slug=?', (slug,)).fetchone(), 400, 'That platform already exists')
        sort = c.execute('SELECT COALESCE(MAX(sort),0)+1 FROM platforms').fetchone()[0]
        c.execute('INSERT INTO platforms(slug,name,colour,icon,icon_mono,sort) VALUES(?,?,?,?,0,?)', (slug, name, colour, icon, sort))
        c.commit()
    return {'slug': slug, 'icon': icon}


def _fetch_platform_icon(slug, icon_slug):
    """Caches a logo from dashboardicons.com (or selfh.st) for a new platform. Returns the file name or None."""
    import urllib.request
    for base in ('https://cdn.jsdelivr.net/gh/homarr-labs/dashboard-icons/svg/', 'https://cdn.jsdelivr.net/gh/selfhst/icons/svg/'):
        try:
            with urllib.request.urlopen(base + icon_slug + '.svg', timeout=10) as r:
                data = r.read()
            if data.lstrip().startswith(b'<svg') or b'<svg' in data[:300]:
                name = f'{slug}.svg'
                (PUBLIC / 'icons' / name).write_bytes(data)
                return name
        except Exception:
            continue
    return None


@route('PATCH', r'/api/platforms/([a-z0-9-]+)')
def platform_edit(h, q, slug):
    body = h.json()
    with db.write_lock:
        c = db.connect()
        if 'name' in body:
            need((body['name'] or '').strip(), 400, 'Platform name is required')
            c.execute('UPDATE platforms SET name=? WHERE slug=?', (body['name'].strip(), slug))
        if 'colour' in body:
            need(re.fullmatch(r'#[0-9A-Fa-f]{6}', body['colour'] or ''), 400, 'Colour must look like #A06BFF')
            c.execute('UPDATE platforms SET colour=? WHERE slug=?', (body['colour'], slug))
        c.commit()
    return {'ok': True}


@route('DELETE', r'/api/platforms/([a-z0-9-]+)')
def platform_delete(h, q, slug):
    with db.write_lock:
        c = db.connect()
        n = c.execute('SELECT COUNT(*) FROM titles WHERE platform=?', (slug,)).fetchone()[0]
        need(n == 0, 400, f'{n} titles still use this platform. Move them first.')
        c.execute('DELETE FROM platforms WHERE slug=?', (slug,))
        c.commit()
    return {'ok': True}


@route('PATCH', r'/api/tags/(\d+)')
def tag_edit(h, q, tid):
    body = h.json()
    with db.write_lock:
        c = db.connect()
        if body.get('name'):
            try:
                c.execute('UPDATE tags SET name=? WHERE id=?', (body['name'].strip(), int(tid)))
            except sqlite3.IntegrityError:
                raise HttpError(400, 'A tag with that name already exists')
        if body.get('colour'):
            need(re.fullmatch(r'#[0-9A-Fa-f]{6}', body['colour']), 400, 'Colour must look like #A06BFF')
            c.execute('UPDATE tags SET colour=? WHERE id=?', (body['colour'], int(tid)))
        c.commit()
    return {'ok': True}


@route('DELETE', r'/api/tags/(\d+)')
def tag_delete(h, q, tid):
    with db.write_lock:
        c = db.connect()
        c.execute('DELETE FROM tags WHERE id=?', (int(tid),))
        c.commit()
    return {'ok': True}


# ---------------------------------------------------------------- export and backups

def export_data():
    c = db.connect()
    tags = db.tags_for(c)
    items = []
    for r in c.execute('SELECT * FROM titles ORDER BY platform, type, title'):
        d = db.row_to_dict(r, tags)
        for k in ('poster_id', 'backdrop_id', 'match_candidates'):
            d.pop(k, None)
        items.append(d)
    return {
        'exported': datetime.now().strftime('%Y-%m-%dT%H:%M:%S'),
        'app': 'Medusa', 'note': 'Data only. Cover art lives in the database; use Full backup to keep it.',
        'count': len(items),
        'platforms': [dict(r) for r in c.execute('SELECT slug,name,colour,sort FROM platforms ORDER BY sort')],
        'tags': [dict(r) for r in c.execute('SELECT kind,name,colour FROM tags ORDER BY kind,name')],
        'open_reviews': [dict(r) for r in c.execute("SELECT title_id,kind,field,mine,theirs,source,other_id FROM reviews WHERE status='open'")],
        'services': [dict(r) for r in c.execute('SELECT * FROM services ORDER BY sort, name')],
        'lists': [dict(r) for r in c.execute('SELECT id,slug,name,kind,year,genre,meta FROM lists ORDER BY year, name')],
        'list_items': [dict(r) for r in c.execute('SELECT list_id,title_id,position,status,note FROM list_items ORDER BY list_id, position')],
        'items': items,
    }


@route('GET', '/api/export')
def export(h, q):
    name = f'medusa-export-{datetime.now():%Y-%m-%d}.json'
    h.send_bytes(json.dumps(export_data(), ensure_ascii=False, indent=1).encode(), 'application/json', download=name)
    return None


def write_json_backup(prefix='auto'):
    BACKUPS.mkdir(parents=True, exist_ok=True)
    path = BACKUPS / f'{prefix}-{datetime.now():%Y%m%d-%H%M%S}.json'
    path.write_text(json.dumps(export_data(), ensure_ascii=False, indent=1))
    autos = sorted(BACKUPS.glob('auto-*.json'))
    for old in autos[:-AUTO_BACKUPS_KEPT]:
        old.unlink()
    return path


@route('POST', '/api/backup')
def backup_full(h, q):
    BACKUPS.mkdir(parents=True, exist_ok=True)
    path = BACKUPS / f'full-{datetime.now():%Y%m%d-%H%M%S}.db'
    dest = sqlite3.connect(path)
    with db.write_lock:
        db.connect().backup(dest)
    dest.execute('PRAGMA journal_mode=DELETE')   # one self-contained file, no -wal/-shm companions
    dest.close()
    return {'name': path.name, 'bytes': path.stat().st_size}


@route('GET', r'/api/backups/([A-Za-z0-9._-]+)')
def backup_download(h, q, name):
    path = BACKUPS / name
    need(path.is_file() and path.parent == BACKUPS, 404, 'Backup not found')
    h.send_bytes(path.read_bytes(), 'application/octet-stream' if name.endswith('.db') else 'application/json', download=name)
    return None


# ---------------------------------------------------------------- database browser (Settings > Database)

TABLE_NOTES = {
    'titles': 'Every film and show, with your ticks and what TMDB filled in',
    'tags': 'Franchises, genres and studios',
    'title_tags': 'Which title has which tag',
    'lists': 'Curated lists, such as Horror 2025',
    'list_items': 'Which title is on which list, and in what position',
    'services': 'Indian streaming services, and which are free with ads',
    'platforms': 'Platforms a title can premiere on',
    'reviews': 'Questions for you in Review, open and answered',
    'images': 'Posters and backdrops, stored inside the database',
    'settings': 'App settings, such as the theme',
    'meta': 'Housekeeping: database version and when it was first filled',
    'api_calls': 'Log of every call to TMDB, TVmaze and Trakt',
    'api_settings': 'Which outside services are switched on',
}


def _db_tables(c):
    return [r['name'] for r in c.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]


def _db_cols(c, table):
    need(table in _db_tables(c), 404, 'No such table')
    return [{'name': r['name'], 'type': (r['type'] or '').upper(), 'pk': bool(r['pk']), 'notnull': bool(r['notnull'])}
            for r in c.execute(f'PRAGMA table_info("{table}")')]


def _db_value(v, full=False, cut=200):
    if isinstance(v, (bytes, memoryview)):
        return {'blob': len(v)}
    if isinstance(v, str) and not full and len(v) > cut:
        return v[:cut] + '…'
    return v


@route('GET', '/api/db/tables')
def db_tables(h, q):
    c = db.connect()
    out = []
    for t in _db_tables(c):
        out.append({'name': t, 'rows': c.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0],
                    'columns': _db_cols(c, t), 'note': TABLE_NOTES.get(t, '')})
    return {'path': str(db.DB_PATH), 'bytes': db.DB_PATH.stat().st_size, 'sqlite': sqlite3.sqlite_version, 'tables': out}


@route('GET', '/api/db/rows')
def db_rows(h, q):
    c = db.connect()
    table = q.get('table', '')
    cols = _db_cols(c, table)
    names = [x['name'] for x in cols]
    blob = {x['name'] for x in cols if 'BLOB' in x['type']}
    sort, direction = q.get('sort'), ('DESC' if q.get('dir') == 'desc' else 'ASC')
    order = f'"{sort}" {direction}, rowid' if sort in names else 'rowid'
    # all=1: the whole table in one go (the Database page sorts and filters it in the browser); long text is cut at 2,000 characters.
    whole = q.get('all') == '1'
    limit = -1 if whole else min(max(int(q.get('limit') or 50), 1), 200)
    offset = 0 if whole else max(int(q.get('offset') or 0), 0)
    cut = 2000 if whole else 200
    # Image data is never sent to the page: only its size.
    sel = ', '.join(f'length("{n}") AS "{n}"' if n in blob else f'"{n}"' for n in names)
    where, params = '', []
    term = (q.get('q') or '').strip()
    if term:
        like = '%' + term.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
        search = [n for n in names if n not in blob]
        where = 'WHERE ' + ' OR '.join(f'CAST("{n}" AS TEXT) LIKE ? ESCAPE \'\\\'' for n in search)
        params = [like] * len(search)
    total = c.execute(f'SELECT COUNT(*) FROM "{table}" {where}', params).fetchone()[0]
    rows = []
    for r in c.execute(f'SELECT rowid AS __rowid, {sel} FROM "{table}" {where} ORDER BY {order} LIMIT ? OFFSET ?', (*params, limit, offset)):
        rows.append({'rowid': r['__rowid'], 'cells': [{'blob': r[n]} if n in blob and r[n] is not None else _db_value(r[n], cut=cut) for n in names]})
    return {'table': table, 'columns': cols, 'rows': rows, 'total': total, 'offset': offset, 'limit': limit}


@route('GET', '/api/db/row')
def db_row(h, q):
    c = db.connect()
    table = q.get('table', '')
    cols = _db_cols(c, table)
    r = c.execute(f'SELECT * FROM "{table}" WHERE rowid=?', (int(q.get('rowid') or 0),)).fetchone()
    need(r, 404, 'That row is gone')
    return {'table': table, 'rowid': int(q['rowid']), 'columns': cols, 'cells': [_db_value(r[x['name']], full=True) for x in cols]}


@route('POST', '/api/db/query')
def db_query(h, q):
    """Runs one read-only statement. The connection itself is read-only, so nothing here can change the data."""
    sql = (h.json().get('sql') or '').strip().rstrip(';').strip()
    need(sql, 400, 'Type a question in SQL first')
    conn = sqlite3.connect(db.DB_PATH.as_uri() + '?mode=ro', uri=True, timeout=5)
    deadline = time.monotonic() + 5
    conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 20000)
    started = time.monotonic()
    try:
        cur = conn.execute(sql)
        cols = [d[0] for d in cur.description or []]
        rows = cur.fetchmany(501)
    except sqlite3.Error as e:
        msg = str(e)
        if 'readonly' in msg:
            msg = 'This box only reads. To change a value, switch on Edit mode and click a row.'
        elif 'interrupted' in msg:
            msg = 'That took longer than 5 seconds, so it was stopped.'
        elif 'one statement' in msg:
            msg = 'One statement at a time, please.'
        raise HttpError(400, msg)
    finally:
        conn.close()
    return {'columns': cols, 'rows': [[_db_value(v) for v in r] for r in rows[:500]], 'more': len(rows) > 500,
            'ms': round((time.monotonic() - started) * 1000)}


@route('POST', '/api/db/cell')
def db_cell(h, q):
    """Changes one value in one row. Used by Edit mode in the database browser."""
    b = h.json()
    table, col, value = b.get('table', ''), b.get('column'), b.get('value')
    rowid = int(b.get('rowid') or 0)
    with db.write_lock:
        c = db.connect()
        meta = next((x for x in _db_cols(c, table) if x['name'] == col), None)
        need(meta, 400, 'No such column')
        need(not meta['pk'], 400, 'The id of a row cannot be changed')
        need('BLOB' not in meta['type'], 400, 'Images cannot be edited here')
        need(value is None or (isinstance(value, (str, int, float)) and not isinstance(value, bool)), 400, 'Unsupported value')
        if isinstance(value, str) and meta['type'] in ('INTEGER', 'REAL') and value.strip() != '':
            try:
                value = int(value) if meta['type'] == 'INTEGER' else float(value)
            except ValueError:
                raise HttpError(400, f'{col} needs a number')
        if value is None or (value == '' and meta['type'] in ('INTEGER', 'REAL')):
            need(not meta['notnull'], 400, f'{col} cannot be empty')
            value = None
        old = c.execute(f'SELECT "{col}" FROM "{table}" WHERE rowid=?', (rowid,)).fetchone()
        need(old, 404, 'That row is gone')
        try:
            c.execute(f'UPDATE "{table}" SET "{col}"=? WHERE rowid=?', (value, rowid))
            if table == 'titles':
                if col == 'title':
                    need(isinstance(value, str) and value.strip(), 400, 'A title cannot be empty')
                    c.execute('UPDATE titles SET norm=? WHERE rowid=?', (db.normalise(value), rowid))
                if col != 'updated_at':
                    c.execute('UPDATE titles SET updated_at=? WHERE rowid=?', (db.now(), rowid))
        except (sqlite3.IntegrityError, HttpError) as e:
            c.rollback()
            raise HttpError(400, f'The database refused that value: {e}' if isinstance(e, sqlite3.Error) else str(e))
        c.commit()
    return {'old': _db_value(old[0], full=True), 'value': value}


@route('POST', '/api/db/reveal')
def db_reveal(h, q):
    subprocess.run(['/usr/bin/open', '-R', str(db.DB_PATH)], check=False, timeout=10)
    return {'ok': True}


@route('POST', '/api/trailer/report')
def trailer_report(h, q):
    """The carousel reports each trailer attempt: played, nostart, nocontact, stalled or error (with YouTube's code)."""
    b = h.json()
    tid, key, outcome = int(b.get('title_id') or 0), str(b.get('key') or '')[:20], str(b.get('outcome') or '')
    need(tid and key and outcome in ('played', 'nostart', 'nocontact', 'stalled', 'error'), 400, 'Bad report')
    code = b.get('code')
    code = int(code) if isinstance(code, (int, float)) or (isinstance(code, str) and code.isdigit()) else None
    def work():   # the YouTube double-check can take a moment, so it runs off the request
        with db.write_lock:
            c = db.connect()
            trailers.record(c, tid, key, outcome, code)
            c.commit()
    threading.Thread(target=work, daemon=True).start()
    return {'ok': True}


@route('GET', '/api/health')
def health(h, q):
    return {'ok': True}



# ---------------------------------------------------------------- HTTP plumbing

class Handler(BaseHTTPRequestHandler):
    server_version = 'Medusa/1.0'

    def log_message(self, fmt, *args):
        pass   # keep the Terminal window readable

    def json(self):
        n = int(self.headers.get('Content-Length') or 0)
        if not n:
            return {}
        try:
            data = json.loads(self.rfile.read(n))
        except ValueError:
            raise HttpError(400, 'Invalid JSON')
        need(isinstance(data, dict), 400, 'Expected a JSON object')
        return data

    def send_bytes(self, data, ctype, cache=False, download=None):
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'public, max-age=31536000, immutable' if cache else 'no-store')
        if download:
            self.send_header('Content-Disposition', f'attachment; filename="{download}"')
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, obj, status=200):
        data = json.dumps(obj, ensure_ascii=False, default=str).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def _same_origin(self):
        """Writes are accepted only from the app's own page, never from other websites."""
        origin = self.headers.get('Origin')
        if origin is None:
            return True
        return re.fullmatch(r'http://(localhost|127\.0\.0\.1):%d' % self.server.server_port, origin) is not None

    def _dispatch(self, method):
        url = urlsplit(self.path)
        path = url.path
        q = {k: v[-1] for k, v in parse_qs(url.query).items()}
        if path.startswith('/api/') or path.startswith('/img/'):
            if method != 'GET' and not self._same_origin():
                return self.send_json({'error': 'Cross-site request blocked'}, 403)
            if method != 'GET' and firebase_mode() and not firebase_write_allowed(method, path):
                return self.send_json({'error': 'Catalogue management is handled in Pipeline'}, 409)
            for m, rx, fn in ROUTES:
                if m == method:
                    hit = rx.match(path)
                    if hit:
                        try:
                            result = fn(self, q, *hit.groups())
                            if result is not None:
                                self.send_json(result)
                        except HttpError as e:
                            self.send_json({'error': str(e)}, e.status)
                        except ValueError as e:
                            self.send_json({'error': str(e)}, 400)
                        except (apis.ApiDisabled, apis.ApiMissingKey) as e:
                            self.send_json({'error': str(e)}, 409)
                        except apis.ApiError as e:
                            self.send_json({'error': f'The API answered: {e}'}, 502)
                        except BrokenPipeError:
                            pass
                        except Exception as e:
                            traceback.print_exc()
                            self.send_json({'error': f'Something went wrong: {type(e).__name__}'}, 500)
                        finally:
                            # A request that failed halfway must not keep its write open: that locks the database for everyone.
                            conn = getattr(db._local, 'conn', None)
                            if conn is not None and conn.in_transaction:
                                conn.rollback()
                        return
            return self.send_json({'error': 'Not found'}, 404)
        if method != 'GET':
            return self.send_json({'error': 'Not found'}, 404)
        return self._static(path)

    def _static(self, path):
        rel = path.lstrip('/') or 'index.html'
        target = (PUBLIC / rel).resolve()
        if not str(target).startswith(str(PUBLIC.resolve())) or not target.is_file():
            target = PUBLIC / 'index.html'   # single-page app routes such as /settings
        ctype = mimetypes.guess_type(str(target))[0] or 'application/octet-stream'
        if ctype.startswith('text/') or ctype in ('application/javascript', 'image/svg+xml'):
            ctype += '; charset=utf-8'
        data = target.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._dispatch('GET')

    def do_POST(self):
        self._dispatch('POST')

    def do_PATCH(self):
        self._dispatch('PATCH')

    def do_DELETE(self):
        self._dispatch('DELETE')


def _watch_parent(ppid, server):
    """Stops the server when the Terminal window that started it is closed."""
    while True:
        time.sleep(2)
        try:
            os.kill(ppid, 0)
        except OSError:
            print('Launcher closed. Stopping Medusa.', flush=True)
            threading.Thread(target=server.shutdown, daemon=True).start()
            return


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=4321)
    ap.add_argument('--parent-pid', type=int, default=None)
    ap.add_argument('--no-worker', action='store_true', help='do not start background enrichment (tests)')
    args = ap.parse_args()

    mimetypes.add_type('application/javascript', '.js')
    mimetypes.add_type('font/woff2', '.woff2')
    mimetypes.add_type('image/svg+xml', '.svg')

    first = db.init()
    print('First run: database created and seeded from collection.json and the Notion lists.' if first
          else 'Database loaded: your edits are kept.', flush=True)
    try:
        write_json_backup()
    except Exception as e:
        print(f'Automatic backup skipped: {e}', flush=True)

    try:
        server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    except OSError:
        print(f'Port {args.port} is already in use. Is Medusa already open in another window?', flush=True)
        sys.exit(2)
    active_firebase = firebase_accounts.read().get('active')
    if active_firebase:
        start_firebase_watcher(active_firebase)
    server.daemon_threads = True
    if args.parent_pid:
        threading.Thread(target=_watch_parent, args=(args.parent_pid, server), daemon=True).start()
    if not args.no_worker and not firebase_mode():
        enrich.start()
    for api in apis.API_INFO:
        ks = apis.key_state(api)
        if ks == 'missing':
            print(f'Note: {apis.API_INFO[api]["name"]} key is missing in config/keys.env, so it is paused.', flush=True)
    print(f'Medusa is running at http://localhost:{args.port}', flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        stop_firebase_watcher()
        server.server_close()
        print('Stopped.', flush=True)


if __name__ == '__main__':
    main()
