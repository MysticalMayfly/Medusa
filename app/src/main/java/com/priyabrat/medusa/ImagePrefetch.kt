package com.priyabrat.medusa

import android.content.Context
import coil3.SingletonImageLoader
import coil3.request.CachePolicy
import coil3.request.ImageRequest
import com.priyabrat.medusa.data.library.Library
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch

/**
 * Downloads every title's poster and backdrop into Coil's disk cache in the background, so pictures open from
 * disk instead of the network. Two pictures at a time, starting a minute after launch so the loading screen and
 * first browse get the connection, and paused while the remote is in use so browsing keeps the processor. Pictures already on disk are skipped; nothing goes into the memory cache, and
 * each one is decoded at a tiny size (the bytes on disk are what matters). Stops when the disk cache is nearly
 * full, so it never pushes out pictures that were already there.
 */
object ImagePrefetch {
    private var job: Job? = null
    private var urlsInJob: List<String> = emptyList()

    /** When a remote key was last pressed (uptime ms); set by MainActivity. */
    @Volatile var lastInputAt = 0L
    private const val QUIET_MS = 3_000L
    private const val SIZE_PREF = "disk_cache_bytes"

    /** The picture store's size when it was last measured, so start-up doesn't count every file again. */
    fun knownCacheBytes(context: Context): Long? =
        context.getSharedPreferences("image_prefetch", Context.MODE_PRIVATE).getLong(SIZE_PREF, -1L).takeIf { it >= 0 }

    private fun rememberCacheBytes(context: Context, bytes: Long) =
        context.getSharedPreferences("image_prefetch", Context.MODE_PRIVATE).edit().putLong(SIZE_PREF, bytes).apply()

    fun start(scope: CoroutineScope, context: Context, lib: Library) {
        val urls = lib.titles.flatMap { listOfNotNull(it.poster, it.backdrop) }.distinct()
        if (urls.isEmpty()) return
        if (job?.isActive == true && urls == urlsInJob) return // same pictures: keep going, don't restart the minute
        job?.cancel()
        urlsInJob = urls
        val app = context.applicationContext
        job = scope.launch(Dispatchers.IO) {
            delay(60_000)
            val loader = SingletonImageLoader.get(app)
            val disk = loader.diskCache ?: return@launch
            rememberCacheBytes(app, disk.size)
            // Two downloads at a time: one by one took about an hour for the collection; four competed with
            // browsing for the TV's processor.
            val lanes = (0 until 2).map { lane ->
                launch {
                    for (i in lane until urls.size step 2) {
                        ensureActive()
                        while (android.os.SystemClock.uptimeMillis() - lastInputAt < QUIET_MS) delay(1_000)
                        if (disk.size > disk.maxSize * 9 / 10) break
                        val url = urls[i]
                        if (disk.openSnapshot(url)?.use { true } == true) continue
                        if (i % 50 < 2) rememberCacheBytes(app, disk.size)
                        loader.execute(
                            ImageRequest.Builder(app).data(url)
                                .memoryCachePolicy(CachePolicy.DISABLED)
                                .size(32, 32)
                                .build(),
                        )
                    }
                }
            }
            lanes.forEach { it.join() }
            rememberCacheBytes(app, disk.size)
        }
    }
}
