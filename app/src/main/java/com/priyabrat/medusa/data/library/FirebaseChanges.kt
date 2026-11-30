package com.priyabrat.medusa.data.library

/** Builds the displayed account cache from the server and still-pending local changes. */
object FirebaseChanges {
    fun merge(local: Changes, remote: Map<String, Map<String, Any?>>, pending: List<QueuedMark>): Changes {
        val records = remote.toMutableMap()
        pending.forEach { item -> records[item.title] = MarkMerge.apply(records[item.title] ?: emptyMap(), item.operation) }
        val watched = mutableMapOf<Int, Boolean>()
        val watchedAt = mutableMapOf<Int, String>()
        val interested = mutableMapOf<Int, Boolean>()
        val progress = mutableMapOf<Int, Changes.Progress>()
        records.forEach { (title, data) ->
            val id = PipelineId.toLocal(title) ?: return@forEach
            if (PipelineId.toRemote(id) != title) return@forEach
            (data["watched"] as? Boolean)?.let { watched[id] = it }
            (data["watched_at"] as? String)?.let { watchedAt[id] = it }
            (data["interested"] as? Boolean)?.let { interested[id] = it }
            (data["progress"] as? Map<*, *>)?.let { p ->
                progress[id] = Changes.Progress((p["season"] as? Number)?.toInt(), (p["episode"] as? Number)?.toInt(), p["at"] as? String)
            }
        }
        return Changes(watched, watchedAt, interested, progress, local.shown)
    }
}
