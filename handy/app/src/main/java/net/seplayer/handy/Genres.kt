package net.seplayer.handy

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Genres zum Antippen: ein Hauptgenre und höchstens eine Unterart, in der Datei „Braindance, Glitch“.
 * Dieselbe Liste wie am PC (seplayer/genres.py). */
object Genres {
    val main = linkedMapOf(
        "Breakcore" to listOf("Dancecore", "Oldschool", "Hardcore", "Drumandbass", "Drill and Bass", "Noise",
            "Harshnoise", "Jungle", "Speedcore", "Mashcore", "Raggacore", "Chiptune", "Soundscape", "Experimental",
            "Metal", "Industrial", "Acid", "Fuckedup", "Intro"),
        "Braindance" to listOf("Glitch", "Acid", "Drill and Bass", "Melancholic", "Techno", "Noise", "Oldschool", "Electro",
            "Ambient", "Chiptune", "Downtempo", "Jungle", "Breakcore", "Acoustic", "Uplifting", "Dub", "Shoegaze",
            "Fuckedup", "Intro"),
        "Drill and Bass" to listOf("Acid", "Glitch", "Melancholic", "Jungle", "Experimental", "Intro"),
        "Hardcore" to listOf("Thunderdome", "Gabber", "Speedcore", "Terror", "Drumandbass", "Industrial",
            "Digital", "Experimental", "Fuckedup", "Intro"),
        "Jungle" to listOf("Drumandbass", "Oldschool", "Breakbeat", "Liquid", "Intro"),
        "Noise" to listOf("Harshnoise", "Ambient", "Abstract", "Industrial", "Soundscape", "Drone", "Electro",
            "Fuckedup", "Intro"),
        "Ambient" to listOf("Soundscape", "Drone", "Abstract", "Noise", "Intro"),
        "Techno" to listOf("Acid", "Electro", "Minimal", "Rave", "House", "Industrial", "Intro"),
        "Micromusic" to listOf("Chiptune", "Chipbreak", "Lo-Fi", "Skweee", "Intro"),
        "Hip-Hop" to listOf("Instrumental", "Trip-Hop", "Rap", "Deutsch", "Intro"),
        "Soundtrack" to listOf("Game", "Film", "Intro"),
        "Dub" to listOf("Reggae", "Dubstep", "Intro"),
        "Rock" to listOf("Punk", "Metal", "Indie", "Grunge", "Intro"),
        "Pop" to listOf("Austropop", "Folk", "Intro"),
        "Jazz" to listOf("Intro"),
        "Klassik" to listOf("Piano", "Intro"),
    )
    private val junk = Regex("\\(?\\d+\\)?|other|genre|unknown|misc|none|null|-+|\\?+|default|<.*>", RegexOption.IGNORE_CASE)

    /** Nichtssagendes wie „Other“ fällt weg. */
    fun split(text: String) =
        text.split(',', ';', '/').map { it.trim() }.filter { it.isNotEmpty() && !junk.matches(it) }.distinct()

    fun shown(text: String) = split(text).joinToString(" · ")

    private val own get() = Lib.ownGenres.map(::split)
    fun mains() = main.keys + own.map { it[0] }
    fun subs(head: String) = (main[head].orEmpty() + own.filter { it[0] == head }.mapNotNull { it.getOrNull(1) }).distinct()

    /** Eingetipptes in der Schreibweise, die es schon gibt: „drill and bass“ -> „Drill and Bass“. */
    fun typed(text: String, head: String): List<String> {
        val parts = split(text).map { p -> p.replaceFirstChar { it.uppercase() } }
        val first = head.ifEmpty { parts.firstOrNull()?.let { p -> mains().find { it.equals(p, true) } ?: p } ?: return emptyList() }
        val second = (if (head.isEmpty()) parts.getOrNull(1) else parts.firstOrNull()) ?: return if (head.isEmpty()) listOf(first) else emptyList()
        return listOf(first, subs(first).find { it.equals(second, true) } ?: second)
    }

    /** Nach dem Antippen; noch einmal dasselbe nimmt es wieder weg. */
    fun choose(now: List<String>, main: String, sub: String = "") = when {
        sub.isEmpty() -> if (now.firstOrNull() == main) "" else main
        now == listOf(main, sub) -> main
        else -> "$main, $sub"
    }
}

/** Eigenes Genre eintippen. Haken, Enter und „Fertig“ übernehmen es; auch wer das Fenster einfach zuschiebt, verliert nichts. */
@Composable
private fun OwnGenre(example: String, take: (String) -> Unit) {
    var text by remember { mutableStateOf("") }
    val now by rememberUpdatedState(take)
    val focus = remember { FocusRequester() }
    fun done() {
        val typed = text
        text = ""
        if (Genres.split(typed).isNotEmpty()) now(typed)
    }
    DisposableEffect(Unit) {
        focus.requestFocus()
        onDispose { done() }
    }
    OutlinedTextField(text, { text = it }, Modifier.fillMaxWidth().padding(vertical = 8.dp).focusRequester(focus), singleLine = true,
        placeholder = { Text("Zum Beispiel $example") },
        trailingIcon = { Press(Icons.check, "Genre übernehmen", if (text.isBlank()) C.off else C.accent) { done() } },
        keyboardOptions = KeyboardOptions(KeyboardCapitalization.Words, imeAction = ImeAction.Done),
        keyboardActions = KeyboardActions { done() })
}

/** Auswahl für einen oder mehrere Titel. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun GenreChoices(songs: List<Song>) {
    val all = songs.map { Genres.split(Lib.genreOf(it)) }.distinct()
    val now = all.singleOrNull() ?: emptyList()
    val head = all.map { it.firstOrNull() }.distinct().singleOrNull()
    var typing by remember { mutableStateOf("") }  // „main“ oder „sub“
    val recent = remember { Lib.recentGenres }  // bleibt stehen, sonst rutscht beim Antippen alles weg
    fun set(text: String) = Lib.setGenre(songs, text)
    fun own(text: String, under: String) {
        typing = ""
        val made = Genres.typed(text, under).joinToString(", ")
        if (made.isEmpty()) return
        Lib.keepGenre(made)
        set(made)
    }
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
            val mains = Genres.mains()
            if (head != null && head !in mains) Chip(head, true) { set("") }  // steht so schon in den Dateien
            for (name in mains) {
                Chip(name, name == head, if (name in Genres.main) null else ({ Lib.dropGenre(name) })) {
                    set(Genres.choose(if (name == head) listOf(name) else now, name))
                }
            }
            Chip("Anderes …", typing == "main") { typing = if (typing == "main") "" else "main" }
        }
        if (typing == "main") OwnGenre("Footwork") { own(it, "") }
        if (head != null) {
            val sub = now.getOrNull(1)
            val known = Genres.subs(head)
            Line("Unterart von $head", 13.sp, C.dim, modifier = Modifier.padding(top = 12.dp, bottom = 6.dp))
            FlowRow(row, gap, gap) {
                for (name in if (sub == null || sub in known) known else listOf(sub) + known) {
                    val mine = "$head, $name" in Lib.ownGenres
                    Chip(name, name == sub, if (mine) ({ Lib.dropGenre("$head, $name") }) else null) { set(Genres.choose(now, head, name)) }
                }
                Chip("Andere …", typing == "sub") { typing = if (typing == "sub") "" else "sub" }
            }
            if (typing == "sub") key(head) { OwnGenre("Schranz") { own(it, head) } }
        }
    }
}
