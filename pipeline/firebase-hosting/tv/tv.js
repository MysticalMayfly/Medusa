import { initializeApp } from 'https://www.gstatic.com/firebasejs/13.4.0/firebase-app.js';
import { getAuth, GoogleAuthProvider, inMemoryPersistence, setPersistence, signInWithPopup } from 'https://www.gstatic.com/firebasejs/13.4.0/firebase-auth.js';
import { getFirestore, doc, setDoc, serverTimestamp } from 'https://www.gstatic.com/firebasejs/13.4.0/firebase-firestore.js';

const fragment = new URLSearchParams(location.hash.slice(1));
const id = fragment.get('s') || '';
const secret = fragment.get('k') || '';
history.replaceState(null, '', location.pathname);
const status = document.querySelector('#status');
const button = document.querySelector('#sign-in');
const encode = bytes => btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
const decode = text => Uint8Array.from(atob(text.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - text.length % 4) % 4)), c => c.charCodeAt(0));

async function prepare() {
  if (!/^[A-Za-z0-9_-]{43}$/.test(id) || !/^[A-Za-z0-9_-]{43}$/.test(secret)) {
    throw new Error('Scan the sign-in code shown on your TV.');
  }
  const response = await fetch('/__/firebase/init.json', { cache: 'no-store' });
  if (!response.ok) throw new Error('Could not initialize sign-in.');
  const app = initializeApp(await response.json());
  const auth = getAuth(app);
  await setPersistence(auth, inMemoryPersistence);
  button.disabled = false;
  status.textContent = '';
  button.addEventListener('click', async () => {
    button.disabled = true;
    status.textContent = 'Opening Google sign-in…';
    try {
      const result = await signInWithPopup(auth, new GoogleAuthProvider());
      const credential = GoogleAuthProvider.credentialFromResult(result);
      if (!credential?.idToken) throw new Error('Google did not return an ID token.');
      const key = await crypto.subtle.importKey('raw', decode(secret), 'AES-GCM', false, ['encrypt']);
      const iv = crypto.getRandomValues(new Uint8Array(12));
      const plain = new TextEncoder().encode(JSON.stringify({idToken: credential.idToken, accessToken: credential.accessToken || null}));
      const ciphertext = await crypto.subtle.encrypt({name:'AES-GCM', iv, additionalData:new TextEncoder().encode(id)}, key, plain);
      await setDoc(doc(getFirestore(app), 'tv_pairs', id), {owner_uid: result.user.uid, iv: encode(iv),
        ciphertext: encode(new Uint8Array(ciphertext)), created_at: serverTimestamp()});
      status.textContent = 'Signed in. Return to your TV.';
    } catch (error) {
      status.textContent = 'Sign-in did not finish. Check your connection and scan a new code if needed.';
      button.disabled = false;
    }
  });
}
prepare().catch(error => { status.textContent = error.message || 'Could not prepare sign-in.'; });
