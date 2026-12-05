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
 * disk instead of the network. Four pictures at a time, starting a minute after launch so the loading screen and
 * first browse get the connection. Pictures already on disk are skipped; nothing goes into the memory cache, and
 * each one is decoded at a tiny size (the bytes on disk are what matters). Stops when the disk cache is nearly
 * full, so it never pushes out pictures that were already there.
 */
object ImagePrefetch {
    private var job: Job? = null

    fun start(scope: CoroutineScope, context: Context, lib: Library) {
        job?.cancel()
        val urls = lib.titles.flatMap { listOfNotNull(it.poster, it.backdrop) }.distinct()
        if (urls.isEmpty()) return
        val app = context.applicationContext
        job = scope.launch(Dispatchers.IO) {
            delay(60_000)
            val loader = SingletonImageLoader.get(app)
            val disk = loader.diskCache ?: return@launch
            // Four downloads at a time: one by one took about an hour for the collection.
            (0 until 4).map { lane ->
                launch {
                    for (i in lane until urls.size step 4) {
                        ensureActive()
                        if (disk.size > disk.maxSize * 9 / 10) break
                        val url = urls[i]
                        if (disk.openSnapshot(url)?.use { true } == true) continue
                        loader.execute(
                            ImageRequest.Builder(app).data(url)
                                .memoryCachePolicy(CachePolicy.DISABLED)
                                .size(32, 32)
                                .build(),
                        )
                    }
                }
            }
        }
    }
}
