"""Durable per-account changes, independent of network availability."""
import json
import re
import threading
from datetime import datetime, timezone

from .pipeline_catalogue import local_id


def _instant(value):
    match = re.fullmatch(r'(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})', value)
    if not match:
        raise ValueError('Invalid timezone-aware timestamp')
    offset = '+00:00' if match.group(3) == 'Z' else match.group(3)
    stamp = datetime.fromisoformat(match.group(1) + offset).astimezone(timezone.utc)
    delta = stamp - datetime(1970, 1, 1, tzinfo=timezone.utc)
    return delta.days * 86400 + delta.seconds, int((match.group(2) or '').ljust(9, '0'))


class Outbox:
    def __init__(self, db):
        self.db = db
        self.lock = threading.RLock()
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS firebase_outbox ('
                       'uid TEXT NOT NULL, title TEXT NOT NULL, field TEXT NOT NULL, '
                       'value TEXT NOT NULL, watched_at TEXT, changed_at TEXT NOT NULL, '
                       'operation_id TEXT NOT NULL, PRIMARY KEY(uid,title,field))')

    def enqueue(self, uid, title, field, value, changed_at, operation_id, watched_at=None):
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', uid or '') or local_id(title) is None:
            raise ValueError('Invalid profile or title ID')
        if field not in ('watched', 'interested', 'progress'):
            raise ValueError('Invalid field')
        if field in ('watched', 'interested') and not isinstance(value, bool):
            raise ValueError('Expected a boolean')
        if field == 'progress' and value is not None and not isinstance(value, dict):
            raise ValueError('Expected progress data')
        if not operation_id or len(operation_id) > 128 or (field != 'watched' and watched_at is not None):
            raise ValueError('Invalid operation')
        incoming_key = (_instant(changed_at), operation_id)
        encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        with self.lock, self.db:
            old = self.db.execute('SELECT value,watched_at,changed_at,operation_id FROM firebase_outbox '
                                  'WHERE uid=? AND title=? AND field=?', (uid, title, field)).fetchone()
            if old:
                old_key = (_instant(old[2]), old[3])
                if old_key == incoming_key and (old[0] != encoded or old[1] != watched_at):
                    raise ValueError('Conflicting values share an operation ID')
                if old_key >= incoming_key:
                    return
            self.db.execute('INSERT INTO firebase_outbox VALUES (?,?,?,?,?,?,?) '
                            'ON CONFLICT(uid,title,field) DO UPDATE SET value=excluded.value, '
                            'watched_at=excluded.watched_at, changed_at=excluded.changed_at, operation_id=excluded.operation_id',
                            (uid, title, field, encoded, watched_at, changed_at, operation_id))

    def pending(self, uid):
        with self.lock:
            rows = self.db.execute('SELECT title,field,value,watched_at,changed_at,operation_id FROM firebase_outbox '
                                   'WHERE uid=? ORDER BY rowid', (uid,)).fetchall()
        return [dict(title=r[0], field=r[1], value=json.loads(r[2]), watched_at=r[3],
                     changed_at=r[4], operation_id=r[5]) for r in rows]

    def flush(self, uid, send):
        for item in self.pending(uid):
            send(item)
            with self.lock, self.db:
                self.db.execute('DELETE FROM firebase_outbox WHERE uid=? AND title=? AND field=? AND operation_id=?',
                                (uid, item['title'], item['field'], item['operation_id']))
