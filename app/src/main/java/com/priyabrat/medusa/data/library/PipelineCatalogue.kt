package com.priyabrat.medusa.data.library

/** Converts one Pipeline document into the existing cached-catalogue shape. */
object PipelineCatalogue {
    private fun score(row: Map<String, Any?>): Double? {
        fun number(key: String) = (row[key] as? Number)?.toDouble()
        val votes = number("imdb_votes") ?: 0.0
        val parts = listOfNotNull(
            number("rotten_tomatoes")?.let { it to 4.0 },
            number("imdb_score")?.let { it * 10 to if (votes > 0) 4 * minOf(1.0, votes / 500) else 2.0 },
            number("tmdb_score")?.let { it * 10 to 1.0 },
        ).filter { it.second > 0 }
        if (parts.isEmpty()) return null
        val weighted = parts.sumOf { it.first * it.second } + 60
        return kotlin.math.round(weighted / (parts.sumOf { it.second } + 1) * 10) / 10
    }
    private fun imageUrl(raw: Any?, size: String): String? {
        val path = raw as? String ?: return null
        if (!path.matches(Regex("^/(poster|backdrop)/[a-zA-Z0-9_./{}%\\-]+$"))) return null
        return "https://images.justwatch.com" + path.replace("{profile}", size).replace("{format}", "webp")
    }

    private fun records(raw: Any?): List<Map<*, *>> = (raw as? List<*>)?.filterIsInstance<Map<*, *>>() ?: emptyList()

    fun convert(row: Map<String, Any?>): Map<String, Any?>? {
        if (row["deleted"] == true) return null
        val remoteId = row["medusa_id"] as? String ?: return null
        val id = PipelineId.toLocal(remoteId) ?: return null
        val title = (row["title"] as? String)?.takeIf { it.isNotBlank() } ?: return null
        val genres = (row["genres"] as? String).orEmpty().split(',').map { it.trim() }.filter { it.isNotEmpty() }
        val offers = records(row["offers"]).mapNotNull { offer ->
            val url = (offer["link"] as? String)?.takeIf { it.startsWith("https://") } ?: return@mapNotNull null
            if (offer["link_status"] == "broken") return@mapNotNull null
            val type = (offer["type"] as? String)?.lowercase() ?: return@mapNotNull null
            if (type !in setOf("flatrate", "free", "ads", "rent", "buy")) return@mapNotNull null
            val code = offer["justwatch_tag"] as? String
            mapOf("code" to code, "pkg" to code, "name" to ((offer["justwatch_platform"] as? String) ?: ""),
                  "type" to type, "url" to url)
        }.distinctBy { listOf(it["code"], it["type"], it["url"]) }
        val trailers = records(row["trailers"])
        val trailer = trailers.firstOrNull { it["include"] == "yes" && it["status"] == "active" && it["youtube_id"] is String }
        val poster = records(row["posters"]).firstOrNull()?.get("poster_url")
        val backdrop = records(row["backdrops"]).firstOrNull()?.get("backdrop_url")
        val streaming = offers.filter { it["type"] in setOf("flatrate", "free", "ads") }
        val services = streaming.mapNotNull { it["code"] }.distinct()
        return mapOf(
            "id" to id, "pipeline_id" to remoteId, "title" to title, "kind" to row["kind"],
            "year" to row["year"], "runtime" to row["runtime"], "platform" to row["main_platform_id"],
            "seasons" to ((row["season_episodes"] as? List<*>)?.mapNotNull { (it as? Number)?.toInt() } ?: emptyList<Int>()),
            "imdb_id" to row["imdb_id"], "tmdb_id" to (row["tmdb_id"] as? String)?.toIntOrNull(),
            "original_title" to row["original_title"], "overview" to row["summary"], "tagline" to row["tagline"],
            "imdb_rating" to row["imdb_score"], "imdb_votes" to row["imdb_votes"], "tmdb_rating" to row["tmdb_score"],
            "rt_score" to row["rotten_tomatoes"], "genres" to genres, "horror" to genres.contains("Horror"),
            "franchise" to row["franchise_name"], "poster" to imageUrl(poster, "s718"),
            "backdrop" to imageUrl(backdrop, "s1920"), "trailer_key" to trailer?.get("youtube_id"),
            "watch" to offers, "avail" to offers.isNotEmpty(), "services" to services,
            "service_names" to streaming.mapNotNull { it["name"] }.distinct(), "watch_page" to row["page_link"],
            "rent_buy" to offers.filter { it["type"] == "rent" || it["type"] == "buy" }.mapNotNull { it["code"] }.distinct(),
            "published_at" to row["updated_at"], "score" to score(row)
        )
    }
}
