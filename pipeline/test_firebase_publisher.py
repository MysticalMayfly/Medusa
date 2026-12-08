import sqlite3
import subprocess
import sys
import unittest

from firebase_publisher import FirestoreRemote, publish, publish_icons


class Remote:
    def __init__(self):
        self.titles = {}
        self.versions = []
        self.publishing = []
        self.fail_title = None

    def begin_catalogue(self, revision):
        self.publishing.append(revision)

    def write_title(self, key, value):
        if key == self.fail_title:
            raise OSError('offline')
        self.titles[key] = value

    def write_changes(self, revision, changed, deleted):
        self.changes = getattr(self, 'changes', {})
        self.changes[revision] = (changed, deleted)

    def commit_catalogue(self, revision, meta):
        self.versions.append(revision)
        self.meta = meta

    def write_icons(self, value):
        self.icons = value


class IconPublisherTest(unittest.TestCase):
    def test_icons_publish_once_until_changed(self):
        db, remote = sqlite3.connect(':memory:'), Remote()
        icons = {'netflix': {'keys': ['PF02', 'nfx'], 'png': b'x', 'sha256': 'a', 'license': 'Apache-2.0',
                             'attribution': 'DI', 'source_url': 'u'}}
        self.assertTrue(publish_icons(db, remote, icons, '2026-01-01', limit=10))
        self.assertEqual(remote.icons['revision'], 1)
        remote.icons = None
        self.assertTrue(publish_icons(db, remote, icons, '2026-01-01', limit=10))
        self.assertIsNone(remote.icons)
        icons['netflix']['sha256'] = 'b'
        self.assertTrue(publish_icons(db, remote, icons, '2026-01-01', limit=10))
        self.assertEqual(remote.icons['revision'], 2)

    def test_no_icons_no_write(self):
        remote = Remote()
        self.assertTrue(publish_icons(sqlite3.connect(':memory:'), remote, {}, '2026-01-01'))
        self.assertFalse(hasattr(remote, 'icons'))


class PublisherTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.remote = Remote()

    def test_initial_then_unchanged_needs_no_writes(self):
        records = {'MD1': {'title': 'A'}}
        self.assertTrue(publish(self.db, self.remote, records, '2026-01-01', limit=10))
        self.assertEqual(self.remote.titles['MD1']['revision'], 1)
        self.assertEqual(self.remote.versions, [1])
        self.assertTrue(publish(self.db, self.remote, records, '2026-01-01', limit=10))
        self.assertEqual(self.remote.versions, [1])

    def test_retry_does_not_advance_version_before_all_writes(self):
        records = {'MD1': {'title': 'A'}, 'MD2': {'title': 'B'}}
        self.remote.fail_title = 'MD2'
        with self.assertRaises(OSError):
            publish(self.db, self.remote, records, '2026-01-01', limit=10)
        self.assertEqual(self.remote.publishing, [1])
        self.assertEqual(self.remote.versions, [])
        self.remote.fail_title = None
        self.assertTrue(publish(self.db, self.remote, records, '2026-01-01', limit=10))
        self.assertEqual(self.remote.versions, [1])
        self.assertEqual(self.remote.titles['MD2']['revision'], 1)

    def test_failed_revision_commit_is_retried(self):
        records = {'MD1': {'title': 'A'}}
        def fail(*_): raise OSError('offline')
        original = self.remote.commit_catalogue
        self.remote.commit_catalogue = fail
        with self.assertRaises(OSError):
            publish(self.db, self.remote, records, '2026-01-01', limit=10)
        self.remote.commit_catalogue = original
        self.assertTrue(publish(self.db, self.remote, records, '2026-01-01', limit=10))
        self.assertEqual(self.remote.versions, [1])

    def test_cap_defers_remaining_work_and_empty_snapshot_is_rejected(self):
        records = {'MD1': {'title': 'A'}, 'MD2': {'title': 'B'}}
        self.assertFalse(publish(self.db, self.remote, records, '2026-01-01', limit=1))
        self.assertEqual(self.remote.versions, [])
        with self.assertRaises(ValueError):
            publish(self.db, self.remote, {}, '2026-01-02', limit=10)
        self.assertTrue(publish(self.db, self.remote, records, '2026-01-02', limit=10))
        self.assertEqual(self.remote.versions, [1])

    def test_one_write_per_day_eventually_publishes(self):
        records = {'MD1': {'title': 'A'}}
        self.assertFalse(publish(self.db, self.remote, records, '2026-01-01', limit=1))
        self.assertFalse(publish(self.db, self.remote, records, '2026-01-02', limit=1))
        self.assertFalse(publish(self.db, self.remote, records, '2026-01-03', limit=1))  # the change manifest
        self.assertTrue(publish(self.db, self.remote, records, '2026-01-04', limit=1))
        self.assertEqual(self.remote.publishing, [1])
        self.assertEqual(self.remote.versions, [1])

    def test_removed_title_gets_a_tombstone(self):
        self.assertTrue(publish(self.db, self.remote, {'MD1': {'title': 'A'}, 'MD2': {'title': 'B'}}, '2026-01-01', limit=10))
        self.assertTrue(publish(self.db, self.remote, {'MD1': {'title': 'A'}}, '2026-01-01', limit=10))
        self.assertEqual(self.remote.titles['MD2'], {'medusa_id': 'MD2', 'deleted': True, 'revision': 2})
        self.assertEqual(self.remote.changes[1], (['MD1', 'MD2'], []))
        self.assertEqual(self.remote.changes[2], ([], ['MD2']))

    def test_manifest_lists_only_changed_titles_and_meta_change_republishes(self):
        self.assertTrue(publish(self.db, self.remote, {'MD1': {'title': 'A'}, 'MD2': {'title': 'B'}}, '2026-01-01', limit=20, meta={'lists': []}))
        self.assertTrue(publish(self.db, self.remote, {'MD1': {'title': 'A2'}, 'MD2': {'title': 'B'}}, '2026-01-01', limit=20, meta={'lists': []}))
        self.assertEqual(self.remote.changes[2], (['MD1'], []))
        self.assertTrue(publish(self.db, self.remote, {'MD1': {'title': 'A2'}, 'MD2': {'title': 'B'}}, '2026-01-01', limit=20, meta={'lists': [1]}))
        self.assertEqual(self.remote.versions, [1, 2, 3])
        self.assertEqual(self.remote.changes[3], ([], []))
        self.assertEqual(self.remote.meta, {'lists': [1]})

    def test_firestore_adapter_uses_separate_catalogue_and_revision_documents(self):
        class Document:
            def __init__(self, path, output): self.path, self.output = path, output
            def set(self, value): self.output[self.path] = value
        class Collection:
            def __init__(self, path, output): self.path, self.output = path, output
            def document(self, key): return Document((self.path, key), self.output)
        class Firestore:
            def __init__(self): self.output = {}
            def collection(self, name): return Collection(name, self.output)
        store = Firestore()
        remote = FirestoreRemote(store)
        remote.begin_catalogue(1)
        self.assertEqual(store.output[('meta', 'catalogue')], {'schema_version': 2, 'revision': 0, 'publishing': True})
        remote.write_title('MD1', {'revision': 1})
        remote.write_changes(1, ['MD1'], [])
        remote.commit_catalogue(1, {'lists': []})
        self.assertEqual(store.output[('meta', 'changes-1')], {'schema_version': 2, 'revision': 1, 'changed': ['MD1'], 'deleted': []})
        self.assertEqual(store.output[('meta', 'catalogue')]['lists'], [])
        self.assertEqual(store.output[('catalogue', 'MD1')], {'revision': 1})
        self.assertEqual(store.output[('meta', 'catalogue')]['revision'], 1)
        self.assertFalse(store.output[('meta', 'catalogue')]['publishing'])

    def test_cli_does_not_connect_or_create_state_by_default(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder) / 'state.db'
            catalogue = Path(folder) / 'catalogue.db'
            with sqlite3.connect(catalogue) as db:
                for table in ('titles', 'shows'):
                    db.execute(f'CREATE TABLE {table} (medusa_id TEXT, title TEXT)')
                db.execute('CREATE TABLE offers (medusa_id TEXT, justwatch_tag TEXT, type TEXT, link TEXT, platform_ids TEXT, link_status TEXT)')
                db.execute('CREATE TABLE posters (medusa_id TEXT, poster_url TEXT)')
                db.execute('CREATE TABLE backdrops (medusa_id TEXT, position INTEGER, backdrop_url TEXT)')
                db.execute('CREATE TABLE trailers (medusa_id TEXT, position INTEGER)')
                db.execute('CREATE TABLE platforms (platform_id TEXT, platform_name TEXT)')
                db.execute('CREATE TABLE franchises (franchise_id TEXT, name TEXT)')
                db.execute("INSERT INTO titles VALUES ('MD000001', 'Example')")
            result = subprocess.run([sys.executable, 'firebase_publisher.py', '--db', str(catalogue), '--state', str(state)],
                                    capture_output=True, text=True, check=True)
            self.assertIn('Dry run', result.stdout)
            self.assertFalse(state.exists())

    def test_cli_rejects_daily_write_limit_over_safety_ceiling(self):
        result = subprocess.run([sys.executable, 'firebase_publisher.py', '--max-writes', '5001'],
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)


if __name__ == '__main__':
    unittest.main()
