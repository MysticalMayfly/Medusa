package com.priyabrat.medusa.data.library

import org.junit.Assert.assertEquals
import org.junit.Test

class MarkOutboxTest {
    @Test fun coalescesOnlyTheSameTitleAndField() {
        val old = QueuedMark("MD000001", MarkOperation("watched", false, null, "2026-01-01T00:00:00Z", "a"))
        val newer = QueuedMark("MD000001", MarkOperation("watched", true, null, "2026-01-02T00:00:00Z", "b"))
        val other = QueuedMark("MD000001", MarkOperation("interested", true, null, "2026-01-01T00:00:00Z", "c"))
        assertEquals(listOf(other, newer), MarkOutboxMerge.enqueue(listOf(old, other), newer))
        assertEquals(listOf(other, newer), MarkOutboxMerge.enqueue(listOf(other, newer), old))
    }
}
