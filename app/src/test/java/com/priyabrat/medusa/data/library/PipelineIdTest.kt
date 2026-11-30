package com.priyabrat.medusa.data.library

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PipelineIdTest {
    @Test fun movieAndShowIdsRoundTripWithoutCollisions() {
        assertEquals(2, PipelineId.toLocal("MD000001"))
        assertEquals(3, PipelineId.toLocal("MS000001"))
        assertEquals("MD000001", PipelineId.toRemote(2))
        assertEquals("MS000001", PipelineId.toRemote(3))
        assertEquals("MD1234567", PipelineId.toRemote(PipelineId.toLocal("MD1234567")!!))
    }

    @Test fun invalidAndOverflowingIdsAreRejected() {
        assertNull(PipelineId.toLocal("MD000000"))
        assertNull(PipelineId.toLocal("XX000001"))
        assertNull(PipelineId.toLocal("MD1073741824"))
        assertNull(PipelineId.toRemote(1))
    }
}
