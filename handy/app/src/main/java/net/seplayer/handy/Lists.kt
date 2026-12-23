package net.seplayer.handy

import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import java.util.concurrent.ConcurrentHashMap
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

private const val DJ = "DJ "
private const val LOCAL = "neu-"  // hier angelegt, der Server kennt die Playlist noch nicht
private const val MIXED = "Mixed"
private const val B_SIDES = "B-Sides"
private val GROUPS = listOf("Breakcore", "Braindance")

/** Eine Playlist am Server. `state`: geändert und Anzahl, so wie der Server sie nannte, als `songs` geholt wurde. */
data class SongList(val id: String, val name: String, val state: String, val songs: List<Song>) {
    val dj get() = name.startsWith(DJ)
    val ids: Set<String> by lazy { songs.mapTo(HashSet()) { it.id } }
    val seconds get() = songs.sumOf { it.duration.toLong() }
}

/** „DJ Breakcore New“ = Gruppe Breakcore, Untertag New. Ohne Untertag ist es die ganze Gruppe. */
data class DjTag(val group: String, val sub: String, val list: SongList)

/** Playlists: SePlayer am PC legt je DJ-Tag eine an und schreibt Änderungen daran in die Dateien (seplayer/djlists.py).
 * Alle übrigen sind Mix-Pläne. Geändert wird hier sofort; der Server bekommt nur, was sich geändert hat, nie einen
 * ganzen alten Stand. */
object Lists {
    var all by mutableStateOf<List<SongList>>(emptyList())
    var mixId by mutableStateOf("")
    var pinned by mutableStateOf<Set<String>>(emptySet())  // auf dem Handy behalten
    var asked by mutableStateOf(false)

    val tags by derivedStateOf { sort(all) }
    val groups by derivedStateOf { tags.map { it.group }.distinct() }
    private val texts by derivedStateOf { describe(tags) }
    val mixes get() = all.filter { !it.dj }
    val mix get() = mixes.find { it.id == mixId } ?: mixes.maxByOrNull { it.state }

    private val edited = HashMap<String, Long>()
    private val seen = ConcurrentHashMap<String, Pair<String, List<String>>>()  // Stand am Server: Zustand, Titel-IDs
    private var reading: Job? = null
    private val loading = Mutex()

    private fun sort(lists: List<SongList>): List<DjTag> {
        val named = lists.filter { it.dj }.map { it.name.removePrefix(DJ).trim() to it }
        val heads = GROUPS + named.map { it.first }
        val order = listOf("", "New", "Classic", B_SIDES)
        return named.map { (name, list) ->
            val group = heads.filter { name == it || name.startsWith("$it ") }.minBy { it.length }
            DjTag(group, name.removePrefix(group).trim(), list)
        }.sortedWith(compareBy({ GROUPS.indexOf(it.group).let { n -> if (n < 0) 9 else n } }, { it.group },
            { order.indexOf(it.sub).let { n -> if (n < 0) 9 else n } }, { it.sub }))
    }

    private fun describe(tags: List<DjTag>): Map<String, String> {
        val found = HashMap<String, LinkedHashMap<String, MutableList<String>>>()
        for (tag in tags) for (id in tag.list.ids) {
            val subs = found.getOrPut(id) { LinkedHashMap() }.getOrPut(tag.group) { ArrayList() }
            if (tag.sub.isNotEmpty()) subs += tag.sub
        }
        return found.mapValues { (_, groups) ->
            groups.entries.joinToString(" · ") { (group, subs) -> "$group ${subs.joinToString(", ")}".trim() }
        }
    }

    /** „Breakcore New, Classic“ */
    fun text(id: String) = texts[id] ?: ""

    private fun aside(tag: DjTag, id: String) =
        tag.sub.isEmpty() && tags.any { it.group == tag.group && it.sub == B_SIDES && id in it.list.ids }

    /** Eine ganze Gruppe zeigt keine B-Sides, auch wenn der PC die Playlist noch nicht nachgezogen hat. */
    fun songs(tag: DjTag): List<Song> {
        val aside = if (tag.sub.isNotEmpty()) null else
            tags.find { it.group == tag.group && it.sub == B_SIDES }?.list?.ids
        return if (aside.isNullOrEmpty()) tag.list.songs else tag.list.songs.filter { it.id !in aside }
    }

    fun has(tag: DjTag, id: String) = id in tag.list.ids && !aside(tag, id)

    /** Tags zum Antippen; Mixed vergibt der PC, wenn ein Mix fertig ist. */
    fun choices(group: String) = tags.filter { it.group == group && it.sub != MIXED }

    /** Dieselben Regeln wie am PC (djlists.put_in, take_out). */
    fun set(song: Song, tag: DjTag, on: Boolean) {
        val group = choices(tag.group)
        val whole = group.find { it.sub.isEmpty() }
        val aside = group.find { it.sub == B_SIDES }
        when {
            tag.sub.isEmpty() && on -> {
                member(tag.list.id, song, true)
                aside?.let { member(it.list.id, song, false) }
            }
            tag.sub.isEmpty() -> group.forEach { member(it.list.id, song, false) }
            tag.sub == B_SIDES -> {  // aus der Gruppe nimmt ihn der PC; täte es das Handy, verlöre er dort alle Untertags
                member(tag.list.id, song, on)
                if (!on) whole?.let { member(it.list.id, song, true) }
            }
            else -> {
                member(tag.list.id, song, on)
                if (on && (aside == null || song.id !in aside.list.ids)) whole?.let { member(it.list.id, song, true) }
            }
        }
    }

    // --- Ändern ---
    fun member(id: String, song: Song, on: Boolean) {
        val list = all.find { it.id == id } ?: return
        if ((song.id in list.ids) == on) return
        change(id, if (on) list.songs + song else list.songs.filter { it.id != song.id })
        Lib.put(Op("member", "$id ${song.id}", if (on) "1" else "", System.currentTimeMillis()))
    }

    fun reorder(id: String, ids: List<String>) {
        val list = all.find { it.id == id } ?: return
        val songs = inOrder(list.songs.map { it.id }, ids).map { want -> list.songs.first { it.id == want } }
        if (songs == list.songs) return
        change(id, songs)
        Lib.put(Op("order", id, ids.joinToString(" "), System.currentTimeMillis()))
    }

    /** Null, wenn es den Namen schon gibt oder er für DJ-Tags steht. */
    fun create(name: String): String? {
        if (name.isBlank() || "$name ".startsWith(DJ, true) || isInbox("$name ") || all.any { it.name.equals(name, true) }) return null
        val id = LOCAL + System.currentTimeMillis()
        all = all + SongList(id, name, "", emptyList())
        choose(id)
        Lib.put(Op("make", id, name, System.currentTimeMillis()))
        return id
    }

    fun choose(id: String) {
        mixId = id
        save()
    }

    fun pin(id: String, on: Boolean) {
        pinned = if (on) pinned + id else pinned - id
        save()
        if (on) Offline.start(Lib.context) else Lib.scope.launch { Offline.tidy() }
    }

    private fun change(id: String, songs: List<Song>) {
        edited[id] = System.currentTimeMillis()
        all = all.map { if (it.id == id) it.copy(songs = songs) else it }
        save()
        if (id in pinned) Offline.start(Lib.context)
    }

    /** `have` in der Reihenfolge von `want`; was dort fehlt, kam inzwischen dazu und bleibt am Ende. */
    private fun inOrder(have: List<String>, want: List<String>): List<String> {
        val there = have.toSet()
        val wanted = want.filter { it in there }
        return wanted + (there - wanted.toSet())
    }

    // --- Server (blockiert) ---
    /** Liefert die ID einer neu angelegten Playlist, sonst nichts. */
    fun send(server: Server, op: Op): String {
        if (op.kind == "make") {
            // vielleicht kam nur die Antwort nicht an
            server.playlists().find { it.name.equals(op.value, true) && it.mine(server) }?.let { return it.id }
            return server.call("createPlaylist", "name" to op.value).getJSONObject("playlist").getString("id")
        }
        val id = op.id.substringBefore(" ")
        val song = op.id.substringAfter(" ", "")
        val known = if (op.value == "1") server.playlists().find { it.id == id }?.let { now(id, it.state) } else null
        val have = known ?: server.playlist(id).second.map { it.id }
        val new = when {
            op.kind == "order" -> inOrder(have, op.value.split(" "))
            op.value == "1" -> if (song in have) have else have + song
            else -> have.filter { it != song }
        }
        if (new == have) return ""
        val target = "playlistId" to id
        if (op.value == "1") server.call("updatePlaylist", target, "songIdToAdd" to song)
        else server.call("createPlaylist", listOf(target) + new.map { "songId" to it })
        server.playlists().find { it.id == id }?.let { seen[id] = it.state to new }
        return ""
    }

    /** Was in der Playlist steht, falls sich am Server seit dem letzten Mal nichts getan hat. */
    private fun now(id: String, state: String) = seen[id]?.takeIf { it.first == state }?.second

    /** Der Server hat der hier angelegten Playlist ihre richtige ID gegeben. */
    fun created(old: String, id: String) {
        all = all.filter { it.id != id }.map { if (it.id == old) it.copy(id = id) else it }
        edited[id] = System.currentTimeMillis()
        if (mixId == old) mixId = id
        if (old in pinned) pinned = pinned - old + id
        for (n in Lib.ops.indices) {
            val op = Lib.ops[n]
            if (op.kind != "make" && op.id.substringBefore(" ") == old) Lib.ops[n] = op.copy(id = id + op.id.removePrefix(old))
        }
        save()
    }

    fun refused(id: String) {
        all = all.filter { it.id != id }
        save()
    }

    suspend fun load(): Unit = loading.withLock {
        reading?.join()
        val found = Lib.ask { server -> server.playlists().filter { it.mine(server) && !isInbox(it.name) } } ?: return
        val fresh = HashMap<String, Pair<Long, SongList>>()
        fun same(p: ListInfo) = all.find { it.id == p.id }?.let { mine ->
            mine.state == p.state || now(p.id, p.state) == mine.songs.map { it.id }
        } == true
        fun waiting(id: String) = Lib.ops.any { it.id.substringBefore(" ") == id }
        for (p in found) {
            if (same(p) || waiting(p.id)) continue
            val at = System.currentTimeMillis()
            val (state, songs) = try {
                Lib.ask { it.patient().playlist(p.id) } ?: return
            } catch (e: Refused) {
                continue  // gerade gelöscht
            }
            seen[p.id] = state to songs.map { it.id }
            for (s in songs) Lib.given.remove(s.id)
            fresh[p.id] = at to SongList(p.id, p.name, state, songs.distinctBy { it.id })
        }
        all = found.map { p ->
            val mine = all.find { it.id == p.id }
            val new = fresh[p.id]
            when {
                new != null && (edited[p.id] ?: 0) < new.first -> new.second
                mine == null -> SongList(p.id, p.name, "", emptyList())
                else -> mine.copy(name = p.name, state = if (same(p)) p.state else "")
            }
        } + all.filter { it.id.startsWith(LOCAL) }
        asked = true
        save()
    }

    // --- Datei ---
    fun open() {
        reading = Lib.scope.launch {
            val j = withContext(Dispatchers.IO) { Lib.readObject("lists") } ?: return@launch
            val lists = withContext(Dispatchers.IO) {
                j.objects("lists").map {
                    SongList(it.getString("id"), it.getString("name"), it.optString("state"), it.objects("songs").map(Song::of))
                }
            }
            if (all.isEmpty()) all = lists
            mixId = j.optString("mix")
            pinned = Lib.strings(j, "pinned").toSet()
        }
    }

    fun clear() {
        all = emptyList()
        mixId = ""
        pinned = emptySet()
        asked = false
        seen.clear()
        save()
    }

    private var saving: Job? = null

    private fun save() {
        if (saving?.isActive == true) return
        saving = Lib.scope.launch {
            delay(800)
            val (lists, mix, keep) = Triple(all, mixId, pinned)
            Lib.write("lists") {
                JSONObject().put("mix", mix).put("pinned", JSONArray(keep.toList())).put("lists", JSONArray(lists.map { l ->
                    JSONObject().put("id", l.id).put("name", l.name).put("state", l.state)
                        .put("songs", JSONArray(l.songs.map { it.json() }))
                }))
            }
        }
    }
}
