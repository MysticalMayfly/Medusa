"""Resumable, quota-limited catalogue publishing core.

The caller must serialize publishing runs and provide an authenticated remote
adapter. This module does not start itself or connect to Firebase.
"""
import argparse
import datetime
import fcntl
import sqlite3
from pathlib import Path
from zoneinfo import ZoneInfo

from firebase_export import WriteBudget, fingerprint, load_catalogue, load_icons

ROOT = Path(__file__).resolve().parent
PROJECT = 'medusa-1e550'


class FirestoreRemote:
    def __init__(self, client):
        self.client = client

    def write_title(self, key, value):
        self.client.collection('catalogue').document(key).set(value)

    def begin_catalogue(self, revision):
        # Readers check this marker before and after querying so a partial
        # publication cannot be mistaken for a complete catalogue.
        self.client.collection('meta').document('catalogue').set(
            {'schema_version': 1, 'revision': revision - 1, 'publishing': True})

    def write_icons(self, value):
        # One document holds every icon (about 0.5 MB, under Firestore's 1 MB limit), so a client reads them in one go
        # and the existing /meta read rule covers it.
        self.client.collection('meta').document('icons').set(value)

    def commit_catalogue(self, revision):
        self.client.collection('meta').document('catalogue').set(
            {'schema_version': 1, 'revision': revision, 'publishing': False})


def publish(db, remote, records, day, limit=5000):
    if not records:
        raise ValueError('Refusing to publish an empty catalogue')
    with db:
        db.execute('CREATE TABLE IF NOT EXISTS published_titles '
                   '(id TEXT PRIMARY KEY, digest TEXT NOT NULL, deleted INTEGER NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS publication_state '
                   '(id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL, pending INTEGER NOT NULL)')
        if 'started' not in {row[1] for row in db.execute('PRAGMA table_info(publication_state)')}:
            db.execute('ALTER TABLE publication_state ADD COLUMN started INTEGER NOT NULL DEFAULT 0')
        db.execute('INSERT OR IGNORE INTO publication_state (id,revision,pending,started) VALUES (1,0,0,0)')
    budget = WriteBudget(db, limit=limit)
    previous = {row[0]: (row[1], row[2]) for row in db.execute('SELECT id,digest,deleted FROM published_titles')}
    pending_items = [(key, records[key], False) for key in sorted(records)
                     if previous.get(key) != (fingerprint(records[key]), 0)]
    pending_items += [(key, None, True) for key in sorted(previous)
                      if key not in records and previous[key][1] == 0]
    revision, pending, started = db.execute('SELECT revision,pending,started FROM publication_state WHERE id=1').fetchone()
    if not pending_items and not pending:
        return True
    if not pending:
        revision += 1
        with db:
            db.execute('UPDATE publication_state SET revision=?,pending=1,started=0 WHERE id=1', (revision,))
        started = 0
    if not started:
        if not budget.reserve(day):
            return False
        remote.begin_catalogue(revision)
        with db:
            db.execute('UPDATE publication_state SET started=1 WHERE id=1')
    for key, record, deleted in pending_items:
        if not budget.reserve(day):
            return False
        payload = {'medusa_id': key, 'deleted': True, 'revision': revision} if deleted else {**record, 'medusa_id': key, 'deleted': False, 'revision': revision}
        remote.write_title(key, payload)
        with db:
            db.execute('INSERT INTO published_titles VALUES (?,?,?) ON CONFLICT(id) '
                       'DO UPDATE SET digest=excluded.digest,deleted=excluded.deleted',
                       (key, '' if deleted else fingerprint(record), int(deleted)))
    if not budget.reserve(day):
        return False
    remote.commit_catalogue(revision)
    with db:
        db.execute('UPDATE publication_state SET pending=0,started=0 WHERE id=1')
    return True


def publish_icons(db, remote, icons, day, limit=5000):
    """Publishes meta/icons when the icons table changed since the last run. One write."""
    if not icons:
        return True
    digest = fingerprint({name: {k: v for k, v in icon.items() if k != 'png'} for name, icon in icons.items()})
    with db:
        db.execute('CREATE TABLE IF NOT EXISTS published_icons (id INTEGER PRIMARY KEY CHECK(id=1), digest TEXT NOT NULL, revision INTEGER NOT NULL)')
    row = db.execute('SELECT digest, revision FROM published_icons WHERE id=1').fetchone()
    if row and row[0] == digest:
        return True
    if not WriteBudget(db, limit=limit).reserve(day):
        return False
    revision = (row[1] if row else 0) + 1
    remote.write_icons({'schema_version': 1, 'revision': revision, 'icons': icons})
    with db:
        db.execute('INSERT INTO published_icons VALUES (1,?,?) ON CONFLICT(id) DO UPDATE SET digest=excluded.digest, revision=excluded.revision',
                   (digest, revision))
    return True


def main():
    parser = argparse.ArgumentParser(description='Publish the Pipeline catalogue to Medusa Firebase.')
    parser.add_argument('--db', type=Path, default=ROOT / 'Medusa.db')
    parser.add_argument('--state', type=Path, default=ROOT / '.firebase-publisher-state.db')
    parser.add_argument('--max-writes', type=int, default=3000, help='daily local limit, at most 5000')
    parser.add_argument('--firebase-cli', action='store_true', help='use the already signed-in Firebase CLI account')
    parser.add_argument('--apply', action='store_true', help='actually publish; default is a local dry run')
    args = parser.parse_args()
    if not 1 <= args.max_writes <= 5000:
        parser.error('--max-writes must be between 1 and 5000')
    records = load_catalogue(args.db)
    if not records:
        raise ValueError('Refusing an empty catalogue')
    if not args.apply:
        print(f'Dry run: {len(records)} catalogue records and {len(load_icons(args.db))} icons available; no cloud requests or state writes.')
        return
    try:
        from google.cloud import firestore
    except ImportError as exc:
        raise SystemExit('Install google-cloud-firestore in the dedicated Firebase environment first.') from exc
    # This lock guards the local checkpoint and the revision sequence across processes.
    lock_path = args.state.with_name(args.state.name + '.lock')
    with lock_path.open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SystemExit('Another Firebase publisher is already running.') from exc
        credentials = None
        if args.firebase_cli:
            from firebase_cli_credentials import FirebaseCliCredentials
            credentials = FirebaseCliCredentials()
        with sqlite3.connect(args.state, timeout=30) as db:
            day = datetime.datetime.now(ZoneInfo('America/Los_Angeles')).date().isoformat()
            remote = FirestoreRemote(firestore.Client(project=PROJECT, credentials=credentials))
            complete = publish(db, remote, records, day, limit=args.max_writes)
            complete = publish_icons(db, remote, load_icons(args.db), day, limit=args.max_writes) and complete
        print('Catalogue published.' if complete else 'Daily publisher limit reached; resume on the next quota day.')


if __name__ == '__main__':
    main()
