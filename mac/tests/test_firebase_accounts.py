import tempfile
import unittest
from pathlib import Path

from app.firebase_accounts import AccountStore


class AccountStoreTest(unittest.TestCase):
    def test_accounts_are_separate_and_can_be_selected(self):
        with tempfile.TemporaryDirectory() as folder:
            store = AccountStore(Path(folder) / 'accounts.json')
            store.add({'uid': 'user1', 'name': 'One'})
            store.add({'uid': 'user2', 'name': 'Two'})
            store.select('user1')
            self.assertEqual(store.read()['active'], 'user1')
            self.assertEqual(len(store.read()['accounts']), 2)
            store.remove('user1')
            self.assertEqual(store.read()['active'], 'user2')
            self.assertEqual(store.read()['accounts'][0]['name'], 'Two')
            store.remove('user2')
            self.assertTrue(store.read()['enabled'])


if __name__ == '__main__':
    unittest.main()
