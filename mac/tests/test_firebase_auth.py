import unittest
from unittest.mock import patch

from app.firebase_auth import LoginRequests, FirebaseTokenClient, Keychain, FirebaseSessions


class LoginRequestsTest(unittest.TestCase):
    def test_state_is_single_use_and_bound_to_port(self):
        requests = LoginRequests(clock=lambda: 100)
        url, state = requests.start(4321)
        self.assertIn('medusa-1e550.web.app', url)
        self.assertFalse(requests.consume(state, 4322))
        self.assertTrue(requests.consume(state, 4321))
        self.assertFalse(requests.consume(state, 4321))

    def test_expired_state_is_rejected(self):
        current = [100]
        requests = LoginRequests(clock=lambda: current[0])
        _, state = requests.start(4321)
        current[0] += 301
        self.assertFalse(requests.consume(state, 4321))

    def test_token_is_checked_against_the_signed_in_google_user(self):
        def post(endpoint, payload):
            return {'users': [{'localId': 'user1', 'providerUserInfo': [{'providerId': 'google.com'}]}]}
        tokens = FirebaseTokenClient('test', post)
        self.assertEqual(tokens.verify('id-token', 'user1')['localId'], 'user1')
        with self.assertRaises(ValueError):
            tokens.verify('id-token', 'different-user')

    def test_rejects_a_non_google_account(self):
        tokens = FirebaseTokenClient('test', lambda endpoint, payload: {'users': [{'localId': 'user1'}]})
        with self.assertRaises(ValueError):
            tokens.verify('id-token', 'user1')

    def test_keychain_password_is_not_a_process_argument(self):
        with patch('app.firebase_auth.subprocess.run') as run:
            run.return_value.returncode = 0
            Keychain().save('user1', 'test-secret')
            args, kwargs = run.call_args
            self.assertNotIn('test-secret', args[0])
            self.assertIn('test-secret', kwargs['input'])

    def test_login_verifies_and_keeps_tokens_out_of_the_returned_profile(self):
        class Tokens:
            def refresh(self, refresh, uid): return {'user_id': uid, 'id_token': 'new-id', 'refresh_token': 'new-refresh', 'expires_in': '3600'}
            def verify(self, token, uid): return {'localId': uid, 'displayName': 'Name', 'email': 'mail@example.com'}
        class Store:
            def save(self, uid, refresh): self.saved = (uid, refresh)
            def load(self, uid): return self.saved[1]
        requests = LoginRequests(clock=lambda: 100)
        store = Store()
        sessions = FirebaseSessions(requests, Tokens(), store, clock=lambda: 100)
        _, state = requests.start(4321)
        profile = sessions.complete(state, 4321, 'user1', 'old-id', 'old-refresh')
        self.assertEqual(profile['uid'], 'user1')
        self.assertNotIn('id_token', profile)
        self.assertEqual(store.saved, ('user1', 'new-refresh'))
        self.assertEqual(sessions.id_token('user1'), 'new-id')
        with self.assertRaises(ValueError):
            sessions.complete(state, 4321, 'user1', 'old-id', 'old-refresh')


if __name__ == '__main__':
    unittest.main()
