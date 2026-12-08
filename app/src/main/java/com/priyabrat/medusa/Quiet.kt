package com.priyabrat.medusa

import android.os.SystemClock
import kotlinx.coroutines.delay
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/**
 * When heavy work may run (Prince, 2026-12-08: it is the "when" that made the TV stutter, not the "what").
 * Order: the loading screen first; then Home with nothing heavy for a moment; then the background jobs one at a time,
 * each only while nobody is pressing the remote; trailers only after a quiet spell.
 */
object Quiet {
    /** When a remote key was last pressed (uptime ms); set by MainActivity for every key. */
    @Volatile var lastInputAt = 0L
    /** When Home appeared after the loading screen (uptime ms), or 0 while the loading screen still shows. */
    @Volatile var homeShownAt = 0L

    /** Home's first moments are kept free of heavy work so the first presses feel instant. */
    private const val AFTER_HOME_MS = 3_000L
    private val oneAtATime = Mutex()

    private fun now() = SystemClock.uptimeMillis()

    /** Suspends until the loading screen is gone, Home has had its moment, and no key was pressed for [quietMs]. */
    suspend fun await(quietMs: Long = 2_000L) {
        while (true) {
            val t = now()
            val homeReady = homeShownAt > 0 && t - homeShownAt >= AFTER_HOME_MS
            val wait = if (!homeReady) 250L else quietMs - (t - lastInputAt)
            if (wait <= 0) return
            delay(wait.coerceIn(50L, 1_000L))
        }
    }

    /** Runs a background job when it is quiet, never two at once (catalogue sync, icons, update check, player). */
    suspend fun <T> job(block: suspend () -> T): T = oneAtATime.withLock {
        await()
        block()
    }
}
