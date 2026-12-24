package net.seplayer.handy

import android.media.AudioFormat
import android.media.MediaCodec
import android.media.MediaDataSource
import android.media.MediaExtractor
import android.media.MediaFormat
import android.net.Uri
import androidx.annotation.OptIn
import androidx.media3.common.util.UnstableApi
import androidx.media3.database.StandaloneDatabaseProvider
import androidx.media3.datasource.DataSource
import androidx.media3.datasource.DataSpec
import androidx.media3.datasource.cache.CacheDataSource
import androidx.media3.datasource.cache.ContentMetadata
import androidx.media3.datasource.cache.LeastRecentlyUsedCacheEvictor
import androidx.media3.datasource.cache.SimpleCache
import java.io.File
import java.io.IOException
import java.nio.ByteOrder
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/** Alle Titel gleich laut. Gemessen wird einmal je Titel, sobald er ganz geladen ist; Gestreamtes liegt dafür im
 *  Zwischenspeicher und muss beim nächsten Hören auch nicht noch einmal übertragen werden. */
@OptIn(UnstableApi::class)
object Loudness {
    private const val ROOM = 400_000_000L
    private const val LONGEST = 1_200_000_000L   // Mikrosekunden: von langen Mixen reichen 20 Minuten
    private val known = HashMap<String, Double>()  // Titel -> LUFS, SILENT bei Stille oder unlesbar
    private const val SILENT = 0.0
    private var cache: SimpleCache? = null

    fun open() {
        val j = Lib.readObject("loudness") ?: return
        for (id in j.keys()) known[id] = j.optDouble(id, SILENT)
    }

    fun cache(): SimpleCache = cache ?: SimpleCache(File(Lib.context.cacheDir, "stream"),
        LeastRecentlyUsedCacheEvictor(ROOM), StandaloneDatabaseProvider(Lib.context)).also { cache = it }

    /** Das Gespeicherte dieses Titels ist unbrauchbar: beim nächsten Mal neu holen. */
    fun forget(song: Song) {
        Lib.scope.launch(Dispatchers.IO) { cache().removeResource(streamUri(song).toString()) }
    }

    fun has(id: String) = id in known

    fun factor(id: String): Float = loudFactor(known[id]?.takeIf { it != SILENT })

    /** Misst den Titel, wenn er ganz da ist. True: gemessen. */
    suspend fun measure(song: Song): Boolean {
        val file = Lib.files[song.id]?.let { File(Lib.music, it) }?.takeIf { it.exists() }
        val key = streamUri(song).toString()
        val cache = cache()
        val length = ContentMetadata.getContentLength(cache.getContentMetadata(key))
        if (file == null && (length <= 0 || !cache.isCached(key, 0, length))) return false
        val value = try {
            withContext(Dispatchers.Default) {
                val source = if (file == null) Cached(cache, key, length) else null
                try {
                    decode({ if (source == null) it.setDataSource(file!!.path) else it.setDataSource(source) }) { ensureActive() }
                } finally {
                    source?.close()
                }
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            null  // unlesbar: nicht immer wieder versuchen
        }
        known[song.id] = value ?: SILENT
        Lib.saveLoudness(JSONObject(known as Map<*, *>))
        return true
    }

    private fun decode(source: (MediaExtractor) -> Unit, check: () -> Unit): Double? {
        val extractor = MediaExtractor()
        var codec: MediaCodec? = null
        try {
            source(extractor)
            val track = (0 until extractor.trackCount).firstOrNull {
                extractor.getTrackFormat(it).getString(MediaFormat.KEY_MIME)?.startsWith("audio/") == true
            } ?: return null
            extractor.selectTrack(track)
            val format = extractor.getTrackFormat(track)
            codec = MediaCodec.createDecoderByType(format.getString(MediaFormat.KEY_MIME)!!)
            codec.configure(format, null, null, 0)
            codec.start()
            val info = MediaCodec.BufferInfo()
            var meter: Meter? = null
            var channels = 0
            var floats = false
            var fed = false
            var idle = 0
            while (true) {
                check()
                if (!fed) {
                    val i = codec.dequeueInputBuffer(5_000)
                    if (i >= 0) {
                        val n = extractor.readSampleData(codec.getInputBuffer(i)!!, 0)
                        fed = n < 0 || extractor.sampleTime > LONGEST
                        if (fed) codec.queueInputBuffer(i, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM)
                        else {
                            codec.queueInputBuffer(i, 0, n, extractor.sampleTime, 0)
                            extractor.advance()
                        }
                    }
                }
                val o = codec.dequeueOutputBuffer(info, 5_000)
                if (o == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED || (o >= 0 && meter == null)) {
                    val f = codec.outputFormat
                    channels = f.getInteger(MediaFormat.KEY_CHANNEL_COUNT)
                    floats = f.containsKey(MediaFormat.KEY_PCM_ENCODING) &&
                        f.getInteger(MediaFormat.KEY_PCM_ENCODING) == AudioFormat.ENCODING_PCM_FLOAT
                    if (meter == null) meter = Meter(f.getInteger(MediaFormat.KEY_SAMPLE_RATE), channels)
                }
                if (o < 0) {
                    if (fed && o == MediaCodec.INFO_TRY_AGAIN_LATER && ++idle > 400) throw IOException("Decoder hängt")
                    continue
                }
                idle = 0
                val out = codec.getOutputBuffer(o)!!.order(ByteOrder.nativeOrder())
                out.position(info.offset).limit(info.offset + info.size)
                if (floats) {
                    val b = out.asFloatBuffer()
                    val v = FloatArray(b.remaining()).also(b::get)
                    for (at in 0..v.size - channels step channels) meter!!.add { v[at + it].toDouble() }
                } else {
                    val b = out.asShortBuffer()
                    val v = ShortArray(b.remaining()).also(b::get)
                    for (at in 0..v.size - channels step channels) meter!!.add { v[at + it] / 32768.0 }
                }
                codec.releaseOutputBuffer(o, false)
                if (info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0) return meter?.result()
            }
        } finally {
            codec?.release()
            extractor.release()
        }
    }

    /** Liest nur, was schon im Zwischenspeicher liegt. */
    private class Cached(cache: SimpleCache, private val key: String, private val length: Long) : MediaDataSource() {
        private val source: DataSource = CacheDataSource(cache, null)
        private var at = -1L

        override fun getSize() = length

        override fun readAt(position: Long, buffer: ByteArray, offset: Int, size: Int): Int {
            if (position >= length) return -1
            if (size == 0) return 0
            if (at != position) {
                source.close()
                source.open(DataSpec.Builder().setUri(Uri.parse(key)).setPosition(position).setLength(length - position).build())
                at = position
            }
            val n = source.read(buffer, offset, size)
            if (n > 0) at += n else at = -1
            return n
        }

        override fun close() = source.close()
    }
}
