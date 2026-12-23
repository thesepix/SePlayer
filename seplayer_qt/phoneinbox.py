"""Holt Sterne und Genres vom Handy ab (seplayer.inbox): wann und in welchem Thread."""
import threading

from PySide6.QtCore import QObject, QTimer, Signal

from seplayer import gonic, inbox

EVERY = 120  # Sekunden: so oft wird auch ohne Anlass nachgesehen


class PhoneInbox(QObject):
    """Eine Runde: Playlists lesen (Hintergrund), in die Dateien schreiben (hier), Erledigtes leeren (Hintergrund)."""
    note = Signal(str)
    _back = Signal(object, object, object)  # Runde, Ergebnis, Fehler

    def __init__(self, parent=None):
        super().__init__(parent)
        self.apply = lambda changes: set()  # {Datei: {Feld: Wert}} schreiben; liefert, was nicht ging
        self.new_folder = lambda: None
        self._sync = self._client = self._round = None
        self._gaps = False    # am Anfang einmal: früher am Handy vergebene Sterne bei der neuen Musik nachtragen
        self._seen = {}       # diese Alben kennt der Server mit allen Sternen
        self._failed = set()  # davon weiß der Nutzer schon
        self._soon = QTimer(self, singleShot=True, interval=1500)
        self._soon.timeout.connect(self._start)
        self._tick = QTimer(self, interval=EVERY * 1000)
        self._tick.timeout.connect(self.kick)
        self._back.connect(self._on_back)

    @property
    def running(self):
        return self._round is not None

    def configure(self, sync):
        self.stop()
        if sync:
            self._sync, self._client = sync, sync.client.with_timeout(gonic.LIST_TIMEOUT)
            self._gaps, self._seen = True, {}
            self._tick.start()
            self.kick()

    def stop(self):
        self._round = self._client = self._sync = None
        self._soon.stop()
        self._tick.stop()

    def kick(self):
        if self._client and not self._soon.isActive():
            self._soon.start()

    def _start(self):
        if self._round or not self._client:
            return
        client, root, folder = self._client, self._sync.library.root, self.new_folder() if self._gaps else None
        waiting = set(self._sync._ratings)  # hier geändert, der Server weiß es noch nicht
        seen = self._seen

        def work():
            post = inbox.pull(client, root)
            gaps, lost = (inbox.missing_stars(client, gonic.Library(client, root), folder, waiting | set(post.changes))
                          if folder else ({}, {}))
            try:
                lost.update(inbox.lost_stars(client, root, seen, waiting | set(post.changes)))
            except gonic.GonicError:
                pass  # beim nächsten Mal weiter; was vom Handy da ist, geht vor
            return "post", post, gaps, lost
        self._work(work)

    def _work(self, work):
        job = self._round = object()

        def run():
            try:
                result, error = work(), None
            except Exception as exc:  # beim nächsten Mal wieder; der Player läuft weiter
                result, error = None, exc
            try:
                self._back.emit(job, result, error)
            except RuntimeError:
                pass  # Programm inzwischen beendet
        threading.Thread(target=run, name="phone-inbox", daemon=True).start()

    def _on_back(self, job, result, error):
        if job is not self._round:
            return
        self._round = None
        if error is not None:
            if not (isinstance(error, gonic.GonicError) and error.kind == "offline"):
                self.note.emit(f"Vom Handy: {error}")
        elif result[0] == "post":
            _what, post, gaps, lost = result
            self._gaps = False
            for path, stars in lost.items():
                self._sync.rate(path, stars)
            changes = {p: {"rating": s} for p, s in gaps.items()}
            for path, fields in post.changes.items():
                changes[path] = {**changes.get(path, {}), **fields}
            failed = self.apply(changes) if changes else set()
            done = len(changes) - len(failed)
            if failed - self._failed:
                self.note.emit(f"Vom Handy: {len(failed)} Dateien ließen sich nicht ändern, neuer Versuch später")
            elif done:
                self.note.emit(f"Vom Handy übernommen: Sterne und Genres bei {done} Titel{'n' if done > 1 else ''}")
            self._failed = set(failed)
            if post.boxes:
                client = self._client
                self._work(lambda: ("clear", inbox.clear(client, post, failed)))
