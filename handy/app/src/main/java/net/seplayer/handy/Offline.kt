package net.seplayer.handy

import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

/** Musik auf dem Handy: mit dem Pfeil gewählte Alben und, wenn gewünscht, Neues, das noch zu bewerten ist. */
object Offline {
    private const val FREE = 1_500_000_000L  // so viel Speicher bleibt immer frei
    var loading by mutableStateOf(false)
    val lock = Mutex()

    private val wlan = Constraints.Builder().setRequiredNetworkType(NetworkType.UNMETERED).build()

    fun schedule(context: Context) {
        WorkManager.getInstance(context).enqueueUniquePeriodicWork("offline", ExistingPeriodicWorkPolicy.UPDATE,
            PeriodicWorkRequestBuilder<OfflineWorker>(6, TimeUnit.HOURS).setConstraints(wlan).build())
    }

    fun start(context: Context) {
        WorkManager.getInstance(context).enqueueUniqueWork("offline-jetzt", ExistingWorkPolicy.KEEP,
            OneTimeWorkRequestBuilder<OfflineWorker>().setConstraints(wlan).build())
    }

    /** Was auf dem Handy liegen soll, das Wichtigste zuerst. */
    fun wanted(): List<Song> {
        val chosen = Lib.pinned.mapNotNull { Lib.albums[it] }.flatMap { it.songs } +
            Lists.all.filter { it.id in Lists.pinned }.flatMap { it.songs }
        if (!Lib.autoOffline) return chosen
        var room = Lib.limitGb * 1_000_000_000L
        val out = LinkedHashSet(chosen)
        for (album in unrated()) {
            val size = album.songs.sumOf { it.size }
            if (size > room) continue
            room -= size
            out += album.songs
        }
        for (album in Round.albums().filter { it.day.isEmpty() }.sortedByDescending { it.done > 0 }) {
            val songs = album.tracks.map { it.song }
            val size = songs.sumOf { it.size }
            if (size > room) continue
            room -= size
            out += songs
        }
        return out.toList()
    }

    /** Neue Alben, die noch nicht fertig bewertet sind; angefangene zuerst. */
    fun unrated() = Lib.newIds.mapNotNull { Lib.albums[it] }.filter { it.songs.isNotEmpty() && !it.done }
        .sortedByDescending { it.rated > 0 }

    /** Entfernt, was nicht mehr gebraucht wird. Was gerade läuft oder zuletzt lief, bleibt. */
    suspend fun tidy() {
        val keep = (wanted() + (Lib.resume?.songs ?: emptyList())).mapTo(HashSet()) { it.id }
        for ((id, name) in Lib.files.toMap()) {
            if (id in keep) continue
            Lib.files.remove(id)
            withContext(Dispatchers.IO) { File(Lib.music, name).delete() }
        }
    }

    /** True: es liegt alles da. `stopped` bricht auch mitten in einer Datei ab. */
    suspend fun load(stopped: () -> Boolean): Boolean {
        val login = Lib.login ?: return true
        val server = Server(login)
        val refused = HashSet<String>()
        var fails = 0
        while (!stopped()) {
            // nach jedem Titel neu: inzwischen kann etwas dazugekommen sein
            val song = wanted().firstOrNull { it.id !in Lib.files && it.id !in refused } ?: return true
            if (Lib.music.usableSpace - song.size < FREE) return true
            val name = song.id + "." + song.suffix.filter { it.isLetterOrDigit() }.ifEmpty { "audio" }
            try {
                withContext(Dispatchers.IO) {
                    server.download(login.url("stream", "id" to song.id, "format" to "raw"), File(Lib.music, name), stopped)
                    Lib.cover(song.cover)
                    Lib.albums[song.albumId]?.let { Lib.cover(it.cover) }
                }
                Lib.files[song.id] = name
                fails = 0
            } catch (e: Refused) {
                refused += song.id
            } catch (e: IOException) {
                if (++fails == 3) return false
            }
        }
        return false
    }
}

class OfflineWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result = withContext(Dispatchers.Main) {
        if (Lib.login == null) return@withContext Result.success()
        Offline.lock.withLock {
            Offline.loading = true
            try {
                Lib.flush()
                try {
                    Lib.loadNew()
                    Lists.load()
                    Round.load()
                } catch (e: Refused) {
                    return@withContext Result.retry()
                }
                for (id in Lib.pinned) if (Lib.albums[id]?.songs.isNullOrEmpty()) Lib.loadAlbum(id)
                Offline.tidy()
                if (Offline.load { isStopped }) Result.success() else Result.retry()
            } finally {
                Offline.loading = false
            }
        }
    }
}
