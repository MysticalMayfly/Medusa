import os
import unittest
from urllib.error import HTTPError
import tempfile
from pathlib import Path

from app.firebase_marks import FirestoreMarks, FirestoreTransport
from app.firebase_profile_state import ProfileState


@unittest.skipUnless(os.environ.get('FIRESTORE_EMULATOR_HOST'), 'requires a local Firestore emulator')
class FirebaseMarksIntegrationTest(unittest.TestCase):
    def test_create_and_update_are_idempotent(self):
        host = os.environ['FIRESTORE_EMULATOR_HOST']
        base = f'http://{host}/v1/projects/demo-medusa/databases/(default)/documents'
        transport = FirestoreTransport(lambda: 'owner', base)
        marks = FirestoreMarks('testuser', transport, project='demo-medusa')
        first = {'field': 'watched', 'value': True, 'watched_at': 'date', 'changed_at': '2026-01-01T00:00:00Z', 'operation_id': 'a'}
        second = {'field': 'interested', 'value': True, 'watched_at': None, 'changed_at': '2026-01-02T00:00:00Z', 'operation_id': 'b'}
        marks.send('MD000001', first)
        marks.send('MD000001', first)
        try:
            marks.send('MD000001', second)
        except HTTPError as error:
            self.fail(error.read().decode())
        status, saved = transport.request('GET', '/profiles/testuser/marks/MD000001')
        self.assertEqual(status, 200)
        self.assertTrue(saved['fields']['watched']['booleanValue'])
        self.assertTrue(saved['fields']['interested']['booleanValue'])

    def test_offline_queue_flushes_and_restores_another_cache(self):
        host = os.environ['FIRESTORE_EMULATOR_HOST']
        base = f'http://{host}/v1/projects/demo-medusa/databases/(default)/documents'
        remote = FirestoreMarks('testuser2', FirestoreTransport(lambda: 'owner', base), project='demo-medusa')
        with tempfile.TemporaryDirectory() as folder:
            one = ProfileState(Path(folder) / 'one.db')
            two = ProfileState(Path(folder) / 'two.db')
            one.change('testuser2', 'MS000001', 'progress', {'season': 1, 'episode': 2, 'at': None}, '2026-01-01T00:00:00Z', 'op1')
            self.assertEqual(len(one.pending('testuser2')), 1)
            one.sync('testuser2', remote)
            self.assertEqual(one.pending('testuser2'), [])
            two.sync('testuser2', remote)
            self.assertEqual(two.marks('testuser2')['MS000001']['progress']['episode'], 2)


if __name__ == '__main__':
    unittest.main()
