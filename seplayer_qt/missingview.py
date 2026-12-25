"""„Fehlende Alben“ (seplayer.missing): sucht im Hintergrund, was von den Künstlern der Sammlung nicht da ist, und zeigt es."""
import sqlite3
import threading
import time
from collections import deque, namedtuple
from dataclasses import dataclass

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QLineEdit, QListView, QPushButton, QStyledItemDelegate,
                               QVBoxLayout, QWidget)

from seplayer import compare, discogs, missing

from . import theme

MB, DISCOGS = "MusicBrainz", "Discogs"
PAUSE_AFTER = 3          # so viele Künstler hintereinander ohne Antwort: später weiter
LATER_MS = 20 * 60000
ROW = Qt.UserRole + 1
ROW_H = 48
Row = namedtuple("Row", "key title sub right release")  # release None = Überschrift (Künstler)
TABS = (("new", "Neu erschienen"), ("artists", "Nach Künstler"), ("hidden", "Ausgeblendet"))


@dataclass
class Entry:
    """Stand eines Künstlers."""
    artist: object
    sure: bool      # in einer Datenbank sicher erkannt
    have: list
    lost: list
    twin: dict      # ID bei MusicBrainz -> ID derselben bei Discogs


def _entry(artist, found, more=None):
    releases, twin = discogs.merge(found.releases if found else (), more.releases if more else ())
    return Entry(artist, bool((found and found.id) or (more and more.id)), *missing.split(artist, releases), twin)


def _release(album, entry):
    return compare.release_of(album, entry.artist.name, [r for r in (*entry.have, *entry.lost) if not r.id.startswith("d:") and r.kind != missing.SINGLE])


def _fact(folder, files, album, entry, editions):
    """Was nicht passt; None: alles gut oder noch nicht nachgesehen."""
    release = _release(album, entry)
    if not release or release.id not in editions:
        return None
    fact = compare.compare(folder, files, release, editions[release.id], entry.artist.name, album)
    return fact if fact.year or fact.numbers else None


class Finder(QObject):
    """Ein Hintergrund-Thread: erst vergleichen, was schon bekannt ist, dann fällige Künstler nachsehen."""
    changed = Signal()
    _back = Signal(object, object, object)  # Lauf, was, Inhalt

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entries, self.choices = {}, {}
        self.state, self.problem = ({}, 0), ""    # {Quelle: nachgesehen}, insgesamt
        self.token = discogs.load_token()
        self.online = False                       # darf nachgesehen werden?
        self.facts, self.compared = {}, (0, 0)    # {Ordner: compare.Fact}, (verglichene Alben, zuzuordnende)
        self._editions = {}
        self._artists, self._run, self._first = {}, None, deque()
        self._full, self._asked = set(), set()    # {(Quelle, Künstler)} mit Singles, schon außer der Reihe gefragt
        self._wake = threading.Event()
        self._back.connect(self._on_back)
        self._later = QTimer(self, singleShot=True, interval=LATER_MS)
        self._later.timeout.connect(self._start)
        try:
            self.store = missing.Store()
            self.choices = self.store.choices()
        except sqlite3.Error:
            self.store = None

    @property
    def running(self):
        return self._run is not None

    def configure(self, albums, online):
        """`albums`: {Ordner: {Datei: Angaben}} der Sammlung."""
        self.online = online
        self._albums = albums
        self._start()

    _albums = None
    loose = staticmethod(lambda _folder: False)  # Einzeltitel sind kein Album zum Vergleichen; setzt das Fenster

    def set_online(self, on):
        if on != self.online:
            self.online = on
            self._start() if on else self.stop()
            self.changed.emit()

    def set_token(self, token):
        if token != self.token:
            self.token = token
            self._start()

    def choice(self, entry, r):
        """Entscheidung zu einer Veröffentlichung, egal in welcher Datenbank sie zuerst auftauchte."""
        return self.choices.get(r.id) or self.choices.get(entry.twin.get(r.id))

    def ask(self, key):
        """Diesen Künstler als Nächsten nachsehen, auch wenn er noch nicht dran ist."""
        self._first.append(key)
        if not self._run:
            self._start()

    def wanted(self, key):
        """Seine Seite ist offen: gleich nachsehen, falls das noch nie oder noch ohne Singles geschah."""
        sources = (MB, DISCOGS) if self.token else (MB,)
        if self.online and key in self._artists and key not in self._asked and any((s, key) not in self._full for s in sources):
            self._asked.add(key)
            self.ask(key)

    def look(self, folder, files):
        """Ein Album wurde gerade frisch gelesen: stimmt es jetzt?"""
        which = None if self.loose(folder) else compare.album_of(folder, files)
        entry = self.entries.get(which[0]) if which else None
        fact = _fact(folder, files, which[1], entry, self._editions) if entry else None
        if (fact or folder in self.facts) and fact != self.facts.get(folder):
            if fact:
                self.facts[folder] = fact
            else:
                self.facts.pop(folder, None)
            self.changed.emit()

    def stop(self):
        self._run = None
        self._later.stop()
        self._wake.set()

    def close(self):
        self.stop()
        if self.store:
            self.store.close()
            self.store = None

    def choose(self, which, what):
        if not what:
            for twin in {e.twin[which] for e in self.entries.values() if which in e.twin} & self.choices.keys():
                self.choose(twin, None)
        if what:
            self.choices[which] = what
        else:
            self.choices.pop(which, None)
        try:
            if self.store:
                self.store.choose(which, what)
        except sqlite3.Error:
            pass  # gilt dann nur bis zum Beenden
        self.changed.emit()

    def _start(self):
        if self._albums is None:
            return
        self.stop()
        run = self._run = object()
        self._wake = wake = threading.Event()
        albums, online, first, token = self._albums, self.online, self._first, self.token

        def stopped():
            return self._run is not run

        def tell(what, value):
            try:
                self._back.emit(run, what, value)
            except RuntimeError:
                pass  # Programm inzwischen beendet

        def work():
            rest, problems, store = {}, {}, None
            try:
                store = missing.Store()
                known = {MB: store.found(MB), DISCOGS: store.found(DISCOGS)}
                everyone, entries = missing.artists(albums), {}
                full = store.with_singles()
                entry = lambda key: _entry(everyone[key], known[MB].get(key), known[DISCOGS].get(key))
                for key in known[MB].keys() | known[DISCOGS].keys():
                    if stopped():
                        return
                    if key in everyone:
                        entries[key] = entry(key)
                tell("all", (everyone, entries, full))
                editions = {i: [compare.Edition(*e) for e in found] for i, found in store.editions().items()}
                self._editions = editions
                by_artist, facts, jobs, sure = {}, {}, deque(), {}
                for folder, files in albums.items():
                    which = None if self.loose(folder) else compare.album_of(folder, files)
                    if which:
                        by_artist.setdefault(which[0], []).append((folder, which[1]))

                def judge(folder, album, of):
                    fact = _fact(folder, albums[folder], album, of, editions)
                    if fact:
                        facts[folder] = fact

                def assign(key):
                    """Seine Alben zuordnen; was noch nie nachgesehen wurde, kommt in die Warteschlange."""
                    for folder, album in by_artist.get(key, ()):
                        release = _release(album, entries[key])
                        if release:
                            if release.id not in sure and release.id not in editions:
                                jobs.append(release.id)
                            sure.setdefault(release.id, []).append((folder, album, key))
                            judge(folder, album, entries[key])

                def told():
                    tell("facts", (dict(facts), (len(sure.keys() & editions.keys()), len(sure))))
                for key in list(entries):
                    if stopped():
                        return
                    assign(key)
                told()
                mine = missing.favourites(everyone)
                wait = lambda s: wake.wait(s)
                services = {MB: missing.MusicBrainz(stopped, wait)} if online else {}
                if online and token:
                    services[DISCOGS] = discogs.Discogs(token, stopped, wait)
                ask = lambda s, key: missing.due(known[s].get(key)) or not known[s][key].id and (s, key) not in full
                todo = {s: deque(a.key for a in mine if ask(s, a.key)) for s in services}
                failed = dict.fromkeys(services, 0)

                def state():
                    tell("state", ({s: len(mine) - len(set(todo[s])) for s in services}, len(mine), ", ".join(problems.values())))
                state()
                while not stopped():
                    while first:
                        key = first.popleft()
                        for s in services if key in everyone else ():
                            todo[s] = deque([key, *(k for k in todo[s] if k != key)])
                    now = time.monotonic()
                    ready = [s for s in services if (todo[s] or s == MB and jobs) and rest.get(s, 0) <= now]
                    if not ready:
                        break
                    for s in ready:
                        if not todo[s]:  # alle Künstler nachgesehen: jetzt Jahre und Titelnummern
                            album = jobs.popleft()
                            try:
                                found = compare.editions(services[MB].editions(album))
                            except (missing.Offline, missing.Busy) as exc:
                                if stopped():
                                    return
                                jobs.append(album)
                                failed[s] += 1
                                if failed[s] >= PAUSE_AFTER or isinstance(exc, missing.Offline):
                                    rest[s] = time.monotonic() + LATER_MS / 1000
                                    failed[s], problems[s] = 0, f"{exc}, es geht später von selbst weiter"
                            else:
                                failed[s] = 0
                                problems.pop(s, None)
                                editions[album] = found
                                store.save_editions(album, [(e.year, e.discs) for e in found])
                                for folder, name, key in sure[album]:
                                    judge(folder, name, entries[key])
                                told()
                            state()
                            continue
                        key = todo[s].popleft()
                        try:
                            found = services[s].look_up(everyone[key], known[s].get(key),
                                                        known[MB][key].releases if key in known[MB] else ())
                        except (missing.Offline, missing.Busy) as exc:
                            if stopped():
                                return
                            todo[s].append(key)
                            failed[s] += 1
                            if isinstance(exc, missing.Refused):
                                rest[s], problems[s] = float("inf"), f"{exc}, bitte in den Einstellungen neu eintragen"
                            elif failed[s] >= PAUSE_AFTER or isinstance(exc, missing.Offline):
                                rest[s] = time.monotonic() + LATER_MS / 1000
                                failed[s], problems[s] = 0, f"{exc}, es geht später von selbst weiter"
                        else:
                            failed[s] = 0
                            problems.pop(s, None)
                            known[s][key] = found
                            store.save(key, found, s)
                            full.add((s, key))
                            fresh = key not in entries
                            entries[key] = entry(key)
                            tell("one", (key, entries[key]))
                            if s == MB and fresh:
                                assign(key)
                        state()
                        if stopped() or first:
                            break
            except sqlite3.Error as exc:
                problems["store"] = f"Die Ergebnisse lassen sich nicht speichern: {exc}"
            finally:
                if store:
                    store.close()
                tell("done", (", ".join(problems.values()), any(r != float("inf") for r in rest.values()) or "store" in problems))
        threading.Thread(target=work, name="missing", daemon=True).start()

    def _on_back(self, run, what, value):
        if run is not self._run:
            return
        if what == "all":
            self._artists, self.entries, self._full = value[0], dict(value[1]), value[2]
        elif what == "one":
            self.entries[value[0]] = value[1]
        elif what == "facts":
            self.facts, self.compared = value
        elif what == "state":
            *self.state, self.problem = value
        else:
            self._run = None
            self.problem, again = value
            if again and self.online:
                self._later.start()
        self.changed.emit()

    # ---------- für die Seite ----------
    def key_of(self, name):
        key = missing.norm(name)
        return key if key in self._artists else None

    def lost_of(self, key):
        """(Entry oder None, was von ihm fehlt: Alben und EPs, dann Singles, Zahl von Live, Remixen und Sammlungen)"""
        e = self.entries.get(key)
        if not e or self.choices.get("artist:" + key) == missing.NO:
            return None, [], 0
        lost = sorted((r for r in e.lost if not self.choice(e, r)), key=lambda r: r.day, reverse=True)
        plain = [r for r in lost if not r.extra]
        return e, sorted(plain, key=lambda r: r.kind == missing.SINGLE), len(lost) - len(plain)

    def _open(self, more, singles):
        """(Entry, offene Veröffentlichungen) je Künstler, die Liebsten zuerst."""
        for key, e in sorted(self.entries.items(), key=lambda i: (-i[1].artist.good, i[1].artist.name.casefold())):
            if self.choices.get("artist:" + key) != missing.NO:
                yield e, [r for r in e.lost if not self.choice(e, r) and (more or not r.extra)
                          and (singles or r.kind != missing.SINGLE)]

    def new(self, more=False, singles=False):
        out = [(e.artist, r) for e, lost in self._open(more, singles) for r in lost if r.is_new()]
        return sorted(out, key=lambda x: x[1].day, reverse=True)

    def by_artist(self, more=False, singles=False):
        return [(e, sorted(lost, key=lambda r: r.day, reverse=True)) for e, lost in self._open(more, singles) if lost]

    def hidden(self):
        """(ganze Künstler, einzelne Veröffentlichungen)"""
        names = [e.artist for k, e in self.entries.items() if self.choices.get("artist:" + k) == missing.NO]
        single = [(e.artist, r) for e in self.entries.values() for r in e.lost if self.choice(e, r)]
        return (sorted(names, key=lambda a: a.name.casefold()),
                sorted(single, key=lambda x: (x[0].name.casefold(), x[1].day)))


KINDS = {"Compilation": "Sammlung", "Live": "Live", "Remix": "Remixe", "DJ-mix": "DJ-Mix", "Soundtrack": "Soundtrack",
         "Mixtape/Street": "Mixtape", "Demo": "Demo"}


def kind_text(r):
    return ", ".join([r.kind, *(KINDS.get(x, x) for x in r.extra)]) + ("  ·  laut Discogs" if r.id.startswith("d:") else "")


def day_text(day):
    return ".".join(reversed(day.split("-"))) if day else "ohne Datum"


class _Rows(QAbstractListModel):
    rows = ()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r = self.rows[index.row()]
        return {ROW: r, Qt.DisplayRole: f"{r.title}, {r.sub}" if r.sub else r.title}.get(role)

    def show(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


def cross_rect(box):
    return QRectF(box.right() - 40, box.center().y() - 11, 22, 22)


class _Paint(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(100, ROW_H if index.data(ROW).release else 44)

    def paint(self, p, option, index):
        view, r = self.parent(), index.data(ROW)
        box = QRectF(option.rect)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        bold = QFont(option.font)
        bold.setBold(True)
        hover, selected = view.hover == index.row(), view.selectionModel().isSelected(index)
        if r.release and (selected or hover):
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color("sel" if selected else "hover"))
            p.drawRoundedRect(box.adjusted(6, 1, -6, -1), 5, 5)
        right = 190 if r.right else 60
        x, w = box.x() + (30 if r.release else 18), box.width() - 40 - right
        cut = lambda t: p.fontMetrics().elidedText(t, Qt.ElideRight, int(w))
        dim = theme.color("sel_dim" if selected and r.release else "dim")
        p.setFont(bold)
        p.setPen(theme.color("fg"))
        if r.release:
            p.drawText(QRectF(x, box.y() + 5, w, 19), Qt.AlignVCenter, cut(r.title))
            p.setFont(option.font)
            p.setPen(dim)
            p.drawText(QRectF(x, box.y() + 24, w, 19), Qt.AlignVCenter, cut(r.sub))
        else:
            p.drawText(box.adjusted(18, 10, -right, 0), Qt.AlignVCenter, cut(r.title))
            p.setFont(option.font)
        p.setPen(dim)
        side = box.adjusted(0, 0 if r.release else 10, -48 if r.release else -18, 0)
        p.drawText(side, Qt.AlignVCenter | Qt.AlignRight, r.right)
        if r.release and view.can_hide and (hover or selected):
            theme.draw_icon(p, "win_close", cross_rect(box), theme.colors["fg"])
        p.restore()


class _List(QListView):
    menu = Signal(object, object)   # Row, Stelle am Bildschirm
    refused = Signal(object)        # Row: „Will ich nicht“

    def __init__(self):
        super().__init__()
        self.hover, self.can_hide = -1, True
        self.setObjectName("checklist")
        self.setModel(_Rows(self))
        self.setItemDelegate(_Paint(self))
        self.setFrameShape(QListView.NoFrame)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.setAccessibleName("Fehlende Alben")
        self.setSelectionMode(QListView.SingleSelection)
        self.customContextMenuRequested.connect(lambda pos: self._ask(self.indexAt(pos), pos))

    def _ask(self, index, pos):
        if index.isValid():
            self.menu.emit(index.data(ROW), self.viewport().mapToGlobal(pos))

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint()
        index = self.indexAt(pos)
        self.hover = index.row()
        cross = index.isValid() and index.data(ROW).release and self.can_hide and \
            cross_rect(QRectF(self.visualRect(index))).contains(event.position())
        self.viewport().setToolTip("Will ich nicht" if cross else "")
        self.viewport().update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.hover = -1
        self.viewport().update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        index = self.indexAt(event.position().toPoint())
        if event.button() != Qt.LeftButton or not index.isValid():
            return
        row = index.data(ROW)
        if row.release and self.can_hide and cross_rect(QRectF(self.visualRect(index))).contains(event.position()):
            self.refused.emit(row)
        else:
            self._ask(index, event.position().toPoint())

    def keyPressEvent(self, event):
        index = self.currentIndex()
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and index.isValid():
            self._ask(index, self.visualRect(index).bottomLeft())
        elif event.key() == Qt.Key_Delete and index.isValid() and index.data(ROW).release and self.can_hide:
            self.refused.emit(index.data(ROW))
        else:
            super().keyPressEvent(event)


class MissingPage(QWidget):
    toggled = Signal()   # Suche einschalten oder anhalten

    def __init__(self, finder):
        super().__init__()
        self.setObjectName("page")
        self.finder, self.tab, self.ready, self.root = finder, "artists", False, True
        title = QLabel("Fehlende Alben")
        title.setObjectName("pagetitle")
        top = QHBoxLayout()
        top.addWidget(title)
        top.addSpacing(14)
        self.tabs, group = {}, QButtonGroup(self)
        for key, text in TABS:
            b = self.tabs[key] = QPushButton(text)
            b.setObjectName("tab")
            b.setCheckable(True)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, key=key: self.show_tab(key))
            group.addButton(b)
            top.addWidget(b)
        top.addStretch(1)
        self.switch = QPushButton()
        self.switch.setObjectName("homelink")
        self.switch.setCursor(Qt.PointingHandCursor)
        self.switch.clicked.connect(self.toggled)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Künstler oder Titel filtern")
        self.filter.setClearButtonEnabled(True)
        self.filter.setMaximumWidth(280)
        self.filter.textChanged.connect(self.fill)
        self.more = QPushButton("Auch Live, Remixe und Sammlungen")
        self.more.setObjectName("tab")
        self.more.setCheckable(True)
        self.more.setFocusPolicy(Qt.NoFocus)
        self.more.toggled.connect(self.fill)
        self.singles = QPushButton("Auch Singles")
        self.singles.setObjectName("tab")
        self.singles.setCheckable(True)
        self.singles.setFocusPolicy(Qt.NoFocus)
        self.singles.setToolTip("Singles, von denen du nicht schon alle Titel hast")
        self.singles.toggled.connect(self.fill)
        self.status = QLabel()
        self.status.setObjectName("hint")
        below = QHBoxLayout()
        below.addWidget(self.filter, 1)
        below.addWidget(self.singles)
        below.addWidget(self.more)
        below.addStretch(1)
        last = QHBoxLayout()
        last.addWidget(self.status, 1)
        last.addWidget(self.switch)
        head = QFrame()
        head.setObjectName("pagehead")
        head.setMinimumWidth(10)
        hl = QVBoxLayout(head)
        hl.setContentsMargins(18, 14, 18, 8)
        hl.addLayout(top)
        hl.addLayout(below)
        hl.addLayout(last)
        self.list = _List()
        self.empty = QLabel()
        self.empty.setObjectName("hint")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setContentsMargins(40, 0, 40, 0)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(head)
        lay.addWidget(self.list, 1000)
        lay.addStretch(1)
        lay.addWidget(self.empty)
        self.go = QPushButton("Suche starten")
        self.go.setDefault(True)
        self.go.clicked.connect(self.toggled)
        lay.addSpacing(16)
        lay.addWidget(self.go, 0, Qt.AlignHCenter)
        lay.addStretch(1)
        finder.changed.connect(lambda: self.isVisible() and self.fill())
        self.tabs[self.tab].setChecked(True)

    def show_tab(self, key):
        self.tab = key
        self.tabs[key].setChecked(True)
        self.fill()
        self.list.scrollToTop()

    def _rows(self):
        text = missing.norm(self.filter.text())
        fits = lambda artist, r=None: text in missing.norm(artist.name) or (r and text in missing.norm(r.title))
        release = lambda a, r, sub, right: Row(a.key, r.title, sub, right, r)
        more, singles = self.more.isChecked(), self.singles.isChecked()
        if self.tab == "new":
            return [release(a, r, f"{a.name}  ·  {kind_text(r)}", day_text(r.day)) for a, r in self.finder.new(more, singles) if fits(a, r)]
        rows = []
        if self.tab == "hidden":
            names, single = self.finder.hidden()
            rows = [Row(a.key, a.name, "", "ganzer Künstler", None) for a in names if fits(a)]
            what = {missing.HAVE: "Habe ich schon", missing.NO: "Will ich nicht"}
            return rows + [release(a, r, f"{a.name}  ·  {kind_text(r)}", what.get(self.finder.choice(self.finder.entries[a.key], r), ""))
                           for a, r in single if fits(a, r)]
        for e, lost in self.finder.by_artist(more, singles):
            lost = [r for r in lost if fits(e.artist, r)]
            if lost:
                rows.append(Row(e.artist.key, e.artist.name, "", f"{len(lost)} fehl{'t' if len(lost) == 1 else 'en'}, "
                                f"{sum(singles or r.kind != missing.SINGLE for r in e.have)} hast du", None))
                rows += [release(e.artist, r, kind_text(r), r.year or "ohne Jahr") for r in lost]
        return rows

    def fill(self, *_):
        f, (done, total) = self.finder, self.finder.state
        at, scroll = self.list.currentIndex().row(), self.list.verticalScrollBar().value()
        rows = self._rows()
        self.list.can_hide = self.tab != "hidden"
        self.list.model().show(rows)
        if 0 <= at < len(rows):
            self.list.setCurrentIndex(self.list.model().index(at, 0))
        self.list.verticalScrollBar().setValue(scroll)
        self.list.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        self.more.setVisible(self.tab != "hidden")
        self.singles.setVisible(self.tab != "hidden")
        self.switch.setText("Suche anhalten" if f.online else "Suche starten")
        number = lambda n: f"{n:,}".replace(",", ".")
        busy = f.running and any(n < total for n in done.values())
        each = [f"{source}: {number(n)}" for source, n in done.items()] if len(done) > 1 else [number(n) for n in done.values()]
        state = f"{', '.join(each)} von {number(total)} Künstlern nachgesehen" if total and each else ""
        if f.problem:
            state = f.problem
        elif busy:
            state += " …"
        self.status.setText(state)
        asked = f.entries.get(missing.norm(self.filter.text()))
        if not self.root:
            text = "Trage zuerst in den Einstellungen beim Musikserver deinen Musikordner ein."
        elif not self.ready:
            text = "Deine Sammlung wird gerade eingelesen …"
        elif not f.online and not f.entries:
            text = ("Hier siehst du, welche offiziellen Alben und EPs dir von deinen Künstlern fehlen und was neu erschienen ist.\n\n"
                    "Dafür fragt SePlayer die freie Musikdatenbank MusicBrainz"
                    + (" und Discogs" if f.token else "") + ". Dorthin gehen nur die Künstlernamen.\n"
                    "Nachgesehen wird bei allen, von denen du mindestens drei Titel mit 4 oder 5 Sternen hast.\n"
                    "Das läuft im Hintergrund und kann beim ersten Mal ein paar Stunden dauern.")
        elif asked and not asked.sure:
            text = f"„{asked.artist.name}“ ist online nicht zu finden oder nicht sicher derselbe Künstler."
        elif asked and self.tab == "artists":
            text = f"Von „{asked.artist.name}“ fehlt dir nichts."
        elif self.filter.text().strip():
            text = "Nichts gefunden."
        else:
            text = {"new": "Im letzten Jahr ist nichts erschienen, das dir fehlt.", "artists": "Bisher fehlt dir nichts.",
                    "hidden": "Hier landet, was du ausblendest, zum Beispiel mit „Will ich nicht“."}[self.tab]
            if busy and self.tab != "hidden":
                text += "\nDie Suche läuft noch."
        self.empty.setText(text)
        first = bool(self.root and self.ready and not f.online and not rows)
        self.go.setVisible(first)
        self.switch.setVisible(not first and self.ready)

    def take_focus(self):
        self.list.setFocus()


class LostPanel(QFrame):
    """Auf der Künstlerseite unter den Alben: was von ihm fehlt."""
    more = Signal()     # auch Live, Remixe und Sammlungen, auf der eigenen Seite

    def __init__(self):
        super().__init__()
        self.setObjectName("lostpanel")
        title = QLabel("Fehlt dir")
        title.setObjectName("homehead")
        self.status = QLabel()
        self.status.setObjectName("hint")
        self.link = QPushButton()
        self.link.setObjectName("homelink")
        self.link.setCursor(Qt.PointingHandCursor)
        self.link.clicked.connect(self.more)
        self.list = _List()
        self.head = QWidget()
        top = QHBoxLayout(self.head)
        top.setContentsMargins(18, 8, 18, 6)
        top.addWidget(title)
        top.addSpacing(6)
        top.addWidget(self.status, 1)
        top.addWidget(self.link)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.head)
        lay.addWidget(self.list, 1)
        self.hide()

    def fill(self, finder, key):
        """Zeigt sich nur, wenn die Suche läuft und der Künstler in der Sammlung vorkommt."""
        self.setVisible(bool(finder.online and finder.key_of(key)))
        e, lost, others = finder.lost_of(key)
        rows = [Row(key, r.title, kind_text(r), r.year or "ohne Jahr", r) for r in lost]
        if rows != self.list.model().rows:
            at, scroll = self.list.currentIndex().row(), self.list.verticalScrollBar().value()
            self.list.model().show(rows)
            if 0 <= at < len(rows):
                self.list.setCurrentIndex(self.list.model().index(at, 0))
            self.list.verticalScrollBar().setValue(scroll)
        self.list.setVisible(bool(rows))
        singles = sum(r.kind == missing.SINGLE for r in lost)
        albums = len(lost) - singles
        parts = [f"{albums} {'Album oder EP' if albums == 1 else 'Alben und EPs'}"] if albums else []
        parts += [f"{singles} Single{'s' if singles > 1 else ''}"] if singles else []
        self.status.setText("Dieser Künstler ist ausgeblendet" if finder.choices.get("artist:" + key) == missing.NO else
                            ", ".join(parts) if parts else
                            "Nichts, soweit bekannt" if e and e.sure else
                            "Online nicht zu finden oder nicht sicher derselbe" if e else
                            "Wird nachgesehen …" if finder.running else "Noch nicht nachgesehen")
        self.link.setText(f"{others} weitere: Live, Remixe, Sammlungen …")
        self.link.setVisible(bool(others))

    def wish(self):
        """So hoch wäre es ohne Rollen."""
        rows = len(self.list.model().rows)
        return self.head.sizeHint().height() + (rows * ROW_H + 8 if rows else 0)
