import unittest
import sqlite3
import tempfile
from pathlib import Path

from import_seasons import backup_database, match_seasons


class SeasonImportTest(unittest.TestCase):
    def test_uses_exact_unique_imdb_or_tmdb_matches(self):
        shows = [{'medusa_id': 'MS000001', 'imdb_id': 'tt1', 'tmdb_id': '21'},
                 {'medusa_id': 'MS000002', 'imdb_id': 'tt2', 'tmdb_id': '22'}]
        old = [{'imdb_id': 'tt1', 'tmdb_id': 21, 'episodes': '[8, 6]'},
               {'imdb_id': None, 'tmdb_id': 22, 'episodes': '[5]'}]
        self.assertEqual(match_seasons(shows, old), {'MS000001': [8, 6], 'MS000002': [5]})

    def test_skips_ambiguous_or_conflicting_matches(self):
        shows = [{'medusa_id': 'MS000001', 'imdb_id': 'tt1', 'tmdb_id': '21'},
                 {'medusa_id': 'MS000002', 'imdb_id': 'tt2', 'tmdb_id': '22'}]
        old = [{'imdb_id': 'tt1', 'tmdb_id': 22, 'episodes': '[8]'},
               {'imdb_id': 'tt1', 'tmdb_id': 21, 'episodes': '[9]'}]
        self.assertEqual(match_seasons(shows, old), {})

    def test_skips_two_different_legacy_rows_for_the_same_show(self):
        shows = [{'medusa_id': 'MS000001', 'imdb_id': 'tt1', 'tmdb_id': '21'}]
        old = [{'imdb_id': 'tt1', 'tmdb_id': None, 'episodes': '[8]'},
               {'imdb_id': None, 'tmdb_id': 21, 'episodes': '[9]'}]
        self.assertEqual(match_seasons(shows, old), {})

    def test_creates_a_readable_backup(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'db.sqlite'
            with sqlite3.connect(source) as db:
                db.execute('CREATE TABLE test (value TEXT)')
                db.execute("INSERT INTO test VALUES ('kept')")
            backup = backup_database(source, Path(folder) / 'backups')
            with sqlite3.connect(backup) as db:
                self.assertEqual(db.execute('SELECT value FROM test').fetchone()[0], 'kept')


if __name__ == '__main__':
    unittest.main()
