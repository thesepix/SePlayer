"""Startseite und die Leiste Start/Suche/Bibliothek/Gemerkt links oben.

Reihen mit Covern wie in „Lieblingsalben“ (`AlbumView`, nur nebeneinander statt umbrochen):
Zuletzt gehört (Ordner der zuletzt gespielten Titel), Neu (Ordner unter „Neue Musik“, die noch nicht fertig
bewertet sind, neueste zuerst), Lieblingsalben (vom Server) und Wiederentdecken (zufällige Ordner der Sammlung;
echte Vorschläge brauchen den Hörverlauf, den gibt es noch nicht lange)."""
import os
import random

from PySide6.QtCore import Qt, QThreadPool, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QListView, QPushButton, QScrollArea, QSizePolicy,
                               QStyle, QVBoxLayout, QWidget)

from seplayer import tags as taglib
from seplayer.gonic import Album

from .albums import COVER, PAD, TEXT_H, AlbumView
from .collection import Job, album_folder, scan

RECENT_MAX = 20     # gemerkte zuletzt gehörte Ordner
NEW_SHOWN = 24      # so viele unfertige Ordner zeigt „Neu“ höchstens
NEW_CHECKED = 80    # so viele der neuesten Ordner werden dafür angesehen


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


def unfinished(folders, cancelled=lambda: False, shown=NEW_SHOWN, checked=NEW_CHECKED, read=taglib.read_rating):
    """Die neuesten Alben, in denen noch Titel ohne Sterne liegen: [(Pfad, bewertet, alle)]. `folders`:
    [(Ordner, Zeit)]; CD1/CD2 zählen zusammen."""
    albums = {}
    for path, when in folders:
        entry = albums.setdefault(album_folder(path), [0.0, []])
        entry[0] = max(entry[0], when)
        entry[1].append(path)
    out = []
    for path, (_when, parts) in sorted(albums.items(), key=lambda a: a[1][0], reverse=True)[:checked]:
        if cancelled():
            return []
        files = [f for part in parts for f in audio_files(part)]
        rated = sum(1 for f in files if read(f) > 0)
        if files and rated < len(files):
            out.append((path, rated, len(files)))
            if len(out) >= shown:
                break
    return out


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
        self._jobs, self._all = {}, None
        self.new.note.setText("noch nicht fertig bewertet")
        self.rediscover.note.setText("zufällig aus deiner Sammlung")
        for s in self.sections:
            s.show_albums([], "Lade …")

    def rows(self):
        return [s.row for s in self.sections]

    # ---------- Daten ----------
    def set_recent(self, recent):
        recent = list(dict.fromkeys(album_folder(p) for p in recent if isinstance(p, str) and os.path.isdir(p)))
        self.recent.show_albums([album_of(p) for p in recent],
                                "Noch nichts gehört. Was du abspielst, erscheint hier.")

    def refresh(self, recent, loved, server_on, new_folder):
        self.set_recent(recent)
        self.loved.show_albums(loved, "Noch keine Lieblingsalben. Öffne ein Album und klicke auf das Herz im Cover."
                               if server_on else "Noch keine Lieblingsalben. Klicke auf das Herz eines Albums.")
        self.loved.link.setVisible(bool(loved))
        self._load_new(new_folder)

    def _load_new(self, folder):
        self.new.link.setText("Ordner ändern …" if folder else "Ordner „Neue Musik“ wählen …")
        if not (folder and os.path.isdir(folder)):
            self.new.show_albums([], "Wähle den Ordner, in den neue Musik kommt (oben rechts). Hier erscheinen dann "
                                     "die neuesten Alben daraus, die noch nicht fertig bewertet sind.")
            return
        self._run("new", lambda cancelled: unfinished(
            [(p, t) for p, t, _names in scan([folder], cancelled, depth=3)], cancelled),
                  self._on_new)

    def _on_new(self, found):
        self.new.show_albums([album_of(p, f"{rated} von {total} bewertet") for p, rated, total in found],
                             "Alles bewertet, was neu ist.")

    def take_focus(self):
        self.setFocus()

    def set_collection(self, paths):
        """Alben der ganzen Sammlung. Neu gemischt wird nur, wenn noch nichts dasteht."""
        self._all = paths
        if not self.rediscover.row.count():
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
        """F5: Cover neu lesen."""
        for row in self.rows():
            row.forget_covers()

    def stop(self):
        for job in self._jobs.values():
            job.cancelled = True
        for row in self.rows():
            row.stop()


class NavBar(QWidget):
    """Start, Läuft gerade, Suche, Bibliothek …: links über den Playlists."""
    start = Signal()
    playing = Signal()
    search = Signal()
    library = Signal()
    saved = Signal()
    dj = Signal()

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 2)
        lay.setSpacing(1)
        self.buttons = {}
        for key, text, tip in (("start", "Start", "Startseite"),
                               ("playing", "Läuft gerade", "Zum Album des laufenden Titels (Strg+L)"),
                               ("search", "Suche", "In der ganzen Sammlung suchen"),
                               ("library", "Bibliothek", "Alle Ordner"),
                               ("saved", "Gemerkt", "Künstler und Alben mit Herz"),
                               ("dj", "DJ", "Titel nach DJ-Tags")):
            b = QPushButton(text)
            b.setObjectName("nav")
            b.setToolTip(tip)
            b.setCheckable(True)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, key=key: getattr(self, key).emit())
            lay.addWidget(b)
            self.buttons[key] = b
        self.buttons["playing"].setEnabled(False)
        line = QFrame()
        line.setObjectName("navline")
        line.setFixedHeight(1)
        lay.addSpacing(5)
        lay.addWidget(line)

    def set_page(self, page):
        for key, b in self.buttons.items():
            b.setChecked(key == page)
