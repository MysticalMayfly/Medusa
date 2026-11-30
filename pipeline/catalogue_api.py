"""Local, read-only catalogue API. Not yet suitable for public exposure.

Run: python3 catalogue_api.py [--port 8765] [--db /path/to/Medusa.db]
This initial endpoint deliberately binds to loopback until authentication exists.
"""
import argparse
import hashlib
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, urlsplit

DEFAULT_DB = Path(__file__).resolve().parent / 'Medusa.db'
TABLES = ('titles', 'shows', 'platforms', 'offers', 'posters', 'backdrops', 'trailers', 'franchises')


def catalogue(path):
    """Read every table in one transaction, so an update cannot mix generations."""
    uri = 'file:' + quote(str(Path(path).resolve()), safe='/') + '?mode=ro'
    with sqlite3.connect(uri, uri=True, timeout=10) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        return {table: [dict(row) for row in db.execute('SELECT * FROM "' + table + '"')]
                for table in TABLES}


def make_handler(path):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            endpoint = urlsplit(self.path).path
            try:
                if endpoint == '/health':
                    body, status = {'ok': True}, 200
                elif endpoint == '/v1/catalogue':
                    body, status = {'schema_version': 1, 'catalogue': catalogue(path)}, 200
                else:
                    body, status = {'error': 'Not found'}, 404
            except sqlite3.Error:
                body, status = {'error': 'Catalogue unavailable'}, 503
            payload = json.dumps(body, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            tag = '"' + hashlib.sha256(payload).hexdigest() + '"' if status == 200 and endpoint == '/v1/catalogue' else None
            if tag and self.headers.get('If-None-Match') == tag:
                self.send_response(304)
                self.send_header('ETag', tag)
                self.send_header('Cache-Control', 'private, no-cache')
                self.end_headers()
                return
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(payload)))
            if tag:
                self.send_header('ETag', tag)
            self.send_header('Cache-Control', 'private, no-cache' if tag else 'no-store')
            self.end_headers()
            self.wfile.write(payload)
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--db', type=Path, default=DEFAULT_DB)
    args = parser.parse_args()
    server = ThreadingHTTPServer(('127.0.0.1', args.port), make_handler(args.db))
    print(f'Local catalogue API: http://127.0.0.1:{server.server_port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
