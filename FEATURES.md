# Medusa: Features

Every feature that was considered, what happened to it, and the build it first shipped in.
Check this file before shipping any change (`CLAUDE.md`). Update it only when a feature's status changes.

Status: **Shipped** (in a published build) · **Kept** (wanted, not built yet) · **Dropped** (decided against) · **Idea** (from the docs, not decided)

| Feature | Status | First build | Notes |
|---|---|---|---|
| Firebase catalogue and Google account sync | Shipped | v1.3.29 | Pipeline catalogue, Google profiles, offline cache and queued watched, interested and episode progress changes across Mac and TV. |
| Card previews and full title page (replaces the details panel) | Shipped | v1.3.31 | The focused shelf card opens to a wide backdrop card with details and plays its trailer after 2 s; OK grows it into a full-screen title page with the same player. Shelves start at their first card. |
| Service and app icons from the Pipeline (Dashboard Icons, selfh.st) | Shipped | v1.3.31 | `import_icons.py` stores them in Medusa.db with licences; published as Firestore `meta/icons`; the TV caches them and falls back to `Logos.kt`. |
| Home screen (brand, title, version card) | Dropped | v1.1.2 | Replaced by the stage 1 screens in v1.3.7. |
| Self-updater: "Check for updates" button, sha256 check, PackageInstaller | Shipped | v1.1.2 | Check on launch + button. Loop confirmed in v1.2.3. Button on the Settings screen from v1.3.7. |
| Stage 1 screens in Compose for TV, from the Mac app (header and tabs, Home, Movies, TV shows, Horror Standard, More, Universes and each universe, details panel, search, Settings) | Shipped | v1.3.7 | Empty template on placeholder data (`data/FakeMedusaRepository`). Published without the emulator update-loop test at Prince's request (2026-11-21). |
| Carousel trailers (android-youtube-player) | Shipped | v1.3.10 | Engine from tonight.js: hidden until 4.1 s of playback, 1.2 s fades, ends 6 s early, 3 s gap. Pauses under the details panel, when scrolled away and in the background. Broken-trailer reporting stays on the Mac. |
| Real database behind `MedusaRepository` (stage 2) | Shipped | v1.3.10 | Central catalogue in Supabase (view `app_titles`) built on the Mac from ~/Desktop/Films plus TMDB; the TV caches it. Watched and Interested stay on the TV. Upkeep stays on the Mac. |
| App icon (Medusa emblem) | Shipped | v1.3.4 | Current form from v1.3.6, history in `CHANGELOG.md`. |
| TV banner (Medusa artwork, 16:9) | Shipped | v1.3.4 | Current form from v1.3.6, history in `CHANGELOG.md`. |
| Loading screen recreated from the desktop Medusa app (light animation, lines in an editable file) | Shipped | v1.3.10 | 10 s, once per launch; lines in `res/values/loading_lines.xml`. |
| Automatic update checks on a timer + auto-install | Dropped | | Prince dropped it 2026-11-20. Checks stay on launch + button. |
| Quit Medusa from Settings | Shipped | v1.3.15 | Closes the app's task and returns to the launcher. |
| Showing `notes` from latest.json on screen | Idea | | From the updater's "Not implemented yet" list. |
| Auto-relaunch after update | Idea | | Android does not allow it directly. |
| Release (R8) builds | Shipped | v1.3.8 | Needed for speed: the debug APKs (v1.1.2 to v1.3.7) are debuggable and unoptimized, so Compose crawls on the TV. `scripts/release.sh` defaults to release. Emulator update-loop test v1.3.7 to v1.3.8 passed (2026-11-22). |
| Real service, IMDb and Rotten Tomatoes logos | Shipped | v1.3.10 | Converted from the Mac app's icons (`ui/components/Logos.kt`). |
| Watch now, Trailer and links open the TV apps | Shipped | v1.3.10 | JustWatch links; a note shows when no app takes the link. |
| Mac upkeep tools on the TV (Review, Database, sync, Add/Edit title) | Dropped | | Prince 2026-11-26: upkeep stays on the Mac. |
| Profiles (Who's watching, avatar in the header, profile page, add/edit/delete, own Watched and Interested) | Shipped | v1.3.10 | Built-in avatars, no sign-in. Synced through Supabase (profile_events inbox) into the Master by the Mac upkeeper from v1.3.11; newest change wins. Device photos: later. |
| QR sign-in without typing a code | Shipped | v1.3.26 | A short-lived pairing link sends the phone to Google; the TV exchanges the result using its private PKCE verifier. |
| TV phone sign-in and guest viewing | Shipped | v1.3.20 | Google device code and QR sign-in through an Edge Function; Google OAuth remains in testing mode. Guest changes stay on the TV. |
| Google account profiles and local sign-out | Shipped | v1.3.18 | Add a profile through Google sign-in; sign-out removes it from this TV without deleting its server history. Existing legacy profiles require an administrator to link them. Legacy profile sync access rules remain unchanged. |
| Sign in with Google per profile (name and photo) | Shipped | v1.3.13 | Credential Manager on the TV, Supabase Auth (Google ID token). Google Cloud project "Medusa TV", testing mode: only listed test users can sign in. |
