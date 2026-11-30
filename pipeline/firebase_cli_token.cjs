// Use the already-authorized Firebase CLI session; never write the access token to disk.
const fs = require('fs');
const path = require('path');

async function main() {
  const executable = process.env.PATH.split(path.delimiter).map(dir => path.join(dir, 'firebase'))
    .find(candidate => { try { return fs.statSync(candidate).isFile(); } catch (_) { return false; } });
  if (!executable) throw new Error('Firebase CLI was not found');
  const real = fs.realpathSync(executable);
  const auth = require(path.join(path.dirname(path.dirname(real)), 'auth.js'));
  const account = auth.getGlobalDefaultAccount();
  if (!account || !account.tokens || !account.tokens.refresh_token) throw new Error('Firebase CLI is not signed in');
  const token = await auth.getAccessToken(account.tokens.refresh_token, []);
  if (!token.access_token || !token.expires_at) throw new Error('Firebase CLI did not return a usable token');
  process.stdout.write(JSON.stringify({access_token: token.access_token, expires_at: token.expires_at}));
}
main().catch(error => { process.stderr.write(error.message + '\n'); process.exitCode = 1; });
