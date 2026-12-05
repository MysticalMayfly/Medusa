"""Import the service and app icons Medusa uses into Medusa.db (table `icons`).

Only the icons the apps use are imported, from Dashboard Icons (Apache-2.0) and, where Dashboard Icons has none,
selfh.st/icons (CC BY 4.0). Each row keeps its licence and source. `keys` lists the JustWatch service codes and
platform ids (and app names such as "youtube") the icon stands for. firebase_publisher.py publishes the table.

Usage: python3 import_icons.py            (backs up Medusa.db to Backups/ first, then imports)
"""
import datetime
import fcntl
import hashlib
import sqlite3
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB = ROOT / 'Medusa.db'
LOCK = ROOT / '.medusa.lock'
DI = ('https://cdn.jsdelivr.net/gh/homarr-labs/dashboard-icons/png/{}.png',
      'Apache-2.0', 'Dashboard Icons (homarr-labs/dashboard-icons)')
SH = ('https://cdn.jsdelivr.net/gh/selfhst/icons/png/{}.png',
      'CC BY 4.0', 'Icons by selfh.st/icons (CC BY 4.0)')

# icon name -> (source, platform id or None, extra keys)
ICONS = {
    'netflix': (DI, 'PF02', []),
    'prime-video': (DI, 'PF01', []),
    'jiohotstar': (DI, 'PF03', []),
    'apple-tv-plus': (DI, 'PF08', []),
    'crunchyroll': (DI, 'PF10', []),
    'paramount-plus': (DI, 'PF11', []),
    'peacock': (DI, 'PF12', []),
    'hulu': (DI, 'PF13', []),
    'airtel': (DI, 'PF14', []),
    'hbo': (DI, 'PF15', []),
    'disney-plus': (DI, 'PF16', []),
    'mubi': (DI, None, ['amu', 'mub']),
    'iplayer': (DI, None, ['abp']),
    'discovery-plus': (SH, None, ['adp']),
    'youtube': (DI, None, ['youtube']),
    'google': (DI, None, ['google']),
}


def keys_by_icon(db):
    """Each platform's service codes. A code listed by Prime Video and by a specific service goes to the service."""
    platforms = {pid: [c.strip() for c in (codes or '').split(',') if c.strip()]
                 for pid, codes in db.execute('SELECT platform_id, justwatch_tags FROM platforms')}
    owner = {}
    for pid, codes in sorted(platforms.items(), key=lambda p: p[0] == 'PF01'):
        for code in codes:
            owner.setdefault(code, pid)
    claimed = {k for _, _, extra in ICONS.values() for k in extra}   # an icon of its own beats the platform's
    out = {}
    for name, (_, pid, extra) in ICONS.items():
        keys = [pid] + [c for c in platforms.get(pid, []) if owner.get(c) == pid and c not in claimed] if pid else []
        out[name] = sorted(set(keys + extra) - {None})
    return out


def main():
    lock = open(LOCK, 'w')
    fcntl.flock(lock, fcntl.LOCK_EX)    # waits for a Pipeline run to finish
    (ROOT / 'Backups').mkdir(exist_ok=True)
    dest = ROOT / 'Backups' / (datetime.datetime.now().strftime('%Y_%m_%d_%H%M%S') + '_before_icons.db')
    assert not dest.exists(), dest
    with sqlite3.connect(DB) as src, sqlite3.connect(dest) as out:
        src.backup(out)
    print('Backup:', dest.name)
    with sqlite3.connect(DB) as db:
        cols = [r[1] for r in db.execute('PRAGMA table_info(platforms)')]
        assert 'justwatch_tags' in cols, cols
        keys = keys_by_icon(db)
        db.execute('CREATE TABLE IF NOT EXISTS icons (icon TEXT PRIMARY KEY, keys TEXT NOT NULL, png BLOB NOT NULL, '
                   'sha256 TEXT NOT NULL, license TEXT NOT NULL, attribution TEXT NOT NULL, source_url TEXT NOT NULL, '
                   'updated_at TEXT NOT NULL)')
        for name, ((url, licence, attribution), _, _) in ICONS.items():
            src = url.format(name)
            req = urllib.request.Request(src, headers={'User-Agent': 'medusa-icons'})
            png = urllib.request.urlopen(req, timeout=30).read()
            assert png[:8] == b'\x89PNG\r\n\x1a\n', name
            digest = hashlib.sha256(png).hexdigest()
            now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')
            db.execute('INSERT INTO icons VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(icon) DO UPDATE SET keys=excluded.keys, '
                       'png=excluded.png, sha256=excluded.sha256, license=excluded.license, '
                       'attribution=excluded.attribution, source_url=excluded.source_url, updated_at=CASE WHEN '
                       'icons.sha256=excluded.sha256 AND icons.keys=excluded.keys THEN icons.updated_at ELSE excluded.updated_at END',
                       (name, ','.join(keys[name]), png, digest, licence, attribution, src, now))
            print(f'{name:16} {len(png):7} bytes  {",".join(keys[name])}')


if __name__ == '__main__':
    main()
