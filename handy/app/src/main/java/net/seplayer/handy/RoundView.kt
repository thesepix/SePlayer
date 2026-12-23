package net.seplayer.handy

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.util.Locale

private val GOOD = Color(0xFF3DA35D)

private fun dayText(day: String) = day.split("-").reversed().joinToString(".")

private fun starText(n: Int) = when (n) { 0 -> "ohne Sterne"; 1 -> "1 Stern"; else -> "$n Sterne" }

/** „6 von 10 neu bewertet“ */
fun againText(a: AgainAlbum) = when {
    a.day.isNotEmpty() -> "Neu bewertet am ${dayText(a.day)}"
    a.done == 0 -> "Neu bewerten, ${a.tracks.size} Titel"
    else -> "${a.done} von ${a.tracks.size} neu bewertet"
}

/** Unter den großen Sternen. */
@Composable
fun OldStars(song: Song) {
    val again = Round.tracks[song.id] ?: return
    Line(if (again.done.isEmpty()) "Die früheren Sterne siehst du danach" else "Früher ${starText(again.old)}",
        14.sp, C.dim, lines = 2, modifier = Modifier.padding(vertical = 4.dp))
}

@Composable
fun RoundCard() {
    if (Round.tracks.isEmpty()) return
    val albums = Round.albums()
    val done = albums.count { it.day.isNotEmpty() }
    val begun = albums.count { it.done > 0 && it.day.isEmpty() }
    Column(Modifier.padding(16.dp, 6.dp).fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(C.side)
        .clickable { Nav.open(Page.RoundPage) }.padding(14.dp)) {
        Line("Neu bewerten", 17.sp, bold = true)
        Line("$done von ${albums.size} Alben fertig" + if (begun > 0) ", $begun angefangen" else "", 14.sp, C.dim)
        Bar(done / albums.size.toFloat(), GOOD, Modifier.padding(top = 8.dp))
    }
}

@Composable
fun RoundView() = LazyColumn(Modifier.fillMaxSize()) {
    val albums = Round.albums()
    item {
        BackTitle("Neu bewerten") {
            if (albums.isNotEmpty()) Chip("Runde beenden", false) { Round.askLeave("", Round.tracks.keys.toSet()) }
        }
    }
    if (albums.isEmpty()) item {
        Hint("Hier kannst du alte Alben noch einmal hören und bewerten, ohne die früheren Sterne zu sehen. Öffne dafür einen " +
            "Künstler oder ein Album und tippe auf „Neu bewerten“.")
    }
    val (done, open) = albums.partition { it.day.isNotEmpty() }
    val (begun, todo) = open.partition { it.done > 0 }
    for ((title, part) in listOf("Angefangen" to begun, "Noch nicht gehört" to todo,
        "Fertig" to done.sortedByDescending { it.day })) {
        if (part.isEmpty()) continue
        item(title) { Heading("$title (${part.size})") }
        items(part, { it.id }) { a ->
            ListRow({ Nav.album(a.id) }) {
                Cover(Lib.albums[a.id]?.cover ?: a.song.cover, 56.dp)
                Column(Modifier.padding(horizontal = 12.dp).weight(1f)) {
                    Line(Lib.albums[a.id]?.title ?: a.song.album, 16.sp, bold = true)
                    Line(Lib.albums[a.id]?.artist ?: a.song.artist, 14.sp, C.dim)
                    if (a.done > 0) Line(againText(a), 13.sp)
                    if (a.done > 0 && a.day.isEmpty()) {
                        Bar(a.done / a.tracks.size.toFloat(), C.star, Modifier.padding(top = 5.dp))
                    }
                }
                if (a.day.isNotEmpty()) Icon(Icons.check, GOOD)
            }
        }
    }
    item { Spacer(Modifier.padding(8.dp)) }
}

private fun average(stars: List<Int>) =
    stars.filter { it > 0 }.let { if (it.isEmpty()) "ohne Sterne" else "%.1f".format(Locale.GERMAN, it.average()) }

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun Sheet(close: () -> Unit, content: @Composable () -> Unit) =
    ModalBottomSheet(close, sheetState = rememberModalBottomSheetState(true), containerColor = C.side) {
        Column(Modifier.padding(18.dp, 0.dp, 18.dp, 18.dp)) { content() }
    }

@Composable
private fun Say(text: String) = Line(text, 16.sp, lines = 6, modifier = Modifier.padding(vertical = 8.dp))

@Composable
fun RoundSheets() {
    Round.asking?.let { ask ->
        val close = { Round.asking = null }
        Sheet(close) {
            val albums = ask.albums
            when {
                ask.ids != null -> {
                    Line(if (ask.name.isEmpty()) "Runde beenden?" else "„${ask.name}“ nicht mehr neu bewerten?", 19.sp, bold = true, lines = 3)
                    Say("Neue Sterne bleiben. Alle übrigen Titel zeigen wieder ihre alten.")
                    Wide(if (ask.name.isEmpty()) "Beenden" else "Herausnehmen") { Round.leave(ask.ids); close() }
                }
                albums == null -> {
                    Line("„${ask.name}“ neu bewerten", 19.sp, bold = true, lines = 3)
                    Say("Sucht die Alben zusammen …")
                }
                albums.isEmpty() -> {
                    Line("Das ging nicht", 19.sp, bold = true)
                    Say("Um alle Alben zu finden, braucht die App eine Verbindung zum Server.")
                }
                else -> {
                    val songs = albums.flatMap { it.songs }
                    val new = songs.count { it.id !in Round.tracks }
                    Line("„${ask.name}“ neu bewerten?", 19.sp, bold = true, lines = 3)
                    Say("${songs.size} Titel" + (if (albums.size > 1) " auf ${albums.size} Alben" else "") +
                        (if (new < songs.size) ", ${songs.size - new} davon sind schon dabei" else "") +
                        ". Die alten Sterne werden ausgeblendet, bis du neue gibst. Gelöscht wird nichts." +
                        if (ask.failed) " Nicht alle Alben ließen sich laden, die übrigen fehlen." else "")
                    Wide("Neu bewerten", enabled = new > 0) { Round.start(albums); close() }
                }
            }
            Wide("Abbrechen", false, onClick = close)
        }
    }
    val done = Round.finished
    if (done != null && Nav.rating == null) Sheet({ Round.finished = null }) {
        Line("„${Lib.albums[done.id]?.title ?: done.song.album}“ ist fertig neu bewertet", 19.sp, bold = true, lines = 3)
        val open = Round.albums().count { it.day.isEmpty() }
        Say("Im Schnitt jetzt ${average(done.tracks.map { Lib.starsOf(it.song) })}, früher ${average(done.tracks.map { it.old })}. " +
            when (open) { 0 -> "Damit ist die ganze Runde durch."; 1 -> "Ein Album ist noch offen."; else -> "$open Alben sind noch offen." })
        Wide("Zur Liste") { Round.finished = null; Nav.open(Page.RoundPage) }
        Wide("Schließen", false) { Round.finished = null }
    }
}
