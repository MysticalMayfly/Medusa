import sqlite3
import tempfile
import unittest
from pathlib import Path

import firebase_export


class ExportTest(unittest.TestCase):
    def test_only_changed_rows_are_selected(self):
        old = {'MD000001': {'title': 'A'}, 'MD000002': {'title': 'B'}}
        new = {'MD000001': {'title': 'A'}, 'MD000002': {'title': 'C'}, 'MS000001': {'title': 'D'}}
        self.assertEqual(firebase_export.changes(old, new), ({'MD000002': {'title': 'C'}, 'MS000001': {'title': 'D'}}, []))

    def test_removal_is_reported(self):
        self.assertEqual(firebase_export.changes({'MD000001': {'title': 'A'}}, {}), ({}, ['MD000001']))

    def test_fingerprint_ignores_dictionary_order(self):
        self.assertEqual(firebase_export.fingerprint({'a': 1, 'b': 2}), firebase_export.fingerprint({'b': 2, 'a': 1}))

    def test_refresh_timestamps_do_not_cause_reuploads(self):
        before = {'MD1': {'title': 'A', 'updated_at': 'old', 'offers': [{'link': 'x', 'checked_at': 'old'}]}}
        after = {'MD1': {'title': 'A', 'updated_at': 'new', 'offers': [{'link': 'x', 'checked_at': 'new'}]}}
        self.assertEqual(firebase_export.changes(before, after), ({}, []))

    def test_load_catalogue_keeps_movie_and_show_ids(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'Medusa.db'
            with sqlite3.connect(path) as db:
                for table in ('titles', 'shows'):
                    db.execute(f'CREATE TABLE {table} (medusa_id TEXT, title TEXT)')
                for table in ('offers', 'posters', 'backdrops', 'trailers'):
                    db.execute(f'CREATE TABLE {table} (medusa_id TEXT)')
                db.execute('CREATE TABLE platforms (platform_id TEXT, platform_name TEXT, justwatch_tags TEXT)')
                db.execute('CREATE TABLE franchises (franchise_id TEXT, name TEXT)')
                db.execute('CREATE TABLE show_seasons (medusa_id TEXT PRIMARY KEY, episodes TEXT NOT NULL)')
                db.execute("INSERT INTO titles VALUES ('MD000001', 'Movie')")
                db.execute("INSERT INTO shows VALUES ('MS000001', 'Show')")
                db.execute("INSERT INTO show_seasons VALUES ('MS000001', '[8,6]')")
            result = firebase_export.load_catalogue(path)
            self.assertEqual(set(result), {'MD000001', 'MS000001'})
            self.assertEqual(result['MS000001']['kind'], 'show')
            self.assertEqual(result['MS000001']['season_episodes'], [8, 6])
            self.assertNotIn('season_episodes', result['MD000001'])

    def test_title_includes_platform_and_franchise_names(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'Medusa.db'
            with sqlite3.connect(path) as db:
                for table in ('titles', 'shows'):
                    db.execute(f'CREATE TABLE {table} (medusa_id TEXT, title TEXT, platform_ids TEXT, franchise_id TEXT)')
                for table in ('offers', 'posters', 'backdrops', 'trailers'):
                    db.execute(f'CREATE TABLE {table} (medusa_id TEXT)')
                db.execute('CREATE TABLE platforms (platform_id TEXT, platform_name TEXT, justwatch_tags TEXT)')
                db.execute('CREATE TABLE franchises (franchise_id TEXT, name TEXT)')
                db.execute("INSERT INTO platforms VALUES ('PF01', 'Service', 'svc')")
                db.execute("INSERT INTO franchises VALUES ('FR01', 'Franchise')")
                db.execute("INSERT INTO titles VALUES ('MD000001', 'Film', 'PF01', 'FR01')")
            title = firebase_export.load_catalogue(path)['MD000001']
            self.assertEqual(title['platform_names'], ['Service'])
            self.assertEqual(title['platforms'], [{'id': 'PF01', 'name': 'Service'}])
            self.assertEqual(title['franchise_name'], 'Franchise')

    def test_daily_write_budget_is_shared_and_rolls_over(self):
        with sqlite3.connect(':memory:') as db:
            budget = firebase_export.WriteBudget(db, limit=2)
            self.assertTrue(budget.reserve('2026-01-01'))
            self.assertTrue(budget.reserve('2026-01-01'))
            self.assertFalse(budget.reserve('2026-01-01'))
            self.assertTrue(budget.reserve('2026-01-02'))


if __name__ == '__main__':
    unittest.main()
