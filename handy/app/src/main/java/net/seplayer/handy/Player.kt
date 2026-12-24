package net.seplayer.handy

import android.app.PendingIntent
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import androidx.annotation.OptIn
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.net.toUri
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C as Media
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DataSource
import androidx.media3.datasource.DataSourceBitmapLoader
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.datasource.ResolvingDataSource
import androidx.media3.datasource.cache.CacheDataSource
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.session.CacheBitmapLoader
import androidx.media3.session.MediaController
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSessionService
import androidx.media3.session.SessionToken
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture
import java.io.File
import java.io.IOException
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject

private const val SONG = "song"

private fun MediaItem.song(): Song? = mediaMetadata.extras?.getString(SONG)?.let { Song.of(JSONObject(it)) }

/** Mit der Größe, damit eine geänderte Datei nicht mit der alten im Zwischenspeicher vermischt wird. */
fun streamUri(song: Song): Uri = "seplayer://song/${song.id}?${song.size}".toUri()

/** Die Adresse nennt nur den Titel. Ob er vom Handy oder vom Server kommt, entscheidet sich erst beim Laden. */
private fun item(song: Song): MediaItem = MediaItem.Builder().setMediaId(song.id)
    .setUri(streamUri(song))
    .setMediaMetadata(MediaMetadata.Builder().setTitle(song.title).setArtist(song.artist).setAlbumTitle(song.album)
        .setTrackNumber(song.track).setIsPlayable(true).setIsBrowsable(false)
        .setArtworkUri(if (song.cover.isEmpty()) null else "seplayer://cover/${song.cover}".toUri())
        .setExtras(Bundle().apply { putString(SONG, song.json().toString()) }).build())
    .build()

private fun onPhone(uri: Uri): Uri {
    if (uri.scheme != "seplayer") return uri
    val id = uri.lastPathSegment ?: throw IOException("Adresse ohne Titel")
    if (uri.host == "cover") return Uri.fromFile(Lib.cover(id) ?: throw IOException("Kein Cover"))
    return Lib.files[id]?.let { File(Lib.music, it) }?.takeIf { it.exists() }?.let(Uri::fromFile) ?: uri
}

private fun onServer(uri: Uri): Uri {
    if (uri.scheme != "seplayer") return uri
    val id = uri.lastPathSegment ?: throw IOException("Adresse ohne Titel")
    val login = Lib.login ?: throw IOException("Nicht angemeldet")
    return login.url("stream", "id" to id, "format" to "raw").toUri()
}

@OptIn(UnstableApi::class)
class PlaybackService : MediaSessionService() {
    private var session: MediaSession? = null
    private lateinit var player: ExoPlayer
    private var heard = 0L          // Millisekunden des laufenden Titels
    private var began = 0L
    private var told = false        // „läuft gerade“ gemeldet
    private var counted = false     // als gehört gemeldet
    private var sinceReport = 0
    private var gliding: Job? = null
    private var measuring: Job? = null
    private var auto = false        // der Titel kam von selbst an die Reihe
    private var skipping = false
    private var waiting = false     // Netz weg: geht weiter, sobald es zurück ist

    override fun onCreate() {
        super.onCreate()
        val http = DefaultHttpDataSource.Factory().setConnectTimeoutMs(8_000).setReadTimeoutMs(15_000)
        fun resolving(inner: DataSource.Factory, where: (Uri) -> Uri) = ResolvingDataSource.Factory(inner) { spec ->
            val uri = where(spec.uri)
            if (uri == spec.uri) spec else spec.buildUpon().setUri(uri).build()
        }
        // liegt es auf dem Handy? sonst aus dem Zwischenspeicher, sonst vom Server
        val stream = CacheDataSource.Factory().setCache(Loudness.cache()).setUpstreamDataSourceFactory(resolving(http, ::onServer))
            .setFlags(CacheDataSource.FLAG_IGNORE_CACHE_ON_ERROR)
        val source = resolving(DefaultDataSource.Factory(this, stream), ::onPhone)
        player = ExoPlayer.Builder(this)
            .setMediaSourceFactory(DefaultMediaSourceFactory(source))
            .setAudioAttributes(AudioAttributes.Builder().setUsage(Media.USAGE_MEDIA)
                .setContentType(Media.AUDIO_CONTENT_TYPE_MUSIC).build(), true)
            .setHandleAudioBecomingNoisy(true)
            .setWakeMode(Media.WAKE_MODE_NETWORK)
            // großer Vorrat gegen Funklöcher
            .setLoadControl(DefaultLoadControl.Builder().setBufferDurationsMs(60_000, 300_000, 1_500, 3_000)
                .setTargetBufferBytes(48 shl 20).build())
            .build()
        player.addListener(Watch())
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java).putExtra("player", true),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        session = MediaSession.Builder(this, player)
            .setSessionActivity(open)
            .setBitmapLoader(CacheBitmapLoader(DataSourceBitmapLoader.Builder(this).setDataSourceFactory(source).build()))
            .setCallback(Calls())
            .build()
        Lib.onNetwork = {
            if (waiting) {
                waiting = false
                player.prepare()
            }
        }
        Lib.onLoudness = { level(true) }
        Lib.scope.launch {
            while (session != null) {
                delay(1_000)
                if (session != null) {
                    tick()
                    measure()
                }
            }
        }
    }

    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo) = session

    override fun onDestroy() {
        if (sinceReport > 0) report()  // sonst käme ein alter Stand über einen neueren vom PC
        Lib.onNetwork = {}
        Lib.onLoudness = {}
        gliding?.cancel()
        measuring?.cancel()
        session?.release()
        session = null
        player.release()
        super.onDestroy()
    }

    private fun songs() = List(player.mediaItemCount) { player.getMediaItemAt(it) }.mapNotNull { it.song() }

    private fun report(server: Boolean = true, ended: Boolean = player.playbackState == Player.STATE_ENDED) {
        val songs = songs()
        sinceReport = 0
        val at = player.currentMediaItemIndex
        if (at in songs.indices) Lib.played(songs, at, player.currentPosition.coerceAtLeast(0), ended, server)
    }

    // --- Alle Titel gleich laut ---
    private fun level(gently: Boolean) {
        val id = player.currentMediaItem?.song()?.id
        val goal = if (!Lib.sameLoudness || id == null) 1f else Loudness.factor(id)
        gliding?.cancel()
        if (!gently || !player.isPlaying) {
            player.volume = goal
            return
        }
        gliding = Lib.scope.launch {
            val from = player.volume
            for (n in 1..40) {
                player.volume = from + (goal - from) * n / 40
                delay(50)
            }
        }
    }

    /** Der laufende und der nächste Titel, sobald sie ganz geladen sind. */
    private fun measure() {
        if (!Lib.sameLoudness || measuring?.isActive == true) return
        val next = player.nextMediaItemIndex
        val soon = listOfNotNull(player.currentMediaItem?.song(),
            if (next in 0 until player.mediaItemCount) player.getMediaItemAt(next).song() else null)
        if (soon.all { Loudness.has(it.id) }) return
        measuring = Lib.scope.launch {
            for (song in soon) if (!Loudness.has(song.id) && Loudness.measure(song) &&
                song.id == player.currentMediaItem?.mediaId) level(true)
        }
    }

    private fun tick() {
        if (!player.isPlaying) return
        val song = player.currentMediaItem?.song() ?: return
        if (heard == 0L) began = System.currentTimeMillis()
        heard += 1_000
        if (!told && heard >= 5_000) {
            told = true
            Lib.nowPlaying(song)
        }
        val length = if (player.duration > 0) player.duration else song.duration * 1_000L
        if (!counted && length > 0 && heard >= minOf(length / 2, 240_000)) {
            counted = true
            Lib.heard(song, began)
        }
        sinceReport++
        if (sinceReport % 30 == 0) report() else if (sinceReport % 10 == 0) {
            val r = sinceReport
            report(server = false)
            sinceReport = r
        }
    }

    private fun fresh() {
        heard = 0
        told = false
        counted = false
    }

    private inner class Watch : Player.Listener {
        override fun onMediaItemTransition(mediaItem: MediaItem?, reason: Int) {
            fresh()
            auto = skipping || reason == Player.MEDIA_ITEM_TRANSITION_REASON_AUTO
            skipping = false
            level(false)
            if (reason != Player.MEDIA_ITEM_TRANSITION_REASON_PLAYLIST_CHANGED || player.playWhenReady) report()
        }

        override fun onPositionDiscontinuity(old: Player.PositionInfo, new: Player.PositionInfo, reason: Int) {
            if (reason == Player.DISCONTINUITY_REASON_SEEK && old.mediaItemIndex == new.mediaItemIndex) {
                if (new.positionMs < 3_000 && counted) fresh()  // noch einmal von vorn
                report()
            }
        }

        override fun onPlayWhenReadyChanged(playWhenReady: Boolean, reason: Int) {
            if (!playWhenReady && player.playbackState != Player.STATE_ENDED) report()
        }

        override fun onPlaybackStateChanged(playbackState: Int) {
            if (playbackState == Player.STATE_ENDED) report(ended = true)
        }

        override fun onPlayerError(error: PlaybackException) {
            waiting = error.errorCode in 2000..2999
            report()
            if (error.errorCode !in 3000..4999) return
            // nicht lesbar: vielleicht liegt eine Fehlermeldung des Servers im Zwischenspeicher
            player.currentMediaItem?.song()?.let(Loudness::forget)
            if (auto && player.hasNextMediaItem()) {
                skipping = true
                player.seekToNextMediaItem()
                player.prepare()
            }
        }
    }

    private inner class Calls : MediaSession.Callback {
        override fun onAddMediaItems(session: MediaSession, controller: MediaSession.ControllerInfo,
                                     mediaItems: List<MediaItem>): ListenableFuture<List<MediaItem>> =
            Futures.immediateFuture(mediaItems.map { it.song()?.let(::item) ?: it })

        /** Play am Kopfhörer, obwohl die App nicht läuft. */
        override fun onPlaybackResumption(session: MediaSession, controller: MediaSession.ControllerInfo,
                                          isForPlayback: Boolean): ListenableFuture<MediaSession.MediaItemsWithStartPosition> {
            val r = Lib.resume ?: return Futures.immediateFailedFuture(UnsupportedOperationException())
            return Futures.immediateFuture(
                MediaSession.MediaItemsWithStartPosition(r.songs.map(::item), r.index, r.position))
        }
    }
}

/** Was die Oberfläche vom Player sieht und tut. */
object Play {
    private var controller: MediaController? = null
    private var pending: (() -> Unit)? = null
    var songs by mutableStateOf<List<Song>>(emptyList())
    var index by mutableStateOf(0)
    var playing by mutableStateOf(false)     // soll spielen (auch während des Ladens)
    var loading by mutableStateOf(false)
    var failed by mutableStateOf(false)
    var broken by mutableStateOf(false)      // die Datei lässt sich nicht lesen, das Netz ist da
    var ended by mutableStateOf(false)       // durchgehört
    var shuffle by mutableStateOf(false)
    var position by mutableStateOf(0L)
    var duration by mutableStateOf(0L)
    val song get() = songs.getOrNull(index)

    fun connect(context: Context) {
        if (controller != null) return
        val future = MediaController.Builder(context.applicationContext,
            SessionToken(context, ComponentName(context, PlaybackService::class.java))).buildAsync()
        future.addListener({
            val c = try {
                future.get()
            } catch (e: Exception) {
                return@addListener
            }
            controller = c
            c.addListener(object : Player.Listener {
                override fun onEvents(player: Player, events: Player.Events) = read(player,
                    events.contains(Player.EVENT_TIMELINE_CHANGED))
            })
            read(c, true)
            pending?.invoke()
            pending = null
        }, context.mainExecutor)
    }

    private fun read(p: Player, queue: Boolean) {
        if (queue) songs = List(p.mediaItemCount) { p.getMediaItemAt(it) }.mapNotNull { it.song() }
        index = p.currentMediaItemIndex
        playing = p.playWhenReady && p.playbackState != Player.STATE_ENDED && p.playbackState != Player.STATE_IDLE
        loading = p.playbackState == Player.STATE_BUFFERING && p.playWhenReady
        failed = p.playerError != null
        broken = (p.playerError?.errorCode ?: 0) in 3000..4999
        ended = p.playbackState == Player.STATE_ENDED
        shuffle = p.shuffleModeEnabled
        tick()
    }

    fun tick() {
        val p = controller ?: return
        position = p.currentPosition.coerceAtLeast(0)
        duration = if (p.duration > 0) p.duration else (song?.duration ?: 0) * 1_000L
    }

    private fun with(work: MediaController.() -> Unit) {
        val c = controller
        if (c == null) {
            pending = { controller?.work() }
            connect(Lib.context)
        } else c.work()
    }

    fun start(list: List<Song>, at: Int = 0, position: Long = 0, shuffled: Boolean = false) = with {
        shuffleModeEnabled = shuffled
        val first = if (shuffled) list.indices.random() else at
        setMediaItems(list.map(::item), first, position)
        prepare()
        play()
    }

    fun toggle() = with {
        when {
            playerError != null || playbackState == Player.STATE_IDLE -> { prepare(); play() }
            playbackState == Player.STATE_ENDED -> { seekTo(0, 0); play() }
            playWhenReady -> pause()
            else -> play()
        }
    }

    fun next() = with { seekToNext() }
    fun previous() = with { seekToPrevious() }
    fun seek(to: Long) = with { seekTo(to) }
    fun jump(to: Int) = with { seekTo(to, 0); prepare(); play() }
    fun shuffle(on: Boolean) = with { shuffleModeEnabled = on }
}
