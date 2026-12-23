package net.seplayer.handy

import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.security.MessageDigest
import java.security.SecureRandom
import org.json.JSONArray
import org.json.JSONObject

const val CLIENT = "SePlayer-Handy"

private val CATALOG = Regex("[\\[(]?([^\\[\\]():]{1,14})[\\])]?\\s*[:–—-]?")
private val REST = Regex("\\s*[:–—-]\\s+(\\S.*)")

/** Manche Alben heißen „KAT106: Beispielband - Nullträger“: Der Künstler steht schon daneben, also
 * „Nullträger (KAT106)“. Nur für die Anzeige, an den Dateien ändert sich nichts. */
fun albumTitle(title: String, artist: String): String {
    val at = if (artist.length < 2) -1 else title.indexOf(artist, ignoreCase = true)
    if (at < 0) return title
    val name = REST.matchEntire(title.substring(at + artist.length))?.groupValues?.get(1) ?: return title
    val before = title.substring(0, at).trim()
    if (before.isEmpty()) return name
    val code = CATALOG.matchEntire(before)?.groupValues?.get(1)?.trim() ?: return title
    return if (code.any { it.isDigit() }) "$name ($code)" else title
}

data class Song(
    val id: String, val title: String, val artist: String, val albumId: String, val album: String,
    val track: Int, val disc: Int, val duration: Int, val size: Long, val suffix: String, val cover: String,
    val stars: Int, val genre: String = "",
) {
    fun json(): JSONObject = JSONObject().put("id", id).put("title", title).put("artist", artist)
        .put("albumId", albumId).put("album", album).put("track", track).put("discNumber", disc)
        .put("duration", duration).put("size", size).put("suffix", suffix).put("coverArt", cover)
        .put("userRating", stars).put("genre", genre)

    companion object {
        fun of(j: JSONObject) = Song(
            j.optString("id"), j.optString("title"),
            j.optString("displayArtist").ifEmpty { j.optString("artist") },
            j.optString("albumId").ifEmpty { j.optString("parent") },
            albumTitle(j.optString("album"), j.optString("displayArtist").ifEmpty { j.optString("artist") }),
            j.optInt("track"), j.optInt("discNumber"), j.optInt("duration"), j.optLong("size"),
            j.optString("suffix"), j.optString("coverArt"), j.optInt("userRating"), genre(j),
        )
    }
}

/** Mehrere Genres schickt der Server einzeln, in der Datei stehen sie mit Komma. */
private fun genre(j: JSONObject): String =
    j.objects("genres").map { it.optString("name") }.filter { it.isNotEmpty() }.distinct().joinToString(", ")
        .ifEmpty { j.optString("genre") }

/** `songs` ist leer, solange das Album nur aus einer Liste bekannt ist. */
data class Album(
    val id: String, val title: String, val artist: String, val cover: String, val hearted: Boolean,
    val count: Int, val songs: List<Song>, val genre: String = "",
) {
    val rated get() = songs.count { it.stars > 0 }
    val done get() = songs.isNotEmpty() && rated == songs.size
    val seconds get() = songs.sumOf { it.duration }

    fun json(): JSONObject = JSONObject().put("id", id).put("name", title).put("artist", artist)
        .put("coverArt", cover).put("songCount", count).put("genre", genre).put("song", JSONArray(songs.map { it.json() }))
        .apply { if (hearted) put("starred", "1") }

    companion object {
        fun of(j: JSONObject) = Album(
            j.optString("id"),
            albumTitle(j.optString("name").ifEmpty { j.optString("title") },
                j.optString("displayArtist").ifEmpty { j.optString("artist") }),
            j.optString("displayArtist").ifEmpty { j.optString("artist") }, j.optString("coverArt"),
            j.has("starred"), j.optInt("songCount"), j.objects("song").map(Song::of), genre(j),
        )
    }
}

data class Folder(val id: String, val name: String)

data class Artist(val id: String, val name: String, val albums: Int) {
    fun json(): JSONObject = JSONObject().put("id", id).put("name", name).put("albumCount", albums)

    companion object {
        fun of(j: JSONObject) = Artist(j.getString("id"), j.optString("name"), j.optInt("albumCount"))
    }
}

data class Found(val artists: List<Artist>, val albums: List<Album>, val songs: List<Song>)

data class ListInfo(val id: String, val name: String, val owner: String, val state: String) {
    fun mine(server: Server) = owner.isEmpty() || owner.equals(server.login.user, true)

    companion object {
        fun of(j: JSONObject) = ListInfo(j.getString("id"), j.optString("name"), j.optString("owner"),
            "${j.optString("changed")} ${j.optInt("songCount")}")
    }
}

/** Ein Ordner der Bibliothek: Unterordner und ob direkt darin Titel liegen. */
data class Listing(val folders: List<Folder>, val hasSongs: Boolean)

data class ServerQueue(val songs: List<Song>, val index: Int, val position: Long, val by: String, val changed: Long)

fun JSONObject.objects(key: String): List<JSONObject> =
    optJSONArray(key)?.let { a -> List(a.length()) { a.getJSONObject(it) } } ?: emptyList()

/** Der Server hat geantwortet, aber abgelehnt. Alles andere ist eine gewöhnliche IOException: nicht erreichbar. */
class Refused(val code: Int, message: String) : Exception(message)

data class Login(val server: String, val user: String, val salt: String, val token: String) {
    /** Anmeldung für Adressen, die der Player selbst lädt. */
    fun url(method: String, vararg params: Pair<String, String>) =
        "$server/rest/$method.view?" + form(listOf(*params))

    fun form(params: List<Pair<String, String>>) =
        (params + listOf("u" to user, "t" to token, "s" to salt, "v" to "1.15.0", "c" to CLIENT, "f" to "json"))
            .joinToString("&") { (k, v) -> k + "=" + URLEncoder.encode(v, "UTF-8") }

    companion object {
        /** Gespeichert wird nie das Passwort, nur der daraus berechnete Schlüssel. */
        fun make(server: String, user: String, password: String): Login {
            val salt = ByteArray(8).also { SecureRandom().nextBytes(it) }.hex()
            val token = MessageDigest.getInstance("MD5").digest((password + salt).toByteArray()).hex()
            val full = server.trim().trimEnd('/').let { if ("://" in it) it else "http://$it" }
            return Login(full, user.trim(), salt, token)
        }

        private fun ByteArray.hex() = joinToString("") { "%02x".format(it) }
    }
}

/** Alle Aufrufe blockieren und gehören in den Hintergrund. */
class Server(val login: Login, private val timeout: Int = 15_000) {
    fun patient() = Server(login, 90_000)

    fun call(method: String, vararg params: Pair<String, String>) = call(method, listOf(*params))

    fun call(method: String, params: List<Pair<String, String>>): JSONObject {
        val con = URL("${login.server}/rest/$method.view").openConnection() as HttpURLConnection
        try {
            con.connectTimeout = 8_000
            con.readTimeout = timeout
            con.doOutput = true
            con.outputStream.use { it.write(login.form(params).toByteArray()) }
            if (con.responseCode != 200) throw IOException("Antwort ${con.responseCode}")
            val text = con.inputStream.bufferedReader().readText()
            val answer = try {
                JSONObject(text).getJSONObject("subsonic-response")
            } catch (e: org.json.JSONException) {
                throw IOException("Keine Antwort eines Musikservers", e)
            }
            if (answer.optString("status") != "ok") {
                val error = answer.optJSONObject("error") ?: JSONObject()
                throw Refused(error.optInt("code"), error.optString("message"))
            }
            return answer
        } finally {
            con.disconnect()
        }
    }

    fun topFolders() = (call("getIndexes").optJSONObject("indexes") ?: JSONObject()).objects("index")
        .flatMap { it.objects("artist") }.map { Folder(it.getString("id"), it.optString("name")) }

    fun listing(id: String): Listing {
        val child = (call("getMusicDirectory", "id" to id).optJSONObject("directory") ?: JSONObject()).objects("child")
        val (dirs, songs) = child.partition { it.optBoolean("isDir") }
        return Listing(dirs.map { Folder(it.getString("id"), it.optString("title")) }, songs.isNotEmpty())
    }

    fun album(id: String) = Album.of(call("getAlbum", "id" to id).getJSONObject("album"))

    /** Alle Alben ohne Titel, je Aufruf höchstens 500. */
    fun albums(offset: Int) = (call("getAlbumList2", "type" to "alphabeticalByName", "size" to "500", "offset" to "$offset")
        .optJSONObject("albumList2") ?: JSONObject()).objects("album").map(Album::of)

    /** `type`: recent (zuletzt gehört), newest (zuletzt dazugekommen) oder random. */
    fun some(type: String, count: Int) = (call("getAlbumList2", "type" to type, "size" to "$count")
        .optJSONObject("albumList2") ?: JSONObject()).objects("album").map(Album::of)

    /** Gemerkte Alben und Künstler, neueste Herzen zuerst. */
    fun hearts(): Pair<List<Album>, List<Artist>> {
        val found = call("getStarred2").optJSONObject("starred2") ?: JSONObject()
        fun list(key: String) = found.objects(key).sortedByDescending { it.optString("starred") }
        return list("album").map(Album::of) to list("artist").map(Artist::of)
    }

    fun search(text: String): Found {
        val found = call("search3", "query" to text, "artistCount" to "20", "albumCount" to "40", "songCount" to "40")
            .optJSONObject("searchResult3") ?: JSONObject()
        return Found(found.objects("artist").map(Artist::of),
            found.objects("album").map(Album::of), found.objects("song").map(Song::of))
    }

    fun artist(id: String) = call("getArtist", "id" to id).getJSONObject("artist").objects("album").map(Album::of)

    fun playlists() = (call("getPlaylists").optJSONObject("playlists") ?: JSONObject()).objects("playlist").map(ListInfo::of)

    /** Zustand und Titel; was der Server nicht mehr findet, fehlt. */
    fun playlist(id: String): Pair<String, List<Song>> {
        val p = call("getPlaylist", "id" to id).getJSONObject("playlist")
        return ListInfo.of(p).state to p.objects("entry").map(Song::of)
    }

    fun queue(): ServerQueue? {
        val q = call("getPlayQueue").optJSONObject("playQueue") ?: return null
        val songs = q.objects("entry").map(Song::of)
        val at = songs.indexOfFirst { it.id == q.optString("current") }
        if (at < 0) return null
        val changed = try {
            java.time.OffsetDateTime.parse(q.optString("changed")).toInstant().toEpochMilli()
        } catch (e: java.time.DateTimeException) {
            0L
        }
        return ServerQueue(songs, at, q.optLong("position"), q.optString("changedBy"), changed)
    }

    /** Lädt erst neben das Ziel; ein abgebrochener Download hinterlässt nie eine halbe Datei. */
    fun download(url: String, to: File, stopped: () -> Boolean = { false }) {
        val part = File(to.path + ".part")
        val con = URL(url).openConnection() as HttpURLConnection
        try {
            con.connectTimeout = 8_000
            con.readTimeout = 30_000
            if (con.responseCode != 200) throw IOException("Antwort ${con.responseCode}")
            // Fehler kommen bei Subsonic mit Status 200 und als Text.
            if ((con.contentType ?: "").let { "json" in it || "xml" in it }) throw Refused(70, "Datei fehlt am Server")
            val length = con.contentLengthLong
            con.inputStream.use { from ->
                part.outputStream().use { out ->
                    val buffer = ByteArray(1 shl 16)
                    while (true) {
                        if (stopped()) throw IOException("abgebrochen")
                        val n = from.read(buffer)
                        if (n < 0) break
                        out.write(buffer, 0, n)
                    }
                }
            }
            if (length >= 0 && part.length() != length) throw IOException("unvollständig")
            if (!part.renameTo(to)) throw IOException("Speichern nicht möglich")
        } finally {
            part.delete()
            con.disconnect()
        }
    }
}
