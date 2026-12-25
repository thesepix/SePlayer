"""Wiedergabe über QtMultimedia (FFmpeg-Backend): genaue Position, Seek, auch M4A/AAC/WMA.

Play-Queue unabhängig vom angezeigten
Ordner (wie bisher), Loop aus/alle/einer, Track-Ende -> nächster Titel.
"""
import contextlib
import os
import time
import threading

from PySide6.QtCore import QCoreApplication, QEventLoop, QObject, QTimer, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer

from seplayer import loudness

AHEAD = 3  # so viele nächste Titel werden schon gemessen
LOOP_MODES = ("off", "all", "one")


class Leveler(QObject):
    """Misst im Hintergrund, wie laut die nächsten Titel sind. Fragen dürfen sich überholen: es zählt die letzte."""
    measured = Signal(str, object)  # Pfad, LUFS oder None

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cond, self._todo, self._closed = threading.Condition(), [], False
        self.meter = loudness.Loudness()
        self._thread = None

    def want(self, tracks):
        with self._cond:
            self._todo = [(t["path"], t.get("duration") or 0) for t in tracks]
            self._cond.notify()
        if tracks and self._thread is None:
            self._thread = threading.Thread(target=self._run, name="loudness", daemon=True)
            self._thread.start()

    def _run(self):
        while True:
            with self._cond:
                self._cond.wait_for(lambda: self._todo or self._closed)
                if self._closed:
                    break
                path, seconds = self._todo.pop(0)
            done, lufs = self.meter.get(path, seconds)
            try:
                if done:  # sonst abgebrochen: beim nächsten Abspielen neu
                    self.measured.emit(path, lufs)
            except RuntimeError:
                break  # Programm inzwischen beendet
        self.meter.close()

    def free(self, path):
        """Datei wird gleich beschrieben oder umbenannt."""
        with self._cond:
            self._todo = [t for t in self._todo if os.path.normcase(t[0]) != os.path.normcase(path)]
        self.meter.free(path)

    def close(self):
        with self._cond:
            self._closed = True
            self._cond.notify()
        self.meter.free()
        if self._thread:
            self._thread.join(3)


class Player(QObject):
    track_changed = Signal(object)      # neuer aktueller Track (dasselbe Dict wie in der Liste)
    position_changed = Signal(float, float)  # Position, Dauer (Sekunden)
    state_changed = Signal(bool)        # spielt?
    error = Signal(str)
    seeked = Signal()
    user_played = Signal()              # der Nutzer hat selbst etwas gestartet (nicht: automatisch fortgesetzt)
    queue_finished = Signal(object)     # letzter Titel lief bis zum Ende

    def __init__(self, parent=None, volume=0.7, level=False):
        super().__init__(parent)
        self._volume, self._gain, self._goal = volume, 1.0, 1.0
        self.level, self._known = level, {}  # gleich laut? {Pfad: LUFS} dieser Sitzung
        self.leveler = Leveler(self)
        self.leveler.measured.connect(self._on_measured)
        self._glide = QTimer(self, interval=40)  # sanft nachregeln, wenn die Messung erst beim Spielen fertig wird
        self._glide.timeout.connect(self._glide_step)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(volume)
        self._avoid_deadlock()
        self.mp = QMediaPlayer(self)
        self.mp.setAudioOutput(self.audio)
        self._devices = QMediaDevices(self)  # Kopfhörer an-/abgesteckt: zum neuen Standardgerät wechseln
        self._devices.audioOutputsChanged.connect(
            lambda: self.audio.setDevice(QMediaDevices.defaultAudioOutput()))
        self.queue = []
        self.index = -1
        self.loop_mode = "off"
        self._pending_seek = None
        self._pending_pause = False
        self._auto = False      # ist der Titel von selbst an der Reihe?
        self.user_started = False
        self.user_played.connect(self._on_user_played)
        self.mp.positionChanged.connect(self._on_position)
        self.mp.playbackStateChanged.connect(
            lambda s: self.state_changed.emit(s == QMediaPlayer.PlayingState))
        self.mp.mediaStatusChanged.connect(self._on_status)
        self.mp.errorOccurred.connect(lambda _e, msg: self.error.emit(msg or "Wiedergabefehler"))

    def _avoid_deadlock(self):
        """Beim Stoppen löst der Audio-Thread von Qt seine Verbindungen zu `audio`. PySide sieht dabei beim
        ersten Mal nach, ob Python `disconnectNotify` überschreibt, und braucht dafür den GIL — während Qt
        eine Sperre hält. Wartet der GUI-Thread gerade auf diese Sperre, hängt das Programm für immer.
        Einmal hier verbinden und lösen: PySide merkt sich die Antwort, der Audio-Thread kommt ohne GIL aus."""
        def nothing(*_args):
            pass
        self.audio.volumeChanged.connect(nothing)
        self.audio.volumeChanged.disconnect(nothing)

    def _on_user_played(self):
        self.user_started = True

    # --- Zustand ---
    @property
    def current(self):
        return self.queue[self.index] if 0 <= self.index < len(self.queue) else None

    def is_playing(self):
        return self.mp.playbackState() == QMediaPlayer.PlayingState

    def is_paused(self):
        return self.mp.playbackState() == QMediaPlayer.PausedState

    def position(self):
        return self.mp.position() / 1000.0

    def resume_position(self):
        """Wie position(), aber richtig, solange ein Startpunkt noch nicht angesprungen ist."""
        return self.position() if self._pending_seek is None else self._pending_seek

    def duration(self):
        d = self.mp.duration() / 1000.0
        if d <= 0 and self.current:
            d = float(self.current.get("duration") or 0)
        return d

    # --- Steuerung ---
    def play_queue(self, tracks, index, start=0.0, paused=False):
        self.queue = list(tracks)
        self._load(index, start, paused)

    def _load(self, index, start=0.0, paused=False, auto=False):
        if not 0 <= index < len(self.queue):
            return
        self.index = index
        track = self.queue[index]
        self._pending_seek = start if start > 0 else None
        self._pending_pause = paused
        self._auto = auto
        self._level_track(track)
        self.mp.setSource(QUrl.fromLocalFile(track["path"]))
        if paused:
            self.mp.pause()
        else:
            self.mp.play()
        self.track_changed.emit(track)

    def toggle(self):
        if self.current is None:
            return
        if self.is_playing():
            self.mp.pause()
        else:
            self.mp.play()
            self.user_played.emit()

    def stop(self):
        self.mp.stop()

    def next(self, auto=False):
        if not self.queue:
            return
        if auto and self.loop_mode == "one":
            self._load(self.index)
            return
        nxt = self.index + 1
        if nxt >= len(self.queue):
            if auto and self.loop_mode != "all":
                self.queue_finished.emit(self.current)
                self.mp.stop()
                return
            nxt = 0
        self._load(nxt, auto=auto)
        if not auto:
            self.user_played.emit()

    def previous(self):
        if not self.queue:
            return
        if self.position() > 3:
            self.seek(0)
            return
        self._load((self.index - 1) % len(self.queue))
        self.user_played.emit()

    def extend_queue(self, tracks):
        """Vollständige Liste nachreichen, ohne den laufenden Titel zu stören."""
        for i, t in enumerate(tracks):
            if t is self.current:
                self.queue, self.index = list(tracks), i
                return

    def update_track(self, track):
        """Geänderte Tags/Bewertung in die Queue übernehmen (der Ordner kann neu geladen sein)."""
        norm = os.path.normcase(os.path.normpath(track["path"]))
        for t in self.queue:
            if t is not track and os.path.normcase(t["path"]) == norm:
                t.update(track)

    def seek(self, seconds):
        self.mp.setPosition(int(max(0.0, seconds) * 1000))
        self.seeked.emit()
        if self.is_playing():
            self.user_played.emit()

    def set_volume(self, value):
        self._volume = max(0.0, min(1.0, value))
        self._apply_volume()

    # --- alle Titel gleich laut ---
    def set_level(self, on):
        if on != self.level:
            self.level = on
            if self.current:
                self._level_track(self.current)
            else:
                self._gain = self._goal = 1.0
                self._apply_volume()

    def _apply_volume(self):
        self.audio.setVolume(min(1.0, self._volume * self._gain))

    def _level_track(self, track):
        """Vor dem ersten Ton: bekannte Lautheit einstellen, sonst die übliche, bis die Messung da ist."""
        self._glide.stop()
        self._gain = self._goal = loudness.factor(self._known.get(track["path"])) if self.level else 1.0
        self._apply_volume()
        if self.level:
            coming = self.queue[self.index:self.index + 1 + AHEAD]
            if self.loop_mode == "all" and len(coming) <= AHEAD:
                coming = coming + self.queue[:1]
            self.leveler.want([t for t in coming if t["path"] not in self._known])
        else:
            self.leveler.want([])

    def _on_measured(self, path, lufs):
        self._known[path] = lufs
        if self.level and self.current and self.current["path"] == path:
            self._goal = loudness.factor(lufs)
            if self.is_playing():
                self._glide.start()
            else:
                self._gain = self._goal
                self._apply_volume()

    def _glide_step(self):
        self._gain += (self._goal - self._gain) * 0.25
        if abs(self._goal - self._gain) < 0.01:
            self._gain = self._goal
            self._glide.stop()
        self._apply_volume()

    def cycle_loop(self):
        self.loop_mode = LOOP_MODES[(LOOP_MODES.index(self.loop_mode) + 1) % len(LOOP_MODES)]
        return self.loop_mode

    @contextlib.contextmanager
    def release_file(self, path, new_path=None):
        """Wie engine.free_file: spielende Datei kurz freigeben (Windows-Sperre beim Umbenennen/
        Tag-Schreiben), danach am (neuen) Pfad an derselben Stelle weiterspielen."""
        self.leveler.free(path)
        cur = self.current
        active = cur is not None and os.path.normcase(os.path.abspath(cur["path"])) == \
            os.path.normcase(os.path.abspath(path))
        if not active:
            yield
            return
        pos, was_playing = self.resume_position(), self.is_playing()
        if self.mp.mediaStatus() == QMediaPlayer.LoadingMedia:  # zweites Schreiben kurz nach dem ersten
            was_playing = not self._pending_pause
            self._finish_loading()
            if self.current is not cur:  # ließ sich nicht abspielen, inzwischen läuft der nächste
                yield
                return
        self.mp.setSource(QUrl())  # Handle freigeben
        try:
            yield
        finally:
            target = new_path if new_path and os.path.exists(new_path) else path
            if os.path.exists(target):
                cur["path"] = target
                self._load(self.index, start=pos, paused=not was_playing)

    # --- intern ---
    def _finish_loading(self, patience=3.0):
        """Mitten im Laden gibt Qt die Datei erst frei, wenn seine Ereignisse drankommen; bloßes Warten hilft da nicht."""
        end = time.monotonic() + patience
        while self.mp.mediaStatus() == QMediaPlayer.LoadingMedia and time.monotonic() < end:
            QCoreApplication.processEvents(QEventLoop.ExcludeUserInputEvents, 20)

    def _on_position(self, ms):
        self.position_changed.emit(ms / 1000.0, self.duration())

    def _on_status(self, status):
        if status in (QMediaPlayer.LoadedMedia, QMediaPlayer.BufferedMedia) and self._pending_seek:
            self.mp.setPosition(int(self._pending_seek * 1000))
            self._pending_seek = None
        elif status == QMediaPlayer.EndOfMedia:
            self.next(auto=True)
        elif status == QMediaPlayer.InvalidMedia:
            self.error.emit("Datei kann nicht abgespielt werden")
            if self._auto and self.index + 1 < len(self.queue):  # fehlt eine Datei, geht es mit der nächsten weiter
                QTimer.singleShot(0, self, lambda broken=self.current: self.next(auto=True) if self.current is broken else None)
