"""Run only against a local Firestore emulator, never a real Firebase project."""
import os
import sqlite3
import unittest

from firebase_publisher import FirestoreRemote, publish


@unittest.skipUnless(os.environ.get('FIRESTORE_EMULATOR_HOST'), 'requires a local Firestore emulator')
class FirestoreIntegrationTest(unittest.TestCase):
    def test_publish_and_resume_to_emulated_firestore(self):
        from google.cloud import firestore
        client = firestore.Client(project='demo-medusa')
        with sqlite3.connect(':memory:') as db:
            remote = FirestoreRemote(client)
            data = {'MD000001': {'title': 'Example', 'kind': 'movie'}}
            self.assertTrue(publish(db, remote, data, '2026-01-01', limit=10))
            saved = client.collection('catalogue').document('MD000001').get().to_dict()
            self.assertEqual(saved['title'], 'Example')
            self.assertEqual(saved['revision'], 1)
            metadata = client.collection('meta').document('catalogue').get().to_dict()
            self.assertEqual(metadata['revision'], 1)
            self.assertFalse(metadata['publishing'])
            self.assertTrue(publish(db, remote, data, '2026-01-01', limit=10))
            self.assertEqual(db.execute('SELECT used FROM write_budget').fetchone()[0], 3)


if __name__ == '__main__':
    unittest.main()
