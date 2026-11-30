import unittest

from app.firebase_marks import merge_mark, FirestoreMarks, encode_value, decode_value


class MarkMergeTest(unittest.TestCase):
    def test_independent_fields_are_preserved(self):
        row = {'watched': True, 'watched_at': 'date', 'watched_updated_at': '2026-01-01T00:00:00Z', 'watched_operation_id': 'a'}
        change = {'field': 'interested', 'value': True, 'watched_at': None, 'changed_at': '2026-01-02T00:00:00Z', 'operation_id': 'b'}
        updated = merge_mark(row, change)
        self.assertTrue(updated['watched'])
        self.assertEqual(updated['watched_at'], 'date')
        self.assertTrue(updated['interested'])

    def test_old_events_are_not_reapplied_and_conflicts_fail(self):
        change = {'field': 'watched', 'value': True, 'watched_at': 'date', 'changed_at': '2026-01-02T00:00:00Z', 'operation_id': 'a'}
        row = merge_mark({}, change)
        self.assertEqual(merge_mark(row, change), row)
        self.assertEqual(merge_mark(row, dict(change, value=False, changed_at='2026-01-01T00:00:00Z')), row)
        with self.assertRaises(ValueError):
            merge_mark(row, dict(change, value=False))

    def test_timestamp_comparison_preserves_android_nanosecond_precision(self):
        first = {'field': 'watched', 'value': True, 'watched_at': None, 'changed_at': '2026-01-02T00:00:00.000000002Z', 'operation_id': 'a'}
        older = dict(first, value=False, changed_at='2026-01-02T00:00:00.000000001Z', operation_id='z')
        row = merge_mark({}, first)
        self.assertEqual(merge_mark(row, older), row)

    def test_firestore_values_round_trip(self):
        value = {'season': 2, 'episode': 3, 'at': None}
        self.assertEqual(decode_value(encode_value(value)), value)

    def test_concurrent_write_retries_against_fresh_state(self):
        class Transport:
            def __init__(self): self.calls = []; self.reads = 0
            def request(self, method, path, payload=None):
                self.calls.append((method, path, payload))
                if method == 'GET':
                    self.reads += 1
                    return 200, {'updateTime': '2026-01-01T00:00:00Z', 'fields': {'interested': {'booleanValue': True}}}
                return (412, {}) if self.reads == 1 else (200, {})
        transport = Transport()
        client = FirestoreMarks('user1', transport)
        client.send('MD000001', {'field': 'watched', 'value': True, 'watched_at': None, 'changed_at': '2026-01-02T00:00:00Z', 'operation_id': 'a'})
        self.assertEqual(transport.reads, 2)
        self.assertTrue(transport.calls[-1][2]['writes'][0]['update']['fields']['interested']['booleanValue'])

    def test_fetch_reads_all_pages(self):
        class Transport:
            def request(self, method, path, payload=None):
                if 'pageToken=' not in path:
                    return 200, {'documents': [{'name': 'a/MD000001', 'fields': {'watched': {'booleanValue': True}}}], 'nextPageToken': 'next'}
                return 200, {'documents': [{'name': 'a/MS000002', 'fields': {'interested': {'booleanValue': True}}}]}
        marks = FirestoreMarks('user1', Transport()).fetch()
        self.assertEqual(marks['MD000001']['watched'], True)
        self.assertEqual(marks['MS000002']['interested'], True)


if __name__ == '__main__':
    unittest.main()
