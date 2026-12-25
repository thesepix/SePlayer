"""Merkt, wenn sich Ordner auf der Platte ändern: neue, gelöschte, umbenannte und geänderte Dateien.

Geschaut wird alle paar Sekunden im Hintergrund, statt sich vom System benachrichtigen zu lassen: dafür
müsste der Player die Ordner offen halten, und unter Windows ließen sie sich dann im Explorer oft nicht
mehr umbenennen oder verschieben. Auf Netzlaufwerken kommen solche Meldungen außerdem unzuverlässig an."""
import os
import time

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal

from seplayer import tags as taglib

from .jobs import send
from .library import list_subfolders
from .models import scan_folder


def dir_time(path):
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return None


def file_sign(path):
    try:
        s = os.stat(path)
        return s.st_mtime_ns, s.st_size
    except OSError:
        return None


class _Signals(QObject):
    done = Signal(object)


class _Look(QRunnable):
    """Ein Durchgang im Hintergrund. Liest nur und fasst nichts von der Oberfläche an."""

    def __init__(self, gen, roots, recursive, dirs, seen, signs, shown, tree):
        super().__init__()
        self.setAutoDelete(False)
        self.signals = _Signals()
        self.gen, self.roots, self.recursive = gen, roots, recursive
        self.dirs, self.seen, self.signs, self.shown, self.tree = dirs, seen, signs, shown, tree
        self.cancelled = False
        self.folders = {}    # Ordner im Baum, die sich geändert haben -> ihre Unterordner jetzt
        self.settled = True  # False: gerade wird noch kopiert, gleich nochmal schauen
        self.files = None    # neue Dateiliste, wenn sich etwas geändert hat
        self.fresh = {}      # Pfad -> neu gelesene Titel

    def run(self):
        start = time.monotonic()
        try:
            self._tree()
            if self.roots:
                self._files()
        finally:
            self.took = time.monotonic() - start
            send(self.signals, "done", self)

    def _tree(self):
        now = {}
        for path, old in self.tree.items():
            if self.cancelled:
                return
            new = dir_time(path)
            if new is None:
                continue  # weg oder gerade nicht erreichbar: das zeigt der Ordner darüber
            if new != old:
                try:
                    self.folders[path] = list_subfolders(path)
                except OSError:
                    continue
            now[path] = new
        self.tree = now

    def _files(self):
        # Laufwerk abgezogen, Ordner weg: die Liste stehen lassen
        if any((r in self.dirs or not self.recursive) and not os.path.isdir(r) for r in self.roots):
            return
        if self.recursive:
            now = {d: dir_time(d) for d in self.dirs}
            if now == self.dirs:
                self.seen = now
                return
            if now != self.seen:
                self.seen, self.settled = now, False
                return
            self.dirs = {}
            files = []
            for root in self.roots:
                files += scan_folder(root, True, lambda: self.cancelled, self.dirs)
            files = list(dict.fromkeys(files))
            changed = set()
        else:
            files = scan_folder(self.roots[0])
            now = {f: file_sign(f) for f in files}
            changed = {f for f in files if f in self.signs and self.signs[f] != now[f]}
            if now.keys() == self.shown and not changed:
                self.seen = self.signs = now
                return
            if now != self.seen:
                self.seen, self.settled = now, False
                return
            self.signs = now
        for f in files:
            if self.cancelled:
                return
            if f in changed or f not in self.shown:
                self.fresh[f] = taglib.read_metadata(f)
        if self.fresh or self.shown - set(files):
            self.files = files


class FolderWatch(QObject):
    folders_changed = Signal(object)        # {Ordner: Unterordner}
    files_changed = Signal(object, object)  # alle Pfade in Reihenfolge, {Pfad: neu gelesener Titel}

    EVERY_MS, SOON_MS = 2000, 700

    def __init__(self, shown, tree_dirs, ready, parent=None):
        """shown() -> angezeigte Pfade, tree_dirs() -> Ordner im Baum, ready() -> darf man jetzt ändern?"""
        super().__init__(parent)
        self._shown, self._tree_dirs, self._ready = shown, tree_dirs, ready
        self._gen, self._job, self._stopped = 0, None, False
        self._roots, self._recursive = [], False
        self._dirs, self._seen, self._signs, self._tree = {}, None, {}, {}
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self.look)
        self._timer.start(self.EVERY_MS)

    def watch(self, roots, recursive, dirs):
        """Neue Liste ist fertig geladen. `dirs`: Ordner -> Änderungszeit VOR dem Einlesen."""
        self._gen += 1
        self._roots, self._recursive, self._dirs = list(roots), recursive, dirs
        self._seen, self._signs = None, {}
        self._timer.start(self.SOON_MS)

    def pause(self):
        """Es wird gerade eine andere Liste geladen: Ergebnisse für die alte nicht mehr übernehmen."""
        self._gen += 1
        self._roots = []

    def stop(self):
        self._stopped = True
        self._timer.stop()
        if self._job:
            self._job.cancelled = True

    def note(self, path):
        """Wir haben die Datei selbst geändert, das ist keine Neuigkeit."""
        if path in self._signs:
            self._signs = {**self._signs, path: file_sign(path)}

    def look(self):
        if self._job or self._stopped:
            return
        if not self._ready():
            self._timer.start(self.SOON_MS)
            return
        tree = {d: self._tree.get(d) for d in self._tree_dirs()}
        self._sent = self._signs
        self._job = _Look(self._gen, self._roots, self._recursive, self._dirs, self._seen, self._signs,
                          set(self._shown()) if self._roots else set(), tree)
        self._job.signals.done.connect(self._on_done)
        QThreadPool.globalInstance().start(self._job)

    def _on_done(self, job):
        self._job = None
        if self._stopped:
            return
        wait, rest = self.EVERY_MS, 20  # langsames Laufwerk: seltener schauen
        if not self._ready():
            wait = self.SOON_MS  # inzwischen wird bearbeitet: verwerfen, der nächste Durchgang findet es wieder
        else:
            self._tree = job.tree
            if job.folders:
                self.folders_changed.emit(job.folders)
            if job.gen == self._gen and self._signs is self._sent:
                self._dirs, self._seen, self._signs = job.dirs, job.seen, job.signs
                if job.files is not None:
                    self.files_changed.emit(job.files, job.fresh)
            if not job.settled:
                wait, rest = self.SOON_MS, 1  # Neues ist schon bemerkt, darauf wartet der Nutzer
        self._timer.start(max(wait, round(job.took * 1000 * rest)))
