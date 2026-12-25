"""Seite „Statistik“: was wie oft gehört wurde. Gezählt wird hier am Rechner, der Verlauf aller Geräte kommt von ListenBrainz."""
import sqlite3
import threading
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from seplayer import missing, plays

from .rowlist import Row, RowList

TABS = (("artists", "Künstler"), ("albums", "Alben"), ("songs", "Titel"))
TIMES = (("week", "7 Tage"), ("month", "30 Tage"), ("year", "Ein Jahr"), ("all", "Alles"))
SHOWN, AGAIN = 200, 300


class History(QObject):
    """Der Hörverlauf. ListenBrainz wird im Hintergrund gefragt."""
    changed = Signal()
    named = Signal(str, str)               # Antwort auf `try_name`: Name, Fehler oder „“
    _back = Signal(object, str, bool)      # Lauf, Hinweis, fertig?

    def __init__(self, user="", parent=None):
        super().__init__(parent)
        self.user, self.problem, self._run, self._asked = user, "", None, None
        self._heard, self.behind = None, ""   # wie weit ListenBrainz hinterherhinkt, als Text
        self.changed.connect(self._forget)   # als Erstes, vor allen Anzeigen
        self._back.connect(self._on_back)
        try:
            self.store = plays.Store()
        except sqlite3.Error:
            self.store = None

    @property
    def running(self):
        return self._run is not None

    def add(self, track, at):
        if self.store and track.get("title") and track.get("artist"):
            try:
                self.store.add([plays.Play(at, track["artist"], track["title"], track.get("album") or "",
                                           track.get("duration") or 0, track["path"])])
            except sqlite3.Error:
                return  # nur eine Zählung
            self.changed.emit()

    def moved(self, paths):
        """Dateien wurden umbenannt: {alt: neu}."""
        if self.store:
            try:
                self.store.moved(paths)
            except sqlite3.Error:
                pass  # die Titel werden auch am Namen erkannt

    def _forget(self):
        self._heard = None

    def heard(self):
        if self._heard is None:
            try:
                self._heard = self.store.heard() if self.store else {}
            except sqlite3.Error:
                return {}
        return self._heard

    def plays(self, period):
        try:
            return self.store.plays(plays.since(period)) if self.store else []
        except sqlite3.Error:
            return []

    def try_name(self, name):
        def work():
            try:
                plays.ListenBrainz(name, lambda: True).check()
                problem = ""
            except (missing.Offline, missing.Busy, plays.Unknown) as exc:
                problem = str(exc)
            except Exception as exc:  # unerwartete Antwort
                problem = f"Unerwartete Antwort von ListenBrainz ({type(exc).__name__})"
            try:
                self.named.emit(name, problem)
            except RuntimeError:
                pass  # Programm inzwischen beendet
        threading.Thread(target=work, daemon=True).start()

    def set_user(self, user):
        self.user, self.problem, self._asked, self._heard, self.behind = user, "", None, None, ""
        self._run = None
        if not user and self.store:
            try:
                self.store.drop("lb")
            except sqlite3.Error:
                pass
        self.changed.emit()
        self.sync()

    def sync(self):
        if not self.user or self._run or (self._asked and time.monotonic() - self._asked < AGAIN):
            return
        run, self._asked = object(), time.monotonic()
        self._run = run
        user = self.user

        def tell(problem="", done=False):
            try:
                self._back.emit(run, problem, done)
            except RuntimeError:
                pass  # Programm inzwischen beendet

        def work():
            problem = ""
            try:
                store = plays.Store()
                try:
                    plays.ListenBrainz(user, lambda: self._run is not run).sync(store, tell)
                    newest = float(store.about("lb_newest") or 0)
                    text = plays.behind_text(plays.delay(), newest, store.newer_here(newest))
                    if self._run is run:
                        self.behind = text
                finally:
                    store.close()
            except (missing.Offline, missing.Busy, plays.Unknown) as exc:
                problem = str(exc)
            except sqlite3.Error as exc:
                problem = f"Der Verlauf lässt sich nicht speichern: {exc}"
            except Exception as exc:  # unerwartete Antwort
                problem = f"Unerwartete Antwort von ListenBrainz ({type(exc).__name__})"
            tell(problem, True)
        threading.Thread(target=work, name="plays", daemon=True).start()

    def _on_back(self, run, problem, done):
        if run is self._run:
            self.problem = problem
            if done:
                self._run = None
            self.changed.emit()

    def close(self):
        self._run = None
        if self.store:
            self.store.close()
            self.store = None


def hours_text(seconds):
    hours = seconds / 3600
    return f"{hours:,.0f} Stunden".replace(",", ".") if hours >= 9.5 else f"{hours:.1f} Stunden".replace(".", ",") if hours >= 1 \
        else f"{round(seconds / 60)} Minuten"


def times_text(count):
    return "1 Mal" if count == 1 else f"{count:,} Mal".replace(",", ".")


class StatsPage(QWidget):
    connect_asked = Signal()

    def __init__(self, history):
        super().__init__()
        self.setObjectName("page")
        self.history, self.tab, self.period = history, "artists", "month"
        self.ranks = {}
        title = QLabel("Statistik")
        title.setObjectName("pagetitle")
        top, below = QHBoxLayout(), QHBoxLayout()
        top.addWidget(title)
        top.addSpacing(14)
        self.tabs, self.times = {}, {}
        for items, buttons, row, choose in ((TABS, self.tabs, top, lambda k: self.choose(tab=k)),
                                            (TIMES, self.times, below, lambda k: self.choose(period=k))):
            group = QButtonGroup(self)
            for key, text in items:
                b = buttons[key] = QPushButton(text)
                b.setObjectName("tab")
                b.setCheckable(True)
                b.setFocusPolicy(Qt.NoFocus)
                b.clicked.connect(lambda _=False, key=key, choose=choose: choose(key))
                group.addButton(b)
                row.addWidget(b)
            row.addStretch(1)
        self.total = QLabel()
        self.total.setObjectName("hint")
        self.source = QPushButton()
        self.source.setObjectName("homelink")
        self.source.setCursor(Qt.PointingHandCursor)
        self.source.setToolTip("Bringt dazu, was du am Handy und an anderen Rechnern gehört hast")
        self.source.clicked.connect(self.connect_asked)
        last = QHBoxLayout()
        last.addWidget(self.total, 1)
        last.addWidget(self.source)
        head = QFrame()
        head.setObjectName("pagehead")
        head.setMinimumWidth(10)
        hl = QVBoxLayout(head)
        hl.setContentsMargins(18, 14, 18, 8)
        for row in (top, below, last):
            hl.addLayout(row)
        self.reported = lambda: ""   # wie es dem Melden an ListenBrainz geht (setzt das Fenster)
        self.report = QLabel()
        self.report.setObjectName("hint")
        self.report.setWordWrap(True)
        hl.addWidget(self.report)
        self._tick = QTimer(self, interval=3000)
        self._tick.timeout.connect(self._show_report)
        self.list = RowList("Statistik")
        self.empty = QLabel()
        self.empty.setObjectName("hint")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setContentsMargins(40, 0, 40, 0)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(head)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.empty, 1)
        history.changed.connect(lambda: self.isVisible() and self.fill())
        self.fill()

    def showEvent(self, event):
        super().showEvent(event)
        self._show_report()
        self._tick.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._tick.stop()

    def _show_report(self):
        text = " ".join([*self.reported().split("\n"), self.history.behind]).strip()
        self.report.setText(f"Meldung an ListenBrainz: {text}" if text else "")
        self.report.setVisible(bool(text))

    def choose(self, tab=None, period=None):
        self.tab, self.period = tab or self.tab, period or self.period
        self.fill()
        self.list.scrollToTop()

    def fill(self):
        self.tabs[self.tab].setChecked(True)
        self.times[self.period].setChecked(True)
        heard, h = self.history.plays(self.period), self.history
        ranks = plays.ranking(heard, self.tab)[:SHOWN]
        self.ranks = {r.key: r for r in ranks}
        most = ranks[0].count if ranks else 1
        self.list.playable = self.tab != "artists"
        self.list.show_rows([Row(r.key, r.name, r.sub, times_text(r.count), r.count / most) for r in ranks])
        text = f"{len(heard):,}".replace(",", ".") + " Titel gehört, etwa " + hours_text(sum(p.seconds for p in heard)) if heard else ""
        self.total.setText("  ·  ".join(filter(None, (text, h.problem or ("Verlauf wird geladen …" if h.running else "")))))
        self.source.setText(f"ListenBrainz: {h.user}" if h.user else "Mit ListenBrainz verbinden …")
        self.list.setVisible(bool(ranks))
        self.empty.setVisible(not ranks)
        self.empty.setText(
            "Bei diesen Titeln ist kein Album angegeben." if heard else
            "In dieser Zeit wurde nichts gehört." if self.period != "all" else
            "Noch nichts gezählt. Ab jetzt zählt SePlayer mit, was du an diesem Rechner hörst." +
            ("" if h.user else "\n\nWas du am Handy und an anderen Rechnern hörst, steht bei ListenBrainz.\n"
                               "Klicke oben rechts auf „Mit ListenBrainz verbinden“."))

    def take_focus(self):
        self.list.setFocus()
