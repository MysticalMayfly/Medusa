package com.priyabrat.medusa

import android.os.Bundle
import android.content.Context
import coil3.disk.directory
import android.net.ConnectivityManager
import android.net.Network
import android.view.KeyEvent
import androidx.compose.foundation.layout.Box
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.activity.compose.setContent
import androidx.appcompat.app.AppCompatActivity
import androidx.credentials.exceptions.GetCredentialCancellationException
import androidx.credentials.exceptions.NoCredentialException
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.repeatOnLifecycle
import com.priyabrat.medusa.data.LibraryRepository
import com.priyabrat.medusa.data.library.FirebaseAccounts
import com.priyabrat.medusa.data.library.FirebaseCatalogue
import com.priyabrat.medusa.data.library.FirebaseProfileCoordinator
import com.priyabrat.medusa.data.library.FirebaseTvPairing
import com.priyabrat.medusa.data.library.Profiles
import com.google.firebase.firestore.FirebaseFirestore
import com.google.firebase.firestore.ListenerRegistration
import com.google.firebase.firestore.MetadataChanges
import com.priyabrat.medusa.ui.profiles.TvSignInDialog
import kotlinx.coroutines.Job
import kotlinx.coroutines.CancellationException
import com.priyabrat.medusa.data.library.Library
import com.priyabrat.medusa.data.library.LibraryStore
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale
import com.priyabrat.medusa.ui.boot.BootScreen
import com.priyabrat.medusa.ui.model.SettingsUiState
import com.priyabrat.medusa.ui.shell.MedusaApp
import com.priyabrat.medusa.ui.theme.MedusaTheme
import com.priyabrat.medusa.update.Updater

/**
 * Hosts the Compose UI and owns the self-updater wiring (docs/RULES.md rule 11).
 * The "Check for updates" button now sits on the Settings screen; it calls [Updater.onButtonPressed] here.
 */
class MainActivity : AppCompatActivity(), Updater.Listener {

    private companion object {
        /** The intro plays once per process: coming back to Medusa while it is still in memory skips it. */
        var introPlayed = false
    }

    private lateinit var updater: Updater
    private var signInVisible by mutableStateOf(false)
    private var signInChallenge by mutableStateOf<FirebaseTvPairing.Challenge?>(null)
    private var signInJob: Job? = null

    /** Your library, imported once from the Mac (Settings > Import library from Mac); screens stay the same. */
    private val accounts by lazy { FirebaseAccounts(applicationContext) }
    private val coordinator by lazy { FirebaseProfileCoordinator(applicationContext, accounts) }
    private val libraryStore by lazy { LibraryStore(applicationContext, firebase = true) }
    private val repository by lazy { LibraryRepository(libraryStore, coordinator).also { r ->
        r.googleSignedIn = { runCatching { accounts.signedIn(it) }.getOrDefault(false) }
    } }
    private var catalogueListener: ListenerRegistration? = null
    private var catalogueUid: String? = null
    private var catalogueJob: Job? = null
    private var catalogueRefreshPending = false
    /** The catalogue revision the listener last asked for, so repeat signals for it are ignored. */
    private var listenedRevision: Long? = null
    /** The library on screen, for the Settings line when a check finds nothing new. */
    private var shownLibrary: Library? = null
    private val connectivity by lazy { getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager }
    private val networkCallback = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) {
            lifecycleScope.launch { runCatching { repository.syncProfiles() } }
        }
    }

    private var settings by mutableStateOf(
        SettingsUiState(version = "", status = "", buttonLabel = "", buttonEnabled = true, progressPercent = null, updateWaiting = false),
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Images: a smaller memory cache than Coil's default (the TV has little free memory), cached on disk instead.
        // Disk: Coil's default is 2% of free space (often 40 to 100 MB on a TV box, a few hundred backdrops), so
        // posters and backdrops were downloaded again. Here: up to 1 GB (the whole collection, about 650 MB for
        // 2,529 titles, fits with room to grow), but never more than a quarter of the space left (counting what the
        // cache already holds). Same folder as Coil's default, so pictures cached by earlier builds are kept. It is
        // in the app's cache, so Android can still clear it when storage runs low. [ImagePrefetch] fills it.
        coil3.SingletonImageLoader.setSafe { ctx ->
            coil3.ImageLoader.Builder(ctx)
                // Hardware pictures stay (one copy, in the TV's shared graphics memory; software pictures measured
                // about 65 MB more in total, 2026-12-08). The cache is smaller and is emptied in onTrimMemory.
                .memoryCache { coil3.memory.MemoryCache.Builder().maxSizePercent(ctx, 0.08).build() }
                .diskCache {
                    val dir = ctx.cacheDir.resolve("coil3_disk_cache")
                    // What the cache holds, as last measured; counting every file here held up the first picture.
                    val held = ImagePrefetch.knownCacheBytes(ctx) ?: dir.walkTopDown().filter { it.isFile }.sumOf { it.length() }
                    val mb = 1024L * 1024
                    coil3.disk.DiskCache.Builder()
                        .directory(dir)
                        .maxSizeBytes(((ctx.cacheDir.usableSpace + held) / 4).coerceIn(64 * mb, 1024 * mb))
                        .build()
                }
                .build()
        }
        updater = Updater(this, this)
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                try {
                    repository.profiles().collect { profiles ->
                        if (profiles.ready) {
                            val ids = listOfNotNull(profiles.current?.id) + profiles.profiles.map { it.id }
                            val uid = ids.distinct().firstOrNull { it != Profiles.GUEST_ID && runCatching { accounts.signedIn(it) }.getOrDefault(false) }
                            watchCatalogue(uid)
                        }
                    }
                } finally {
                    catalogueListener?.remove()
                    catalogueListener = null
                    catalogueUid = null
                }
            }
        }
        settings = settings.copy(
            version = getString(R.string.version_fmt, Updater.installedVersionName(this)),
            status = getString(R.string.status_idle),
            buttonLabel = getString(R.string.btn_check),
            importLabel = getString(R.string.btn_import),
        )
        // Cached icons are read from storage at once (cheap); fetching new ones waits for a quiet moment (watchCatalogue).
        lifecycleScope.launch { runCatching { com.priyabrat.medusa.data.library.IconStore.loadCached(applicationContext) } }
        lifecycleScope.launch {
            val lib = withContext(Dispatchers.IO) { libraryStore.loadCatalogue() }
            if (shownLibrary == null) shownLibrary = lib
            settings = settings.copy(libraryStatus = libraryLine(lib.titles.size, lib.exportedAt))
            ImagePrefetch.start(lifecycleScope, applicationContext, lib)
        }

        setContent {
            MedusaTheme {
                // The loading screen plays once per launch (not again after a configuration change).
                var booting by rememberSaveable { mutableStateOf(!introPlayed) }
                var appShown by rememberSaveable { mutableStateOf(introPlayed) }
                androidx.compose.runtime.SideEffect { bootActive = booting }
                Box {
                    if (appShown) MedusaApp(
                        repository, settings,
                        onUpdateButton = { updater.onButtonPressed() },
                        onImportButton = ::refreshCatalogue,
                        onQuit = { introPlayed = false; finishAndRemoveTask() },
                        onGoogleSignIn = ::signInWithGoogle,
                        onGoogleSignOut = ::signOutOfGoogle,
                        onGuest = { done -> lifecycleScope.launch { repository.useGuestProfile(); done() } },
                    )
                    if (booting) BootScreen(showApp = { appShown = true }, onDone = {
                        booting = false; introPlayed = true
                        Quiet.homeShownAt = android.os.SystemClock.uptimeMillis()
                        // The trailer player is built once, after Home appeared and nobody is pressing the remote.
                        lifecycleScope.launch { Quiet.job { com.priyabrat.medusa.ui.components.SharedTrailerPlayer.warmUp(this@MainActivity) } }
                    })
                    else if (Quiet.homeShownAt == 0L) androidx.compose.runtime.SideEffect { Quiet.homeShownAt = android.os.SystemClock.uptimeMillis() }
                    if (signInVisible) TvSignInDialog(signInChallenge) { signInJob?.cancel(); signInVisible = false }
                }
            }
        }

        // Check for an update once things are quiet after Home appeared; installing still needs a button press.
        if (savedInstanceState == null) lifecycleScope.launch { Quiet.job { updater.check() } }
    }

    /** Add or restore a Google account, or link an already-migrated legacy profile. */
    private fun signInWithGoogle(profile: String?, onDone: () -> Unit) {
        if (signInJob?.isActive == true) return
        signInVisible = true
        signInChallenge = null
        signInJob = lifecycleScope.launch {
            val r = runCatching {
                val device = FirebaseTvPairing(accounts, FirebaseFirestore.getInstance())
                val challenge = device.start()
                signInChallenge = challenge
                val account = device.finish(challenge)
                val synced = repository.useGoogleProfile(account.uid, account.name, account.photoUrl)
                account.name to synced
            }
            r.onSuccess {
                val message = if (it.second) getString(R.string.google_signed_in, it.first)
                    else "Signed in, but profile history could not be refreshed yet."
                android.widget.Toast.makeText(this@MainActivity, message, android.widget.Toast.LENGTH_SHORT).show()
                onDone()
            }.onFailure {
                if (it !is CancellationException && it !is GetCredentialCancellationException) {
                    val reason = if (it is NoCredentialException) "Add a Google account in your TV settings and try again."
                        else it.message ?: it.javaClass.simpleName
                    android.widget.Toast.makeText(this@MainActivity, getString(R.string.google_failed, reason), android.widget.Toast.LENGTH_LONG).show()
                }
            }
            signInVisible = false
            signInChallenge = null
        }
    }

    private fun signOutOfGoogle(profile: String, onDone: () -> Unit) {
        lifecycleScope.launch {
            repository.removeLocalProfile(profile)
            accounts.signOut(profile)
            onDone()
        }
    }

    private fun libraryLine(count: Int, fetchedAt: String): String {
        if (count == 0) return getString(R.string.import_none)
        val time = runCatching {
            java.time.Instant.parse(fetchedAt).atZone(java.time.ZoneId.systemDefault())
                .format(DateTimeFormatter.ofPattern("d MMM yyyy, HH:mm", Locale.UK))
        }.getOrDefault(fetchedAt)
        return getString(R.string.import_done, count, time)
    }

    /** Uses a single version listener and only downloads documents that changed. */
    private fun watchCatalogue(uid: String?) {
        if (uid == catalogueUid && catalogueListener != null) return
        catalogueListener?.remove()
        catalogueListener = null
        catalogueUid = uid
        listenedRevision = null
        if (uid == null) return
        // Icons are published next to the catalogue (meta/icons); fetched only when their revision changed.
        lifecycleScope.launch {
            Quiet.await()
            runCatching { com.priyabrat.medusa.data.library.IconStore.refresh(applicationContext, accounts.firestore(uid)) }
                .onFailure { android.util.Log.d("MedusaIcons", "refresh failed: ${it.message}") }
        }
        catalogueListener = accounts.firestore(uid).collection("meta").document("catalogue")
            .addSnapshotListener(MetadataChanges.INCLUDE) { doc, error ->
                if (error == null && doc != null && !doc.metadata.isFromCache && doc.getBoolean("publishing") == false) {
                    // The listener also fires on reconnects and metadata flickers; only a new revision needs a check.
                    val revision = doc.getLong("revision")
                    if (revision == null || revision != listenedRevision) {
                        listenedRevision = revision
                        refreshCatalogue()
                    }
                }
            }
    }

    private fun refreshCatalogue() {
        if (catalogueJob?.isActive == true) {
            catalogueRefreshPending = true
            return
        }
        val before = settings.libraryStatus
        settings = settings.copy(importEnabled = false, libraryStatus = getString(R.string.import_looking))
        catalogueJob = lifecycleScope.launch {
            Quiet.await() // catalogue checks wait until the loading screen is gone and the remote is idle
            val line = runCatching {
                val uid = catalogueUid ?: error("Sign in to refresh the catalogue")
                val source = FirebaseCatalogue(applicationContext, accounts.firestore(uid))
                val shown = shownLibrary
                // Unchanged revision and a library on screen: nothing to rebuild (this used to freeze the TV
                // for 1.5 to 2.3 s on every reconnect). Otherwise rebuild off the main thread.
                val known = if (shown != null && shown.titles.isNotEmpty()) withContext(Dispatchers.IO) { libraryStore.catalogueRevision() } else null
                val snapshot = source.refreshIfChanged(known)
                if (snapshot == null) {
                    libraryLine(shown!!.titles.size, shown.exportedAt)
                } else {
                    val lib = withContext(Dispatchers.Default) { libraryStore.saveCatalogue(FirebaseCatalogue.asLibraryJson(snapshot), snapshot.revision) }
                    shownLibrary = lib
                    repository.replaceLibrary(lib)
                    ImagePrefetch.start(lifecycleScope, applicationContext, lib)
                    libraryLine(lib.titles.size, lib.exportedAt)
                }
            }.getOrElse {
                listenedRevision = null // let the next signal for the same revision try again
                getString(R.string.import_failed, it.message ?: "no connection", before)
            }
            settings = settings.copy(importEnabled = true, libraryStatus = line)
        }
        catalogueJob?.invokeOnCompletion {
            lifecycleScope.launch {
                if (catalogueRefreshPending) {
                    catalogueRefreshPending = false
                    refreshCatalogue()
                }
            }
        }
    }

    /** While the loading screen plays, the remote does nothing except Back (which leaves the app). */
    private var bootActive = false

    override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        Quiet.lastInputAt = android.os.SystemClock.uptimeMillis()
        if (bootActive && event.keyCode != KeyEvent.KEYCODE_BACK) return true
        return super.dispatchKeyEvent(event)
    }

    /** Gives picture memory back when the TV runs low or Medusa leaves the screen; pictures reload from storage. */
    override fun onTrimMemory(level: Int) {
        super.onTrimMemory(level)
        if (level >= android.content.ComponentCallbacks2.TRIM_MEMORY_UI_HIDDEN || level == android.content.ComponentCallbacks2.TRIM_MEMORY_RUNNING_LOW || level == android.content.ComponentCallbacks2.TRIM_MEMORY_RUNNING_CRITICAL) {
            coil3.SingletonImageLoader.get(this).memoryCache?.clear()
        }
    }

    override fun onResume() {
        super.onResume()
        updater.onResume() // continues an install after the user grants "unknown sources"
    }

    override fun onStart() {
        super.onStart()
        runCatching { connectivity.registerDefaultNetworkCallback(networkCallback) }
    }

    override fun onStop() {
        runCatching { connectivity.unregisterNetworkCallback(networkCallback) }
        super.onStop()
    }

    override fun onDestroy() {
        updater.release()
        super.onDestroy()
    }

    // ---- Updater.Listener ----

    override fun onState(state: Updater.State) {
        var label = getString(R.string.btn_check)
        var enabled = true
        var percent: Int? = null
        val status = when (state) {
            Updater.State.Idle -> getString(R.string.status_idle)
            Updater.State.Checking -> { enabled = false; getString(R.string.status_checking) }
            Updater.State.UpToDate -> getString(R.string.status_latest)
            is Updater.State.Available -> {
                label = getString(R.string.btn_install, state.info.versionName)
                getString(R.string.status_available, state.info.versionName)
            }
            is Updater.State.Downloading -> {
                enabled = false
                percent = state.percent
                getString(R.string.status_downloading, state.info.versionName, state.percent)
            }
            Updater.State.Installing -> { enabled = false; getString(R.string.status_installing) }
            Updater.State.NeedsPermission -> getString(R.string.status_need_permission)
            Updater.State.NoPermissionScreen -> getString(R.string.status_no_permission_screen)
            is Updater.State.Failed -> getString(R.string.status_error, state.reason)
        }
        settings = settings.copy(
            status = status,
            buttonLabel = label,
            buttonEnabled = enabled,
            progressPercent = percent,
            updateWaiting = state is Updater.State.Available || state is Updater.State.NeedsPermission,
        )
    }
}
