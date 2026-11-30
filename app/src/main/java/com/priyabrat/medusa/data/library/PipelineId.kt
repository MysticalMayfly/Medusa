package com.priyabrat.medusa.data.library

/** A reversible, collision-free bridge for the existing integer-based UI. */
object PipelineId {
    fun toLocal(id: String): Int? {
        val match = Regex("^(MD|MS)([0-9]+)$").matchEntire(id) ?: return null
        val number = match.groupValues[2].toLongOrNull() ?: return null
        if (number !in 1..1_073_741_823) return null
        return (number * 2 + if (match.groupValues[1] == "MS") 1 else 0).toInt()
    }

    fun toRemote(id: Int): String? {
        if (id < 2) return null
        val prefix = if (id % 2 == 0) "MD" else "MS"
        return prefix + (id / 2).toString().padStart(6, '0')
    }
}
