# Firebase architecture

The Mac Pipeline SQLite database is the source of catalogue data. The publisher writes changed records to Firestore and commits a revision only after all writes finish. The Android TV keeps an atomic local copy and fetches changed records when the revision changes. The Mac reads its local Pipeline database. Google sign-in identifies each account; each account's watched, interested and episode progress marks live under its own Firestore profile. Both clients keep pending offline edits and retry them when connectivity returns.

Firebase Authentication, Firestore security rules and Firebase Hosting provide the public authenticated service; there is no public listener on the Mac and no fixed IP or domain is needed. `pipeline/catalogue_api.py` is a separate local-only diagnostic endpoint and must not be exposed to the internet.

## Setup

1. Create a Firebase project with Firestore, enable Google and anonymous authentication (anonymous access is used only for encrypted TV pairing), and register the Android package and its signing certificate. Put the downloaded `google-services.json` at `app/google-services.json`. Never commit signing keys or service-account credentials.
2. Deploy `pipeline/firestore.rules` and `pipeline/firebase-hosting` using Firebase CLI after checking the project selection. Generate `mac/app/firebase_project.json` from the Firebase web app configuration: it needs `apiKey`, `projectId`, `authDomain`, and `appId`. These are public client identifiers, not service-account credentials.
3. Put the Pipeline directory at `~/Desktop/Medusa/Pipeline`, with a compatible `Medusa.db`. Create `pipeline/.venv-firebase` with Python and install `pipeline/requirements-firebase.txt`. Authenticate the Firebase CLI for the publisher or configure application-default credentials. Set the intended project ID in `firebase_publisher.py` before publishing to another project.
4. The publisher defaults to a dry run. Use `.venv-firebase/bin/python firebase_publisher.py --firebase-cli --apply` from the Pipeline directory to publish, and arrange a launch agent at login if automatic updates are wanted. Preserve `.firebase-publisher-state.db`: it records publication revisions, fingerprints and the daily write budget. The existing Mac installation runs a launch agent at login and hourly, and invokes the publisher after a successful Pipeline save.
5. Put the `mac` directory at `~/Desktop/Medusa Mac` and launch `Start-Medusa.command`. The repository contains an empty legacy seed, not the owner's catalogue or watch history. Use Settings to sign in with Google; new profiles start fresh. Install an Android build signed with the existing release key for in-place updates, then scan its sign-in QR code.

## Offline and quota limits

The publisher reserves at most 3,000 Firestore writes per Pacific quota day by default and does no cloud writes when the catalogue is unchanged. Android reads catalogue deltas and profile changes; initial catalogue download reads each title. Pairing briefly polls while a QR code is active. Profile edits, listeners, reconnects, and other clients also consume quota, so the publisher cap is not a project-wide guarantee. Firebase Spark can stop requests if shared free quotas are exhausted; no design can promise unlimited free use. Monitor Firebase usage and retain local backups.

Each profile's edits remain in its own local outbox until synchronized. Firestore access is limited by `firestore.rules`; only a Google-authenticated user may read the catalogue or access their own profile. The temporary anonymous pairing account can only retrieve a high-entropy pairing document, whose credential is encrypted with a separate key in the QR. The pairing page requires internet access. Mac catalogue management remains in Pipeline; some older Mac editing functions are disabled while using Firebase profiles.

## Tests

Run the Pipeline unit tests with `python3 -m unittest discover -s pipeline -p 'test_*.py'` (emulator-specific tests require Firestore emulator configuration). From `mac`, run `python3 -m unittest discover -s tests -p 'test_firebase*.py'`. Android unit tests run with `./gradlew testDebugUnitTest`; Android Firebase integration tests require Auth and Firestore emulators and a compatible Android emulator.
