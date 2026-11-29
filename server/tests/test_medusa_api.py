"""End-to-end tests of the Mac backend over real HTTP, with Google faked. Run: python3 -m unittest discover -s server/tests"""
import gzip
import hashlib
import json
import os
import pathlib
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import medusa_api as api  # noqa: E402

WEB = 'web-client.apps.googleusercontent.com'


class FakeGoogle(api.Google):
    def __init__(self):
        super().__init__({'GOOGLE_WEB_CLIENT_ID': WEB, 'GOOGLE_WEB_CLIENT_SECRET': 's'}, fetch=self.answer)
        self.tokens = {}

    def issue(self, sub, email, nonce=None, aud=WEB):
        token = 'idt-%d' % len(self.tokens)
        self.tokens[token] = {'sub': sub, 'email': email, 'email_verified': 'true', 'aud': aud, 'iss': 'accounts.google.com',
                              'exp': str(api.now() + 600), 'name': 'Prince', 'picture': 'https://example.test/p.jpg',
                              **({'nonce': hashlib.sha256(nonce.encode()).hexdigest()} if nonce else {})}
        return token

    def answer(self, url, data=None):
        if url.startswith('https://oauth2.googleapis.com/tokeninfo?'):
            t = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)['id_token'][0]
            return (200, self.tokens[t]) if t in self.tokens else (400, {})
        if url == 'https://oauth2.googleapis.com/token' and data['code'] == 'google-code':
            return 200, {'id_token': self.issue('sub-qr', 'qr@example.test')}
        return 400, {}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.db = api.connect(os.path.join(self.dir.name, 'a.db'))
        self.google = FakeGoogle()
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), None)
        base = 'http://127.0.0.1:%d' % self.httpd.server_address[1]
        self.app = api.Medusa(self.db, {'MEDUSA_PUBLIC_URL': base}, google=self.google, secret=b'test-secret')
        self.httpd.RequestHandlerClass = api.make_handler(self.app)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = base
        self.opener = urllib.request.build_opener(NoRedirect)

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.db.close()
        self.dir.cleanup()

    def call(self, method, path, body=None, token=None, raw=False, headers=None):
        h = dict(headers or {})
        if token:
            h['Authorization'] = 'Bearer ' + token
        if body is not None:
            h['Content-Type'] = 'application/json'
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode() if body is not None else None, headers=h, method=method)
        try:
            r = self.opener.open(req, timeout=10)
        except urllib.error.HTTPError as e:
            r = e
        data = r.read()
        if raw:
            return r.status, r.headers, data
        text = data.decode()
        return r.status, (json.loads(text) if text and r.headers.get('Content-Type', '').startswith('application/json') else text)

    def sign_in(self, sub='sub-1', email='me@example.test'):
        nonce = 'raw-nonce'
        status, s = self.call('POST', '/auth/v1/token?grant_type=id_token',
                              {'provider': 'google', 'id_token': self.google.issue(sub, email, nonce), 'nonce': nonce})
        self.assertEqual(200, status, s)
        return s

    def link(self, s):
        uid = s['user']['id']
        pid = 'g' + uid.replace('-', '')
        status, _ = self.call('POST', '/rest/v1/account_profile_links', {'user_id': uid, 'profile_id': pid}, s['access_token'])
        return status, pid

    def test_catalogue_pages_scores_and_gzip(self):
        titles = [{'id': i, 'kind': 'movie', 'title': 'T%d' % i, 'rt_score': 90, 'imdb_rating': 7.5, 'imdb_votes': 1000,
                   'tmdb_rating': 7.0, 'india_status': 'unknown', 'services': [], 'watch': []} for i in range(2, 2502)]
        api.publish_catalogue(self.db, {'titles': titles, 'services': [{'code': 'nf', 'name': 'Netflix'}], 'platforms': []})
        got = []
        while True:
            status, page = self.call('GET', '/rest/v1/app_titles?select=*&order=id&limit=1000&offset=%d' % len(got))
            got += page
            if len(page) < 1000:
                break
        self.assertEqual(2500, len(got))
        self.assertEqual(79.0, got[0]['score'])   # (360+300+70+60)/(4+4+1+1)
        self.assertFalse(got[0]['avail'])
        status, headers, data = self.call('GET', '/rest/v1/services?select=*', raw=True, headers={'Accept-Encoding': 'gzip'})
        self.assertEqual(200, status)
        status, headers, data = self.call('GET', '/rest/v1/app_titles?select=*&limit=1000', raw=True, headers={'Accept-Encoding': 'gzip'})
        self.assertEqual('gzip', headers.get('Content-Encoding'))
        self.assertEqual(1000, len(json.loads(gzip.decompress(data))))

    def test_sign_in_link_sync_and_privacy(self):
        s = self.sign_in()
        status, pid = self.link(s)
        self.assertEqual(201, status)
        self.assertEqual(409, self.link(s)[0])
        tok = s['access_token']
        status, rows = self.call('GET', '/rest/v1/account_profile_links?select=profile_id&user_id=eq.' + s['user']['id'], token=tok)
        self.assertEqual([pid], [r['profile_id'] for r in rows])
        events = [{'profile_id': pid, 'kind': 'profile', 'title_id': None, 'value': {'name': 'Prince', 'avatar': 2}, 'created_at': '2026-11-29T10:00:00Z', 'device': 'tv'},
                  {'profile_id': pid, 'kind': 'watched', 'title_id': 42, 'value': {'on': True, 'at': '2026-11-29T10:01:00Z'}, 'created_at': '2026-11-29T10:01:00Z'},
                  {'profile_id': pid, 'kind': 'watched', 'title_id': 42, 'value': {'on': False}, 'created_at': '2026-11-29T09:00:00Z'},
                  {'profile_id': pid, 'kind': 'progress', 'title_id': 42, 'value': {'season': 2, 'episode': 3, 'at': '2026-11-29T10:02:00Z'}, 'created_at': '2026-11-29T10:02:00Z'},
                  {'profile_id': pid, 'kind': 'delete_profile', 'title_id': None, 'value': {}, 'created_at': '2026-11-29T10:03:00Z'}]
        self.assertEqual(201, self.call('POST', '/rest/v1/profile_events', events, tok)[0])
        status, ps = self.call('GET', '/rest/v1/profiles?select=*&id=eq.' + pid, token=tok)
        self.assertEqual('Prince', ps[0]['name'])
        status, rows = self.call('GET', '/rest/v1/profile_titles?select=*&profile_id=eq.%s&order=title_id&limit=1000&offset=0' % pid, token=tok)
        self.assertTrue(rows[0]['watched'])           # the older "off" change lost to the newer "on"
        self.assertEqual((2, 3), (rows[0]['prog_season'], rows[0]['prog_episode']))
        other = self.sign_in('sub-2', 'other@example.test')
        self.assertEqual([], self.call('GET', '/rest/v1/profiles?select=*&id=eq.' + pid, token=other['access_token'])[1])
        self.assertEqual(403, self.call('POST', '/rest/v1/profile_events', events[:1], other['access_token'])[0])
        self.assertEqual(401, self.call('GET', '/rest/v1/profiles?select=*&id=eq.' + pid)[0])
        self.assertEqual(401, self.call('GET', '/rest/v1/profiles?select=*&id=eq.' + pid, token=tok[:-2] + 'xx')[0])

    def test_wrong_audience_or_nonce_is_refused(self):
        t = self.google.issue('s', 'a@example.test', 'n', aud='someone-else')
        self.assertEqual(400, self.call('POST', '/auth/v1/token?grant_type=id_token', {'id_token': t, 'nonce': 'n'})[0])
        t = self.google.issue('s', 'a@example.test', 'n')
        self.assertEqual(400, self.call('POST', '/auth/v1/token?grant_type=id_token', {'id_token': t, 'nonce': 'x'})[0])

    def test_refresh_rotates_with_short_grace(self):
        s = self.sign_in()
        status, s2 = self.call('POST', '/auth/v1/token?grant_type=refresh_token', {'refresh_token': s['refresh_token']})
        self.assertEqual(200, status)
        self.assertEqual(s['user']['id'], s2['user']['id'])
        # A lost reply: the old token still works inside the grace window.
        self.assertEqual(200, self.call('POST', '/auth/v1/token?grant_type=refresh_token', {'refresh_token': s['refresh_token']})[0])
        self.db.execute('UPDATE refresh_tokens SET replaced_at=replaced_at-1000')
        self.db.commit()
        self.assertEqual(400, self.call('POST', '/auth/v1/token?grant_type=refresh_token', {'refresh_token': s['refresh_token']})[0])

    def test_qr_pairing_end_to_end(self):
        verifier = 'v' * 43
        pid, secret = 'a' * 32, 'b' * 43
        status, body = self.call('POST', '/functions/v1/tv-pair/start', {'id': pid, 'secret': secret, 'challenge': api.pkce_challenge(verifier)})
        self.assertEqual(201, status)
        self.assertEqual(202, self.call('POST', '/functions/v1/tv-pair/poll', {'id': pid, 'secret': secret})[0])
        # The phone opens the QR link -> our authorize -> Google.
        r = self.call('GET', urllib.parse.urlsplit(body['url']).path, raw=True)
        self.assertEqual(302, r[0])
        r = self.call('GET', urllib.parse.urlsplit(r[1]['Location']).path + '?' + urllib.parse.urlsplit(r[1]['Location']).query, raw=True)
        google = r[1]['Location']
        self.assertTrue(google.startswith('https://accounts.google.com/'))
        state = urllib.parse.parse_qs(urllib.parse.urlsplit(google).query)['state'][0]
        # Google sends the phone back to our callback, which sends it to the pairing page with a one-time code.
        r = self.call('GET', '/auth/v1/callback?code=google-code&state=' + state, raw=True)
        back = urllib.parse.urlsplit(r[1]['Location'])
        status, text = self.call('GET', back.path + '?' + back.query)
        self.assertEqual(200, status)
        self.assertIn('Sign-in complete', text)
        self.assertEqual(404, self.call('POST', '/functions/v1/tv-pair/poll', {'id': pid, 'secret': 'x' * 43})[0])
        status, got = self.call('POST', '/functions/v1/tv-pair/poll', {'id': pid, 'secret': secret})
        self.assertEqual(200, status)
        self.assertEqual(404, self.call('POST', '/functions/v1/tv-pair/poll', {'id': pid, 'secret': secret})[0])
        self.assertEqual(400, self.call('POST', '/auth/v1/token?grant_type=pkce', {'auth_code': got['code'], 'code_verifier': 'w' * 43})[0])
        status, s = self.call('POST', '/auth/v1/token?grant_type=pkce', {'auth_code': got['code'], 'code_verifier': verifier})
        self.assertEqual(200, status)
        self.assertEqual('qr@example.test', s['user']['email'])
        self.assertEqual(400, self.call('POST', '/auth/v1/token?grant_type=pkce', {'auth_code': got['code'], 'code_verifier': verifier})[0])

    def test_authorize_only_returns_to_our_pairing_page(self):
        q = urllib.parse.urlencode({'provider': 'google', 'redirect_to': 'https://evil.test/x', 'code_challenge': 'c' * 43, 'code_challenge_method': 's256'})
        self.assertEqual(400, self.call('GET', '/auth/v1/authorize?' + q, raw=True)[0])

    def test_import_keeps_ids_so_history_returns_on_sign_in(self):
        uid = '11111111-2222-3333-4444-555555555555'
        pid = 'g' + uid.replace('-', '')
        folder = pathlib.Path(self.dir.name) / 'export'
        folder.mkdir()
        dump = lambda n, v: (folder / (n + '.json')).write_text(json.dumps(v))
        dump('users', [{'id': uid, 'email': 'Me@Example.test', 'google_sub': None, 'created_at': '2026-11-20T00:00:00Z'}])
        dump('profiles', [{'id': pid, 'name': 'Me', 'avatar': 1, 'photo_url': None, 'updated_at': '2026-11-27T00:00:00+00:00'}])
        dump('account_profile_links', [{'user_id': uid, 'profile_id': pid, 'created_at': '2026-11-27T00:00:00Z'}])
        dump('profile_titles', [{'profile_id': pid, 'title_id': 10, 'watched': True, 'updated_at': '2026-11-27T00:00:00Z'}])
        dump('titles', [{'id': 10, 'kind': 'movie', 'title': 'X'}])
        counts = api.import_export(self.db, str(folder))
        self.assertEqual(1, counts['profile_titles'])
        api.import_export(self.db, str(folder))       # twice is harmless
        s = self.sign_in('google-sub-of-me', 'me@example.test')
        self.assertEqual(uid, s['user']['id'])       # matched by email, so the same profile id
        status, rows = self.call('GET', '/rest/v1/profile_titles?select=*&profile_id=eq.' + pid, token=s['access_token'])
        self.assertEqual([10], [r['title_id'] for r in rows])
        self.assertEqual(1, len(self.call('GET', '/rest/v1/app_titles?select=*')[1]))


if __name__ == '__main__':
    unittest.main()
