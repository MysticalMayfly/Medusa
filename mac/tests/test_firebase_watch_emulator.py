import os
import tempfile
import threading
import unittest
from pathlib import Path

from app.firebase_profile_state import ProfileState
from app.firebase_watch import apply_snapshot


@unittest.skipUnless(os.environ.get('FIRESTORE_EMULATOR_HOST'), 'requires a local Firestore emulator')
class WatchIntegrationTest(unittest.TestCase):
    def test_watch_updates_the_local_account_cache(self):
        from google.cloud import firestore
        client = firestore.Client(project='demo-medusa')
        with tempfile.TemporaryDirectory() as folder:
            state = ProfileState(Path(folder) / 'state.db')
            event = threading.Event()
            errors = []
            def callback(documents, changes, read_time):
                try:
                    apply_snapshot(state, 'watchuser', documents)
                except Exception as error:
                    errors.append(error)
                event.set()
            watch = client.collection('profiles').document('watchuser').collection('marks').on_snapshot(callback)
            try:
                self.assertTrue(event.wait(10))
                event.clear()
                client.collection('profiles').document('watchuser').collection('marks').document('MD000001').set({'watched': True})
                self.assertTrue(event.wait(10))
                self.assertEqual(errors, [])
                self.assertTrue(state.marks('watchuser')['MD000001']['watched'])
            finally:
                watch.unsubscribe()
                client.close()


if __name__ == '__main__':
    unittest.main()
