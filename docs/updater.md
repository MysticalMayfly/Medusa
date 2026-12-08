# Medusa: Self-updater

How the in-app updater works, and what must stay compatible so every installed version can
still reach the next one.

## Files

| File | Role |
|---|---|
| `app/src/main/java/com/priyabrat/medusa/update/Updater.kt` | Check, download, verify, install. Holds `MANIFEST_URL`. |
| `app/src/main/java/com/priyabrat/medusa/update/UpdateInfo.kt` | Parses `latest.json`. |
| `app/src/main/java/com/priyabrat/medusa/update/InstallResultReceiver.kt` | Receives the PackageInstaller result. |
| `app/src/main/java/com/priyabrat/medusa/MainActivity.kt` | Owns the `Updater` and turns its state into the Settings screen's state; the button press comes back here. |
| `app/src/main/java/com/priyabrat/medusa/ui/settings/SettingsScreen.kt` | Shows the "Check for updates" button, status and progress (gear icon, top right). |
| `app/src/main/AndroidManifest.xml` | `INTERNET`, `REQUEST_INSTALL_PACKAGES`, `<receiver .update.InstallResultReceiver exported=false>`. |

## Flow

1. **Launch:** `MainActivity.onCreate` calls `updater.check()` once (not on rotation).
2. **Check:** GET `MANIFEST_URL?t=<millis>`, parse JSON, compare versions: `versionName` (e.g. 1.3.41) with the installed version (e.g. 1.3.40), part by part (`Updater.isNewer`). When the names can't tell (versions before v1.3.40 were all named "1.3"), `versionCode` against the installed `longVersionCode` decides. Versions before v1.3.40 only compare `versionCode`, which is why it must keep going up.
   - Higher: state `Available`, button text becomes "Install v<versionName>".
   - Equal or lower: "You are on the latest version".
3. **Download** (button press): stream `apkUrl` to `cacheDir/updates/medusa-<version>.apk` (folder cleared first), compute SHA-256 while downloading, progress bar 0-100.
   - If `sha256` is present and does not match: file deleted, "Update failed: checksum mismatch".
4. **Permission:** if `packageManager.canRequestPackageInstalls()` is false, open `Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES` for Medusa and wait. `onResume` continues the install once granted. If the TV has no such screen, the user is told to enable it under Settings > Apps > Security > Unknown sources.
5. **Install:** `PackageInstaller` session, `MODE_FULL_INSTALL`, `setAppPackageName(packageName)`, `setRequireUserAction(USER_ACTION_NOT_REQUIRED)`. Commit with an **explicit** `PendingIntent` to `InstallResultReceiver` using `FLAG_UPDATE_CURRENT | FLAG_MUTABLE` (mutable is required so the system can attach the result extras).
6. **Result** (`InstallResultReceiver`):
   - `STATUS_PENDING_USER_ACTION`: launch the system confirm dialog (`EXTRA_INTENT`).
   - `STATUS_SUCCESS`: Android replaces the app and kills the process. The app does not reopen by itself; the user opens it again. Expected.
   - Anything else: Toast "Update failed: <message>" + Logcat.

Logcat tag: **`MedusaUpdater`** (logs installed vs latest version, failures, install status).

## The `latest.json` contract (frozen)

Location: branch `updates`, repo root. URL: "Update manifest" in `docs/RULES.md`, Frozen identifiers.

Example only (made-up values, not the current state):

```json
{
  "versionCode": 1003041,
  "versionName": "1.3.41",
  "apkUrl": "https://raw.githubusercontent.com/MysticalMayfly/medusa/updates/medusa-1.3.41.apk",
  "sha256": "<64 lowercase hex chars of the APK file>",
  "notes": "plain text, from the Changes cell of the version's CHANGELOG.md row"
}
```

| Field | Type | Required | Rule |
|---|---|---|---|
| `versionCode` | integer | yes | Equals the APK's hidden versionCode (worked out from the version, `docs/RULES.md` rule 4). Read with `getLong`. Versions before v1.3.40 compare only this. |
| `versionName` | string | yes | Equals the APK's versionName. Shown on the button. |
| `apkUrl` | string (https) | yes | Must already exist on the branch. Pattern: `.../updates/<APK name>`, named per `docs/RULES.md` rule 4 (the app does not care about the name). |
| `sha256` | string | optional in code, **always set it** | SHA-256 of the exact APK file. |
| `notes` | string | optional | Not shown yet. `scripts/release.sh` fills it from the Changes cell of the version's `CHANGELOG.md` row. |

- **Only ever add fields. Never rename, remove or change the type of these five.** Old installed versions parse this file with their own old code.
- Valid JSON only (no comments, no trailing commas). `scripts/release.sh` generates it from the APK, so use that.
- Plain HTTPS GET with redirects must keep working (old versions use `HttpURLConnection`, follow same-protocol redirects, send `User-Agent: Medusa-Updater`).

## Caching

- `raw.githubusercontent.com` caches files for up to ~5 minutes. The `?t=` query does **not** bypass it.
- After a publish, the TV may see the old version for up to 5 minutes. Not a bug. Never "fix" it by changing the URL.

## Why updates can fail (and the fix)

| Symptom | Cause | Fix |
|---|---|---|
| "package appears to be invalid" (File Manager) | APK is `testOnly` (Studio Run output) | Publish the Assemble/assembleRelease APK. check_apk blocks this. |
| `INSTALL_FAILED_UPDATE_INCOMPATIBLE` / signature mismatch | APK signed with a different key | Rebuild with `keystore.properties` present. If a wrong-key APK was installed, the only fix is uninstall + sideload. |
| `INSTALL_FAILED_VERSION_DOWNGRADE` | version not higher | Raise `MEDUSA_VERSION`. |
| `INSTALL_FAILED_OLDER_SDK` | `minSdk` above 34 | Keep `minSdk = 34`. |
| "Update failed: HTTP 404" | latest.json or APK missing on `updates` | Commit both files together; wait for cache. |
| "checksum mismatch" | APK changed after latest.json was made | Regenerate latest.json with `release.sh`. |
| Stuck on "Allow Medusa to install apps" | Unknown-sources permission off | TV Settings > Apps > Security > Unknown sources > Medusa ON. |

## Changing the updater safely

- See rule 13 in `docs/RULES.md` (emulator update-loop test before publishing).
- The version that ships a new updater is still installed by the **old** updater. Only the version after it uses the new code. So both must work.
- **Moving the update channel** (new host, new URL, private repo, server on a PC): 
  1. Ship a "bridge" version through the **current** channel whose `MANIFEST_URL` points to the new location.
  2. Confirm the TV runs the bridge version.
  3. Keep the old `latest.json` pointing at the bridge version for as long as any device might still be on an old version. Never delete the old channel early.
- Private repo is not supported: the app has no token. Keep the repo public.
