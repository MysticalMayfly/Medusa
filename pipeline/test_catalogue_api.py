import json
import sqlite3
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import catalogue_api


class CatalogueApiTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        path = Path(self.temp.name) / 'catalogue.db'
        self.db_path = path
        with sqlite3.connect(path) as conn:
            for table in catalogue_api.TABLES:
                conn.execute(f'CREATE TABLE "{table}" (medusa_id TEXT, title TEXT)')
            conn.execute('INSERT INTO titles VALUES (?, ?)', ('MD000001', 'Example'))
            conn.execute('INSERT INTO shows VALUES (?, ?)', ('MS000001', 'Show'))
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), catalogue_api.make_handler(path))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f'http://127.0.0.1:{self.server.server_port}'

    def test_catalogue_keeps_original_title_ids(self):
        with urlopen(self.url + '/v1/catalogue') as response:
            data = json.load(response)
        self.assertEqual(data['schema_version'], 1)
        self.assertEqual(data['catalogue']['titles'][0]['medusa_id'], 'MD000001')
        self.assertEqual(data['catalogue']['shows'][0]['medusa_id'], 'MS000001')

    def test_missing_route_returns_404(self):
        with self.assertRaises(HTTPError) as result:
            urlopen(self.url + '/missing')
        self.assertEqual(result.exception.code, 404)

    def test_unchanged_catalogue_returns_304_without_body(self):
        with urlopen(self.url + '/v1/catalogue') as response:
            tag = response.headers['ETag']
        self.assertTrue(tag)
        with self.assertRaises(HTTPError) as result:
            urlopen(Request(self.url + '/v1/catalogue', headers={'If-None-Match': tag}))
        self.assertEqual(result.exception.code, 304)
        self.assertEqual(result.exception.read(), b'')

    def test_changed_catalogue_returns_new_data(self):
        with urlopen(self.url + '/v1/catalogue') as response:
            tag = response.headers['ETag']
        with sqlite3.connect(self.db_path) as conn:
            conn.execute('UPDATE titles SET title = ? WHERE medusa_id = ?', ('Updated', 'MD000001'))
        with urlopen(Request(self.url + '/v1/catalogue', headers={'If-None-Match': tag})) as response:
            self.assertNotEqual(response.headers['ETag'], tag)
            self.assertEqual(json.load(response)['catalogue']['titles'][0]['title'], 'Updated')


if __name__ == '__main__':
    unittest.main()
