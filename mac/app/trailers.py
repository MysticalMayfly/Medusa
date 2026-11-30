"""Trailers that may not play: checking them and raising Review items. Nothing here changes how often a title is
picked or whether its trailer is used; only "Mark broken" in Review does that (titles.trailer_ok = 0).

Rules (no false reports):
- A Review item is raised on proof only: YouTube's own error (2, 100, 101, 150) confirmed by YouTube's oEmbed page,
  or an oEmbed check that says the video is gone or can't be embedded, or a trailer that didn't start on 3 different days.
- "No contact" with the player, slow starts and stalls are recorded but never reported on their own.

Usage: python3 -m app.trailers        checks every trailer once (safe to rerun; kept ones are skipped)
"""
import json, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime

from . import db

HARD = {2: 'the video ID is not valid', 100: 'the video is removed or private', 101: 'embedding is not allowed',
        150: 'embedding is not allowed', 5: 'the player could not play it'}


def check_embed(key):
    """YouTube's oEmbed page: 'ok', 'gone' (removed, private or invalid), 'no_embed' (owner blocks embedding), or 'unknown'."""
    url = 'https://www.youtube.com/oembed?' + urllib.parse.urlencode({'url': f'https://www.youtube.com/watch?v={key}', 'format': 'json'})
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Medusa/1.0 (personal)'}), timeout=15) as r:
            return 'ok' if r.status == 200 else 'unknown'
    except urllib.error.HTTPError as e:
        return 'no_embed' if e.code in (401, 403) else 'gone' if e.code in (400, 404) else 'unknown'
    except Exception:
        return 'unknown'


REASON = {'gone': 'YouTube says the video is removed, private or not valid', 'no_embed': 'YouTube says the owner doesn’t allow it to play outside youtube.com'}


def raise_review(c, tid, key, reason, evidence, hard):
    """One open item per title and trailer. A trailer you kept is only raised again on hard proof, and only once."""
    if c.execute("SELECT 1 FROM titles WHERE id=? AND trailer_key=? AND COALESCE(trailer_ok, -1) <> 0", (tid, key)).fetchone() is None:
        return False
    prev = c.execute("SELECT status, source FROM reviews WHERE title_id=? AND kind='trailer' AND mine=? ORDER BY id DESC", (tid, key)).fetchall()
    if any(p['status'] == 'open' for p in prev):
        return False
    if any(p['status'] == 'dismissed' for p in prev) and (not hard or any(p['status'] == 'dismissed' and p['source'] == 'hard' for p in prev)):
        return False
    c.execute("INSERT INTO reviews(title_id, kind, field, mine, theirs, source, status, created_at) VALUES(?, 'trailer', 'trailer', ?, ?, ?, 'open', ?)",
              (tid, key, json.dumps({'reason': reason, **evidence}), 'hard' if hard else 'pattern', db.now()))
    return True


def record(c, tid, key, outcome, code=None):
    """One play attempt from the carousel. Returns what was concluded."""
    c.execute('INSERT INTO trailer_attempts(title_id, key, at, day, outcome, code) VALUES(?,?,?,?,?,?)',
              (tid, key, db.now(), datetime.now().strftime('%Y-%m-%d'), outcome, code))
    if outcome == 'error' and code in HARD:
        verdict = check_embed(key)          # double-check with YouTube before saying anything
        if verdict in ('gone', 'no_embed'):
            return 'reported' if raise_review(c, tid, key, REASON[verdict], {'code': code, 'player': HARD[code], 'check': verdict}, True) else 'known'
        return 'temporary'                  # YouTube's page says it is fine: not reported
    if outcome == 'nostart':
        last_ok = c.execute("SELECT MAX(day) FROM trailer_attempts WHERE title_id=? AND key=? AND outcome='played'", (tid, key)).fetchone()[0] or ''
        days = [r[0] for r in c.execute("SELECT DISTINCT day FROM trailer_attempts WHERE title_id=? AND key=? AND outcome='nostart' AND day > ? ORDER BY day",
                                        (tid, key, last_ok))]
        if len(days) >= 3:
            return 'reported' if raise_review(c, tid, key, 'It didn’t start in the carousel on 3 different days', {'days': days}, False) else 'known'
    return 'noted'


def main():
    c = db.connect()
    with db.write_lock:
        db.migrate(c); c.commit()
    rows = c.execute("SELECT id, title, trailer_key FROM titles WHERE trailer_key IS NOT NULL AND trailer_ok IS NULL ORDER BY id").fetchall()
    print(datetime.now().strftime('%H:%M:%S'), f'Trailers: checking {len(rows)} on YouTube', flush=True)
    counts = {}
    for i, r in enumerate(rows):
        v = check_embed(r['trailer_key'])
        counts[v] = counts.get(v, 0) + 1
        if v in ('gone', 'no_embed'):
            with db.write_lock:
                raise_review(c, r['id'], r['trailer_key'], REASON[v], {'check': v}, True); c.commit()
        if i % 200 == 0:
            print(datetime.now().strftime('%H:%M:%S'), f'Trailers: {i}/{len(rows)} {counts}', flush=True)
        time.sleep(0.15)
    print(datetime.now().strftime('%H:%M:%S'), 'Trailers: done', counts, flush=True)


if __name__ == '__main__':
    main()
