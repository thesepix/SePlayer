"""Hauptfenster des Qt-Prototyps: Favoriten + Ordnerbaum + Cover links, Titelliste Mitte,
Player-Leiste unten, Statusleiste. Layout/Spalten/Theme/Resume werden in state_qt.json gespeichert."""
import base64
import json
import os
import subprocess
import sys

from PySide6.QtCore import QByteArray, QDir, QSize, Qt, QTimer
from PySide6.QtGui import (QColor, QIcon, QKeySequence, QPalette, QPixmap,
                           QShortcut)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFileDialog,
                               QFileSystemModel, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QListWidget, QMainWindow, QMenu, QMessageBox,
                               QSlider, QSplitter, QStyle, QSystemTrayIcon, QTableView,
                               QToolButton, QTreeView, QVBoxLayout, QWidget)

from seplayer import state as statelib
from seplayer import tags as taglib
from seplayer.util import format_time, resource_path

from . import __version__
from .models import (COLUMNS, RATING_COL, TrackFilterProxy, TrackModel,
                     load_folder_async)
from .player import Player
from .stars import StarDelegate

STATE_FILE = "state_qt.json"
DEFAULT_HIDDEN = {"genre", "year", "filename", "path"}


def load_state():
    try:
        with open(os.path.join(statelib.config_dir(), STATE_FILE), encoding="utf-8") as fh:
            data = json.load(fh)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(data):
    try:
        with open(os.path.join(statelib.config_dir(), STATE_FILE), "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
    except OSError:
        pass


def _b64(qba):
    return base64.b64encode(bytes(qba)).decode("ascii")


def _unb64(text):
    try:
        return QByteArray(base64.b64decode(text or ""))
    except Exception:
        return QByteArray()


def apply_theme(app, dark):
    """Fusion + Farbschema. Qt färbt damit unter Windows 10/11 auch die Titelleiste passend —
    ohne DWM-/uxtheme-Hacks wie in der tkinter-Version."""
    app.setStyle("Fusion")
    hints = app.styleHints()
    if hasattr(hints, "setColorScheme"):  # Qt >= 6.8
        hints.setColorScheme(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
    pal = QPalette()
    if dark:
        c = {
            QPalette.Window: "#2b2b2b", QPalette.WindowText: "#e8e8e8",
            QPalette.Base: "#232323", QPalette.AlternateBase: "#2e2e2e",
            QPalette.Text: "#e8e8e8", QPalette.Button: "#353535",
            QPalette.ButtonText: "#e8e8e8", QPalette.Highlight: "#3a6ea5",
            QPalette.HighlightedText: "#ffffff", QPalette.ToolTipBase: "#3c3c3c",
            QPalette.ToolTipText: "#e8e8e8", QPalette.PlaceholderText: "#8a8a8a",
            QPalette.Mid: "#6a6a6a", QPalette.Link: "#6fa8ff",
        }
        for role, color in c.items():
            pal.setColor(role, QColor(color))
        pal.setColor(QPalette.Disabled, QPalette.Text, QColor("#777777"))
        pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#777777"))
    else:
        pal = app.style().standardPalette()
    app.setPalette(pal)


def set_windows_titlebar(widget, dark):
    """Windows 10 (2004+)/11: Titelleiste per dokumentiertem DWM-Attribut 20
    (DWMWA_USE_IMMERSIVE_DARK_MODE) färben. Qt liefert über winId() direkt das echte
    Rahmenfenster — kein Raten wie bei tkinter. Danach Rahmen neu zeichnen lassen."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        hwnd = wintypes.HWND(int(widget.winId()))
        val = ctypes.c_int(1 if dark else 0)
        ok = ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 20, ctypes.byref(val), ctypes.sizeof(val)) == 0
        # SWP_NOSIZE|NOMOVE|NOZORDER|NOACTIVATE|FRAMECHANGED
        ctypes.windll.user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x37)
        return ok
    except Exception:
        return False


class MainWindow(QMainWindow):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.state = load_state()
        self.dark = self.state.get("theme", "dark") == "dark"
        apply_theme(app, self.dark)
        self.setWindowTitle(f"SePlayer {__version__}")
        self._icon = QIcon(resource_path(os.path.join("seplayer", "assets", "icon.png")))
        self.setWindowIcon(self._icon)
        self._load_token = 0
        self._folder = None
        self._resume_pending = None
        self._seeking = False

        self.player = Player(self, volume=self.state.get("volume", 70) / 100.0)
        self.player.loop_mode = self.state.get("loop_mode", "off")

        self._build_ui()
        self._build_tray()
        self._connect()
        self._restore_layout()

        last = self.state.get("last_folder")
        if last and os.path.isdir(last):
            self.show_folder(last)
        self._prepare_resume()

    # ---------- Aufbau ----------
    def _build_ui(self):
        # Toolbar oben: Menü, Sterne für die Auswahl, Suche
        top = QWidget()
        tl = QHBoxLayout(top)
        tl.setContentsMargins(6, 4, 6, 4)
        self.menu_btn = QToolButton(text="☰")
        self.menu_btn.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self)
        menu.addAction("Ordner öffnen …", self._open_folder_dialog, QKeySequence("Ctrl+O"))
        self.act_theme = menu.addAction("Dunkles Design", self._toggle_theme)
        self.act_theme.setCheckable(True)
        self.act_theme.setChecked(self.dark)
        menu.addAction("Aktuellen Ordner pinnen", self._pin_current)
        menu.addSeparator()
        menu.addAction("Über …", self._about)
        menu.addAction("Beenden", self._quit, QKeySequence("Ctrl+Q"))
        self.menu_btn.setMenu(menu)
        tl.addWidget(self.menu_btn)
        tl.addSpacing(12)
        tl.addWidget(QLabel("Bewertung:"))
        self.star_btns = []
        for n in range(1, 6):
            b = QToolButton(text="★")
            b.setToolTip(f"{n} Stern(e) für alle markierten Titel")
            b.setAutoRaise(True)
            b.setStyleSheet("QToolButton { font-size: 18px; color: #f5b301; }")
            b.clicked.connect(lambda _=False, n=n: self.rate_selection(n))
            tl.addWidget(b)
            self.star_btns.append(b)
        clear = QToolButton(text="✕")
        clear.setToolTip("Bewertung der markierten Titel entfernen")
        clear.setAutoRaise(True)
        clear.clicked.connect(lambda: self.rate_selection(0))
        tl.addWidget(clear)
        tl.addStretch(1)
        self.search = QLineEdit(placeholderText="Suchen (Strg+F) …")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(260)
        tl.addWidget(self.search)

        # Links: Favoriten / Ordnerbaum / Cover
        self.fav_list = QListWidget()
        self.fav_list.setToolTip("Favoriten — Doppelklick lädt den Ordner, Rechtsklick entfernt")
        self.fs_model = QFileSystemModel(self)
        self.fs_model.setFilter(QDir.AllDirs | QDir.NoDotAndDotDot | QDir.Drives)
        self.fs_model.setRootPath("")
        self.tree = QTreeView()
        self.tree.setModel(self.fs_model)
        for col in range(1, self.fs_model.columnCount()):
            self.tree.hideColumn(col)
        self.tree.setHeaderHidden(True)
        self.tree.setAnimated(False)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        # Type-Ahead ist bei QTreeView eingebaut (keyboardSearch): Buchstaben tippen springt
        # zum nächsten passenden Eintrag — das, wofür die tkinter-Version ~15 Releases brauchte.
        self.cover = QLabel(alignment=Qt.AlignCenter)
        self.cover.setMinimumHeight(120)
        fav_box = QWidget()
        fl = QVBoxLayout(fav_box)
        fl.setContentsMargins(4, 4, 0, 0)
        fl.setSpacing(2)
        fl.addWidget(QLabel("<b>Favoriten</b> <small>(Rechtsklick auf Ordner → pinnen)</small>"))
        fl.addWidget(self.fav_list)
        self.left = QSplitter(Qt.Vertical)
        self.left.addWidget(fav_box)
        self.left.addWidget(self.tree)
        self.left.addWidget(self.cover)
        self.left.setStretchFactor(1, 1)

        # Mitte: Titelliste
        self.model = TrackModel(self)
        self.model.write_guard = self.player.release_file
        self.proxy = TrackFilterProxy(self)
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(24)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.star_delegate = StarDelegate(self.table)
        self.table.setItemDelegateForColumn(RATING_COL, self.star_delegate)
        hh = self.table.horizontalHeader()
        hh.setSectionsMovable(True)       # Spalten per Drag verschieben
        hh.setStretchLastSection(False)
        hh.setContextMenuPolicy(Qt.CustomContextMenu)  # Rechtsklick: ein-/ausblenden
        hh.setSectionResizeMode(QHeaderView.Interactive)
        for i, (cid, _title, width) in enumerate(COLUMNS):
            self.table.setColumnWidth(i, width)
            self.table.setColumnHidden(i, cid in DEFAULT_HIDDEN)

        self.main = QSplitter(Qt.Horizontal)
        self.main.addWidget(self.left)
        self.main.addWidget(self.table)
        self.main.setStretchFactor(1, 1)

        # Unten: Player-Leiste
        bar = QWidget()
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(6, 2, 6, 4)
        st = self.style()
        self.btn_prev = QToolButton(icon=st.standardIcon(QStyle.SP_MediaSkipBackward))
        self.btn_play = QToolButton(icon=st.standardIcon(QStyle.SP_MediaPlay))
        self.btn_stop = QToolButton(icon=st.standardIcon(QStyle.SP_MediaStop))
        self.btn_next = QToolButton(icon=st.standardIcon(QStyle.SP_MediaSkipForward))
        self.btn_loop = QToolButton()
        for b in (self.btn_prev, self.btn_play, self.btn_stop, self.btn_next, self.btn_loop):
            b.setIconSize(QSize(22, 22))
            b.setAutoRaise(True)
            bl.addWidget(b)
        self._update_loop_button()
        self.track_label = QLabel("–")
        self.track_label.setMinimumWidth(200)
        bl.addWidget(self.track_label)
        self.time_cur = QLabel("00:00")
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 1000)
        self.time_total = QLabel("00:00")
        bl.addWidget(self.time_cur)
        bl.addWidget(self.slider, 1)
        bl.addWidget(self.time_total)
        bl.addSpacing(10)
        bl.addWidget(QLabel("🔊"))
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(int(self.state.get("volume", 70)))
        self.volume.setFixedWidth(110)
        bl.addWidget(self.volume)

        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(top)
        cl.addWidget(self.main, 1)
        cl.addWidget(bar)
        self.setCentralWidget(central)
        self.status = self.statusBar()

        QShortcut(QKeySequence("Ctrl+F"), self, self.search.setFocus)

        def local(key, widget, slot):
            # nur wenn das Widget den Fokus hat (sonst kapert z. B. Leertaste das Suchfeld)
            sc = QShortcut(QKeySequence(key), widget, slot)
            sc.setContext(Qt.WidgetShortcut)
            return sc
        local(Qt.Key_Escape, self.search, self.search.clear)
        local(Qt.Key_Return, self.table, self.play_selected)
        local(Qt.Key_Enter, self.table, self.play_selected)
        local(Qt.Key_Space, self.table, self.player.toggle)
        local(Qt.Key_Right, self.table, self.player.next)
        local(Qt.Key_Left, self.table, self.player.previous)

    def _build_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable() or os.environ.get("SEPLAYER_NO_TRAY"):
            return
        self.tray = QSystemTrayIcon(self._icon, self)
        self.tray.setToolTip("SePlayer")
        m = QMenu()
        m.addAction("Play / Pause", self.player.toggle)
        m.addSeparator()
        m.addAction("⏮ Zurück", self.player.previous)
        m.addAction("⏭ Weiter", self.player.next)
        m.addAction("⏹ Stop", self.player.stop)
        m.addSeparator()
        m.addAction("Fenster zeigen", self._show_window)
        m.addAction("Beenden", self._quit)
        self._tray_menu = m
        self.tray.setContextMenu(m)
        self.tray.activated.connect(
            lambda reason: self.player.toggle() if reason == QSystemTrayIcon.Trigger else None)
        self.tray.show()

    def _connect(self):
        self.tree.selectionModel().currentChanged.connect(self._on_tree_current)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        self.fav_list.itemDoubleClicked.connect(lambda it: self._goto_folder(it.text()))
        self.fav_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.fav_list.customContextMenuRequested.connect(self._fav_menu)
        self.table.doubleClicked.connect(lambda idx: self.play_row(idx))
        self.table.customContextMenuRequested.connect(self._table_menu)
        self.table.horizontalHeader().customContextMenuRequested.connect(self._header_menu)
        self.table.selectionModel().selectionChanged.connect(self._on_selection)
        self.table.viewport().installEventFilter(self)
        self.search.textChanged.connect(self._on_search)
        self.btn_play.clicked.connect(self.player.toggle)
        self.btn_stop.clicked.connect(self.player.stop)
        self.btn_next.clicked.connect(self.player.next)
        self.btn_prev.clicked.connect(self.player.previous)
        self.btn_loop.clicked.connect(self._cycle_loop)
        self.slider.sliderPressed.connect(lambda: setattr(self, "_seeking", True))
        self.slider.sliderReleased.connect(self._on_seek_release)
        self.volume.valueChanged.connect(lambda v: self.player.set_volume(v / 100.0))
        self.player.track_changed.connect(self._on_track_changed)
        self.player.position_changed.connect(self._on_position)
        self.player.state_changed.connect(self._on_play_state)
        self.player.error.connect(lambda msg: self.status.showMessage(f"Wiedergabe: {msg}", 6000))
        self.model.rating_write_failed.connect(
            lambda p, err: QMessageBox.warning(self, "Bewertung", f"Konnte nicht schreiben:\n{p}\n\n{err}"))
        self._save_timer = QTimer(self, interval=5000, timeout=self._save_resume_point)
        self._save_timer.start()

    def eventFilter(self, obj, event):
        if obj is self.table.viewport() and event.type() == event.Type.Leave:
            self.star_delegate.clear_hover()
        return super().eventFilter(obj, event)

    # ---------- Ordner ----------
    def _on_tree_current(self, current, _prev):
        path = self.fs_model.filePath(current)
        if path and os.path.isdir(path):
            self.show_folder(path)

    def _goto_folder(self, path):
        if os.path.isdir(path):
            self.show_folder(path)

    def show_folder(self, path, recursive=False):
        self._folder = path
        self._load_token += 1
        label = f"Alle unter {os.path.basename(path) or path}" if recursive else path
        self.status.showMessage(f"Lade {label} …")
        load_folder_async(self._load_token, path, recursive, self._on_folder_loaded)
        idx = self.fs_model.index(path)
        if idx.isValid() and self.tree.currentIndex() != idx:
            sm = self.tree.selectionModel()
            sm.blockSignals(True)  # sonst lädt currentChanged den Ordner ein zweites Mal
            self.tree.setCurrentIndex(idx)
            sm.blockSignals(False)
            self.tree.viewport().update()
            self.tree.scrollTo(idx)

    def _on_folder_loaded(self, token, path, tracks):
        if token != self._load_token:
            return  # veraltet (inzwischen anderer Ordner gewählt)
        self.model.set_tracks(tracks)
        self.model.playing_path = self.player.current["path"] if self.player.current else None
        self.status.showMessage(f"{len(tracks)} Titel", 4000)
        self._apply_resume_if_ready()

    def _open_folder_dialog(self):
        path = QFileDialog.getExistingDirectory(self, "Ordner öffnen", self._folder or "")
        if path:
            self._goto_folder(path)

    def _tree_menu(self, pos):
        idx = self.tree.indexAt(pos)
        path = self.fs_model.filePath(idx) if idx.isValid() else ""
        if not path:
            return
        m = QMenu(self)
        m.addAction("Alle Titel darunter laden (rekursiv)", lambda: self.show_folder(path, recursive=True))
        m.addAction("Als Favorit pinnen", lambda: self._add_favorite(path))
        m.addAction("Im Explorer/Finder öffnen", lambda: reveal(path))
        m.exec(self.tree.viewport().mapToGlobal(pos))

    # ---------- Favoriten ----------
    def _favorites(self):
        return [self.fav_list.item(i).text() for i in range(self.fav_list.count())]

    def _add_favorite(self, path):
        if path and path not in self._favorites():
            self.fav_list.addItem(path)

    def _pin_current(self):
        if self._folder:
            self._add_favorite(self._folder)

    def _fav_menu(self, pos):
        item = self.fav_list.itemAt(pos)
        if not item:
            return
        m = QMenu(self)
        m.addAction("Öffnen", lambda: self._goto_folder(item.text()))
        m.addAction("Entfernen", lambda: self.fav_list.takeItem(self.fav_list.row(item)))
        m.exec(self.fav_list.viewport().mapToGlobal(pos))

    # ---------- Titelliste ----------
    def _track_at(self, proxy_index):
        # Direkt das Dict im Modell (data(TRACK_ROLE) liefert über Qt nur eine Kopie —
        # Änderungen wie die Bewertung kämen sonst nicht in der Liste an)
        return self.model.tracks[self.proxy.mapToSource(proxy_index).row()]

    def selected_tracks(self):
        rows = sorted(self.table.selectionModel().selectedRows(), key=lambda i: i.row())
        return [self._track_at(i) for i in rows]

    def _visible_tracks(self):
        return [self._track_at(self.proxy.index(r, 0)) for r in range(self.proxy.rowCount())]

    def play_row(self, proxy_index):
        tracks = self._visible_tracks()
        if 0 <= proxy_index.row() < len(tracks):
            self.player.play_queue(tracks, proxy_index.row())

    def play_selected(self):
        rows = self.table.selectionModel().selectedRows()
        if rows:
            self.play_row(min(rows, key=lambda i: i.row()))

    def rate_selection(self, stars):
        tracks = self.selected_tracks()
        failed = 0
        for t in tracks:
            if not self.model.write_rating(t, stars):
                failed += 1
        if tracks:
            self.status.showMessage(
                f"Bewertung {stars}★ für {len(tracks) - failed} Titel gesetzt"
                + (f", {failed} fehlgeschlagen" if failed else ""), 4000)

    def _table_menu(self, pos):
        if not self.table.indexAt(pos).isValid():
            return
        tracks = self.selected_tracks()
        m = QMenu(self)
        m.addAction("Abspielen", self.play_selected)
        rm = m.addMenu("Bewertung")
        for n in range(5, 0, -1):
            rm.addAction("★" * n, lambda n=n: self.rate_selection(n))
        rm.addAction("Bewertung entfernen", lambda: self.rate_selection(0))
        if len(tracks) == 1:
            m.addAction("Im Explorer/Finder zeigen", lambda: reveal(tracks[0]["path"], select=True))
        m.exec(self.table.viewport().mapToGlobal(pos))

    def _header_menu(self, pos):
        m = QMenu(self)
        for i, (cid, title, _w) in enumerate(COLUMNS):
            a = m.addAction(title)
            a.setCheckable(True)
            a.setChecked(not self.table.isColumnHidden(i))
            a.toggled.connect(lambda on, i=i: self.table.setColumnHidden(i, not on))
        m.exec(self.table.horizontalHeader().mapToGlobal(pos))

    def _on_selection(self, *_):
        tracks = self.selected_tracks()
        if tracks:
            total = sum(float(t.get("duration") or 0) for t in tracks)
            self.status.showMessage(f"{len(tracks)} markiert · {format_time(total)}")
            self._show_cover(tracks[0]["path"])

    def _on_search(self, text):
        self.proxy.set_filter_text(text)
        if text:
            self.status.showMessage(f"{self.proxy.rowCount()} von {self.model.rowCount()} Titeln")

    def _show_cover(self, path):
        data = taglib.read_cover(path)
        pm = QPixmap()
        if data and pm.loadFromData(data):
            w = max(80, self.cover.width() - 8)
            self.cover.setPixmap(pm.scaled(w, w, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            self.cover.setPixmap(QPixmap())
            self.cover.setText("kein Cover")

    # ---------- Player ----------
    def _on_track_changed(self, track):
        label = track.get("title") or track.get("filename")
        if track.get("artist"):
            label = f"{track['artist']} – {label}"
        self.track_label.setText(label)
        self.setWindowTitle(f"{label} — SePlayer {__version__}")
        self.time_total.setText(format_time(track.get("duration") or 0))
        self.model.set_playing(track["path"])
        row = self.model.row_of_path(track["path"])
        if row >= 0:
            pidx = self.proxy.mapFromSource(self.model.index(row, 0))
            if pidx.isValid():
                self.table.scrollTo(pidx)

    def _on_position(self, pos, dur):
        if dur > 0 and not self._seeking:
            self.slider.setValue(int(pos / dur * 1000))
        self.time_cur.setText(format_time(pos))
        if dur > 0:
            self.time_total.setText(format_time(dur))

    def _on_seek_release(self):
        self._seeking = False
        dur = self.player.duration()
        if dur > 0:
            self.player.seek(self.slider.value() / 1000.0 * dur)

    def _on_play_state(self, playing):
        icon = QStyle.SP_MediaPause if playing else QStyle.SP_MediaPlay
        self.btn_play.setIcon(self.style().standardIcon(icon))

    def _cycle_loop(self):
        self.player.cycle_loop()
        self._update_loop_button()

    def _update_loop_button(self):
        text = {"off": "🔁 aus", "all": "🔁 alle", "one": "🔂 einer"}[self.player.loop_mode]
        self.btn_loop.setText(text)
        self.btn_loop.setToolButtonStyle(Qt.ToolButtonTextOnly)

    # ---------- Resume ----------
    def _prepare_resume(self):
        path = self.state.get("last_track") or ""
        if not path or not os.path.isfile(path):
            return
        if not self._folder:  # kein Ordner geladen -> Ordner des Tracks
            self.show_folder(os.path.dirname(path))
        self._resume_pending = (path, float(self.state.get("last_position") or 0.0),
                                bool(self.state.get("last_playing")))

    def _apply_resume_if_ready(self):
        if not self._resume_pending:
            return
        path, pos, playing = self._resume_pending
        self._resume_pending = None
        row = self.model.row_of_path(path)
        if row < 0:
            return  # Track nicht im zuletzt geöffneten Ordner -> Ordner gewinnt (wie bisher)
        track = self.model.tracks[row]
        dur = float(track.get("duration") or 0)
        if dur > 0 and pos >= dur - 1.0:
            pos = 0.0
        pidx = self.proxy.mapFromSource(self.model.index(row, 0))
        self.table.selectRow(pidx.row())
        tracks = self._visible_tracks()
        self.player.play_queue(tracks, pidx.row(), start=pos, paused=not playing)

    def _save_resume_point(self):
        cur = self.player.current
        if cur:
            self.state["last_track"] = cur["path"]
            self.state["last_position"] = round(self.player.position(), 2)
            self.state["last_playing"] = self.player.is_playing()

    # ---------- Theme / Fenster ----------
    def _toggle_theme(self):
        self.dark = not self.dark
        self.act_theme.setChecked(self.dark)
        apply_theme(self.app, self.dark)
        set_windows_titlebar(self, self.dark)

    def showEvent(self, event):
        super().showEvent(event)
        set_windows_titlebar(self, self.dark)

    def _about(self):
        QMessageBox.about(self, "SePlayer",
                          f"SePlayer {__version__}\nQt-Prototyp (PySide6) — Branch wip/qt")

    def _show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _restore_layout(self):
        geo = _unb64(self.state.get("geometry"))
        if not geo.isEmpty():
            self.restoreGeometry(geo)
        else:
            self.resize(1200, 720)
        for key, splitter in (("split_main", self.main), ("split_left", self.left)):
            st = _unb64(self.state.get(key))
            if not st.isEmpty():
                splitter.restoreState(st)
            elif splitter is self.main:
                splitter.setSizes([300, 900])
            else:
                splitter.setSizes([110, 450, 160])
        hs = _unb64(self.state.get("header"))
        if not hs.isEmpty():
            self.table.horizontalHeader().restoreState(hs)  # inkl. Sortierspalte/-richtung
        else:
            self.table.sortByColumn(0, Qt.AscendingOrder)  # Standard: Track-Nr. aufsteigend
        for p in self.state.get("favorites") or []:
            if os.path.isdir(p):
                self.fav_list.addItem(p)

    def _persist(self):
        self._save_resume_point()
        self.state.update({
            "geometry": _b64(self.saveGeometry()),
            "split_main": _b64(self.main.saveState()),
            "split_left": _b64(self.left.saveState()),
            "header": _b64(self.table.horizontalHeader().saveState()),
            "favorites": self._favorites(),
            "last_folder": self._folder or "",
            "theme": "dark" if self.dark else "light",
            "volume": self.volume.value(),
            "loop_mode": self.player.loop_mode,
        })
        save_state(self.state)

    def _quit(self):
        self.close()

    def closeEvent(self, event):
        self._persist()
        self.player.stop()
        if self.tray:
            self.tray.hide()  # kein Geister-Icon
        event.accept()
        QApplication.quit()


def reveal(path, select=False):
    """Datei/Ordner im Explorer/Finder/Dateimanager zeigen."""
    try:
        if sys.platform == "win32":
            if select:
                subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            else:
                os.startfile(path)  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path] if select else ["open", path])
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(path) if select else path])
    except Exception:
        pass
