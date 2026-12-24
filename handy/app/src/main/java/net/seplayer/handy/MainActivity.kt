package net.seplayer.handy

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.drag
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Slider
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.SaveableStateHolder
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.io.IOException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        opened(intent)
        setContent { AppTheme { Root() } }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        opened(intent)
    }

    private fun opened(intent: Intent?) {
        if (intent?.getBooleanExtra("player", false) == true) Nav.player = true
    }

    override fun onStart() {
        super.onStart()
        Play.connect(this)
        Lib.refresh()
    }
}

sealed class Page {
    data class Tab(val n: Int) : Page()
    data class AlbumPage(val id: String) : Page()
    data class ArtistPage(val artist: Artist) : Page()
    data class FolderPage(val folder: Folder) : Page()
    data object Settings : Page()
    data object RoundPage : Page()
}

object Nav {
    var stack by mutableStateOf<List<Page>>(listOf(Page.Tab(0)))
    var player by mutableStateOf(false)
    var rating by mutableStateOf<Song?>(null)
    var tagging by mutableStateOf<Album?>(null)  // ganzes Album
    var naming by mutableStateOf<Naming?>(null)
    var dj by mutableStateOf<Song?>(null)        // nur die DJ-Tags
    var genre by mutableStateOf<Song?>(null)     // nur das Genre
    var part by mutableStateOf(0)                // Ordner, Neue Musik, Ohne Genre
    val tab get() = (stack.first() as Page.Tab).n

    fun tab(n: Int) { stack = listOf(Page.Tab(n)) }
    fun open(page: Page) { stack = stack + page; player = false }
    fun album(id: String) = if (stack.last() == Page.AlbumPage(id)) player = false else open(Page.AlbumPage(id))
    fun back() { stack = if (stack.size > 1) stack.dropLast(1) else listOf(Page.Tab(0)) }
}

@Composable
private fun Root() {
    if (Lib.login == null || Lib.problem.isNotEmpty()) return SignIn()
    LaunchedEffect(Unit) {
        while (true) {
            delay(500)
            Play.tick()
        }
    }
    BackHandler(Nav.stack != listOf(Page.Tab(0))) { Nav.back() }
    val holder = rememberSaveableStateHolder()
    Box(Modifier.fillMaxSize().background(C.bg)) {
        Column(Modifier.fillMaxSize().statusBarsPadding()) {
            Box(Modifier.weight(1f)) { Current(holder) }
            // unten, damit beim Tippen nichts wegrutscht
            if (!Lib.online) Box(Modifier.fillMaxWidth().background(C.selected).padding(16.dp, 8.dp)) {
                Line("Keine Verbindung zum Server. Was auf dem Handy liegt, läuft.", 13.sp, lines = 2)
            }
            if (Play.song != null) MiniPlayer()
            Tabs()
        }
        AnimatedVisibility(Nav.player && Play.song != null, enter = slideInVertically { it }, exit = slideOutVertically { it }) {
            BackHandler { Nav.player = false }
            FullPlayer()
        }
        Sheets()
    }
}

@Composable
private fun Current(holder: SaveableStateHolder) {
    val page = Nav.stack.last()
    holder.SaveableStateProvider("${Nav.stack.size} $page") {
        when (page) {
            is Page.Tab -> when (page.n) {
                0 -> Start()
                1 -> Search()
                2 -> Library()
                3 -> DjTab()
                else -> Hearts()
            }
            is Page.AlbumPage -> AlbumView(page.id)
            is Page.ArtistPage -> ArtistView(page.artist)
            is Page.FolderPage -> FolderView(page.folder)
            Page.Settings -> SettingsView()
            Page.RoundPage -> RoundView()
        }
    }
}

@Composable
private fun Tabs() = Row(Modifier.fillMaxWidth().background(C.side).navigationBarsPadding()) {
    listOf("Start" to Icons.home, "Suche" to Icons.search, "Bibliothek" to Icons.folder, "DJ" to Icons.dj,
        "Gemerkt" to Icons.heart).forEachIndexed { n, (name, icon) ->
            val on = Nav.tab == n
            Column(Modifier.weight(1f).clickable(role = Role.Tab) { Nav.tab(n) }.semantics { selected = on }
                .padding(vertical = 9.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                Icon(icon, if (on) C.fg else C.dim)
                Line(name, 12.sp, if (on) C.fg else C.dim, on)
            }
        }
}

@Composable
private fun Title(text: String, end: @Composable () -> Unit = {}) =
    Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 8.dp, top = 14.dp, bottom = 6.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Line(text, 26.sp, bold = true, lines = 2, modifier = Modifier.weight(1f))
        end()
    }

@Composable
fun BackTitle(text: String, end: @Composable () -> Unit = {}) = Row(Modifier.fillMaxWidth().padding(4.dp, 8.dp),
    verticalAlignment = Alignment.CenterVertically) {
    Press(Icons.back, "Zurück") { Nav.back() }
    Line(text, 20.sp, bold = true, modifier = Modifier.padding(start = 4.dp).weight(1f))
    end()
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun Start() = PullToRefreshBox(Lib.refreshing, { Lib.refresh() }, Modifier.fillMaxSize()) {
    val unrated = Offline.unrated()
    LazyColumn(Modifier.fillMaxSize()) {
        item { Title("Start") { Press(Icons.settings, "Einstellungen") { Nav.open(Page.Settings) } } }
        item { Continue() }
        item { RoundCard() }
        val fresh = Lib.newIds.toSet()
        val added = Lib.added.filter { it.id !in fresh }.take(20)
        if (Lib.recent.isNotEmpty()) item { Heading("Zuletzt gehört"); Shelf(Lib.recent) }
        if (unrated.isNotEmpty()) item {
            Heading("Neu, noch zu bewerten", "Alle zeigen") { Nav.part = 1; Nav.tab(2) }
            Shelf(unrated, true)
        }
        if (Lib.hearts.isNotEmpty()) item { Heading("Lieblingsalben", "Alle zeigen") { Nav.tab(4) }; Shelf(Lib.hearts.take(20)) }
        if (Lib.artists.isNotEmpty()) item {
            Heading("Lieblingskünstler")
            Chips { for (a in Lib.artists) Chip(a.name, false) { Nav.open(Page.ArtistPage(a)) } }
        }
        if (added.isNotEmpty()) item { Heading("Zuletzt hinzugefügt"); Shelf(added) }
        val chance = Lib.chance.filter { it.id !in fresh }
        if (chance.isNotEmpty()) item { Heading("Wiederentdecken", "Neu mischen") { Lib.mix() }; Shelf(chance) }
        if (unrated.isEmpty()) item {
            Hint(when {
                Lib.refreshing -> "Wird geladen …"
                Lib.newFolder == null -> "Wähle in den Einstellungen den Ordner, in dem deine neue Musik liegt."
                else -> "In „${Lib.newFolder?.name}“ ist alles bewertet."
            })
        }
        item { Spacer(Modifier.padding(8.dp)) }
    }
}

/** Genau eine Karte: was läuft oder zuletzt lief, hier oder am PC. */
@Composable
private fun Continue() {
    val live = Play.song.takeIf { !Play.ended }
    val r = Lib.resume
    val here = live != null && (r == null || r.phone || Play.playing)  // sonst ist der PC weiter
    val song = (if (here) live else r?.song) ?: return
    val at = if (here) Play.position else r?.position ?: 0
    val album = Lib.albums[song.albumId]
    val same = here && live != null
    Column(Modifier.padding(16.dp, 6.dp).fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(C.side)
        .clickable { if (song.albumId.isNotEmpty()) Nav.album(song.albumId) }) {
        Row(Modifier.padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
            Cover(album?.cover ?: song.cover, 84.dp)
            Column(Modifier.weight(1f).padding(horizontal = 12.dp)) {
                Line(if (same && Play.playing) "Läuft gerade" else "Weiterhören", 13.sp, C.dim)
                Line(album?.title ?: song.album, 17.sp, bold = true)
                Line((if (song.track > 0) "${song.track}. " else "") + song.title, 14.sp)
                Line("Bei ${time(at / 1000)}, " + if (same || r?.phone == true) "auf diesem Handy" else "zuletzt ${r?.from} gehört",
                    13.sp, C.dim)
            }
            PlayButton(same && Play.playing, 46.dp) {
                if (same) Play.toggle() else r?.let { Play.start(it.songs, it.index, it.position) }
            }
        }
        Bar(if (song.duration > 0) at / 1000f / song.duration else 0f, C.accent)
    }
}

@Composable
private fun Search() {
    var text by rememberSaveable { mutableStateOf("") }
    var found by remember { mutableStateOf<Found?>(null) }
    LaunchedEffect(text) {
        if (text.isBlank()) { found = null; return@LaunchedEffect }
        delay(300)
        found = Lib.search(text.trim()) ?: Lib.searchHere(text)
    }
    LazyColumn(Modifier.fillMaxSize().imePadding()) {
        item { Title("Suche") }
        item {
            OutlinedTextField(text, { text = it }, Modifier.fillMaxWidth().padding(horizontal = 16.dp), singleLine = true,
                placeholder = { Text("Künstler, Album oder Titel") })
        }
        val folders = Lib.foldersNamed(text)
        if (folders.isNotEmpty()) item { Heading("Künstler") }
        items(folders, { "f" + it.id }) { FolderRow(it) }
        val (known, albums, songs) = found ?: return@LazyColumn
        // der eigene Ordner genügt; der Server kennt dazu, wer nur auf anderen Alben steht
        val artists = known.filter { a -> folders.none { it.name.equals(a.name, true) } }
        if (folders.isEmpty() && artists.isEmpty() && albums.isEmpty() && songs.isEmpty()) item { Hint("Nichts gefunden.") }
        if (folders.isEmpty() && artists.isNotEmpty()) item { Heading("Künstler") }
        items(artists, { "k" + it.id }) { a ->
            ListRow({ Nav.open(Page.ArtistPage(a)) }, height = 56.dp) {
                Icon(Icons.artist, C.dim)
                Column(Modifier.weight(1f).padding(horizontal = 12.dp)) {
                    Line(a.name, 16.sp)
                    if (a.albums > 0) Line(if (a.albums == 1) "1 Album" else "${a.albums} Alben", 13.sp, C.dim)
                }
                Icon(Icons.right, C.off, 18.dp)
            }
        }
        if (albums.isNotEmpty()) item { Heading("Alben") }
        items(albums, { "a" + it.id }) { a -> AlbumRow(Lib.albums[a.id] ?: a) { Nav.album(a.id) } }
        if (songs.isNotEmpty()) item { Heading("Titel") }
        items(songs, { "s" + it.id }) { s ->
            // Titel spielen im Album weiter, nicht in der Trefferliste
            SongRow(s, "", { Nav.rating = it }, "${s.artist} · ${s.album}") { playInAlbum(s) }
        }
    }
}

/** Alle Alben, auf denen der Künstler steht; die eigenen zuerst. */
@Composable
private fun ArtistView(artist: Artist) {
    var albums by remember { mutableStateOf<List<Album>?>(null) }
    LaunchedEffect(artist.id) {
        val found = try { Lib.ask { it.artist(artist.id) } } catch (e: Refused) { null }
        albums = (found ?: Lib.albums.values.filter { it.artist.equals(artist.name, true) })
            .sortedBy { !it.artist.equals(artist.name, true) }
    }
    LazyColumn(Modifier.fillMaxSize()) {
        val list = albums
        item { BackTitle(artist.name) { if (!list.isNullOrEmpty()) Chip("Neu bewerten", false) { Round.ask(artist.name, list) } } }
        if (list == null) item { Hint("Wird geladen …") }
        else if (list.isEmpty()) item { Hint("Keine Alben gefunden.") }
        else items(list, { it.id }) { a -> AlbumRow(Lib.albums[a.id] ?: a) { Nav.album(a.id) } }
    }
}

private fun playInAlbum(song: Song) {
    Lib.scope.launch {
        if (Lib.albums[song.albumId]?.songs.isNullOrEmpty()) Lib.loadAlbum(song.albumId)
        val songs = Lib.albums[song.albumId]?.songs.orEmpty()
        val at = songs.indexOfFirst { it.id == song.id }
        if (at >= 0) Play.start(songs, at) else Play.start(listOf(song))
    }
}

private const val DAY = 86_400_000L

@Composable
private fun Library() {
    LaunchedEffect(Unit) { if (Lib.top.isEmpty()) try { Lib.loadTop() } catch (e: Refused) { } }
    Column(Modifier.fillMaxSize()) {  // bleibt oben stehen
        Title("Bibliothek")
        Chips { listOf("Ordner", "Neue Musik", "Ohne Genre").forEachIndexed { n, name -> Chip(name, Nav.part == n) { Nav.part = n } } }
        when (Nav.part) {
            0 -> Folders()
            1 -> NewMusic()
            else -> Bare()
        }
    }
}

@Composable
private fun Folders() = Lettered(Lib.top.map { it.name }) { state ->
    LazyColumn(Modifier.fillMaxSize(), state) {
        items(Lib.top, { it.id }) { FolderRow(it) }
        if (Lib.top.isEmpty()) item { Hint(if (Lib.online) "Wird geladen …" else "Dafür braucht es einmal eine Verbindung.") }
    }
}

@Composable
private fun TagAlbum(album: Album) = Press(Icons.tag, "Genre und DJ-Tags für ${album.title}", C.dim, 22.dp) {
    if (album.songs.isNotEmpty()) Nav.tagging = album
    else Lib.scope.launch {
        Lib.loadAlbum(album.id)
        Nav.tagging = Lib.albums[album.id]?.takeIf { it.songs.isNotEmpty() }
    }
}

@Composable
private fun NewMusic() {
    var want by rememberSaveable { mutableStateOf(0) }
    val all = Lib.newIds.mapNotNull { Lib.albums[it] }.sortedWith(compareBy({ it.artist.lowercase() }, { it.title.lowercase() }))
    val filters = listOf<Pair<String, (Album) -> Boolean>>("Alle" to { true }, "Ohne Sterne" to { !it.done },
        "Ohne Genre" to { Lib.noGenre(it) > 0 },
        "Ohne DJ-Tag" to { a -> a.songs.any { Lists.text(it.id).isEmpty() } })
    val shown = all.filter(filters[want].second)
    Chips { filters.forEachIndexed { n, (name, test) -> Chip("$name ${all.count(test)}", want == n) { want = n } } }
    Lettered(shown.map { it.artist }) { state ->
        LazyColumn(Modifier.fillMaxSize(), state) {
            items(shown, { it.id }) { a -> AlbumRow(a, end = { TagAlbum(a) }) { Nav.album(a.id) } }
            if (shown.isEmpty()) item {
                Hint(when {
                    all.isNotEmpty() -> "Hier fehlt nichts mehr."
                    Lib.refreshing -> "Wird geladen …"
                    Lib.newFolder == null -> "Wähle in den Einstellungen den Ordner, in dem deine neue Musik liegt."
                    else -> "In „${Lib.newFolder?.name}“ liegt gerade nichts."
                })
            }
        }
    }
}

/** Alben der ganzen Sammlung ohne Genre. Der Server kann danach nicht suchen, deshalb einmal am Tag alles durchsehen. */
@Composable
private fun Bare() {
    LaunchedEffect(Unit) { if (System.currentTimeMillis() - Lib.bareAt > DAY) Lib.loadBare() }
    val shown = Lib.bare.map { Lib.albums[it.id]?.takeIf { a -> a.songs.isNotEmpty() } ?: it }
        .filter { it.songs.isEmpty() || Lib.noGenre(it) > 0 }
    Row(Modifier.fillMaxWidth().padding(16.dp, 6.dp, 8.dp, 6.dp), verticalAlignment = Alignment.CenterVertically) {
        Line(when {
            Lib.bareCount >= 0 -> "Sieht die Sammlung durch: ${Lib.bareCount} Alben …"
            Lib.bareAt == 0L -> if (Lib.online) "" else "Dafür braucht es einmal eine Verbindung."
            else -> "${shown.size} Alben ohne Genre"
        }, 14.sp, C.dim, modifier = Modifier.weight(1f))
        if (Lib.bareCount < 0) Chip("Neu durchsehen", false) { Lib.loadBare() }
    }
    Lettered(shown.map { it.artist }) { state ->
        LazyColumn(Modifier.fillMaxSize(), state) {
            items(shown, { it.id }) { a -> AlbumRow(a, progress = false, end = { TagAlbum(a) }) { Nav.album(a.id) } }
        }
    }
}

private fun letter(name: String): String {
    val c = java.text.Normalizer.normalize(name.trim(), java.text.Normalizer.Form.NFD).firstOrNull()?.uppercaseChar() ?: '#'
    return if (c in 'A'..'Z') "$c" else "#"
}

/** Buchstaben am rechten Rand: antippen oder daran entlangfahren springt in der Liste. */
@Composable
private fun Lettered(names: List<String>, list: @Composable (LazyListState) -> Unit) {
    val state = rememberLazyListState()
    val scope = rememberCoroutineScope()
    val first = remember(names) {
        LinkedHashMap<String, Int>().apply { names.forEachIndexed { n, name -> putIfAbsent(letter(name), n) } }.toList()
    }
    if (names.size < 30 || first.size < 4) return list(state)
    Row(Modifier.fillMaxSize()) {
        Box(Modifier.weight(1f)) { list(state) }
        Column(Modifier.fillMaxHeight().width(30.dp).padding(vertical = 8.dp).pointerInput(first) {
            awaitEachGesture {
                var at = -1
                fun jump(y: Float) {
                    val n = (y / size.height * first.size).toInt().coerceIn(first.indices)
                    if (n != at) scope.launch { state.scrollToItem(first[n].second) }
                    at = n
                }
                val down = awaitFirstDown()
                down.consume()
                jump(down.position.y)
                drag(down.id) { it.consume(); jump(it.position.y) }
            }
        }.semantics { contentDescription = "Buchstaben zum Springen" }) {
            for ((name, _) in first) Box(Modifier.weight(1f).fillMaxWidth(), Alignment.Center) { Line(name, 12.sp, C.accent, true) }
        }
    }
}

@Composable
private fun FolderRow(folder: Folder) = ListRow({ Nav.open(Page.FolderPage(folder)) }, height = 56.dp) {
    Icon(Icons.folder, C.dim)
    Line(folder.name, 16.sp, modifier = Modifier.weight(1f).padding(horizontal = 12.dp))
    Icon(Icons.right, C.off, 18.dp)
}

/** Ein Ordner. Liegen darin nur Titel, ist er selbst das Album. */
@Composable
private fun FolderView(folder: Folder) {
    LaunchedEffect(folder.id) { Lib.loadListing(folder.id) }
    val listing = Lib.listings[folder.id]
    if (listing != null && listing.folders.isEmpty() && listing.hasSongs) return AlbumView(folder.id)
    LazyColumn(Modifier.fillMaxSize()) {
        item { BackTitle(folder.name) { if (listing != null) Chip("Neu bewerten", false) { Round.ask(folder) } } }
        if (listing == null) item { Hint(if (Lib.online) "Wird geladen …" else "Dieser Ordner war noch nie offen, dafür braucht es eine Verbindung.") }
        if (listing?.hasSongs == true) item {
            ListRow({ Nav.album(folder.id) }) { Line("Titel direkt in diesem Ordner", 16.sp) }
        }
        items(listing?.folders ?: emptyList(), { it.id }) { child ->
            LaunchedEffect(child.id) { if (child.id !in Lib.albums) Lib.loadAlbum(child.id) }
            val album = Lib.albums[child.id]
            if (album == null || album.songs.isEmpty()) FolderRow(child) else AlbumRow(album) { Nav.album(child.id) }
        }
    }
}

@Composable
private fun Hearts() {
    LaunchedEffect(Unit) { try { Lib.loadHearts() } catch (e: Refused) { } }
    LazyColumn(Modifier.fillMaxSize()) {
        item { Title("Gemerkt") }
        if (Lib.hearts.isEmpty()) item { Hint("Noch keine Alben. Das Herz auf der Albumseite legt sie hier ab.") }
        items(Lib.hearts, { it.id }) { AlbumRow(it, progress = false) { Nav.album(it.id) } }
    }
}

@Composable
private fun AlbumView(id: String) {
    var gone by remember { mutableStateOf(false) }
    LaunchedEffect(id) { gone = !Lib.loadAlbum(id) }
    val album = Lib.albums[id]
    if (album == null || album.songs.isEmpty()) return Column {
        BackTitle(album?.title ?: "")
        Hint(when {
            gone -> "Dieses Album gibt es am Server nicht mehr. Vielleicht wurde der Ordner verschoben."
            Lib.online -> "Wird geladen …"
            else -> "Dieses Album war noch nie offen, dafür braucht es eine Verbindung."
        })
    }
    val mine = Play.song?.albumId == id
    val discs = album.songs.any { it.disc > 1 }
    LazyColumn(Modifier.fillMaxSize()) {
        item {
            BackTitle("") {
                val again = Round.album(id)
                Chip(if (again == null) "Neu bewerten" else "Wird neu bewertet", again != null) {
                    if (again == null) Round.ask(album)
                    else Round.askLeave(album.title, again.tracks.mapTo(HashSet()) { it.song.id })
                }
            }
        }
        item {
            Row(Modifier.padding(horizontal = 16.dp), verticalAlignment = Alignment.Bottom) {
                Cover(album.cover, 148.dp)
                Column(Modifier.padding(start = 14.dp)) {
                    Line(album.title, 21.sp, bold = true, lines = 4)
                    Line(album.artist, 15.sp, lines = 2)
                    Line("${album.songs.size} Titel · ${(album.seconds + 30) / 60} Min.", 13.sp, C.dim)
                    Line(if (album.rated == 0 && Round.album(id) == null) "Noch nicht bewertet" else ratedText(album), 13.sp, C.dim)
                    val genre = Lib.genreOf(album)
                    if (genre.isNotEmpty()) Line(genre, 16.sp, C.accent, true, 2)
                }
            }
        }
        item {
            Row(Modifier.fillMaxWidth().padding(16.dp, 12.dp, 8.dp, 12.dp), Arrangement.spacedBy(6.dp),
                Alignment.CenterVertically) {
                PlayButton(mine && Play.playing, 58.dp) {
                    if (mine) Play.toggle() else Play.start(album.songs)
                }
                Press(Icons.shuffle, "Zufällig abspielen", if (mine && Play.shuffle) C.accent else C.fg) {
                    if (mine) Play.shuffle(!Play.shuffle) else Play.start(album.songs, shuffled = true)
                }
                Press(if (album.hearted) Icons.hearted else Icons.heart,
                    if (album.hearted) "Herz entfernen" else "Album merken", if (album.hearted) C.heart else C.fg) {
                    Lib.heart(album, !album.hearted)
                }
                Spacer(Modifier.weight(1f))
                Press(Icons.tag, "Genre und DJ-Tags für das ganze Album") { Nav.tagging = album }
                val pinned = id in Lib.pinned
                Press(Icons.load, if (pinned) "Nicht mehr auf dem Handy behalten" else "Auf dem Handy behalten",
                    if (pinned || Lib.offline(album)) C.accent else C.fg) { Lib.pin(album, !pinned) }
            }
        }
        val here = album.songs.count { it.id in Lib.files }
        if (id in Lib.pinned || here > 0) item {
            Line(when {
                here == album.songs.size -> "Liegt auf dem Handy"
                Offline.loading -> "$here von ${album.songs.size} auf dem Handy, wird geladen"
                else -> "$here von ${album.songs.size} auf dem Handy, der Rest kommt im WLAN"
            } + if (id in Lib.pinned || album.done) "" else ", bis es bewertet ist", 13.sp, C.dim, lines = 2,
                modifier = Modifier.padding(16.dp, 0.dp, 16.dp, 8.dp))
        }
        itemsIndexed(album.songs, { _, s -> s.id }) { n, song ->
            if (discs && (n == 0 || album.songs[n - 1].disc != song.disc)) Heading("CD ${song.disc}")
            SongRow(song, "${if (song.track > 0) song.track else n + 1}", { Nav.rating = it },
                time(song.duration.toLong()) + if (song.artist != album.artist) " · ${song.artist}" else "") {
                Play.start(album.songs, n)
            }
        }
    }
}

@Composable
private fun MiniPlayer() {
    val song = Play.song ?: return
    Column(Modifier.fillMaxWidth().background(C.bar).clickable(onClickLabel = "Player öffnen") { Nav.player = true }) {
        Bar(if (Play.duration > 0) Play.position / Play.duration.toFloat() else 0f, C.accent)
        Row(Modifier.padding(12.dp, 6.dp), verticalAlignment = Alignment.CenterVertically) {
            Cover(song.cover, 46.dp)
            Column(Modifier.weight(1f).padding(horizontal = 12.dp)) {
                Line(song.title, 15.sp, bold = true)
                Line(if (Play.broken) "Lässt sich nicht abspielen" else if (Play.failed) "Wartet auf Verbindung" else
                    listOf(song.artist, Genres.shown(Lib.genreOf(song))).filter { it.isNotEmpty() }.joinToString(" · "), 13.sp, C.dim)
            }
            Press(if (Play.playing) Icons.pause else Icons.play, if (Play.playing) "Pause" else "Abspielen") { Play.toggle() }
            Press(Icons.next, "Nächster Titel") { Play.next() }
        }
    }
}

@Composable
private fun FullPlayer() {
    val song = Play.song ?: return
    var drag by remember { mutableStateOf<Float?>(null) }
    val oneAlbum = Play.songs.all { it.albumId == song.albumId }
    LazyColumn(Modifier.fillMaxSize().background(C.bg).clickable(remember { androidx.compose.foundation.interaction.MutableInteractionSource() }, null) { }
        .systemBarsPadding()) {
        item {
            Row(Modifier.fillMaxWidth().padding(4.dp), verticalAlignment = Alignment.CenterVertically) {
                Press(Icons.down, "Schließen") { Nav.player = false }
                Box(Modifier.weight(1f), Alignment.Center) { Line("Titel ${Play.index + 1} von ${Play.songs.size}", 14.sp) }
                Press(Icons.dj, "DJ-Tags und Mix") { Nav.dj = song }
            }
        }
        item {
            Box(Modifier.fillMaxWidth().padding(horizontal = 44.dp), Alignment.Center) {
                Cover(song.cover, null, Modifier.widthIn(max = 360.dp).fillMaxWidth().aspectRatio(1f))
            }
        }
        item {
            Column(Modifier.padding(horizontal = 20.dp)) {
                Line(song.title, 22.sp, bold = true, lines = 2, modifier = Modifier.padding(top = 18.dp))
                Named("Künstler", song.artist, C.fg, Modifier.padding(top = 8.dp, bottom = 3.dp))
                Named("Album", Lib.albums[song.albumId]?.title ?: song.album, C.accent,
                    Modifier.clickable { Nav.album(song.albumId) }.padding(top = 3.dp, bottom = 8.dp))
                TagRow(song)
                Slider(drag ?: if (Play.duration > 0) (Play.position / Play.duration.toFloat()).coerceIn(0f, 1f) else 0f,
                    { drag = it }, onValueChangeFinished = {
                        drag?.let { Play.seek((it * Play.duration).toLong()) }
                        drag = null
                    })
                Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) {
                    Line(time((drag?.let { (it * Play.duration).toLong() } ?: Play.position) / 1000), 13.sp, C.dim)
                    if (Play.failed) Line(if (Play.broken) "Lässt sich nicht abspielen" else "Wartet auf Verbindung", 13.sp, C.heart)
                    Line(time(Play.duration / 1000), 13.sp, C.dim)
                }
                Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), Arrangement.SpaceBetween, Alignment.CenterVertically) {
                    Press(Icons.shuffle, "Zufällige Reihenfolge", if (Play.shuffle) C.accent else C.fg) { Play.shuffle(!Play.shuffle) }
                    Press(Icons.previous, "Vorheriger Titel", size = 30.dp, area = 56.dp) { Play.previous() }
                    PlayButton(Play.playing, 68.dp) { Play.toggle() }
                    Press(Icons.next, "Nächster Titel", size = 30.dp, area = 56.dp) { Play.next() }
                    Box(Modifier.padding(24.dp)) { if (Play.loading) CircularProgressIndicator(Modifier.align(Alignment.Center), C.accent) }
                }
                key(song.id) { BigStars(song) }
            }
        }
        item { Heading(if (oneAlbum) "Dieses Album" else "Diese Liste") }
        itemsIndexed(Play.songs) { n, s ->
            SongRow(s, "${if (oneAlbum && s.track > 0) s.track else n + 1}", { Nav.rating = it },
                if (oneAlbum) time(s.duration.toLong()) else s.artist) { Play.jump(n) }
        }
        item { Hint("Danach ist Schluss.") }
    }
}

/** „Album  Nullträger“: so ist auf den ersten Blick klar, was was ist. */
@Composable
private fun Named(what: String, name: String, color: androidx.compose.ui.graphics.Color, modifier: Modifier) =
    Row(modifier.fillMaxWidth()) {
        Line(what, 14.sp, C.dim, modifier = Modifier.width(72.dp).alignByBaseline())
        Line(name, 16.sp, color, lines = 2, modifier = Modifier.weight(1f).alignByBaseline())
    }

/** Links das Genre, rechts die DJ-Tags; jedes öffnet nur sein eigenes Fenster. */
@Composable
private fun TagRow(song: Song) = Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(10.dp), Alignment.CenterVertically) {
    val genre = Genres.shown(Lib.genreOf(song))
    val dj = Lists.text(song.id)
    Row(Modifier.weight(1f).clip(RoundedCornerShape(8.dp)).clickable(role = Role.Button) { Nav.rating = null; Nav.genre = song }
        .padding(vertical = 8.dp), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
        Icon(Icons.tag, C.dim, 18.dp)
        Line(genre.ifEmpty { "Genre setzen" }, 18.sp, if (genre.isEmpty()) C.dim else C.fg, genre.isNotEmpty(), 2)
    }
    Row(Modifier.widthIn(max = 170.dp).clip(RoundedCornerShape(20.dp)).background(if (dj.isEmpty()) C.bar else C.accent)
        .clickable(onClickLabel = "DJ-Tags setzen", role = Role.Button) { Nav.rating = null; Nav.dj = song }.padding(14.dp, 9.dp),
        Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
        val color = if (dj.isEmpty()) C.fg else C.on
        Icon(Icons.dj, color, 18.dp)
        Line(dj.ifEmpty { "DJ" }, 15.sp, color, true, 2)
    }
}

/** DJ-Tags ohne Umweg über die Genres, für den Titel oder gleich für sein ganzes Album. */
@Composable
private fun DjSheet(song: Song) = TagSheet({ Nav.dj = null }) {
    var whole by remember { mutableStateOf(false) }
    LaunchedEffect(song.albumId) { if (Lib.albums[song.albumId]?.songs.isNullOrEmpty()) Lib.loadAlbum(song.albumId) }
    val album = Lib.albums[song.albumId]?.takeIf { it.songs.size > 1 }
    val all = whole && album != null
    Line(if (all) album!!.title else song.title, 19.sp, bold = true, lines = 2)
    Line(if (all) "Gilt für alle ${album!!.songs.size} Titel" else song.artist, 14.sp, C.dim)
    if (album != null) Row(Modifier.padding(top = 12.dp), Arrangement.spacedBy(8.dp)) {
        Chip("Nur dieser Titel", !whole) { whole = false }
        Chip("Ganzes Album", whole) { whole = true }
    }
    DjChoices(if (all) album!!.songs else listOf(song))
}

/** „Fertig“ bleibt unten stehen, der Rest lässt sich verschieben. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun TagSheet(done: () -> Unit, content: @Composable ColumnScope.() -> Unit) =
    ModalBottomSheet(done, sheetState = rememberModalBottomSheetState(true), containerColor = C.side) {
        Column(Modifier.padding(horizontal = 18.dp).imePadding()) {
            Column(Modifier.weight(1f, false).verticalScroll(rememberScrollState()).padding(bottom = 10.dp), content = content)
            Wide("Fertig") { done() }
            Spacer(Modifier.padding(5.dp))
        }
    }

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun Sheets() {
    Nav.rating?.let { song ->
        TagSheet({ Nav.rating = null }) {
            Line(song.title, 19.sp, bold = true, lines = 2)
            Line(song.artist, 14.sp, C.dim)
            Spacer(Modifier.padding(6.dp))
            BigStars(song)
            Spacer(Modifier.padding(4.dp))
            TagRow(song)
        }
    }
    Nav.genre?.let { song ->
        TagSheet({ Nav.genre = null }) {
            Line("Genre für „${song.title}“", 16.sp, C.dim, lines = 2)
            GenreChoices(listOf(song))
        }
    }
    Nav.dj?.let { DjSheet(it) }
    Nav.tagging?.let { album ->
        TagSheet({ Nav.tagging = null }) {
            var dj by remember { mutableStateOf(false) }
            Line(album.title, 19.sp, bold = true, lines = 2)
            Line("Gilt für alle ${album.songs.size} Titel", 14.sp, C.dim)
            Row(Modifier.padding(top = 12.dp), Arrangement.spacedBy(8.dp)) {
                Chip("Genre", !dj) { dj = false }
                Chip("DJ-Tags", dj) { dj = true }
            }
            if (dj) DjChoices(album.songs) else GenreChoices(album.songs)
        }
    }
    Nav.naming?.let { naming ->
        ModalBottomSheet({ Nav.naming = null }, sheetState = rememberModalBottomSheetState(true), containerColor = C.side) {
            NameMix(naming) { Nav.naming = null }
        }
    }
    RoundSheets()
    val done = Lib.justDone
    if (done != null && Nav.rating == null) ModalBottomSheet({ Lib.justDone = null }, containerColor = C.side) {
        Column(Modifier.padding(18.dp, 0.dp, 18.dp, 18.dp)) {
            Line("„${done.title}“ ist fertig bewertet", 19.sp, bold = true, lines = 3)
            Line("Im Schnitt ${"%.1f".format(java.util.Locale.GERMAN, done.songs.map { it.stars }.average())} Sterne. Soll es ein Lieblingsalbum werden?",
                16.sp, lines = 3, modifier = Modifier.padding(vertical = 8.dp))
            Wide("Ja, Herz geben") { Lib.heart(done, true); Lib.justDone = null }
            Wide("Nein", false) { Lib.justDone = null }
        }
    }
}

@Composable
private fun SignIn() {
    var server by rememberSaveable { mutableStateOf(Lib.login?.server ?: "") }
    var user by rememberSaveable { mutableStateOf(Lib.login?.user ?: "") }
    var password by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf(Lib.problem) }
    val scope = rememberCoroutineScope()
    Column(Modifier.fillMaxSize().background(C.bg).systemBarsPadding().imePadding().verticalScroll(rememberScrollState())
        .padding(20.dp)) {
        Line("SePlayer", 28.sp, bold = true)
        Line("Verbinde die App mit deinem Musikserver. Es sind dieselben Angaben wie im SePlayer am PC und in Tempus.",
            15.sp, C.dim, lines = 5, modifier = Modifier.padding(vertical = 10.dp))
        val wide = Modifier.fillMaxWidth().padding(vertical = 5.dp)
        OutlinedTextField(server, { server = it }, wide, label = { Text("Adresse des Servers") }, singleLine = true,
            placeholder = { Text("http://…") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri))
        OutlinedTextField(user, { user = it }, wide, label = { Text("Benutzer") }, singleLine = true)
        OutlinedTextField(password, { password = it }, wide, label = { Text("Passwort") }, singleLine = true,
            visualTransformation = PasswordVisualTransformation(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password))
        if (error.isNotEmpty()) Line(error, 15.sp, C.heart, lines = 4, modifier = Modifier.padding(vertical = 6.dp))
        Wide(if (busy) "Verbindet …" else "Verbinden", enabled = !busy && server.isNotBlank() && user.isNotBlank()) {
            busy = true
            scope.launch {
                error = try {
                    Lib.signIn(Login.make(server, user, password))
                    Lib.refresh()
                    ""
                } catch (e: Refused) {
                    if (e.code == 40) "Benutzer oder Passwort stimmt nicht." else "Der Server lehnt ab: ${e.message}"
                } catch (e: IOException) {
                    "Der Server ist nicht zu erreichen. Stimmt die Adresse, und ist das VPN an?"
                } catch (e: IllegalArgumentException) {
                    "Diese Adresse ist nicht vollständig."
                }
                busy = false
            }
        }
        if (Lib.login != null) Wide("Abbrechen", false) { Lib.problem = "" }
        Line("Das Passwort wird nicht gespeichert, nur ein daraus berechneter Schlüssel.", 13.sp, C.dim, lines = 3,
            modifier = Modifier.padding(top = 8.dp))
    }
}

@Composable
private fun SettingsView() {
    var choosing by remember { mutableStateOf(false) }
    LazyColumn(Modifier.fillMaxSize()) {
        item { BackTitle("Einstellungen") }
        item { Heading("Neue Musik") }
        item {
            ListRow({ choosing = !choosing }) {
                Column(Modifier.weight(1f)) {
                    Line("Ordner für neue Musik", 16.sp)
                    Line(Lib.newFolder?.name ?: "Noch keiner gewählt", 14.sp, C.dim)
                }
                Icon(if (choosing) Icons.down else Icons.right, C.dim, 18.dp)
            }
        }
        if (choosing) items(Lib.top, { it.id }) { f ->
            ListRow({ Lib.chooseNew(f); choosing = false }, f == Lib.newFolder, 48.dp) {
                Line(f.name, modifier = Modifier.padding(start = 16.dp))
            }
        }
        item { Heading("Wiedergabe") }
        item {
            ListRow({ setLoudness(!Lib.sameLoudness) }) {
                Column(Modifier.weight(1f).padding(end = 12.dp)) {
                    Line("Alle Titel gleich laut", 16.sp)
                    Line("Laute Titel werden leiser. An deinen Dateien ändert sich nichts.", 14.sp, C.dim, lines = 3)
                }
                Switch(Lib.sameLoudness, ::setLoudness)
            }
        }
        item { Heading("Auf dem Handy") }
        item {
            ListRow({ setAuto(!Lib.autoOffline) }) {
                Column(Modifier.weight(1f).padding(end = 12.dp)) {
                    Line("Neues automatisch laden", 16.sp)
                    Line("Nur im WLAN. Fertig bewertete Alben verschwinden wieder vom Handy.", 14.sp, C.dim, lines = 3)
                }
                Switch(Lib.autoOffline, ::setAuto)
            }
        }
        if (Lib.autoOffline) item {
            Row(Modifier.padding(16.dp, 6.dp), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
                Line("Höchstens", modifier = Modifier.weight(1f))
                for (gb in listOf(2, 5, 10, 20)) Box(Modifier.clip(RoundedCornerShape(20.dp))
                    .background(if (Lib.limitGb == gb) C.accent else C.bar)
                    .clickable { Lib.limitGb = gb; Lib.saveSettings(); again() }.padding(12.dp, 9.dp)) {
                    Line("$gb GB", 14.sp, if (Lib.limitGb == gb) C.on else C.fg)
                }
            }
        }
        item {
            val bytes = remember(Lib.files.size) { Lib.music.listFiles().orEmpty().sumOf { it.length() } }
            Hint("${Lib.files.size} Titel auf dem Handy, ${"%.1f".format(java.util.Locale.GERMAN, bytes / 1e9)} GB." +
                if (Offline.loading) " Lädt gerade." else "")
        }
        item { Heading("Server") }
        item {
            val open = Lib.ops.count { it.kind != "queue" }
            Hint(listOfNotNull("Angemeldet als ${Lib.login?.user}.",
                if (Lib.online) "Verbunden." else "Gerade nicht zu erreichen.",
                if (open > 0) "Änderungen, die noch übertragen werden: $open." else null,
                if (Lib.listens.isNotEmpty()) "Gehörte Titel, die noch gemeldet werden: ${Lib.listens.size}." else null,
            ).joinToString("\n"))
        }
        item {
            Box(Modifier.padding(16.dp, 0.dp, 16.dp, 24.dp)) {
                Wide("Anmeldung ändern", false) { Lib.problem = " " }
            }
        }
    }
}

private fun setLoudness(on: Boolean) {
    Lib.sameLoudness = on
    Lib.saveSettings()
    Lib.onLoudness()
}

private fun setAuto(on: Boolean) {
    Lib.autoOffline = on
    Lib.saveSettings()
    again()
}

private fun again() {
    Lib.scope.launch { Offline.tidy() }
    Offline.start(Lib.context)
}
