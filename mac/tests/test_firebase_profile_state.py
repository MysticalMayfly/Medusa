import tempfile
import unittest
from pathlib import Path

from app.firebase_profile_state import ProfileState


class ProfileStateTest(unittest.TestCase):
    def test_offline_changes_are_durable_and_separate_per_user(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'state.db'
            state = ProfileState(path)
            state.change('user1', 'MD000001', 'watched', True, '2026-01-01T00:00:00Z', 'a')
            state.change('user2', 'MD000001', 'interested', True, '2026-01-01T00:00:00Z', 'b')
            reopened = ProfileState(path)
            self.assertTrue(reopened.marks('user1')['MD000001']['watched'])
            self.assertNotIn('interested', reopened.marks('user1')['MD000001'])
            self.assertTrue(reopened.marks('user2')['MD000001']['interested'])
            self.assertEqual(len(reopened.pending('user1')), 1)

    def test_remote_refresh_overlays_changes_made_during_fetch(self):
        with tempfile.TemporaryDirectory() as folder:
            state = ProfileState(Path(folder) / 'state.db')
            class Remote:
                def send(self, title, op): raise OSError('offline')
                def fetch(self):
                    state.change('user1', 'MD000001', 'interested', True, '2026-01-02T00:00:00Z', 'b')
                    return {'MD000001': {'watched': True, 'watched_at': None, 'watched_updated_at': '2026-01-01T00:00:00Z', 'watched_operation_id': 'a'}}
            state.sync('user1', Remote())
            result = state.marks('user1')['MD000001']
            self.assertTrue(result['watched'])
            self.assertTrue(result['interested'])
            self.assertEqual(len(state.pending('user1')), 1)

    def test_live_snapshot_keeps_pending_local_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            state = ProfileState(Path(folder) / 'state.db')
            state.change('user1', 'MD000001', 'interested', True, '2026-01-02T00:00:00Z', 'b')
            state.replace_remote('user1', {'MD000001': {'watched': True}})
            self.assertTrue(state.marks('user1')['MD000001']['watched'])
            self.assertTrue(state.marks('user1')['MD000001']['interested'])
