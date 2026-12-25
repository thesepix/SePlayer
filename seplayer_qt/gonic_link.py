"""Verbindet die Oberfläche mit seplayer.gonic: wann gemeldet wird, wie ein Angebot abgespielt wird,
Lieblingsalben, Playlists und Sterne."""
import os
import threading
import time
from dataclasses import replace

from PySide6.QtCore import QObject, QTimer, Signal

from seplayer import gonic
from seplayer import tags as taglib

from .collection import album_folder

NOW_AFTER = 5     # Sekunden, bis „läuft gerade“ gemeldet wird: Durchklicken zählt nicht
LISTS_EVERY = 20  # Sekunden: öfter fragt das Zurückkehren ins Fenster nicht nach


class GonicLink(QObject):
    heard = Signal(object, float)           # Titel, Beginn: gilt als gehört (auch ohne Musikserver)
    offer_changed = Signal(object)          # gonic.Offer oder None
    continued = Signal(str)                 # angenommen: dieser Titel spielt jetzt
    lists_changed = Signal()                # Lieblingsalben oder Playlists neu (auch leer: ausgeschaltet)
    upload_changed = Signal(str, bool)      # Sterne übertragen: Stand als Satz, läuft noch?
    stars_missing = Signal(object)          # {Datei: Sterne}, die nur der Server hat
    _uploaded = Signal(object, str, bool)   # aus dem Hintergrund: Upload, Stand, läuft noch?
    recent_found = Signal(object)           # Ordner der zuletzt gehörten Alben von allen Geräten
    rescued = Signal(int, int)              # umbenannte Titel, die wieder in ihren Playlists stehen; Alben mit Herz
    refreshed = Signal()                    # der Server hat Herzen und Playlists geliefert
    failed = Signal(str)                    # etwas, das der Nutzer wollte, ging nicht
    _answer = Signal(object, object, object, object, bool)  # Sync, was dann, Ergebnis, Fehler, leise?
    _found = Signal(object, object)         # aus dem Hintergrund: Sync, Angebot
    _loaded = Signal(object, object)        # aus dem Hintergrund: Angebot, Titel

    def __init__(self, player, parent=None):
        super().__init__(parent)
        self.player, self.sync, self.offer = player, None, None
        self._heard, self._heard_track, self._heard_at = 0.0, None, 0.0  # wirklich gehörte Sekunden, Titel, Beginn
        self._last_pos, self._counted, self._told = 0.0, False, False
        self._ended = False      # Queue zu Ende: das Stoppen danach ist keine Pause
        self._accepting = None
        self.albums, self.playlists, self.artists = [], [], []
        self.artist_folders = {}  # Künstler-ID -> Ordner, wenn er in den Tags anders heißt (merkt das Fenster)
        self.skip = lambda listed: False  # Playlists, die nicht in die Liste gehören
        self.watch = lambda listed: False  # davon beim Umbenennen trotzdem zu retten
        self._changing = 0       # Änderungen unterwegs: bis dahin gilt, was der Nutzer angeklickt hat
        self._by_path = {}       # Ordner -> Album; bei CD1/CD2 auch der Ordner darüber
        self._artist_by_path = {}
        self._lists_at, self._lists_ok = None, False  # zuletzt gefragt / schon einmal geklappt
        self.lists_error = ""    # warum Herzen und Playlists gerade nicht da sind
        self._upload = None
        self._uploaded.connect(self._on_uploaded)
        self._answer.connect(self._on_answer)
        self._soon = QTimer(self, singleShot=True, interval=700)  # schnelles Weiterklicken = eine Meldung
        self._soon.timeout.connect(self._report)
        self._tick = QTimer(self, interval=30000)
        self._tick.timeout.connect(self._on_tick)
        self._found.connect(self._on_found)
        self._loaded.connect(self._on_loaded)
        player.track_changed.connect(self._on_track)
        player.position_changed.connect(self._on_position)
        player.state_changed.connect(self._on_state)
        player.seeked.connect(self._soon.start)
        player.user_played.connect(self._on_user_played)
        player.queue_finished.connect(self._on_finished)

    # --- Einrichten ---
    def configure(self, cfg):
        """Mit gespeicherten Einstellungen (neu) starten; ausgeschaltet läuft gar nichts."""
        self.close()
        if gonic.is_ready(cfg):
            self.sync = sync = gonic.Sync(cfg, lambda offer: self._found.emit(sync, offer))
            sync.shelf.skip, sync.shelf.watch = self.skip, self.watch
            if self.player.is_playing() and self.player.user_started:
                sync.user_played()
                self._soon.start()
            else:
                sync.check()
            self._tick.start()
            self.lists_changed.emit()
            self.refresh_lists(now=True)

    def close(self, timeout=2.0):
        self._tick.stop()
        self._soon.stop()
        self.cancel_upload()
        sync, self.sync = self.sync, None
        if sync:
            self._report(sync)
            sync.stop(timeout)
            self._changing = 0
            self._set_lists([], [], [])
            self._lists_at, self._lists_ok, self.lists_error = None, False, ""
        self._set_offer(None)

    # --- Melden ---
    def _report(self, sync=None, just_paused=False):
        sync, p = sync or self.sync, self.player
        if sync and p.current and not self._ended and (p.is_playing() or p.user_started):
            start = max(0, p.index - gonic.QUEUE_BEFORE)
            queue = [t["path"] for t in p.queue[start:p.index + gonic.QUEUE_AFTER + 1]]
            sync.report(p.current["path"], p.resume_position(), queue, p.is_playing(), just_paused)

    def _on_tick(self):
        if self.sync and self.sync.needs_check():
            self.sync.check()
        if self.sync:
            self.sync.retry_ratings()
        if not self._lists_ok:  # Server war weg
            self.refresh_lists()
        if self.player.is_playing():
            self._report()

    def _on_position(self, position, duration):
        """Als gehört gilt ein Titel nach der Hälfte, spätestens nach vier Minuten (Regel von ListenBrainz).
        Gezählt wird, was wirklich lief; Springen zählt nicht."""
        step, self._last_pos = position - self._last_pos, position
        if self._counted or not self.player.is_playing() or not 0 < step < 2:
            return
        if not self._heard:
            self._heard_at = time.time()
        self._heard += step
        track = self._heard_track
        if self.sync and track and not self._told and self._heard >= NOW_AFTER:
            self._told = True
            if track.get("title") and track.get("artist"):
                self.sync.playing(track["path"])
        if track and duration > 0 and self._heard >= min(duration / 2, 240):
            self._counted = True
            self.heard.emit(track, self._heard_at)
            if self.sync and track.get("title") and track.get("artist"):  # „Unbekannt“ hilft dort niemandem
                self.sync.listened(track["path"], self._heard_at)

    def _on_track(self, track):
        # derselbe Titel mittendrin: die Datei wurde nur kurz zum Schreiben freigegeben
        if track is not self._heard_track or self.player.resume_position() < 1:
            self._heard, self._counted, self._told, self._heard_track = 0.0, False, False, track
        self._ended = False
        self._soon.start()

    def _on_state(self, playing):
        if playing:
            self._ended = False
            if self.player.user_started:  # beim Klick war die Datei vielleicht noch nicht geladen (schlafende Platte)
                self._soon.start()
        elif self.player.is_paused():  # nicht beim kurzen Stoppen für einen Titelwechsel
            self._report(just_paused=True)

    def _on_finished(self, track):
        self._ended = True
        self._soon.stop()
        if self.sync:
            self.sync.finished(track["path"])

    # --- Angebot ---
    def _on_user_played(self):
        self._accepting = None
        if self.sync:
            self.sync.user_played()
            self._soon.start()
        self._set_offer(None)

    def window_activated(self):
        if self.sync and not self.player.is_playing():
            self.sync.check()
        self.refresh_lists()

    def _on_found(self, sync, offer):
        if sync is self.sync and not (offer and sync.armed):  # armed: der Nutzer hat inzwischen selbst abgespielt
            self._set_offer(offer)

    def _set_offer(self, offer):
        if offer is not self.offer:
            self.offer = offer
            self.offer_changed.emit(offer)

    def dismiss(self):
        if self.offer and self.sync:
            self.sync.dismiss(self.offer, self.player.is_playing())
        self._set_offer(None)

    def accept(self):
        """Titel im Hintergrund einlesen, dann abspielen — außer der Nutzer startet inzwischen selbst etwas."""
        offer = self.offer
        if offer and self._accepting is not offer:
            self._accepting = offer
            threading.Thread(target=lambda: self._loaded.emit(offer, [taglib.read_metadata(p) for p in offer.paths]),
                             daemon=True).start()

    def _on_loaded(self, offer, tracks):
        if offer is self._accepting:
            self.player.play_queue(tracks, offer.index, start=offer.position)
            self.player.user_played.emit()
            self.continued.emit(tracks[offer.index]["path"])

    # --- Sterne ---
    def rate(self, track):
        """Nach dem Schreiben in die Datei: gonic liest Bewertungen nicht aus den Dateien."""
        if self.sync:
            self.sync.rate(track["path"], track["rating"])

    def moved(self, paths):
        """Dateien wurden umbenannt: {alt: neu}."""
        if self.sync:
            self.sync.moved(paths)

    def uploading(self):
        return self._upload is not None

    def upload_ratings(self):
        """Alle Sterne aus dem Musikordner übertragen, in einem eigenen Thread (kann Minuten dauern)."""
        if not self.sync or self._upload:
            return
        shown = time.monotonic()

        def progress():
            nonlocal shown
            if time.monotonic() - shown > 0.3 or upload.waiting:
                shown = time.monotonic()
                wait = (" Der Server antwortet gerade nicht, gleich neuer Versuch …" if upload.waiting else
                        " Großer Ordner: Titel werden einzeln gesucht …" if upload.searching else "")
                self._uploaded.emit(upload, f"Sterne übertragen: {upload.checked} Titel geprüft, "
                                            f"{upload.sent} übertragen …{wait}", True)

        def work():
            try:
                upload.run()
                text = ("Abgebrochen. " if upload.cancelled else "Fertig. ") + upload.summary()
            except gonic.GonicError as exc:
                text = f"{exc} Bis dahin: {upload.summary()} Ein neuer Versuch macht dort weiter."
            except Exception as exc:  # unerwartete Antwort
                text = f"Das Übertragen ist fehlgeschlagen ({exc}). Bis dahin: {upload.summary()}"
            try:
                self._uploaded.emit(upload, text, False)
            except RuntimeError:
                pass  # Programm inzwischen beendet
        upload = self._upload = gonic.Upload(self.sync.client.with_timeout(gonic.UPLOAD_TIMEOUT),
                                             self.sync.library.root, progress)
        self.upload_changed.emit("Sterne werden übertragen …", True)
        threading.Thread(target=work, daemon=True).start()

    def cancel_upload(self):
        if self._upload:
            self._upload.cancelled = True

    def _on_uploaded(self, upload, text, running):
        if upload is self._upload:
            if not running:
                self._upload = None
            self.upload_changed.emit(text, running)
            if not running and upload.missing:
                self.stars_missing.emit(upload.missing)

    # --- Lieblingsalben und Playlists ---
    def run(self, work, then, changes=False, quiet=False):
        """`work(shelf)` im Hintergrund, danach hier `then(Ergebnis)`; Fehler meldet `failed`."""
        sync = self.sync
        if sync:
            sync.submit(lambda: work(sync.shelf), lambda result, error: self._answer.emit(sync, then, result, error, quiet),
                        changes)

    def _on_answer(self, sync, then, result, error, quiet):
        if sync is not self.sync:
            return  # inzwischen ausgeschaltet oder anderer Server
        if error is None:
            then(result)
        elif not quiet:
            self.failed.emit(str(error))

    def refresh_lists(self, now=False):
        """Im Hintergrund nachsehen, was am Handy geändert wurde."""
        if self.sync and (now or self._lists_at is None or time.monotonic() - self._lists_at > LISTS_EVERY):
            self._lists_at = time.monotonic()
            folders, sync = dict(self.artist_folders), self.sync

            def work(shelf):
                hearts = playlists = None
                try:
                    hearts = shelf.hearts(folders)
                    playlists = shelf.playlists()
                    titles, albums = shelf.repair(sync.follow, hearts[0])
                    if titles or albums:
                        hearts, playlists = shelf.hearts(folders), shelf.playlists()
                        self.rescued.emit(titles, albums)
                except gonic.GonicError as exc:
                    return hearts, playlists, str(exc)
                except Exception as exc:  # unerwartete Antwort
                    return hearts, playlists, f"Unerwartete Antwort vom Server ({exc})."
                return hearts, playlists, ""
            self.run(work, self._on_refreshed, quiet=True)
            self.run(lambda shelf: shelf.recent(), self.recent_found.emit, quiet=True)

    @property
    def lists_note(self):
        """Was statt der Herzen dasteht, solange der Server sie nicht geliefert hat; sonst leer."""
        if not self.sync or self._lists_ok:
            return ""
        return f"Noch nicht geladen: {self.lists_error} Es wird weiter versucht." if self.lists_error else "Lade vom Musikserver …"

    def _on_refreshed(self, answer):
        hearts, playlists, error = answer
        if error:
            old, self.lists_error = self.lists_error, error
            if hearts and not self._changing:  # die Herzen sind da, nur die Playlists nicht
                self._set_lists(hearts[0], self.playlists, hearts[1])
                self._lists_ok, self.lists_error = False, error
            elif error != old:
                self.lists_changed.emit()
            return
        self.lists_error, lists = "", (*hearts, playlists)
        self._lists_ok = True
        if not self._changing:
            albums, artists, playlists = lists
            self._set_lists(albums, playlists, artists)
        self.refreshed.emit()

    def mark(self, playlist, paths, on):
        """Häkchen sofort zeigen; was der Server daraus macht, kommt mit der Antwort."""
        files = {os.path.normcase(p) for p in paths}
        for i, p in enumerate(self.playlists):
            if p.id == playlist.id:
                new = p.paths | files if on else p.paths - files
                lists = list(self.playlists)
                lists[i] = replace(p, paths=new, count=p.count + len(new) - len(p.paths))
                self._set_lists(self.albums, lists)

    def _set_lists(self, albums, playlists, artists=None):
        self._lists_ok = True
        self.albums, self.playlists = albums, playlists
        self._by_path = {os.path.normcase(p): a for a in reversed(albums) if a.path
                         for p in (album_folder(a.path), a.path)}
        if artists is not None:
            self.artists = artists
            self._artist_by_path = {os.path.normcase(a.path): a for a in artists if a.path}
        self.lists_changed.emit()

    def loved(self, path):
        """Das Lieblingsalbum zu diesem Ordner oder None."""
        return self._by_path.get(os.path.normcase(os.path.normpath(path))) if path else None

    def artist_loved(self, path):
        return self._artist_by_path.get(os.path.normcase(os.path.normpath(path))) if path else None

    def love(self, paths, on, then, quiet=False):
        """Herz für ein Album: ein Ordner oder die Liste seiner CD-Ordner."""
        paths = [paths] if isinstance(paths, str) else paths

        def done(albums):
            self._set_lists(albums, self.playlists)
            then()
        self.run(lambda shelf: shelf.star_folders(paths, on), done, changes=True, quiet=quiet)

    def love_artist(self, path, names, on, then, quiet=False):
        """Herz für einen Künstler; `names()` liefert die möglichen Namen (läuft im Hintergrund)."""
        folders = dict(self.artist_folders)
        known = self.artist_loved(path)

        def work(shelf):
            if known and not on:
                shelf.client.star_artist(known.id, False)
                found = known.id
            else:
                found = shelf.star_artist(names(), on)
            folders[found] = path
            return found, shelf.hearts(folders)

        def done(answer):
            found, (albums, artists) = answer
            self.artist_folders[found] = path
            self._set_lists(albums, self.playlists, artists)
            then()
        self.run(work, done, changes=True, quiet=quiet)

    def unlove(self, album, then):
        def done(albums):
            self._set_lists(albums, self.playlists)
            then()
        self.run(lambda shelf: shelf.unstar_id(album.id), done, changes=True)

    def unlove_artist(self, artist_id, then):
        """Künstler ohne Ordner auf diesem Rechner."""
        folders = dict(self.artist_folders)

        def work(shelf):
            shelf.client.star_artist(artist_id, False)
            return shelf.hearts(folders)

        def done(answer):
            self._set_lists(answer[0], self.playlists, answer[1])
            then()
        self.run(work, done, changes=True)

    def change_playlist(self, work, then):
        """`work(shelf)` ändert eine Playlist; die Liste der Playlists wird danach neu gelesen."""
        def both(shelf):
            try:
                result, error = work(shelf), None
            except gonic.GonicError as exc:
                result, error = None, exc
                if exc.kind != "server":
                    return None, exc, None
            try:
                return result, error, shelf.playlists()
            except gonic.GonicError:  # geändert ist es, nur das Nachlesen ging nicht
                return result, error, None

        def done(answer):
            result, error, playlists = answer
            self._changing = max(0, self._changing - 1)
            if not self._changing:
                if playlists is None:
                    self.refresh_lists(now=True)  # Häkchen zurücknehmen, sobald der Server wieder da ist
                    self._lists_ok = False
                else:
                    self._set_lists(self.albums, playlists)
            if error is not None:
                self.failed.emit(str(error))
            else:
                then(result)

        if self.sync:
            self._changing += 1
            self.run(both, done, changes=True)
