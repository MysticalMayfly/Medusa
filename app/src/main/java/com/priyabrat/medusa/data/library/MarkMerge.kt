package com.priyabrat.medusa.data.library

import java.time.Instant

data class MarkOperation(val field: String, val value: Any?, val watchedAt: String?, val changedAt: String, val operationId: String)

/** Pure per-field merge used inside Firestore transactions. */
object MarkMerge {
    fun apply(remote: Map<String, Any?>, operation: MarkOperation): Map<String, Any?> {
        require(operation.field in setOf("watched", "interested", "progress"))
        require(operation.operationId.isNotBlank() && operation.operationId.length <= 128)
        require(runCatching { Instant.parse(operation.changedAt) }.isSuccess)
        if (operation.field != "progress") require(operation.value is Boolean)
        else require(operation.value == null || operation.value is Map<*, *>)
        if (operation.field != "watched") require(operation.watchedAt == null)
        val field = operation.field
        fun value(source: Map<String, Any?>): Any? = if (field == "watched")
            Pair(source[field], source["watched_at"]) else source[field]
        val candidate = if (field == "watched") Pair(operation.value, operation.watchedAt) else operation.value
        val previous = if (remote["${field}_updated_at"] is String && remote["${field}_operation_id"] is String)
            FieldValue(value(remote), remote["${field}_updated_at"] as String, remote["${field}_operation_id"] as String)
        else null
        val incoming = FieldValue(candidate, operation.changedAt, operation.operationId)
        val winner = FieldMerge.newest(previous, incoming)
        if (winner != incoming) return remote
        return remote.toMutableMap().apply {
            this[field] = operation.value
            if (field == "watched") this["watched_at"] = operation.watchedAt
            this["${field}_updated_at"] = operation.changedAt
            this["${field}_operation_id"] = operation.operationId
        }
    }
}
