import sqlite3
import unittest

from app.firebase_outbox import Outbox


class OutboxTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.outbox = Outbox(self.db)

    def test_coalesces_per_account_title_and_field(self):
        self.outbox.enqueue('user1', 'MD000001', 'watched', False, '2026-01-01T00:00:00Z', 'a')
        self.outbox.enqueue('user1', 'MD000001', 'watched', True, '2026-01-02T00:00:00Z', 'b')
        self.outbox.enqueue('user2', 'MD000001', 'watched', False, '2026-01-01T00:00:00Z', 'c')
        self.outbox.enqueue('user1', 'MD000001', 'interested', True, '2026-01-01T00:00:00Z', 'd')
        self.assertEqual(len(self.outbox.pending('user1')), 2)
        self.assertEqual(len(self.outbox.pending('user2')), 1)
        watched = next(x for x in self.outbox.pending('user1') if x['field'] == 'watched')
        self.assertTrue(watched['value'])

    def test_failed_send_keeps_change_and_newer_change_is_not_deleted(self):
        self.outbox.enqueue('user1', 'MD000001', 'watched', True, '2026-01-01T00:00:00Z', 'a')
        def offline(_):
            raise OSError('offline')
        with self.assertRaises(OSError):
            self.outbox.flush('user1', offline)
        self.assertEqual(len(self.outbox.pending('user1')), 1)
        def send(_):
            self.outbox.enqueue('user1', 'MD000001', 'watched', False, '2026-01-02T00:00:00Z', 'b')
            raise OSError('connection lost after sending')
        with self.assertRaises(OSError):
            self.outbox.flush('user1', send)
        self.assertEqual(self.outbox.pending('user1')[0]['operation_id'], 'b')


if __name__ == '__main__':
    unittest.main()
