"""Startseite (Umbau, Etappe 1) und die Leiste Start/Suche/Bibliothek links oben.

Reihen mit Covern wie in „Lieblingsalben“ (`AlbumView`, nur nebeneinander statt umbrochen):
Zuletzt gehört (Ordner der zuletzt gespielten Titel), Neu (Ordner unter „Neue Musik“, die noch nicht fertig
bewertet sind, neueste zuerst), Lieblingsalben (vom Server) und Wiederentdecken (zufällige Ordner der Sammlung;
echte Vorschläge brauchen den Hörverlauf, den gibt es noch nicht lange)."""
import os
import random

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QListView, QPushButton, QScrollArea, QSizePolicy,
                               QStyle, QVBoxLayout, QWidget)

from seplayer import tags as taglib
from seplayer.gonic import Album

from .albums import COVER, PAD, TEXT_H, AlbumView

RECENT_MAX = 20     # gemerkte zuletzt gehörte Ordner
NEW_SHOWN = 24      # so viele unfertige Ordner zeigt „Neu“ höchstens
NEW_CHECKED = 80    # so viele der neuesten Ordner werden dafür angesehen
FIND_MAX = 30000    # Wiederentdecken: höchstens so viele Ordner sammeln
DEPTH = 5           # … und so tief unter dem Musikordner


def album_of(path, detail=None):
    """Ordner als Kachel: Name, darunter der übergeordnete Ordner (meist der Künstler) oder `detail`."""
    path = os.path.normpath(path)
    parent = os.path.basename(os.path.dirname(path))
    return Album(path, os.path.basename(path) or path, detail if detail is not None else parent, 0, path)


def remember_folder(recent, folder):
    """Ordner nach vorn; doppelte (auch anders geschrieben) fallen weg."""
    key = os.path.normcase(os.path.normpath(folder))
    out = [folder] + [p for p in recent if isinstance(p, str) and os.path.normcase(os.path.normpath(p)) != key]
    return out[:RECENT_MAX]


def audio_files(path):
    try:
        with os.scandir(path) as it:
            return [e.path for e in it if e.is_file() and taglib.is_audio_file(e.name)]
    except OSError:
        return []


def album_folders(roots, cancelled=lambda: False, limit=FIND_MAX, depth=DEPTH):
    """Ordner, die selbst Titel enthalten, mit ihrer Änderungszeit: [(Pfad, mtime)]."""
    found, todo = [], [(os.path.normpath(r), 0) for r in roots if r and os.path.isdir(r)]
    while todo and len(found) < limit:
        if cancelled():
            return []
        path, level = todo.pop()
        has_audio, newest, subdirs = False, 0.0, []
        try:
            with os.scandir(path) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if not e.name.startswith((".", "$")):
                                subdirs.append(e.path)
                        elif taglib.is_audio_file(e.name):
                            has_audio = True
                            newest = max(newest, e.stat().st_mtime)
                    except OSError:
                        continue
        except OSError:
            continue
        if has_audio:
            try:
                newest = max(newest, os.stat(path).st_ctime)  # Windows: Zeitpunkt, an dem der Ordner hierher kam
            except OSError:
                pass
            found.append((path, newest))
        if level < depth:
            todo.extend((d, level + 1) for d in sorted(subdirs, reverse=True))
    return found


def unfinished(folders, cancelled=lambda: False, shown=NEW_SHOWN, checked=NEW_CHECKED, read=taglib.read_rating):
    """Die neuesten Ordner, in denen noch Titel ohne Sterne liegen: [(Pfad, bewertet, alle)]."""
    out = []
    for path, _t in sorted(folders, key=lambda f: f[1], reverse=True)[:checked]:
        if cancelled():
            return []
        files = audio_files(path)
        rated = sum(1 for f in files if read(f) > 0)
        if files and rated < len(files):
            out.append((path, rated, len(files)))
            if len(out) >= shown:
                break
    return out


class _Signals(QObject):
    done = Signal(object)


class Job(QRunnable):
    """Führt `work(cancelled)` im Hintergrund aus und meldet das Ergebnis über `signals.done`."""

    def __init__(self, work):
        super().__init__()
        self.setAutoDelete(False)
        self.work, self.cancelled = work, False
        self.signals = _Signals()

    def run(self):
        result = self.work(lambda: self.cancelled)
        if not self.cancelled:
            self.signals.done.emit(result)


class Row(AlbumView):
    """Eine Reihe Kacheln nebeneinander, waagerecht rollbar."""

    def __init__(self, name):
        super().__init__()
        self.setFlow(QListView.LeftToRight)
        self.setWrapping(False)
        self.setResizeMode(QListView.Fixed)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        bar = self.style().pixelMetric(QStyle.PM_ScrollBarExtent)
        self.setFixedHeight(COVER + TEXT_H + 2 * PAD + 14 + bar)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName(name)

    def wheelEvent(self, event):
        """Mausrad rollt die ganze Seite, mit Umschalt die Reihe."""
        if event.modifiers() & Qt.ShiftModifier:
            super().wheelEvent(event)
        else:
            event.ignore()


class Section(QWidget):
    def __init__(self, title, name, link_text=None):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        head = QHBoxLayout()
        head.setContentsMargins(18, 0, 18, 0)
        self.title = QLabel(title)
        self.title.setObjectName("homehead")
        self.note = QLabel()
        self.note.setObjectName("hint")
        head.addWidget(self.title)
        head.addSpacing(10)
        head.addWidget(self.note)
        head.addStretch(1)
        self.link = None
        if link_text:
            self.link = QPushButton(link_text)
            self.link.setObjectName("homelink")
            self.link.setCursor(Qt.PointingHandCursor)
            head.addWidget(self.link)
        lay.addLayout(head)
        self.hint = QLabel()
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        self.hint.setContentsMargins(18, 8, 18, 14)
        lay.addWidget(self.hint)
        self.row = Row(name)
        lay.addWidget(self.row)

    def show_albums(self, albums, empty_hint):
        self.row.set_albums(albums)
        self.row.setVisible(bool(albums))
        self.hint.setText(empty_hint)
        self.hint.setVisible(not albums)


class HomePage(QScrollArea):
    """Sammelt selbst (im Hintergrund), was es zeigt; die Daten von außen kommen über `refresh`."""
    choose_new_folder = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("home")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("home")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 16, 0, 16)
        lay.setSpacing(14)
        self.recent = Section("Zuletzt gehört", "Zuletzt gehört")
        self.new = Section("Neu", "Neu, noch nicht fertig bewertet", "Ordner „Neue Musik“ wählen …")
        self.loved = Section("Lieblingsalben", "Lieblingsalben", "Alle zeigen")
        self.rediscover = Section("Wiederentdecken", "Wiederentdecken", "Neu mischen")
        self.sections = (self.recent, self.new, self.loved, self.rediscover)
        for s in self.sections:
            lay.addWidget(s)
        lay.addStretch(1)
        self.setWidget(body)
        self.new.link.clicked.connect(self.choose_new_folder)
        self.rediscover.link.clicked.connect(self.shuffle)
        self._jobs, self._all, self._roots = {}, None, ()
        self.new.note.setText("noch nicht fertig bewertet")
        self.rediscover.note.setText("zufällig aus deiner Sammlung")
        for s in self.sections:
            s.show_albums([], "Lade …")

    def rows(self):
        return [s.row for s in self.sections]

    # ---------- Daten ----------
    def set_recent(self, recent):
        recent = [p for p in recent if isinstance(p, str) and os.path.isdir(p)]
        self.recent.show_albums([album_of(p) for p in recent],
                                "Noch nichts gehört. Was du abspielst, erscheint hier.")

    def refresh(self, recent, loved, server_on, new_folder, roots):
        self.set_recent(recent)
        self.loved.show_albums(loved, "Noch keine Lieblingsalben. Öffne ein Album und klicke auf das Herz im Cover."
                               if server_on else "Lieblingsalben gibt es mit dem Musikserver gonic (Einstellungen).")
        self.loved.link.setVisible(server_on and bool(loved))
        self._load_new(new_folder)
        roots = tuple(r for r in roots if r)
        if roots != self._roots or self._all is None:
            self._roots, self._all = roots, None
            self._run("all", lambda cancelled: album_folders(roots, cancelled), self._on_all)

    def _load_new(self, folder):
        self.new.link.setText("Ordner ändern …" if folder else "Ordner „Neue Musik“ wählen …")
        if not (folder and os.path.isdir(folder)):
            self.new.show_albums([], "Wähle den Ordner, in den neue Musik kommt (oben rechts). Hier erscheinen dann "
                                     "die neuesten Alben daraus, die noch nicht fertig bewertet sind.")
            return
        self._run("new", lambda cancelled: unfinished(album_folders([folder], cancelled, depth=3), cancelled),
                  self._on_new)

    def _on_new(self, found):
        self.new.show_albums([album_of(p, f"{rated} von {total} bewertet") for p, rated, total in found],
                             "Alles bewertet, was neu ist.")

    def _on_all(self, found):
        self._all = [p for p, _t in found]
        self.shuffle()

    def shuffle(self):
        if self._all is None:
            return
        picked = random.sample(self._all, min(14, len(self._all)))
        self.rediscover.show_albums([album_of(p) for p in picked],
                                    "Keine Musik gefunden. Lege Favoriten an oder trage den Musikordner beim "
                                    "Musikserver ein.")

    def _run(self, key, work, done):
        old = self._jobs.get(key)
        if old:
            old.cancelled = True
        job = self._jobs[key] = Job(work)
        job.signals.done.connect(done)
        QThreadPool.globalInstance().start(job)

    def forget(self):
        """F5: Sammlung neu durchsuchen, Cover neu lesen."""
        self._all = None
        for row in self.rows():
            row.forget_covers()

    def stop(self):
        for job in self._jobs.values():
            job.cancelled = True
        for row in self.rows():
            row.stop()


class NavBar(QWidget):
    """Start, Suche, Bibliothek: links über den Favoriten."""
    start = Signal()
    search = Signal()
    library = Signal()

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 2)
        lay.setSpacing(1)
        self.buttons = {}
        for key, text, tip in (("start", "Start", "Startseite"), ("search", "Suche", "In der ganzen Sammlung suchen"),
                               ("library", "Bibliothek", "Ordner, Favoriten und Playlists")):
            b = QPushButton(text)
            b.setObjectName("nav")
            b.setToolTip(tip)
            b.setCheckable(key != "search")
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(getattr(self, key))
            lay.addWidget(b)
            self.buttons[key] = b
        line = QFrame()
        line.setObjectName("navline")
        line.setFixedHeight(1)
        lay.addSpacing(5)
        lay.addWidget(line)

    def set_home(self, on):
        self.buttons["start"].setChecked(on)
        self.buttons["library"].setChecked(not on)
