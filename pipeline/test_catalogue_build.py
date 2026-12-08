import sqlite3
import tempfile
import unittest
from pathlib import Path

from catalogue_build import build_meta, build_records, local_id, providers_of, stamp_first_seen


class CatalogueBuildTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / 'm.db'
        db = sqlite3.connect(self.path)
        cols = ('medusa_id TEXT, title TEXT, year INTEGER, runtime INTEGER, imdb_score REAL, imdb_votes INTEGER, tmdb_score REAL, '
                'rotten_tomatoes INTEGER, main_platform_id TEXT, original_title TEXT, imdb_id TEXT, tmdb_id TEXT, genres TEXT, '
                'summary TEXT, tagline TEXT, franchise_id TEXT, page_link TEXT, updated_at TEXT')
        db.execute(f'CREATE TABLE titles({cols})'); db.execute(f'CREATE TABLE shows({cols})')
        db.execute('CREATE TABLE platforms(platform_id TEXT, platform_name TEXT, justwatch_tags TEXT)')
        db.execute('CREATE TABLE franchises(franchise_id TEXT, name TEXT)')
        db.execute('CREATE TABLE offers(medusa_id TEXT, justwatch_tag TEXT, platform_ids TEXT, type TEXT, link TEXT, link_status TEXT)')
        for t in ('posters(medusa_id TEXT, poster_url TEXT)', 'backdrops(medusa_id TEXT, position INTEGER, backdrop_url TEXT)',
                  'trailers(medusa_id TEXT, position INTEGER, youtube_id TEXT, include TEXT, status TEXT)'):
            db.execute('CREATE TABLE ' + t)
        db.executemany('INSERT INTO platforms VALUES (?,?,?)', [('PF01', 'Prime Video', ''), ('PF02', 'Netflix', ''), ('PF05', 'Lionsgate Play', '')])
        db.execute("INSERT INTO titles (medusa_id,title,year,genres,imdb_score,imdb_votes) VALUES ('MD000001','A',2026,'Horror, Drama',7.0,1000)")
        db.execute("INSERT INTO shows (medusa_id,title,year,genres) VALUES ('MS000002','B',2025,'Comedy')")
        db.executemany('INSERT INTO offers VALUES (?,?,?,?,?,?)', [
            ('MD000001', 'amz', 'PF01', 'RENT', 'https://amazon/a', None),
            ('MD000001', 'prv', 'PF01', 'FLATRATE', 'https://amazon/b', None),
            ('MD000001', 'lga', 'PF01,PF05', 'FLATRATE', 'https://amazon/c', None),
            ('MD000001', 'nfx', 'PF02', 'FLATRATE', 'https://netflix/x', 'broken'),
            ('MD000001', 'xyz', None, 'FLATRATE', 'https://other', None),
        ])
        db.execute("INSERT INTO posters VALUES ('MD000001', '/poster/1/{profile}/a.{format}')")
        db.executemany('INSERT INTO trailers VALUES (?,?,?,?,?)', [('MD000001', 2, 'second', 'yes', 'active'), ('MD000001', 1, 'first', 'no', 'active')])
        db.commit(); db.close()

    def test_ids_and_provider_folding(self):
        self.assertEqual(local_id('MD000123'), 246)
        self.assertEqual(local_id('MS000123'), 247)
        self.assertIsNone(local_id('MD123'))  # would not round-trip in the app
        self.assertEqual(providers_of('PF01,PF05'), ['PF01', 'PF05'])
        self.assertEqual(providers_of('PF01'), ['PF01'])
        self.assertEqual(providers_of(None), [])

    def test_records_are_ready_to_show(self):
        r = build_records(self.path)
        a = r['MD000001']
        self.assertEqual(a['id'], 2)
        self.assertTrue(a['horror'])
        # One entry per provider, best offer kept; a channel counts for the store and its brand; broken links and
        # unknown providers dropped.
        self.assertEqual([(w['code'], w['type'], w['url']) for w in a['watch']],
                         [('PF01', 'flatrate', 'https://amazon/b'), ('PF05', 'flatrate', 'https://amazon/c')])
        self.assertEqual(a['services'], ['PF01', 'PF05'])
        self.assertEqual(a['poster'], 'https://images.justwatch.com/poster/1/s718/a.webp')
        self.assertEqual(a['trailer_key'], 'second')
        self.assertFalse(r['MS000002']['avail'])
        self.assertIsNone(a['published_at'])  # set by stamp_first_seen, never from updated_at

    def test_first_seen_is_stable(self):
        r = build_records(self.path)
        state = sqlite3.connect(':memory:')
        stamp_first_seen(state, r)
        first = r['MD000001']['published_at']
        r2 = build_records(self.path)
        stamp_first_seen(state, r2)
        self.assertEqual(r2['MD000001']['published_at'], first)
        self.assertEqual(r['MS000002']['kind'], 'show')

    def test_meta_lists_and_counts(self):
        import datetime
        r = build_records(self.path)
        m = build_meta(self.path, r, today=datetime.date(2026, 12, 8))
        self.assertEqual(m['lists'][0]['items'], [2])
        self.assertIn({'kind': 'genre', 'name': 'Horror', 'count': 1}, m['tags'])
        self.assertEqual([p['code'] for p in m['providers']], ['PF01', 'PF02', 'PF05'])


if __name__ == '__main__':
    unittest.main()
