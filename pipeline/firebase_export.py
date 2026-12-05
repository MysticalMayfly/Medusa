"""Prepare deterministic catalogue records for a future Firebase publisher.

This module does not connect to Firebase or change the source database.
"""
import hashlib
import json
import sqlite3
from pathlib import Path
from urllib.parse import quote


def fingerprint(value):
    def meaningful(item):
        if isinstance(item, dict):
            return {key: meaningful(val) for key, val in item.items() if key not in ('updated_at', 'checked_at')}
        if isinstance(item, list):
            return [meaningful(val) for val in item]
        return item
    encoded = json.dumps(meaningful(value), sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def changes(previous, current):
    updated = {key: value for key, value in current.items()
               if key not in previous or fingerprint(previous[key]) != fingerprint(value)}
    return updated, sorted(set(previous) - set(current))


class WriteBudget:
    """Conservative local cap for a future publisher, not a project-wide quota."""
    def __init__(self, db, limit=5000):
        if limit < 0:
            raise ValueError('Write limit must not be negative')
        self.db, self.limit = db, limit
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS write_budget (day TEXT PRIMARY KEY, used INTEGER NOT NULL)')

    def reserve(self, day):
        # Reserve before a remote request: even an uncertain failure may have consumed a write.
        self.db.execute('BEGIN IMMEDIATE')
        try:
            row = self.db.execute('SELECT used FROM write_budget WHERE day=?', (day,)).fetchone()
            if row and row[0] >= self.limit or self.limit == 0:
                self.db.commit()
                return False
            self.db.execute('INSERT INTO write_budget(day,used) VALUES (?,1) '
                            'ON CONFLICT(day) DO UPDATE SET used=used+1', (day,))
            self.db.commit()
            return True
        except Exception:
            self.db.rollback()
            raise


def load_catalogue(path):
    uri = 'file:' + quote(str(Path(path).resolve()), safe='/') + '?mode=ro'
    with sqlite3.connect(uri, uri=True) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        platforms = {row['platform_id']: row['platform_name'] for row in db.execute('SELECT * FROM platforms')}
        franchises = {row['franchise_id']: row['name'] for row in db.execute('SELECT * FROM franchises')}
        has_seasons = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='show_seasons'").fetchone()
        seasons = {row['medusa_id']: json.loads(row['episodes']) for row in db.execute('SELECT medusa_id,episodes FROM show_seasons')} if has_seasons else {}
        records = {}
        for table, kind in (('titles', 'movie'), ('shows', 'show')):
            for row in db.execute('SELECT * FROM "' + table + '"'):
                item = dict(row)
                item['kind'] = kind
                if item['medusa_id'] in seasons:
                    item['season_episodes'] = seasons[item['medusa_id']]
                ids = (item.get('platform_ids') or '').split(',')
                item['platform_names'] = [platforms[pid.strip()] for pid in ids if pid.strip() in platforms]
                item['platforms'] = [{'id': pid.strip(), 'name': platforms[pid.strip()]} for pid in ids if pid.strip() in platforms]
                item['franchise_name'] = franchises.get(item.get('franchise_id'))
                for child in ('offers', 'posters', 'backdrops', 'trailers'):
                    rows = [dict(r) for r in db.execute('SELECT * FROM "' + child + '" WHERE medusa_id=?', (item['medusa_id'],))]
                    item[child] = sorted(rows, key=lambda r: json.dumps(r, sort_keys=True, ensure_ascii=False))
                records[item['medusa_id']] = item
        return records


def load_icons(path):
    """The icons table (import_icons.py) as {icon: {keys, png, sha256, license, attribution, source_url}}; {} if absent."""
    uri = 'file:' + quote(str(Path(path).resolve()), safe='/') + '?mode=ro'
    with sqlite3.connect(uri, uri=True) as db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='icons'").fetchone():
            return {}
        return {row['icon']: {'keys': [k for k in row['keys'].split(',') if k], 'png': bytes(row['png']),
                              'sha256': row['sha256'], 'license': row['license'],
                              'attribution': row['attribution'], 'source_url': row['source_url']}
                for row in db.execute('SELECT * FROM icons ORDER BY icon')}
