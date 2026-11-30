"""Use the explicitly authorized Firebase CLI login without creating another key file.

The CLI has no public token-export interface, so this small adapter uses its
installed Node module. If a future CLI update changes that module, publishing
fails closed and the cached catalogue remains available.
"""
import datetime
import json
import os
from pathlib import Path
import subprocess

from google.auth.credentials import Credentials

HELPER = Path(__file__).resolve().with_name('firebase_cli_token.cjs')


class FirebaseCliCredentials(Credentials):
    def refresh(self, request):
        env = os.environ.copy()
        env['MEDUSA_TOKEN_HELPER'] = str(HELPER)
        result = subprocess.run(
            ['npx', '--yes', '--package=firebase-tools', '-c', 'node "$MEDUSA_TOKEN_HELPER"'],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=60,
        )
        if result.returncode:
            raise RuntimeError('Could not refresh the Firebase CLI session; check firebase login')
        value = json.loads(result.stdout)
        self.token = value['access_token']
        # google-auth expects a naive UTC datetime in its expiry field.
        self.expiry = datetime.datetime.utcfromtimestamp(value['expires_at'] / 1000)
