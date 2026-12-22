"""Gleicht die DJ-Playlists fürs Handy ab (seplayer.djlists): wann, in welchem Thread, und die Auswahl der Tags."""
import threading

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QLabel, QScrollArea, QVBoxLayout, QWidget)

from seplayer import djlists, djtags, gonic

MANY = 25          # ab so vielen Titeln auf einmal wird gefragt
EVERY = 300        # Sekunden: so oft wird auch ohne Anlass nachgesehen


class DjSync(QObject):
    """Eine Runde: Playlists lesen (Hintergrund), Tags in die Dateien (hier), Playlists schreiben (Hintergrund)."""

    note = Signal(str, bool)            # Meldung für den Nutzer, läuft noch?
    _back = Signal(object, object, object)  # Runde, Ergebnis, Fehler
    _progress = Signal(object, str)

    def __init__(self, index, parent=None):
        super().__init__(parent)
        self.index, self.lists = index, djlists.DjLists()
        self.apply = lambda changes: set()  # {Datei: [(Tag, dazu?)]} schreiben; liefert, was nicht ging
        self.ask = lambda text: False
        self._client = self._library = None
        self._round, self._again, self._retry = None, False, False
        self._soon = QTimer(self, singleShot=True, interval=3000)
        self._soon.timeout.connect(self._start)
        self._tick = QTimer(self, interval=EVERY * 1000)
        self._tick.timeout.connect(self.kick)
        self._back.connect(self._on_back)
        self._progress.connect(lambda job, text: job is self._round and self.note.emit(text, True))

    @property
    def running(self):
        return self._round is not None

    def configure(self, sync):
        """`sync`: der laufende Abgleich oder None. Eigene Verbindung: große Listen dürfen lange dauern, und die
        Wiedergabe soll solange weiter gemeldet werden."""
        self.stop()
        if sync:
            self._client = sync.client.with_timeout(gonic.LIST_TIMEOUT)
            self._library = gonic.Library(self._client, sync.library.root)
            self.lists.use(f"{sync.client.user}@{sync.client.url}|{sync.library.root}")
            self._tick.start()
            self.kick()

    def stop(self):
        self._round = self._client = None
        self._soon.stop()
        self._tick.stop()

    def set_wants(self, wants):
        self.lists.wants = list(wants)
        self.lists.save()
        self.kick()

    def kick(self):
        """Etwas könnte sich geändert haben."""
        if self._client and self.lists.wants and not self._soon.isActive():
            self._soon.start()

    def _start(self):
        if self._round:
            self._again = True
        elif self._client and self.lists.wants and self.index.ready and not self.index.scanning:
            wants, known = list(self.lists.wants), dict(self.lists.known)
            client, library = self._client, self._library
            self._work(lambda job: ("pull", djlists.pull(client, library, wants, known)))

    def _work(self, work):
        job = self._round = object()

        def run():
            try:
                result, error = work(job), None
            except Exception as exc:  # auch eine unerwartete Antwort darf den Abgleich nicht stehen lassen
                result, error = None, exc
            try:
                self._back.emit(job, result, error)
            except RuntimeError:
                pass  # Programm inzwischen beendet
        threading.Thread(target=run, name="dj-lists", daemon=True).start()

    def _on_back(self, job, result, error):
        if job is not self._round:
            return
        if error is not None:
            quiet = isinstance(error, gonic.GonicError) and error.kind == "offline"
            self._finish("" if quiet else f"DJ-Playlists: {error}")
        elif result[0] == "pull":
            self._take(job, result[1])
        else:
            self._written(*result[1:])

    def _take(self, job, remotes):
        """Änderungen vom Handy in die Dateien, dann die Playlists nachziehen."""
        changes, dropped = {}, []
        for want, r in remotes.items():
            name = djlists.list_name(want)
            if r.deleted:
                dropped.append(want)
                self.lists.known.pop(want, None)
                self.note.emit(f"„{name}“ wurde am Handy gelöscht und wird nicht mehr abgeglichen. Die Tags bleiben.", False)
                continue
            fits = {djlists._key(p) for p in self.index.paths(want)}
            added = [p for p in r.added if djlists._key(p) not in fits]
            removed = [p for p in r.removed if djlists._key(p) in fits]
            if len(added) > MANY and not self.ask(
                    f"In der Playlist „{name}“ stehen {len(added)} Titel, die den DJ-Tag noch nicht haben. Den Tag in "
                    "diese Dateien schreiben?" + ("\n\nBei „Nein“ bleibt die Playlist, wie sie ist, und wird nicht abgeglichen."
                                                  if r.first else "\n\nBei „Nein“ kommen sie wieder aus der Playlist.")):
                added = []
                if r.first:
                    dropped.append(want)
                    continue
            if len(removed) > MANY and not self.ask(
                    f"Am Handy sind {len(removed)} Titel aus „{name}“ verschwunden. Auch in den Dateien den DJ-Tag "
                    "entfernen?\n\nBei „Nein“ kommen sie wieder in die Playlist."):
                removed = []
            for p in removed:
                changes.setdefault(p, []).insert(0, (want, False))
            for p in added:
                changes.setdefault(p, []).append((want, True))
        if job is not self._round:
            return  # während der Frage beendet oder umgestellt
        if dropped:
            self.lists.wants = [w for w in self.lists.wants if w not in dropped]
            self.lists.save()
        failed = self.apply(changes) if changes else set()
        self._retry = bool(failed)
        wants = [w for w in remotes if w in self.lists.wants
                 and not any(w == want for p in failed for want, _on in changes[p])]
        done = len(changes) - len(failed)
        if done:
            self.note.emit(f"Vom Handy übernommen: DJ-Tags bei {done} Titel{'n' if done > 1 else ''}", False)
        todo = {w: (remotes[w], self.index.paths(w)) for w in wants}
        client, library = self._client, self._library

        def work(job):
            out, again, unknown = {}, False, 0
            for want, (remote, paths) in todo.items():
                name = djlists.list_name(want)

                def progress(n, total, name=name):
                    if total > MANY and n % 20 == 0:
                        self._progress.emit(job, f"Playlist „{name}“ fürs Handy: {n} von {total} Titeln …")
                try:
                    done = djlists.push(client, library, want, remote, paths, progress, lambda: job is not self._round)
                except gonic.GonicError as exc:  # was schon geschrieben ist, muss gemerkt werden
                    if exc.kind == "server" and remote.id:  # vielleicht gelten Titel-IDs nicht mehr: neu nachlesen
                        out[want] = djlists.Known(remote.id, [], remote.entries)
                    return "push", out, again, unknown, exc
                if done is None:
                    again = True
                else:
                    out[want] = done[0]
                    unknown = max(unknown, done[1])
            return "push", out, again, unknown, None
        self._work(work)

    def _written(self, known, again, unknown, error):
        fresh = [w for w, k in known.items() if w not in self.lists.known or
                 [i for i, _p in k.entries] != [i for i, _p in self.lists.known[w].entries]]
        new = any(w not in self.lists.known for w in known)
        if any(self.lists.known.get(w) != k for w, k in known.items()):
            self.lists.known.update(known)
            self.lists.save()
        self._again = self._again or again
        text = ""
        if error is not None and error.kind != "offline":
            text = f"DJ-Playlists: {error}"
        elif new and fresh:
            text = f"{len(known)} DJ-Playlists sind am Server und damit am Handy" + (
                f", {unknown} Titel kennt der Server nicht" if unknown else "")
        self._finish(text)

    def _finish(self, text):
        self._round = None
        self.note.emit(text, False)
        again, self._again = self._again, False
        if again and not self._retry:
            self.kick()


class PhoneDialog(QDialog):
    """Welche DJ-Tags es am Handy als Playlist gibt."""

    def __init__(self, parent, index, wants):
        super().__init__(parent)
        self.setWindowTitle("DJ-Tags am Handy")
        self.resize(520, 600)
        hint = QLabel("Jeder angehakte Tag wird eine Playlist auf deinem Musikserver, zum Beispiel „DJ Breakcore New“. In "
                      "Tempus findest du sie bei den Playlists.\n\nEs geht in beide Richtungen: Legst du am Handy einen Titel in so "
                      "eine Playlist, schreibt SePlayer den Tag in die Datei. Nimmst du ihn heraus, entfernt SePlayer den Tag. "
                      "Das passiert, wenn SePlayer am PC läuft.")
        hint.setWordWrap(True)
        body = QWidget()
        lay = QVBoxLayout(body)
        self.boxes = {}
        tags = [t for t in index.known() if t.partition("/")[2] != "Mixed"]
        for group in djtags.GROUPS:
            tags += [t for t in (group, *(f"{group}/{s}" for s in ("New", "Classic", "B-Sides"))) if t not in tags]

        def order(tag):
            group, _sep, sub = tag.partition("/")
            return (group in djtags.ASIDE, group not in djtags.GROUPS, group.casefold(), sub != "",
                    djtags.SUBS.index(sub) if sub in djtags.SUBS else 9, sub.casefold())
        for tag in sorted({*tags, *wants}, key=order):
            count = len(index.paths(tag))
            box = QCheckBox(f"{tag.replace('/', ' ')}   ({count:,} Titel)".replace(",", ".").replace("&", "&&"))
            box.setChecked(tag in wants)
            self.boxes[tag] = box
            lay.addWidget(box)
        lay.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(body)
        foot = QLabel("Ohne Haken bleibt eine Playlist am Server stehen, wird aber nicht mehr abgeglichen. Sehr lange Playlists "
                      "können am Handy träge sein.")
        foot.setObjectName("hint")
        foot.setWordWrap(True)
        buttons = QDialogButtonBox()
        ok = buttons.addButton("Übernehmen", QDialogButtonBox.AcceptRole)
        ok.setDefault(True)
        buttons.addButton("Abbrechen", QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        out = QVBoxLayout(self)
        out.addWidget(hint)
        out.addWidget(area, 1)
        out.addWidget(foot)
        out.addWidget(buttons)

    def wants(self):
        return [t for t, box in self.boxes.items() if box.isChecked()]
