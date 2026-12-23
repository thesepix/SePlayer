package net.seplayer.handy

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import java.time.LocalDate
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import org.json.JSONArray
import org.json.JSONObject

private const val OLD = "Neu bewerten, früher "
private const val DONE = "Neu bewertet am "
private val DAY = Regex("\\d{4}-\\d\\d-\\d\\d")

/** `old`: Sterne vor der Runde. `done`: Tag, an dem neu bewertet wurde, sonst leer. */
data class Again(val song: Song, val old: Int, val done: String)

/** Ein Album der Runde. `day` steht erst da, wenn alle Titel neu bewertet sind. */
data class AgainAlbum(val id: String, val tracks: List<Again>) {
    val song = tracks.first().song
    val done = tracks.count { it.done.isNotEmpty() }
    val day = if (done == tracks.size) tracks.maxOf { it.done } else ""
}

/** Rückfrage vor dem Start und vor dem Herausnehmen. `albums` ist null, solange noch gesucht wird. */
data class Asking(val name: String, val albums: List<Album>?, val failed: Boolean = false, val ids: Set<String>? = null)

/** „Neu bewerten“: alte Alben noch einmal hören, ohne die früheren Sterne zu sehen. Der Stand liegt in Playlists am Server,
 * damit PC und Handy dasselbe zeigen (seplayer/rounds.py). Die Sterne selbst werden dafür nie gelöscht. */
object Round {
    val tracks = mutableStateMapOf<String, Again>()
    var asking by mutableStateOf<Asking?>(null)
    var finished by mutableStateOf<AgainAlbum?>(null)

    private val edited = HashMap<String, Long>()
    private val seen = HashMap<String, Pair<String, List<Song>>>()

    /** („old“, „4“) oder („done“, „2026-12-23“) */
    fun parse(name: String): Pair<String, String>? = when {
        name.startsWith(OLD) && name.removePrefix(OLD).let { it.length == 1 && it[0] in '0'..'5' } -> "old" to name.removePrefix(OLD)
        name.startsWith(DONE) && DAY.matches(name.removePrefix(DONE)) -> "done" to name.removePrefix(DONE)
        else -> null
    }

    fun open() {
        Lib.readObject("round")?.objects("tracks")?.forEach {
            val song = Song.of(it.getJSONObject("song"))
            tracks[song.id] = Again(song, it.optInt("old"), it.optString("done"))
        }
    }

    fun clear() {
        tracks.clear(); seen.clear(); edited.clear()
        save()
    }

    private fun save() {
        val now = tracks.values.toList()
        Lib.write("round") {
            JSONObject().put("tracks", JSONArray(now.map {
                JSONObject().put("song", it.song.json()).put("old", it.old).put("done", it.done)
            }))
        }
    }

    fun hidden(id: String) = tracks[id]?.done?.isEmpty() == true

    fun album(id: String) = tracks.values.filter { it.song.albumId == id }.let {
        if (it.isEmpty()) null else AgainAlbum(id, it)
    }

    fun albums() = tracks.values.groupBy { it.song.albumId }.map { (id, list) -> AgainAlbum(id, list) }
        .sortedWith(compareBy({ it.song.artist.lowercase() }, { it.song.album.lowercase() }))

    private fun change(changes: Map<String, Again?>) {
        val now = System.currentTimeMillis()
        for ((id, again) in changes) {
            edited[id] = now
            if (again == null) tracks.remove(id) else tracks[id] = again
        }
        save()
        Lib.putAll(changes.map { (id, a) -> Op("inbox", "again $id", if (a == null) "" else "${a.old} ${a.done}".trim(), now) })
    }

    /** Erst ab jetzt steht es am Server: Was `load` davor gelesen hat, gilt für diese Titel nicht. */
    fun sent(ids: List<String>) {
        val now = System.currentTimeMillis()
        for (id in ids) edited[id] = now
    }

    /** Vor jeder Bewertung. Liefert die Sterne, die wirklich gelten sollen: Wer sie in der Runde wieder wegnimmt, hat den
     * Titel noch vor sich, und die alten bleiben. */
    fun rated(song: Song, stars: Int): Int {
        val again = tracks[song.id] ?: return stars
        change(mapOf(song.id to again.copy(done = if (stars > 0) LocalDate.now().toString() else "")))
        if (stars > 0 && again.done.isEmpty()) album(song.albumId)?.let { if (it.day.isNotEmpty()) finished = it }
        return if (stars > 0) stars else again.old
    }

    // --- Beginnen und Beenden ---
    fun ask(album: Album) { asking = Asking(album.title, listOf(album)) }

    fun ask(folder: Folder) = search(folder.name) {
        val found = ArrayList<String>()
        suspend fun walk(id: String, depth: Int): Boolean {
            val listing = Lib.ask { it.listing(id) } ?: return false
            if (listing.hasSongs) found += id
            return depth == 0 || listing.folders.all { walk(it.id, depth - 1) }
        }
        if (walk(folder.id, 4)) found else null
    }

    fun ask(name: String, albums: List<Album>) = search(name) { albums.map { it.id } }

    private fun search(name: String, find: suspend () -> List<String>?) {
        val mine = Asking(name, null)
        asking = mine
        Lib.scope.launch {
            val gate = Semaphore(4)
            val found = try {
                find()?.let { ids ->
                    coroutineScope { ids.map { async { gate.withPermit { Lib.loadAlbum(it) } } }.awaitAll() }
                    ids.map { Lib.albums[it] }
                }
            } catch (e: Refused) {
                null
            }
            if (asking !== mine) return@launch  // inzwischen abgebrochen
            val complete = found != null && Lib.online && found.all { it != null && it.songs.isNotEmpty() }
            asking = mine.copy(albums = found?.filterNotNull() ?: emptyList(), failed = !complete)
        }
    }

    fun start(albums: List<Album>) {
        change(albums.flatMap { it.songs }.filter { it.id !in tracks }.associate { it.id to Again(it, Lib.realStars(it), "") })
        Offline.start(Lib.context)
    }

    fun askLeave(name: String, ids: Set<String>) { asking = Asking(name, emptyList(), ids = ids) }

    fun leave(ids: Set<String>) {
        change(ids.filter { it in tracks }.associateWith { null })
        Lib.scope.launch { Offline.tidy() }
    }

    // --- Server ---
    suspend fun load() {
        val asked = System.currentTimeMillis()
        val lists = Lib.ask { s -> s.playlists().filter { it.mine(s) && parse(it.name) != null } } ?: return
        seen.keys.retainAll(lists.mapTo(HashSet()) { it.id })
        for (list in lists) if (seen[list.id]?.first != list.state) {
            try {
                seen[list.id] = list.state to (Lib.ask { it.playlist(list.id).second } ?: return)
            } catch (e: Refused) {
                if (e.code == 40) return
                seen.remove(list.id)  // gerade gelöscht
            }
        }
        val days = HashMap<String, String>()
        val fresh = HashMap<String, Again>()
        for (list in lists) {
            val (kind, value) = parse(list.name) ?: continue
            for (song in seen[list.id]?.second.orEmpty()) {
                if (kind == "old") fresh[song.id] = Again(song, value.toInt(), "")
                else days[song.id] = maxOf(value, days[song.id] ?: "")
            }
        }
        fun mine(id: String) = (edited[id] ?: 0) >= asked || Lib.ops.any { it.id == "again $id" }
        for (id in tracks.keys.toList()) if (id !in fresh && !mine(id)) tracks.remove(id)
        for ((id, again) in fresh) if (!mine(id)) {
            val new = again.copy(done = days[id] ?: "")
            if (tracks[id] != new) tracks[id] = new
        }
        save()
    }

    /** Blockiert. Wie rounds.put am PC. `value`: leer = nicht mehr dabei, sonst alte Sterne und der Tag. */
    fun post(server: Server, value: String, ids: List<String>) {
        val parts = value.split(" ").filter { it.isNotEmpty() }
        val want = parts.mapIndexed { n, part -> (if (n == 0) OLD else DONE) + part }
        val there = HashMap<String, Pair<String, Set<String>>>()
        val gone = ids.toSet()
        for (list in server.playlists().filter { it.mine(server) && parse(it.name) != null }) {
            val have = server.playlist(list.id).second.map { it.id }
            if (list.name in want) {
                there[list.name] = list.id to have.toSet()
                continue
            }
            val rest = have - gone
            if (rest.size == have.size) continue
            if (rest.isEmpty()) server.call("deletePlaylist", "id" to list.id)
            else server.call("createPlaylist", listOf("playlistId" to list.id, "name" to list.name) + rest.map { "songId" to it })
        }
        for (name in want) {
            val (list, have) = there[name] ?: ("" to emptySet())
            val new = ids - have
            if (new.isEmpty()) continue
            if (list.isEmpty()) server.call("createPlaylist", listOf("name" to name) + new.map { "songId" to it })
            else server.call("updatePlaylist", listOf("playlistId" to list) + new.map { "songIdToAdd" to it })
        }
    }
}
