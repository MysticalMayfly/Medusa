import { initializeApp } from 'https://www.gstatic.com/firebasejs/13.4.0/firebase-app.js';
import { getAuth, GoogleAuthProvider, inMemoryPersistence, setPersistence, signInWithPopup } from 'https://www.gstatic.com/firebasejs/13.4.0/firebase-auth.js';

const params = new URLSearchParams(location.hash.slice(1));
const port = Number(params.get('port'));
const state = params.get('state') || '';
history.replaceState(null, '', location.pathname);
const status = document.querySelector('#status');
const button = document.querySelector('#sign-in');

async function prepare() {
  if (!Number.isInteger(port) || port < 1024 || port > 65535 || !/^[A-Za-z0-9_-]{43}$/.test(state)) {
    throw new Error('Open sign-in from the Medusa app on your Mac.');
  }
  const response = await fetch('/__/firebase/init.json', { cache: 'no-store' });
  if (!response.ok) throw new Error('Could not initialize sign-in.');
  const auth = getAuth(initializeApp(await response.json()));
  await setPersistence(auth, inMemoryPersistence);
  button.disabled = false;
  status.textContent = '';
  button.addEventListener('click', async () => {
    button.disabled = true;
    status.textContent = 'Opening Google sign-in…';
    try {
      const result = await signInWithPopup(auth, new GoogleAuthProvider());
      const user = result.user;
      const callback = new URL(`http://127.0.0.1:${port}/firebase-callback.html`);
      callback.hash = new URLSearchParams({ state, uid: user.uid, idToken: await user.getIdToken(), refreshToken: user.refreshToken });
      location.replace(callback.href);
    } catch (error) {
      status.textContent = 'Sign-in did not finish. Please try again.';
      button.disabled = false;
    }
  });
}
prepare().catch(error => { status.textContent = error.message || 'Could not prepare sign-in.'; });
