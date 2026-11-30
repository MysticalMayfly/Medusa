package com.priyabrat.medusa.data.library

import org.junit.Assert.assertEquals
import org.junit.Test

class FieldMergeTest {
    @Test fun newerWatchedAndInterestedChangesMergeIndependently() {
        val watchedOn = FieldValue(true, "2026-11-30T10:00:00Z", "a")
        val watchedOff = FieldValue(false, "2026-11-30T11:00:00Z", "b")
        val interestedOn = FieldValue(true, "2026-11-30T12:00:00Z", "c")
        assertEquals(watchedOff, FieldMerge.newest(watchedOn, watchedOff))
        assertEquals(interestedOn, FieldMerge.newest(null, interestedOn))
    }

    @Test fun tiesUseStableOperationIdsAndTimezoneIsNormalised() {
        val a = FieldValue(true, "2026-11-30T15:30:00+05:30", "a")
        val b = FieldValue(false, "2026-11-30T10:00:00Z", "b")
        assertEquals(b, FieldMerge.newest(a, b))
        assertEquals(b, FieldMerge.newest(b, a))
    }

    @Test fun invalidTimestampNeverBeatsValidValue() {
        val bad = FieldValue(true, "invalid", "z")
        val good = FieldValue(false, "2026-11-30T10:00:00Z", "a")
        assertEquals(good, FieldMerge.newest(good, bad))
        assertEquals(good, FieldMerge.newest(bad, good))
    }
}
