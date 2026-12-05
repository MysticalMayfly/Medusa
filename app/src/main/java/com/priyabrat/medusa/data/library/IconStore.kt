package com.priyabrat.medusa.data.library

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.AtomicFile
import androidx.compose.runtime.mutableStateMapOf
import com.google.firebase.firestore.Blob
import com.google.firebase.firestore.FirebaseFirestore
import com.google.firebase.firestore.Source
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

/**
 * Service and app icons from Medusa.db (Pipeline import_icons.py), published as one document, meta/icons, the same way
 * the catalogue is. They are cached in files on the TV, so they show offline and at once on the next start, and are
 * only read again when the published revision changes. [bitmaps] maps every key an icon stands for (a JustWatch code
 * such as "nfx", a platform id such as "PF02", or an app name such as "youtube") to its decoded picture.
 */
object IconStore {
    val bitmaps = mutableStateMapOf<String, Bitmap>()
    private var revision = 0L

    private fun dir(context: Context) = File(context.filesDir, "icons").apply { mkdirs() }
    private fun index(context: Context) = AtomicFile(File(dir(context), "index.json"))

    /** Shows the cached icons. Safe to call more than once. */
    suspend fun loadCached(context: Context) = withContext(Dispatchers.IO) {
        val text = runCatching { index(context).openRead().bufferedReader().use { it.readText() } }.getOrNull()
            ?: return@withContext
        val o = JSONObject(text)
        val icons = o.getJSONObject("icons")
        val loaded = HashMap<String, Bitmap>()
        icons.keys().forEach { name ->
            val bmp = decode(File(dir(context), "$name.png").takeIf { it.exists() }?.readBytes() ?: return@forEach) ?: return@forEach
            val keys = icons.getJSONArray(name)
            for (i in 0 until keys.length()) loaded[keys.getString(i)] = bmp
        }
        withContext(Dispatchers.Main) {
            revision = o.optLong("revision")
            bitmaps.clear(); bitmaps.putAll(loaded)
        }
    }

    /** Fetches meta/icons when its revision is newer than the cached one. */
    suspend fun refresh(context: Context, firestore: FirebaseFirestore) {
        val doc = firestore.collection("meta").document("icons").get(Source.SERVER).await()
        if (!doc.exists() || doc.getLong("schema_version") != 1L) return
        val rev = doc.getLong("revision") ?: return
        if (rev <= revision) return
        @Suppress("UNCHECKED_CAST")
        val icons = doc.get("icons") as? Map<String, Map<String, Any?>> ?: return
        withContext(Dispatchers.IO) {
            val names = JSONObject()
            icons.forEach { (name, icon) ->
                if (!name.matches(Regex("^[a-z0-9-]{1,64}$"))) return@forEach
                val png = (icon["png"] as? Blob)?.toBytes() ?: return@forEach
                val keys = (icon["keys"] as? List<*>)?.filterIsInstance<String>() ?: return@forEach
                File(dir(context), "$name.png").writeBytes(png)
                names.put(name, JSONArray(keys))
            }
            val text = JSONObject().put("revision", rev).put("icons", names).toString()
            val file = index(context)
            val out = file.startWrite()
            try { out.write(text.toByteArray()); file.finishWrite(out) } catch (e: Exception) { file.failWrite(out); throw e }
        }
        loadCached(context)
    }

    /** Decoded at most 128 px across: the largest place an icon shows is a 58 dp tile. */
    private fun decode(bytes: ByteArray): Bitmap? {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
        var sample = 1
        while (maxOf(bounds.outWidth, bounds.outHeight) / (sample * 2) >= 128) sample *= 2
        return BitmapFactory.decodeByteArray(bytes, 0, bytes.size, BitmapFactory.Options().apply { inSampleSize = sample })
    }

    private suspend fun <T> com.google.android.gms.tasks.Task<T>.await(): T = suspendCancellableCoroutine { c ->
        addOnSuccessListener { if (c.isActive) c.resume(it) }
        addOnFailureListener { if (c.isActive) c.resumeWithException(it) }
        addOnCanceledListener { c.cancel() }
    }
}
