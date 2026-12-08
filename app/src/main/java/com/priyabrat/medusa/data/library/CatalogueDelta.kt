package com.priyabrat.medusa.data.library

data class CatalogueSnapshot(val revision: Long, val records: Map<String, Map<String, Any?>>, val meta: Map<String, Any?> = emptyMap())
data class CatalogueChange(val id: String, val revision: Long, val deleted: Boolean, val data: Map<String, Any?>)
data class CatalogueVersion(val revision: Long, val publishing: Boolean)

/** Applies a complete, validated server delta without modifying the previous snapshot. */
object CatalogueDelta {
    fun checkStable(before: CatalogueVersion, after: CatalogueVersion) {
        require(!before.publishing && !after.publishing && before.revision == after.revision) {
            "Catalogue publication is in progress; keeping the saved copy"
        }
    }

    fun apply(old: CatalogueSnapshot, target: Long, changes: List<CatalogueChange>): CatalogueSnapshot {
        require(target >= old.revision)
        require(changes.map { it.id }.toSet().size == changes.size)
        changes.forEach {
            val local = requireNotNull(PipelineId.toLocal(it.id))
            require(PipelineId.toRemote(local) == it.id)
            require(it.revision > old.revision && it.revision <= target)
        }
        val records = old.records.toMutableMap()
        changes.forEach { change ->
            if (change.deleted) records.remove(change.id) else records[change.id] = change.data.toMap()
        }
        return CatalogueSnapshot(target, records.toMap(), old.meta)
    }
}
