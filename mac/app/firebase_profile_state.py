"""Atomic, offline-first profile state and outbox for the Mac."""
import contextlib
import json
import os
import sqlite3
import threading
from pathlib import Path

from .firebase_auth import Keychain
from .firebase_marks import merge_mark
from .firebase_outbox import Outbox, _instant
from .pipeline_catalogue import local_id


class ProfileState:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.sync_lock = threading.Lock()
        with self._connect() as db:
            Outbox(db)
            db.execute('CREATE TABLE IF NOT EXISTS firebase_mark_cache ('
                       'uid TEXT NOT NULL, title TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(uid,title))')
        os.chmod(self.path, 0o600)

    @contextlib.contextmanager
    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        try:
            with db:
                yield db
        finally:
            db.close()

    def marks(self, uid):
        Keychain._uid(uid)
        with self.lock, self._connect() as db:
            rows = db.execute('SELECT title,data FROM firebase_mark_cache WHERE uid=?', (uid,)).fetchall()
        return {title: json.loads(data) for title, data in rows}

    def pending(self, uid):
        Keychain._uid(uid)
        with self.lock, self._connect() as db:
            return self._pending(db, uid)

    @staticmethod
    def _pending(db, uid):
        rows = db.execute('SELECT title,field,value,watched_at,changed_at,operation_id FROM firebase_outbox '
                          'WHERE uid=? ORDER BY rowid', (uid,)).fetchall()
        return [dict(title=r[0], field=r[1], value=json.loads(r[2]), watched_at=r[3],
                     changed_at=r[4], operation_id=r[5]) for r in rows]

    def change(self, uid, title, field, value, changed_at, operation_id, watched_at=None):
        Keychain._uid(uid)
        if local_id(title) is None:
            raise ValueError('Invalid title ID')
        operation = dict(field=field, value=value, changed_at=changed_at,
                         operation_id=operation_id, watched_at=watched_at)
        encoded_value = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
        with self.lock, self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            queued = db.execute('SELECT changed_at,operation_id FROM firebase_outbox WHERE uid=? AND title=? AND field=?',
                                (uid, title, field)).fetchone()
            if queued and (_instant(queued[0]), queued[1]) > (_instant(changed_at), operation_id):
                return
            old = db.execute('SELECT data FROM firebase_mark_cache WHERE uid=? AND title=?', (uid, title)).fetchone()
            updated = merge_mark(json.loads(old[0]) if old else {}, operation)
            db.execute('INSERT INTO firebase_mark_cache VALUES (?,?,?) ON CONFLICT(uid,title) DO UPDATE SET data=excluded.data',
                       (uid, title, json.dumps(updated, ensure_ascii=False, sort_keys=True)))
            db.execute('INSERT INTO firebase_outbox VALUES (?,?,?,?,?,?,?) ON CONFLICT(uid,title,field) DO UPDATE SET '
                       'value=excluded.value,watched_at=excluded.watched_at,changed_at=excluded.changed_at,operation_id=excluded.operation_id',
                       (uid, title, field, encoded_value, watched_at, changed_at, operation_id))

    def sync(self, uid, remote):
        Keychain._uid(uid)
        with self.sync_lock:
            self._flush(uid, remote)
            records = remote.fetch()
            self.replace_remote(uid, records)

    def replace_remote(self, uid, remote_records):
        Keychain._uid(uid)
        records = dict(remote_records)
        with self.lock, self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            # Include changes queued by any process while the remote read was in flight.
            for item in self._pending(db, uid):
                title = item['title']
                records[title] = merge_mark(records.get(title, {}), item)
            db.execute('DELETE FROM firebase_mark_cache WHERE uid=?', (uid,))
            db.executemany('INSERT INTO firebase_mark_cache VALUES (?,?,?)',
                           ((uid, title, json.dumps(data, ensure_ascii=False, sort_keys=True)) for title, data in records.items()))

    def _flush(self, uid, remote):
        for item in self.pending(uid):
            remote.send(item['title'], item)
            with self.lock, self._connect() as db:
                db.execute('DELETE FROM firebase_outbox WHERE uid=? AND title=? AND field=? AND operation_id=?',
                           (uid, item['title'], item['field'], item['operation_id']))

    def flush(self, uid, remote):
        Keychain._uid(uid)
        with self.sync_lock:
            self._flush(uid, remote)
