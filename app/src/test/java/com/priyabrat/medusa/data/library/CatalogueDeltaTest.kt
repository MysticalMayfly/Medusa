package com.priyabrat.medusa.data.library

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class CatalogueDeltaTest {
    @Test fun appliesUpdatesAndTombstonesWithoutDroppingUnchangedTitles() {
        val old = CatalogueSnapshot(1, mapOf("MD000001" to mapOf("title" to "A"), "MD000002" to mapOf("title" to "B")))
        val docs = listOf(CatalogueChange("MD000001", 2, false, mapOf("title" to "New")), CatalogueChange("MD000002", 2, true, emptyMap()))
        val next = CatalogueDelta.apply(old, 2, docs)
        assertEquals(2L, next.revision)
        assertEquals(mapOf("MD000001" to mapOf("title" to "New")), next.records)
        assertEquals(2, old.records.size)
    }

    @Test fun rejectsStaleOrOutOfRangeChangesWithoutChangingCache() {
        val old = CatalogueSnapshot(2, mapOf("MD000001" to mapOf("title" to "A")))
        assertThrows(IllegalArgumentException::class.java) { CatalogueDelta.apply(old, 1, emptyList()) }
        assertThrows(IllegalArgumentException::class.java) { CatalogueDelta.apply(old, 3, listOf(CatalogueChange("MD000001", 4, false, emptyMap()))) }
        assertEquals(1, old.records.size)
    }

    @Test fun onlyCommitsAReadWhenPublicationStayedStable() {
        val stable = CatalogueVersion(2, false)
        CatalogueDelta.checkStable(stable, stable)
        assertThrows(IllegalArgumentException::class.java) { CatalogueDelta.checkStable(stable, CatalogueVersion(2, true)) }
        assertThrows(IllegalArgumentException::class.java) { CatalogueDelta.checkStable(stable, CatalogueVersion(3, false)) }
        assertThrows(IllegalArgumentException::class.java) { CatalogueDelta.checkStable(CatalogueVersion(2, true), stable) }
    }
}
