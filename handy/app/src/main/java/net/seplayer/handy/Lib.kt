package net.seplayer.handy

import android.app.Application
import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.util.AtomicFile
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import java.io.File
import java.io.IOException
import java.util.concurrent.Executors
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.MainScope
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

class App : Application() {
    override fun onCreate() {
        super.onCreate()
        Lib.open(this)
    }
}

/** Etwas, das der Server noch erfahren muss. `kind`: rate, heart, queue und für Playlists make, member, order. */
data class Op(val kind: String, val id: String, val value: String, val at: Long)

data class Listen(val id: String, val at: Long, val tries: Int = 0, val next: Long = 0)

/** Hier gesetztes Genre. Es gilt, bis der Server etwas anderes meldet als bisher (`was`): Dann hat der PC es in die
 * Datei geschrieben und der Server sie neu gelesen. */
data class OwnGenre(val text: String, val was: String)

private const val STARS = "Handy Sterne "
private const val GENRE = "Handy Genre "

/** Playlists, über die Sterne und Genres zum PC gehen (seplayer/inbox.py): Er schreibt sie in die Dateien. */
fun isInbox(name: String) = name.startsWith(STARS) || name.startsWith(GENRE) || Round.parse(name.trim()) != null

/** Womit es weitergeht. `from`: wo zuletzt gehört wurde; leer = auf diesem Handy. */
data class Resume(val songs: List<Song>, val index: Int, val position: Long, val at: Long, val from: String) {
    val phone get() = from.isEmpty()
    val song get() = songs[index]
}

/** Der ganze Bestand der App. Geändert wird nur im Hauptthread; Netz und Dateien laufen im Hintergrund. */
object Lib {
    lateinit var context: Context
    val scope: CoroutineScope = MainScope()
    private val disk = Executors.newSingleThreadExecutor()

    var login by mutableStateOf<Login?>(null)
    var online by mutableStateOf(true)
    var problem by mutableStateOf("")            // Anmeldung abgelehnt
    var newFolder by mutableStateOf<Folder?>(null)
    var autoOffline by mutableStateOf(true)
    var limitGb by mutableStateOf(5)
    var sameLoudness by mutableStateOf(true)
    var onLoudness: () -> Unit = {}

    val albums = mutableStateMapOf<String, Album>()
    val listings = mutableStateMapOf<String, Listing>()
    var top by mutableStateOf<List<Folder>>(emptyList())
    var newIds by mutableStateOf<List<String>>(emptyList())
    var hearts by mutableStateOf<List<Album>>(emptyList())
    var artists by mutableStateOf<List<Artist>>(emptyList())   // gemerkte Künstler
    var recent by mutableStateOf<List<Album>>(emptyList())     // Reihen der Startseite
    var added by mutableStateOf<List<Album>>(emptyList())
    var chance by mutableStateOf<List<Album>>(emptyList())
    var pinned by mutableStateOf<Set<String>>(emptySet())
    val files = mutableStateMapOf<String, String>()   // Titel-ID -> Dateiname auf dem Handy
    var resume by mutableStateOf<Resume?>(null)
    var justDone by mutableStateOf<Album?>(null)      // gerade fertig bewertet: Herz anbieten
    var refreshing by mutableStateOf(false)
    val ops = mutableStateListOf<Op>()
    val listens = mutableStateListOf<Listen>()
    val genres = mutableStateMapOf<String, OwnGenre>()
    var ownGenres by mutableStateOf<List<String>>(emptyList())     // selbst eingetippt: „Footwork“, „Techno, Schranz“
    var recentGenres by mutableStateOf<List<String>>(emptyList())
    var bare by mutableStateOf<List<Album>>(emptyList())  // Alben der Sammlung ohne Genre
    var bareAt by mutableStateOf(0L)
    var bareCount by mutableStateOf(-1)               // so viele Alben sind durchgesehen; -1: läuft nicht
    val given = mutableStateMapOf<String, Int>()      // hier vergebene Sterne, bis der Server sie bestätigt

    /** Wird gerufen, sobald wieder ein Netz da ist (der Player macht dann weiter). */
    var onNetwork: () -> Unit = {}

    private val touched = HashMap<String, Long>()     // wann hier zuletzt geändert: jüngere Antworten gewinnen nicht
    val music get() = File(context.filesDir, "music")
    private val covers get() = File(context.filesDir, "covers")

    val server get() = login?.let { Server(it) }

    // --- Laden und Speichern ---
    fun open(app: Context) {
        context = app
        music.mkdirs()
        covers.mkdirs()
        Loudness.open()
        readObject("settings")?.let { j ->
            if (j.has("server")) {
                login = Login(j.getString("server"), j.getString("user"), j.getString("salt"), j.getString("token"))
            }
            if (j.has("newId")) newFolder = Folder(j.getString("newId"), j.optString("newName"))
            autoOffline = j.optBoolean("autoOffline", true)
            limitGb = j.optInt("limitGb", 5)
            sameLoudness = j.optBoolean("sameLoudness", true)
            recentGenres = strings(j, "genres")
            ownGenres = strings(j, "ownGenres")
        }
        readObject("library")?.let { j ->
            j.objects("albums").map(Album::of).forEach { albums[it.id] = it }
            top = folders(j, "top")
            newIds = strings(j, "new")
            hearts = j.objects("hearts").map(Album::of)
            artists = j.objects("artists").map(Artist::of)
            recent = j.objects("recent").map(Album::of)
            added = j.objects("added").map(Album::of)
            chance = j.objects("chance").map(Album::of)
            pinned = strings(j, "pinned").toSet()
            bare = j.objects("bare").map(Album::of)
            bareAt = j.optLong("bareAt")
            j.objects("genres").forEach { genres[it.getString("id")] = OwnGenre(it.getString("text"), it.optString("was")) }
            j.objects("listings").forEach {
                listings[it.getString("id")] = Listing(folders(it, "folders"), it.optBoolean("songs"))
            }
        }
        readObject("waiting")?.let { j ->
            j.objects("ops").mapTo(ops) {
                Op(it.getString("kind"), it.getString("id"), it.getString("value"), it.getLong("at"))
            }
            j.objects("listens").mapTo(listens) {
                Listen(it.getString("id"), it.getLong("at"), it.optInt("tries"), it.optLong("next"))
            }
        }
        readObject("resume")?.let { j ->
            val songs = j.objects("songs").map(Song::of)
            if (j.optInt("index") in songs.indices) {
                resume = Resume(songs, j.optInt("index"), j.optLong("position"), j.optLong("at"), "")
            }
        }
        music.listFiles()?.forEach { if (it.extension == "part") it.delete() else files[it.nameWithoutExtension] = it.name }
        app.getSystemService(ConnectivityManager::class.java)
            .registerDefaultNetworkCallback(object : ConnectivityManager.NetworkCallback() {
                override fun onAvailable(network: Network) {
                    scope.launch {
                        delay(1_000)  // das VPN braucht einen Moment
                        listenPause = 0
                        flush()
                        onNetwork()
                    }
                }
            })
        Lists.open()
        Round.open()
        if (login != null) Offline.schedule(app)
    }

    fun readObject(name: String): JSONObject? = try {
        JSONObject(AtomicFile(File(context.filesDir, "$name.json")).readFully().decodeToString())
    } catch (e: IOException) {
        null
    } catch (e: JSONException) {
        null
    }

    private fun write(name: String, data: JSONObject) = write(name) { data }

    /** `make` läuft im Hintergrund und darf nur Unveränderliches lesen. */
    fun write(name: String, make: () -> JSONObject) {
        disk.execute {
            val text = make().toString().toByteArray()
            val file = AtomicFile(File(context.filesDir, "$name.json"))
            try {
                val out = file.startWrite()
                try {
                    out.write(text)
                    file.finishWrite(out)
                } catch (e: IOException) {
                    file.failWrite(out)
                }
            } catch (e: IOException) {  // Speicher voll: der alte Stand bleibt
            }
        }
    }

    fun strings(j: JSONObject, key: String) =
        j.optJSONArray(key)?.let { a -> List(a.length()) { a.getString(it) } } ?: emptyList()

    private fun folders(j: JSONObject, key: String) =
        j.objects(key).map { Folder(it.getString("id"), it.optString("name")) }

    private fun json(list: List<Folder>) = JSONArray(list.map { JSONObject().put("id", it.id).put("name", it.name) })

    fun saveSettings() {
        val j = JSONObject().put("autoOffline", autoOffline).put("limitGb", limitGb).put("genres", JSONArray(recentGenres))
            .put("ownGenres", JSONArray(ownGenres)).put("sameLoudness", sameLoudness)
        login?.let { j.put("server", it.server).put("user", it.user).put("salt", it.salt).put("token", it.token) }
        newFolder?.let { j.put("newId", it.id).put("newName", it.name) }
        write("settings", j)
    }

    fun saveLoudness(data: JSONObject) = write("loudness", data)

    private var saving: Job? = null

    /** Fasst viele Änderungen kurz hintereinander zusammen. */
    fun saveLibrary() {
        if (saving?.isActive == true) return
        saving = scope.launch {
            delay(800)
            val lists = listings.map { (id, l) ->
                JSONObject().put("id", id).put("folders", json(l.folders)).put("songs", l.hasSongs)
            }
            val own = genres.map { (id, g) -> JSONObject().put("id", id).put("text", g.text).put("was", g.was) }
            write("library", JSONObject().put("genres", JSONArray(own)).put("bareAt", bareAt)
                .put("bare", JSONArray(bare.map { it.json() }))
                .put("albums", JSONArray(albums.values.map { it.json() }))
                .put("top", json(top)).put("new", JSONArray(newIds)).put("pinned", JSONArray(pinned.toList()))
                .put("artists", JSONArray(artists.map { it.json() })).put("recent", JSONArray(recent.map { it.json() }))
                .put("added", JSONArray(added.map { it.json() })).put("chance", JSONArray(chance.map { it.json() }))
                .put("hearts", JSONArray(hearts.map { it.json() })).put("listings", JSONArray(lists)))
        }
    }

    private fun saveWaiting() = write("waiting", JSONObject()
        .put("ops", JSONArray(ops.map {
            JSONObject().put("kind", it.kind).put("id", it.id).put("value", it.value).put("at", it.at)
        }))
        .put("listens", JSONArray(listens.map {
            JSONObject().put("id", it.id).put("at", it.at).put("tries", it.tries).put("next", it.next)
        })))

    // --- Anmelden ---
    suspend fun signIn(new: Login) {
        withContext(Dispatchers.IO) { Server(new).call("ping") }
        if (login?.server != new.server || login?.user != new.user) {  // IDs gelten nur an einem Server
            albums.clear(); listings.clear(); ops.clear(); listens.clear()
            top = emptyList(); newIds = emptyList(); hearts = emptyList(); pinned = emptySet()
            artists = emptyList(); recent = emptyList(); added = emptyList(); chance = emptyList()
            newFolder = null; resume = null
            withContext(Dispatchers.IO) { for (dir in listOf(music, covers)) dir.listFiles()?.forEach { it.delete() } }
            files.clear()
            given.clear(); genres.clear(); bare = emptyList(); bareAt = 0
            Lists.clear()
            Round.clear()
            write("resume", JSONObject())
            saveWaiting()
        }
        login = new
        problem = ""
        saveSettings()
        Offline.schedule(context)
    }

    // --- Vom Server holen ---
    /** Null, wenn der Server nicht zu erreichen ist. `Refused` geht an den Aufrufer. */
    suspend fun <T> ask(work: (Server) -> T): T? {
        val server = server ?: return null
        return try {
            withContext(Dispatchers.IO) { work(server) }.also { online = true; problem = "" }
        } catch (e: IOException) {
            online = false
            null
        } catch (e: Refused) {
            online = true
            if (e.code == 40) problem = "Der Server nimmt die Anmeldung nicht an."
            throw e
        }
    }

    private fun merge(fresh: Album, asked: Long): Album {
        fun mine(id: String) = (touched[id] ?: 0) >= asked || ops.any { it.id == id }
        val old = albums[fresh.id]
        val known = old?.songs?.associate { it.id to it.stars } ?: emptyMap()
        val album = fresh.copy(
            hearted = if (mine(fresh.id)) old?.hearted ?: fresh.hearted else fresh.hearted,
            songs = fresh.songs.map { if (mine(it.id)) it.copy(stars = known[it.id] ?: it.stars) else it },
        )
        albums[album.id] = album
        for (s in fresh.songs) {
            if (!mine(s.id)) given.remove(s.id)
            genres[s.id]?.let { if (s.genre == it.text || s.genre != it.was) genres.remove(s.id) }
        }
        return album
    }

    /** False: das Album gibt es am Server nicht (mehr). */
    suspend fun loadAlbum(id: String): Boolean {
        val asked = System.currentTimeMillis()
        try {
            val fresh = ask { it.album(id) } ?: return true
            merge(fresh, asked)
        } catch (e: Refused) {
            if (e.code != 70) return true
            albums.remove(id)
            newIds = newIds - id
            pinned = pinned - id
            saveLibrary()
            return false
        }
        saveLibrary()
        return true
    }

    suspend fun loadListing(id: String) {
        try {
            listings[id] = ask { it.listing(id) } ?: return
        } catch (e: Refused) {
            if (e.code == 70) listings.remove(id)
        }
        saveLibrary()
    }

    fun refresh() {
        if (refreshing || login == null) return
        refreshing = true
        scope.launch {
            try {
                flush()
                loadResume()
                loadRows()
                loadNew()
                loadHearts()
                Lists.load()
                Round.load()
                Offline.start(context)
            } catch (e: Refused) {  // steht in `problem`, sonst bleibt der alte Stand
            } finally {
                refreshing = false
            }
        }
    }

    suspend fun loadTop() {
        top = ask { it.topFolders() } ?: return
        val same = top.find { it.id == newFolder?.id } ?: top.find { it.name == newFolder?.name }
        if (same != null && same != newFolder) newFolder = same.also { saveSettingsWith(it) }
        if (newFolder == null) {
            top.find { "new" in it.name.lowercase() || "neu" in it.name.lowercase() }?.let { saveSettingsWith(it) }
        }
        saveLibrary()
    }

    private fun saveSettingsWith(folder: Folder) {
        newFolder = folder
        saveSettings()
    }

    fun chooseNew(folder: Folder) {
        saveSettingsWith(folder)
        newIds = emptyList()
        refresh()
    }

    /** Alben im Ordner für Neues, auch wenn sie dort noch in einem Künstlerordner stecken. */
    suspend fun loadNew() {
        loadTop()
        val root = newFolder ?: return
        val found = ArrayList<String>()
        suspend fun walk(id: String, depth: Int): Boolean {
            val listing = ask { it.listing(id) } ?: return false
            listings[id] = listing
            if (listing.hasSongs) found += id
            return depth == 0 || listing.folders.all { walk(it.id, depth - 1) }
        }
        val first = ask { it.listing(root.id) } ?: return
        listings[root.id] = first
        val gate = Semaphore(4)
        val asked = System.currentTimeMillis()
        val complete = coroutineScope {
            first.folders.map { folder ->
                async {
                    gate.withPermit {
                        val album: Album? = try {
                            ask { it.album(folder.id) }
                        } catch (e: Refused) {
                            null
                        }
                        when {
                            album == null -> online
                            album.songs.isEmpty() -> walk(folder.id, 2)
                            else -> { merge(album, asked); found += folder.id; true }
                        }
                    }
                }
            }.awaitAll().all { it }
        }
        if (!complete) return
        for (id in found) if (id !in albums) loadAlbum(id)
        val order = first.folders.withIndex().associate { it.value.id to it.index }
        newIds = found.sortedBy { order[it] ?: Int.MAX_VALUE }
        saveLibrary()
    }

    suspend fun loadHearts() {
        val asked = System.currentTimeMillis()
        val (fresh, people) = ask { it.hearts() } ?: return
        artists = people
        if (ops.none { it.kind == "heart" } && touched.none { (id, at) -> at >= asked && id.startsWith("al-") }) hearts = fresh
        saveLibrary()
    }

    /** Reihen der Startseite. Was unter „Neu“ steht, fehlt bei „Zuletzt hinzugefügt“. */
    private suspend fun loadRows() {
        recent = ask { it.some("recent", 20) } ?: return
        added = ask { it.some("newest", 200) } ?: return
        if (chance.isEmpty()) chance = ask { it.some("random", 20) } ?: return
        saveLibrary()
    }

    fun mix() {
        scope.launch {
            try {
                chance = ask { it.some("random", 20) } ?: return@launch
                saveLibrary()
            } catch (e: Refused) {  // die alte Auswahl bleibt
            }
        }
    }

    private suspend fun loadResume() {
        val q = ask { it.queue() } ?: return
        val mine = resume
        if (q.by == CLIENT || q.changed <= (mine?.at ?: 0)) return
        resume = Resume(q.songs, q.index, q.position, q.changed,
            if (q.by.startsWith("SePlayer")) "am PC" else "in ${q.by}")
        q.songs[q.index].albumId.let { if (it.isNotEmpty() && it !in albums) loadAlbum(it) }
    }

    suspend fun search(text: String) = try {
        ask { it.search(text) }
    } catch (e: Refused) {
        null
    }

    /** Ohne Netz: was die App schon kennt. */
    fun searchHere(text: String): Found {
        val want = text.lowercase().split(" ").filter { it.isNotEmpty() }
        fun hit(s: String) = s.lowercase().let { low -> want.all { it in low } }
        return Found(emptyList(), albums.values.filter { hit("${it.artist} ${it.title}") }.sortedBy { it.title }.take(40),
            albums.values.flatMap { it.songs }.filter { hit("${it.artist} ${it.title}") }.take(40))
    }

    /** Künstlerordner der Sammlung, die besten Treffer zuerst. */
    fun foldersNamed(text: String): List<Folder> {
        val want = text.trim().lowercase()
        val words = want.split(" ").filter { it.isNotEmpty() }
        if (words.isEmpty()) return emptyList()
        return top.filter { f -> f.name.lowercase().let { low -> words.all { it in low } } }
            .sortedBy { f -> f.name.lowercase().let { if (it == want) 0 else if (it.startsWith(want)) 1 else 2 } }.take(20)
    }

    // --- Ändern: gilt hier sofort, der Server erfährt es, sobald er erreichbar ist ---
    /** Was die App zeigt: nichts, solange der Titel neu zu bewerten ist. */
    fun starsOf(song: Song) = if (Round.hidden(song.id)) 0 else realStars(song)

    fun realStars(song: Song) = given[song.id] ?: albums[song.albumId]?.songs?.find { it.id == song.id }?.stars ?: song.stars

    fun genreOf(song: Song) =
        genres[song.id]?.text ?: albums[song.albumId]?.songs?.find { it.id == song.id }?.genre ?: song.genre

    /** Was die meisten Titel haben. */
    fun genreOf(album: Album) = Genres.shown(if (album.songs.isEmpty()) album.genre else
        album.songs.map(::genreOf).filter { it.isNotEmpty() }.groupingBy { it }.eachCount().maxByOrNull { it.value }?.key ?: "")

    fun setGenre(songs: List<Song>, text: String) {
        val now = System.currentTimeMillis()
        for (s in songs) {
            val was = genres[s.id]?.was ?: albums[s.albumId]?.songs?.find { it.id == s.id }?.genre ?: s.genre
            genres[s.id] = OwnGenre(text, was)
            put(Op("inbox", "genre ${s.id}", text, now), false)
        }
        if (text.isNotEmpty()) {
            // „Breakcore“ und gleich danach „Breakcore, Noise“ ist ein Handgriff
            val old = recentGenres.filter { it != text && !(text.startsWith("$it,") && it == recentGenres.first()) }
            recentGenres = (listOf(text) + old).take(6)
        }
        saveSettings()
        saveWaiting()
        saveLibrary()
        scope.launch { flush() }
    }

    /** Damit ein selbst eingetipptes Genre beim nächsten Mal als Knopf dasteht. */
    fun keepGenre(text: String) {
        val parts = Genres.split(text)
        val new = listOfNotNull(parts.firstOrNull()?.takeIf { it !in Genres.main },
            parts.getOrNull(1)?.takeIf { it !in Genres.main[parts[0]].orEmpty() }?.let { "${parts[0]}, $it" })
        ownGenres = (ownGenres + new).distinct()
        saveSettings()
    }

    /** Nur der Knopf verschwindet, die Titel behalten ihr Genre. */
    fun dropGenre(text: String) {
        ownGenres = ownGenres.filter { it != text && !it.startsWith("$text,") }
        recentGenres = recentGenres.filter { it != text && !it.startsWith("$text,") }
        saveSettings()
    }

    fun noGenre(album: Album) = album.songs.count { Genres.split(genreOf(it)).isEmpty() }

    /** Sieht einmal alle Alben des Servers durch und merkt sich die ohne Genre. */
    fun loadBare() {
        if (bareCount >= 0 || login == null) return
        bareCount = 0
        scope.launch {
            try {
                val found = LinkedHashMap<String, Album>()
                while (true) {
                    val page = ask { it.patient().albums(bareCount) } ?: return@launch
                    page.filter { Genres.split(it.genre).isEmpty() }.forEach { found[it.id] = it }
                    bareCount += page.size
                    if (page.size < 500) break
                }
                bare = found.values.sortedWith(compareBy({ it.artist.lowercase() }, { it.title.lowercase() }))
                bareAt = System.currentTimeMillis()
                saveLibrary()
            } catch (e: Refused) {  // der alte Stand bleibt
            } finally {
                bareCount = -1
            }
        }
    }

    fun rate(song: Song, wanted: Int) {
        val stars = Round.rated(song, wanted)
        touched[song.id] = System.currentTimeMillis()
        given[song.id] = stars
        put(Op("inbox", "stars ${song.id}", "$stars", System.currentTimeMillis()), false)  // für die Datei
        put(Op("rate", song.id, "$stars", System.currentTimeMillis()))
        val old = albums[song.albumId]
        if (old == null) {
            scope.launch { loadAlbum(song.albumId) }
            return
        }
        val new = old.copy(songs = old.songs.map { if (it.id == song.id) it.copy(stars = stars) else it })
        albums[old.id] = new
        saveLibrary()
        if (!old.done && new.done && !new.hearted && old.id in newIds && new.songs.map { it.stars }.average() >= 4) {
            justDone = new
        }
    }

    fun heart(album: Album, on: Boolean) {
        touched[album.id] = System.currentTimeMillis()
        val new = (albums[album.id] ?: album).copy(hearted = on)
        if (album.id in albums) albums[album.id] = new
        hearts = (if (on) listOf(new) else emptyList()) + hearts.filter { it.id != album.id }
        put(Op("heart", album.id, if (on) "1" else "", System.currentTimeMillis()))
        saveLibrary()
    }

    fun pin(album: Album, on: Boolean) {
        pinned = if (on) pinned + album.id else pinned - album.id
        saveLibrary()
        if (on) Offline.start(context) else scope.launch { Offline.tidy() }
    }

    fun offline(album: Album) = album.songs.isNotEmpty() && album.songs.all { it.id in files }

    /** `ended`: das Album ist durch, es gibt nichts weiterzuhören. */
    fun played(songs: List<Song>, index: Int, position: Long, ended: Boolean, report: Boolean) {
        val now = System.currentTimeMillis()
        resume = if (ended) null else Resume(songs, index, position, now, "")
        write("resume") {
            if (ended) JSONObject() else JSONObject().put("songs", JSONArray(songs.map { it.json() })).put("index", index)
                .put("position", position).put("at", now)
        }
        if (report) {
            put(Op("queue", songs.joinToString(" ") { it.id }, if (ended) "" else "${songs[index].id} $position", now))
        }
    }

    // --- Nachreichen ---
    fun put(op: Op, now: Boolean = true) {
        ops.removeAll { it.kind == op.kind && (it.id == op.id || op.kind == "queue") }
        ops.add(op)
        if (!now) return
        saveWaiting()
        scope.launch { flush() }
    }

    fun putAll(new: List<Op>) {
        val ids = new.mapTo(HashSet()) { it.kind + it.id }
        ops.removeAll { it.kind + it.id in ids }
        ops.addAll(new)
        saveWaiting()
        scope.launch { flush() }
    }

    private var flushing = false

    suspend fun flush() {
        scope.launch { flushListens() }
        if (flushing) return
        flushing = true
        var single = false
        try {
            while (ops.isNotEmpty()) {
                val op = ops.first()
                if (op.kind == "inbox") {  // ein ganzes Album auf einmal
                    val kind = op.id.substringBefore(" ")
                    val same = if (single) listOf(op) else
                        ops.filter { it.kind == "inbox" && it.value == op.value && it.id.substringBefore(" ") == kind }
                    try {
                        ask { post(it, kind, op.value, same.map { o -> o.id.substringAfter(" ") }) } ?: return
                    } catch (e: Refused) {
                        if (e.code == 40) return
                        if (same.size > 1) {  // einen davon kennt der Server nicht mehr: dann einzeln
                            single = true
                            continue
                        }
                    }
                    if (kind == "again") Round.sent(same.map { it.id.substringAfter(" ") })
                    ops.removeAll(same.toSet())
                    saveWaiting()
                    continue
                }
                try {
                    val made = ask { send(it, op) } ?: return
                    if (made.isNotEmpty()) Lists.created(op.id, made)
                } catch (e: Refused) {
                    if (e.code == 40) return
                    if (op.kind == "make") Lists.refused(op.id)
                }  // sonst nimmt der Server genau das nicht an, etwa weil es den Titel nicht mehr gibt
                ops.remove(op)  // inzwischen neu geändert? Dann steht dort schon der neue Auftrag
                saveWaiting()
            }
        } finally {
            flushing = false
        }
    }

    /** Titel in die Eingangs-Playlist für diesen Wert legen und aus den übrigen derselben Art nehmen. */
    private fun post(server: Server, kind: String, value: String, ids: List<String>) {
        if (kind == "again") return Round.post(server, value, ids)
        val prefix = if (kind == "stars") STARS else GENRE
        val name = prefix + value.ifEmpty { "ohne" }
        val lists = server.playlists().filter { it.mine(server) && it.name.startsWith(prefix) }
        for (list in lists) if (list.name != name) {
            val have = server.playlist(list.id).second.map { it.id }
            val rest = have - ids.toSet()
            if (rest.size == have.size) continue
            if (rest.isEmpty()) server.call("deletePlaylist", "id" to list.id)
            else server.call("createPlaylist", listOf("playlistId" to list.id, "name" to list.name) + rest.map { "songId" to it })
        }
        val there = lists.find { it.name == name }
        if (there != null) try {
            val new = ids - server.playlist(there.id).second.map { it.id }.toSet()
            if (new.isNotEmpty()) server.call("updatePlaylist", listOf("playlistId" to there.id) + new.map { "songIdToAdd" to it })
            return
        } catch (e: Refused) {  // der PC hat sie gerade geleert
            if (server.playlists().any { it.id == there.id }) throw e
        }
        server.call("createPlaylist", listOf("name" to name) + ids.map { "songId" to it })
    }

    /** Liefert die ID einer neu angelegten Playlist, sonst nichts. */
    private fun send(server: Server, op: Op): String {
        when (op.kind) {
            "rate" -> server.call("setRating", "id" to op.id, "rating" to op.value)
            "heart" -> server.call(if (op.value.isEmpty()) "unstar" else "star", "albumId" to op.id)
            "queue" -> {
                if (System.currentTimeMillis() - op.at > 60_000) {  // verspätet: nichts Neueres überschreiben
                    server.queue()?.let { if (it.by != CLIENT && it.changed > op.at) return "" }
                }
                val ids = op.id.split(" ").map { "id" to it }
                val at = op.value.split(" ")
                server.call("savePlayQueue",
                    if (at.size == 2) ids + listOf("current" to at[0], "position" to at[1]) else ids)
            }
            else -> return Lists.send(server, op)
        }
        return ""
    }

    // --- Gehörtes. gonic antwortet erst, wenn ListenBrainz geantwortet hat, und zählt jeden Versuch als gehört:
    // deshalb eigene Verbindung, viel Geduld und bei Störungen nur ein Versuch alle paar Minuten.
    private var listenPause = 0L
    private var listenFails = 0
    private var listening = false

    fun heard(song: Song, at: Long) {
        listens.add(Listen(song.id, at))
        saveWaiting()
        scope.launch { flushListens() }
    }

    fun nowPlaying(song: Song) {
        val server = login?.let { Server(it).patient() } ?: return
        if (System.currentTimeMillis() < listenPause) return
        scope.launch(Dispatchers.IO) {
            try {
                server.call("scrobble", "id" to song.id, "submission" to "false")
            } catch (e: IOException) {
            } catch (e: Refused) {
            }
        }
    }

    private suspend fun flushListens() {
        val server = login?.let { Server(it).patient() } ?: return
        if (listening) return
        listening = true
        try {
            while (System.currentTimeMillis() >= listenPause) {
                val now = System.currentTimeMillis()
                val entry = listens.filter { it.next <= now }.minByOrNull { it.at } ?: return
                val refused = try {
                    withContext(Dispatchers.IO) {
                        server.call("scrobble", "id" to entry.id, "time" to "${entry.at}", "submission" to "true")
                    }
                    ""
                } catch (e: Refused) {
                    e.message ?: "?"
                } catch (e: IOException) {
                    null
                }
                if (refused == null || "submitting" in refused) {
                    listenPause = System.currentTimeMillis() + minOf(5L shl listenFails.coerceAtMost(3), 30L) * 60_000
                    listenFails++
                    return
                }
                listenFails = 0
                listens.remove(entry)
                if (refused.isNotEmpty() && entry.tries < 2) {
                    listens.add(entry.copy(tries = entry.tries + 1, next = now + 10 * 60_000))
                }
                saveWaiting()
            }
        } finally {
            listening = false
        }
    }

    // --- Cover ---
    /** Blockiert. Einmal geladen bleibt ein Cover auf dem Handy, damit es auch ohne Netz da ist. */
    fun cover(id: String): File? {
        if (id.isEmpty()) return null
        val file = File(covers, id)
        if (file.exists()) return file
        val login = login ?: return null
        return try {
            synchronized(("cover $id").intern()) {
                if (!file.exists()) Server(login).download(login.url("getCoverArt", "id" to id, "size" to "600"), file)
            }
            file
        } catch (e: IOException) {
            null
        } catch (e: Refused) {
            null
        }
    }
}
