"""Hauptfenster: eine obere Zeile (zugleich Titelleiste), Seitenleiste, Titelliste, Player-Leiste.

Zustand (Layout, Spalten, Farbschema, letzte Wiedergabe) liegt in state_qt.json."""
import base64
import ctypes
import json
import os
import subprocess
import sys
from ctypes import wintypes

from PySide6.QtCore import QByteArray, QEvent, QPersistentModelIndex, QPoint, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMainWindow, QMenu, QMessageBox, QSplitter, QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget)

from seplayer import gonic
from seplayer import state as statelib
from seplayer import tags as taglib
from seplayer.util import title_from_filename

from . import TEST_EDITION, __version__, theme
from .albums import AlbumView
from .dialogs import ConvertDialog, OrganizeDialog, PreferencesDialog, PropertiesDialog, SearchDialog
from .gonic_link import GonicLink
from .home import HomePage, NavBar, remember_folder
from .library import KIND, LIST_ID, PATH, FavoriteList, FolderTree, display_name, same_path
from .models import COLUMN_IDS, COLUMNS, TrackModel, TrackView, album_order, format_time, load_async, scan_folder
from .player import Player
from .stars import StarBar
from .tracklist import TrackTable
from .watch import FolderWatch
from .widgets import CheckMenu, CollectBar, CoverView, IconButton, NowLabel, OfferBar, Slider, TopBar

STATE_FILE = "state_qt.json"
LAYOUT = 2  # erhöhen, wenn gespeicherte Spalten/Aufteilungen nicht mehr passen
PLAYBAR_H = 62
MINI_WIDTH = 720
MAX_ADD = 2000  # so viele Titel eines Ordners kommen höchstens auf einmal in eine Playlist
TAKE_OVER = ("favorites", "last_folder", "last_track", "last_position", "theme", "volume", "loop_mode",
             "autoload_last", "resume_last")

WM_SETTEXT, WM_SETICON, WM_NCPAINT, WM_NCACTIVATE = 0x0C, 0x80, 0x85, 0x86
WM_NCHITTEST, HTCLIENT = 0x84, 1
WM_NCUAHDRAWCAPTION, WM_NCUAHDRAWFRAME = 0xAE, 0xAF  # undokumentiert: Titelleiste im Fensterdesign malen
if sys.platform == "win32":
    _def_window_proc = ctypes.windll.user32.DefWindowProcW
    _def_window_proc.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
    _def_window_proc.restype = ctypes.c_ssize_t


# ---------- Zustand ----------

def load_state():
    try:
        with open(os.path.join(statelib.config_dir(), STATE_FILE), encoding="utf-8") as fh:
            data = json.load(fh)
            if isinstance(data, dict):
                return data
    except (OSError, ValueError):
        pass
    old = statelib.load_state()  # erster Start: aus der bisherigen Version übernehmen (nur lesen)
    return {k: old[k] for k in TAKE_OVER if k in old}


def save_state(data):
    """Erst daneben schreiben, dann ersetzen — ein Absturz lässt nie eine halbe Datei zurück."""
    path = os.path.join(statelib.config_dir(), STATE_FILE)
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def _b64(qba):
    return base64.b64encode(bytes(qba)).decode("ascii")


def _unb64(text):
    try:
        return QByteArray(base64.b64decode(text or ""))
    except (ValueError, TypeError):
        return QByteArray()


def _number(value, default):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def hit_code(x, y, width, height, edge, vertical=True):
    """Windows-Code für einen Punkt im Fenster: 10–17 = Rand oder Ecke zum Vergrößern, 1 = innen."""
    col = 0 if x < edge else 2 if x >= width - edge else 1
    row = 1 if not vertical else 0 if y < edge else 2 if y >= height - edge else 1
    return ((13, 12, 14), (10, HTCLIENT, 11), (16, 15, 17))[row][col]


class MainWindow(QMainWindow):
    def __init__(self, app):
        self._frameless = False
        super().__init__()
        self.app = app
        self.state = load_state()
        self.dark = self.state.get("theme", "dark") == "dark"
        theme.install_translation(app)
        theme.apply(app, self.dark)
        if sys.platform in ("win32", "darwin"):
            # Inhalt bis in die Titelleiste ziehen; die Fensterknöpfe zeichnet weiter das System
            self.setWindowFlags(Qt.Window | Qt.CustomizeWindowHint | Qt.WindowMinMaxButtonsHint
                                | Qt.WindowCloseButtonHint | Qt.ExpandedClientAreaHint | Qt.NoTitleBarBackgroundHint)
            self.setAttribute(Qt.WA_ContentsMarginsRespectsSafeArea, False)
            self._own_title_bar()
        self._icon = QIcon(theme.logo_path(theme.taskbar_is_dark()))
        self.setWindowIcon(self._icon)
        self.setWindowTitle(f"SePlayer {__version__}" + (" – Umbau-Test" if TEST_EDITION else ""))
        self._folder = None       # angezeigter Ordner (None bei „Alle Favoriten“)
        self._recursive = False
        self._playlist = None     # angezeigte Playlist (gonic.OpenPlaylist)
        self._entries = []        # Zeile im TrackModel -> Stelle in der Playlist
        self._want = 0            # zählt, was der Nutzer ansehen will: späte Antworten des Servers verwerfen
        self._folder_sort = None  # Sortierung der Ordner, solange eine Playlist in ihrer Reihenfolge steht
        self._loader = None
        self._album_loader = self._album_want = None  # Album, das gleich aus der Cover-Ansicht heraus spielt
        self._then = None         # sobald Titel da sind auszuführen: f(tracks)
        self._growing_queue = None
        self._progress = ""
        self._length = 0          # Gesamtdauer der angezeigten Titel
        self._cover_path = None
        self._mini_restore = None
        self._search_dialog = None

        self.player = Player(self, volume=_number(self.state.get("volume"), 70) / 100.0)
        if self.state.get("loop_mode") in ("off", "all", "one"):
            self.player.loop_mode = self.state["loop_mode"]
        self._build_ui()
        self._build_menu()
        self._build_tray()
        self._connect()
        self._restore_layout()
        self._start()

    def _own_title_bar(self):
        """Windows: Qt malt sonst Logo, Titel und Knöpfe über unsere Zeile. Die Hinweise dafür werden am
        fertigen Fenster weggenommen; die Fensterstile kommen direkt zurück, damit Andocken am Rand,
        Alt+F4, Systemmenü und Minimieren per Taskleiste wie gewohnt gehen."""
        if sys.platform != "win32" or self.app.platformName() != "windows":
            return
        self._frameless = True
        hwnd = ctypes.c_void_p(int(self.winId()))
        self.windowHandle().setFlags(Qt.Window | Qt.CustomizeWindowHint
                                     | Qt.ExpandedClientAreaHint | Qt.NoTitleBarBackgroundHint)
        user32 = ctypes.windll.user32
        style = user32.GetWindowLongW(hwnd, -16)
        user32.SetWindowLongW(hwnd, -16, style | 0x00080000 | 0x00020000 | 0x00010000)  # SYSMENU, MIN-, MAXIMIZEBOX
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x37)  # Rahmen neu berechnen

    def nativeEvent(self, kind, message):
        """Windows malt beim Aktivieren, Verschieben und Umbenennen seine eigene (weiße) Titelleiste
        über unsere obere Zeile. Diese Malaufträge fangen wir ab."""
        if sys.platform == "win32" and self._frameless:
            msg = wintypes.MSG.from_address(int(message))
            # Qt schickt bei dieser Frage (was liegt unter der Maus?) schon selbst einen Mausklick, danach kommt
            # der echte: jeder Klick zählte doppelt. Deshalb antworten wir selbst.
            if msg.message == WM_NCHITTEST:
                return True, self._hit(msg.hWnd, msg.lParam)
            if msg.message == WM_NCACTIVATE:  # lParam -1: aktivieren, ohne den Rahmen zu malen
                return True, _def_window_proc(msg.hWnd, msg.message, msg.wParam, -1)
            if msg.message in (WM_NCPAINT, WM_NCUAHDRAWCAPTION, WM_NCUAHDRAWFRAME):
                return True, 0
            if msg.message in (WM_SETTEXT, WM_SETICON):  # malt die Titelleiste direkt, ohne Auftrag
                QTimer.singleShot(0, self._repaint_top)
        return super().nativeEvent(kind, message)

    def _hit(self, hwnd, lparam):
        """Antwort auf WM_NCHITTEST: Rand zum Vergrößern oder Fensterinneres (verschieben macht TopBar selbst)."""
        hwnd, user32, r = wintypes.HWND(hwnd), ctypes.windll.user32, wintypes.RECT()
        if user32.IsZoomed(hwnd):
            return HTCLIENT
        p = wintypes.POINT(ctypes.c_short(lparam & 0xFFFF).value, ctypes.c_short(lparam >> 16 & 0xFFFF).value)
        user32.ScreenToClient(hwnd, ctypes.byref(p))
        user32.GetClientRect(hwnd, ctypes.byref(r))
        dpi = user32.GetDpiForWindow(hwnd)
        edge = sum(user32.GetSystemMetricsForDpi(n, dpi) for n in (32, 92))  # SIZEFRAME + PADDEDBORDER
        return hit_code(p.x, p.y, r.right, r.bottom, edge, self.minimumHeight() < self.maximumHeight())

    def _repaint_top(self):
        if hasattr(self, "top"):
            self.top.repaint()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange and hasattr(self, "top"):
            self.top.update_max_button()
        elif event.type() == QEvent.ActivationChange and hasattr(self, "watch") and self.isActiveWindow():
            self.link.window_activated()
            self.watch.look()

    # ---------- Aufbau ----------
    def _build_ui(self):
        self.top = TopBar()
        self.search = self.top.search

        self.favs, self.tree = FavoriteList(), FolderTree()
        self._last_nav = self.tree  # wohin ← aus der Liste zurückführt
        folders = QWidget()
        fl = QVBoxLayout(folders)
        fl.setContentsMargins(0, 4, 0, 0)
        fl.setSpacing(5)
        self.nav = NavBar()
        fl.addWidget(self.nav)
        fl.addWidget(self.favs)
        fl.addWidget(self.tree, 1)
        self.cover = CoverView()
        self.left = QSplitter(Qt.Vertical)
        self.left.setObjectName("side")
        self.left.setHandleWidth(1)
        self.left.addWidget(folders)
        self.left.addWidget(self.cover)
        self.left.setStretchFactor(0, 1)
        self.left.setCollapsible(0, False)
        self.left.setMinimumWidth(150)

        self.model = TrackModel(self)
        self.model.write_guard = self.player.release_file
        self.model.on_rated = lambda track: self.link.rate(track)
        self.proxy = TrackView(self.model, self)
        self.table = TrackTable(self.proxy)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.foot = QLabel()
        self.foot.setObjectName("foot")
        self.foot.setFixedHeight(25)
        self.offer_bar = OfferBar()
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        self.collect = CollectBar()
        rl.addWidget(self.collect)
        self.albums = AlbumView()
        self.pages = QStackedWidget()
        self.pages.addWidget(self.table)
        self.pages.addWidget(self.albums)
        self.home = HomePage()
        self.pages.addWidget(self.home)
        rl.addWidget(self.pages, 1)
        rl.addWidget(self.foot)
        rl.addWidget(self.offer_bar)

        self.main = QSplitter(Qt.Horizontal)
        self.main.setHandleWidth(1)
        self.main.setChildrenCollapsible(False)
        self.main.addWidget(self.left)
        self.main.addWidget(right)
        self.main.setStretchFactor(1, 1)

        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(self.top)
        cl.addWidget(self.main, 1)
        cl.addWidget(self._build_playbar())
        self.setCentralWidget(central)
        self.setMinimumSize(620, 320)

    def _build_playbar(self):
        bar = QFrame()
        bar.setObjectName("playbar")
        bar.setFixedHeight(PLAYBAR_H)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(12, 1, 14, 0)
        lay.setSpacing(4)
        self.btn_prev = IconButton("prev", "Voriger Titel (Strg+←)")
        self.btn_play = IconButton("play", "Wiedergabe/Pause (Leertaste)", (40, 40), round_=True)
        self.btn_next = IconButton("next", "Nächster Titel (Strg+→)")
        for b in (self.btn_prev, self.btn_play, self.btn_next):
            lay.addWidget(b)
        lay.addSpacing(8)

        self.now = NowLabel()
        self.time_cur, self.time_total = QLabel("0:00"), QLabel("0:00")
        self.slider = Slider(10000, "Position")
        self.slider.setEnabled(False)
        row = QHBoxLayout()
        row.setSpacing(4)
        for w, align in ((self.time_cur, Qt.AlignRight), (self.time_total, Qt.AlignLeft)):
            w.setObjectName("hint")
            w.setAlignment(align | Qt.AlignVCenter)
            w.setMinimumWidth(38)
        row.addWidget(self.time_cur)
        row.addWidget(self.slider, 1)
        row.addWidget(self.time_total)
        mid = QVBoxLayout()
        mid.setSpacing(0)
        mid.addStretch(1)
        mid.addWidget(self.now)
        mid.addLayout(row)
        mid.addStretch(1)
        lay.addLayout(mid, 1)
        lay.addSpacing(8)

        self.now_stars = StarBar()
        self.now_stars.setEnabled(False)
        lay.addWidget(self.now_stars)
        self.btn_add = IconButton("plus", "Laufenden Titel zu Playlists hinzufügen")
        self.btn_add.icon_size = 22
        self.btn_add.hide()
        lay.addWidget(self.btn_add)
        lay.addSpacing(6)
        self.btn_loop = IconButton("loop", "")
        lay.addWidget(self.btn_loop)
        self.btn_mute = IconButton("volume", "Ton aus/an", (28, 28))
        lay.addWidget(self.btn_mute)
        self.volume = Slider(100, "Lautstärke")
        self.volume.setFixedWidth(104)
        self.volume.setValue(int(_number(self.state.get("volume"), 70)))
        lay.addWidget(self.volume)
        self._update_loop_button()
        return bar

    def _build_menu(self):
        """Hauptmenü hinter ☰. Aktionen hängen am Fenster, damit die Tastenkürzel überall gelten."""
        m = self.menu = QMenu(self)

        def add(text, slot, key=None, menu=m):
            a = menu.addAction(text, slot)
            if key:
                a.setShortcut(QKeySequence(key))
                self.addAction(a)
            return a
        add("Ordner öffnen …", self._open_folder_dialog, "Ctrl+O")
        add("Überall suchen …", self._open_search, "Ctrl+Shift+F")
        self.act_pin = add("", self._toggle_pin, "Ctrl+D")
        add("Neu einlesen", self._refresh, "F5")
        m.addSeparator()
        view = m.addMenu("Ansicht")
        self.act_side = add("Seitenleiste", self._toggle_side, "Ctrl+B", view)
        self.act_side.setCheckable(True)
        self.act_mini = add("Mini-Player", self._toggle_mini, "Ctrl+M", view)
        self.act_mini.setCheckable(True)
        self.act_dark = add("Dunkles Design", self._toggle_theme, None, view)
        self.act_dark.setCheckable(True)
        self.columns_menu = view.addMenu("Spalten")
        self.columns_menu.aboutToShow.connect(lambda: self._fill_columns_menu(self.columns_menu))
        loop = m.addMenu("Wiederholen")
        self.loop_group = QActionGroup(self)
        for mode, text in (("off", "Aus"), ("all", "Alle"), ("one", "Einen Titel")):
            a = loop.addAction(text, lambda mode=mode: self._set_loop(mode))
            a.setCheckable(True)
            a.setData(mode)
            self.loop_group.addAction(a)
        m.addSeparator()
        add("Einstellungen …", self._open_preferences)
        add("Tastenkürzel …", self._show_keys, "F1")
        add("Über SePlayer …", self._about)
        m.addSeparator()
        add("Beenden", self.close, "Ctrl+Q")
        m.aboutToShow.connect(self._update_menu)
        self._update_menu()

    def _update_menu(self):
        pinned = bool(self._folder) and any(same_path(self._folder, f) for f in self.favs.favorites)
        self.act_pin.setText("Ordner aus Favoriten entfernen" if pinned else "Ordner zu Favoriten")
        self.act_pin.setEnabled(bool(self._folder))
        self.act_side.setChecked(not self.left.isHidden())
        self.act_mini.setChecked(self._mini_restore is not None)
        self.act_dark.setChecked(self.dark)
        for a in self.loop_group.actions():
            a.setChecked(a.data() == self.player.loop_mode)

    def _build_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable() or os.environ.get("SEPLAYER_NO_TRAY"):
            return
        self.tray = QSystemTrayIcon(self._icon, self)
        self.tray.setToolTip("SePlayer")
        m = self._tray_menu = QMenu()
        m.addAction("Wiedergabe/Pause", self.toggle_play)
        m.addAction("Voriger Titel", self.player.previous)
        m.addAction("Nächster Titel", self.player.next)
        m.addSeparator()
        m.addAction("Fenster zeigen", self._show_window)
        m.addAction("Beenden", self.close)
        self.tray.setContextMenu(m)
        self.tray.activated.connect(
            lambda reason: self.toggle_play() if reason == QSystemTrayIcon.Trigger else None)
        self.tray.show()

    def _connect(self):
        self.top.menu_btn.clicked.connect(
            lambda: self.menu.popup(self.top.menu_btn.mapToGlobal(self.top.menu_btn.rect().bottomLeft())))
        self.top.side_btn.clicked.connect(self._toggle_side)
        self.top.theme_btn.clicked.connect(self._toggle_theme)
        self.top.mini_btn.clicked.connect(self._toggle_mini)
        self.top.where.navigate.connect(self.goto_folder)
        self.search.textChanged.connect(self._on_search)
        self.search.returnPressed.connect(self._focus_main)

        for view, other in ((self.favs, self.tree), (self.tree, self.favs)):
            view.setContextMenuPolicy(Qt.CustomContextMenu)
            view.chosen.connect(lambda path, rec: self.show_folder(path, rec))
            view.play_requested.connect(self._play_folder)
            view.favorites_chosen.connect(self.show_all_favorites)
            view.albums_chosen.connect(self.show_albums)
            view.playlist_chosen.connect(self.show_playlist)
            view.focus_list.connect(self._focus_main)
            view.toggle_play.connect(self.toggle_play)
            view.customContextMenuRequested.connect(lambda pos, v=view: self._tree_menu(v, pos))
            view.selectionModel().selectionChanged.connect(
                lambda _new, _old, v=view, o=other: self._on_nav_selection(v, o))
        self.favs.leave.connect(lambda d: self.tree.enter_from(d) if d > 0 else None)
        self.tree.leave.connect(lambda d: self.favs.enter_from(d) if d < 0 and not self.favs.isHidden() else None)
        self.favs.up_requested.connect(self._up_from_favorite)

        self.cover.love_clicked.connect(self._love_cover)
        self.top.collect_btn.clicked.connect(lambda: self._set_collect(self.collect.isHidden()))
        self.collect.closed.connect(lambda: self._set_collect(False))
        self.collect.menu.aboutToShow.connect(self._fill_collect_menu)
        self.table.collect_clicked.connect(self._collect_row)
        self.btn_add.clicked.connect(self._show_add_menu)
        self.albums.play.connect(self._play_album)
        self.albums.play_here.connect(self._play_album_here)
        self.player.state_changed.connect(lambda _playing: self._mark_album())
        self.albums.focus_tree.connect(lambda: self._last_nav.setFocus())
        self.albums.toggle_play.connect(self.toggle_play)
        self.albums.customContextMenuRequested.connect(self._album_menu)
        self.nav.start.connect(self.show_home)
        self.nav.search.connect(self._open_search)
        self.nav.library.connect(self._show_library)
        for row in self.home.rows():
            row.play.connect(self._play_album)
            row.play_here.connect(self._play_album_here)
            row.focus_tree.connect(lambda: self._last_nav.setFocus())
            row.toggle_play.connect(self.toggle_play)
        self.home.choose_new_folder.connect(self._choose_new_folder)
        self.home.loved.link.clicked.connect(lambda: self.show_albums(enter=True))
        self.table.play_row.connect(self.play_row)
        self.table.rate_clicked.connect(self._rate_row)
        self.table.focus_tree.connect(lambda: self._last_nav.setFocus())
        self.table.toggle_play.connect(self.toggle_play)
        self.table.customContextMenuRequested.connect(self._table_menu)
        self.table.horizontalHeader().customContextMenuRequested.connect(self._header_menu)
        self.table.selectionModel().selectionChanged.connect(self._on_selection)
        self.model.write_failed.connect(self._on_write_failed)
        self.model.track_edited.connect(self._on_track_edited)

        self.btn_play.clicked.connect(self.toggle_play)
        self.btn_next.clicked.connect(lambda: self.player.next())
        self.btn_prev.clicked.connect(self.player.previous)
        self.btn_loop.clicked.connect(lambda: self._set_loop(None))
        self.btn_mute.clicked.connect(self._toggle_mute)
        self.slider.sliderMoved.connect(self._on_seek_preview)
        self.slider.sliderReleased.connect(self._on_seek)
        self.volume.valueChanged.connect(self._on_volume)
        self.now_stars.rated.connect(self._rate_current)
        self.player.track_changed.connect(self._on_track_changed)
        self.player.position_changed.connect(self._on_position)
        self.player.state_changed.connect(
            lambda playing: self.btn_play.set_icon("pause" if playing else "play"))
        self.player.error.connect(self._on_play_error)
        self.link = GonicLink(self.player, self)
        self.link.lists_changed.connect(self._on_lists)
        self.link.failed.connect(self._on_server_failed)
        self.link.upload_changed.connect(lambda text, running: self.message(text, 4000 if running else 20000))
        self.tree.loved = self.favs.loved = self.link.loved
        self.link.offer_changed.connect(self._show_offer)
        self.link.continued.connect(lambda path: self.goto_folder(os.path.dirname(path)))
        self.offer_bar.accepted.connect(self.link.accept)
        self.offer_bar.dismissed.connect(self.link.dismiss)

        self.watch = FolderWatch(lambda: [t["path"] for t in self.model.tracks], self.tree.folders.known_dirs,
                                 self._may_update, self)
        self.watch.folders_changed.connect(self.tree.sync)
        self.watch.files_changed.connect(self._on_files_changed)
        self.model.track_edited.connect(lambda track: self.watch.note(track["path"]))

        def shortcut(key, slot):
            QShortcut(QKeySequence(key), self, slot)
        shortcut("Ctrl+F", self._focus_search)
        shortcut("Ctrl+P", self._collect_selected)
        shortcut("Ctrl+Right", lambda: self.player.next())
        shortcut("Ctrl+Left", self.player.previous)
        for n in range(6):
            shortcut(f"Ctrl+{n}", lambda n=n: self.rate_selection(n))
        esc = QShortcut(QKeySequence(Qt.Key_Escape), self.search, self._leave_search)
        esc.setContext(Qt.WidgetShortcut)
        down = QShortcut(QKeySequence(Qt.Key_Down), self.search, self._focus_main)
        down.setContext(Qt.WidgetShortcut)

        self._foot_timer = QTimer(self, singleShot=True)
        self._foot_timer.timeout.connect(self._update_foot)
        self._cover_timer = QTimer(self, singleShot=True)
        self._cover_timer.timeout.connect(self._update_cover)
        self._save_timer = QTimer(self, interval=15000)  # Absturz/Stromausfall: Stelle nicht verlieren
        self._save_timer.timeout.connect(self._persist)
        self._save_timer.start()

    # ---------- Start und letzte Wiedergabe ----------
    def _start(self):
        track = self.state.get("last_track") if self.state.get("resume_last", True) else None
        track = track if isinstance(track, str) and os.path.isfile(track) else None
        folder = self.state.get("last_folder") if self.state.get("autoload_last", True) else None
        if not (isinstance(folder, str) and os.path.isdir(folder)):
            folder = os.path.dirname(track) if track else None
        if folder:
            self.show_folder(folder, then=(lambda _t: self._resume(track)) if track else None)
            self.tree.select_path(folder)
        else:
            self._update_view()
        self.tree.setFocus()
        self.link.configure(gonic.load_config())
        if self.state.get("start_home", True):
            self.show_home()  # der letzte Ordner lädt dahinter, „Bibliothek“ führt zu ihm zurück

    def _show_offer(self, offer):
        """Leiste „Weiterhören“ unter der Liste: ein anderes Gerät hat zuletzt gespielt."""
        if offer:
            title = f"{offer.artist} – {offer.title}" if offer.artist else offer.title
            self.offer_bar.set_offer(title, f"{format_time(offer.position)}, {offer.device}")
        self.offer_bar.setVisible(offer is not None)

    def _resume(self, path):
        """Nur wenn der Titel im zuletzt geöffneten Ordner liegt — der Ordner gewinnt (Nutzerwunsch)."""
        row = self.model.row_of_path(path)
        if row < 0 or self.player.current:
            return
        pos = _number(self.state.get("last_position"), 0.0)
        duration = float(self.model.tracks[row].get("duration") or 0)
        if pos < 0 or (duration > 0 and pos >= duration - 1.0):
            pos = 0.0
        view_row = self.proxy.row_of_source(row)
        if view_row >= 0:
            self.table.select_only(view_row)
            self.player.play_queue(self._visible_tracks(), view_row, start=pos,
                                   paused=not self.state.get("last_playing"))

    # ---------- Ordner ----------
    def show_folder(self, path, recursive=False, then=None):
        """Titel eines Ordners laden (im Hintergrund); `then(tracks)` läuft danach."""
        self._folder, self._recursive = path, recursive
        self._load([path], recursive, then)

    def show_all_favorites(self, play=False):
        self._folder, self._recursive = None, True
        self._load(list(self.favs.favorites), True, self._play_loaded if play else None)

    def _load(self, paths, recursive, then, playlist=None):
        """Ordner laden oder, mit `playlist`, deren Dateien in ihrer Reihenfolge."""
        self._want += 1
        self._playlist = playlist
        self.pages.setCurrentWidget(self.table)
        if self._loader:
            self._loader.cancelled = True
        self.tree.forget_pending()
        self.favs.forget_pending()
        self.watch.pause()
        self._then = then
        self._fresh = True  # die alte Liste bleibt stehen, bis die ersten neuen Titel da sind
        self._progress = "Lade …"
        self._loader = load_async(paths, recursive, self._on_batch, self._on_loaded, files=playlist is not None)
        self._update_view()

    def _on_batch(self, loader, tracks, total):
        if loader is not self._loader:
            return  # inzwischen anderer Ordner gewählt
        if self._fresh:
            self._fresh = False
            self.model.playing_path = self.player.current["path"] if self.player.current else None
            self._set_playlist_order(self._playlist is not None)
            self.model.set_tracks(tracks)
            self.table.scrollToTop()
        else:
            self.model.append_tracks(tracks)
        self._progress = f"Lade … {self.model.rowCount()} von {total} Titeln"
        self._update_view()
        self._update_cover()
        then = self._then
        if then and tracks:
            self._then = None
            queue = self.player.queue
            then(tracks)
            if self.player.queue is not queue and self.model.rowCount() < total:
                self._growing_queue = self.player.queue  # spielt schon, der Rest kommt nach

    def _on_loaded(self, loader):
        if loader is not self._loader:
            return
        self._loader = None
        growing, self._growing_queue = self._growing_queue, None
        header = self.table.horizontalHeader()
        self.proxy.sort(header.sortIndicatorSection(), header.sortIndicatorOrder())
        if growing is not None and growing is self.player.queue:
            self.player.extend_queue(self._visible_tracks())
        self._update_view()
        self.watch.watch([] if self._playlist else loader.paths, loader.recursive, loader.dirs)
        then, self._then = self._then, None
        if then:  # leerer Ordner
            then([])

    # ---------- Lieblingsalben und Playlists (Musikserver) ----------
    def _focus_main(self):
        self.pages.currentWidget().take_focus()

    def _on_lists(self):
        self.favs.set_server(self.link.sync is not None, self.link.playlists)
        self.albums.set_albums(self.link.albums)
        if self._home_shown():
            self._refresh_home()
        self._mark_album()
        if self.link.sync is None and (self._playlist or self._albums_shown()):  # gerade ausgeschaltet
            self._clear_list()
        self.tree.viewport().update()
        self.favs.viewport().update()
        self._update_collect()
        self._update_love()
        self._update_view()

    # Sammeln: oben eine Playlist wählen, dann je Titel ein Klick auf das Plus in der Zeile
    def _target(self):
        own = [p for p in self.link.playlists if p.own]
        return next((p for p in own if p.id == self.state.get("collect_in")), own[0] if own else None)

    def _set_collect(self, on):
        self.collect.setVisible(on and self.link.sync is not None)
        if on and self._albums_shown():
            self.message("Zum Sammeln links einen Ordner öffnen")
        self._update_collect()

    def _update_collect(self):
        if self.link.sync is None:
            self.collect.hide()
        on, target = not self.collect.isHidden(), self._target()
        self.top.collect_btn.setVisible(self.link.sync is not None and self._mini_restore is None)
        self.top.collect_btn.set_icon("playlist_add", active=on)
        self.collect.pick.setText((target.name.replace("&", "&&") if target else "Playlist wählen") + "   ")
        self.table.set_collected((lambda row: self._in_playlist(target, self._track_at(row)["path"])) if on else None)
        track = self.player.current
        self.btn_add.setVisible(self.link.sync is not None)
        self.btn_add.setEnabled(track is not None)
        inside = bool(track) and any(self._in_playlist(p, track["path"]) for p in self.link.playlists)
        self.btn_add.set_icon("check" if inside else "plus", active=inside)

    @staticmethod
    def _in_playlist(playlist, path):
        return playlist is not None and os.path.normcase(path) in playlist.paths

    def _fill_collect_menu(self):
        m, target = self.collect.menu, self._target()
        m.clear()
        for p in self.link.playlists:
            if p.own:
                a = m.addAction(p.name.replace("&", "&&"), lambda p=p: self._collect_into(p.id))
                a.setCheckable(True)
                a.setChecked(target is not None and p.id == target.id)
        if not m.isEmpty():
            m.addSeparator()
        m.addAction("Neue Playlist …", self._new_collect_playlist)

    def _collect_into(self, list_id):
        self.state["collect_in"] = list_id
        self._update_collect()

    def _new_collect_playlist(self, rows=()):
        tracks = [self._track_at(r)["path"] for r in rows]
        name = self._ask_name("Neue Playlist")
        if name:
            def done(result):
                new = next((p for p in self.link.playlists if p.name == name), None)
                if new:
                    self._collect_into(new.id)
                self.message(self._added_text(name, result) if tracks else f"Playlist „{name}“ angelegt")
            self.link.change_playlist(lambda shelf: shelf.create(name, tracks), done)

    def _collect_row(self, row):
        rows = self.table.selected_rows()
        self._collect_rows(rows if row in rows else [row], row)

    def _collect_selected(self):
        """Strg+P: Sammeln einschalten, danach die markierten Titel hinzufügen oder herausnehmen."""
        rows = self.table.selected_rows() if self.pages.currentWidget() is self.table else []
        if self.collect.isHidden():
            self._set_collect(True)
        elif rows:
            self._collect_rows(rows, rows[0])

    def _collect_rows(self, rows, clicked):
        target = self._target()
        if target is None:
            self._new_collect_playlist(rows)
            return
        on = not self._in_playlist(target, self._track_at(clicked)["path"])
        self._toggle_in(target, [self._track_at(r)["path"] for r in rows], on)

    def _toggle_in(self, playlist, paths, on):
        """Titel hinzufügen oder herausnehmen; das Häkchen wechselt sofort."""
        def done(result):
            text = self._added_text(playlist.name, result) if on else f"{result} Titel aus „{playlist.name}“ entfernt"
            if self._playlist and self._playlist.id == playlist.id:
                self.show_playlist(playlist.id, note=text)
            self.message(text)
        self.link.mark(playlist, paths, on)
        self.link.change_playlist(lambda shelf: shelf.add(playlist.id, paths) if on
                                  else shelf.drop(playlist.id, paths), done)

    def _show_add_menu(self):
        """Plus beim laufenden Titel: alle Playlists mit Häkchen, bleibt beim Anklicken offen."""
        track = self.player.current
        if not track:
            return
        path = track["path"]
        m = CheckMenu(self)
        m.setAttribute(Qt.WA_DeleteOnClose)
        for p in self.link.playlists:
            if p.own:
                a = m.addAction(p.name.replace("&", "&&"))
                a.setCheckable(True)
                a.setChecked(self._in_playlist(p, path))
                a.triggered.connect(lambda on, p=p: self._toggle_in(p, [path], on))
        if not m.isEmpty():
            m.addSeparator()
        m.addAction("Neue Playlist …", lambda: self._new_playlist(lambda: [path]))
        top = self.btn_add.mapToGlobal(self.btn_add.rect().topRight())
        size = m.sizeHint()
        m.popup(QPoint(top.x() - size.width(), top.y() - size.height() - 4))

    def _love_cover(self):
        folder = os.path.dirname(self._cover_path) if self._cover_path else None
        if folder:
            self._love(folder, not self.link.loved(folder))

    def _update_love(self):
        shown = self.link.sync is not None and self._cover_path
        self.cover.set_love(bool(self.link.loved(os.path.dirname(self._cover_path))) if shown else None)

    def _albums_shown(self):
        return self.pages.currentWidget() is self.albums

    def _home_shown(self):
        return self.pages.currentWidget() is self.home

    # ---------- Startseite ----------
    def show_home(self):
        """Die Liste dahinter bleibt geladen; „Bibliothek“ zeigt sie wieder."""
        self.pages.setCurrentWidget(self.home)
        self._refresh_home()
        self._mark_album()
        self._update_view()

    def _refresh_home(self):
        cfg = gonic.load_config()
        roots = [cfg.get("music_dir")] if cfg.get("music_dir") else list(self.favs.favorites)
        self.home.refresh(self.state.get("recent_folders") or [], self.link.albums, self.link.sync is not None,
                          self.state.get("new_folder"), roots)

    def _show_library(self):
        if self.pages.currentWidget() is not self.table:
            self.pages.setCurrentWidget(self.table)
            if not (self._folder or self._recursive or self._playlist):
                folder = self.state.get("last_folder")
                if isinstance(folder, str) and os.path.isdir(folder):
                    self.goto_folder(folder)
            self._update_view()
        self._last_nav.setFocus()

    def _choose_new_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Ordner „Neue Musik“", self.state.get("new_folder") or "")
        if path:
            self.state["new_folder"] = os.path.normpath(path)
            save_state(self.state)
            self._refresh_home()

    def _clear_list(self):
        """Liste leeren, ohne etwas anderes zu laden."""
        self._want += 1
        if self._loader:
            self._loader.cancelled = True
            self._loader = None
        self._then = self._growing_queue = self._playlist = self._folder = None
        self._recursive = False
        self.tree.forget_pending()
        self.favs.forget_pending()
        self.watch.pause()
        self._set_playlist_order(False)
        self.model.set_tracks([])  # sonst träfen Strg+1…5 eine unsichtbare Auswahl
        self.pages.setCurrentWidget(self.table)

    def show_albums(self, enter=False):
        self._clear_list()
        self.pages.setCurrentWidget(self.albums)
        self.albums.set_filter(self.search.text())
        self._foot_timer.stop()
        self.link.refresh_lists(now=True)
        self._update_view()
        if enter:
            self.albums.take_focus()

    def _play_album(self, album):
        if not album.path:
            self.message("Dieses Album liegt nicht auf diesem Rechner")
            return
        self.search.clear()
        self.show_folder(album.path, then=self._play_loaded)
        self.tree.select_path(album.path)

    def _play_album_here(self, album):
        """Album spielen oder anhalten, ohne die Cover-Ansicht zu verlassen."""
        if self.player.current and same_path(os.path.dirname(self.player.current["path"]), album.path):
            self.player.toggle()
            return
        tracks, before, want = [], self.player.current, object()
        self._album_want = want

        def finished(_loader):
            # inzwischen ein anderes Album angeklickt oder selbst etwas gestartet: das gilt
            if self._album_want is not want or self.player.current is not before:
                return
            self._album_loader = None
            if tracks:
                self.player.play_queue(album_order(tracks), 0)
                self.player.user_played.emit()
            else:
                self.message("In diesem Ordner liegen keine Titel mehr")
        self._album_loader = load_async([album.path], False, lambda _l, new, _total: tracks.extend(new), finished)

    def _mark_album(self):
        track = self.player.current
        folder = os.path.dirname(track["path"]) if track else None
        for view in [self.albums] + self.home.rows():
            view.set_playing(folder, self.player.is_playing())

    def _album_menu(self, pos):
        album = self.albums.album_at(pos)
        if not album:
            return
        m = QMenu(self)
        m.setAttribute(Qt.WA_DeleteOnClose)
        entries = [("Aus Lieblingsalben entfernen", lambda: self._unlove(album))]
        if album.path:
            entries += [("Abspielen", lambda: self._play_album(album)),
                        ("Im Dateimanager öffnen", lambda: reveal(album.path)),
                        ("Im Ordnerbaum zeigen", lambda: self.goto_folder(album.path))]
            entries.append(("Zu Playlist hinzufügen", None))
        self._fill_sorted(m, entries, lambda: scan_folder(album.path, True))
        m.popup(self.albums.viewport().mapToGlobal(pos))

    def _fill_sorted(self, menu, entries, paths):
        """Einträge alphabetisch; ohne Funktion = Untermenü der Playlists für `paths()`."""
        for text, slot in sorted(entries, key=lambda e: e[0].casefold()):
            if slot:
                menu.addAction(text, slot)
            else:
                self._add_playlist_menu(menu, paths)

    def _on_server_failed(self, text):
        self._foot_timer.stop()
        self._update_foot()
        QMessageBox.information(self, "Musikserver", text)

    def _unlove(self, album):
        self.link.unlove(album, lambda: self.message(f"„{album.name}“ ist kein Lieblingsalbum mehr"))

    def _love(self, path, on):
        name = display_name(path)
        self.link.love(path, on, lambda: self.message(
            f"„{name}“ ist jetzt ein Lieblingsalbum" if on else f"„{name}“ ist kein Lieblingsalbum mehr"))

    def show_playlist(self, list_id, play=False, note=""):
        """`note`: Meldung stehen lassen und nicht nach oben springen (nach einer Änderung neu geladen)."""
        self._want += 1
        want = self._want
        self.message(note or "Lade Playlist …")
        scroll = self.table.verticalScrollBar().value()

        def opened(playlist):
            if want != self._want:
                return  # inzwischen etwas anderes gewählt
            self._folder, self._recursive = None, False
            self._entries = [i for i, (_id, path) in enumerate(playlist.entries) if path]
            then = self._play_loaded if play else None
            if note:
                def then(_tracks):
                    self.table.verticalScrollBar().setValue(scroll)
            else:
                self._foot_timer.stop()
            self._load([path for _id, path in playlist.entries if path], False, then, playlist)
        self.link.run(lambda shelf: shelf.open(list_id), opened)

    def _set_playlist_order(self, on):
        """Playlists stehen in ihrer eigenen Reihenfolge, Ordner danach wieder wie vorher sortiert."""
        header = self.table.horizontalHeader()
        if on:
            if self._folder_sort is None:
                self._folder_sort = header.sortIndicatorSection(), header.sortIndicatorOrder()
            self.table.sortByColumn(-1, Qt.AscendingOrder)
        elif self._folder_sort is not None:
            sort, self._folder_sort = self._folder_sort, None
            self.table.sortByColumn(*sort)

    def _add_playlist_menu(self, menu, paths):
        """Untermenü „Zu Playlist hinzufügen“; `paths()` läuft im Hintergrund."""
        sub = menu.addMenu("Zu Playlist hinzufügen")
        sub.addAction("Neue Playlist …", lambda: self._new_playlist(paths))
        own = [p for p in self.link.playlists if p.own]
        if own:
            sub.addSeparator()
        for p in own:
            sub.addAction(p.name.replace("&", "&&"), lambda p=p: self._add_to_playlist(p, paths))
        return sub

    @staticmethod
    def _limited(paths):
        found = paths()
        if len(found) > MAX_ADD:
            raise gonic.GonicError("server", f"Das sind {len(found)} Titel. Auf einmal gehen höchstens {MAX_ADD}.")
        if not found:
            raise gonic.GonicError("server", "Darin sind keine Titel.")
        return found

    def _added_text(self, name, result):
        added, already, unknown = result
        text = f"{added} Titel zu „{name}“ hinzugefügt" if added else f"Nichts zu „{name}“ hinzugefügt"
        if already:
            text += f", {already} schon enthalten"
        if unknown:
            text += f", {unknown} kennt der Server nicht"
        return text

    def _add_to_playlist(self, playlist, paths):
        def done(result):
            text = self._added_text(playlist.name, result)
            if self._playlist and self._playlist.id == playlist.id:
                self.show_playlist(playlist.id, note=text)
            self.message(text, 7000)
        self.message(f"Füge zu „{playlist.name}“ hinzu …", 60000)
        self.link.change_playlist(lambda shelf: shelf.add(playlist.id, self._limited(paths)), done)

    def _ask_name(self, title, name=""):
        text, ok = QInputDialog.getText(self, title, "Name der Playlist:", QLineEdit.Normal, name)
        return text.strip() if ok else ""

    def _new_playlist(self, paths):
        name = self._ask_name("Neue Playlist")
        if name:
            self.link.change_playlist(lambda shelf: shelf.create(name, self._limited(paths)),
                                      lambda result: self.message(self._added_text(name, result), 7000))

    def _rename_playlist(self, playlist):
        name = self._ask_name("Playlist umbenennen", playlist.name)
        if name and name != playlist.name:
            def done(_result):
                if self._playlist and self._playlist.id == playlist.id:
                    self._playlist.name = name
                    self._update_view()
            self.link.change_playlist(lambda shelf: shelf.client.update_playlist(playlist.id, name=name), done)

    def _delete_playlist(self, playlist):
        if QMessageBox.question(self, "Playlist löschen", f"Playlist „{playlist.name}“ mit {playlist.count} Titeln "
                                "endgültig löschen? Sie verschwindet auch am Handy. Die Musikdateien bleiben.") \
                != QMessageBox.Yes:
            return

        def done(_result):
            if self._playlist and self._playlist.id == playlist.id:
                self._clear_list()
                self._update_view()
            self.message(f"Playlist „{playlist.name}“ gelöscht")
        self.link.change_playlist(lambda shelf: shelf.client.delete_playlist(playlist.id), done)

    def _remove_from_playlist(self):
        opened = self._playlist
        rows = [self._entries[self.proxy.source_row(r)] for r in self.table.selected_rows()]
        if not opened or not rows:
            return
        self.link.change_playlist(
            lambda shelf: shelf.remove(opened, rows),
            lambda _r: self.message(f"{len(rows)} Titel aus „{opened.name}“ entfernt"))
        if self._playlist is opened:
            self.show_playlist(opened.id, note="Entferne …")  # läuft danach; auch wenn das Entfernen nicht ging, stimmt die Anzeige wieder

    def _playlist_menu(self, view, pos, list_id):
        playlist = next((p for p in self.link.playlists if p.id == list_id), None)
        if not playlist:
            return
        m = QMenu(self)
        m.setAttribute(Qt.WA_DeleteOnClose)
        m.addAction("Abspielen", lambda: self.show_playlist(playlist.id, True))
        if playlist.own:
            m.addAction("Löschen …", lambda: self._delete_playlist(playlist))
            m.addAction("Umbenennen …", lambda: self._rename_playlist(playlist))
        m.popup(view.viewport().mapToGlobal(pos))

    def _may_update(self):
        """Darf die Liste sich gerade von selbst ändern? Nicht beim Bearbeiten, Ziehen, in Menüs oder Dialogen."""
        return not (self.isMinimized() or self._loader or self.table.busy() or self.app.activeModalWidget()
                    or self.app.activePopupWidget() or self.app.mouseButtons() != Qt.NoButton)

    def _on_files_changed(self, files, fresh):
        """Im angezeigten Ordner kamen Dateien dazu, verschwanden oder wurden von einem anderen Programm
        geändert. Markierung, Rollposition und Wiedergabe bleiben."""
        known = {t["path"]: t for t in self.model.tracks}
        changed = []
        for path, track in fresh.items():
            if path in known:
                known[path].update(track)  # dasselbe Dict: die Warteschlange des Players benutzt es auch
                changed.append(known[path])
            else:
                known[path] = track
        if [t["path"] for t in self.model.tracks] != files:
            table = self.table
            selected = [t["path"] for t in self.selected_tracks()]
            current, scroll = table.currentIndex(), table.verticalScrollBar().value()
            column = max(0, current.column())
            current = self._track_at(current.row())["path"] if current.isValid() else None
            self.model.set_tracks([known[f] for f in files if f in known])
            table.select_paths(selected, current, column)
            table.verticalScrollBar().setValue(scroll)
        for track in changed:
            self.model.refresh_track(track)
        if self._cover_path in fresh:
            self._cover_changed()
        self._update_view()

    def _on_nav_selection(self, view, other):
        """Nur EIN Bereich der Seitenleiste zeigt eine Markierung."""
        if view.selectionModel().hasSelection():
            self._last_nav = view
            other.selectionModel().clearSelection()

    def _up_from_favorite(self, path):
        self.goto_folder(path)
        self.tree.setFocus()

    def goto_folder(self, path):
        """Ordner anzeigen und im Baum markieren (Pfadzeile, Favorit, Dialog)."""
        if not os.path.isdir(path):
            QMessageBox.information(self, "Ordner", f"Dieser Ordner ist gerade nicht erreichbar:\n{path}")
            return
        self.show_folder(path)
        self.tree.select_path(path)

    def goto_track(self, path):
        """Titel in seinem Ordner abspielen (Suchergebnis)."""
        folder = os.path.dirname(path)
        self.search.clear()

        def play(_tracks):
            row = self.proxy.row_of_path(path)
            if row >= 0:
                self.table.select_only(row)
                self.play_row(row)
        self.show_folder(folder, then=play)
        self.tree.select_path(folder)

    def _play_folder(self, path, recursive):
        """Enter im Baum: abspielen und in die Liste wechseln; ohne eigene Titel eine Ebene hinein."""
        def play(tracks):
            if not tracks and not recursive:
                if self.tree.open_first_subfolder(path):
                    self.tree.setFocus()
            else:
                self._play_loaded(tracks)
        shown = self._folder and same_path(self._folder, path) and self._recursive == recursive
        if shown and not self._loader:
            play(self.model.tracks)
        elif shown and not self._fresh:
            play(self.model.tracks)
        elif shown:
            self._then = play
        else:
            self.show_folder(path, recursive, then=play)

    def _play_loaded(self, _tracks):
        if self.proxy.rowCount():
            self.table.setFocus()
            self.table.select_only(0)
            self.play_row(0)

    def _refresh(self):
        self.tree.refresh()
        self._reload()

    def _reload(self):
        if self._folder:
            self.show_folder(self._folder, self._recursive)
        elif self._recursive:
            self.show_all_favorites()
        elif self._playlist:
            self.show_playlist(self._playlist.id)
        elif self._albums_shown():
            self.albums.forget_covers()
        if self._home_shown():
            self.home.forget()
            self._refresh_home()
        self.link.refresh_lists(now=True)

    def _open_folder_dialog(self):
        path = QFileDialog.getExistingDirectory(self, "Ordner öffnen", self._folder or "")
        if path:
            self.goto_folder(os.path.normpath(path))

    def _tree_menu(self, view, pos):
        idx = view.indexAt(pos)
        kind, path = idx.data(KIND), idx.data(PATH)
        if kind == "playlist":
            self._playlist_menu(view, pos, idx.data(LIST_ID))
        if not path:
            return
        pinned = any(same_path(path, f) for f in self.favs.favorites)
        m = QMenu(self)
        m.setAttribute(Qt.WA_DeleteOnClose)
        entries = [("Abspielen", lambda: self._play_folder(path, kind == "all")),
                   ("Alle Titel darunter zeigen", lambda: self.show_folder(path, True)),
                   ("Aus Favoriten entfernen" if pinned else "Zu Favoriten", lambda: self._pin(path, not pinned)),
                   ("Im Dateimanager öffnen", lambda: reveal(path))]
        if kind == "fav":
            entries.append(("Im Ordnerbaum zeigen", lambda: self.goto_folder(path)))
        if self.link.sync:
            if kind != "all":
                loved = bool(self.link.loved(path))
                entries.append(("Aus Lieblingsalben entfernen" if loved else "Zu Lieblingsalben",
                                lambda: self._love(path, not loved)))
            entries.append(("Zu Playlist hinzufügen", None))
        self._fill_sorted(m, entries, lambda: scan_folder(path, True))
        m.popup(view.viewport().mapToGlobal(pos))

    # ---------- Favoriten ----------
    def _pin(self, path, on):
        favs = [f for f in self.favs.favorites if not same_path(f, path)]
        self.favs.set_favorites(favs + [path] if on else favs)
        self._persist()

    def _toggle_pin(self):
        if self._folder:
            self._pin(self._folder, not any(same_path(self._folder, f) for f in self.favs.favorites))

    # ---------- Titelliste ----------
    def _track_at(self, row):
        return self.proxy.track(row)

    def selected_tracks(self):
        """Nur in der sichtbaren Liste: sonst träfen Strg+1…5 eine unsichtbare Auswahl."""
        if self.pages.currentWidget() is not self.table:
            return []
        return [self._track_at(r) for r in self.table.selected_rows()]

    def _visible_tracks(self):
        return self.proxy.tracks()

    def play_row(self, row):
        if 0 <= row < self.proxy.rowCount():
            self.player.play_queue(self._visible_tracks(), row)
            self.player.user_played.emit()

    def toggle_play(self):
        if self.player.current:
            self.player.toggle()
        else:
            rows = self.table.selected_rows()
            self.play_row(rows[0] if rows else 0)

    def _rate_row(self, row, stars):
        if 0 <= row < self.proxy.rowCount():
            self.model.write_rating(self._track_at(row), stars)

    def rate_selection(self, stars):
        tracks = self.selected_tracks()
        failed = []
        self.model.blockSignals(True)  # bei vielen Dateien EINE Meldung statt eines Dialogs je Datei
        for t in tracks:
            if not self.model.write_rating(t, stars):
                failed.append(t["filename"])
        self.model.blockSignals(False)
        for t in tracks:
            self.model.refresh_track(t)
        if failed:
            QMessageBox.warning(self, "Bewertung", "Bewertung konnte nicht geschrieben werden bei:\n"
                                + "\n".join(failed[:10]) + f"\n\n{taglib.last_error or ''}")
        elif tracks:
            what = f"mit {'★' * stars} bewertet" if stars else "ohne Bewertung"
            self.message(f"{len(tracks)} Titel {what}")

    def _rate_current(self, stars):
        if self.player.current:
            self.model.write_rating(self.player.current, stars)

    def _on_write_failed(self, path, error):
        QMessageBox.warning(self, "Speichern", f"Konnte nicht geschrieben werden:\n{path}\n\n{error}")

    def _on_track_edited(self, track):
        self.player.update_track(track)
        cur = self.player.current
        if cur and same_path(cur["path"], track["path"]):
            self._show_current(cur)

    def _table_menu(self, pos):
        if not self.table.indexAt(pos).isValid():
            return
        tracks = self.selected_tracks()
        n = f" ({len(tracks)} Dateien)" if len(tracks) > 1 else ""
        m = QMenu(self)
        m.setAttribute(Qt.WA_DeleteOnClose)
        cell = self.table.editable_index(self.table.indexAt(pos))
        head = self.model.headerData(cell.column(), Qt.Horizontal)
        edit = QAction(f"{head} bearbeiten", m)
        edit.triggered.connect(lambda _=False, c=QPersistentModelIndex(cell): self.table.edit_cell(
            self.proxy.index(c.row(), c.column())))
        edit.setShortcut(QKeySequence("F2"))
        edit.setShortcutContext(Qt.WidgetShortcut)
        rate = QMenu("Bewertung" + n, m)
        for stars in range(5, -1, -1):
            a = rate.addAction("★" * stars or "Keine", lambda s=stars: self.rate_selection(s))
            a.setShortcut(QKeySequence(f"Ctrl+{stars}"))
            a.setShortcutContext(Qt.WidgetShortcut)  # nur Anzeige; das Kürzel selbst gehört dem Fenster
        actions = [edit, rate.menuAction()]
        for text, slot in (("Abspielen", lambda: self.play_row(self.table.selected_rows()[0])),
                           (f"Eigenschaften …{n}", self._open_properties),
                           (f"Auto-Organize: umbenennen …{n}", self._open_organize),
                           (f"Konvertieren …{n}", self._open_convert),
                           (f"Titel aus Dateiname übernehmen{n}", self._titles_from_filenames),
                           ("Im Dateimanager zeigen", lambda: reveal(tracks[0]["path"], select=True))):
            a = QAction(text, m)
            a.triggered.connect(lambda _=False, slot=slot: slot())
            actions.append(a)
        if self.link.sync:
            paths = [t["path"] for t in tracks]
            sub = self._add_playlist_menu(m, lambda: paths)
            sub.setTitle(sub.title() + n)
            actions.append(sub.menuAction())
        if self._playlist and self._playlist.own:
            a = QAction("Aus Playlist entfernen" + n, m)
            a.triggered.connect(self._remove_from_playlist)
            actions.append(a)
        m.addActions(sorted(actions, key=lambda a: a.text().casefold()))  # alphabetisch (Nutzerwunsch)
        m.popup(self.table.viewport().mapToGlobal(pos))

    def _open_properties(self):
        tracks = self.selected_tracks()
        if tracks:
            PropertiesDialog(self, tracks, self.player.release_file, self.model.refresh_track,
                             self._cover_changed, self.model.on_rated).exec()

    def _open_organize(self):
        tracks = self.selected_tracks()
        if tracks:
            dialog = OrganizeDialog(self, tracks, self.player.release_file, self._reload)
            if dialog.exec():
                self.message(dialog.result_text.replace("\n", " "))

    def _open_convert(self):
        tracks = self.selected_tracks()
        if tracks:
            dialog = ConvertDialog(self, tracks, self._reload)
            if dialog.exec():
                self.message(dialog.result_text.replace("\n", " "))

    def _titles_from_filenames(self):
        plan = [(t, title_from_filename(t["filename"])) for t in self.selected_tracks()]
        plan = [(t, new) for t, new in plan if new and new != (t.get("title") or "")]
        if not plan:
            self.message("Die Titel stimmen schon mit den Dateinamen überein")
            return
        lines = [f"{t.get('title') or '(leer)'}  →  {new}" for t, new in plan[:12]]
        if len(plan) > 12:
            lines.append(f"… und {len(plan) - 12} weitere")
        if QMessageBox.question(self, "Titel aus Dateiname", f"{len(plan)} Titel ändern?\n\n" + "\n".join(lines)) \
                != QMessageBox.Yes:
            return
        done = sum(self.model.write_fields(t, {"title": new}) for t, new in plan)
        self.message(f"{done} Titel geändert")

    def _open_search(self):
        if self._search_dialog is None:
            self._search_dialog = SearchDialog(self, self._folder or "")
            self._search_dialog.open_track.connect(self.goto_track)
        self._search_dialog.show()
        self._search_dialog.raise_()
        self._search_dialog.activateWindow()

    # ---------- Spalten ----------
    def _fill_columns_menu(self, m):
        m.clear()
        for i, (cid, title, _w) in enumerate(COLUMNS):
            a = QAction(title, m, checkable=True, checked=not self.table.isColumnHidden(i))
            a.setEnabled(cid != "title")
            a.toggled.connect(lambda on, i=i: self.table.set_column_visible(i, on))
            m.addAction(a)
        m.addSeparator()
        m.addAction("Standard wiederherstellen", self.table.reset_columns)

    def _header_menu(self, pos):
        m = QMenu(self)
        m.setAttribute(Qt.WA_DeleteOnClose)
        self._fill_columns_menu(m)
        m.popup(self.table.horizontalHeader().mapToGlobal(pos))

    # ---------- Suche im Feld oben ----------
    def _focus_search(self):
        if self._mini_restore is not None:
            self._toggle_mini()
        self.search.setFocus()
        self.search.selectAll()

    def _leave_search(self):
        if self.search.text():
            self.search.clear()
        else:
            self._focus_main()

    def _on_search(self, text):
        self.proxy.set_filter_text(text)
        self.albums.set_filter(text)
        self._update_view()

    # ---------- Anzeige ----------
    def _on_selection(self, *_):
        self._update_foot()
        # Cover erst nach der Doppelklick-Zeit lesen: das kann dauern und würde den zweiten Klick verschlucken
        self._cover_timer.start(self.app.doubleClickInterval() + 50)

    def _update_view(self):
        """Pfadzeile, Hinweis in der leeren Liste und Fußzeile."""
        self.top.where.set_parts(self._path_parts())
        if self._loader:
            hint = "Lade …"
        elif self.search.text() and self.model.rowCount():
            hint = "Keine Treffer in dieser Liste"
        elif self._folder:
            hint = "Keine Titel in diesem Ordner"
        elif self._playlist:
            hint = "Kein Titel dieser Playlist liegt auf diesem Rechner" if self._playlist.entries \
                else "Diese Playlist ist leer"
        else:
            hint = "Links einen Ordner auswählen"
        self.table.set_hint(hint)
        self.albums.set_hint("Keine Treffer in den Lieblingsalben" if self.search.text() and self.link.albums else
                             "Noch keine Lieblingsalben. Öffne links ein Album und klicke auf das Herz im Cover.")
        self.top.collect_btn.setVisible(self.link.sync is not None and self._mini_restore is None)
        self.nav.set_home(self._home_shown())
        self._length = sum(t.get("duration") or 0 for t in self._visible_tracks()) if not self._loader else 0
        self._update_foot()

    def _path_parts(self):
        if self._mini_restore is not None:
            return [("SePlayer", "")]
        if self._albums_shown():
            return [("Lieblingsalben", "")]
        if self._home_shown():
            return [("Start", "")]
        if self._playlist:
            return [(f"Playlist: {self._playlist.name}", "")]
        if not self._folder:
            return [("Alle Favoriten", "")] if self._recursive else [("SePlayer", "")]
        parts, path = [], os.path.normpath(self._folder)
        while True:
            parts.insert(0, (display_name(path), path))
            parent = os.path.dirname(path)
            if parent == path:
                break
            path = parent
        return parts + [("Alle", self._folder)] if self._recursive else parts

    def _update_foot(self):
        if self._foot_timer.isActive():
            return
        if self._loader:
            self.foot.setText(self._progress)
            return
        if self._home_shown():
            self.foot.setText("Doppelklick auf ein Cover öffnet und spielt das Album, der Knopf darauf spielt es hier")
            return
        if self._albums_shown():
            total, shown = self.albums.count(), self.albums.visible_count()
            self.foot.setText(f"{shown} Lieblingsalben" if shown == total else f"{shown} von {total} Lieblingsalben")
            return
        total, shown = self.model.rowCount(), self.proxy.rowCount()
        text = f"{shown} Titel" if shown == total else f"{shown} von {total} Titeln"
        if shown:
            text += f"  ·  {format_time(self._length)}"
        missing = len(self._playlist.entries) - len(self._entries) + self._playlist.hidden if self._playlist else 0
        if missing:
            text += f"  ·  {missing} weitere nicht auf diesem Rechner"
        selected = self.selected_tracks()
        if selected:
            text += f"  ·  {len(selected)} ausgewählt"
            if len(selected) > 1:
                text += f" ({format_time(sum(t.get('duration') or 0 for t in selected))})"
        self.foot.setText(text)

    def message(self, text, ms=4000):
        """Kurze Meldung in der Fußzeile."""
        self.foot.setText(text)
        self._foot_timer.start(ms)

    def _update_cover(self):
        """Cover des laufenden Titels, sonst des markierten, sonst des ersten."""
        track = self.player.current
        if not track:
            rows = self.table.selected_rows()
            track = self._track_at(rows[0] if rows else 0) if self.proxy.rowCount() else None
        path = track["path"] if track else None
        if path != self._cover_path:
            self._cover_path = path
            self.cover.set_cover(taglib.read_cover(path) if path else None)
            self._update_love()

    def _cover_changed(self):
        self._cover_path = None
        self._update_cover()

    # ---------- Player ----------
    def _show_current(self, track):
        title = track.get("title") or track.get("filename") or ""
        rest = "  ·  ".join(x for x in (track.get("artist"), track.get("album")) if x)
        self.now.set_text(title, rest)
        self.now_stars.setEnabled(True)
        self.now_stars.set_rating(track.get("rating"))
        artist = f"{track['artist']} – " if track.get("artist") else ""
        self.setWindowTitle(f"{artist}{title} — SePlayer")
        if self.tray:
            self.tray.setToolTip(f"{artist}{title}"[:120])

    def _on_track_changed(self, track):
        new = not (self.model.playing_path and same_path(self.model.playing_path, track["path"]))
        self._show_current(track)
        self._mark_album()
        self._update_collect()
        self.slider.setEnabled(True)
        self.time_total.setText(format_time(track.get("duration") or 0))
        self.model.set_playing(track["path"])
        if new:
            self.state["recent_folders"] = remember_folder(self.state.get("recent_folders") or [],
                                                           os.path.dirname(track["path"]))
            self.home.set_recent(self.state["recent_folders"])
            row = self.proxy.row_of_path(track["path"])
            if row >= 0:
                self.table.scrollTo(self.proxy.index(row, COLUMN_IDS.index("title")))
            self._update_cover()

    def _on_position(self, pos, duration):
        if self.slider.isSliderDown():
            return
        if duration > 0:
            self.slider.setValue(round(pos / duration * self.slider.maximum()))
            self.time_total.setText(format_time(duration))
        self.time_cur.setText(format_time(pos))

    def _on_seek_preview(self, value):
        self.time_cur.setText(format_time(value / self.slider.maximum() * self.player.duration()))

    def _on_seek(self):
        duration = self.player.duration()
        if duration > 0:
            self.player.seek(self.slider.sliderPosition() / self.slider.maximum() * duration)

    def _on_play_error(self, message):
        self.message(f"Wiedergabe nicht möglich: {message}")

    def _on_volume(self, value):
        self.player.set_volume(value / 100.0)
        self.player.audio.setMuted(False)
        self.btn_mute.set_icon("volume" if value else "mute")

    def _toggle_mute(self):
        muted = not self.player.audio.isMuted()
        self.player.audio.setMuted(muted)
        self.btn_mute.set_icon("mute" if muted or not self.volume.value() else "volume")

    def _set_loop(self, mode):
        if mode:
            self.player.loop_mode = mode
        else:
            self.player.cycle_loop()
        self._update_loop_button()

    def _update_loop_button(self):
        mode = self.player.loop_mode
        self.btn_loop.set_icon("loop1" if mode == "one" else "loop", active=mode != "off")
        self.btn_loop.set_tip("Wiederholen: " + {"off": "aus", "all": "alle", "one": "einen Titel"}[mode])

    # ---------- Ansicht ----------
    def _toggle_theme(self):
        self._set_dark(not self.dark)

    def _set_dark(self, dark):
        self.dark = dark
        theme.apply(self.app, dark)
        self.top.theme_btn.set_icon("moon" if dark else "sun")
        self._update_view()

    def _toggle_side(self):
        if self._mini_restore is None:
            self.left.setVisible(self.left.isHidden())
            self.top.side_btn.set_icon("sidebar", active=False)
            if self.left.isHidden():
                self.table.take_focus()

    def _toggle_mini(self):
        """Nur obere Zeile + Player-Leiste; zurück in die vorige Größe."""
        if self._mini_restore is None:
            self._mini_restore = (self.isMaximized(), self.normalGeometry() if self.isMaximized() else self.geometry())
            if self.isMaximized():
                self.showNormal()
            self.main.hide()
            for w in (self.search, self.top.side_btn):
                w.hide()
            self.setMinimumSize(480, 0)
            self.setFixedHeight(TopBar.HEIGHT + PLAYBAR_H)
            self.resize(MINI_WIDTH, TopBar.HEIGHT + PLAYBAR_H)
            self.top.mini_btn.set_icon("mini", active=True)
        else:
            (maximized, geometry), self._mini_restore = self._mini_restore, None
            here = self.geometry().topLeft()
            self.setMaximumHeight(16777215)
            self.setMinimumSize(620, 320)
            self.main.show()
            for w in (self.search, self.top.side_btn):
                w.show()
            geometry.moveTopLeft(here)
            screen = self.screen().availableGeometry()  # nicht unten/rechts aus dem Bildschirm ragen
            geometry.moveLeft(max(screen.left(), min(geometry.left(), screen.right() - geometry.width())))
            geometry.moveTop(max(screen.top(), min(geometry.top(), screen.bottom() - geometry.height())))
            self.setGeometry(geometry)
            if maximized:
                self.showMaximized()
            self.top.mini_btn.set_icon("mini", active=False)
            self.table.setFocus()  # sonst landet der Cursor im Suchfeld
        self._update_view()

    def _open_preferences(self):
        dialog = PreferencesDialog(self, self.dark, self.state.get("autoload_last", True),
                                   self.state.get("resume_last", True), gonic.load_config())
        dialog.gonic.attach(self.link)
        accepted = dialog.exec()
        self.link.upload_changed.disconnect(dialog.gonic._show_upload)
        if accepted:
            if dialog.gonic.changed():
                self.link.close()  # schreibt noch seinen letzten Stand in die alte Datei
                cfg = dialog.gonic.config(gonic.load_config())
                if not gonic.save_config(cfg):
                    QMessageBox.warning(self, "Einstellungen", "Die Einstellungen für gonic ließen sich nicht speichern.")
                self.link.configure(cfg)
                self.message("Abgleich mit gonic ist " + ("eingeschaltet" if self.link.sync else "ausgeschaltet"))
            self.state["autoload_last"] = dialog.autoload.isChecked()
            self.state["resume_last"] = dialog.resume.isChecked()
            if dialog.dark.isChecked() != self.dark:
                self._set_dark(dialog.dark.isChecked())
            self._persist()

    def _show_keys(self):
        ctrl = "Cmd" if sys.platform == "darwin" else "Strg"
        rows = [("↑ ↓", "durch Ordner oder Titel gehen"), ("→ / ←", "Ordner auf-/zuklappen; in der Liste ← = zum Baum"),
                ("Enter", "Ordner oder Titel abspielen"), ("Rücktaste", "eine Ebene höher"),
                ("Tab", "zwischen Baum und Liste wechseln"), ("Leertaste", "Wiedergabe/Pause"),
                (f"{ctrl} + ← / →", "voriger/nächster Titel"), (f"{ctrl} + 1 … 5, 0", "markierte Titel bewerten, 0 entfernt"),
                ("F2", "angeklicktes Feld in der Liste bearbeiten (auch per Rechtsklick, oder anklicken "
                 "und die Maus kurz stillhalten)"), (f"{ctrl} + F", "in der Liste suchen"),
                (f"{ctrl} + Umschalt + F", "überall suchen"), ("Buchstaben", "zum passenden Ordner/Titel springen"),
                (f"{ctrl} + P", "Titel für eine Playlist sammeln, nochmal: markierte hinzufügen/herausnehmen"),
                (f"{ctrl} + B / {ctrl} + M", "Seitenleiste / Mini-Player"), ("F5", "neu einlesen")]
        QMessageBox.about(self, "Tastenkürzel", "<table cellpadding=4>" + "".join(
            f"<tr><td><b>{k}</b></td><td>{v}</td></tr>" for k, v in rows) + "</table>")

    def _about(self):
        QMessageBox.about(self, "Über SePlayer", f"<b>SePlayer {__version__}</b><br>Musikplayer mit Qt-Oberfläche")

    def _show_window(self):
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    # ---------- Speichern ----------
    def _restore_layout(self):
        s = self.state
        fits = s.get("layout") == LAYOUT
        if not (fits and self.restoreGeometry(_unb64(s.get("geometry")))):
            self._first_size()
        else:
            self._keep_on_screen()
        if not (fits and self.main.restoreState(_unb64(s.get("split_main")))):
            self.main.setSizes([264, 916])
        if not (fits and self.left.restoreState(_unb64(s.get("split_left")))):
            self.left.setSizes([400, 230])
        if fits and self.table.horizontalHeader().restoreState(_unb64(s.get("header"))):
            self.table.take_widths()
        self.left.setVisible(not (fits and s.get("side_hidden")))
        self.top.theme_btn.set_icon("moon" if self.dark else "sun")
        favorites = s.get("favorites")
        self.favs.set_favorites(favorites if isinstance(favorites, list) else [])

    def _first_size(self):
        """Erster Start: 1180×720, auf kleinen Bildschirmen höchstens 90 % davon, mittig."""
        area = self.screen().availableGeometry()
        w = max(self.minimumWidth(), min(1180, int(area.width() * 0.9)))
        h = max(self.minimumHeight(), min(720, int(area.height() * 0.9)))
        self.resize(w, h)
        self.move(area.left() + (area.width() - w) // 2, area.top() + (area.height() - h) // 2)

    def _keep_on_screen(self):
        """Gespeicherte Größe von einem größeren Bildschirm: verkleinern und hereinschieben."""
        if self.isMaximized() or self.isFullScreen():
            return
        area = (self.screen() or QApplication.primaryScreen()).availableGeometry()
        g = self.geometry()
        g.setWidth(max(self.minimumWidth(), min(g.width(), area.width())))
        g.setHeight(max(self.minimumHeight(), min(g.height(), area.height())))
        g.moveLeft(max(area.left(), min(g.left(), area.right() - g.width())))
        g.moveTop(max(area.top(), min(g.top(), area.bottom() - g.height())))
        if g != self.geometry():
            self.setGeometry(g)

    def _persist(self):
        cur = self.player.current
        if cur:
            self.state.update(last_track=cur["path"], last_position=round(self.player.position(), 2),
                              last_playing=self.player.is_playing())
        if self._mini_restore is None:  # im Mini-Player gilt weiter die Größe des großen Fensters
            self.state.update(geometry=_b64(self.saveGeometry()), split_main=_b64(self.main.saveState()),
                              split_left=_b64(self.left.saveState()), side_hidden=self.left.isHidden(), layout=LAYOUT)
        header = self.table.horizontalHeader()
        if self._folder_sort:  # Playlist offen: die Sortierung der Ordner merken
            shown = header.sortIndicatorSection(), header.sortIndicatorOrder()
            header.blockSignals(True)
            header.setSortIndicator(*self._folder_sort)
            saved = header.saveState()
            header.setSortIndicator(*shown)
            header.blockSignals(False)
        else:
            saved = header.saveState()
        self.state.update(header=_b64(saved), favorites=self.favs.favorites,
                          last_folder=self._folder or self.state.get("last_folder") or "",
                          theme="dark" if self.dark else "light", volume=self.volume.value(),
                          loop_mode=self.player.loop_mode)
        save_state(self.state)

    def closeEvent(self, event):
        self._persist()
        self._save_timer.stop()
        self.watch.stop()
        self.albums.stop()
        self.home.stop()
        self._album_want = None
        if self._loader:
            self._loader.cancelled = True
        self.hide()  # das Melden an gonic darf kurz dauern
        self.link.close()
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
                subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
            else:
                os.startfile(path)  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path] if select else ["open", path])
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(path) if select else path])
    except OSError:
        pass
