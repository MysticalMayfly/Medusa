package com.priyabrat.medusa.data.library

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PipelineCatalogueTest {
    @Test fun mapsPipelineDataToTheExistingAppFields() {
        val record = mapOf<String, Any?>(
            "medusa_id" to "MD000001", "kind" to "movie", "title" to "Film",
            "year" to 2025L, "genres" to "Fantasy, Horror", "imdb_score" to 7.3,
            "rotten_tomatoes" to 81L, "summary" to "Story", "franchise_name" to "Series",
            "posters" to listOf(mapOf("poster_url" to "/poster/1/{profile}/image.{format}")),
            "offers" to listOf(mapOf("justwatch_tag" to "nfx", "justwatch_platform" to "Netflix", "type" to "FLATRATE", "link" to "https://netflix.com/title/1")),
            "trailers" to listOf(mapOf("youtube_id" to "abc", "include" to "yes", "status" to "active"))
        )
        val mapped = PipelineCatalogue.convert(record)!!
        assertEquals(2, mapped["id"])
        assertEquals(listOf("Fantasy", "Horror"), mapped["genres"])
        assertEquals("https://images.justwatch.com/poster/1/s718/image.webp", mapped["poster"])
        assertEquals("abc", mapped["trailer_key"])
        assertEquals(true, mapped["avail"])
        assertEquals(1, (mapped["watch"] as List<*>).size)
    }

    @Test fun rejectsDeletedAndInvalidRecords() {
        assertNull(PipelineCatalogue.convert(mapOf("medusa_id" to "MD000001", "deleted" to true)))
        assertNull(PipelineCatalogue.convert(mapOf("medusa_id" to "wrong", "title" to "Film")))
    }

    @Test fun ignoresBrokenOffersAndDisabledTrailers() {
        val mapped = PipelineCatalogue.convert(mapOf(
            "medusa_id" to "MS000001", "title" to "Show", "kind" to "show",
            "offers" to listOf(mapOf("type" to "FREE", "link_status" to "broken", "link" to "https://example.com")),
            "trailers" to listOf(mapOf("youtube_id" to "x", "include" to "no"))
        ))!!
        assertEquals(emptyList<Any>(), mapped["watch"])
        assertEquals(false, mapped["avail"])
        assertNull(mapped["trailer_key"])
    }

    @Test fun rentalIsAvailableAndRatingsUseTheMacWeightedScale() {
        val mapped = PipelineCatalogue.convert(mapOf(
            "medusa_id" to "MD000002", "title" to "Film", "imdb_score" to 8.0,
            "imdb_votes" to 500, "rotten_tomatoes" to 80,
            "offers" to listOf(mapOf("type" to "RENT", "link" to "https://example.com"))
        ))!!
        assertEquals(true, mapped["avail"])
        assertEquals(77.8, mapped["score"])
    }

    @Test fun preservesSeasonEpisodeCounts() {
        val mapped = PipelineCatalogue.convert(mapOf("medusa_id" to "MS000001", "kind" to "show", "title" to "Show", "season_episodes" to listOf(8L, 6L)))!!
        assertEquals(listOf(8, 6), mapped["seasons"])
    }
}
