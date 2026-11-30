package com.priyabrat.medusa.data.library

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class MarkMergeTest {
    @Test fun differentFieldsDoNotOverwriteEachOther() {
        val remote = mapOf<String, Any?>("watched" to true, "watched_at" to "2026-01-01", "watched_updated_at" to "2026-01-01T00:00:00Z", "watched_operation_id" to "a")
        val next = MarkMerge.apply(remote, MarkOperation("interested", true, null, "2026-01-02T00:00:00Z", "b"))
        assertEquals(true, next["watched"])
        assertEquals(true, next["interested"])
        assertEquals("2026-01-01", next["watched_at"])
    }

    @Test fun staleChangesAndRetriesAreIdempotent() {
        val first = MarkOperation("watched", true, "2026-01-02", "2026-01-02T00:00:00Z", "b")
        val saved = MarkMerge.apply(emptyMap(), first)
        assertEquals(saved, MarkMerge.apply(saved, first))
        assertEquals(saved, MarkMerge.apply(saved, MarkOperation("watched", false, null, "2026-01-01T00:00:00Z", "a")))
        assertThrows(IllegalArgumentException::class.java) {
            MarkMerge.apply(saved, first.copy(value = false))
        }
    }
}
