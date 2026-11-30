const params = new URLSearchParams(location.hash.slice(1));
// Fragments are never sent to the local server; remove credentials from the visible URL immediately.
history.replaceState(null, '', location.pathname);
const status = document.querySelector('#status');
try {
  const payload = Object.fromEntries(['state', 'uid', 'idToken', 'refreshToken'].map(key => [key, params.get(key) || '']));
  const response = await fetch('/api/firebase/callback', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload), cache: 'no-store'
  });
  if (!response.ok) throw new Error('Sign-in could not be completed. Start again in Medusa.');
  status.textContent = 'Signed in. You can close this tab and return to Medusa.';
} catch (error) {
  status.textContent = error.message || 'Sign-in could not be completed.';
}
