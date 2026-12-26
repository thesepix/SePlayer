"""Label-Seite: was von einem Label hier liegt und was laut MusicBrainz und Discogs (seplayer.labels) noch fehlt."""
import copy
import os
import sqlite3
import threading
import time

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from seplayer import labels, missing
from seplayer.labels import Label, LabelDiscogs, LabelMB, Mine

from .albums import ALBUM, Grid, LostGrid
from .collection import LostTile
from .jobs import send
from .pages import HeartButton

FIRST = 120      # so viele fehlende Platten auf einmal, große Labels haben Hunderte
AGAIN, TRIES = 45, 10     # MusicBrainz ist oft überlastet: nach so vielen Sekunden wieder, so oft
SEARCHING = "Sucht online nach allen Platten, bei großen Labels dauert das ein, zwei Minuten …"
TABS = (("mine", "Bei dir"), ("lost", "Fehlt dir"), ("rest", "Weitere vom Label"))


class Result:
    """Stand eines Labels, fertig verglichen."""

    def __init__(self, label, mine):
        self.label, self.known = label, bool(label.ids)
        self.here, self.there, self.lost, self.rest = labels.split(label, mine)
        self.series = mine.series(label.records)


class LabelFinder(QObject):
    """Sucht im Hintergrund, immer nur für das Label, dessen Seite offen ist."""
    found = Signal(str, object, str)      # Ordner, Result oder None, Hinweis („“: fertig)

    def __init__(self, token, parent=None):
        super().__init__(parent)
        self.token, self._run = token, None
        self._now, self._mine = None, None       # (Ordner, online), das gerade gesucht wird; womit verglichen wird

    def stop(self):
        self._run = None

    def show(self, folder, names, artists, everywhere, online, force=False):
        """`names`: Ordnernamen im Label, `artists`: {Schlüssel: missing.Artist}, `everywhere`: Namen aller Alben der Sammlung."""
        self._mine = names, artists, everywhere
        if self._now == (folder, online) and self._run and not force:
            return       # läuft schon: nicht von vorn anfangen, verglichen wird am Ende mit dem neuen Stand
        run, self._now = object(), (folder, online)
        self._run = run
        token = self.token() if online else ""
        threading.Thread(target=self._work, name="label", daemon=True,
                         args=(run, folder, online, token, force)).start()

    def _work(self, run, folder, online, token, force):
        halted = lambda: self._run is not run
        tell = lambda result, note: halted() or send(self, "found", folder, result, note)
        store = None
        try:
            store = labels.Store()
            key, name = os.path.normcase(folder), store.name(os.path.normcase(folder))
            mine, old = Mine(*self._mine), store.load(key)
            sources = ["Discogs"] * bool(token) + ["MusicBrainz"]     # Discogs antwortet schneller
            fresh = old and not force and not missing.due(old) and set(sources) <= set(old.asked)
            result = Result(old, mine) if old else None
            if fresh or not online:
                tell(result, "")
                return
            tell(result, SEARCHING)
            records, ids, problem = {}, {}, ""
            for n in range(TRIES):
                if n and not self._rest(AGAIN, halted):
                    return
                problem = ""
                for source in [s for s in sources if s not in records]:
                    service = LabelMB(halted, lambda t: self._rest(t, halted)) if source == "MusicBrainz" else \
                        LabelDiscogs(token, halted, lambda t: self._rest(t, halted))
                    try:
                        ids[source], records[source] = labels.look_up(service, name or labels.label_name(folder), mine, bool(name))
                    except (missing.Busy, missing.Offline) as exc:
                        problem = str(exc)
                        if isinstance(exc, missing.Refused):     # der Schlüssel stimmt nicht, da hilft kein Warten
                            sources.remove(source)
                    if halted():
                        return
                    label = Label(labels.today(), {s: i for s, i in ids.items() if i},
                                  labels.merge(*(copy.deepcopy(records.get(s, [])) for s in ("MusicBrainz", "Discogs"))), list(records))
                    if records and set(old.asked if old else ()) <= set(records):
                        store.save(key, label)
                        old = label
                    if old:
                        result = Result(old, Mine(*self._mine))
                    tell(result, SEARCHING)
                if set(sources) <= set(records):
                    break
                tell(result, problem + ", SePlayer versucht es gleich noch einmal")
            tell(result, problem and problem + ", später noch einmal versuchen")
        except sqlite3.Error:
            tell(None, "Die gemerkten Labels sind gerade nicht zu lesen")
        except (KeyError, TypeError, ValueError, AttributeError):
            tell(None, "Die Datenbank hat unerwartet geantwortet, später noch einmal versuchen")
        finally:
            if self._run is run:
                self._run = None
            if store:
                store.close()

    @staticmethod
    def _rest(seconds, halted):
        """False: Es wird nicht mehr gebraucht."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0 and not halted():
            time.sleep(min(left, 0.2))
        return not halted()

    def rename(self, folder, name):
        """Unter diesem Namen suchen, leer: wieder unter dem des Ordners."""
        try:
            store = labels.Store()
            try:
                store.set_name(os.path.normcase(folder), name)
            finally:
                store.close()
        except sqlite3.Error:
            pass


class LabelPage(QWidget):
    menu = Signal(object, object)       # fehlende Platte (labels.Record), Stelle am Bildschirm
    refused = Signal(object)            # Record
    changed = Signal()                  # andere Kacheln: Cover holen

    def __init__(self):
        super().__init__()
        self.path, self.albums, self.result, self.hidden = None, [], None, set()
        self.online, self.note, self.tab, self.whole = False, "", "mine", False
        self.name, self.count = QLabel(), QLabel()
        self.name.setObjectName("albumtitle")
        self.name.setFixedHeight(36)
        self.name.setTextFormat(Qt.PlainText)
        self.name.setMinimumWidth(10)
        self.count.setObjectName("hint")
        self.count.setMinimumWidth(10)
        self.heart = HeartButton((40, 36), 25)
        self.folder, self.go, self.other, self.again = (QPushButton(t) for t in (
            "In der Bibliothek zeigen", "Was fehlt mir?", "Anderer Name …", "Neu nachsehen"))
        for b in (self.folder, self.go, self.other, self.again):
            b.setObjectName("homelink")
            b.setCursor(Qt.PointingHandCursor)
        self.other.setToolTip("Unter welchem Namen das Label online gesucht wird")
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(self.name)
        top.addWidget(self.heart)
        top.addStretch(1)
        for b in (self.other, self.again, self.go, self.folder):
            top.addWidget(b)
        tabs, group, self.tabs = QHBoxLayout(), QButtonGroup(self), {}
        for key, text in TABS:
            b = self.tabs[key] = QPushButton(text)
            b.setObjectName("tab")
            b.setCheckable(True)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, k=key: self.show_tab(k))
            group.addButton(b)
            tabs.addWidget(b)
        tabs.addStretch(1)
        self.tabs["lost"].setToolTip("Aus den Reihen, die du sammelst")
        self.tabs["rest"].setToolTip("Mit anderen Katalognummern, zum Beispiel Singles")
        head = QFrame()
        head.setObjectName("pagehead")
        hl = QVBoxLayout(head)
        hl.setContentsMargins(18, 16, 18, 4)
        hl.setSpacing(5)
        for item in (top, tabs):
            hl.addLayout(item)
            if item is top:
                hl.addWidget(self.count)
        self.view, self.lost = Grid("Alben des Labels"), LostGrid("Fehlende Platten des Labels")
        self.more = QPushButton()
        self.more.setObjectName("homelink")
        self.more.setCursor(Qt.PointingHandCursor)
        self.more.clicked.connect(self._show_all)
        self.lost.opened.connect(self._ask)
        self.lost.menu.connect(lambda tile, pos: self.menu.emit(tile.release, pos))
        self.lost.love.connect(lambda tile: self.refused.emit(tile.release))
        body = QWidget()
        body.setObjectName("home")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 18)
        lay.setSpacing(0)
        for w in (self.view, self.lost):
            lay.addWidget(w)
            w.currentItemChanged.connect(lambda item, _old, g=w: self._into_view(g, item))
        lay.addWidget(self.more, 0, Qt.AlignHCenter)
        lay.addStretch(1)
        self.area = QScrollArea()
        self.area.setObjectName("home")
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.area.setWidget(body)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(head)
        outer.addWidget(self.area, 1)
        self.tabs[self.tab].setChecked(True)

    def _into_view(self, grid, item):
        """Mit den Pfeiltasten rollt die Seite mit."""
        if item and grid.hasFocus():
            rect = grid.visualItemRect(item)
            at = grid.mapTo(self.area.widget(), rect.center())
            self.area.ensureVisible(at.x(), at.y(), 0, rect.height() // 2 + 10)

    def show_label(self, path, albums, online):
        """`albums`: was in seinem Ordner liegt."""
        if path != self.path:
            self.path, self.result, self.note, self.whole = path, None, "", False
            self.lost.covers.clear()
            self.area.verticalScrollBar().setValue(0)
        self.name.setText(os.path.basename(path))
        self.view.flat = {path}
        self.albums, self.online = albums, online
        self.view.set_albums(albums)
        self.fill()

    def show_found(self, folder, result, note):
        if folder == self.path:
            self.result, self.note = result or self.result, note
            self.fill()

    def show_tab(self, key):
        self.tab, self.whole = key, False
        self.tabs[key].setChecked(True)
        self.area.verticalScrollBar().setValue(0)
        self.fill()

    def _show_all(self):
        self.whole = True
        self.fill()

    def _records(self, key):
        """Fehlende Platten eines Reiters ohne die ausgeblendeten."""
        rows = getattr(self.result, key) if self.result else ()
        return [r for r in rows if r.id not in self.hidden and r.twin not in self.hidden]

    def fill(self):
        result, known = self.result, bool(self.result and self.result.known)
        rows = {key: self._records(key) for key in ("lost", "rest")}
        for key, text in TABS:
            n = len(self.albums) if key == "mine" else len(rows[key])
            self.tabs[key].setText(f"{text} ({n})" if key == "mine" or known else text)
        if self.tab == "rest" and known and not rows["rest"]:
            self.tab = "lost"
            self.tabs["lost"].setChecked(True)
        self.tabs["lost"].setEnabled(self.online or known)
        self.tabs["rest"].setVisible(bool(rows["rest"]))
        parts = [f"{len(self.albums)} Alb{'um' if len(self.albums) == 1 else 'en'} im Ordner"]
        if known:
            parts.append(f"{len(result.label.records)} Veröffentlichungen laut {' und '.join(result.label.ids)}")
            if result.there:
                parts.append(f"{len(result.there)} hast du an anderer Stelle")
        mine = self.tab == "mine"
        self.view.setVisible(mine)
        self.lost.setVisible(not mine)
        shown = [] if mine else rows[self.tab]
        few = shown if self.whole else shown[:FIRST]
        tiles = [LostTile(r.id, r.title, "  ·  ".join(x for x in (labels.shown_code(r, result.series), r.artist, r.day[:4]) if x), 0, None, r)
                 for r in few]
        if [t.id for t in tiles] != [self.lost.item(i).data(ALBUM).id for i in range(self.lost.count())]:
            self.lost.set_albums(tiles)
        self.more.setText(f"Alle {len(shown)} zeigen")
        self.more.setVisible(len(few) < len(shown))
        note = self.note
        if not note and self.online and result and not known:
            note = "Online nicht sicher gefunden, vielleicht heißt es dort anders"
        elif not note and known and self.tab == "lost" and not rows["lost"]:
            note = "Dir fehlt nichts, soweit bekannt"
        text = "  ·  ".join(parts[:1] + [note] if note else parts)     # eine Zeile, damit die Kacheln nicht springen
        self.count.setText(text)
        self.count.setToolTip(text if note else "")
        self.go.setVisible(not self.online)      # führt zum Einschalten der Suche
        self.other.setVisible(self.online)
        self.again.setVisible(self.online and result is not None)
        self.changed.emit()

    def covers_wanted(self):
        """[Record] der gezeigten Kacheln."""
        return [self.lost.item(i).data(ALBUM).release for i in range(self.lost.count())] if self.tab != "mine" else []

    def set_cover(self, which, image):
        self.lost.covers[which] = image
        self.lost.viewport().update()

    def _ask(self, tile):
        item = self.lost.currentItem()
        rect = self.lost.visualItemRect(item) if item else self.lost.rect()
        self.menu.emit(tile.release, self.lost.viewport().mapToGlobal(rect.center()))

    def take_focus(self):
        (self.view if self.tab == "mine" else self.lost).take_focus()
