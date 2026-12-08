package com.priyabrat.medusa.data.library

import android.content.Context
import android.util.AtomicFile
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * Where the TV keeps its library: the imported copy (library.json) and what you changed on the TV since
 * (changes.json: watched, Interested, episode progress, and which carousel picks were shown lately).
 * Both live in the app's private storage. The TV never writes back to the Mac.
 */
class LibraryStore(context: Context, firebase: Boolean = false) {
    // Pipeline IDs are unrelated to the legacy Supabase IDs, so their caches
    // and profile changes must never share files.
    private val dir = if (firebase) File(context.filesDir, "firebase-v1").apply { mkdirs() } else context.filesDir
    private val libraryFile = File(dir, "library.json")
    private val changesFile = File(dir, "changes.json")
    private val catalogueFile = File(dir, "catalogue.json")
    private val catalogueRevisionFile = File(dir, "catalogue.revision")

    /** The cached central catalogue (Supabase view), or an empty library before the first download. */
    fun loadCatalogue(): Library = runCatching { Library.fromCatalogue(readAtomic(catalogueFile)) }.getOrNull() ?: Library.EMPTY

    /** Saves a freshly built catalogue (checked by reading it first), replacing the cache in one step. */
    fun saveCatalogue(catalogue: JSONObject, revision: Long): Library {
        val lib = Library.fromCatalogue(catalogue)
        writeAtomic(catalogueFile, catalogue.toString())
        writeAtomic(catalogueRevisionFile, revision.toString())
        return lib
    }

    /** The server revision the cached catalogue was built from, or null if unknown (rebuild it). */
    fun catalogueRevision(): Long? = runCatching { readAtomic(catalogueRevisionFile).trim().toLong() }.getOrNull()


    fun loadLibrary(): Library = runCatching { Library.parse(readAtomic(libraryFile)) }.getOrNull() ?: Library.EMPTY

    /** Saves a newly imported library (checked by parsing it first), replacing the old copy in one step. */
    fun saveLibrary(text: String): Library {
        val lib = Library.parse(text)
        writeAtomic(libraryFile, text)
        return lib
    }

    private val profilesFile = File(dir, "profiles.json")

    fun loadProfiles(): Profiles = runCatching { Profiles.fromJson(JSONObject(readAtomic(profilesFile))) }.getOrNull() ?: Profiles.DEFAULT

    fun saveProfiles(p: Profiles) = writeAtomic(profilesFile, p.toJson().toString())

    /** One file per profile. The first profile also takes over the single changes.json from before profiles. */
    private fun changesFile(profile: String) = File(dir, "changes-$profile.json").let { f ->
        if (!existsAtomic(f) && profile == "p1" && existsAtomic(changesFile)) changesFile else f
    }

    fun loadChanges(profile: String): Changes = runCatching {
        val f = changesFile(profile)
        Changes.fromJson(JSONObject(readAtomic(f)))
    }.getOrNull() ?: Changes()

    fun saveChanges(profile: String, c: Changes) = writeAtomic(File(dir, "changes-$profile.json"), c.toJson().toString())

    fun deleteChanges(profile: String) { AtomicFile(File(dir, "changes-$profile.json")).delete() }

    private val outboxFile = File(dir, "outbox.json")
    private val serverFile = File(dir, "profiles-server.json")

    /** Profile changes not yet sent to Supabase, oldest first. */
    fun loadOutbox(): List<ProfileEvent> = runCatching {
        val a = JSONArray(readAtomic(outboxFile))
        (0 until a.length()).map { ProfileEvent.fromJson(a.getJSONObject(it)) }
    }.getOrDefault(emptyList())

    fun saveOutbox(events: List<ProfileEvent>) = writeAtomic(outboxFile, JSONArray().also { a -> events.forEach { a.put(it.toJson()) } }.toString())

    /** The last profiles download from Supabase (the cache the TV starts from when offline). */
    fun loadServerProfiles(): ServerProfiles? = runCatching { ServerProfiles.parse(readAtomic(serverFile)) }.getOrNull()

    fun saveServerProfiles(text: String) = writeAtomic(serverFile, text)

    private fun existsAtomic(f: File) = f.exists() || File(f.path + ".bak").exists()

    private fun readAtomic(f: File): String = AtomicFile(f).openRead().bufferedReader().use { it.readText() }

    private fun writeAtomic(f: File, text: String) {
        val file = AtomicFile(f)
        val stream = file.startWrite()
        try {
            stream.write(text.toByteArray(Charsets.UTF_8))
            file.finishWrite(stream)
        } catch (e: Exception) {
            file.failWrite(stream)
            throw e
        }
    }
}

/** What you changed on the TV. Each map overrides the imported value for that title. */
data class Changes(
    val watched: Map<Int, Boolean> = emptyMap(),
    val watchedAt: Map<Int, String> = emptyMap(),
    val interested: Map<Int, Boolean> = emptyMap(),
    val progress: Map<Int, Progress> = emptyMap(),
    /** Carousel picks shown lately, newest first (the Mac's tn-shown), so the same few don't keep coming back. */
    val shown: List<Int> = emptyList(),
    /** When this TV last changed each title (ISO instant); newer than the server's row means the TV's value wins. */
    val stamps: Map<Int, String> = emptyMap(),
) {
    data class Progress(val season: Int?, val episode: Int?, val at: String?)

    fun toJson(): JSONObject = JSONObject()
        .put("watched", JSONObject().also { o -> watched.forEach { (k, v) -> o.put(k.toString(), v) } })
        .put("watched_at", JSONObject().also { o -> watchedAt.forEach { (k, v) -> o.put(k.toString(), v) } })
        .put("interested", JSONObject().also { o -> interested.forEach { (k, v) -> o.put(k.toString(), v) } })
        .put("progress", JSONObject().also { o ->
            progress.forEach { (k, p) -> o.put(k.toString(), JSONArray().put(p.season ?: 0).put(p.episode ?: 0).put(p.at ?: "")) }
        })
        .put("shown", JSONArray().also { a -> shown.forEach { a.put(it) } })
        .put("stamps", JSONObject().also { o -> stamps.forEach { (k, v) -> o.put(k.toString(), v) } })

    companion object {
        fun fromJson(o: JSONObject): Changes {
            fun bools(k: String): Map<Int, Boolean> {
                val j = o.optJSONObject(k) ?: return emptyMap()
                val out = HashMap<Int, Boolean>()
                j.keys().forEach { key -> key.toIntOrNull()?.let { out[it] = j.optBoolean(key) } }
                return out
            }
            val at = HashMap<Int, String>()
            o.optJSONObject("watched_at")?.let { j -> j.keys().forEach { key -> key.toIntOrNull()?.let { at[it] = j.optString(key) } } }
            val prog = HashMap<Int, Progress>()
            o.optJSONObject("progress")?.let { j ->
                j.keys().forEach { key ->
                    val a = j.optJSONArray(key) ?: return@forEach
                    key.toIntOrNull()?.let { prog[it] = Progress(a.optInt(0).takeIf { s -> s > 0 }, a.optInt(1).takeIf { e -> e > 0 }, a.optString(2).ifEmpty { null }) }
                }
            }
            val shown = ArrayList<Int>()
            o.optJSONArray("shown")?.let { a -> for (i in 0 until a.length()) shown.add(a.optInt(i)) }
            val stamps = HashMap<Int, String>()
            o.optJSONObject("stamps")?.let { j -> j.keys().forEach { key -> key.toIntOrNull()?.let { stamps[it] = j.optString(key) } } }
            return Changes(bools("watched"), at, bools("interested"), prog, shown, stamps)
        }
    }
}
