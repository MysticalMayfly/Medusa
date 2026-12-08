package com.priyabrat.medusa.data.library

import android.content.Context
import android.util.AtomicFile
import com.google.android.gms.tasks.Task
import com.google.firebase.firestore.FirebaseFirestore
import com.google.firebase.firestore.Source
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileNotFoundException
import java.time.Instant
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

/** A separate cache from the older Supabase catalogue and its unrelated IDs. */
class FirebaseCatalogue(context: Context, private val firestore: FirebaseFirestore) {
    private val file = AtomicFile(File(context.filesDir, "pipeline-catalogue.json"))

    private suspend fun <T> Task<T>.waitForResult(): T = suspendCancellableCoroutine { continuation ->
        addOnSuccessListener { if (continuation.isActive) continuation.resume(it) }
        addOnFailureListener { if (continuation.isActive) continuation.resumeWithException(it) }
        addOnCanceledListener { continuation.cancel() }
    }

    private suspend fun version(): CatalogueVersion {
        val doc = firestore.collection("meta").document("catalogue").get(Source.SERVER).waitForResult()
        check(doc.exists() && doc.getLong("schema_version") == 1L) { "Catalogue has not been published yet" }
        return CatalogueVersion(checkNotNull(doc.getLong("revision")), doc.getBoolean("publishing") ?: true)
    }

    private fun unwrap(value: Any?): Any? = when (value) {
        JSONObject.NULL -> null
        is JSONObject -> value.keys().asSequence().associateWith { unwrap(value.get(it)) }
        is JSONArray -> (0 until value.length()).map { unwrap(value.get(it)) }
        else -> value
    }

    @Suppress("UNCHECKED_CAST")
    private fun load(): CatalogueSnapshot {
        val stream = try { file.openRead() } catch (error: FileNotFoundException) {
            if (file.baseFile.exists() || File(file.baseFile.path + ".bak").exists()) throw error
            return CatalogueSnapshot(0, emptyMap())
        }
        val data = JSONObject(stream.bufferedReader().use { it.readText() })
        val records = unwrap(data.getJSONObject("records")) as Map<String, Map<String, Any?>>
        return CatalogueSnapshot(data.getLong("revision"), records)
    }

    private fun save(snapshot: CatalogueSnapshot) {
        val text = JSONObject().put("revision", snapshot.revision).put("records", JSONObject(snapshot.records)).toString()
        val stream = file.startWrite()
        try {
            stream.write(text.toByteArray(Charsets.UTF_8))
            file.finishWrite(stream)
        } catch (e: Exception) {
            file.failWrite(stream)
            throw e
        }
    }

    /**
     * Like [refresh], but returns null without reading the cached catalogue when [known] (the revision the
     * library on screen was built from) is already the server's. The listener fires on every reconnect, so most
     * calls end here.
     */
    suspend fun refreshIfChanged(known: Long?): CatalogueSnapshot? = withContext(Dispatchers.IO) {
        if (known != null) {
            val server = version()
            if (!server.publishing && server.revision == known) return@withContext null
        }
        refresh()
    }

    /** Reads only changed documents; no cache is replaced while publishing is in progress. */
    suspend fun refresh(): CatalogueSnapshot = withContext(Dispatchers.IO) { mutex.withLock {
        val old = load()
        val before = version()
        check(!before.publishing && before.revision >= old.revision) { "Catalogue publication is in progress" }
        if (before.revision == old.revision) return@withLock old
        val result = firestore.collection("catalogue")
            .whereGreaterThan("revision", old.revision)
            .whereLessThanOrEqualTo("revision", before.revision)
            .get(Source.SERVER).waitForResult()
        val changes = result.documents.map { doc ->
            val data = checkNotNull(doc.data)
            CatalogueChange(doc.id, checkNotNull(doc.getLong("revision")), doc.getBoolean("deleted") == true, data)
        }
        CatalogueDelta.checkStable(before, version())
        val next = CatalogueDelta.apply(old, before.revision, changes)
        check(next.records.isNotEmpty() && next.records.values.all { PipelineCatalogue.convert(it) != null }) {
            "Catalogue is incomplete or invalid"
        }
        save(next)
        next
    } }

    suspend fun cached(): CatalogueSnapshot = withContext(Dispatchers.IO) { mutex.withLock { load() } }

    companion object {
        private val mutex = Mutex()
        /** Converts the snapshot into the existing UI's catalogue format. */
        fun asLibraryJson(snapshot: CatalogueSnapshot): JSONObject {
            val platforms = linkedMapOf<String, String>()
            val services = linkedMapOf<String, Pair<String, Boolean>>()
            val titles = JSONArray()
            snapshot.records.values.forEach { row ->
                (row["platforms"] as? List<*>)?.filterIsInstance<Map<*, *>>()?.forEach { p ->
                    val id = p["id"] as? String; val name = p["name"] as? String
                    if (!id.isNullOrBlank() && !name.isNullOrBlank()) platforms[id] = name
                }
                val title = checkNotNull(PipelineCatalogue.convert(row))
                (title["watch"] as? List<*>)?.filterIsInstance<Map<*, *>>()?.forEach { offer ->
                    val code = offer["code"] as? String; val name = offer["name"] as? String
                    if (!code.isNullOrBlank() && !name.isNullOrBlank()) {
                        val free = offer["type"] in setOf("free", "ads")
                        services[code] = name to ((services[code]?.second ?: true) && free)
                    }
                }
                titles.put(JSONObject(title))
            }
            return JSONObject().put("fetched_at", Instant.now().toString()).put("titles", titles)
                .put("platforms", JSONArray(platforms.map { (id, name) -> JSONObject().put("slug", id).put("name", name) }))
                .put("services", JSONArray(services.map { (code, details) -> JSONObject().put("code", code).put("name", details.first).put("free", details.second) }))
        }
    }
}
