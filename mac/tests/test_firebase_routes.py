import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app import server
from app.firebase_accounts import AccountStore
from app.firebase_auth import LoginRequests
from app.firebase_profile_state import ProfileState


class FirebaseRoutesTest(unittest.TestCase):
    def test_login_callback_saves_profile_without_returning_tokens(self):
        class Sessions:
            def complete(self, state, port, uid, token, refresh):
                return {'uid': uid, 'name': 'Profile', 'email': None, 'photo_url': None}
        with tempfile.TemporaryDirectory() as folder:
            store = AccountStore(Path(folder) / 'accounts.json')
            handler = SimpleNamespace(server=SimpleNamespace(server_port=4321), json=lambda: {
                'state': 'state', 'uid': 'user1', 'idToken': 'secret', 'refreshToken': 'refresh'})
            with patch.object(server, 'firebase_sessions', Sessions()), patch.object(server, 'firebase_accounts', store), patch.object(server, 'start_firebase_watcher'):
                result = server.firebase_callback(handler, {})
            self.assertEqual(result, {'ok': True})
            self.assertEqual(store.read()['active'], 'user1')

    def test_login_opens_system_browser(self):
        handler = SimpleNamespace(server=SimpleNamespace(server_port=4321))
        with patch.object(server, 'firebase_sessions', object()), patch.object(server, 'firebase_requests', LoginRequests()), patch('app.server.webbrowser.open', return_value=True) as opened:
            self.assertTrue(server.firebase_login(handler, {})['ok'])
            self.assertIn('medusa-1e550.web.app/login/', opened.call_args.args[0])

    def test_mark_is_saved_locally_before_background_sync(self):
        with tempfile.TemporaryDirectory() as folder:
            store = AccountStore(Path(folder) / 'accounts.json')
            store.add({'uid': 'user1', 'name': 'One'})
            state = ProfileState(Path(folder) / 'state.db')
            handler = SimpleNamespace(json=lambda: {'title': 'MD000001', 'field': 'watched', 'value': True})
            with patch.object(server, 'firebase_accounts', store), patch.object(server, 'firebase_state', return_value=state), patch.object(server, 'firebase_background'):
                result = server.firebase_mark(handler, {})
            self.assertTrue(result['ok'])
            self.assertTrue(state.marks('user1')['MD000001']['watched'])
            self.assertEqual(len(state.pending('user1')), 1)

    def test_catalogue_reads_pipeline_and_profile_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            store = AccountStore(Path(folder) / 'accounts.json')
            store.add({'uid': 'user1', 'name': 'One'})
            state = ProfileState(Path(folder) / 'state.db')
            state.change('user1', 'MD000001', 'watched', True, '2026-01-01T00:00:00Z', 'a')
            records = {'MD000001': {'medusa_id': 'MD000001', 'title': 'Film', 'kind': 'movie'}}
            with patch.object(server, 'firebase_accounts', store), patch.object(server, 'firebase_state', return_value=state), patch('app.server.load_pipeline', return_value=records), patch('app.server.db.get_setting', return_value='dark'):
                result = server.firebase_catalogue(None, {})
            self.assertTrue(result['titles'][0]['watched'])

    def test_watcher_uses_the_isolated_firebase_environment(self):
        with patch.object(server.subprocess, 'Popen') as popen, patch.object(server, '_firebase_watcher', None):
            server.start_firebase_watcher('user1')
            command = popen.call_args.args[0]
            self.assertIn('app.firebase_watch', command)
            self.assertIn('user1', command)

    def test_signout_removes_only_the_selected_local_account(self):
        class Sessions:
            def sign_out(self, uid): self.removed = uid
        with tempfile.TemporaryDirectory() as folder:
            accounts = AccountStore(Path(folder) / 'accounts.json')
            accounts.add({'uid': 'user1', 'name': 'One'})
            accounts.add({'uid': 'user2', 'name': 'Two'})
            sessions = Sessions()
            handler = SimpleNamespace(json=lambda: {'uid': 'user2'})
            with patch.object(server, 'firebase_accounts', accounts), patch.object(server, 'firebase_sessions', sessions), patch.object(server, 'start_firebase_watcher') as watcher:
                self.assertTrue(server.firebase_signout(handler, {})['ok'])
            self.assertEqual(sessions.removed, 'user2')
            self.assertEqual(accounts.read()['active'], 'user1')
            watcher.assert_called_once_with('user1')

    def test_legacy_watched_route_uses_pipeline_id_for_firebase_profile(self):
        with tempfile.TemporaryDirectory() as folder:
            accounts = AccountStore(Path(folder) / 'accounts.json')
            accounts.add({'uid': 'user1', 'name': 'One'})
            state = ProfileState(Path(folder) / 'state.db')
            handler = SimpleNamespace(json=lambda: {'watched': True})
            with patch.object(server, 'firebase_accounts', accounts), patch.object(server, 'firebase_state', return_value=state), patch.object(server, 'firebase_background'), patch.object(server.db, 'connect', side_effect=AssertionError('Legacy database must not be accessed')):
                server.title_watched(handler, {}, '2')
            self.assertTrue(state.marks('user1')['MD000001']['watched'])

    def test_firebase_mode_blocks_legacy_catalogue_edits(self):
        with tempfile.TemporaryDirectory() as folder:
            accounts = AccountStore(Path(folder) / 'accounts.json')
            accounts.add({'uid': 'user1', 'name': 'One'})
            handler = SimpleNamespace(json=lambda: {'title': 'Changed'})
            with patch.object(server, 'firebase_accounts', accounts), patch.object(server.db, 'connect', side_effect=AssertionError('Legacy database must not be accessed')):
                with self.assertRaises(server.HttpError):
                    server.title_edit(handler, {}, '2')

    def test_progress_route_queues_for_the_active_pipeline_show(self):
        with tempfile.TemporaryDirectory() as folder:
            accounts = AccountStore(Path(folder) / 'accounts.json')
            accounts.add({'uid': 'user1', 'name': 'One'})
            state = ProfileState(Path(folder) / 'state.db')
            handler = SimpleNamespace(json=lambda: {'action': 'next'})
            title = {'id': 3, 'type': 'show', 'episodes': [8, 6]}
            with patch.object(server, 'firebase_accounts', accounts), patch.object(server, 'firebase_state', return_value=state), patch.object(server, 'firebase_background'), patch.object(server, 'firebase_title', return_value=title), patch.object(server.db, 'connect', side_effect=AssertionError('Legacy database must not be accessed')):
                result = server.title_progress(handler, {}, '3')
            self.assertEqual((result['prog_season'], result['prog_episode']), (1, 1))
            self.assertEqual(state.marks('user1')['MS000001']['progress']['episode'], 1)

    def test_firebase_mode_cannot_mutate_legacy_database_tools(self):
        self.assertFalse(server.firebase_write_allowed('POST', '/api/titles/2/rematch'))
        self.assertFalse(server.firebase_write_allowed('POST', '/api/trailer/report'))
        self.assertFalse(server.firebase_write_allowed('POST', '/api/db/cell'))
        self.assertTrue(server.firebase_write_allowed('PATCH', '/api/titles/2'))
        self.assertTrue(server.firebase_write_allowed('POST', '/api/titles/2/watched'))


if __name__ == '__main__':
    unittest.main()
