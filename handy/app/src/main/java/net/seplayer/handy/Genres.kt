package net.seplayer.handy

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Genres zum Antippen: ein Hauptgenre und höchstens eine Unterart, in der Datei „Braindance, Glitch“.
 * Dieselbe Liste wie am PC (seplayer/genres.py). */
object Genres {
    val main = linkedMapOf(
        "Breakcore" to listOf("Dancecore", "Oldschool", "Hardcore", "Drumandbass", "Drill and Bass", "Noise",
            "Harshnoise", "Jungle", "Speedcore", "Mashcore", "Raggacore", "Chiptune", "Soundscape", "Experimental",
            "Metal", "Industrial", "Acid"),
        "Braindance" to listOf("Glitch", "Acid", "Drill and Bass", "Melancholic", "Techno", "Noise", "Oldschool", "Electro",
            "Ambient", "Chiptune", "Downtempo", "Jungle", "Breakcore", "Acoustic", "Uplifting", "Dub", "Shoegaze"),
        "Drill and Bass" to listOf("Acid", "Glitch", "Melancholic", "Jungle", "Experimental"),
        "Hardcore" to listOf("Thunderdome", "Gabber", "Speedcore", "Terror", "Drumandbass", "Industrial",
            "Digital", "Experimental"),
        "Jungle" to listOf("Drumandbass", "Oldschool", "Breakbeat", "Liquid"),
        "Noise" to listOf("Harshnoise", "Ambient", "Abstract", "Industrial", "Soundscape", "Drone", "Electro"),
        "Ambient" to listOf("Soundscape", "Drone", "Abstract", "Noise"),
        "Techno" to listOf("Acid", "Electro", "Minimal", "Rave", "House", "Industrial"),
        "Micromusic" to listOf("Chiptune", "Chipbreak", "Lo-Fi", "Skweee"),
        "Hip-Hop" to listOf("Instrumental", "Trip-Hop", "Rap", "Deutsch"),
        "Soundtrack" to listOf("Game", "Film"),
        "Dub" to listOf("Reggae", "Dubstep"),
        "Rock" to listOf("Punk", "Metal", "Indie", "Grunge"),
        "Pop" to listOf("Austropop", "Folk"),
        "Jazz" to emptyList(),
        "Klassik" to listOf("Piano"),
    )
    private val junk = Regex("\\(?\\d+\\)?|other|genre|unknown|misc|none|null|-+|\\?+|default|<.*>", RegexOption.IGNORE_CASE)

    /** Nichtssagendes wie „Other“ fällt weg. */
    fun split(text: String) =
        text.split(',', ';', '/').map { it.trim() }.filter { it.isNotEmpty() && !junk.matches(it) }.distinct()

    fun shown(text: String) = split(text).joinToString(" · ")

    /** Nach dem Antippen; noch einmal dasselbe nimmt es wieder weg. */
    fun choose(now: List<String>, main: String, sub: String = "") = when {
        sub.isEmpty() -> if (now.firstOrNull() == main) "" else main
        now == listOf(main, sub) -> main
        else -> "$main, $sub"
    }
}

/** Auswahl für einen oder mehrere Titel. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun GenreChoices(songs: List<Song>) {
    val all = songs.map { Genres.split(Lib.genreOf(it)) }.distinct()
    val now = all.singleOrNull() ?: emptyList()
    val head = all.map { it.firstOrNull() }.distinct().singleOrNull()
    var typing by rememberSaveable { mutableStateOf<String?>(null) }
    val recent = remember { Lib.recentGenres }  // bleibt stehen, sonst rutscht beim Antippen alles weg
    fun set(text: String) = Lib.setGenre(songs, text)
    Column(Modifier.fillMaxWidth()) {
        Line(if (all.size > 1) "Genre: verschieden" else if (now.isEmpty()) "Genre: noch keines" else "Genre: ${now.joinToString(" · ")}",
            16.sp, if (now.isEmpty()) C.dim else C.accent, true, 2, Modifier.padding(top = 14.dp, bottom = 8.dp))
        val row = Modifier.fillMaxWidth()
        val gap = Arrangement.spacedBy(8.dp)
        if (recent.isNotEmpty()) {
            Line("Zuletzt", 13.sp, C.dim, modifier = Modifier.padding(bottom = 6.dp))
            FlowRow(row, gap, gap) {
                for (text in recent) {
                    val on = all.size == 1 && now == Genres.split(text)
                    Chip(Genres.shown(text), on) { if (!on) set(text) }
                }
            }
            Line("Hauptgenre", 13.sp, C.dim, modifier = Modifier.padding(top = 12.dp, bottom = 6.dp))
        }
        FlowRow(row, gap, gap) {
            if (head != null && head !in Genres.main) Chip(head, true) { set("") }  // steht so schon in den Dateien
            for (name in Genres.main.keys) Chip(name, name == head) { set(Genres.choose(if (name == head) listOf(name) else now, name)) }
            Chip("Anderes …", typing != null) { typing = if (typing == null) "" else null }
        }
        typing?.let { text ->
            OutlinedTextField(text, { typing = it }, Modifier.fillMaxWidth().padding(vertical = 8.dp), singleLine = true,
                placeholder = { Text("Zum Beispiel Footwork") })
            Wide("Genre setzen", enabled = Genres.split(text).isNotEmpty()) {
                set(Genres.split(text).take(2).joinToString(", "))
                typing = null
            }
        }
        val sub = now.getOrNull(1)
        val subs = (Genres.main[head] ?: emptyList()).let { if (sub == null || sub in it) it else listOf(sub) + it }
        if (head != null && subs.isNotEmpty()) {
            Line("Unterart von $head", 13.sp, C.dim, modifier = Modifier.padding(top = 12.dp, bottom = 6.dp))
            FlowRow(row, gap, gap) { for (name in subs) Chip(name, name == sub) { set(Genres.choose(now, head, name)) } }
        }
    }
}
