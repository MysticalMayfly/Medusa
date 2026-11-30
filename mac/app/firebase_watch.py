"""Listen for changes to the active account without repeatedly polling Firestore."""
import argparse
import datetime
import json
import os
from pathlib import Path
import threading
import time

from .firebase_auth import FirebaseSessions, FirebaseTokenClient, Keychain, LoginRequests
from .firebase_marks import FirestoreMarks, FirestoreTransport
from .firebase_profile_state import ProfileState
from .pipeline_catalogue import local_id


def apply_snapshot(state, uid, documents):
    records = {}
    for doc in documents:
        if local_id(doc.id) is None:
            raise ValueError('Invalid title ID in profile snapshot')
        records[doc.id] = doc.to_dict()
    state.replace_remote(uid, records)


def main():
    from google.auth.credentials import Credentials
    from google.cloud import firestore

    parser = argparse.ArgumentParser()
    parser.add_argument('uid')
    parser.add_argument('--parent-pid', type=int, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    config = json.loads((root / 'app/firebase_project.json').read_text())
    sessions = FirebaseSessions(LoginRequests(), FirebaseTokenClient(config['apiKey']), Keychain())
    state = ProfileState(root / 'data/firebase-state.db')
    remote = FirestoreMarks(args.uid, FirestoreTransport(lambda: sessions.id_token(args.uid)))

    class UserCredentials(Credentials):
        def refresh(self, request):
            self.token = sessions.id_token(args.uid)
            self.expiry = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) + datetime.timedelta(minutes=50)

    def callback(documents, changes, read_time):
        try:
            apply_snapshot(state, args.uid, documents)
            state.flush(args.uid, remote)
        except Exception as exc:
            # Never print tokens, profile values or the exception payload.
            print('Profile synchronization will retry:', type(exc).__name__, flush=True)

    client = firestore.Client(project=config['projectId'], credentials=UserCredentials())
    watch = client.collection('profiles').document(args.uid).collection('marks').on_snapshot(callback)
    try:
        while True:
            try:
                os.kill(args.parent_pid, 0)
            except OSError:
                break
            time.sleep(10)
    finally:
        watch.unsubscribe()
        client.close()


if __name__ == '__main__':
    main()
