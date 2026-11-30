"""Local profile selection; credentials stay in the Mac keychain."""
import json
import os
from pathlib import Path
import tempfile
import threading

from .firebase_auth import Keychain


class AccountStore:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.RLock()

    def read(self):
        with self.lock:
            if not self.path.exists():
                return {'accounts': [], 'active': None}
            return json.loads(self.path.read_text())

    def _write(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, filename = tempfile.mkstemp(prefix='.firebase-accounts-', dir=str(self.path.parent))
        try:
            with os.fdopen(fd, 'w') as out:
                json.dump(data, out, ensure_ascii=False)
                out.flush()
                os.fsync(out.fileno())
            os.replace(filename, self.path)
        finally:
            if os.path.exists(filename):
                os.unlink(filename)

    def add(self, profile):
        uid = Keychain._uid(profile.get('uid'))
        clean = {field: profile.get(field) for field in ('uid', 'name', 'email', 'photo_url')}
        with self.lock:
            data = self.read()
            data['accounts'] = [item for item in data['accounts'] if item['uid'] != uid] + [clean]
            data['active'] = uid
            data['enabled'] = True
            self._write(data)

    def select(self, uid):
        with self.lock:
            data = self.read()
            if not any(item['uid'] == uid for item in data['accounts']):
                raise ValueError('Unknown account')
            data['active'] = uid
            self._write(data)

    def remove(self, uid):
        with self.lock:
            data = self.read()
            data['accounts'] = [item for item in data['accounts'] if item['uid'] != uid]
            if data['active'] == uid:
                data['active'] = data['accounts'][0]['uid'] if data['accounts'] else None
            self._write(data)
