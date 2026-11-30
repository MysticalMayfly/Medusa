package com.priyabrat.medusa.data.library

import java.time.Instant

/** One independent profile field and the operation that most recently changed it. */
data class FieldValue<T>(val value: T, val changedAt: String, val operationId: String)

object FieldMerge {
    fun <T> newest(first: FieldValue<T>?, second: FieldValue<T>?): FieldValue<T>? {
        fun valid(value: FieldValue<T>?): Pair<FieldValue<T>, Instant>? {
            if (value == null || value.operationId.isBlank()) return null
            val time = runCatching { Instant.parse(value.changedAt) }.getOrNull() ?: return null
            return value to time
        }
        val a = valid(first) ?: return valid(second)?.first
        val b = valid(second) ?: return a.first
        val timeOrder = a.second.compareTo(b.second)
        if (timeOrder != 0) return if (timeOrder > 0) a.first else b.first
        val idOrder = a.first.operationId.compareTo(b.first.operationId)
        if (idOrder == 0) {
            require(a.first.value == b.first.value) { "Conflicting values share an operation ID" }
            return a.first
        }
        return if (idOrder > 0) a.first else b.first
    }
}
