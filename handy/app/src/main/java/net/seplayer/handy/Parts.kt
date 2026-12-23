package net.seplayer.handy

import android.graphics.BitmapFactory
import android.util.LruCache
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.addPathNodes
import androidx.compose.ui.graphics.vector.rememberVectorPainter
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Dieselben Farben wie SePlayer am PC. */
class Colors(val bg: Color, val side: Color, val bar: Color, val line: Color, val fg: Color, val dim: Color,
             val off: Color, val accent: Color, val on: Color, val selected: Color, val star: Color, val heart: Color)

private val light = Colors(Color.White, Color(0xFFF3F4F5), Color(0xFFE9ECEF), Color(0xFFD8DADD), Color(0xFF1C1D1F),
    Color(0xFF5F636A), Color(0xFFC3C7CD), Color(0xFF1F6FB5), Color.White, Color(0xFFDCEBF8), Color(0xFFD98E00),
    Color(0xFFE0294F))
private val dark = Colors(Color(0xFF1B1C1E), Color(0xFF232427), Color(0xFF2A2C30), Color(0xFF34363A), Color(0xFFE6E7E9),
    Color(0xFFA0A3A9), Color(0xFF52555C), Color(0xFF5AA2E0), Color(0xFF10202F), Color(0xFF26394C), Color(0xFFFFB400),
    Color(0xFFFF5C7A))
private val local = staticCompositionLocalOf { light }
val C: Colors @Composable get() = local.current

@Composable
fun AppTheme(content: @Composable () -> Unit) {
    val c = if (isSystemInDarkTheme()) dark else light
    val base = if (isSystemInDarkTheme()) darkColorScheme() else lightColorScheme()
    MaterialTheme(base.copy(primary = c.accent, onPrimary = c.on, background = c.bg, onBackground = c.fg, surface = c.bg,
        onSurface = c.fg, onSurfaceVariant = c.dim, surfaceContainerLow = c.side, secondaryContainer = c.off, outline = c.dim)) {
        CompositionLocalProvider(local provides c, content = content)
    }
}

// --- Symbole ---
private fun lines(vararg paths: String, width: Float = 1.8f) = icon {
    for (p in paths) addPath(addPathNodes(p), stroke = SolidColor(Color.Black), strokeLineWidth = width,
        strokeLineCap = StrokeCap.Round, strokeLineJoin = StrokeJoin.Round)
}

private fun solid(path: String) = icon { addPath(addPathNodes(path), fill = SolidColor(Color.Black)) }

private fun icon(draw: ImageVector.Builder.() -> Unit) =
    ImageVector.Builder(defaultWidth = 24.dp, defaultHeight = 24.dp, viewportWidth = 24f, viewportHeight = 24f)
        .apply(draw).build()

private const val HEART =
    "M12 19.5C6 15.3 3.5 12.3 3.5 9A4.4 4.4 0 0 1 12 7.2 4.4 4.4 0 0 1 20.5 9c0 3.3-2.5 6.3-8.5 10.5z"

object Icons {
    val home = lines("M4 11l8-7 8 7v9h-5.5v-6h-5v6H4z")
    val search = lines("M4.5 10.5a6 6 0 1 0 12 0a6 6 0 1 0 -12 0", "M15 15l5 5")
    val folder = lines("M3.5 6.5h6l2 2.5h9v10h-17z")
    val heart = lines(HEART)
    val hearted = solid(HEART)
    val play = solid("M8 5l11 7-11 7z")
    val pause = solid("M7 5h3.6v14H7zM13.4 5H17v14h-3.6z")
    val previous = solid("M6 5h2.4v14H6zM19 5v14L9 12z")
    val next = solid("M15.6 5H18v14h-2.4zM5 5l10 7L5 19z")
    val shuffle = lines("M4 7h3.5c5 0 5 10 10 10H20M4 17h3.5c1.6 0 2.7-1 3.5-2.3M13.6 9.2C14.5 7.9 15.7 7 17.5 7H20" +
        "M17.5 4.3L20.2 7l-2.7 2.7M17.5 14.3l2.7 2.7-2.7 2.7")
    val back = lines("M19 12H6M11.5 6L5.5 12l6 6")
    val down = lines("M5 9l7 7 7-7")
    val right = lines("M9 5l7 7-7 7")
    val load = lines("M12 4v11M7.5 11l4.5 4.5 4.5-4.5M5 20h14")
    val settings = lines("M4 7h9M18 7h2M4 17h2M11 17h9", "M13 7a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0 -5 0",
        "M6 17a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0 -5 0")
    val dj = icon {
        addPath(addPathNodes("M5 4v16M12 4v16M19 4v16"), stroke = SolidColor(Color.Black), strokeLineWidth = 1.8f,
            strokeLineCap = StrokeCap.Round)
        addPath(addPathNodes("M3 9h4M10 15h4M17 8h4"), stroke = SolidColor(Color.Black), strokeLineWidth = 3.5f,
            strokeLineCap = StrokeCap.Round)
    }
    val artist = lines("M8 8a4 4 0 1 0 8 0a4 4 0 1 0 -8 0", "M4.5 20c0-4 3.4-6 7.5-6s7.5 2 7.5 6")
    val plus = lines("M12 5v14M5 12h14")
    val check = lines("M5 12.5l4.5 4.5L19 7.5", width = 2.2f)
    val remove = lines("M6.5 6.5l11 11M17.5 6.5l-11 11")
    val grip = lines("M5 8h14M5 12h14M5 16h14")
    val tag = lines("M4 4h7.5l8.5 8.5-7.5 7.5L4 11.5z", "M7.6 8a.4.4 0 1 0 .8 0a.4.4 0 1 0 -.8 0")
    val star = solid("M12 3.2l2.7 5.6 6.1.8-4.5 4.2 1.1 6.1L12 17l-5.400 2.900 1.100-6.100L3.200 9.600l6.100-.8z")
}

@Composable
fun Icon(icon: ImageVector, tint: Color = C.fg, size: Dp = 24.dp, modifier: Modifier = Modifier) =
    Image(rememberVectorPainter(icon), null, modifier.size(size), colorFilter = ColorFilter.tint(tint))

@Composable
fun Press(icon: ImageVector, says: String, tint: Color = C.fg, size: Dp = 24.dp, area: Dp = 48.dp, onClick: () -> Unit) =
    Box(Modifier.size(area).clip(CircleShape).clickable(role = Role.Button, onClickLabel = says, onClick = onClick)
        .semantics { contentDescription = says }, Alignment.Center) { Icon(icon, tint, size) }

@Composable
fun PlayButton(playing: Boolean, area: Dp, onClick: () -> Unit) =
    Box(Modifier.size(area).clip(CircleShape).background(C.fg)
        .clickable(role = Role.Button, onClick = onClick)
        .semantics { contentDescription = if (playing) "Pause" else "Abspielen" }, Alignment.Center) {
        Icon(if (playing) Icons.pause else Icons.play, C.bg, area * 0.46f)
    }

// --- Text ---
@Composable
fun Line(text: String, size: TextUnit = 15.sp, color: Color = C.fg, bold: Boolean = false, lines: Int = 1,
         modifier: Modifier = Modifier) =
    Text(text, modifier, color, fontSize = size, lineHeight = size * 1.3f,
        fontWeight = if (bold) FontWeight.SemiBold else null, maxLines = lines, overflow = TextOverflow.Ellipsis)

@Composable
fun Heading(text: String, link: String, onClick: () -> Unit) =
    Row(Modifier.fillMaxWidth().padding(end = 6.dp, top = 12.dp), verticalAlignment = Alignment.CenterVertically) {
        Line(text, 19.sp, bold = true, modifier = Modifier.padding(start = 16.dp).weight(1f))
        Line(link, 14.sp, C.accent, modifier = Modifier.clip(CircleShape).clickable(role = Role.Button, onClick = onClick)
            .padding(10.dp, 13.dp))
    }

@Composable
fun Heading(text: String) = Line(text, 19.sp, bold = true, modifier = Modifier.padding(16.dp, 22.dp, 16.dp, 8.dp))

fun time(seconds: Long) = if (seconds >= 3600) "%d:%02d:%02d".format(seconds / 3600, seconds / 60 % 60, seconds % 60)
    else "%d:%02d".format(seconds / 60, seconds % 60)

/** „1 von 5 bewertet“ */
fun ratedText(a: Album) = Round.album(a.id)?.let(::againText) ?: when {
    a.songs.isEmpty() -> "${a.count} Titel"
    a.done -> "Fertig bewertet"
    a.rated == 0 -> "${a.songs.size} Titel, noch nicht bewertet"
    else -> "${a.rated} von ${a.songs.size} bewertet"
}

// --- Cover ---
private val memory = object : LruCache<String, ImageBitmap>(48 shl 20) {
    override fun sizeOf(key: String, value: ImageBitmap) = value.width * value.height * 4
}

@Composable
fun Cover(id: String, size: Dp?, modifier: Modifier = Modifier) {
    val small = size != null && size <= 100.dp
    val key = "$id$small"
    val image by produceState(memory.get(key), key, Lib.online) {
        if (value != null && memory.get(key) != null) return@produceState
        value = withContext(Dispatchers.IO) {
            Lib.cover(id)?.let { file ->
                BitmapFactory.decodeFile(file.path, BitmapFactory.Options().apply { inSampleSize = if (small) 2 else 1 })
                    ?.asImageBitmap()
            }
        }?.also { memory.put(key, it) }
    }
    Box((if (size != null) modifier.size(size) else modifier).clip(RoundedCornerShape(6.dp)).background(C.bar)) {
        image?.let { Image(it, null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop) }
    }
}

@Composable
fun Bar(part: Float, color: Color, modifier: Modifier = Modifier) =
    Box(modifier.fillMaxWidth().height(4.dp).clip(CircleShape).background(C.off)) {
        Box(Modifier.fillMaxHeight().fillMaxWidth(part.coerceIn(0f, 1f)).background(color))
    }

// --- Sterne ---
@Composable
fun SmallStars(stars: Int, modifier: Modifier = Modifier) = Row(modifier) {
    for (n in 1..5) Icon(Icons.star, if (n <= stars) C.star else C.off, 14.dp)
}

@Composable
fun BigStars(song: Song) = Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
    val stars = Lib.starsOf(song)
    Row(Modifier.fillMaxWidth(), Arrangement.Center) {
        for (n in 1..5) Press(Icons.star, "$n Sterne", if (n <= stars) C.star else C.off, 36.dp, 54.dp) {
            Lib.rate(song, if (n == stars) 0 else n)  // noch einmal derselbe Stern: Bewertung weg
        }
    }
    OldStars(song)
}

// --- Zeilen ---
@Composable
fun ListRow(onClick: () -> Unit, selected: Boolean = false, height: Dp = 60.dp, content: @Composable RowScope.() -> Unit) =
    Row(Modifier.fillMaxWidth().background(if (selected) C.selected else Color.Transparent)
        .clickable(onClick = onClick).heightIn(min = height).padding(horizontal = 16.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically, content = content)

/** Ein Titel. Die Sterne rechts öffnen Bewertung und DJ-Tags. */
@Composable
fun SongRow(song: Song, number: String, onRate: (Song) -> Unit, second: String = time(song.duration.toLong()),
            dj: String = Lists.text(song.id), end: @Composable () -> Unit = {}, onClick: () -> Unit) {
    val current = Play.song?.id == song.id
    val there = Lib.online || song.id in Lib.files
    ListRow(onClick, current) {
        if (number.isNotEmpty()) Line(number, color = if (current) C.accent else C.dim, modifier = Modifier.width(32.dp))
        Column(Modifier.weight(1f)) {
            Line(song.title, 16.sp, if (current) C.accent else if (there) C.fg else C.off, current)
            val genre = Genres.shown(Lib.genreOf(song))
            if (genre.isEmpty()) Line(listOf(second, dj).filter { it.isNotEmpty() }.joinToString(" · "), 13.sp, C.dim)
            else {
                if (second.isNotEmpty()) Line(second, 13.sp, C.dim)
                Row {
                    Line(genre, 13.sp, C.accent)
                    if (dj.isNotEmpty()) Line(" · DJ $dj", 13.sp, C.dim)
                }
            }
        }
        Box(Modifier.clip(RoundedCornerShape(8.dp)).clickable(onClickLabel = "Bewerten") { onRate(song) }
            .padding(start = 12.dp, top = 14.dp, bottom = 14.dp)
            .semantics { contentDescription = "${Lib.starsOf(song)} von 5 Sternen, bewerten" }) {
            Column(horizontalAlignment = Alignment.End) {
                SmallStars(Lib.starsOf(song))
                Round.tracks[song.id]?.let { if (it.done.isNotEmpty()) Line("früher ${it.old}", 12.sp, C.dim) }
            }
        }
        end()
    }
}

@Composable
fun AlbumRow(album: Album, progress: Boolean = true, end: @Composable () -> Unit = {}, onClick: () -> Unit) = ListRow(onClick) {
    Cover(album.cover, 64.dp)
    Column(Modifier.padding(start = 12.dp).weight(1f)) {
        Line(album.title, 16.sp, bold = true)
        Line(album.artist, 14.sp, C.dim)
        val genre = Lib.genreOf(album)
        if (genre.isNotEmpty()) Line(genre, 13.sp, C.accent)
        if (progress) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Line(ratedText(album), 13.sp, modifier = Modifier.weight(1f))
                if (Lib.offline(album)) Icon(Icons.load, C.accent, 16.dp)
            }
            val again = Round.album(album.id)
            if (again?.day?.isEmpty() ?: (album.songs.isNotEmpty() && !album.done)) {
                Bar(again?.let { it.done / it.tracks.size.toFloat() } ?: (album.rated / album.songs.size.toFloat()), C.star,
                    Modifier.padding(top = 5.dp))
            }
        }
    }
    end()
}

/** Alben nebeneinander zum Wischen. */
@Composable
fun Shelf(albums: List<Album>, progress: Boolean = false) =
    LazyRow(Modifier.fillMaxWidth(), contentPadding = PaddingValues(horizontal = 16.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        items(albums, { it.id }) { known ->
            val album = Lib.albums[known.id]?.takeIf { it.songs.isNotEmpty() } ?: known
            Column(Modifier.width(136.dp).clip(RoundedCornerShape(6.dp)).clickable(role = Role.Button) { Nav.album(album.id) }) {
                Cover(album.cover, 136.dp)
                Line(album.title, 14.sp, bold = true, modifier = Modifier.padding(top = 6.dp))
                Line(album.artist, 13.sp, C.dim)
                if (progress) Line(if (album.rated == 0) "${album.songs.size} Titel" else ratedText(album), 13.sp, C.accent)
            }
        }
    }

@Composable
fun Hint(text: String) = Line(text, 15.sp, C.dim, lines = 8, modifier = Modifier.padding(16.dp))

@Composable
fun Wide(text: String, strong: Boolean = true, enabled: Boolean = true, onClick: () -> Unit) =
    Box(Modifier.fillMaxWidth().padding(vertical = 5.dp).height(50.dp).clip(CircleShape)
        .background(if (strong) C.accent.copy(alpha = if (enabled) 1f else .4f) else C.bar)
        .clickable(enabled, onClick = onClick), Alignment.Center) {
        Line(text, 16.sp, if (strong) C.on else C.fg)
    }
