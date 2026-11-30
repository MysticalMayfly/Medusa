package com.priyabrat.medusa.data.library

data class QueuedMark(val title: String, val operation: MarkOperation)

object MarkOutboxMerge {
    fun enqueue(pending: List<QueuedMark>, next: QueuedMark): List<QueuedMark> {
        val local = requireNotNull(PipelineId.toLocal(next.title))
        require(PipelineId.toRemote(local) == next.title)
        MarkMerge.apply(emptyMap(), next.operation)
        val previous = pending.filter { it.title == next.title && it.operation.field == next.operation.field }
        require(previous.size <= 1)
        val selected = previous.singleOrNull()?.let {
            val a = it.operation
            val b = next.operation
            if (FieldMerge.newest(FieldValue(a, a.changedAt, a.operationId), FieldValue(b, b.changedAt, b.operationId))?.value == a) it else next
        } ?: next
        return pending.filterNot { it.title == next.title && it.operation.field == next.operation.field } + selected
    }
}
