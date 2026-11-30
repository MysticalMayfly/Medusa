"""Safely match legacy episode counts to Pipeline show IDs by external IDs."""
import collections
import contextlib
import argparse
import fcntl
import json
import sqlite3
import uuid
from pathlib import Path
from urllib.parse import quote


def match_seasons(shows, legacy):
    def key(row, field):
        value = row.get(field)
        return str(value).strip() if value is not None and str(value).strip() not in ('', '0') else None

    indexes = {}
    old_counts = {}
    for field in ('imdb_id', 'tmdb_id'):
        indexes[field] = collections.defaultdict(list)
        old_counts[field] = collections.Counter()
        for show in shows:
            if key(show, field): indexes[field][key(show, field)].append(show['medusa_id'])
        for row in legacy:
            if key(row, field): old_counts[field][key(row, field)] += 1
    matched = collections.defaultdict(list)
    for row in legacy:
        try:
            episodes = json.loads(row['episodes'])
        except (TypeError, ValueError, KeyError):
            continue
        if not isinstance(episodes, list) or not episodes or any(type(n) is not int or n < 0 or n > 10000 for n in episodes):
            continue
        candidates = set()
        ambiguous = False
        for field in ('imdb_id', 'tmdb_id'):
            value = key(row, field)
            if not value:
                continue
            found = indexes[field].get(value, [])
            if old_counts[field][value] > 1 or len(found) > 1:
                ambiguous = True
            candidates.update(found)
        if not ambiguous and len(candidates) == 1:
            matched[next(iter(candidates))].append(episodes)
    return {show: choices[0] for show, choices in matched.items() if len(choices) == 1}


def read_only(path):
    uri = 'file:' + quote(str(Path(path).resolve()), safe='/') + '?mode=ro'
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def backup_database(source, folder):
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / ('before-season-import-' + uuid.uuid4().hex + '.db')
    try:
        with contextlib.closing(read_only(source)) as original, contextlib.closing(sqlite3.connect(destination)) as backup:
            original.backup(backup)
            if backup.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise RuntimeError('Backup integrity check failed')
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return destination


def main():
    import medusa
    parser = argparse.ArgumentParser(description='Copy only uniquely matched legacy season counts to Pipeline.')
    parser.add_argument('--legacy', type=Path, default=Path.home() / 'Desktop/Medusa Mac/data/medusa.db')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    with (medusa.BASE / '.medusa.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SystemExit('The Pipeline is running; try again after it finishes.') from exc
        with contextlib.closing(read_only(args.legacy)) as old, contextlib.closing(read_only(medusa.DB)) as source:
            legacy = [dict(r) for r in old.execute("SELECT imdb_id,tmdb_id,episodes FROM titles WHERE type='show' AND episodes IS NOT NULL")]
            shows = [dict(r) for r in source.execute('SELECT medusa_id,imdb_id,tmdb_id FROM shows')]
            matches = match_seasons(shows, legacy)
        if not args.apply:
            print(f'Dry run: {len(matches)} uniquely matched shows; no database changes.')
            return
        backup = backup_database(medusa.DB, medusa.BACKUPS)
        print(f'Pipeline backup created: {backup.name}')
        with sqlite3.connect(medusa.DB) as db:
            db.execute('CREATE TABLE IF NOT EXISTS show_seasons (medusa_id TEXT PRIMARY KEY, episodes TEXT NOT NULL)')
            before = db.total_changes
            db.executemany('INSERT OR IGNORE INTO show_seasons VALUES (?,?)',
                           ((mid, json.dumps(episodes)) for mid, episodes in matches.items()))
            print(f'Imported episode counts for {db.total_changes - before} shows; existing counts were preserved.')
    medusa.start_firebase_publisher()


if __name__ == '__main__':
    main()
