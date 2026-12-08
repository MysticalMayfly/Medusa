package com.priyabrat.medusa.data.library

import android.content.Context
import android.util.AtomicFile
import com.google.android.gms.tasks.Task
import com.google.firebase.firestore.DocumentSnapshot
import com.google.firebase.firestore.FieldPath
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

/**
 * Keeps the TV's copy of the catalogue in step with Firestore. The Mac (Pipeline: catalogue_build.py and
 * firebase_publisher.py) does all the cataloguing and publishes every title ready to show, so nothing here works
 * anything out: it only copies.
 *
 * - meta/catalogue: schema_version 2, revision, publishing flag, and the providers, horror year lists and tag counts.
 * - meta/changes-<revision>: the change manifest, the ids that publication changed or deleted.
 * - catalogue/<medusa_id>: one ready title.
 *
 * A check reads meta/catalogue only. When the revision moved, the TV reads each manifest since its own revision and
 * fetches just those titles. A first start, or a gap the manifests can't cover, reads the whole collection once.
 */
class FirebaseCatalogue(context: Context, private val firestore: FirebaseFirestore) {
    private val file = AtomicFile(File(context.filesDir, "catalogue-v2.json"))

    init {
        // The old cache (schema 1, raw Pipeline rows that the TV converted itself) is never read again.
        File(context.filesDir, "pipeline-catalogue.json").delete()
        File(context.filesDir, "pipeline-catalogue.json.bak").delete()
        File(context.filesDir, "pipeline-catalogue.revision").delete()
    }

    private suspend fun <T> Task<T>.waitForResult(): T = suspendCancellableCoroutine { continuation ->
        addOnSuccessListener { if (continuation.isActive) continuation.resume(it) }
        addOnFailureListener { if (continuation.isActive) continuation.resumeWithException(it) }
        addOnCanceledListener { continuation.cancel() }
    }

    private class Version(val revision: Long, val publishing: Boolean, val meta: Map<String, Any?>)

    private suspend fun version(): Version {
        val doc = firestore.collection("meta").document("catalogue").get(Source.SERVER).waitForResult()
        check(doc.exists() && doc.getLong("schema_version") == SCHEMA) { "Catalogue has not been published yet" }
        val meta = listOf("providers", "lists", "tags").associateWith { doc.get(it) }
        return Version(checkNotNull(doc.getLong("revision")), doc.getBoolean("publishing") ?: true, meta)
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
            return CatalogueSnapshot(0, emptyMap())
        }
        val data = JSONObject(stream.bufferedReader().use { it.readText() })
        val records = unwrap(data.getJSONObject("records")) as Map<String, Map<String, Any?>>
        val meta = unwrap(data.optJSONObject("meta") ?: JSONObject()) as Map<String, Any?>
        return CatalogueSnapshot(data.getLong("revision"), records, meta)
    }

    private fun save(snapshot: CatalogueSnapshot) {
        val text = JSONObject().put("revision", snapshot.revision).put("meta", JSONObject(snapshot.meta))
            .put("records", JSONObject(snapshot.records)).toString()
        val stream = file.startWrite()
        try {
            stream.write(text.toByteArray(Charsets.UTF_8))
            file.finishWrite(stream)
        } catch (e: Exception) {
            file.failWrite(stream)
            throw e
        }
    }

    private fun change(doc: DocumentSnapshot) =
        CatalogueChange(doc.id, checkNotNull(doc.getLong("revision")), doc.getBoolean("deleted") == true, checkNotNull(doc.data))

    /** The titles the manifests since [from] list, or null when a manifest is missing (then read everything). */
    @Suppress("UNCHECKED_CAST")
    private suspend fun changedSince(from: Long, to: Long): List<CatalogueChange>? {
        val ids = LinkedHashSet<String>()
        for (rev in from + 1..to) {
            val doc = firestore.collection("meta").document("changes-$rev").get(Source.SERVER).waitForResult()
            if (!doc.exists() || doc.getLong("schema_version") != SCHEMA) return null
            ids += (doc.get("changed") as? List<String>).orEmpty()
            ids += (doc.get("deleted") as? List<String>).orEmpty()
        }
        // A big publication (most of the catalogue) is quicker as one full read than as many small queries.
        if (ids.size > MAX_DELTA_IDS) return null
        // Firestore reads at most 30 ids per "in" query.
        return ids.chunked(30).flatMap { chunk ->
            firestore.collection("catalogue").whereIn(FieldPath.documentId(), chunk).get(Source.SERVER).waitForResult().documents
        }.map(::change).filter { it.revision in (from + 1)..to }
    }

    /** Reads only what changed; nothing is saved while a publication is in progress. */
    suspend fun refresh(): CatalogueSnapshot = withContext(Dispatchers.IO) { mutex.withLock {
        val old = load()
        val before = version()
        check(!before.publishing && before.revision >= old.revision) { "Catalogue publication is in progress" }
        if (before.revision == old.revision) return@withLock old // a change to the lists also moves the revision
        val delta = if (old.revision > 0 && before.revision - old.revision <= MAX_MANIFESTS) changedSince(old.revision, before.revision) else null
        val next = if (delta != null) {
            CatalogueDelta.apply(old, before.revision, delta)
        } else {
            val all = firestore.collection("catalogue").get(Source.SERVER).waitForResult().documents.map(::change)
                .filter { it.revision <= before.revision }
            CatalogueDelta.apply(CatalogueSnapshot(0, emptyMap()), before.revision, all.filter { !it.deleted })
        }.copy(meta = before.meta)
        val after = version()
        CatalogueDelta.checkStable(CatalogueVersion(before.revision, before.publishing), CatalogueVersion(after.revision, after.publishing))
        check(next.records.isNotEmpty()) { "Catalogue is empty" }
        // Never keep a copy the app could not show (it would be kept until the next publication).
        check(next.records.values.all { it["id"] is Number && it["title"] is String }) { "Catalogue has a broken title" }
        save(next)
        next
    } }

    /**
     * Like [refresh], but returns null when [known] (the revision the library on screen was built from) is already
     * the server's. The listener fires on every reconnect, so most calls end here after one small read.
     */
    suspend fun refreshIfChanged(known: Long?): CatalogueSnapshot? = withContext(Dispatchers.IO) {
        if (known != null) {
            val server = version()
            if (!server.publishing && server.revision == known) return@withContext null
        }
        refresh()
    }

    suspend fun cached(): CatalogueSnapshot = withContext(Dispatchers.IO) { mutex.withLock { load() } }

    companion object {
        private const val SCHEMA = 2L
        /** Beyond this many publications behind, one full read is cheaper than reading every manifest. */
        private const val MAX_MANIFESTS = 20
        private const val MAX_DELTA_IDS = 300
        private val mutex = Mutex()

        /** Puts the ready titles and lists together in the shape [Library.fromCatalogue] reads. No calculation. */
        fun asLibraryJson(snapshot: CatalogueSnapshot): JSONObject = JSONObject()
            .put("fetched_at", Instant.now().toString())
            .put("titles", JSONArray(snapshot.records.values.map { JSONObject(it) }))
            .put("providers", JSONArray(snapshot.meta["providers"] as? List<*> ?: emptyList<Any>()))
            .put("lists", JSONArray(snapshot.meta["lists"] as? List<*> ?: emptyList<Any>()))
            .put("tags", JSONArray(snapshot.meta["tags"] as? List<*> ?: emptyList<Any>()))
    }
}
