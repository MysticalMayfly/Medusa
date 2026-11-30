"""One-off import of Notion (read 2026-11-16) and Desktop/Horror.html into the app.

Run from the Medusa folder:
    python3 -m app.importer            # dry run: changes nothing, writes a report
    python3 -m app.importer --apply    # imports, in one transaction, and writes a report

Rules (same spirit as the first seed):
- Your existing rows win. The import only adds titles, tags, list places and blank fields.
- Watched is never removed. A title is watched if any source says so.
- Same name with a release year more than one year apart is treated as a different film,
  added separately, and sent to Review as a possible duplicate so you can decide.
- Running it twice changes nothing the second time.
"""
import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from . import db

SEED = db.ROOT / 'seed'
SRC_HTML = 'Horror.html'
SRC_FR = 'Notion: Horror › Franchises'
SRC_SA = 'Notion: Horror › Standalone'
SRC_HULU = 'Notion: Hulu Originals'
SRC_MOVIES = 'Notion: Movies n.e.c.'

# Spellings that differ between sources. Keys and values are match keys (see key()).
ALIASES = {
    'megan': 'm3gan', 'megan 2 0': 'm3gan 2 0',
    'women in the yard': 'woman in the yard',
    'oujia origin of evil': 'ouija origin of evil',
    'chainsaw man the movie reze arc': 'chainsaw man reze arc',
    'chose or die': 'choose or die',
    'ring 2': 'ring two',
    'blumhouses fantasy island': 'fantasy island',
    'dumbmoney': 'dumb money',
}

# Franchise tags given to horror titles by name, so new films land in the right universe.
FRANCHISE_RULES = [
    ('Conjuring', r'^the conjuring\b|^annabelle\b|^the nun\b|^the curse of la llorona$'),   # not 'Conjuring Tapes'
    ('Insidious', r'^insidious\b'),
    ('Final Destination', r'^(the )?final destination\b'),
    ('Evil Dead', r'^(the )?evil dead\b|^army of darkness$|^ash vs evil dead$'),
    ('Smile', r'^smile( 2)?$'),
    ('Scream', r'^scream( \d+| vi| 7)?$'),
    ('The Exorcist', r'^(the )?exorcist\b|^dominion prequel to the exorcist$'),
    ('Ring', r'^the ring( two| 2)?$'),
    ('Terrifier', r'^terrifier\b'),
    ('Ouija', r'^ouija( origin of evil)?$|^oujia origin of evil$'),   # not 'Ouija Castle'
    ('Orphan', r'^orphan\b|^orphans$'),
    ('Chucky', r"^child s play\b|^childs play\b|^(bride|seed|curse|cult) of chucky$"),
    ('Happy Death Day', r'^happy death day\b'),
    ('Sinister', r'^sinister( 2)?$'),
    ('M3GAN', r'^m3gan\b|^megan( 2 0)?$'),
    ('Saw', r'^saw( \w+)?$|^spiral\b'),
    ('The Purge', r'^the (first )?purge\b'),
    ('Black Phone', r'^(the )?black phone\b'),
    ('The Grudge', r'^the grudge\b'),
    ('Paranormal Activity', r'^paranormal activity\b'),
    ('28 Days Later', r'^28 (days|weeks|years) later\b'),
    ('Texas Chainsaw Massacre', r'^(the )?texas chain ?saw\b|^leatherface\b'),
    ('Resident Evil', r'^resident evil\b'),
]
# Franchise pages that exist in Notion but have no films listed yet. The tag is created so the universe exists.
EMPTY_FRANCHISES = ['It', 'Jurassic', 'Transformers', 'X-Men', 'Mission: Impossible', 'Men in Black',
                    'Godzilla', 'The Godfather', 'The Matrix', 'The Lord of the Rings', 'Harry Potter']


def key(title):
    """Loose match key: apostrophes dropped, punctuation ignored, leading 'The' ignored, known aliases applied."""
    t = (title or '').replace('’', '').replace('‘', '').replace("'", '')
    k = db.normalise(t)
    k = re.sub(r'^the ', '', k)
    return ALIASES.get(k, k)


def split_note(title):
    """'Cloud (Japanese)' -> ('Cloud', 'Japanese'). A bracketed year is kept as part of the title."""
    m = re.match(r'^(.*?)\s*\(([^()]*)\)\s*$', title)
    if m and not re.fullmatch(r'\d{4}', m.group(2).strip()):
        return m.group(1).strip(), m.group(2).strip()
    return title.strip(), None


def parse_line(line):
    """'[x] Title (2014) | rt=88 | interested' -> dict"""
    m = re.match(r'^\[( |x)\]\s*(show:\s*)?(.*)$', line.strip())
    if not m:
        return None
    watched, is_show, rest = m.group(1) == 'x', bool(m.group(2)), m.group(3)
    parts = [p.strip() for p in rest.split('|')]
    head = parts[0]
    ym = re.match(r'^(.*?)\s*\((\d{4}(?:–\d{4})?)\)$', head)
    title, years = (ym.group(1), ym.group(2)) if ym else (head, None)
    out = {'title': title.strip(), 'years': years, 'watched': watched, 'type': 'show' if is_show else 'movie'}
    for p in parts[1:]:
        if p.startswith('rt='):
            out['rt'] = int(p[3:])
        elif p == 'interested':
            out['interested'] = True
    return out


class Importer:
    def __init__(self, c):
        self.c = c
        self.log = {k: [] for k in ('added', 'merged', 'watched', 'dupes', 'skipped', 'tags', 'lists')}
        self.index = {}
        for r in c.execute('SELECT id, title, tmdb_title, years FROM titles'):
            self._index(r['id'], r['title'], r['tmdb_title'])

    def _index(self, tid, *names):
        for n in names:
            if n:
                self.index.setdefault(key(n), set()).add(tid)

    def row(self, tid):
        return self.c.execute('SELECT * FROM titles WHERE id=?', (tid,)).fetchone()

    def find(self, title, years, type_=None):
        """Returns (match_id or None, other-year same-name ids)."""
        y = db.first_year(years)
        same, other = [], []
        for tid in self.index.get(key(title), ()):
            r = self.row(tid)
            if not r:
                continue
            ry = db.first_year(r['years'])
            if y is None or ry is None or abs(y - ry) <= 1:
                same.append((0 if ry == y else 1, 0 if (not type_ or r['type'] in (None, type_)) else 1, tid))
            else:
                other.append(tid)
        same.sort()
        return (same[0][2] if same else None), other

    def upsert(self, item, source, tags=None):
        """item: title, years, type, watched, notes, rt, interested, india, platform, episodes"""
        tags = tags or {}
        tid, others = self.find(item['title'], item.get('years'), item.get('type'))
        if tid:
            r = self.row(tid)
            upd = {}
            held = source == SRC_HTML and any(
                self.row(o)['watched'] and self.row(o)['source'] != source for o in others)
            if item.get('watched') and not r['watched'] and not held:
                upd['watched'], upd['watched_at'] = 1, db.now()
                self.log['watched'].append(f"{r['title']} ({r['years'] or '?'}) — ticked in {source}")
            if not r['years'] and item.get('years'):
                upd['years'] = db.tidy_years(item['years'])
            if not r['type'] and item.get('type'):
                upd['type'] = item['type']
            if item.get('rt') is not None and r['rt_score'] is None:
                upd['rt_score'] = item['rt']
            if item.get('interested') and not r['interested']:
                upd['interested'] = 1
            if item.get('india') and not r['india']:
                upd['india'] = json.dumps(item['india'], ensure_ascii=False)
            if item.get('platform') and not r['platform']:
                upd['platform'] = item['platform']
            if item.get('episodes') and json.loads(r['episodes'] or '[]') == []:
                upd['episodes'] = json.dumps(item['episodes'])
            note = item.get('notes')
            if note and note not in (r['notes'] or ''):
                upd['notes'] = (r['notes'] + ' · ' if r['notes'] else '') + note
            if upd:
                upd['updated_at'] = db.now()
                self.c.execute(f'UPDATE titles SET {", ".join(k + "=?" for k in upd)} WHERE id=?', (*upd.values(), tid))
                self.log['merged'].append(f"{r['title']} ({r['years'] or '?'}) ← {source}: {', '.join(k for k in upd if k != 'updated_at')}")
            db.add_tags(self.c, tid, tags)
            self._index(tid, item['title'])
            return tid
        # New title. Same name, different year, different source and not a listed franchise entry
        # (Scream 1996 and Scream 2022 are both meant) is worth a look in Review.
        others = [o for o in others
                  if not tags.get('franchise') and self.row(o)['source'] != source
                  and (self.row(o)['type'] or item.get('type')) == (item.get('type') or self.row(o)['type'])]
        # If you've watched that other-year copy, Horror.html's seen tick probably meant that one.
        watched = bool(item.get('watched'))
        flag = ''
        if others and watched and source == SRC_HTML and any(self.row(o)['watched'] for o in others):
            watched = False
            flag = ' (seen tick held back: your watched copy is a different year)'
        data = {'title': item['title'], 'type': item.get('type'), 'years': item.get('years'),
                'notes': item.get('notes') or '', 'watched': watched}
        if item.get('platform'):
            data['platform'] = item['platform']
        if item.get('episodes'):
            data['episodes'] = item['episodes']
        try:
            tid = db.insert_title(self.c, data, source=source, tags=tags)
        except ValueError as e:
            self.log['skipped'].append(f"{item['title']} ({item.get('years') or '?'}) from {source}: {e}")
            return None
        extra = {}
        if item.get('rt') is not None:
            extra['rt_score'] = item['rt']
        if item.get('interested'):
            extra['interested'] = 1
        if item.get('india'):
            extra['india'] = json.dumps(item['india'], ensure_ascii=False)
        if extra:
            self.c.execute(f'UPDATE titles SET {", ".join(k + "=?" for k in extra)} WHERE id=?', (*extra.values(), tid))
        self._index(tid, item['title'])
        self.log['added'].append(f"{item['title']} ({item.get('years') or '?'}) from {source}{flag}")
        for o in others:
            orow = self.row(o)
            self.c.execute(
                "INSERT INTO reviews(title_id,kind,mine,theirs,source,other_id,created_at) VALUES(?,'duplicate',?,?,?,?,?)",
                (tid, f"{item['title']} ({item.get('years') or '?'})", f"{orow['title']} ({orow['years'] or '?'})",
                 source, o, db.now()))
            self.log['dupes'].append(f"{item['title']} ({item.get('years') or '?'}) vs {orow['title']} ({orow['years'] or '?'}){flag}")
        return tid

    # ------------------------------------------------------------ sources

    def services(self, html):
        for i, (code, s) in enumerate(html['services'].items()):
            self.c.execute(
                'INSERT INTO services(code,name,colour,free,sort) VALUES(?,?,?,?,?) '
                'ON CONFLICT(code) DO UPDATE SET name=excluded.name, colour=excluded.colour, sort=excluded.sort',
                (code, s['name'], s['colour'], 1 if s['free'] else 0, i))

    def horror_html(self, html):
        keyof = lambda t: re.sub(r'^-|-$', '', re.sub(r'[^a-z0-9]+', '-', t.lower()))
        for y, Y in sorted(html['years'].items()):
            seen = set(html['seen_seed'].get(y, []))
            meta = {k: Y.get(k) for k in ('order', 'counts', 'stat', 'snapshot', 'studios',
                                          'notYetNote', 'method', 'sources')}
            meta['from'] = SRC_HTML
            slug = f'horror-{y}'
            now = db.now()
            self.c.execute(
                'INSERT INTO lists(slug,name,kind,year,genre,meta,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?) '
                'ON CONFLICT(slug) DO UPDATE SET meta=excluded.meta, updated_at=excluded.updated_at',
                (slug, f'Horror {y}', 'year', int(y), 'Horror', json.dumps(meta, ensure_ascii=False), now, now))
            lid = self.c.execute('SELECT id FROM lists WHERE slug=?', (slug,)).fetchone()['id']
            n_stream = n_not = 0
            for pos, f in enumerate(Y['films']):
                title, bracket = split_note(f['t'])
                india = {'subs': f.get('s') or [], 'rent': f.get('r') or [], 'note': f.get('n'), 'checked': f.get('chk'),
                         'scale': 'big' if f.get('big') else ('indie' if f.get('indie') else None),
                         'as_of': Y.get('snapshot'), 'status': 'streaming'}
                tid = self.upsert({'title': title, 'years': y, 'type': 'movie', 'watched': keyof(f['t']) in seen,
                                   'notes': bracket, 'india': india}, SRC_HTML, {'genre': ['Horror']})
                if tid:
                    self.c.execute('INSERT OR IGNORE INTO list_items(list_id,title_id,position,status,note) VALUES(?,?,?,?,?)',
                                   (lid, tid, pos, 'streaming', bracket))
                    n_stream += 1
            for pos, raw in enumerate(Y['notYet'], start=len(Y['films'])):
                title, bracket = split_note(raw)
                india = {'subs': [], 'rent': [], 'note': bracket, 'as_of': Y.get('snapshot'), 'status': 'not_yet'}
                tid = self.upsert({'title': title, 'years': y, 'type': 'movie', 'notes': bracket, 'india': india},
                                  SRC_HTML, {'genre': ['Horror']})
                if tid:
                    self.c.execute('INSERT OR IGNORE INTO list_items(list_id,title_id,position,status,note) VALUES(?,?,?,?,?)',
                                   (lid, tid, pos, 'not_yet', bracket))
                    n_not += 1
            self.log['lists'].append(f'Horror {y}: {n_stream} streaming in India, {n_not} not yet')

    def notion_lines(self, path, source, franchise_from_heading):
        fr = None
        for line in path.read_text().splitlines():
            if line.startswith('## '):
                fr = line[3:].strip()
                db.tag_id(self.c, 'franchise', fr)
                continue
            it = parse_line(line)
            if not it:
                continue
            tags = {'genre': ['Horror']}
            if franchise_from_heading and fr:
                tags['franchise'] = [fr]
            self.upsert(it, source, tags)

    def hulu(self, path):
        d = json.loads(path.read_text())
        for title, years, eps, note in d['shows']:
            self.upsert({'title': title, 'years': years, 'type': 'show', 'episodes': eps, 'notes': note,
                         'platform': 'hulu'}, SRC_HULU)
        for title, year, note in d['movies']:
            self.upsert({'title': title, 'years': str(year), 'type': 'movie', 'notes': note, 'platform': 'hulu'}, SRC_HULU)

    def movies_extra(self):
        # Ticked under "Watched" on the Movies n.e.c. page since the first import.
        self.upsert({'title': 'Animals', 'years': '2026', 'type': 'movie', 'watched': True}, SRC_MOVIES)
        for name in EMPTY_FRANCHISES:
            db.tag_id(self.c, 'franchise', name)

    def franchise_rules(self):
        rules = [(n, re.compile(p)) for n, p in FRANCHISE_RULES]
        horror = self.c.execute(
            "SELECT t.id, t.title FROM titles t JOIN title_tags tt ON tt.title_id=t.id JOIN tags g ON g.id=tt.tag_id "
            "WHERE g.kind='genre' AND g.name='Horror'").fetchall()
        for r in horror:
            k = db.normalise(r['title'].replace('’', '').replace("'", ''))
            for name, rx in rules:
                if rx.search(k):
                    tg = db.tag_id(self.c, 'franchise', name)
                    if self.c.execute('INSERT OR IGNORE INTO title_tags(title_id,tag_id) VALUES(?,?)', (r['id'], tg)).rowcount:
                        self.log['tags'].append(f'{r["title"]} → {name}')

    def run(self):
        html = json.loads((SEED / 'horror_html_2024-2026.json').read_text())
        self.services(html)
        self.horror_html(html)   # first: it has years, so year-less Notion rows can match it
        self.notion_lines(SEED / 'notion_nov2026_franchises.txt', SRC_FR, True)
        self.notion_lines(SEED / 'notion_nov2026_standalone.txt', SRC_SA, False)
        self.hulu(SEED / 'notion_nov2026_hulu.json')
        self.movies_extra()
        self.franchise_rules()


def report(imp, before, after, applied):
    L = imp.log
    out = [f'# Import report — {datetime.now():%Y-%m-%d %H:%M}', '',
           'Applied to the database.' if applied else 'Dry run: nothing was changed.', '',
           f'Titles: {before} before, {after} after ({after - before:+d}).', '',
           f'- Added: {len(L["added"])}', f'- Updated existing: {len(L["merged"])}',
           f'- Newly marked watched: {len(L["watched"])}', f'- Possible duplicates sent to Review: {len(L["dupes"])}',
           f'- Franchise tags added by name: {len(L["tags"])}', f'- Skipped: {len(L["skipped"])}', '']
    for head, k in (('Lists', 'lists'), ('Newly marked watched', 'watched'), ('Possible duplicates (sent to Review)', 'dupes'),
                    ('Skipped', 'skipped'), ('Franchise tags added by name', 'tags'), ('Updated existing titles', 'merged'),
                    ('Added titles', 'added')):
        out += [f'## {head} ({len(L[k])})', ''] + [f'- {x}' for x in L[k]] + ['']
    return '\n'.join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    a = ap.parse_args()
    c = db.connect()
    with db.write_lock:
        c.executescript(db.SCHEMA)   # creates the new tables (only those that are missing)
        c.execute('BEGIN IMMEDIATE')
        try:
            db.migrate(c)
            for i, (slug, name, colour, icon, mono) in enumerate(db.PLATFORMS):
                c.execute('INSERT OR IGNORE INTO platforms(slug,name,colour,icon,icon_mono,sort) VALUES(?,?,?,?,?,?)',
                          (slug, name, colour, icon, mono, i))
            before = c.execute('SELECT COUNT(*) FROM titles').fetchone()[0]
            imp = Importer(c)
            imp.run()
            after = c.execute('SELECT COUNT(*) FROM titles').fetchone()[0]
            text = report(imp, before, after, a.apply)
            if a.apply:
                c.execute("INSERT INTO meta(key,value) VALUES('import_2026_11_16',?) "
                          "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (db.now(),))
                c.commit()
            else:
                c.rollback()
        except Exception:
            c.rollback()
            raise
    name = db.DATA / f'import-report-{datetime.now():%Y%m%d-%H%M%S}{"" if a.apply else "-dry-run"}.md'
    name.write_text(text)
    print(text.split('## Lists')[0])
    print('Report:', name)


if __name__ == '__main__':
    main()
