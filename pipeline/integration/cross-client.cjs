const path = require('node:path');
const { spawnSync } = require('node:child_process');
const { initializeApp, deleteApp } = require('firebase/app');
const { getAuth, connectAuthEmulator, GoogleAuthProvider, signInWithCredential } = require('firebase/auth');
const { getFirestore, connectFirestoreEmulator, doc, getDoc, terminate } = require('firebase/firestore');

(async () => {
  const app = initializeApp({projectId:'demo-medusa', apiKey:'fake-api-key'});
  const auth = getAuth(app);
  connectAuthEmulator(auth, 'http://127.0.0.1:19099', {disableWarnings:true});
  const subject = process.env.MEDUSA_TEST_SUBJECT || 'cross';
  const result = await signInWithCredential(auth, GoogleAuthProvider.credential(JSON.stringify({sub:subject,email:`${subject}@example.test`,email_verified:true})));
  const token = await result.user.getIdToken();
  const firestore = getFirestore(app);
  connectFirestoreEmulator(firestore, '127.0.0.1', 18080);
  const processResult = spawnSync(process.env.MEDUSA_TEST_PYTHON || 'python3', ['cross-client.py'], {
    cwd: process.cwd(), encoding:'utf8',
    env:{...process.env, PYTHONPATH:path.resolve(__dirname, '../../mac'), MEDUSA_TEST_UID:result.user.uid, MEDUSA_TEST_TOKEN:token}
  });
  if (processResult.status !== 0) throw new Error(processResult.stderr || 'Mac test failed');
  const snapshot = await getDoc(doc(firestore, 'profiles', result.user.uid, 'marks', process.env.MEDUSA_TEST_TITLE || 'MD000001'));
  if (!snapshot.exists() || snapshot.data().watched !== true || snapshot.data().progress?.episode !== 2) throw new Error('The second client did not observe the mark');
  console.log('Two authenticated clients shared the same profile mark');
  await terminate(firestore);
  await deleteApp(app);
})().catch(error => {console.error(error.message); process.exitCode=1});
