package com.priyabrat.medusa.data.library

import org.junit.Assert.assertEquals
import org.junit.Test

class FirebaseChangesTest {
    @Test fun mergesPendingFieldWithoutLosingOtherRemoteFields() {
        val remote = mapOf("MD000001" to mapOf<String, Any?>("watched" to true, "watched_at" to "date", "watched_updated_at" to "2026-01-01T00:00:00Z", "watched_operation_id" to "a", "interested" to false, "interested_updated_at" to "2026-01-01T00:00:00Z", "interested_operation_id" to "b"))
        val pending = listOf(QueuedMark("MD000001", MarkOperation("interested", true, null, "2026-01-02T00:00:00Z", "c")))
        val result = FirebaseChanges.merge(Changes(shown = listOf(2)), remote, pending)
        assertEquals(true, result.watched[2])
        assertEquals(true, result.interested[2])
        assertEquals("date", result.watchedAt[2])
        assertEquals(listOf(2), result.shown)
    }
}
