const { readFileSync } = require('node:fs');
const { initializeTestEnvironment, assertFails, assertSucceeds } = require('@firebase/rules-unit-testing');
const { doc, getDoc, setDoc, deleteDoc, collection, getDocs, serverTimestamp } = require('firebase/firestore');

(async () => {
  const env = await initializeTestEnvironment({ projectId: 'demo-medusa',
    firestore: { rules: readFileSync('firestore.rules', 'utf8') } });
  try {
    await env.withSecurityRulesDisabled(async c => setDoc(doc(c.firestore(), 'catalogue/MD000001'), {title: 'A'}));
    const alice = env.authenticatedContext('alice', {firebase:{sign_in_provider:'google.com'}}).firestore();
    const bob = env.authenticatedContext('bob', {firebase:{sign_in_provider:'google.com'}}).firestore();
    const anon = env.unauthenticatedContext().firestore();
    await assertSucceeds(getDoc(doc(alice, 'catalogue/MD000001')));
    await assertFails(getDoc(doc(anon, 'catalogue/MD000001')));
    await assertFails(setDoc(doc(alice, 'catalogue/MD000001'), {title: 'tampered'}));
    await assertSucceeds(setDoc(doc(alice, 'profiles/alice/marks/MD000001'), {watched: true, interested: false, watched_operation_id: 'device-event-1'}));
    await assertFails(getDoc(doc(bob, 'profiles/alice/marks/MD000001')));
    await assertFails(setDoc(doc(bob, 'profiles/alice/marks/MD000001'), {watched: true}));
    await assertFails(setDoc(doc(alice, 'profiles/alice/marks/MD000001'), {watched: 'yes'}));
    await assertFails(setDoc(doc(alice, 'profiles/alice/marks/MD000001'), {watched_at: 'x'.repeat(1000)}));
    await assertFails(setDoc(doc(alice, 'profiles/alice/marks/MD000001'), {watched_operation_id: 'x'.repeat(1000)}));
    await assertFails(setDoc(doc(alice, 'profiles/alice/marks/not-a-title'), {watched: true}));
    await assertFails(setDoc(doc(alice, 'profiles/alice'), {name: 'x'.repeat(5000)}));
    await assertSucceeds(setDoc(doc(alice, 'profiles/alice'), {name: 'Alice'}));
    await assertFails(getDoc(doc(bob, 'profiles/alice')));
    await assertSucceeds(setDoc(doc(alice, 'profiles/alice/marks/MS000001'), {progress: {season: 1, episode: 2, at: '2026-11-30T00:00:00Z'}}));
    await assertFails(setDoc(doc(alice, 'profiles/alice/marks/MS000001'), {progress: {season: -1}}));
    await assertFails(setDoc(doc(alice, 'profiles/alice/marks/MS000001'), {progress: {extra: 'not allowed'}}));
    const pairing = 'A'.repeat(43);
    const googleAlice = env.authenticatedContext('alice', {firebase:{sign_in_provider:'google.com'}}).firestore();
    const pairReader = env.authenticatedContext('pair-reader', {firebase:{sign_in_provider:'anonymous'}}).firestore();
    await assertFails(getDoc(doc(pairReader, 'catalogue/MD000001')));
    await assertFails(setDoc(doc(pairReader, 'profiles/pair-reader/marks/MD000001'), {watched:true}));
    const encrypted = {owner_uid: 'alice', iv: 'x'.repeat(16), ciphertext: 'x'.repeat(40), created_at: serverTimestamp()};
    await assertFails(setDoc(doc(anon, `tv_pairs/${pairing}`), encrypted));
    await assertSucceeds(setDoc(doc(googleAlice, `tv_pairs/${pairing}`), encrypted));
    await assertFails(getDoc(doc(anon, `tv_pairs/${pairing}`)));
    await assertSucceeds(getDoc(doc(pairReader, `tv_pairs/${pairing}`)));
    await assertFails(getDocs(collection(anon, 'tv_pairs')));
    await assertFails(setDoc(doc(alice, `tv_pairs/${pairing}`), encrypted));
    await assertFails(deleteDoc(doc(bob, `tv_pairs/${pairing}`)));
    await assertSucceeds(deleteDoc(doc(alice, `tv_pairs/${pairing}`)));
    console.log('Firestore authorization tests passed');
  } finally { await env.cleanup(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
