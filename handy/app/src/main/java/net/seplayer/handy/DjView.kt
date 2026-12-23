package net.seplayer.handy

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.scrollBy
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.zIndex

private const val MIX = "Mix-Plan"
private const val SWITCH_ON = "Die DJ-Tags kommen vom PC: dort im SePlayer die DJ-Seite öffnen, „Am Handy …“ anklicken und " +
    "die Tags auswählen. Danach stehen sie hier."

@Composable
fun Chip(text: String, on: Boolean, onHold: (() -> Unit)? = null, onClick: () -> Unit) =
    Box(Modifier.clip(CircleShape).background(if (on) C.accent else C.bar)
        .combinedClickable(role = Role.Button, onLongClick = onHold, onClick = onClick)
        .semantics { selected = on }.heightIn(min = 40.dp).padding(16.dp, 0.dp), Alignment.Center) {
        Line(text, 15.sp, if (on) C.on else C.fg)
    }

@Composable
fun Chips(content: @Composable () -> Unit) =
    Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(16.dp, 5.dp),
        Arrangement.spacedBy(8.dp)) { content() }

private fun length(seconds: Long) = (seconds + 30).let {
    if (it < 3600) "${it / 60} Min." else "${it / 3600} Std. ${it / 60 % 60} Min."
}

@Composable
fun DjTab() {
    LaunchedEffect(Unit) { try { Lists.load() } catch (e: Refused) { } }
    var chosen by rememberSaveable { mutableStateOf("") }
    val group = chosen.takeIf { it == MIX || it in Lists.groups } ?: Lists.groups.firstOrNull() ?: MIX
    val head: @Composable () -> Unit = {
        Line("DJ", 26.sp, bold = true, modifier = Modifier.padding(16.dp, 14.dp, 16.dp, 6.dp))
        Chips {
            for (g in Lists.groups) Chip(g, g == group) { chosen = g }
            Chip(MIX + (Lists.mix?.songs?.size?.let { " ($it)" } ?: ""), group == MIX) { chosen = MIX }
        }
    }
    if (group == MIX) MixView(head) else TagView(group, head)
}

@Composable
private fun TagView(group: String, head: @Composable () -> Unit) {
    var sub by rememberSaveable { mutableStateOf("") }
    var filter by rememberSaveable { mutableStateOf("") }
    val tags = Lists.tags.filter { it.group == group }
    val tag = tags.find { it.sub == sub } ?: tags.first()
    val songs = Lists.songs(tag)
    val shown = remember(songs, filter) {
        val want = filter.lowercase().split(" ").filter { it.isNotEmpty() }
        if (want.isEmpty()) songs else songs.filter { s -> "${s.artist} ${s.title} ${s.album}".lowercase().let { low -> want.all { it in low } } }
    }
    LazyColumn(Modifier.fillMaxSize().imePadding()) {
        item {
            head()
            Chips { for (t in tags) Chip(t.sub.ifEmpty { "Alle" }, t == tag) { sub = t.sub } }
        }
        item { Head(shown, "${shown.size} Titel · ${length(shown.sumOf { it.duration.toLong() })}") }
        if (songs.size > 12) item {
            OutlinedTextField(filter, { filter = it }, Modifier.fillMaxWidth().padding(16.dp, 0.dp, 16.dp, 8.dp),
                singleLine = true, placeholder = { Text("In dieser Liste suchen") })
        }
        if (shown.isEmpty()) item {
            Hint(if (filter.isNotBlank()) "Nichts gefunden." else "Noch kein Titel. Tippe bei einem Titel rechts auf die Sterne, dort stehen auch die DJ-Tags.")
        }
        itemsIndexed(shown, { _, s -> s.id }) { n, song ->
            SongRow(song, "", { Nav.rating = it }, song.artist, Lists.text(song.id).removePrefix(group).trim(),
                { MixButton(song) }) { Play.start(shown, n) }
        }
        item { Hint("Änderungen landen in den Musikdateien, sobald SePlayer am PC läuft.") }
    }
}

@Composable
private fun Head(songs: List<Song>, text: String, end: @Composable () -> Unit = {}) =
    Row(Modifier.fillMaxWidth().padding(16.dp, 8.dp, 8.dp, 8.dp), Arrangement.spacedBy(6.dp), Alignment.CenterVertically) {
        val mine = Play.songs.isNotEmpty() && Play.songs.size == songs.size && Play.songs[0].id == songs[0].id
        PlayButton(mine && Play.playing, 52.dp) {
            if (mine) Play.toggle() else if (songs.isNotEmpty()) Play.start(songs)
        }
        Press(Icons.shuffle, "Zufällig abspielen", if (mine && Play.shuffle) C.accent else C.fg) {
            if (mine) Play.shuffle(!Play.shuffle) else if (songs.isNotEmpty()) Play.start(songs, shuffled = true)
        }
        Line(text, 14.sp, C.dim, lines = 2, modifier = Modifier.weight(1f))
        end()
    }

@Composable
private fun MixButton(song: Song) {
    val mix = Lists.mix
    val there = mix != null && song.id in mix.ids
    Press(if (there) Icons.check else Icons.plus, if (there) "Aus dem Mix nehmen" else "In den Mix",
        if (there) C.accent else C.dim, 22.dp, 44.dp) {
        if (mix == null) Nav.naming = Naming(song) else Lists.member(mix.id, song, !there)
    }
}

/** Reihenfolge während des Ziehens. */
private class Sorter(val list: LazyListState) {
    var songs by mutableStateOf<List<Song>>(emptyList())
    var held by mutableStateOf<String?>(null)
    var offset by mutableStateOf(0f)
    private var expected = -1  // bis die Liste den letzten Tausch gezeichnet hat, gelten ihre Maße nicht

    fun take(id: String) {
        offset = 0f
        expected = -1
        held = id
    }

    fun drag(by: Float) {
        offset += by
        val rows = list.layoutInfo.visibleItemsInfo
        val me = rows.find { it.key == held } ?: return
        if (expected >= 0 && me.index != expected) return
        expected = -1
        val middle = me.offset + offset + me.size / 2
        val over = rows.find { it.key != me.key && middle >= it.offset && middle < it.offset + it.size } ?: return
        val from = songs.indexOfFirst { it.id == me.key }
        val to = songs.indexOfFirst { it.id == over.key }
        if (from < 0 || to < 0) return
        // sonst hielte sich die Liste an der obersten Zeile fest und spränge mit ihr
        list.requestScrollToItem(list.firstVisibleItemIndex, list.firstVisibleItemScrollOffset)
        offset += me.offset - if (to > from) over.offset + over.size - me.size else over.offset
        expected = over.index
        songs = songs.toMutableList().apply { add(to, removeAt(from)) }
    }

    /** Am Rand weiterblättern. */
    suspend fun follow() {
        while (held != null) {
            withFrameNanos { }
            val area = list.layoutInfo
            val me = area.visibleItemsInfo.find { it.key == held } ?: continue
            val y0 = me.offset + offset
            val edge = me.size / 3
            val step = if (y0 < area.viewportStartOffset + edge) -16f
                else if (y0 + me.size > area.viewportEndOffset - edge) 16f else continue
            drag(list.scrollBy(step))
        }
    }
}

@Composable
private fun MixView(head: @Composable () -> Unit) {
    val mix = Lists.mix
    val state = rememberLazyListState()
    val sorter = remember { Sorter(state) }
    remember(mix?.id, mix?.songs) { if (sorter.held == null) sorter.songs = mix?.songs ?: emptyList() }
    LaunchedEffect(sorter.held) { sorter.follow() }
    var undo by remember(mix?.id) { mutableStateOf<Pair<Song, List<String>>?>(null) }
    LazyColumn(Modifier.fillMaxSize(), state) {
        item {
            head()
            Chips {
                for (m in Lists.mixes) Chip(m.name, m.id == mix?.id) { Lists.choose(m.id) }
                Chip("Neuer Mix", false) { Nav.naming = Naming(null) }
            }
        }
        if (Lists.groups.isEmpty()) item {
            Hint(if (Lists.asked) SWITCH_ON else if (Lib.online) "Wird geladen …" else "Dafür braucht es einmal eine Verbindung.")
        }
        if (mix == null) return@LazyColumn item { Hint("Noch kein Mix. Lege einen an und sammle Titel mit dem Plus.") }
        val here = mix.songs.count { it.id in Lib.files }
        val pinned = mix.id in Lists.pinned
        item {
            Head(mix.songs, "${mix.songs.size} Titel · ${length(mix.seconds)}") {
                if (mix.songs.isNotEmpty()) Press(Icons.load,
                    if (pinned) "Nicht mehr auf dem Handy behalten" else "Auf dem Handy behalten",
                    if (pinned) C.accent else C.fg) { Lists.pin(mix.id, !pinned) }
            }
            if (pinned) Line(when {
                here == mix.songs.size -> "Liegt auf dem Handy"
                Offline.loading -> "$here von ${mix.songs.size} auf dem Handy, wird geladen"
                else -> "$here von ${mix.songs.size} auf dem Handy, der Rest kommt im WLAN"
            }, 13.sp, C.dim, modifier = Modifier.padding(16.dp, 0.dp, 16.dp, 8.dp))
        }
        undo?.let { (song, order) ->
            item {
                ListRow({
                    Lists.member(mix.id, song, true)
                    Lists.reorder(mix.id, order)
                    undo = null
                }, true, 48.dp) {
                    Line("„${song.title}“ entfernt", 14.sp, modifier = Modifier.weight(1f))
                    Line("Rückgängig", 14.sp, C.accent, true)
                }
            }
        }
        if (mix.songs.isEmpty()) item { Hint("Noch leer. Das Plus in den DJ-Listen legt Titel hier hinein.") }
        itemsIndexed(sorter.songs, { _, s -> s.id }) { n, song ->
            val held = sorter.held == song.id
            Box(Modifier.zIndex(if (held) 1f else 0f).graphicsLayer { translationY = if (held) sorter.offset else 0f }
                .background(if (held) C.bar else C.bg)) {
                Row(Modifier.fillMaxWidth().clickable { Play.start(mix.songs, mix.songs.indexOfFirst { it.id == song.id }.coerceAtLeast(0)) }
                    .heightIn(min = 60.dp).padding(end = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(52.dp, 56.dp).pointerInput(song.id) {
                        fun drop() {
                            sorter.held = null
                            Lists.reorder(mix.id, sorter.songs.map { it.id })
                        }
                        detectDragGestures({ sorter.take(song.id) }, ::drop, ::drop) { change, by ->
                            change.consume()
                            sorter.drag(by.y)
                        }
                    }.semantics { contentDescription = "Verschieben: ${song.title}" }, Alignment.Center) { Icon(Icons.grip, C.dim) }
                    val current = Play.song?.id == song.id
                    Line("${n + 1}", color = if (current) C.accent else C.dim, modifier = Modifier.width(30.dp))
                    Column(Modifier.weight(1f)) {
                        Line(song.title, 16.sp, if (current) C.accent else if (Lib.online || song.id in Lib.files) C.fg else C.off, current)
                        Line("${time(song.duration.toLong())} · ${song.artist}", 13.sp, C.dim)
                    }
                    val stars = Lib.starsOf(song)
                    Row(Modifier.size(48.dp).clip(CircleShape).clickable(onClickLabel = "Bewerten und DJ-Tags") { Nav.rating = song }
                        .semantics(true) { contentDescription = "$stars von 5 Sternen, bewerten und DJ-Tags" },
                        Arrangement.Center, Alignment.CenterVertically) {
                        if (stars > 0) Line("$stars", 14.sp)
                        Icon(Icons.star, if (stars > 0) C.star else C.off, 17.dp)
                    }
                    Press(Icons.remove, "Aus dem Mix nehmen", C.dim, 20.dp, 44.dp) {
                        undo = song to mix.songs.map { it.id }
                        Lists.member(mix.id, song, false)
                    }
                }
            }
        }
        if (mix.songs.isNotEmpty()) item {
            Hint("Am Griff links ziehen, um umzusortieren. Am PC steht dieselbe Reihenfolge.")
        }
    }
}

/** DJ-Tags und Mix im Blatt eines Titels; für ein ganzes Album nur die Tags. */
@Composable
fun ColumnScope.DjChoices(songs: List<Song>) {
    if (Lists.groups.isEmpty()) {
        if (Lists.asked) Line(SWITCH_ON, 14.sp, C.dim, lines = 6, modifier = Modifier.padding(vertical = 8.dp))
        return
    }
    for (group in Lists.groups) {
        val tags = Lists.choices(group)
        if (tags.isEmpty()) continue
        Line("DJ $group", 18.sp, bold = true, modifier = Modifier.padding(top = 18.dp, bottom = 8.dp))
        Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()), Arrangement.spacedBy(8.dp)) {
            for (tag in tags) {
                val on = songs.all { Lists.has(tag, it.id) }
                Chip(tag.sub.ifEmpty { "Dabei" }, on) {
                    for (s in songs) if (Lists.has(tag, s.id) == on) Lists.set(s, tag, !on)
                }
            }
        }
    }
    val song = songs.singleOrNull() ?: return
    val mix = Lists.mix
    val there = mix != null && song.id in mix.ids
    Box(Modifier.padding(top = 12.dp)) {
        Wide(when {
            mix == null -> "Neuen Mix damit beginnen"
            there -> "Aus „${mix.name}“ nehmen"
            else -> "In „${mix.name}“ legen"
        }, false) { if (mix == null) Nav.naming = Naming(song) else Lists.member(mix.id, song, !there) }
    }
}

/** Ein neuer Mix soll einen Namen bekommen, mit `song` als erstem Titel. */
class Naming(val song: Song?)

@Composable
fun NameMix(naming: Naming, done: () -> Unit) {
    var name by rememberSaveable { mutableStateOf("") }
    var error by remember { mutableStateOf("") }
    Column(Modifier.padding(18.dp, 0.dp, 18.dp, 18.dp).imePadding()) {
        Line("Neuer Mix", 19.sp, bold = true)
        OutlinedTextField(name, { name = it; error = "" }, Modifier.fillMaxWidth().padding(vertical = 10.dp), singleLine = true,
            placeholder = { Text("Name, etwa Breakcore Rundown 24") })
        if (error.isNotEmpty()) Line(error, 14.sp, C.heart, lines = 3)
        Wide("Anlegen", enabled = name.isNotBlank()) {
            val id = Lists.create(name.trim())
            if (id == null) error = "Diesen Namen gibt es schon, oder er beginnt mit „DJ“. Der ist für die DJ-Tags reserviert."
            else {
                naming.song?.let { Lists.member(id, it, true) }
                done()
            }
        }
    }
}
