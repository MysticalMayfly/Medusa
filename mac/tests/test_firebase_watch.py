import tempfile
import unittest
from pathlib import Path

from app.firebase_profile_state import ProfileState
from app.firebase_watch import apply_snapshot


class WatchTest(unittest.TestCase):
    def test_snapshot_updates_cache_without_dropping_pending_changes(self):
        class Document:
            id = 'MD000001'
            def to_dict(self): return {'watched': True}
        with tempfile.TemporaryDirectory() as folder:
            state = ProfileState(Path(folder) / 'state.db')
            state.change('user1', 'MD000001', 'interested', True, '2026-01-02T00:00:00Z', 'b')
            apply_snapshot(state, 'user1', [Document()])
            self.assertTrue(state.marks('user1')['MD000001']['watched'])
            self.assertTrue(state.marks('user1')['MD000001']['interested'])


if __name__ == '__main__':
    unittest.main()
