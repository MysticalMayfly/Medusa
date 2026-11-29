# Medusa: running the backend on the Mac (replaces Supabase)

The TV app's catalogue, profiles, sign-in and sync move from Supabase to a small server on the Mac
(`server/medusa_api.py`, Python standard library, one SQLite file). Google still checks every sign-in
(Google Cloud project "Medusa TV"). Tailscale Funnel gives the Mac one public HTTPS address, so the TV and any
phone reach it from anywhere with nothing installed on them.

**When the Mac is asleep or off:** the TV keeps working from its own copy (catalogue, profiles, Watched,
Interested, progress). Changes wait on the TV and send when the Mac is back. Only adding a new account
(QR sign-in) needs the Mac awake.

| Item | Value |
|---|---|
| Server code | `server/medusa_api.py` (tests: `python3 -m unittest discover -s server/tests`) |
| Settings | `~/Library/Application Support/Medusa/medusa-api.env` (template `server/medusa-api.env.example`) |
| Database | `~/Library/Application Support/Medusa/medusa-api.db` (not on the Desktop: iCloud and SQLite do not mix) |
| Session key | `~/Library/Application Support/Medusa/session-secret` (made on first start; losing it only signs TVs out) |
| Log | `/tmp/medusa-api.log` |
| Start at login | `~/Library/LaunchAgents/com.priyabrat.medusa-api.plist` (template `server/com.priyabrat.medusa-api.plist`) |

All commands run in Terminal on the Mac, from the project folder:

```bash
cd ~/AndroidStudioProjects/Medusa
```

## 1. Save the Supabase data (before 1 December)

Read only; nothing in Supabase changes. Uses `~/Desktop/Medusa/.supabase.env` as the upkeeper does.

```bash
python3 scripts/migrate/export_supabase.py
```

It prints row counts and the folder, `~/Desktop/Medusa/supabase-export-<date>/`. Keep that folder.
Run it again just before step 7 so the newest Watched and progress changes come along (importing twice is safe).

## 2. Tailscale Funnel: the Mac's public address

```bash
tailscale funnel --bg 8787
tailscale funnel status
```

The first time, Tailscale asks you to allow Funnel and HTTPS for your tailnet in its admin page. The status line
shows the address, like `https://<mac-name>.<tailnet>.ts.net`. That is the **public URL** below.
(If the Tailscale app on the Mac has no `tailscale` command, use the one inside the app:
`/Applications/Tailscale.app/Contents/MacOS/Tailscale funnel --bg 8787`.)

## 3. Google Cloud Console (project "Medusa TV")

1. Open console.cloud.google.com, pick the project **Medusa TV**.
2. **Google Auth Platform > Clients**, open the **Web** client (its id is `googleWebClientId` in `supabase.properties`).
3. Under **Authorized redirect URIs** add `<public URL>/auth/v1/callback` and save.
   Leave the old Supabase one until everything works.
4. Copy the **Client secret** (or add a new secret there). It goes in the settings file, nowhere else.
5. **Audience**: the app stays in Testing. Every Google account that signs in on the TV must be listed under
   **Test users**.

The Android client in the same project stays as it is (the TV's account picker uses it).

## 4. Settings file and first start

```bash
mkdir -p ~/Library/Application\ Support/Medusa
cp server/medusa-api.env.example ~/Library/Application\ Support/Medusa/medusa-api.env
open -e ~/Library/Application\ Support/Medusa/medusa-api.env
```

Fill in `MEDUSA_PUBLIC_URL` (step 2), `GOOGLE_WEB_CLIENT_ID` and `GOOGLE_WEB_CLIENT_SECRET` (step 3). Save.

## 5. Start it at every login

```bash
sed "s|REPLACE_PROJECT|$PWD|" server/com.priyabrat.medusa-api.plist > ~/Library/LaunchAgents/com.priyabrat.medusa-api.plist
launchctl load ~/Library/LaunchAgents/com.priyabrat.medusa-api.plist
tail -n 5 /tmp/medusa-api.log
```

The log should say `Medusa API on http://127.0.0.1:8787`. To stop it:
`launchctl unload ~/Library/LaunchAgents/com.priyabrat.medusa-api.plist`.

## 6. Load the data and check from outside

```bash
python3 server/medusa_api.py import ~/Desktop/Medusa/supabase-export-<date>
python3 scripts/catalogue/build_catalogue.py publish
python3 server/medusa_api.py status
```

`publish` now goes to the Mac server by itself (it uses Supabase only while the settings file is missing).
On your phone, with Wi-Fi off, open `<public URL>/health`. It should show `{"ok":true}`.

## 7. Point the app at the Mac (build b29)

1. In `supabase.properties` (project root, git-ignored) set `url=<public URL>` and `publishableKey=medusa-mac`.
   Keep `googleWebClientId` as it is. No code changes: the server answers the same paths Supabase did.
2. Follow `docs/release.md` for b29 (versionCode 29, CHANGELOG row first, release build, `check_apk.py` PASS, publish).
3. On the TV: Check for updates, install b29.
4. Each account profile on the TV signs in once more (the old Supabase sessions cannot carry over):
   sign out of the profile, then Add account and scan the QR. Its Watched, Interested and progress come back,
   because the export kept the same account ids.

## Upkeep

- Catalogue: `python3 scripts/catalogue/build_catalogue.py upkeep` (or `publish`), as before.
- Backup: `python3 server/medusa_api.py backup` saves a copy to `~/Desktop/Medusa/backups/`.
- Supabase is no longer used once b29 is on the TV. Nothing there needs deleting now.
