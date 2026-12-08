package com.priyabrat.medusa.data.library

import org.json.JSONArray
import org.json.JSONObject

/*
 * The catalogue as the Mac publishes it (Pipeline catalogue_build.py, via Firestore). Plain records, read as they
 * are. Nothing here is shown directly: LibraryRepository turns it into the ready-to-show screen state.
 */

class Platform(val slug: String, val name: String, val colour: String?, val sort: Int)

class Service(val code: String, val name: String, val colour: String?, val free: Boolean, val sort: Int)

class Tag(val kind: String, val name: String, val colour: String?, val count: Int)

class YearList(val id: Int, val name: String, val kind: String, val year: Int?, val genre: String?)

/** One offer from JustWatch India (titles.watch): a service, its kind and the link that opens it. */
class Offer(val code: String?, val pkg: String?, val name: String, val type: String, val url: String)

class Episode(val season: Int, val number: Int, val airdate: String?)

class Title(
    val id: Int,
    val title: String,
    val type: String?,            // "movie" or "show"
    val platform: String?,        // where it premiered (platform slug)
    val years: String?,
    val episodes: List<Int>,      // episodes per season
    val notes: String?,
    val watched: Boolean,
    val interested: Boolean,
    val placeholder: Boolean,
    val createdAt: String,
    val airingDate: String?,
    val airingNote: String?,
    val tmdbId: Int?,
    val tmdbType: String?,
    val imdbId: String?,
    val tvmazeId: Int?,
    val traktSlug: String?,
    val tmdbTitle: String?,
    val overview: String?,
    val tagline: String?,
    val runtime: Int?,
    val tmdbRating: Double?,
    val traktRating: Double?,
    val traktVotes: Int?,
    val imdbRating: Double?,
    val imdbVotes: Int?,
    val rtScore: Int?,
    val tmdbStatus: String?,
    val progSeason: Int?,
    val progEpisode: Int?,
    val progAt: String?,
    val trailerKey: String?,
    val trailerOk: Int?,
    val poster: String?,
    val backdrop: String?,
    val franchises: List<String>,
    val genres: List<String>,
    val studios: List<String>,
    val ott: List<String>,
    val score: Double?,           // the Mac's hidden sort score, never shown
    val avail: Boolean,           // false: nowhere to watch in India, so it lives on More
    val tmdbGenres: List<String>,
    val networks: List<String>,
    val providerNames: List<String>,   // TMDB flatrate + free + ads, for the details panel
    val providersLink: String?,
    val nextEp: Episode?,
    val prevEp: Episode?,
    val indiaStatus: String?,     // "streaming", "not_yet"
    val indiaSubs: List<String>,
    val indiaRent: List<String>,
    val indiaNote: String?,
    val watch: List<Offer>,
) {
    val seasons: Int get() = episodes.size
    val totalEpisodes: Int get() = episodes.sum()
}

class Library(
    val exportedAt: String,
    val platforms: List<Platform>,
    val services: List<Service>,
    val tags: List<Tag>,
    val lists: List<YearList>,
    val listItems: Map<Int, List<Int>>,   // list id -> title ids in the curated order
    val titles: List<Title>,
) {
    val byId: Map<Int, Title> = titles.associateBy { it.id }
    val serviceBy: Map<String, Service> = services.associateBy { it.code }
    val platformBy: Map<String, Platform> = platforms.associateBy { it.slug }

    companion object {
        val EMPTY = Library("", emptyList(), emptyList(), emptyList(), emptyList(), emptyMap(), emptyList())

        /**
         * The catalogue as the Mac publishes it (Pipeline catalogue_build.py): ready titles, the 16 providers, the horror
         * year lists and the franchise and genre counts. Read as it is; the TV works nothing out. Watched and
         * Interested are not in it: they live with each profile.
         */
        fun fromCatalogue(text: String): Library = fromCatalogue(JSONObject(text))

        fun fromCatalogue(o: JSONObject): Library {
            val providers = o.optJSONArray("providers").objects {
                Service(it.getString("code"), it.getString("name"), it.str("colour"), it.optBoolean("free"), it.optInt("sort"))
            }.sortedBy { it.sort }
            val lists = ArrayList<YearList>()
            val items = HashMap<Int, List<Int>>()
            o.optJSONArray("lists").objects { it }.forEach { l ->
                val id = l.getInt("id")
                lists.add(YearList(id, l.getString("name"), l.optString("kind"), l.int("year"), l.str("genre")))
                items[id] = l.optJSONArray("items").ints()
            }
            return Library(
                exportedAt = o.optString("fetched_at"),
                platforms = providers.map { Platform(it.code, it.name, it.colour, it.sort) },
                services = providers,
                tags = o.optJSONArray("tags").objects { Tag(it.getString("kind"), it.getString("name"), it.str("colour"), it.optInt("count")) },
                lists = lists,
                listItems = items,
                titles = o.optJSONArray("titles").objects(::catalogueTitle),
            )
        }

        private fun catalogueTitle(j: JSONObject): Title {
            val horror = j.optBoolean("horror")
            val genres = j.optJSONArray("genres").strings().let { g -> if (horror && "Horror" !in g) listOf("Horror") + g else g }
            val status = j.str("india_status")
            val year = j.int("year")
            return Title(
                id = (j.opt("id") as Number).toInt(),
                title = j.optString("title"),
                type = j.str("kind"),
                platform = j.str("platform"),
                years = year?.toString(),
                episodes = j.optJSONArray("seasons").ints(),
                notes = null,
                watched = false,
                interested = false,
                placeholder = false,
                createdAt = j.optString("published_at"),
                airingDate = null,
                airingNote = null,
                tmdbId = j.int("tmdb_id"),
                tmdbType = if (j.str("kind") == "show") "tv" else "movie",
                imdbId = j.str("imdb_id"),
                tvmazeId = null,
                traktSlug = null,
                tmdbTitle = j.str("original_title"),
                overview = j.str("overview"),
                tagline = j.str("tagline"),
                runtime = j.int("runtime"),
                tmdbRating = j.dbl("tmdb_rating"),
                traktRating = null,
                traktVotes = null,
                imdbRating = j.dbl("imdb_rating"),
                imdbVotes = j.int("imdb_votes"),
                rtScore = j.int("rt_score"),
                tmdbStatus = j.str("tmdb_status"),
                progSeason = null,
                progEpisode = null,
                progAt = null,
                trailerKey = j.str("trailer_key"),
                trailerOk = null,
                poster = j.str("poster"),
                backdrop = j.str("backdrop"),
                franchises = listOfNotNull(j.str("franchise")),
                genres = genres,
                studios = emptyList(),
                ott = j.optJSONArray("services").strings(),
                score = j.dbl("score"),
                avail = j.optBoolean("avail"),
                tmdbGenres = j.optJSONArray("genres").strings(),
                networks = j.optJSONArray("networks").strings(),
                providerNames = j.optJSONArray("service_names").strings(),
                providersLink = j.str("watch_page"),
                nextEp = j.optJSONObject("next_ep")?.let(::episode),
                prevEp = j.optJSONObject("prev_ep")?.let(::episode),
                indiaStatus = when (status) { "streaming" -> "streaming"; "not_yet" -> "not_yet"; else -> status },
                indiaSubs = j.optJSONArray("services").strings(),
                indiaRent = j.optJSONArray("rent_buy").strings(),
                indiaNote = null,
                watch = j.optJSONArray("watch").objects {
                    Offer(it.str("code"), it.str("pkg"), it.optString("name"), it.optString("type"), it.optString("url"))
                },
            )
        }

        private fun episode(j: JSONObject) = Episode(j.optInt("season"), j.optInt("number"), j.str("airdate"))
    }
}

// ---- small org.json helpers (null-safe, "null" strings treated as missing)

private fun JSONObject.str(k: String): String? = if (isNull(k)) null else optString(k).takeIf { it.isNotEmpty() }
private fun JSONObject.int(k: String): Int? = if (isNull(k) || !has(k)) null else (opt(k) as? Number)?.toInt()
private fun JSONObject.dbl(k: String): Double? = if (isNull(k) || !has(k)) null else (opt(k) as? Number)?.toDouble()

private fun JSONArray?.strings(): List<String> {
    if (this == null) return emptyList()
    val out = ArrayList<String>(length())
    for (i in 0 until length()) if (!isNull(i)) out.add(getString(i))
    return out
}

private fun JSONArray?.ints(): List<Int> {
    if (this == null) return emptyList()
    val out = ArrayList<Int>(length())
    for (i in 0 until length()) out.add(optInt(i))
    return out
}

private fun <T> JSONArray?.objects(f: (JSONObject) -> T): List<T> {
    if (this == null) return emptyList()
    val out = ArrayList<T>(length())
    for (i in 0 until length()) optJSONObject(i)?.let { out.add(f(it)) }
    return out
}
