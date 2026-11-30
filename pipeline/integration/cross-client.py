import os
import tempfile
from pathlib import Path

from app.firebase_marks import FirestoreMarks, FirestoreTransport
from app.firebase_profile_state import ProfileState

uid = os.environ['MEDUSA_TEST_UID']
token = os.environ['MEDUSA_TEST_TOKEN']
title = os.environ.get('MEDUSA_TEST_TITLE', 'MD000001')
base = 'http://127.0.0.1:18080/v1/projects/demo-medusa/databases/(default)/documents'
remote = FirestoreMarks(uid, FirestoreTransport(lambda: token, base), project='demo-medusa')
with tempfile.TemporaryDirectory() as folder:
    state = ProfileState(Path(folder) / 'profile.db')
    state.change(uid, title, 'watched', True, '2026-01-01T00:00:00Z', 'mac-operation')
    state.change(uid, title, 'progress', {'season': 1, 'episode': 2, 'at': None}, '2026-01-03T00:00:00Z', 'mac-progress')
    state.sync(uid, remote)
    assert not state.pending(uid)
    assert state.marks(uid)[title]['watched'] is True
print('Mac profile write succeeded with a Firebase user token')
