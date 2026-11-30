"""One-use state for a system-browser Firebase sign-in."""
import secrets
import threading
import time
import json
import re
import subprocess
from urllib.parse import urlencode, quote
from urllib.request import Request, urlopen


class LoginRequests:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.pending = {}

    def start(self, port):
        if not isinstance(port, int) or not 1024 <= port <= 65535:
            raise ValueError('Invalid local sign-in port')
        state = secrets.token_urlsafe(32)
        with self.lock:
            now = self.clock()
            self.pending = {key: value for key, value in self.pending.items() if value[1] > now}
            self.pending[state] = (port, now + 300)
        url = 'https://medusa-1e550.web.app/login/#' + urlencode({'port': port, 'state': state})
        return url, state

    def consume(self, state, port):
        if not isinstance(state, str):
            return False
        with self.lock:
            item = self.pending.get(state)
            if not item or item[0] != port or item[1] <= self.clock():
                return False
            del self.pending[state]
            return True


class FirebaseTokenClient:
    def __init__(self, api_key, post=None):
        self.api_key = api_key
        self.post = post or self._post

    def _post(self, endpoint, payload):
        url = endpoint + '?key=' + quote(self.api_key, safe='')
        form = endpoint.startswith('https://securetoken.googleapis.com/')
        body = urlencode(payload).encode() if form else json.dumps(payload).encode()
        content_type = 'application/x-www-form-urlencoded' if form else 'application/json'
        request = Request(url, data=body, method='POST', headers={'Content-Type': content_type})
        with urlopen(request, timeout=20) as response:
            return json.load(response)

    def verify(self, id_token, uid):
        response = self.post('https://identitytoolkit.googleapis.com/v1/accounts:lookup', {'idToken': id_token})
        users = response.get('users') or []
        if len(users) != 1 or users[0].get('localId') != uid:
            raise ValueError('Could not verify the Google account')
        if not any(item.get('providerId') == 'google.com' for item in users[0].get('providerUserInfo', [])):
            raise ValueError('A Google account is required')
        return users[0]

    def refresh(self, refresh_token, uid):
        response = self.post('https://securetoken.googleapis.com/v1/token',
                             {'grant_type': 'refresh_token', 'refresh_token': refresh_token})
        if response.get('user_id') != uid or not response.get('id_token') or not response.get('refresh_token'):
            raise ValueError('Could not refresh this account')
        return response


class Keychain:
    service = 'Medusa Firebase refresh token'

    @staticmethod
    def _uid(uid):
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', uid or ''):
            raise ValueError('Invalid profile ID')
        return uid

    def save(self, uid, refresh_token):
        uid = self._uid(uid)
        if not re.fullmatch(r'[A-Za-z0-9._~+/=-]{1,4096}', refresh_token or ''):
            raise ValueError('Invalid account credential')
        # Send the credential over stdin, so it never appears in the process list.
        command = 'add-generic-password -U -a "' + uid + '" -s "' + self.service + '" -w "' + refresh_token + '"\n'
        result = subprocess.run(['/usr/bin/security', '-i'], input=command, text=True,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        if result.returncode:
            raise RuntimeError('Could not save account credentials in the Mac keychain')

    def load(self, uid):
        result = subprocess.run(['/usr/bin/security', 'find-generic-password', '-a', self._uid(uid),
                                 '-s', self.service, '-w'], text=True, capture_output=True, timeout=30)
        if result.returncode:
            raise RuntimeError('Could not read account credentials from the Mac keychain')
        return result.stdout.rstrip('\n')

    def delete(self, uid):
        result = subprocess.run(['/usr/bin/security', 'delete-generic-password', '-a', self._uid(uid),
                                 '-s', self.service], text=True, capture_output=True, timeout=30)
        if result.returncode:
            raise RuntimeError('Could not remove account credentials from the Mac keychain')


class FirebaseSessions:
    def __init__(self, requests, tokens, keychain, clock=time.monotonic):
        self.requests, self.tokens, self.keychain, self.clock = requests, tokens, keychain, clock
        self.lock = threading.Lock()
        self.cache = {}

    def _remember(self, uid, result):
        lifetime = max(0, min(3600, int(result.get('expires_in', 3600))) - 120)
        self.cache[uid] = (result['id_token'], self.clock() + lifetime)

    def complete(self, state, port, uid, id_token, refresh_token):
        Keychain._uid(uid)
        if not isinstance(id_token, str) or not 1 <= len(id_token) <= 16384 or not isinstance(refresh_token, str) or not 1 <= len(refresh_token) <= 4096:
            raise ValueError('Invalid account credentials')
        if not self.requests.consume(state, port):
            raise ValueError('Sign-in expired or was already used')
        self.tokens.verify(id_token, uid)
        renewed = self.tokens.refresh(refresh_token, uid)
        user = self.tokens.verify(renewed['id_token'], uid)
        with self.lock:
            self.keychain.save(uid, renewed['refresh_token'])
            self._remember(uid, renewed)
        return {'uid': uid, 'name': user.get('displayName') or 'Profile',
                'email': user.get('email'), 'photo_url': user.get('photoUrl')}

    def id_token(self, uid):
        Keychain._uid(uid)
        with self.lock:
            cached = self.cache.get(uid)
            if cached and cached[1] > self.clock():
                return cached[0]
            token = self.keychain.load(uid)
            renewed = self.tokens.refresh(token, uid)
            if renewed['refresh_token'] != token:
                self.keychain.save(uid, renewed['refresh_token'])
            self._remember(uid, renewed)
            return renewed['id_token']

    def sign_out(self, uid):
        Keychain._uid(uid)
        with self.lock:
            self.keychain.delete(uid)
            self.cache.pop(uid, None)
