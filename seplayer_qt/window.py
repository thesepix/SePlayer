"""Hauptfenster: eine obere Zeile (zugleich Titelleiste), Seitenleiste, Titelliste, Player-Leiste.

Zustand (Layout, Spalten, Farbschema, letzte Wiedergabe) liegt in state_qt.json."""
import base64
import contextlib
import ctypes
import json
import os
import random
import shutil
import subprocess
import sys
from ctypes import wintypes
from dataclasses import replace
from datetime import date
from urllib.parse import quote_plus

from PySide6.QtCore import QByteArray, QEvent, QPersistentModelIndex, QPoint, Qt, QThreadPool, QTimer, QUrl
from PySide6.QtGui import QAction, QActionGroup, QCursor, QDesktopServices, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMainWindow, QMenu, QMessageBox, QPushButton, QSplitter, QStackedWidget,
                               QSystemTrayIcon, QVBoxLayout, QWidget, QWidgetAction)

from seplayer import artistpic, check, compared, discogs, djlists, djtags, genres, gonic, inbox, labels, marks, missing, mixplan, plays, rounds, smart, spelling
from seplayer import traktor, traktorlists
from seplayer import state as statelib
from seplayer.fileops import rename_folder
from seplayer import tags as taglib
from seplayer.util import title_from_filename

from . import TEST_EDITION, __version__, theme
from .artistinfo import FAVOURITES, ArtistInfos, InfoJob
from .artistpage import ArtistPage
from .checkindex import CheckIndex, check_album
from .checkview import NEXT, CheckPage, from_names
from .collection import Album, ArtistTile, Collection, Job, album_folder, cd_folders
from .covermaker import CoverDialog, TrashDialog, trash
from .dialogs import ConvertDialog, NewerStarsDialog, OrganizeDialog, PreferencesDialog, PropertiesDialog, fill_genres
from .djindex import DjIndex
from .djview import CommentsDialog
from .djsync import DjSync, PhoneDialog
from .phoneinbox import PhoneInbox
from .roundview import ROW, RoundPage, RoundSync
from .gonic_link import GonicLink
from .labelpage import LabelFinder, LabelPage
from .missingview import Finder, MissingPage, Row
from .numbers import Padder, short_numbers
from .onlineview import OnlineDialog
from .songview import SongsDialog, SpellingDialog
from .mixpanel import MixPanel, start_drag
from .factsview import FactsPage
from .headside import AlbumStyles, ArtistPictures
from .home import RECENT_MAX, HomePage, NavBar, album_of, finished, remember_folder
from .library import KIND, LIST_ID, PATH, FolderTree, PlaylistList, display_name, has_subfolders, same_path, subfolders
from .models import (COLUMN_IDS, COLUMNS, GENRE_COL, TrackModel, TrackView, album_order, bpm_of, bpm_text, format_time,
                     load_async, parse_bpm, scan_folder)
from .pages import LibraryPage, SavedPage, SearchPage, folder_tile, release_text, split_name
from .player import Player
from .smartview import RuleDialog, SmartPage
from .stars import StarBar
from .statsview import History, StatsPage
from .tidyview import TidyDialog
from .tracklist import CLEARABLE, TrackTable
from .traktorsync import TraktorSync
from .trayicon import show_in_taskbar
from .watch import FolderWatch
from .widgets import CheckMenu, CollectBar, CoverView, DoneBar, IconButton, NowLabel, OfferBar, PlayBar, SeekBar, Slider, TopBar

STATE_FILE = "state_qt.json"
LAYOUT = 2  # erhöhen, wenn gespeicherte Spalten/Aufteilungen nicht mehr passen
PLAYBAR_H = 92
MINI_WIDTH = 720
MAX_ADD = 2000  # so viele Titel eines Ordners kommen höchstens auf einmal in eine Playlist
MISSING_AFTER = 20000  # ms nach dem Start
SMART = "smart:"       # so beginnen die Kennungen schlauer Listen, alle anderen sind Playlists vom Server
RADIO_ID = SMART + "radio"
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


TRAKTOR = "traktor:"   # DJ-Seite: statt eines Tags eine Liste aus Traktor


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
        self._traktor_paths = []  # offene Traktor-Liste, auch was hier fehlt
        self._dj = None      # gezeigter DJ-Tag, z. B. „Breakcore/New“
        self._album = False  # zeigt die Liste gerade die Albumseite?
        self._head = None  # Album im großen Kopf, auf der Albumseite oder neben dem Baum
        self._here, self._trail = None, []  # gezeigte Seite und der Weg dorthin (Zurück)
        self.favorites = []  # Ordner mit Herz, die nur SePlayer kennt

        self.player = Player(self, volume=_number(self.state.get("volume"), 70) / 100.0,
                             level=self.state.get("same_loudness", True))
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
        self.find = self.top.search  # ganze Sammlung; self.search filtert nur die Liste

        self.lists, self.tree = PlaylistList(), FolderTree()
        self._last_nav = self.tree  # wohin ← aus der Liste zurückführt
        self.left = QWidget()
        self.left.setObjectName("side")
        self.left.setAttribute(Qt.WA_StyledBackground)
        self.left.setMinimumWidth(130)
        fl = QVBoxLayout(self.left)
        fl.setContentsMargins(0, 4, 0, 4)
        fl.setSpacing(5)
        self.nav = NavBar()
        fl.addWidget(self.nav)
        fl.addWidget(self.lists, 1)
        fl.addStretch(0)

        self.model = TrackModel(self)
        self.model.write_guard = self.player.release_file
        self.model.on_rated = self._on_rated
        self.proxy = TrackView(self.model, self)
        self.table = TrackTable(self.proxy)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.foot = QLabel()
        self.foot.setObjectName("foot")
        self.foot.setFixedHeight(25)
        self.offer_bar, self.done_bar = OfferBar(), DoneBar()
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        self.collect = CollectBar()
        rl.addWidget(self.collect)
        self.collection = Collection(self)
        self.dj = DjIndex(self)
        self.marks, self.checks, self.check = marks.Marks(), CheckIndex(self), CheckPage()
        self.again, self.round = RoundPage(), RoundSync(self)
        self.finder = Finder(self)
        self.finder.online = bool(self.state.get("missing_on"))
        self.lost = MissingPage(self.finder)
        self.history = History(self.state.get("listenbrainz_user") or "", self)
        self.facts = FactsPage(self.finder)
        self.compared = compared.Compared()
        self.pictures = ArtistPictures(lambda: self.finder.token, self)
        self.styles = AlbumStyles(self.pictures, self)
        self.portraits = ArtistPictures(lambda: self.finder.token, self)   # für die Künstlerseite, mit denselben Bildern
        self.portraits.shelf = self.pictures.shelf
        self.infos, self._info_job, self._prepared = ArtistInfos(lambda: self.finder.token, self), None, None
        self._more_of = None
        self.stats, self.smart = StatsPage(self.history), SmartPage()
        self._smart_paths, self._smart_want = {}, None  # zuletzt gezeigte Titel je Liste; Liste, die auf die Sammlung wartet
        self.plans = mixplan.Plans()
        self.mix = MixPanel(self.plans)
        self._mix_loader = None
        self.library = LibraryPage(self.tree, self.table, self.mix)
        self.search = self.library.filter
        self.saved, self.artist, self.results, self.home = SavedPage(), ArtistPage(), SearchPage(), HomePage()
        self.albums = self.saved.views["albums"]
        self.label, self.labels = LabelPage(), LabelFinder(lambda: self.finder.token, self)
        self.pages = QStackedWidget()
        for page in (self.library, self.saved, self.artist, self.label, self.results, self.home, self.check, self.again, self.lost,
                     self.stats, self.smart, self.facts):
            self.pages.addWidget(page)
        rl.addWidget(self.pages, 1)
        rl.addWidget(self.foot)
        rl.addWidget(self.done_bar)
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
        bar = PlayBar()
        bar.setFixedHeight(PLAYBAR_H)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(12, 1, 14, 0)
        lay.setSpacing(4)
        self.btn_prev = IconButton("prev", "Voriger Titel (Strg+←)")
        self.btn_play = IconButton("play", "Wiedergabe/Pause (Leertaste)", (52, 52), round_=True)
        self.btn_next = IconButton("next", "Nächster Titel (Strg+→)")
        for b in (self.btn_prev, self.btn_play, self.btn_next):
            b.icon_size = 22
            lay.addWidget(b)
        lay.addSpacing(6)
        self.cover = CoverView(margin=0)
        self.cover.setFixedSize(68, 68)
        lay.addWidget(self.cover)
        lay.addSpacing(2)

        self.now = NowLabel()
        self.time_cur, self.time_total = QLabel("0:00"), QLabel("0:00")
        self.slider = SeekBar(10000, "Position")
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
        mid.setContentsMargins(0, 6, 0, 0)
        mid.addWidget(self.now)
        mid.addLayout(row, 1)  # alles unter dem Titel gehört zum Abspielstreifen
        lay.addLayout(mid, 1)
        lay.addSpacing(8)

        self.now_stars = StarBar()
        self.now_stars.setEnabled(False)
        lay.addWidget(self.now_stars)
        self.btn_dj = QPushButton("DJ")
        self.btn_dj.setObjectName("djbtn")
        self.btn_dj.setCheckable(True)
        self.btn_dj.setEnabled(False)
        self.btn_dj.setFocusPolicy(Qt.NoFocus)
        self.btn_dj.setFixedSize(32, 24)
        lay.addWidget(self.btn_dj)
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
        bar.cover, bar.narrow, bar.tiny = self.cover, [self.volume], [self.cover, self.btn_loop, self.btn_mute]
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
        add("Suchen …", self._open_search, "Ctrl+Shift+F")
        self.act_pin = add("", self._love_shown, "Ctrl+D")
        add("Läuft gerade", self.show_playing, "Ctrl+L")
        add("Neu einlesen", self._refresh, "F5")
        m.addSeparator()
        view = m.addMenu("Ansicht")
        self.act_side = add("Seitenleiste", self._toggle_side, "Ctrl+B", view)
        self.act_side.setCheckable(True)
        self.act_mini = add("Mini-Player", self._toggle_mini, "Ctrl+M", view)
        self.act_mini.setCheckable(True)
        self.act_dark = add("Dunkles Design", self._toggle_theme, None, view)
        self.act_dark.setCheckable(True)
        self.act_check = add("Prüfung über der Titelliste", self._toggle_check_bar, None, view)
        self.act_check.setCheckable(True)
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
        path = self._shown_path()
        name = display_name(path).replace("&", "&&") if path else "Ordner"
        self.act_pin.setText(f"„{name}“ nicht mehr merken" if path and self.is_loved(path) else f"„{name}“ merken")
        self.act_pin.setEnabled(bool(path))
        self.act_side.setChecked(not self.left.isHidden())
        self.act_mini.setChecked(self._mini_restore is not None)
        self.act_dark.setChecked(self.dark)
        self.act_check.setChecked(self.state.get("check_bar", True))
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
        if getattr(sys, "frozen", False):  # aus dem Quellcode gestartet beträfe es python.exe
            self._show_tray_icon()

    def _show_tray_icon(self, tries=10):
        """Windows trägt ein neues Icon erst kurz nach dem Anzeigen ein."""
        if not show_in_taskbar() and tries:
            QTimer.singleShot(1000, self, lambda: self._show_tray_icon(tries - 1))

    def _connect(self):
        self.top.menu_btn.clicked.connect(
            lambda: self.menu.popup(self.top.menu_btn.mapToGlobal(self.top.menu_btn.rect().bottomLeft())))
        self.top.side_btn.clicked.connect(self._toggle_side)
        self.top.theme_btn.clicked.connect(self._toggle_theme)
        self.top.mini_btn.clicked.connect(self._toggle_mini)
        self.top.where.navigate.connect(self.goto_folder)
        self.search.textChanged.connect(self._on_search)
        self.search.returnPressed.connect(self._focus_main)
        self._find_timer = QTimer(self, singleShot=True, interval=120)
        self._find_timer.timeout.connect(self._show_results)
        self.find.textChanged.connect(self._on_find)
        self.find.returnPressed.connect(self._enter_results)
        self.results.open_track.connect(self.goto_track)
        self.collection.changed.connect(self._on_collection)
        self.top.back_btn.clicked.connect(self.go_back)

        for view, other in ((self.lists, self.tree), (self.tree, self.lists)):
            view.setContextMenuPolicy(Qt.CustomContextMenu)
            view.chosen.connect(lambda path, rec: self.show_folder(path, rec))
            view.play_requested.connect(self._play_folder)
            view.playlist_chosen.connect(self.show_playlist)
            view.focus_list.connect(self._focus_main)
            view.toggle_play.connect(self.toggle_play)
            view.customContextMenuRequested.connect(lambda pos, v=view: self._tree_menu(v, pos))
            view.selectionModel().selectionChanged.connect(
                lambda _new, _old, v=view, o=other: self._on_nav_selection(v, o))
        self.library.letters.jump.connect(self._jump_letter)
        self.library.heart.clicked.connect(self._love_shown)
        self.artist.heart.clicked.connect(self._love_shown)
        self.label.heart.clicked.connect(self._love_shown)
        head = self.library.album
        head.heart.clicked.connect(self._love_shown)
        head.play.clicked.connect(self._play_shown_album)
        head.shuffle.clicked.connect(self._shuffle_shown_album)
        head.artist.clicked.connect(self._open_album_artist)
        head.folder.clicked.connect(self._show_library)
        head.badge.clicked.connect(lambda: self._make_cover())
        head.online.clicked.connect(lambda: self._compare_online())
        head.picture.clicked.connect(self._open_album_artist)
        head.more.head.clicked.connect(self._open_album_artist)
        head.more.strip.opened.connect(self._open_more)
        head.customContextMenuRequested.connect(lambda pos: self._picture_menu(head.mapToGlobal(pos)))
        self.pictures.ready.connect(head.set_picture)
        self.pictures.note.connect(self.message)
        self.styles.ready.connect(head.set_styles)
        self.history.changed.connect(self._update_mine)
        self.model.track_edited.connect(lambda _track: self._update_mine())
        head.again.clicked.connect(lambda: self._again_entry(self._head)[1]())
        self.artist.folder.clicked.connect(lambda: self.goto_folder(self.artist.path))
        self.label.folder.clicked.connect(lambda: self.goto_folder(self.label.path))
        self.now.clicked.connect(self.show_playing)
        self.now.has_page = lambda: bool(self._playing_artist())
        self.now.artist_clicked.connect(lambda: self.show_artist(self._playing_artist()))
        self.lists.folded.connect(lambda closed: self.state.update(playlists_closed=closed))
        self.top.collect_btn.clicked.connect(lambda: self._set_collect(self.collect.isHidden()))
        self.collect.closed.connect(lambda: self._set_collect(False))
        self.collect.menu.aboutToShow.connect(self._fill_collect_menu)
        self.table.collect_clicked.connect(self._collect_row)
        self.btn_add.clicked.connect(self._show_add_menu)
        self.btn_dj.clicked.connect(self._show_dj_menu)
        self.table.dj_clicked.connect(lambda pos: self._dj_menu(self.selected_tracks()).popup(pos))
        self.table.genre_clicked.connect(self._show_genre_menu)
        self.table.clear_asked.connect(self._clear_field)
        self.model.on_dj = lambda track: self.dj.set(
            track["path"], track.get("djtags") or "", track.get("old_comment") or "")
        self.nav.dj.connect(lambda: self.show_dj())
        self.nav.check.connect(self.show_check)
        self.nav.again.connect(self.show_again)
        self.nav.missing.connect(self.show_missing)
        self.lost.toggled.connect(self._toggle_missing)
        self.lost.looked.connect(self._lost_covers)
        self.infos.cover.connect(self.lost.list.set_cover)
        self.lost.list.menu.connect(self._missing_menu)
        self.lost.list.refused.connect(lambda row: self._miss(row, missing.NO))
        self.library.title.clicked.connect(
            lambda: (self.show_label if self._is_label(self._folder) else self.show_artist)(self._folder))
        self.label.go.clicked.connect(self.show_missing)
        self.label.again.clicked.connect(lambda: self._search_label(force=True))
        self.label.other.clicked.connect(self._name_label)
        self.label.menu.connect(self._label_menu)
        self.label.refused.connect(lambda r: self._miss(self._label_row(r), missing.NO))
        self.label.changed.connect(self._label_covers)
        self.labels.found.connect(self.label.show_found)
        self.infos.cover.connect(self.label.set_cover)
        self._label_asked = None                 # (Ordner, Sammlung, Künstler, online) der letzten Suche
        self.artist.missing.clicked.connect(self._missing_of_artist)
        self.artist.more.connect(self._more_of_artist)
        self.artist.menu.connect(self._missing_menu)
        self.artist.refused.connect(lambda row: self._miss(row, missing.NO))
        self.artist.portrait.clicked.connect(lambda: self._picture_menu(QCursor.pos(), self.portraits))
        self.portraits.ready.connect(self.artist.set_picture)
        self.portraits.note.connect(self.message)
        self.infos.info.connect(self._on_artist_info)
        self.infos.cover.connect(self.artist.set_cover)
        self.finder.changed.connect(self._fill_lost)
        self._beside = None                      # Stand der Sammlung, zu dem die Seite neben dem Baum gehört
        self._beside_timer = QTimer(self, singleShot=True, interval=250)
        self._beside_timer.timeout.connect(self._fill_lost)
        self._beside_timer.timeout.connect(self._search_label)
        self.finder.changed.connect(self._hide_unwanted)
        self.finder.changed.connect(self._search_label)
        self._prepare = QTimer(self, singleShot=True, interval=20000)   # Vorrat für die Lieblingskünstler
        self._prepare.timeout.connect(self._prepare_infos)
        self.finder.changed.connect(lambda: self._prepare.isActive() or self._prepare.start())
        self.again.list.opened.connect(self.show_album)
        self.again.list.customContextMenuRequested.connect(self._again_menu)
        self.again.end.clicked.connect(self._end_round)
        self.round.changed.connect(self._on_round)
        self.round.note.connect(lambda text: self.message(text, 10000))
        self.model.round_of = self.round.round.get
        self.tree.mark_of = self._tree_mark
        self.tree.mark_clicked.connect(lambda path: self._mark(path, NEXT[self.marks.get(path)]))
        self.check.mark_of = self.marks.get
        self.checks.verdict, self.checks.loose = self.marks.verdict, self.marks.is_loose
        self.checks.seen = lambda folder, tracks: self.compared.get(folder, tracks) is not None
        self.finder.loose = lambda folder: folder in self.checks.results and self.checks.results[folder].loose
        self.check.list.menu.connect(self._check_menu)
        self.padder = Padder(self, self.checks)
        self.padder.progress.connect(lambda done, total: self.check.set_numbers(0, (done, total)) if self.padder.running else None)
        self.padder.done.connect(self._on_padded)
        self.check.pad.connect(self._pad_all)
        self.check.tidy.connect(self._open_tidy)
        self.tidy = None
        self.check.list.opened.connect(self._open_checked)
        self.check.list.mark.connect(self._mark_menu)
        self.check.again.connect(lambda: self._refresh_checks(force=True))
        self.checks.album.connect(self._on_album_checked)
        self.checks.changed.connect(self._on_checked)
        self.checks.progress.connect(lambda *_: self._check_status())
        self._check_timer = QTimer(self, singleShot=True, interval=300)
        self._check_timer.timeout.connect(self._look_at_album)
        self.model.track_edited.connect(lambda _track: self._check_timer.start())
        bar = self.library.check
        bar.marked.connect(lambda mark: self._mark(self._check_target(), mark))
        bar.cover.connect(lambda: self._make_cover())
        bar.repair.connect(self._repair)
        bar.other.connect(self._overrule)
        bar.undo.connect(lambda kind: self._set_fine(kind, False))
        self.library.dj.chosen.connect(self.show_dj)
        self.library.dj.traktor.clicked.connect(lambda: self._toggle_traktor())
        self.library.traktor.chosen.connect(lambda key: self.show_dj(TRAKTOR + key))
        self.library.traktor.new.clicked.connect(lambda: self._new_traktor())
        self.library.traktor.menu.connect(self._traktor_menu)
        self.library.traktor.tree.dropped.connect(self._add_to_traktor)
        self.table.take_out.connect(self._take_from_traktor)
        self.library.dj.comments.clicked.connect(self._show_old_comments)
        self.library.dj.plan.clicked.connect(self._show_mix)
        self.mix.closed.connect(lambda: self._show_mix(False))
        self.mix.changed.connect(self._on_mix_changed)
        self.mix.play.connect(self._play_mix)
        self.mix.save.connect(self._save_mix)
        self.mix.finished.connect(self._finish_mix)
        self.mix.suggest = self._mix_name
        self.mix.confirm = lambda text: QMessageBox.question(self, "Mix-Plan", text) == QMessageBox.Yes
        self.model.track_edited.connect(self._on_mix_track)
        self.dj.progress.connect(lambda *_: self._update_dj_head())
        self.dj.changed.connect(self._on_dj_index)
        self.player.state_changed.connect(lambda _playing: self._mark_album())
        for view in self._tile_views():
            view.loved = self.is_loved
            view.opened.connect(self._open_tile)
            view.play_here.connect(self._play_album_here)
            view.love.connect(self._love_tile)
            view.menu.connect(self._album_menu)
            view.toggle_play.connect(self.toggle_play)
        self.nav.start.connect(self.show_home)
        self.nav.playing.connect(self.show_playing)
        self.nav.search.connect(self._open_search)
        self.nav.library.connect(self._show_library)
        self.nav.stats.connect(self.show_stats)
        self.nav.smart.connect(self.show_smart)
        self.nav.facts.connect(self.show_facts)
        self.facts.toggled.connect(self._toggle_missing)
        self.facts.list.opened.connect(lambda row: self._open_checked(row.key[1]))
        self.facts.list.linked.connect(self._settle_fact)
        self.facts.list.menu.connect(self._facts_menu)
        self.history.named.connect(self._on_listenbrainz)
        self.stats.connect_asked.connect(self._ask_listenbrainz)
        self.stats.reported = lambda: self.link.sync.listens.status() if self.link.sync else ""
        self.stats.list.opened.connect(self._open_heard)
        self.stats.list.played.connect(lambda row: self._open_heard(row, True))
        self.stats.list.menu.connect(self._stats_menu)
        self.smart.radio.connect(lambda: self.show_smart_list(RADIO_ID, True))
        self.smart.new.connect(lambda: self._edit_rule(None))
        self.smart.list.opened.connect(lambda row: self.show_smart_list(SMART + row.key))
        self.smart.list.played.connect(lambda row: self.show_smart_list(SMART + row.key, True))
        self.smart.list.menu.connect(self._smart_menu)
        self.nav.saved.connect(self.show_saved)
        self.saved.tab_changed.connect(self._on_saved_tab)
        self.home.choose_new_folder.connect(self._choose_new_folder)
        self.home.loved.link.clicked.connect(lambda: self.show_saved("albums"))
        self.home.artists.link.clicked.connect(lambda: self.show_saved("artists"))
        self.table.play_row.connect(self.play_row)
        self.table.rate_clicked.connect(self._rate_row)
        self.table.focus_tree.connect(self._leave_table)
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
        self.link.heard.connect(self.history.add)
        self.djsync = DjSync(self.dj, self)
        self.djsync.apply = self._dj_from_phone
        self.djsync.ask = lambda text: QMessageBox.question(self, "DJ-Tags am Handy", text) == QMessageBox.Yes
        self.djsync.note.connect(lambda text, running: text and self.message(text, 60000 if running else 10000))
        self.link.watch = rounds.owns
        self.link.rescued.connect(self._on_rescued)
        self.link.skip = lambda listed: self.djsync.lists.owns(listed) or inbox.owns(listed) or rounds.owns(listed)
        self.link.refreshed.connect(self.round.kick)
        self.inbox = PhoneInbox(self)
        self.inbox.apply = self._from_phone
        self.inbox.new_folder = lambda: self.state.get("new_folder")
        self.inbox.note.connect(lambda text: self.message(text, 10000))
        self.link.refreshed.connect(self.inbox.kick)
        self.traktor = TraktorSync(self)
        self.traktor.write, self.traktor.ask, self.traktor.settle = self._from_traktor, self._ask_traktor, self._settle_traktor
        self.traktor.choose = self._choose_newer
        self.traktor.listed.connect(self._fill_traktor)
        self.traktor.note.connect(lambda text, running: self.message(text, 60000 if running else 15000))
        self.link.stars_missing.connect(self._stars_from_server)
        self.link.refreshed.connect(self._look_at_phone)
        self.dj.changed.connect(lambda _scanned: self.djsync.kick())
        self.dj.changed.connect(self._know_dj_lists)
        self.library.dj.phone.clicked.connect(self._choose_phone_tags)
        self.link.lists_changed.connect(self._on_lists)
        self._played_here = set()  # Ordner, die seit dem Start hier gespielt wurden
        self.link.recent_found.connect(self._on_recent)
        self.link.failed.connect(self._on_server_failed)
        self.link.upload_changed.connect(lambda text, running: self.message(text, 4000 if running else 20000))
        self.link.refreshed.connect(self._move_favorites)
        self.tree.loved = self.is_loved
        self.link.offer_changed.connect(self._show_offer)
        self.link.continued.connect(lambda path: self.goto_folder(os.path.dirname(path)))
        self.offer_bar.accepted.connect(self.link.accept)
        self.offer_bar.dismissed.connect(self.link.dismiss)
        self.home.card.accepted.connect(self.link.accept)
        self.home.card.dismissed.connect(self.link.dismiss)
        self.pages.currentChanged.connect(lambda _n: self._show_offer(self.link.offer))
        self.done_bar.accepted.connect(lambda path: self._love(path, True))
        self.done_bar.show_folder.connect(lambda path: reveal(path))
        self._rated, self._asked, self._rated_job = set(), set(), None
        self._phone_writes = False  # gerade schreibt _from_phone
        self._rated_timer = QTimer(self, singleShot=True, interval=700)
        self._rated_timer.timeout.connect(self._check_finished)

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
        shortcut("Alt+Left", self.go_back)
        shortcut("Ctrl+G", lambda: self._mark_shown(marks.OK))
        shortcut("Ctrl+R", lambda: self._mark_shown(marks.TODO))
        leave = QShortcut(QKeySequence(Qt.Key_Escape), self.find, self._leave_find)
        leave.setContext(Qt.WidgetShortcut)
        enter = QShortcut(QKeySequence(Qt.Key_Down), self.find, self._enter_results)
        enter.setContext(Qt.WidgetShortcut)
        esc = QShortcut(QKeySequence(Qt.Key_Escape), self.search, self._leave_search)
        esc.setContext(Qt.WidgetShortcut)
        down = QShortcut(QKeySequence(Qt.Key_Down), self.search, self._focus_main)
        down.setContext(Qt.WidgetShortcut)

        self._foot_timer = QTimer(self, singleShot=True)
        self._foot_timer.timeout.connect(self._update_foot)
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
            self.show_folder(folder, bool(cd_folders(folder)), then=(lambda _t: self._resume(track)) if track else None)
            self.tree.select_path(folder)
        else:
            self._update_view()
        self.tree.setFocus()
        self.link.configure(gonic.load_config())
        self.djsync.configure(self.link.sync)
        self.inbox.configure(self.link.sync)
        self.round.configure(self.link.sync)
        self._configure_traktor()
        self._refresh_collection()
        if self.state.get("missing_on"):  # sucht auch weiter, wenn die Seite nicht offen ist
            QTimer.singleShot(MISSING_AFTER, self._refresh_checks)
        if self.state.get("start_home", True):
            self.show_home()  # der letzte Ordner lädt dahinter, „Bibliothek“ führt zu ihm zurück

    def _show_offer(self, offer):
        """Ein anderes Gerät hat zuletzt gespielt: große Karte auf der Startseite, sonst eine Leiste unten."""
        if offer:
            title = f"{offer.artist} – {offer.title}" if offer.artist else offer.title
            where = f"{format_time(offer.position)}, {offer.device}"
            self.offer_bar.set_offer(title, where)
            folder = album_folder(os.path.dirname(offer.paths[offer.index]))
            self.home.card.set_offer(title, display_name(folder), where, folder)
        self.home.card.setVisible(offer is not None)
        self.offer_bar.setVisible(offer is not None and not self._home_shown())

    # ---------- Prüfen und Ampel ----------
    def _check_target(self):
        """Das Album, zu dem der offene Ordner gehört; bei CD1/CD2 der Ordner darüber."""
        if not self._folder or self._playlist or self._dj:
            return None
        if self._recursive and not self._album and not cd_folders(self._folder):  # „Alle“
            return None
        return album_folder(os.path.normpath(self._folder))

    def _show_check_bar(self):
        bar, target = self.library.check, self._check_target()
        wanted = target is not None and self.state.get("check_bar", True)
        if not wanted:
            bar.hide()
        elif not (bar.result and same_path(bar.result.path, target)):
            bar.show_result(None)
            bar.show_mark(self.marks.get(target))

    def _look_at_album(self):
        target = self._check_target()
        if self._loader or not target:
            return
        self._show_check_bar()
        if self.state.get("check_bar", True):
            self.library.check.setVisible(self.model.rowCount() > 0)
        self.checks.look(target)

    def _on_album_checked(self, result):
        bar, target = self.library.check, self._check_target()
        if self.marks.adopt({result.path: result.sign}):
            self._marks_changed()
        self.finder.look(result.path, result.files)
        if target and same_path(target, result.path) and not self._loader:
            bar.show_result(result)
            bar.show_mark(self.marks.get(target))
            bar.setVisible(bool(result.count) and self.state.get("check_bar", True))
            if not self._album and result.count and (result.loose and not result.single) == bool(self._head):
                self._update_view()  # erst jetzt steht fest, ob es ein Album ist
            if self._head and same_path(self._head, target):
                self.library.album.set_cover_state(" · ".join(f.text for f in result.findings if f.kind == "cover")
                                                   if result.count and not result.loose and not result.default else None)
                self._update_compared()

    def _toggle_check_bar(self):
        self.state["check_bar"] = not self.state.get("check_bar", True)
        self._show_check_bar()
        self._look_at_album()

    def _tree_mark(self, path):
        """Für den Baum: (Farbe, Ring statt Punkt, anklickbar)."""
        mark, album = self.marks.get(path), self.marks.is_album(path)
        if mark:
            return mark, False, True
        total, good, bad = self.marks.below(path)
        return (marks.TODO if bad else marks.OK if total and good == total else None), True, album

    def _mark(self, path, mark):
        if not path:
            return
        path = os.path.normpath(path)
        result = self.library.check.result
        if not (result and same_path(result.path, path)):
            result = self.checks.results.get(path)
        self.marks.set(path, mark, result.sign if result else "")
        self.checks.look(path)  # trägt das Kennzeichen nach; Grün bestätigt außerdem die Sterne
        self._marks_changed()
        self.message(f"„{display_name(path)}“ ist " + {marks.OK: "grün: fertig", marks.TODO: "rot: noch offen"}.get(
            mark, "nicht mehr markiert"))

    def _mark_menu(self, path, pos):
        """Auf der Seite „Prüfen“: fragen statt durchschalten, denn ein fertiges Album verschwindet dort aus der Liste."""
        m, now = QMenu(self), self.marks.get(path)
        m.setAttribute(Qt.WA_DeleteOnClose)
        for mark, text in ((marks.OK, "Album ist fertig (grün)"), (marks.TODO, "Muss ich noch machen (rot)"), (None, "Keine Markierung")):
            action = m.addAction(text, lambda mark=mark: self._mark(path, mark))
            action.setCheckable(True)
            action.setChecked(mark == now)
        m.popup(pos)

    # ---------- Einzeltitel ----------
    def _is_loose(self, path):
        """Einzeltitel statt Album? Was die Prüfung am Ordner gesehen hat, gilt; vorher die Übersicht der Sammlung."""
        shown = self.library.check.result
        result = shown if shown and same_path(shown.path, path) else self.checks.results.get(path)
        return result.loose if result else self.marks.is_loose(path)

    def _has_head(self, path):
        """Alben haben ihren großen Kopf, Ordner mit lauter Einzeltiteln auch; nicht aber Künstlerordner mit Alben darunter."""
        result = self.library.check.result
        return result.single if result and result.loose and same_path(result.path, path) else not self._is_loose(path)

    def _loose_entry(self, path):
        on = not self._is_loose(path)
        return "Als Einzeltitel prüfen" if on else "Als Album prüfen", lambda: self._set_loose(path, on)

    def _set_loose(self, path, on, below=False):
        self.marks.set_loose(path, on)
        self.library.check.result = None
        self._look_at_album()
        self._refresh_checks(force=True)
        self.message(f"„{display_name(path)}“ wird jetzt als {'Einzeltitel' if on else 'Alben' if below else 'Album'} geprüft")

    def _check_menu(self, result, pos):
        m = QMenu(self)
        m.setAttribute(Qt.WA_DeleteOnClose)
        for text, slot in sorted([self._loose_entry(result.path), ("Im Dateimanager öffnen", lambda: reveal(result.path)),
                                  ("In der Bibliothek zeigen", lambda: self._open_checked(result.path))]):
            m.addAction(text, slot)
        m.popup(pos)

    def _marks_changed(self):
        target = self._check_target()
        if target:
            self.library.check.show_mark(self.marks.get(target))
        self.tree.viewport().update()
        self.check.fill()

    def _mark_shown(self, mark):
        page, path = self.pages.currentWidget(), None
        if page is self.check:
            index = self.check.list.currentIndex()
            path = self.check.list.model().rows[index.row()].path if index.isValid() else None
        elif page is self.library and self.model.rowCount():
            path = self._check_target()
        if path:
            self._mark(path, None if self.marks.get(path) == mark else mark)

    def _repair(self, finding, pos):
        """Hinweis angeklickt: gleich die passende Reparatur, als Dialog oder als kleines Menü."""
        if finding.kind == "bild" or finding.kind == "cover" and self._no_picture() and self._default_cover():
            self._default_menu(finding, pos)
            return
        if finding.kind == "klein":
            self._fix_spelling([self._track_of(p) for p in self.library.check.result.files])
            return
        if finding.fix == "pad":
            self._pad(finding.paths)
            return
        if finding.fix == "letters":
            self._mend_letters(finding.paths)
            return
        if finding.fix == "year":
            self._year_menu(finding, pos)
            return
        kind, result = finding.kind, self.library.check.result
        old_tags = any(not result.files[p]["djtags"] and djtags.effective("", result.files[p]["old_comment"])
                       for p in finding.paths if p in result.files)
        dialog = {"cover": self._make_cover, "online": lambda: self._compare_online(result.path), "name": self._names_from_tags, "kommentar": self._clear_adverts,
                  "dateien": self._trash_others, "nummer": self._numbers_from_names if from_names(result) else None,
                  "dj": self._write_old_djtags if old_tags else None}.get(kind)
        if dialog:
            dialog()
            return
        tracks = [self._track_of(p) for p in finding.paths]
        if kind == "tags":
            self._select_paths(finding.paths)
            self._open_properties(tracks)
            return
        if kind == "genre":
            m = self._genre_menu(tracks)
        elif kind == "dj":
            m = self._dj_menu(tracks)
        else:
            m = QMenu(self)
            if kind == "sterne":
                for stars in range(5, 0, -1):
                    m.addAction("★" * stars, lambda s=stars: self._rate_tracks(tracks, s))
            elif kind in ("alt", "datum"):
                m.addAction("Sterne bestätigen: stimmen noch", lambda: self._confirm_stars(tracks))
        self._add_overrule(m, finding)
        m.setAttribute(Qt.WA_DeleteOnClose)
        m.popup(pos)

    # ---------- Standardbild ----------
    def _default_cover(self):
        """Pfad von „Cover_Default.jpg“ im Musikordner oder None."""
        root = self._check_root()
        try:
            name = check.default_cover(os.listdir(root)) if root else None
        except OSError:
            name = None
        return os.path.join(root, name) if name else None

    def _no_picture(self):
        result = self.library.check.result
        return not check.read_cover_file(result.path) and not any(f["cover"] for f in result.files.values())

    def _default_menu(self, finding, pos):
        m, folder = QMenu(self), self.library.check.result.path
        default = self._default_cover()
        if default:
            m.addAction("Standardbild in den Ordner legen", lambda: self._put_default(default, folder))
        m.addAction("Eigenes Cover machen …", self._make_cover)
        self._add_overrule(m, finding)
        m.setAttribute(Qt.WA_DeleteOnClose)
        m.popup(pos)

    def _put_default(self, default, folder):
        try:
            if not check.default_cover(os.listdir(folder)):
                shutil.copyfile(default, os.path.join(folder, os.path.basename(default)))
        except OSError as exc:
            QMessageBox.warning(self, "Standardbild", f"Das ging nicht:\n{exc.strerror or exc}")
            return
        for view in self._tile_views():
            view.covers.pop(folder, None)
        self._cover_changed()
        self._look_at_album()
        self.message("Standardbild liegt im Ordner")

    # ---------- Groß- und Kleinschreibung ----------
    def _fix_spelling(self, tracks=None):
        plan = spelling.plan(tracks or self.selected_tracks())
        if not plan:
            self.message("An der Groß- und Kleinschreibung gibt es nichts zu ändern")
            return
        with shown(SpellingDialog(self, plan)) as dialog:
            if dialog.exec():
                self._write_plan(dialog.chosen(), "Groß- und Kleinschreibung")

    # ---------- Jahr im Ordnernamen und in den Titeln verschieden ----------
    def _year_menu(self, finding, pos):
        """Was stimmt, weiß nur der Nutzer: beide Richtungen anbieten."""
        result, m = self.library.check.result, QMenu(self)
        folder, years = result.path, {f["year"] for f in result.files.values()}
        name = os.path.basename(folder)
        if len(years) == 1:
            year = next(iter(years))
            m.addAction(f"{year} stimmt: Ordner umbenennen …", lambda: self._rename_album(folder, f"[{year}]{name[6:]}"))
        m.addAction(f"{name[1:5]} stimmt: in die Titel schreiben", lambda: self._write_years(finding.paths, name[1:5]))
        self._add_overrule(m, finding)
        m.setAttribute(Qt.WA_DeleteOnClose)
        m.popup(pos)

    def _write_years(self, paths, year):
        done = sum(self.model.write_fields(self._track_of(p), {"year": year}) for p in paths)
        self.library.album.set_release(release_text(self.model.tracks))
        self.message(f"Jahr {year} in {done} Titel geschrieben")

    def _rename_album(self, old, name):
        new = os.path.join(os.path.dirname(old), name)
        text = (f"{os.path.basename(old)}  →  {name}\n\nSterne, Markierung und Mix-Pläne nimmt SePlayer mit. Playlists und Herzen "
                "kommen nach, sobald der Musikserver den Ordner neu eingelesen hat. Nur Traktor kennt die Titel danach noch "
                "unter dem alten Ordner.")
        if QMessageBox.question(self, "Ordner umbenennen", text) != QMessageBox.Yes:
            return
        root = os.path.normcase(old) + os.sep

        def moved(path):
            return new + path[len(old):] if os.path.normcase(path).startswith(root) else path
        playing = self.player.current
        try:
            if playing and moved(playing["path"]) != playing["path"]:
                with self.player.release_file(playing["path"], moved(playing["path"])):
                    rename_folder(old, new)
            else:
                rename_folder(old, new)
        except OSError as exc:
            QMessageBox.warning(self, "Ordner umbenennen", f"Das ging nicht. Vielleicht ist der Ordner noch in einem anderen Programm "
                                                           f"offen.\n\n{exc.strerror or exc}")
            return
        paths = {t["path"]: moved(t["path"]) for t in self.model.tracks}
        for track in {id(t): t for t in (*self.model.tracks, *self.player.queue)}.values():
            track["path"] = moved(track["path"])
        for track in self.model.tracks:
            if track.get("rating"):
                self.link.rate(track)  # für den Server ist es ein neuer Titel ohne Sterne
        self._files_moved(paths)
        self.state["recent_folders"] = [new if same_path(p, old) else p for p in self.state.get("recent_folders") or []]
        self._head = None
        self.show_album(new)
        self.tree.refresh()
        self.tree.select_path(new)
        self.message(f"Ordner heißt jetzt „{name}“")

    def _files_moved(self, paths):
        """Nach jedem Umbenennen: {alt: neu}. Alles, was sich Dateien merkt, zieht mit."""
        if not paths:
            return
        self.link.moved(paths)
        self.traktor.lists.moved(paths)
        self.round.moved(paths)
        self.history.moved(paths)
        if self.plans.moved(paths):
            self.mix.refresh()
            self._read_mix()

    def _on_rescued(self, titles, albums):
        parts = [f"{titles} umbenannte{'r' if titles == 1 else ''} Titel wieder in den Playlists"] * bool(titles)
        parts += [f"{albums} Herz{'en' if albums != 1 else ''} wieder da"] * bool(albums)
        self.message(", ".join(parts), 10000)

    # ---------- Zweistellige Titelnummern ----------
    def _pad(self, paths):
        """Wenige Dateien, auch die gerade laufende; liefert die, bei denen es nicht ging."""
        failed = []
        for path in paths:
            with self.player.release_file(path):
                ok = taglib.pad_track(path)
            if not ok:
                failed.append(path)
                continue
            self.checks.padded(path)
            self.watch.note(path)
            track = next((t for t in (*self.model.tracks, self.player.current) if t and t["path"] == path), None)
            if track:
                track["track"] = taglib.tidy_track(track["track"])
                self.model.refresh_track(track)
        self._check_timer.start()
        if failed:
            QMessageBox.warning(self, "Titelnummern", "Konnte nicht geschrieben werden bei:\n" + "\n".join(
                os.path.basename(p) for p in failed[:10]) + f"\n\n{taglib.last_error or ''}")
        else:
            self.message(f"{len(paths)} Titelnummer{'n' if len(paths) != 1 else ''} zweistellig geschrieben")
        return failed

    def _open_tidy(self):
        if self.tidy:
            self.tidy.activateWindow()
            return
        root = self._check_root()
        if not root or not os.path.isdir(root):
            self.message("Den Musikordner gibt es gerade nicht")
            return
        self.tidy = TidyDialog(self, root, lambda: self.player.current and self.player.current["path"])
        self.tidy.finished.connect(self._tidy_closed)
        self.tidy.show()

    def _tidy_closed(self, _result):
        self.tidy = None

    def _pad_all(self):
        if self.padder.running:
            self.padder.halt()
            return
        paths = short_numbers(self.checks.results.values())
        number = f"{len(paths):,}".replace(",", ".")
        if paths and QMessageBox.question(
                self, "Titelnummern", f"In {number} Dateien wird die Titelnummer zweistellig geschrieben, also „01“ statt „1“. "
                "Sonst ändert sich nichts.\n\nBei vielen Dateien dauert das eine Weile. Du kannst inzwischen weiterhören und "
                "jederzeit anhalten. Danach überträgt dein Abgleich die geänderten Dateien neu. Sieh vorher nach, "
                "ob deine letzte Sicherung frisch ist.\n\nJetzt schreiben?") == QMessageBox.Yes:
            self.check.set_numbers(0, (0, len(paths)))
            self.padder.start(paths)

    def _on_padded(self, done, failed, stopped):
        busy = [p for p in failed if self.player.current and same_path(p, self.player.current["path"])]
        left = [p for p in failed if p not in busy]
        if busy and not self._pad(busy):  # lief gerade und war deshalb gesperrt
            done += len(busy)
        self.message(f"{done} Titelnummern zweistellig geschrieben" + (", angehalten" if stopped else "")
                     + (f". Bei {len(left)} Dateien ging es nicht" if left else ""), 15000)
        self._refresh_checks(force=True)
        self._check_timer.start()

    def _overrule(self, finding, pos):
        m = QMenu(self)
        m.setAttribute(Qt.WA_DeleteOnClose)
        self._add_overrule(m, finding)
        m.popup(pos)

    def _add_overrule(self, m, finding):
        if m.actions():
            m.addSeparator()
        if finding.paths and finding.kind != "dateien":
            m.addAction("Titel in der Liste zeigen", lambda: self._select_paths(finding.paths))
        m.addAction("Passt so, hier nicht mehr melden", lambda: self._set_fine(finding.kind, True))

    def _set_fine(self, kind, on):
        result = self.library.check.result
        self.marks.set_fine(result.path, kind, on, result.sign)
        self.checks.look(result.path)
        self.message("Wird bei diesem Album nicht mehr gemeldet" if on else "Wird wieder gemeldet")

    def _select_paths(self, paths):
        self.table.select_paths(paths, paths[0] if paths else None, 0)
        self.table.take_focus()

    def _track_of(self, path):
        return next((t for t in self.model.tracks if t["path"] == path), None) or taglib.read_metadata(path)

    def _ask_changes(self, title, question, lines):
        if len(lines) > 14:
            lines = lines[:14] + [f"… und {len(lines) - 14} weitere"]
        return QMessageBox.question(self, title, question + "\n\n" + "\n".join(lines)) == QMessageBox.Yes

    def _numbers_from_names(self):
        plan = from_names(self.library.check.result)
        if self._ask_changes("Titelnummern", f"{len(plan)} Titelnummern in die Dateien schreiben?",
                             [f"{n}  ←  {os.path.basename(p)}" for p, n in plan.items()]):
            done = sum(self.model.write_fields(self._track_of(p), {"track": f"{n:02d}"}) for p, n in plan.items())
            self.message(f"{done} Titelnummern geschrieben")

    def _mend_letters(self, paths):
        """Verlorene Umlaute in den Tags aus dem Dateinamen holen."""
        files = self.library.check.result.files
        plan = {p: check.lost_letters(p, files[p]) for p in paths if p in files}
        lines = [f"{files[p][key]}  →  {text}" for p, fields in plan.items() for key, text in fields.items()]
        if self._ask_changes("Umlaute", "Im Tag fehlt ein Umlaut, im Dateinamen steht er noch. So in den Tag schreiben?", lines):
            done = sum(self.model.write_fields(self._track_of(p), fields) for p, fields in plan.items())
            self.message("1 Titel berichtigt" if done == 1 else f"{done} Titel berichtigt")

    def _names_from_tags(self):
        result = self.library.check.result
        wrong = next((f.paths for f in result.findings if f.kind == "name"), [])
        paths = [p for p in wrong if (str(result.files[p]["track"]).strip() or len(result.files) == 1) and result.files[p]["artist"].strip()
                 and result.files[p]["title"].strip()]
        if len(paths) < len(wrong):
            QMessageBox.information(self, "Umbenennen", f"Bei {len(wrong) - len(paths)} Dateien fehlen Nummer, Interpret oder "
                                    "Titel in den Tags. Sie behalten vorerst ihren Namen.")
        if paths:
            self._open_organize([self._track_of(p) for p in paths])

    def _clear_adverts(self):
        result = self.library.check.result
        paths = next((f.paths for f in result.findings if f.kind == "kommentar"), [])
        if self._ask_changes("Kommentare", f"Bei {len(paths)} Titeln den Kommentar leeren?",
                             list(dict.fromkeys(" ".join(result.files[p]["comment"].split())[:90] for p in paths))):
            done = sum(self.model.write_fields(self._track_of(p), {"comment": ""}) for p in paths)
            self.message(f"{done} Kommentare geleert")

    def _confirm_stars(self, tracks):
        """Dieselben Sterne mit dem heutigen Datum."""
        done = sum(self.model.write_rating(t, t["rating"]) for t in tracks)
        self.message(f"{done} Bewertungen bestätigt")
        self._check_timer.start()

    def _trash_others(self):
        result = self.library.check.result
        paths = next((f.paths for f in result.findings if f.kind == "dateien"), [])
        with shown(TrashDialog(self, result.path, paths)) as dialog:
            if not dialog.exec():
                return
            chosen = dialog.chosen()
        stuck = trash(chosen)
        if stuck:
            QMessageBox.warning(self, "Papierkorb", "Ließ sich nicht löschen:\n" + "\n".join(stuck[:10]))
        self.message(f"{len(chosen) - len(stuck)} Datei(en) in den Papierkorb gelegt")
        self._look_at_album()

    def _write_old_djtags(self):
        """Was die Spalte DJ aus dem alten Kommentar abliest, fest in die Datei schreiben. Der Kommentar bleibt stehen."""
        files = self.library.check.result.files
        plan = {p: djtags.effective("", f["old_comment"]) for p, f in files.items() if not f["djtags"]}
        plan = {p: text for p, text in plan.items() if text}
        if self._ask_changes("DJ-Tags", f"{len(plan)} DJ-Tags in die Dateien schreiben? Die alten Kommentare bleiben stehen.",
                             [f"{djtags.short(text)}  ←  {os.path.basename(p)}" for p, text in plan.items()]):
            done = sum(self.model.write_dj(self._track_of(p), text) for p, text in plan.items())
            self.message(f"{done} DJ-Tags geschrieben")
            self._check_timer.start()

    def _make_cover(self, folder=None):
        """Cover.jpg für das gezeigte Album oder `folder`. True, wenn eines entstanden ist."""
        result = self.library.check.result
        if folder and not (result and same_path(result.path, folder)):
            result = check_album(folder, {})
        if not result:
            return False
        with shown(CoverDialog(self, result.path, list(result.files), self.player.release_file,
                               split_name(os.path.basename(result.path))[0], self.finder.token)) as dialog:
            done = bool(dialog.exec())
            if done:
                for path in result.files:
                    self.watch.note(path)
                for view in self._tile_views():
                    view.covers.pop(result.path, None)
                self._cover_changed()
                self.message("Cover.jpg ist fertig" + (" und in den Dateien" if dialog.embed.isChecked() and not dialog.failed else ""))
        self._look_at_album()
        return done

    def show_check(self):
        self.pages.setCurrentWidget(self.check)
        self._refresh_checks()
        self.check.fill()
        self._update_view()

    def _check_root(self):
        return gonic.load_config().get("music_dir") or next(iter(self.favorites), None)

    def _refresh_checks(self, force=False):
        self.checks.refresh(self._check_root(), force)
        self._check_status()

    def _check_status(self):
        done, total = self.checks.state
        number = lambda n: f"{n:,}".replace(",", ".")
        if self.checks.scanning:
            text = f"Liest {number(done)} von {number(total)} Dateien …" if total else "Sieht die Ordner durch …"
            self.check.set_status(text, "" if self.checks.ready else "Beim ersten Mal wird jede Datei einmal gelesen. Das dauert "
                                  "ein paar Minuten, du kannst inzwischen weiterhören. Danach geht es schnell.")
        elif not self._check_root():
            self.check.set_status("", "Trage zuerst in den Einstellungen beim Musikserver deinen Musikordner ein.")
        else:
            results = [r for r in self.checks.results.values() if not r.loose]
            loose = len(self.checks.results) - len(results)
            self.check.set_status((f"{number(len(results))} Alben geprüft, im Schnitt "
                                   f"{sum(r.score[0] for r in results) / len(results):.0f} Punkte" if results else "")
                                  + (f"  ·  {number(loose)} Ordner mit Einzeltiteln" if loose else ""))

    def _on_checked(self):
        if not self.padder.running:
            self.check.set_numbers(len(short_numbers(self.checks.results.values())))
        if self.marks.adopt({r.path: r.sign for r in self.checks.results.values()}):
            self._marks_changed()
        self.check.set_results(self.checks.results, self._check_root())
        self._check_status()
        self.lost.ready = self.facts.ready = True
        want, self._smart_want = self._smart_want, None
        if want and self.pages.currentWidget() is self.smart:
            self.show_smart_list(*want)
        self.finder.configure({r.path: r.files for r in self.checks.results.values()}, bool(self.state.get("missing_on")))

    # ---------- Statistik ----------
    def show_stats(self):
        self.pages.setCurrentWidget(self.stats)
        self._refresh_checks()  # daraus kommt, wo ein Titel liegt
        self.history.sync()
        self.stats.fill()
        self.stats.take_focus()
        self._update_view()

    def _ask_listenbrainz(self):
        name, ok = QInputDialog.getText(self, "ListenBrainz", "Dein Benutzername bei ListenBrainz (leer: nicht mehr verwenden):",
                                        QLineEdit.Normal, self.history.user)
        name = name.strip()
        if not ok or name == self.history.user:
            return
        if name:
            self.message("Frage ListenBrainz …", 60000)
            self.history.try_name(name)
        else:
            self._on_listenbrainz("", "")

    def _on_listenbrainz(self, name, problem):
        if problem:
            self.message("Nicht verbunden")
            QMessageBox.warning(self, "ListenBrainz", problem)
            return
        self.state["listenbrainz_user"] = name
        save_state(self.state)
        self.history.set_user(name)
        self.message(f"Verbunden mit ListenBrainz als {name}" if name else "ListenBrainz wird nicht mehr verwendet")

    def _where_heard(self, tab, key):
        """Datei eines Titels aus der Statistik, Ordner eines Albums oder Künstlers; None: hier nicht vorhanden."""
        if tab == "artists":
            return next((a.path for _n, a in self.collection.index.artists if missing.norm(a.name) == key[0]), None)
        for result in self.checks.results.values():
            for path, f in result.files.items():
                if tab == "songs" and plays.song_key(f["artist"], f["title"]) == key:
                    return path
                if tab == "albums" and (missing.norm(f["artist"]), missing.norm(f["album"])) == key:
                    return result.path
        rank = self.stats.ranks.get(key)
        path = rank.path if rank else ""
        if not os.path.isfile(path):
            return None
        return path if tab == "songs" else album_folder(os.path.dirname(path))

    def _open_heard(self, row, play=False):
        tab = self.stats.tab
        path = self._where_heard(tab, row.key)
        if not path:
            self.message(f"„{row.title}“ liegt nicht in deiner Sammlung" if self.checks.ready or tab == "artists"
                         else "Deine Sammlung wird noch gelesen, versuche es gleich noch einmal", 6000)
        elif tab == "artists":
            self.show_artist(path)
        elif tab == "songs" and play:
            self.goto_track(path)
        else:
            self.show_album(path if tab == "albums" else album_folder(os.path.dirname(path)),
                            then=self._play_loaded if play else None)

    def _stats_menu(self, row, pos):
        m = QMenu(self)
        m.setAttribute(Qt.WA_DeleteOnClose)
        if self.stats.tab != "artists":
            m.addAction("Abspielen", lambda: self._open_heard(row, True))
        m.addAction("Künstler öffnen" if self.stats.tab == "artists" else "Album öffnen", lambda: self._open_heard(row))
        m.popup(pos)

    # ---------- Jahre und Nummern ----------
    def show_facts(self):
        self.pages.setCurrentWidget(self.facts)
        self.facts.root = bool(self._check_root())
        self._refresh_checks()
        self.facts.fill()
        self.facts.take_focus()
        self._update_view()

    def _settle_fact(self, row):
        """„Passt so“ oder wieder zurück."""
        kind, folder = row.key
        fact = self.finder.facts.get(folder)
        if fact:
            back = self.facts.tab == "fine"
            self.finder.choose(f"{kind}:{fact.id}", None if back else missing.HAVE)
            self.message(f"„{fact.album}“ wird wieder angezeigt" if back else f"„{fact.album}“ bleibt, wie es ist")

    def _facts_menu(self, row, pos):
        fact = self.finder.facts.get(row.key[1])
        if not fact:
            return
        m = QMenu(self)
        m.setAttribute(Qt.WA_DeleteOnClose)
        m.addAction("Album öffnen", lambda: self._open_checked(fact.folder))
        m.addAction("Bei MusicBrainz ansehen", lambda: QDesktopServices.openUrl(
            QUrl(f"https://musicbrainz.org/release-group/{fact.id}")))
        m.addAction(row.right, lambda: self._settle_fact(row))
        m.popup(pos)

    # ---------- Schlaue Listen und Radio ----------
    def show_smart(self):
        self.pages.setCurrentWidget(self.smart)
        self._refresh_checks()
        self.history.sync()
        self.smart.set_history(bool(self.history.heard()))
        self.smart.take_focus()
        self._update_view()

    def show_smart_list(self, list_id, play=False, again=False):
        """`again`: dieselben Titel wie zuletzt (Zurück), sonst frisch gefüllt."""
        rule = self.smart.rule(list_id[len(SMART):])
        if list_id != RADIO_ID and not rule:
            self.show_smart()
            return
        paths = self._smart_paths.get(list_id) if again else None
        if paths is None:
            if not self.checks.ready:
                self._refresh_checks()
                self._smart_want = (list_id, play)
                self.message("Lese deine Sammlung, das kann beim ersten Mal ein paar Minuten dauern …" if self.checks.scanning
                             else "Trage zuerst in den Einstellungen beim Musikserver deinen Musikordner ein", 600000 if
                             self.checks.scanning else 8000)
                return
            files = {p: f for r in self.checks.results.values() for p, f in r.files.items()}
            heard = self.history.heard()
            paths = self._smart_paths[list_id] = smart.radio(files, heard) if list_id == RADIO_ID else smart.pick(rule, files, heard)
        if self._folder:
            self.state["last_folder"] = self._folder
        self._want += 1
        self._foot_timer.stop()
        self._folder, self._recursive = None, False
        self._entries = list(range(len(paths)))
        self.search.clear()
        self.lists.selectionModel().clearSelection()
        self._load(paths, False, self._play_loaded if play else None, gonic.OpenPlaylist(
            list_id, rule.name if rule else "Mein Radio", False, [("", p) for p in paths], 0))

    def _edit_rule(self, rule):
        with shown(RuleDialog(self, rule)) as dialog:
            if dialog.exec() and not self.smart.put(dialog.rule()):
                self.message("Die Liste ließ sich nicht speichern", 8000)

    def _remove_rule(self, rule):
        if QMessageBox.question(self, "Liste löschen", f"Liste „{rule.name}“ löschen? Die Titel selbst bleiben.") == QMessageBox.Yes:
            self.smart.remove(rule.key)

    def _smart_menu(self, row, pos):
        rule = self.smart.rule(row.key)
        m = QMenu(self)
        m.setAttribute(Qt.WA_DeleteOnClose)
        m.addAction("Abspielen", lambda: self.show_smart_list(SMART + row.key, True))
        if self.smart.is_own(row.key):
            m.addAction("Ändern …", lambda: self._edit_rule(rule))
            m.addAction("Löschen …", lambda: self._remove_rule(rule))
        else:
            m.addAction("Als eigene Liste ändern …", lambda: self._edit_rule(replace(rule, key="", name=rule.name + " (eigene)")))
        m.popup(pos)

    # ---------- Fehlende Alben ----------
    def show_missing(self):
        self.pages.setCurrentWidget(self.lost)
        self.lost.root = bool(self._check_root())
        self._refresh_checks()  # daraus kommen Künstler, Alben und Sterne
        self.lost.fill()
        self.lost.take_focus()
        self._update_view()

    def _toggle_missing(self):
        self.state["missing_on"] = on = not self.finder.online
        self.finder.set_online(on)
        self._info_job = None      # auch schon gefragte Cover noch einmal
        self.lost.fill()
        self.facts.fill()

    def _lost_covers(self):
        """Cover für die Zeilen, die auf „Fehlende Alben“ zu sehen sind."""
        if self.pages.currentWidget() is not self.lost:
            return
        jobs, entries = [], self.finder.entries
        for key, ids in self.lost.list.in_view().items():
            if key in entries:
                job = self._job(key, entries[key], entries[key].lost)
                job.only = ids
                jobs.append(job)
        if jobs and jobs != self._info_job:
            self._info_job, self.infos.online = jobs, self.finder.online
            self.infos.show(*jobs)

    def _missing_of_artist(self):
        name = os.path.basename(self.artist.path)
        self.lost.filter.setText(name)
        self.lost.show_tab("artists")
        self.show_missing()
        key = missing.norm(name)
        if self.finder.online and key not in self.finder.entries:
            self.finder.ask(key)

    def _more_of_artist(self):
        self.lost.more.setChecked(True)
        self._missing_of_artist()

    def _fill_lost(self):
        if not self._artist_shown() or not self.artist.path or self._beside_timer.isActive():
            return
        page = self.artist
        self.finder.wanted(page.key)
        lost = page.show_lost(self.finder)
        self._show_mine()
        entry = self.finder.entries.get(page.key)
        self.portraits.show(page.name.text(), page.path, {split_name(os.path.basename(a.path))[0] for a in page.albums}, True)
        job = self._job(page.key, entry, [t.release for t in lost])
        if job != self._info_job:
            self._info_job = job
            if entry:
                self._on_artist_info(page.key, None)
            self.infos.online = self.finder.online
            self.infos.show(job)
        self._update_foot()

    @staticmethod
    def _job(key, entry, releases):
        return InfoJob(key, entry.discogs if entry else "", [(r.id, entry.twin.get(r.id, "")) for r in releases])

    def _show_mine(self):
        """Was die eigenen Dateien über ihn sagen."""
        page, artist, heard = self.artist, self.finder.artist(self.artist.key), self.history.heard()
        key, inside, others = plays.song_key(page.key, "")[0], os.path.normcase(page.path) + os.sep, {}
        for folder in sorted(artist.folders) if artist else ():
            album = album_folder(folder)
            if not (os.path.normcase(album) + os.sep).startswith(inside):
                others[os.path.normcase(album)] = Album(album, os.path.basename(album), os.path.basename(os.path.dirname(album)), 0, album)
        page.show_mine(artist, sum(n for (a, _t), (_last, n) in heard.items() if a == key), list(others.values())[:60])

    def _on_artist_info(self, key, info):
        """`info` None: noch nichts bekannt, dann stehen da nur die Seiten zum Nachschlagen."""
        page, entry = self.artist, self.finder.entries.get(key)
        if key != page.key:
            return
        name = quote_plus(page.name.text())
        pages = [("Bandcamp durchsuchen", f"https://bandcamp.com/search?q={name}")]
        if entry and entry.discogs:
            pages.append(("Discogs", f"https://www.discogs.com/artist/{entry.discogs}"))
        page.show_info(info, pages)

    def _prepare_infos(self):
        """Im Hintergrund holen, was die Seiten der Lieblingskünstler brauchen, langsam und nur einmal."""
        if self.finder.online and self.finder.entries:
            loved = {missing.norm(a.name) for _n, a in self.collection.index.artists if self.is_loved(a.path)}
            jobs = [self._job(key, entry, lost) for key, entry, lost in self.finder.favourites(loved)[:FAVOURITES] if entry]
        else:
            jobs = []
        if jobs != self._prepared:
            self._prepared = jobs
            self.infos.prepare(jobs, self.finder.online)

    def _miss(self, row, what):
        """Veröffentlichung oder (ohne `release`) ganzen Künstler ausblenden; `what` None: wieder zeigen."""
        self.finder.choose(row.release.id if row.release else "artist:" + row.key, what)
        self.message({missing.NO: f"„{row.title}“ ist ausgeblendet", missing.HAVE: f"„{row.title}“ zählt als vorhanden"}.get(
            what, f"„{row.title}“ wird wieder angezeigt"))

    def _missing_menu(self, row, pos, artist="", twin=""):
        m = QMenu(self)
        m.setAttribute(Qt.WA_DeleteOnClose)
        entry = self.finder.entries.get(row.key)
        hidden = self.lost.tab == "hidden" and self.pages.currentWidget() is self.lost
        if row.release:
            query = quote_plus(f"{entry.artist.name if entry else artist} {row.title}".strip())
            own = row.release.id.startswith("d:")
            there = row.release.id if own else entry.twin.get(row.release.id) if entry else twin
            pages = [("Bei Bandcamp suchen", f"https://bandcamp.com/search?q={query}"),
                     ("Bei Discogs ansehen", discogs.link(there)) if there else
                     ("Bei Discogs suchen", f"https://www.discogs.com/search/?q={query}&type=all")]
            if not own:
                pages.append(("Bei MusicBrainz ansehen", f"https://musicbrainz.org/release-group/{row.release.id}"))
            for name, url in pages:
                m.addAction(name, lambda url=url: QDesktopServices.openUrl(QUrl(url)))
            m.addSeparator()
            if hidden:
                m.addAction("Wieder anzeigen", lambda: self._miss(row, None))
            else:
                m.addAction("Habe ich schon", lambda: self._miss(row, missing.HAVE))
                m.addAction("Will ich nicht", lambda: self._miss(row, missing.NO))
        elif hidden:
            m.addAction("Wieder anzeigen", lambda: self._miss(row, None))
        else:
            folder = next((a.path for _n, a in self.collection.index.artists if missing.norm(a.name) == row.key), None)
            m.addAction("Künstler ausblenden", lambda: self._miss(row, missing.NO))
            if folder:
                m.addAction("Künstler öffnen", lambda: self.show_artist(folder))
            if self.finder.online:
                m.addAction("Neu nachsehen", lambda: self.finder.ask(row.key))
        m.popup(pos)

    def _open_checked(self, path):
        self.goto_folder(path if scan_folder(path) else next(iter(cd_folders(path)), path))

    # ---------- Neues fertig bewertet ----------
    def _on_rated(self, track):
        if not self._rate_round(track):
            return  # die alten Sterne sind wieder da und damit schon gemeldet
        self.link.rate(track)
        self.traktor.rated()
        new, folder = self.state.get("new_folder"), album_folder(os.path.dirname(track["path"]))
        if new and self.link.sync and os.path.normcase(folder).startswith(os.path.normcase(os.path.normpath(new)) + os.sep):
            self._rated.add(folder)
            self._rated_timer.start()

    def _check_finished(self):
        """War das der letzte unbewertete Titel eines neuen Albums? Gefragt wird je Album nur einmal."""
        folders = [f for f in self._rated if f not in self._asked and not self.is_loved(f)]
        self._rated.clear()
        if folders:
            self._rated_job = Job(lambda _cancelled: [(f, finished(f)) for f in folders])
            self._rated_job.signals.done.connect(self._on_finished)
            QThreadPool.globalInstance().start(self._rated_job)

    def _on_finished(self, found):
        for folder, average in found:
            if average is not None and average >= 4:
                self._asked.add(folder)
                self.done_bar.offer(folder, display_name(folder), average)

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
        """Titel eines Ordners laden (im Hintergrund); `then(tracks)` läuft danach. Bei CD1/CD2 gleich alle CDs."""
        recursive = recursive or bool(cd_folders(path))
        self._folder, self._recursive = path, recursive
        self._load([path], recursive, then)

    def show_album(self, path, then=None):
        """Albumseite: Titel in der Reihenfolge des Albums, CD1/CD2 zusammen."""
        self.search.clear()
        self.lists.selectionModel().clearSelection()
        if not (self._head and same_path(self._head, path)):
            self.model.set_tracks([])  # sonst stünden kurz fremde Titel unter dem Album
            self.library.album.show_album(path)
        self._head = path
        self._folder, self._recursive = path, bool(cd_folders(path))
        self._load([path], self._recursive, then or (lambda _tracks: self.table.take_focus()), album=True)

    def show_playing(self):
        """Album des laufenden Titels, der Titel markiert. Im Mini-Player ist dafür kein Platz."""
        track = self.player.current
        if not track or self._mini_restore is not None:
            return
        folder = album_folder(os.path.dirname(track["path"]))
        if not os.path.isdir(folder):
            self.message("Der Ordner des laufenden Titels ist gerade nicht erreichbar")
            return

        def mark(_tracks):
            row = self.proxy.row_of_path(track["path"])
            if row >= 0:
                self.table.select_only(row)
            self.table.take_focus()
        self.show_album(folder, then=mark)

    # ---------- DJ-Tags ----------
    def show_dj(self, want=None):
        """DJ-Seite: alle Titel der Sammlung mit diesem Tag oder, mit `TRAKTOR` davor, eine Liste aus Traktor."""
        want, playlist = want or self.state.get("dj_want") or djtags.GROUPS[1], None
        if want.startswith(TRAKTOR):
            playlist = self.traktor.lists.get(want[len(TRAKTOR):]) if self.traktor.on else None
        if not playlist:
            want = djtags.GROUPS[1] if want.startswith(TRAKTOR) else djtags.tidy(want)
        self.state["dj_want"] = want
        if self._folder:
            self.state["last_folder"] = self._folder
        self.search.clear()
        self.lists.selectionModel().clearSelection()
        self.dj.refresh(gonic.load_config().get("music_dir"))
        self._folder, self._recursive = None, False
        self.model.set_tracks([])
        self._traktor_paths = playlist.paths if playlist else []
        paths = [p for p in playlist.paths if os.path.isfile(p)] if playlist else self.dj.paths(want)
        self._load(paths, False, None, dj=want)
        self.library.traktor.show_current(self._shown_traktor())
        self._traktor_hint()
        self._update_dj_head()

    # ---------- Traktors eigene Listen ----------
    def _dj_name(self):
        playlist = self.traktor.lists.get(self._shown_traktor()) if self._shown_traktor() else None
        return f"Traktor: {playlist.name}" if playlist else self._dj.replace("/", " ")

    def _shown_traktor(self):
        """Kennung der offenen Traktor-Liste, sonst leer."""
        return self._dj[len(TRAKTOR):] if self._dj and self._dj.startswith(TRAKTOR) else ""

    def _toggle_traktor(self):
        pane = self.library.traktor
        self.state["traktor_lists"] = on = pane.isHidden()
        self._fill_traktor()
        if on and pane.isHidden():  # kein Platz für beides
            self._show_mix(False)

    def _fill_traktor(self):
        """Leiste, Knopf und, falls Traktor die offene Liste geändert hat, die Titel."""
        sync, head, pane = self.traktor, self.library.dj, self.library.traktor
        lists = sync.lists.all() if sync.on else []
        on = bool(lists) and self.state.get("traktor_lists", True)
        head.traktor.setVisible(bool(lists))
        head.traktor.setChecked(on)
        self.library.show_traktor(on)
        if not lists:
            return
        pane.fill(lists, sync.lists.waiting)
        self._traktor_hint()
        key = self._shown_traktor()
        now = sync.lists.get(key) if key else None
        if key and (now is None or now.paths != self._traktor_paths) and self._may_update():
            self.show_dj(self._dj)

    def _traktor_hint(self):
        sync, key = self.traktor, self._shown_traktor()
        strange, n = len(sync.lists.strangers(key)) if key else 0, sync.lists.waiting()
        if strange:
            text = (f"{'Einen Titel' if strange == 1 else f'{strange} Titel'} dieser Liste kennt Traktor noch nicht. Zieh "
                    f"{'ihn' if strange == 1 else 'sie'} einmal in seine Sammlung, dann {'kommt er' if strange == 1 else 'kommen sie'} dazu.")
        elif n:
            text = f"{'1 geänderte Liste kommt' if n == 1 else f'{n} geänderte Listen kommen'} nach Traktor, sobald es zu ist."
            if sync.fresh:
                text += " Dafür fehlt noch der erste Sterne-Abgleich (Einstellungen, Traktor)."
        else:
            text = "Alles gleich wie in Traktor. Titel zum Hinzufügen auf eine Liste ziehen."
        self.library.traktor.status.setText(text)

    def _change_traktor(self, key, paths, text):
        try:
            self.traktor.lists.change(key, paths)
        except (OSError, traktor.TraktorError) as exc:
            QMessageBox.warning(self, "Traktor-Listen", str(exc))
            return
        if self._shown_traktor() == key:  # ohne die Dateien neu zu lesen
            tracks, scroll = {t["path"]: t for t in self.model.tracks}, self.table.verticalScrollBar().value()
            self._traktor_paths = list(paths)
            self.model.set_tracks([tracks[p] for p in paths if p in tracks])
            self.table.verticalScrollBar().setValue(scroll)
            self._update_view()
        self.traktor.edited()
        self.message(text, 7000)

    def _add_to_traktor(self, key, paths):
        playlist = self.traktor.lists.get(key)
        if not playlist:
            return
        have = set(map(traktorlists.norm, playlist.paths))
        new = [p for p in dict.fromkeys(paths) if traktorlists.norm(p) not in have]
        if not new:
            self.message(f"Schon alle in „{playlist.name}“")
            return
        twice = len(set(paths)) - len(new)
        shown = self._shown_traktor() == key
        self._change_traktor(key, playlist.paths + new, f"{len(new)} Titel in die Traktor-Liste „{playlist.name}“"
                             + (f", {twice} waren schon drin" if twice else ""))
        if shown:
            self.show_dj(self._dj)

    def _new_traktor(self, paths=()):
        text, ok = QInputDialog.getText(self, "Neue Traktor-Liste", "Name der Liste:")
        name = " ".join(text.split())
        if not ok or not name:
            return
        if any(p.name.casefold() == name.casefold() for p in self.traktor.lists.all()):
            self.message(f"Eine Liste „{name}“ gibt es in Traktor schon")
            return
        key = self.traktor.lists.create(name, paths)
        self.traktor.edited()
        if not paths:
            self.show_dj(TRAKTOR + key)
        self.message(f"Traktor-Liste „{name}“ angelegt" + (f", {len(paths)} Titel darin" if paths else ""), 7000)

    def _own_order(self):
        return self.table.horizontalHeader().sortIndicatorSection() < 0 and self.proxy.rowCount() == self.model.rowCount()

    def _traktor_rows(self, rows):
        """Stellen in der Liste zu diesen Zeilen: Titel, die hier fehlen, stehen dort trotzdem."""
        here = {t["path"] for t in self.model.tracks}
        spots = [n for n, p in enumerate(self._traktor_paths) if p in here]
        return [spots[self.proxy.source_row(r)] for r in rows]

    def _arrange_traktor(self, rows, before):
        key = self._shown_traktor()
        if self._loader or not key:
            return
        if not self._own_order():
            self.message("Umordnen geht nur in der Reihenfolge der Liste, ohne Sortierung und Filter. Öffne sie einmal neu.", 7000)
            return
        paths, chosen = self._traktor_paths, self._traktor_rows(rows)
        at = self._traktor_rows([before])[0] if before < self.proxy.rowCount() else len(paths)
        taken = set(chosen)
        left = [p for n, p in enumerate(paths[:at]) if n not in taken]
        new = left + [paths[n] for n in chosen] + [p for n, p in enumerate(paths) if n >= at and n not in taken]
        if new != paths:
            self._change_traktor(key, new, f"{len(rows)} Titel verschoben")
            self.table.select_paths([paths[n] for n in chosen], paths[chosen[0]], 0)

    def _take_from_traktor(self):
        key, rows = self._shown_traktor(), self.table.selected_rows()
        if not key or not rows or self._loader:
            return
        gone = set(self._traktor_rows(rows))
        name = self.traktor.lists.get(key).name
        self._change_traktor(key, [p for n, p in enumerate(self._traktor_paths) if n not in gone],
                             f"{len(rows)} Titel aus der Traktor-Liste „{name}“ entfernt. Die Dateien bleiben.")

    def _traktor_menu(self, key, pos):
        m, playlist = QMenu(self), self.traktor.lists.get(key)
        if not playlist:
            return
        m.setAttribute(Qt.WA_DeleteOnClose)
        m.addAction("Öffnen", lambda: self.show_dj(TRAKTOR + key))
        if self.traktor.lists.waiting(key):
            m.addAction("Neue Liste wieder verwerfen" if self.traktor.lists.fresh(key) else "Meine Änderungen verwerfen",
                        lambda: self._discard_traktor(key))
        m.popup(pos)

    def _discard_traktor(self, key):
        self.traktor.lists.discard(key)
        self.traktor.edited()

    def _add_traktor_menu(self, menu, paths):
        sub, folders = menu.addMenu("Zu Traktor-Liste hinzufügen"), {}
        sub.addAction("Neue Liste …", lambda: self._new_traktor(paths))
        sub.addSeparator()
        for p in self.traktor.lists.all():
            at = sub
            for n, name in enumerate(p.folder):
                place = p.folder[:n + 1]
                if place not in folders:
                    folders[place] = at.addMenu(name.replace("&", "&&"))
                at = folders[place]
            at.addAction(p.name.replace("&", "&&"), lambda key=p.id: self._add_to_traktor(key, paths))
        return sub

    # ---------- Mix-Plan ----------
    def _show_mix(self, on):
        self.state["mix_hidden"] = not on
        if on:
            self.collect.hide()
        self._update_mix()

    def _planning(self):
        return bool(self._dj) and not self.state.get("mix_hidden")

    def _update_mix(self):
        """Sichtbar neben der DJ-Liste; dort heißt das Plus dann „in den Plan“."""
        on = self._planning()
        self.library.dj.plan.setChecked(on)
        if on == self.mix.isHidden():
            self.library.show_plan(on)
        self.table.arrange = self._arrange_traktor if self._shown_traktor() else None
        self.table.carry = (lambda: start_drag(self.table, self.selected_tracks())) if self._dj else None
        if on:
            self.collect.hide()
            if self.plans.plans == [mixplan.Plan()]:  # noch nie benutzt
                self.plans.current.name = self._mix_name()
                self.mix.refresh()
            self._read_mix()
        self._update_collect()

    def _read_mix(self):
        """Tags der Titel im Plan im Hintergrund lesen."""
        missing = self.mix.missing()
        if not missing or self._mix_loader:
            return
        shown = {t["path"]: t for t in self.model.tracks}
        for path in missing:
            if path in shown or not os.path.isfile(path):
                self.mix.tracks[path] = shown.get(path)
        left = self.mix.missing()

        def finished(_loader):
            self._mix_loader = None
            for path in left:
                self.mix.tracks.setdefault(path, None)
            self.mix.refresh(self.mix.list.chosen())
            self._read_mix()  # inzwischen kann mehr dazugekommen sein
        if left:
            self._mix_loader = load_async(left, False, lambda _l, new, _total: self.mix.tracks.update(
                {t["path"]: t for t in new}), finished, files=True)
        else:
            self.mix.refresh(self.mix.list.chosen())

    def _mix_name(self):
        group = (self._dj or "").split("/")[0]
        group = group if group in djtags.GROUPS else djtags.GROUPS[1]
        return mixplan.suggest_name(group, self.dj.mixes(group))

    def _on_mix_changed(self):
        self._read_mix()
        self._update_collect()

    def _on_mix_track(self, track):
        path = track["path"]
        if self.mix.tracks.get(path) and path in self.plans.current:
            self.mix.tracks[path] = track
            self.mix.refresh(self.mix.list.chosen())

    def _add_to_mix(self, tracks):
        self.mix.tracks.update({t["path"]: t for t in tracks})
        self.mix.add([t["path"] for t in tracks])
        self.message(f"{len(tracks)} Titel im Mix-Plan „{self.plans.current.name}“")

    def _play_mix(self, tracks, at):
        self.player.play_queue(tracks, at)
        self.player.user_played.emit()

    def _save_mix(self, force=False):
        plan = self.plans.current
        if not self.link.sync:
            QMessageBox.information(self, "Mix-Plan", "Playlists liegen am Musikserver. Schalte ihn zuerst in den "
                                    "Einstellungen ein. Dein Plan bleibt inzwischen hier gespeichert.")
            return
        name, paths = plan.name, [p for p in plan.paths if self.mix.tracks.get(p)]
        saved = [name, *plan.paths]
        self.mix.busy = True
        self.mix.refresh(self.mix.list.chosen())
        self.message("Speichere Playlist …", 60000)

        def work(shelf):
            try:
                return shelf.put(plan.playlist, name, paths, None if force or not plan.playlist else plan.stored)
            finally:
                self.mix.busy = False

        def done(result):
            if result is None:
                self.mix.refresh(self.mix.list.chosen())
                self.message("")
                if QMessageBox.question(self, "Mix-Plan", f"Die Playlist „{name}“ wurde inzwischen woanders geändert. "
                                        "Mit deinem Plan überschreiben?") == QMessageBox.Yes:
                    self._save_mix(force=True)
                return
            plan.playlist, plan.stored, unknown = result
            plan.saved = saved
            self.plans.save()
            self.mix.refresh(self.mix.list.chosen())
            text = f"Playlist „{name}“ mit {len(plan.stored)} Titeln gespeichert"
            self.message(text + (f", {unknown} kennt der Server nicht" if unknown else ""), 7000)
            if self._playlist and self._playlist.id == plan.playlist:
                self.show_playlist(plan.playlist, note=text)
        self.link.change_playlist(work, done)

    def _finish_mix(self):
        plan, tracks = self.plans.current, self.mix.ready_tracks()
        group = (self._dj or "").split("/")[0]
        tag = mixplan.mixed_tag(plan.name, group if group in djtags.GROUPS else djtags.GROUPS[1])
        if QMessageBox.question(
                self, "Mix ist fertig", f"In die Dateien von {len(tracks)} Titeln wird der DJ-Tag „"
                f"{tag.replace('/', ' ')}“ geschrieben. Andere Tags bleiben.\n\nJetzt machen?") == QMessageBox.Yes:
            self._change_dj(tracks, lambda tags: djtags.add(tags, tag))
            self.message(f"{len(tracks)} Titel stehen jetzt unter „{tag.replace('/', ' ')}“", 7000)

    def _edit_playlist_as_mix(self, playlist):
        """Vorhandene Playlist als Mix-Plan öffnen; ist sie es schon, zu diesem Plan wechseln."""
        def opened(found):
            plan = next((p for p in self.plans.plans if p.playlist == found.id), None)
            if plan:
                self.plans.choose(plan)
            else:
                paths = list(dict.fromkeys(path for _id, path in found.entries if path))
                gone = found.hidden + len(found.entries) - len(paths)
                plan = mixplan.Plan(found.name, paths, found.id, [i for i, _path in found.entries], [found.name, *paths])
                self.mix.new_plan(plan)
                if gone:
                    self.message(f"{gone} Titel der Playlist fehlen auf diesem Rechner oder sind doppelt. Beim Speichern "
                                 "fallen sie heraus.", 10000)
            self.state["mix_hidden"] = False
            self.show_dj()
            self.mix.refresh()
        self.link.run(lambda shelf: shelf.open(playlist.id), opened)

    def _update_dj_head(self):
        if not self._dj:
            return
        head = self.library.dj
        want = "" if self._shown_traktor() else self._dj
        head.show_tags(want, self.dj.known(), self.dj.mixes(want.split("/")[0]))
        done, total = self.dj.state
        head.status.setText("" if not self.dj.scanning else
                            f"Lese Tags der Sammlung … {done} von {total}" if total else "Lese Tags der Sammlung …")
        head.comments.setEnabled(self.dj.ready)
        head.comments.setToolTip("" if self.dj.ready else "Geht, sobald die Sammlung einmal gelesen ist")

    def _on_dj_index(self, scanned):
        self._update_dj_head()
        if scanned and self._dj and not self._shown_traktor() and self.pages.currentWidget() is self.library and not self.table.selected_rows() \
                and {t["path"] for t in self.model.tracks} != set(self.dj.paths(self._dj)):
            self.show_dj(self._dj)

    def _show_old_comments(self):
        with shown(CommentsDialog(self, self.dj.comments())) as dialog:
            dialog.exec()

    def _dj_menu(self, tracks):
        """Häkchen für die Titel; bleibt offen, damit mehrere Tags hintereinander gehen."""
        m = CheckMenu(self)
        m.setAttribute(Qt.WA_DeleteOnClose)
        boxes = {}

        def sync():
            for tag, box in boxes.items():
                box.setChecked(all(djtags.has(djtags.split(djtags.of(t)), tag) for t in tracks))

        def switch(tag, on):
            self._change_dj(tracks, lambda tags: djtags.add(tags, tag) if on else djtags.remove(tags, tag))
            sync()

        def box(tag, text, menu=m):
            a = boxes[tag] = menu.addAction(text.replace("&", "&&"))
            a.setCheckable(True)
            a.triggered.connect(lambda on, tag=tag: switch(tag, on))
        for tag in (djtags.REJECTED, djtags.DOUBLE):  # am häufigsten gebraucht, deshalb ganz oben
            box(tag, tag)
        m.addSeparator()
        known = self.dj.known()
        for group in djtags.GROUPS:
            box(group, group)
            for sub in djtags.SUBS:
                box(f"{group}/{sub}", "      " + sub)
            genres = [t for t in known if t.startswith(group + "/") and t.split("/")[1] not in djtags.SUBS]
            if genres:
                menu = CheckMenu("      Genre", m)
                m.addMenu(menu)
                for tag in genres:
                    box(tag, tag.split("/")[1], menu)
            m.addSeparator()
        others = [t for t in known if t.split("/")[0] not in (*djtags.GROUPS, *djtags.ASIDE)]
        if others:
            menu = CheckMenu("Weitere", m)
            m.addMenu(menu)
            for tag in others:
                box(tag, tag.replace("/", " "), menu)
        m.addSeparator()
        m.addAction("Neues Genre …", lambda: self._new_dj_genre(tracks))
        if self._filled(tracks, "dj"):
            m.addAction("DJ-Tags löschen", lambda: (m.close(), self._clear_field("dj", tracks)))
        sync()
        return m

    def _change_dj(self, tracks, change):
        self.model.blockSignals(True)  # bei vielen Dateien EINE Meldung statt eines Dialogs je Datei
        failed = []
        for t in tracks:
            old = djtags.split(djtags.of(t))
            new = change(old)
            if new != old and not self.model.write_dj(t, djtags.to_write(t, new)):
                failed.append(t["filename"])
        self.model.blockSignals(False)
        for t in tracks:
            self.model.refresh_track(t)
        if tracks and not failed:
            self.message("DJ-Tags gesetzt: " + (f"{len(tracks)} Titel" if len(tracks) > 1 else f"„{tracks[0]['title']}“"))
        if failed:
            QMessageBox.warning(self, "DJ-Tags", "Konnte nicht geschrieben werden bei:\n" + "\n".join(failed[:10])
                                + f"\n\n{taglib.last_error or ''}")

    def _choose_phone_tags(self):
        if not self.link.sync:
            QMessageBox.information(self, "DJ-Tags am Handy", "Dafür braucht es den Musikserver. Schalte ihn zuerst in "
                                    "den Einstellungen ein.")
            return
        lists = self.djsync.lists
        with shown(PhoneDialog(self, self.dj, lists.wants or ([] if lists.known else djlists.DEFAULT))) as dialog:
            if dialog.exec():
                self.djsync.set_wants(dialog.wants())
                self.link.refresh_lists(now=True)
                if dialog.wants():
                    self.message("DJ-Playlists werden vorbereitet. Beim ersten Mal kann das einige Minuten dauern.", 60000)

    def _look_at_phone(self):
        if self.djsync.lists.wants:
            if not self.dj.ready:  # sonst liest erst die DJ-Seite die Sammlung ein
                self.dj.refresh(gonic.load_config().get("music_dir"))
            self.djsync.kick()

    def _dj_from_phone(self, changes):
        """{Datei: [(Tag, dazu?)]} in die Dateien schreiben; liefert die, bei denen es nicht ging."""
        shown = {t["path"]: t for t in (*self.model.tracks, self.player.current) if t}
        failed, edited = set(), []
        self.model.blockSignals(True)
        for path, steps in changes.items():
            track = shown.get(path) or taglib.read_metadata(path)
            tags = old = djtags.split(djtags.of(track))
            for want, on in steps:
                tags = djlists.put_in(tags, want) if on else djlists.take_out(tags, want)
            if tags != old:
                if self.model.write_dj(track, djtags.to_write(track, tags)):
                    edited.append(track)
                else:
                    failed.add(path)
        self.model.blockSignals(False)
        for track in edited:
            self.model.refresh_track(track)
        self._update_dj_button()
        self._on_dj_index(True)
        if failed:
            self.message(f"DJ-Tags vom Handy: {len(failed)} Dateien ließen sich nicht ändern, neuer Versuch später", 10000)
        return failed

    # ---------- Neu bewerten ----------
    def show_again(self):
        self.pages.setCurrentWidget(self.again)
        self.again.fill(self.round.albums())
        self.again.take_focus()
        self.round.kick()
        self._update_view()

    def _on_round(self):
        if self.pages.currentWidget() is self.again:
            self.again.fill(self.round.albums())
        self.table.viewport().update()
        if self.player.current:
            self.now_stars.set_rating(self.model.shown_rating(self.player.current))
        self._update_again()

    def _compare_online(self, folder=None):
        folder = folder or self._head
        if folder and self._is_loose(folder):
            self._look_up_songs(list(self.model.tracks))
            return
        paths = scan_folder(folder, True) if folder else []
        if not paths:
            return
        with shown(OnlineDialog(self, split_name(os.path.basename(folder))[0], paths, self.finder.token)) as dialog:
            write = dialog.exec()
            if dialog.answered:
                try:
                    self.compared.put(folder, dialog.files, dialog.match.edition.source if dialog.found and not dialog.match.other else "")
                except OSError:
                    pass  # nur das Häkchen fehlt dann beim nächsten Start
            if write:
                self._write_plan(dialog.chosen())
        self._update_compared()
        self.checks.look(folder)    # dafür gibt es Punkte

    def _look_up_songs(self, tracks=None):
        """Einzelne Titel: Auf welcher Platte sind sie erschienen?"""
        tracks = tracks or self.selected_tracks()
        have = {missing.norm(missing._YEAR.sub("", album.name)) for _n, _p, album in self.collection.index.albums}
        folder = os.path.dirname(tracks[0]["path"]) if tracks else ""
        owner = split_name(os.path.basename(folder))[0]
        if not any(missing.norm(owner) in missing.norm(t.get("artist")) for t in self.model.tracks):
            owner = ""  # kein Künstlerordner
        if tracks:
            with shown(SongsDialog(self, tracks, self.finder.token, lambda name: missing.norm(name) in have, owner)) as dialog:
                if dialog.exec():
                    self._write_plan(dialog.chosen(), "Online nachschlagen")

    def _update_compared(self):
        if self._head:
            self.library.album.set_compared(self.compared.get(self._head, self.model.tracks), self._is_loose(self._head))

    def _write_plan(self, plan, title="Online vergleichen"):
        failed = []
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for path, fields in plan.items():
                with self.player.release_file(path):
                    if not taglib.write_metadata(path, fields):
                        failed.append(os.path.basename(path))
                        continue
                self.watch.note(path)
                new = taglib.read_metadata(path)
                for track in {id(t): t for t in (*self.model.tracks, self.player.current) if t and t["path"] == path}.values():
                    track.update(new)
                    self.model.refresh_track(track)
        finally:
            QApplication.restoreOverrideCursor()
        self._check_timer.start()
        self._update_view()
        if failed:
            QMessageBox.warning(self, title, f"Bei {len(failed)} Dateien ging es nicht:\n" + "\n".join(failed[:10])
                                + f"\n\n{taglib.last_error or ''}")
        else:
            self.message(f"Angaben in {len(plan)} Datei{'en' if len(plan) != 1 else ''} geschrieben")

    def _update_again(self):
        if self._head:
            self.library.album.set_again(self.link.sync is not None, bool(self._in_round(self._head)))

    def _in_round(self, folder):
        """Titel der Runde in und unter diesem Ordner."""
        inside = os.path.normcase(os.path.normpath(folder)).rstrip("\\/") + os.sep
        return {path: entry for key, (path, entry) in self.round.round.tracks.items() if key.startswith(inside)}

    def _again_entry(self, path):
        if self._in_round(path):
            return "Nicht mehr neu bewerten", lambda: self._leave_round(path)
        return "Neu bewerten", lambda: self._start_round(path)

    def _start_round(self, folder):
        self.message("Sucht die Titel zusammen …", 60000)

        def work(cancelled):
            return folder, {p: taglib.read_rating(p) for p in scan_folder(folder, True, cancelled) if not cancelled()}
        self._again_job = Job(work)
        self._again_job.signals.done.connect(self._ask_round)
        QThreadPool.globalInstance().start(self._again_job)

    def _ask_round(self, answer):
        folder, found = answer
        self.message("")
        if not found:
            self.message("Hier liegt keine Musik")
            return
        albums = len({album_folder(os.path.dirname(p)) for p in found})
        if QMessageBox.question(self, "Neu bewerten", f"„{display_name(folder)}“ neu bewerten? Das sind {len(found)} Titel auf "
                                f"{albums} {'Album' if albums == 1 else 'Alben'}.\n\nDie alten Sterne werden ausgeblendet, "
                                "bis du neue gibst. Gelöscht wird nichts.") == QMessageBox.Yes:
            self.round.set({p: rounds.Entry(stars) for p, stars in found.items()})
            self.show_again()

    def _leave_round(self, folder):
        tracks = self._in_round(folder)
        if QMessageBox.question(self, "Neu bewerten", f"„{display_name(folder)}“ aus der Runde nehmen? Neue Sterne bleiben, "
                                "alle übrigen Titel zeigen wieder ihre alten.") == QMessageBox.Yes:
            self.round.set(dict.fromkeys(tracks))

    def _end_round(self):
        tracks = [path for path, _entry in self.round.round.tracks.values()]
        if QMessageBox.question(self, "Runde beenden", "Die Runde beenden? Neue Sterne bleiben, alle übrigen Titel zeigen "
                                "wieder ihre alten. Die Liste der fertigen Alben verschwindet.") == QMessageBox.Yes:
            self.round.set(dict.fromkeys(tracks))

    def _again_menu(self, pos):
        row = self.again.list.indexAt(pos).data(ROW)
        if row and row.path:
            m = QMenu(self)
            m.setAttribute(Qt.WA_DeleteOnClose)
            m.addAction("In der Bibliothek zeigen", lambda: self.goto_folder(row.path))
            m.addAction("Nicht mehr neu bewerten", lambda: self._leave_round(row.path))
            m.popup(self.again.list.viewport().mapToGlobal(pos))

    def _rate_round(self, track):
        """Bewertung in der Runde vermerken. Sterne wegnehmen heißt dort: doch noch offen, die alten gelten wieder.
        False, wenn deshalb gerade die alten Sterne geschrieben wurden."""
        path = track["path"]
        entry = self.round.round.get(path)
        if not entry or self._phone_writes:  # vom Handy: das hat die Runde selbst schon geändert
            return True
        if track["rating"]:
            self.round.set({path: entry._replace(done=date.today().isoformat())})
            folder = album_folder(os.path.dirname(path))
            tracks = self._in_round(folder)
            if all(e.done for e in tracks.values()) and not entry.done:
                self.message(f"„{display_name(folder)}“ ist fertig neu bewertet", 10000)
            return True
        if entry.done and entry.old:
            self._phone_writes = True
            self.model.write_rating(track, entry.old)
            self._phone_writes = False
            self.round.set({path: entry._replace(done="")})
            return False
        self.round.set({path: entry._replace(done="")})
        return True

    def _from_phone(self, changes):
        """{Datei: {„rating“/„genre“: Wert}} in die Dateien schreiben; liefert die, bei denen es nicht ging."""
        shown = {t["path"]: t for t in (*self.model.tracks, self.player.current) if t}
        failed, edited, today = set(), [], date.today().isoformat()
        self.model.blockSignals(True)
        self._phone_writes = True
        for path, fields in changes.items():
            track = shown.get(path) or taglib.read_metadata(path)
            ok = True
            if "rating" in fields and (
                    fields["rating"] != track.get("rating") or fields["rating"] and track.get("rated") != today):  # auch bestätigt zählt
                ok = self.model.write_rating(track, fields["rating"])
            if "genre" in fields and fields["genre"] != track.get("genre"):
                ok = self.model.write_fields(track, {"genre": fields["genre"]}) and ok
            if fields.get("genre"):
                self._keep_genre(fields["genre"])
            edited.append(track)
            if not ok:
                failed.add(path)
        self._phone_writes = False
        self.model.blockSignals(False)
        for track in edited:
            self.model.refresh_track(track)
        return failed

    def _configure_traktor(self):
        cfg = self.state.get("traktor")
        cfg = cfg if isinstance(cfg, dict) else {}
        self.traktor.configure(cfg.get("on"), cfg.get("nml") or "")

    def _from_traktor(self, path, stars, new):
        """`new`: seit dem letzten Abgleich in Traktor vergeben, zählt also als heutige Bewertung (auch in der Runde
        „Neu bewerten“). Sonst sind die Sterne unbekannt alt und bekommen kein Datum."""
        track = next((t for t in (*self.model.tracks, self.player.current) if t and same_path(t["path"], path)), None)
        track = track or taglib.read_metadata(path)
        before, self._phone_writes = self._phone_writes, not new
        self.model.blockSignals(True)
        try:
            return self.model.write_rating(track, stars, confirm=new)
        finally:
            self.model.blockSignals(False)
            self._phone_writes = before
            self.model.refresh_track(track)

    def _ask_traktor(self, plan, reason):
        first = reason == "first"
        text = ("So sieht der erste Abgleich mit Traktor aus:" if first else "Bei diesem Abgleich verschwinden viele Sterne:")
        text += f"\n\n{plan.summary()}\n\n"
        if plan.to_nml or plan.scale:
            text += "Vorher wird Traktors Sammlung gesichert. "
        return QMessageBox.question(self, "Traktor", text + "Jetzt so abgleichen?" + (
            " Danach geht es von selbst weiter, immer wenn Traktor zu ist." if first else "")) == QMessageBox.Yes

    def _choose_newer(self, newer):
        with shown(NewerStarsDialog(self, newer)) as dialog:
            return dialog.chosen() if dialog.exec() else None  # abgebrochen: beim nächsten Klick wieder fragen

    def _settle_traktor(self, plan):
        lines = [f"Datei {'★' * here or '–'}   Traktor {'★' * there or '–'}   {os.path.basename(path)}"
                 for path, here, there in plan.conflicts]
        if len(lines) > 14:
            lines = lines[:14] + [f"… und {len(lines) - 14} weitere"]
        box = QMessageBox(QMessageBox.Question, "Traktor", "Diese Titel hast du seit dem letzten Abgleich auf beiden Seiten "
                          "verschieden bewertet. Welche Sterne gelten?\n\n" + "\n".join(lines), parent=self)
        files = box.addButton("Die in der Datei", QMessageBox.AcceptRole)
        there = box.addButton("Die in Traktor", QMessageBox.AcceptRole)
        box.setDefaultButton(box.addButton("So lassen", QMessageBox.RejectRole))
        box.exec()
        if box.clickedButton() in (files, there):
            traktor.settle(plan, box.clickedButton() is files)
        box.deleteLater()

    def _stars_from_server(self, missing):
        if self._ask_changes("Sterne vom Handy", f"Am Server stehen Sterne für {len(missing)} Titel, die in deinen Dateien "
                             "noch keine haben, meist vom Handy. In die Dateien schreiben?",
                             [f"{'★' * stars}  {os.path.basename(path)}" for path, stars in missing.items()]):
            failed = self._from_phone({path: {"rating": stars} for path, stars in missing.items()})
            self.message(f"{len(missing) - len(failed)} Bewertungen in die Dateien geschrieben", 10000)

    def _keep_genre(self, text):
        """Selbst eingetippte Genres stehen danach im Menü, auch die vom Handy."""
        text, own = ", ".join(genres.split(text)[:2]), self.state.setdefault("own_genres", [])
        if genres.is_own(text) and text not in own:
            own.append(text)

    @staticmethod
    def _filled(tracks, col):
        """Titel, bei denen in der Spalte etwas steht."""
        return [t for t in tracks if (djtags.split(djtags.of(t)) if col == "dj" else t.get(col))]

    def _clear_field(self, col, tracks=None):
        """Kommentar, DJ-Tags oder Genre löschen; bei mehreren Titeln erst nach Rückfrage."""
        tracks, what = self._filled(tracks or self.selected_tracks(), col), CLEARABLE[col]
        if not tracks:
            self.message(f"{what}: hier steht nichts")
            return

        def text(t):
            return djtags.short(djtags.of(t)) if col == "dj" else " ".join(t[col].split())
        if len(tracks) > 1 and not self._ask_changes(what, f"{what} bei {len(tracks)} Titeln löschen?",
                                                     list(dict.fromkeys(text(t)[:90] for t in tracks))):
            return
        old = text(tracks[0])[:60]
        if col == "dj":
            self._change_dj(tracks, lambda _tags: [])
        elif not all([self.model.write_fields(t, {col: ""}) for t in tracks]):
            return  # der Fehler wurde schon gemeldet
        if not self._filled(tracks, col):
            self.message(f"{what} gelöscht: " + (f"{len(tracks)} Titel" if len(tracks) > 1 else f"„{old}“"), 7000)

    def _show_genre_menu(self, pos):
        m = self._genre_menu(self.selected_tracks())
        m.setAttribute(Qt.WA_DeleteOnClose)
        m.popup(pos)

    def _own_genre(self, tracks):
        now = {t.get("genre") or "" for t in tracks}
        text, ok = QInputDialog.getText(self, "Eigenes Genre", "Genre, mit Unterart nach einem Komma, "
                                        "zum Beispiel „Techno, Schranz“:", QLineEdit.Normal,
                                        now.pop() if len(now) == 1 else "")
        text = ", ".join(genres.split(text)[:2]) if ok else ""
        if text:
            self._keep_genre(text)
            done = sum(self.model.write_fields(t, {"genre": text}) for t in tracks)
            self.message(f"Genre „{text}“ bei {done} Titel{'n' if done != 1 else ''}")

    def _genre_menu(self, tracks):
        """Hauptgenre und Unterart zum Anklicken. Noch einmal dasselbe nimmt es wieder weg."""
        m = QMenu("Genre", self)

        def put(main, sub=""):
            now = {genres.choose(t.get("genre"), main, sub) for t in tracks}
            text = now.pop() if len(now) == 1 else ", ".join(filter(None, (main, sub)))
            done = sum(self.model.write_fields(t, {"genre": text}) for t in tracks)
            self.message(f"Genre „{text or 'ohne'}“ bei {done} Titel{'n' if done != 1 else ''}")
        own = self.state.get("own_genres") or []
        fill_genres(m, [genres.split(t.get("genre")) for t in tracks], own, put)
        m.addSeparator()
        m.addAction("Eigenes Genre …", lambda: self._own_genre(tracks))
        if own:
            forget = m.addMenu("Eigenes aus dem Menü nehmen")
            for text in sorted(own, key=str.casefold):
                forget.addAction(text, lambda text=text: own.remove(text))
        return m

    def _new_dj_genre(self, tracks):
        text, ok = QInputDialog.getText(self, "Neues Genre", "Name, zum Beispiel „Braindance Techno“:")
        tag = djtags.parse_genre(text) if ok else ""
        if tag:
            self._change_dj(tracks, lambda tags: djtags.add(tags, tag))

    def _show_dj_menu(self, _checked=False, tracks=None):
        """Mehrere markierte Titel gehen vor, sonst gilt der laufende. Oben steht, wen es trifft, darunter der andere."""
        self._update_dj_button()  # der Klick selbst schaltet nichts um
        marked, playing = self.selected_tracks(), [self.player.current] if self.player.current else []
        tracks = tracks or (marked if len(marked) > 1 or not playing else playing)
        if tracks:
            def name(which):
                text = f"{len(which)} markierte Titel" if len(which) > 1 else f"„{which[0]['title']}“"
                return self.fontMetrics().elidedText(text, Qt.ElideRight, 260).replace("&", "&&")
            m = self._dj_menu(tracks)
            first = m.actions()[0]
            head = QWidgetAction(m)  # ein ausgegrauter Eintrag wäre kaum zu lesen
            head.setText("DJ-Tags für " + name(tracks))
            label = QLabel(head.text().replace("&&", "&"))
            label.setTextFormat(Qt.PlainText)
            label.setStyleSheet(f"font-weight: 600; padding: 7px 14px; color: {theme.colors['acc']}; background: transparent")
            head.setDefaultWidget(label)
            m.insertAction(first, head)
            other = playing if tracks is marked else marked
            if other and [t["path"] for t in other] != [t["path"] for t in tracks]:
                turn = QAction("Stattdessen für " + name(other), m)
                turn.triggered.connect(lambda: QTimer.singleShot(0, lambda: self._show_dj_menu(tracks=other)))
                m.insertAction(first, turn)
            m.insertSeparator(first)
            top, size = self.btn_dj.mapToGlobal(self.btn_dj.rect().topRight()), m.sizeHint()
            m.popup(QPoint(top.x() - size.width(), top.y() - size.height() - 4))

    def _update_dj_button(self):
        track = self.player.current
        text = djtags.short(djtags.of(track)) if track else ""
        self.btn_dj.setEnabled(track is not None or bool(self.selected_tracks()))
        self.btn_dj.setChecked(bool(text))
        self.btn_dj.setToolTip(f"DJ-Tags: {text}" if text else "DJ-Tags setzen: für die markierten Titel, sonst für den laufenden")

    def _load(self, paths, recursive, then, playlist=None, album=False, dj=None):
        """Ordner laden oder, mit `playlist`, deren Dateien in ihrer Reihenfolge."""
        self._want += 1
        self._playlist, self._album, self._dj = playlist, album, dj
        if playlist or dj:
            self._head = None
        self.pages.setCurrentWidget(self.library)
        self.library.set_mode(album, not (playlist or album or dj), bool(dj))
        self._update_mix()
        if self._loader:
            self._loader.cancelled = True
        self.tree.forget_pending()
        self.lists.forget_pending()
        self.watch.pause()
        self._show_check_bar()
        self._then = then
        self._fresh = True  # die alte Liste bleibt stehen, bis die ersten neuen Titel da sind
        self._progress = "Lade …"
        self._loader = load_async(paths, recursive, self._on_batch, self._on_loaded, files=playlist is not None or dj is not None)
        self._update_view()

    def _on_batch(self, loader, tracks, total):
        if loader is not self._loader:
            return  # inzwischen anderer Ordner gewählt
        if self._fresh:
            self._fresh = False
            self.model.playing_path = self.player.current["path"] if self.player.current else None
            self._set_playlist_order(bool(self._playlist or self._dj or self._whole_album()))
            self.model.set_tracks(album_order(tracks) if self._whole_album() else tracks)
            self.table.scrollToTop()
        else:
            self.model.append_tracks(tracks)
        self._progress = f"Lade … {self.model.rowCount()} von {total} Titeln"
        self._update_view()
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
        self.watch.watch([] if self._playlist or self._dj else loader.paths, loader.recursive, loader.dirs)
        self._look_at_album()
        then, self._then = self._then, None
        if then:  # leerer Ordner
            then([])

    # ---------- Lieblingsalben und Playlists (Musikserver) ----------
    def _focus_main(self):
        self.pages.currentWidget().take_focus()

    def _know_dj_lists(self, scanned):
        """Auch Playlists zu eigenen Tags erkennen; die stehen erst fest, wenn die Dateien eingelesen sind."""
        if not scanned:
            return
        self.djsync.lists.names = names = djlists.USUAL | djlists.names_of(self.dj.known())
        if any(p.name.casefold() in names for p in self.link.playlists):
            self.link.refresh_lists(now=True)

    def _on_lists(self):
        self.lists.set_playlists(self.link.playlists)
        if not self.mix.busy and (changed := self.plans.take_over(self.link.playlists)):
            self.mix.refresh()
            self._on_mix_changed()
            self.message(f"Am Handy geändert, übernommen: Mix-Plan „{'“, „'.join(changed)}“", 7000)
        self._fill_saved()
        if self._home_shown():
            self._refresh_home()
        self._mark_album()
        if self.link.sync is None and self._playlist and not self._playlist.id.startswith(SMART):  # gerade ausgeschaltet
            self._clear_list()
        self._refresh_collection()  # der Musikordner kann ein anderer sein
        self._update_collect()
        self._update_love()
        self._update_view()

    # Sammeln: oben eine Playlist wählen, dann je Titel ein Klick auf das Plus in der Zeile
    def _target(self):
        own = [p for p in self.link.playlists if p.own]
        return next((p for p in own if p.id == self.state.get("collect_in")), own[0] if own else None)

    def _set_collect(self, on):
        if on and not self.mix.isHidden():
            self._show_mix(False)
        self.collect.setVisible(on and self.link.sync is not None)
        if on and self.pages.currentWidget() is not self.library:
            self.message("Zum Sammeln ein Album öffnen")
        self._update_collect()

    def _update_collect(self):
        if self.link.sync is None:
            self.collect.hide()
        on, target = not self.collect.isHidden(), self._target()
        self.top.collect_btn.setVisible(self.link.sync is not None and self._mini_restore is None)
        self.top.collect_btn.set_icon("playlist_add", active=on)
        self.collect.pick.setText((target.name.replace("&", "&&") if target else "Playlist wählen") + "   ")
        if self._planning():
            planned = {os.path.normcase(p) for p in self.plans.current.paths}
            self.table.set_collected(lambda row: os.path.normcase(self._track_at(row)["path"]) in planned)
        else:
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
        rows = rows if row in rows else [row]
        if self._planning():
            tracks = [self._track_at(r) for r in rows]
            if self._track_at(row)["path"] in self.plans.current:
                self.mix.remove([t["path"] for t in tracks])
            else:
                self._add_to_mix(tracks)
        else:
            self._collect_rows(rows, row)

    def _collect_selected(self):
        """Strg+P: Sammeln einschalten, danach die markierten Titel hinzufügen oder herausnehmen."""
        rows = self.table.selected_rows() if self.pages.currentWidget() is self.library else []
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

    # ---------- Herzen: Künstler und Alben am Server, andere Ordner nur hier ----------
    def _tile_views(self):
        return [*self.saved.views.values(), self.artist.view, self.artist.others, self.label.view, *self.results.rows(), *self.home.rows()]

    def _pinned(self, path):
        return any(same_path(path, f) for f in self.favorites)

    def is_loved(self, path):
        """Wird beim Zeichnen gefragt: greift nicht auf die Platte zu."""
        return bool(path) and bool(self.link.loved(path) or self.link.artist_loved(path) or self._pinned(path))

    def _heart_kind(self, path):
        """„artist“: Ordner direkt im Musikordner mit Alben darunter; „album“: enthält Titel oder CD-Ordner."""
        root = gonic.load_config().get("music_dir") or ""
        parts = gonic.relative_parts(path, root) if root else None
        if self.link.sync is None or not parts or parts[0].startswith("#") and len(parts) == 1:
            return "folder"
        cds = cd_folders(path)
        if len(parts) == 1 and not cds and has_subfolders(path):
            return "artist"
        return "album" if cds or scan_folder(path) else "folder"

    def toggle_heart(self, path):
        name = display_name(path)
        if self._pinned(path):
            self._pin(path, False)
            self.message(f"„{name}“ ist nicht mehr gemerkt")
            return
        on, kind = not self.is_loved(path), self._heart_kind(path)
        if kind == "folder" and on:
            self._pin(path, True)
            self.message(f"„{name}“ ist gemerkt")
        elif kind == "artist" or self.link.artist_loved(path):
            self._love_artist(path, on)
        else:
            self._love(path, on)

    def _love(self, path, on, done=None, quiet=False):
        name = display_name(path)

        def then():
            if done:
                done()
            self.message(f"„{name}“ ist jetzt ein Lieblingsalbum" if on else f"„{name}“ ist kein Lieblingsalbum mehr")
        self.link.love(cd_folders(path) or [path], on, then, quiet)

    def _love_artist(self, path, on, done=None, quiet=False):
        name = display_name(path)

        def names():
            """Wie der Künstler heißen kann: der Ordner, sonst was in den Tags eines Titels steht."""
            out = [name]
            for folder in subfolders(path)[:3]:
                for file in scan_folder(folder)[:1]:
                    tags = taglib.read_metadata(file)
                    out += [tags.get("albumartist"), tags.get("artist")]
            return out

        def then():
            self.state["artist_folders"] = dict(self.link.artist_folders)
            if done:
                done()
            self.message(f"„{name}“ ist jetzt ein Lieblingskünstler" if on else f"„{name}“ ist kein Lieblingskünstler mehr")
        self.link.love_artist(path, names, on, then, quiet)

    def _pin(self, path, on):
        self.favorites = [f for f in self.favorites if not same_path(f, path)] + ([path] if on else [])
        self._persist()
        self._on_lists()

    def _love_tile(self, album):
        if album.path:
            self.toggle_heart(album.path)
        elif isinstance(album, ArtistTile):
            self.link.unlove_artist(album.id, lambda: self.message(f"„{album.name}“ ist kein Lieblingskünstler mehr"))
        else:
            self._unlove(album)

    def _shown_path(self):
        """Wovon das Herz (und Strg+D) gerade handelt: Künstlerseite, Album im Kopf oder offener Ordner."""
        return self.artist.path if self._artist_shown() else self.label.path if self._label_shown() else self._head or self._folder

    def _love_shown(self):
        if self._shown_path():
            self.toggle_heart(self._shown_path())

    def _update_love(self):
        """Alle Herz-Knöpfe und Kacheln auf den Stand bringen."""
        path = self._shown_path()
        self.library.heart.setVisible(bool(self._folder))
        self.library.heart.set_loved(self.is_loved(self._folder), "Ordner")
        self.library.album.heart.set_loved(self.is_loved(self._head), "Album")
        self.artist.heart.set_loved(self.is_loved(path), "Künstler")
        self.label.heart.set_loved(self.is_loved(path), "Label")
        for view in [self.tree, *self._tile_views()]:
            view.viewport().update()

    def _move_favorites(self):
        """Einmalig: Favoriten der alten Oberfläche, die Künstler oder Alben sind, bekommen am Server ein Herz.
        Was nicht geht, bleibt als gemerkter Ordner stehen."""
        if self.state.get("favorites_moved"):
            return
        self.state["favorites_moved"] = True
        for path in list(self.favorites):
            kind = self._heart_kind(path) if os.path.isdir(path) else "folder"
            if kind != "folder":
                def done(path=path):
                    self._pin(path, False)
                (self._love_artist if kind == "artist" else self._love)(path, True, done, quiet=True)

    # ---------- Gemerkt, Künstler ----------
    def _loved_albums(self):
        """Lieblingsalben, CD1/CD2 zu einem zusammengefasst."""
        out, seen = [], set()
        for a in self.link.albums:
            whole = album_folder(a.path) if a.path else None
            if whole and whole != a.path:
                a = album_of(whole, a.artist)
            key = os.path.normcase(a.path) if a.path else a.id
            if key not in seen:
                seen.add(key)
                out.append(a)
        return out

    def _loved_artists(self):
        return [ArtistTile(a.id, a.name, "Künstler" if a.path else "kein eigener Ordner", 0, a.path)
                for a in self.link.artists]

    def _fill_saved(self):
        self.saved.set_items(self._loved_artists(), self._loved_albums(), [folder_tile(f) for f in self.favorites])

    def show_saved(self, tab=None):
        if tab:
            self.saved.show_tab(tab)
        self.pages.setCurrentWidget(self.saved)
        self._foot_timer.stop()
        self.link.refresh_lists(now=True)
        self._update_view()

    def _on_saved_tab(self, _tab):
        if self.pages.currentWidget() is self.saved:
            self._update_view()

    def show_artist(self, path):
        self.library.show_artist(None)
        if self.pages.indexOf(self.artist) < 0:   # stand zuletzt neben dem Baum
            self.library.deck.removeWidget(self.artist)
            self.pages.addWidget(self.artist)
        self.artist.folder.show()
        self.artist.show_artist(path, self.collection.index.albums_of(path), self.collection.ready)
        self.pages.setCurrentWidget(self.artist)
        self._fill_lost()
        self._mark_album()
        self._update_view()

    def _artist_shown(self):
        """Ist die Künstlerseite zu sehen, für sich oder in der Bibliothek neben dem Baum?"""
        page = self.pages.currentWidget()
        return page is self.artist or page is self.library and self.library.shown_artist is self.artist

    # ---------- Labels ----------
    def _is_label(self, path):
        """Ein Ordner in „#Label“ mit Alben darin."""
        root = gonic.load_config().get("music_dir")
        return bool(path and not self._playlist and not self._dj and root and same_path(labels.label_folder(path, root) or "", path)
                    and any(a.path != os.path.normpath(path) for a in self.collection.index.albums_of(os.path.normpath(path))))

    def _label_shown(self):
        page = self.pages.currentWidget()
        return page is self.label or page is self.library and self.library.shown_artist is self.label

    def show_label(self, path):
        """Seite des Labels für sich allein, auch wenn in seinem Ordner einzelne Titel liegen."""
        path = os.path.normpath(path)
        self.library.show_artist(None)
        if self.pages.indexOf(self.label) < 0:
            self.library.deck.removeWidget(self.label)
            self.pages.addWidget(self.label)
        self.label.folder.show()
        self.pages.setCurrentWidget(self.label)
        self.label.show_label(path, self.collection.index.albums_of(path), self.finder.online)
        self._search_label()
        self._mark_album()
        self._update_view()

    def _search_label(self, force=False):
        """Vergleicht mit der ganzen Sammlung, deshalb erst, wenn die eingelesen ist."""
        page = self.label
        if not self._label_shown() or not page.path or self._beside_timer.isActive():
            return
        if page.online != self.finder.online:
            page.online = self.finder.online
            page.fill()
        asked = page.path, self.collection.index, self.finder.artists, self.finder.online
        if not self.collection.ready or not self.finder.ready or not force and self._label_asked == asked:
            return
        self._label_asked = asked
        inside = {part for a in page.albums for part in os.path.relpath(a.path, page.path).split(os.sep) if part != "."}
        self.labels.show(page.path, sorted(inside), self.finder.artists, [a.name for _n, _p, a in self.collection.index.albums],
                         self.finder.online, force)

    def _hide_unwanted(self):
        """„Habe ich schon“ und „Will ich nicht“ gelten hier wie auf der Künstlerseite."""
        if self.label.hidden != self.finder.choices.keys():
            self.label.hidden = set(self.finder.choices)
            if self._label_shown():
                self.label.fill()

    def _name_label(self):
        page = self.label
        name, ok = QInputDialog.getText(self, "Label online suchen", "Name des Labels bei MusicBrainz und Discogs\n(leer: wie der Ordner):",
                                        text=labels.label_name(page.path))
        if ok:
            self.labels.rename(page.path, name.strip())
            page.result = None
            self._search_label(force=True)

    def _label_covers(self):
        page = self.label
        if not self._label_shown():
            return
        self._update_foot()
        wanted = page.covers_wanted()
        job = InfoJob("", "", [(r.id, r.twin) for r in wanted], {k: r.image for r in wanted if r.image for k in (r.id, r.twin) if k})
        if wanted and job != self._info_job:
            self._info_job, self.infos.online = job, self.finder.online
            self.infos.show(job)

    def _label_row(self, record):
        return Row("", record.title, "", "", record.release())

    def _label_menu(self, record, pos):
        self._missing_menu(self._label_row(record), pos, record.artist, record.twin)

    def _artist_beside(self):
        """Künstlerordner ohne eigene Titel: neben dem Baum seine Seite statt einer leeren Liste."""
        if self.pages.currentWidget() is not self.library:
            return
        if self._playlist or self._album or self._dj or not self._folder:
            self.library.show_artist(None)
            return
        if self._loader and self._fresh:
            return  # bis die Titel da sind, bleibt stehen, was da ist
        path = os.path.normpath(self._folder)
        if not self._recursive and not self.model.rowCount() and not self._loader and self._is_label(path):
            if self.library.shown_artist is self.label and same_path(self.label.path, path) and self._beside is self.collection.index:
                return
            self._beside = self.collection.index
            self.label.show_label(path, self.collection.index.albums_of(path), self.finder.online)
            self.label.folder.hide()
            self.pages.removeWidget(self.label)
            self.library.show_artist(self.label)
            self._beside_timer.start()
            return
        albums = [] if self._recursive or self.model.rowCount() or self._loader or not self._is_artist(path) else \
            self.collection.index.albums_of(path)
        if not albums:
            self.library.show_artist(None)
            return
        if self.library.shown_artist is self.artist and same_path(self.artist.path, path) and self._beside is self.collection.index:
            return
        self._beside = self.collection.index
        self.artist.show_artist(path, albums, self.collection.ready)
        self.artist.folder.hide()
        self.pages.removeWidget(self.artist)
        self.library.show_artist(self.artist)
        self._beside_timer.start()   # wer mit den Pfeiltasten durchgeht, fragt nicht für jeden im Netz nach

    def _home_shown(self):
        return self.pages.currentWidget() is self.home

    # ---------- Sammlung und Suche ----------
    def _refresh_collection(self, force=False):
        """Ohne Musikserver ist der Musikordner nicht bekannt: dann zählen gemerkte und zuletzt gehörte Ordner."""
        root = gonic.load_config().get("music_dir")
        self.collection.refresh([root] if root else self.favorites or [
            f for f in [self.state.get("last_folder")] if f], force)

    def _on_collection(self):
        self.marks.set_albums(a.path for _n, _p, a in self.collection.index.albums)
        self.tree.viewport().update()
        self.home.set_collection([a.path for _n, _p, a in self.collection.index.albums], self.collection.index.newest)
        if self.pages.currentWidget() is self.artist:
            self.show_artist(self.artist.path)
        elif self.pages.currentWidget() is self.label:
            self.show_label(self.label.path)
        elif self.pages.currentWidget() is self.library:
            self._artist_beside()
        elif self.pages.currentWidget() is self.results:
            self._show_results()

    def _open_search(self):
        if self._mini_restore is not None:
            self._toggle_mini()
        self._show_results()
        self.find.setFocus()
        self.find.selectAll()

    def _on_find(self, text):
        if text.strip() or self.pages.currentWidget() is self.results:
            self._find_timer.start()

    def _show_results(self):
        self._find_timer.stop()
        self._refresh_collection()
        text = self.find.text()
        self.results.show_results(text, self.collection.index.search(text), self.collection.ready)
        self.pages.setCurrentWidget(self.results)
        self._mark_album()
        self._update_view()

    def _enter_results(self):
        if self._find_timer.isActive() or self.pages.currentWidget() is not self.results:
            self._show_results()
        self.results.take_focus()

    def _leave_find(self):
        if self.find.text():
            self.find.clear()
        elif self.pages.currentWidget() is self.results:
            self.go_back()
            self._focus_main()

    def _jump_letter(self, letter):
        root = gonic.load_config().get("music_dir")
        self.tree.jump(letter, root if root and os.path.isdir(root) else None)

    # ---------- Zurück ----------
    def _place(self):
        page = self.pages.currentWidget()
        if page is self.home:
            return ("home",)
        if page is self.check:
            return ("check",)
        if page is self.again:
            return ("again",)
        if page is self.lost:
            return ("missing",)
        if page is self.stats:
            return ("stats",)
        if page is self.smart:
            return ("smart",)
        if page is self.facts:
            return ("facts",)
        if page is self.saved:
            return "saved", self.saved.tab
        if page is self.artist:
            return "artist", self.artist.path
        if page is self.label:
            return "label", self.label.path
        if page is self.results:
            return "search", self.find.text()
        if self._playlist:
            return "playlist", self._playlist.id
        if self._album:
            return "album", self._folder
        if self._dj:
            return "dj", self._dj
        return ("folder", self._folder, self._recursive) if self._folder else None

    def _note_place(self):
        place = self._place()
        if place and place != self._here:
            if self._here and not place[0] == self._here[0] == "search":  # beim Tippen zählt nur das Ergebnis
                self._trail = self._trail[-49:] + [self._here]
            self._here = place
        self.top.back_btn.setEnabled(bool(self._trail))

    def go_back(self):
        if not self._trail:
            return
        self._here = self._trail.pop()
        kind, *rest = self._here
        if kind == "home":
            self.show_home()
        elif kind == "check":
            self.show_check()
        elif kind == "again":
            self.show_again()
        elif kind == "missing":
            self.show_missing()
        elif kind == "stats":
            self.show_stats()
        elif kind == "smart":
            self.show_smart()
        elif kind == "facts":
            self.show_facts()
        elif kind == "saved":
            self.saved.show_tab(rest[0])
            self.show_saved()
        elif kind == "artist":
            self.show_artist(rest[0])
        elif kind == "label":
            self.show_label(rest[0])
        elif kind == "search":
            self.find.setText(rest[0])
            self._show_results()
        elif kind == "playlist" and rest[0].startswith(SMART):
            self.show_smart_list(rest[0], again=True)
        elif kind == "playlist":
            self.show_playlist(rest[0])
        elif kind == "dj":
            self.show_dj(rest[0])
        elif kind == "album":
            self.show_album(rest[0])
        elif self._folder and same_path(self._folder, rest[0]) and self._recursive == rest[1]:
            self._show_library()
        else:
            self.show_folder(*rest)
            self.tree.select_path(rest[0])

    # ---------- Startseite ----------
    def show_home(self):
        """Die Liste dahinter bleibt geladen; „Bibliothek“ zeigt sie wieder."""
        self.pages.setCurrentWidget(self.home)
        self._refresh_home()
        self._mark_album()
        self._update_view()

    def _refresh_home(self):
        self._refresh_collection()
        self.home.refresh(self.state.get("recent_folders") or [], self._loved_albums(),
                          [t for t in self._loved_artists() if t.path], self.link.sync is not None,
                          self.state.get("new_folder"), self.link.lists_note)

    def _on_recent(self, folders):
        """Was an anderen Geräten gehört wurde, kommt vorn dazu. Beim ersten Mal hinten: Die eigene Reihe hat keine Zeiten."""
        def key(path):
            return os.path.normcase(os.path.normpath(path))
        mine, before = self.state.get("recent_folders") or [], self.state.get("recent_server")
        if before is None:
            known = {key(p) for p in mine}
            mine = [*mine, *(p for p in folders if key(p) not in known)]
        else:
            new = []
            for path in folders:
                if before and key(path) == before:
                    break
                if key(path) not in self._played_here:
                    new.append(path)
            for path in reversed(new):
                mine = remember_folder(mine, path)
        self.state["recent_server"] = key(folders[0]) if folders else before or ""
        self.state["recent_folders"] = mine[:RECENT_MAX]
        self.home.set_recent(self.state["recent_folders"])
        self._mark_album()

    def _show_library(self):
        """Zum offenen Ordner; aus einer Playlist zurück zum zuletzt offenen."""
        self.pages.setCurrentWidget(self.library)
        self.library.set_mode(False, True)
        if self._album:  # von der Albumseite: derselbe Ordner, jetzt mit Baum und gewohnter Sortierung
            self._album = False
            self._set_playlist_order(self._whole_album())
            self.tree.select_path(self._folder)
            self._look_at_album()
        if not self._folder:
            folder = self.state.get("last_folder")
            if self._playlist or self._dj or not (isinstance(folder, str) and os.path.isdir(folder)):
                self._clear_list()
            if isinstance(folder, str) and os.path.isdir(folder):
                self.goto_folder(folder)
        self._update_view()
        self.tree.setFocus()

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
        self._recursive = self._album = False
        self._dj = self._head = None
        self.tree.forget_pending()
        self.lists.forget_pending()
        self.watch.pause()
        self._set_playlist_order(False)
        self.model.set_tracks([])
        self.library.set_mode(False, True)
        self.library.set_head(False)
        self.pages.setCurrentWidget(self.library)

    def _open_tile(self, album):
        """Kachel angeklickt: Seite des Künstlers oder Albums zeigen."""
        beside = self.library.shown_artist and self.pages.currentWidget() is self.library
        if beside and album.path and not isinstance(album, ArtistTile):
            self.goto_folder(album.path)   # in der Bibliothek bleiben
        else:
            self._open_album(album)
        # Der zweite Klick eines Doppelklicks träfe sonst, was auf der neuen Seite an dieser Stelle liegt
        page = self.pages.currentWidget()
        page.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        QTimer.singleShot(self.app.doubleClickInterval(), page,
                          lambda: page.setAttribute(Qt.WA_TransparentForMouseEvents, False))

    def _open_album(self, album):
        if not album.path:
            if isinstance(album, ArtistTile):  # kein eigener Ordner: vielleicht auf Samplern
                self.find.setText(album.name)
                self._show_results()
            else:
                self.message("Dieses Album liegt nicht auf diesem Rechner")
            return
        if isinstance(album, ArtistTile):
            if self._pinned(album.path):
                self.goto_folder(album.path)
            else:
                self.show_artist(album.path)
            return
        self.show_album(album.path)

    def _whole_album(self):
        """Steht ein ganzes Album in der Liste, also alle CDs? Dann gilt die Reihenfolge des Albums."""
        return self._album or self._recursive and self._check_target() is not None

    def _show_head(self):
        """Neben dem Baum: großer Kopf, sobald Titel eines Albums da sind. Bis dahin bleibt der alte, wie die Liste."""
        if self._album or self._playlist or self._dj or self._loader and self._fresh:
            return
        path = self._check_target() if self.model.rowCount() else None
        path = path if path and (self._has_head(path) or self._is_artist(path)) else None
        if path and not (self._head and same_path(self._head, path)):
            self.library.album.show_album(path)
        self._head = path
        self.library.set_head(path is not None)

    def _album_plays(self):
        """Gehört der laufende Titel zum Album im Kopf?"""
        cur = self.player.current
        return bool(cur and self._head and same_path(album_folder(os.path.dirname(cur["path"])), self._head))

    def _play_shown_album(self):
        if self._album_plays():
            self.player.toggle()
        else:
            self.play_row(0)

    def _shuffle_shown_album(self):
        tracks = self._visible_tracks()
        if tracks:
            self.player.play_queue(random.sample(tracks, len(tracks)), 0)
            self.player.user_played.emit()

    def _album_artist(self, path):
        """(Name, Ordner) über dem Album: der Künstler, sonst der Ordner darüber. Ordner None: kein Ziel."""
        inside = os.path.normcase(path) + os.sep
        for _name, artist in self.collection.index.artists:
            if inside.startswith(os.path.normcase(artist.path) + os.sep):  # auch der Ordner mit seinen einzelnen Titeln
                return artist.name, artist.path
        parent, root = os.path.dirname(path), gonic.load_config().get("music_dir")
        label = labels.label_folder(parent, root)   # auch aus „#Label/Name/Albums“
        if label:
            return display_name(label), label
        if root and inside.startswith(os.path.normcase(os.path.normpath(root)).rstrip("\\/") + os.sep):
            top = os.path.relpath(path, root).split(os.sep)  # die Sammlung ist vielleicht noch nicht eingelesen
            if len(top) > 1 and not top[0].startswith("#"):
                return display_name(top[0]), os.path.join(os.path.normpath(root), top[0])
        if self.finder.key_of(display_name(path)):   # nur einzelne Titel, keine Alben
            return display_name(path), path
        if parent != path and not (root and same_path(parent, root)):
            return display_name(parent), parent
        names = {t.get("artist") for t in self.model.tracks}
        return (names.pop() or "" if len(names) == 1 else ""), None

    def _update_mine(self):
        """Wie oft gehört und wie bewertet. Beim Neubewerten bleiben die alten Sterne geheim."""
        if self._head:
            self.library.album.set_mine(plays.about_album(self.model.tracks, self.history.heard(), not self._in_round(self._head)))

    def _update_side(self, name, target):
        """Künstlerbild und weitere Alben, sobald die Titel da sind."""
        if self._loader or not self.model.tracks:
            return
        index = self.collection.index
        if not self._more_of or self._more_of[0] is not index or self._more_of[1] != target:
            self._more_of = (index, target, [a for a in index.albums_of(target) if not same_path(a.path, target)] if target else [])
        albums = self._more_of[2]
        self.library.album.set_more(name, albums)
        self.pictures.show(name, target, {split_name(os.path.basename(p))[0] for p in (self._head, *(a.path for a in albums))},
                           artistpic.is_artist(name, self.model.tracks))
        self.styles.show(*artistpic.album_names(self.model.tracks, split_name(os.path.basename(self._head))[0]))

    def _open_more(self, album):
        """Bleibt, wo man ist: neben dem Baum in der Bibliothek, sonst auf der Albumseite."""
        self.show_album(album.path) if self._album else self.goto_folder(album.path)

    def _picture_menu(self, pos, pics=None):
        """`pics`: self.portraits auf der Künstlerseite."""
        page, pics, m = pics is not None, pics or self.pictures, QMenu(self)
        if not pics.name or not page and not self._head:
            return
        state = pics.shelf.state(pics.name)
        shown = not (self.artist.portrait if page else self.library.album.picture).image.isNull()
        if self.finder.token and state != artistpic.OWN and state != artistpic.NONE:
            m.addAction("Anderes Künstlerbild von Discogs" if shown else "Künstlerbild bei Discogs suchen", pics.following)
        m.addAction("Eigenes Künstlerbild wählen …", lambda: self._choose_picture(pics))
        if state == artistpic.NONE:
            m.addAction("Künstlerbild wieder zeigen", pics.again)
        else:
            if state == artistpic.OWN:
                m.addAction("Eigenes Künstlerbild wegnehmen", pics.again)
            if shown:
                m.addAction("Kein Künstlerbild", pics.hide)
        m.setAttribute(Qt.WA_DeleteOnClose)
        m.popup(pos)

    def _choose_picture(self, pics):
        path, _f = QFileDialog.getOpenFileName(self, "Künstlerbild wählen", pics.folder or "",
                                               "Bilder (*.jpg *.jpeg *.png *.webp)")
        if path:
            pics.choose(path)

    def _is_artist(self, path):
        """Ein Ordner des Künstlers, auch wenn darin nur lose Titel liegen."""
        return bool(path and not self._playlist and not self._dj and (
            any(same_path(path, a.path) for _n, a in self.collection.index.artists) or self.finder.key_of(display_name(path))))

    def _playing_artist(self):
        """Ordner des Künstlers, der gerade läuft, oder None. Bei einem Sampler zählt der Interpret des Titels."""
        track = self.player.current
        key = missing.norm(track.get("artist")) if track else ""
        if not key:
            return None
        found = next((a.path for _n, a in self.collection.index.artists if missing.norm(a.name) == key), None)
        if found:
            return found
        name, path = self._album_artist(os.path.dirname(track["path"]))
        known = path and (any(same_path(path, a.path) for _n, a in self.collection.index.artists) or self.finder.key_of(name))
        return path if known and artistpic.is_artist(name, [track]) else None

    def _open_album_artist(self):
        path = self._album_artist(self._head)[1]
        if self._is_label(path):
            self.goto_folder(path)
        elif self._is_artist(path):
            self.show_artist(path)
        elif path:
            self.goto_folder(path)

    def _leave_table(self):
        """← oder Rücktaste in der Liste: zum Baum, von der Albumseite zurück."""
        if self._album or self._dj:
            self.go_back()
            self._focus_main()
        else:
            self._last_nav.setFocus()

    def _play_album_here(self, album):
        """Album spielen oder anhalten, ohne die Cover-Ansicht zu verlassen."""
        if self.player.current and same_path(
                album_folder(os.path.dirname(self.player.current["path"])), album.path):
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
        self._album_loader = load_async([album.path], bool(cd_folders(album.path)), lambda _l, new, _total: tracks.extend(new), finished)

    def _mark_album(self):
        track = self.player.current
        folder = album_folder(os.path.dirname(track["path"])) if track else None
        for view in self._tile_views():
            view.set_playing(folder, self.player.is_playing())
        on = self._album_plays() and self.player.is_playing()
        self.library.album.play.set_icon("pause" if on else "play")
        self.library.album.play.set_tip("Pause" if on else "Album abspielen")

    def _album_menu(self, album, pos):
        m = QMenu(self)
        m.setAttribute(Qt.WA_DeleteOnClose)
        artist = isinstance(album, ArtistTile)
        loved = self.is_loved(album.path) if album.path else True
        entries = [("Nicht mehr merken" if loved else "Merken (Herz)", lambda: self._love_tile(album))]
        if album.path:
            entries += [("Öffnen", lambda: self._open_album(album))]
            if not artist:
                entries.append(("Abspielen", lambda: self._play_album_here(album)))
            entries += [
                        ("Im Dateimanager öffnen", lambda: reveal(album.path)),
                        ("In der Bibliothek zeigen", lambda: self.goto_folder(album.path))]
            if self.link.sync:
                entries += [("Zu Playlist hinzufügen", None), self._again_entry(album.path)]
        self._fill_sorted(m, entries, lambda: scan_folder(album.path, True))
        m.popup(pos)

    def _fill_sorted(self, menu, entries, paths):
        """Einträge alphabetisch; ohne Funktion = Untermenü der Playlists für `paths()`."""
        for text, slot in sorted(entries, key=lambda e: e[0].casefold()):
            if slot:
                menu.addAction(text, slot)
            else:
                self._add_playlist_menu(menu, paths)

    def _on_server_failed(self, text):
        self.mix.refresh(self.mix.list.chosen())  # Speichern wieder möglich
        self._foot_timer.stop()
        self._update_foot()
        QMessageBox.information(self, "Musikserver", text)

    def _unlove(self, album):
        self.link.unlove(album, lambda: self.message(f"„{album.name}“ ist kein Lieblingsalbum mehr"))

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
            if note:
                then = lambda _tracks: self.table.verticalScrollBar().setValue(scroll)
            else:
                then = self._play_loaded if play else None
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
            m.addAction("Im Mix-Plan bearbeiten", lambda: self._edit_playlist_as_mix(playlist))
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
        order = [known[f] for f in files if f in known]
        if self._whole_album():
            order = album_order(order)
        if [t["path"] for t in self.model.tracks] != [t["path"] for t in order]:
            table = self.table
            selected = [t["path"] for t in self.selected_tracks()]
            current, scroll = table.currentIndex(), table.verticalScrollBar().value()
            column = max(0, current.column())
            current = self._track_at(current.row())["path"] if current.isValid() else None
            self.model.set_tracks(order)
            table.select_paths(selected, current, column)
            table.verticalScrollBar().setValue(scroll)
        for track in changed:
            self.model.refresh_track(track)
        if self._cover_path in fresh:
            self._cover_changed()
        self._update_view()
        self._check_timer.start()

    def _on_nav_selection(self, view, other):
        """Nur EIN Bereich der Seitenleiste zeigt eine Markierung."""
        if view.selectionModel().hasSelection():
            self._last_nav = view
            other.selectionModel().clearSelection()

    def goto_folder(self, path):
        """Ordner anzeigen und im Baum markieren (Pfadzeile, Favorit, Dialog)."""
        if not os.path.isdir(path):
            QMessageBox.information(self, "Ordner", f"Dieser Ordner ist gerade nicht erreichbar:\n{path}")
            return
        self.show_folder(path)
        self.tree.select_path(path)

    def goto_track(self, path):
        """Titel in seinem Album abspielen (Suchergebnis)."""

        def play(_tracks):
            row = self.proxy.row_of_path(path)
            if row >= 0:
                self.table.select_only(row)
                self.play_row(row)
        self.show_album(album_folder(os.path.dirname(path)), then=play)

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
        self._refresh_collection(force=True)
        page = self.pages.currentWidget()
        if page is self.library:
            if self.library.shown_artist:
                self.library.shown_artist.view.forget_covers()
            self._reload()
            return
        for view in self._tile_views():
            view.forget_covers()
        if page is self.home:
            self._refresh_home()
        if page is self.check:
            self._refresh_checks(force=True)
        self.link.refresh_lists(now=True)

    def _reload(self):
        if self._head:
            self.library.album.load_cover()
        if self._album:
            self.show_album(self._folder)
        elif self._folder:
            self.show_folder(self._folder, self._recursive)
        elif self._playlist and self._playlist.id.startswith(SMART):
            self.show_smart_list(self._playlist.id)
        elif self._playlist:
            self.show_playlist(self._playlist.id)
        elif self._dj:
            self.dj.refresh(gonic.load_config().get("music_dir"), force=True)
            self.show_dj(self._dj)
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
        loved = self.is_loved(path)
        m = QMenu(self)
        m.setAttribute(Qt.WA_DeleteOnClose)
        entries = [("Abspielen", lambda: self._play_folder(path, kind == "all")),
                   ("Alle Titel darunter zeigen", lambda: self.show_folder(path, True)),
                   ("Nicht mehr merken" if loved else "Merken (Herz)", lambda: self.toggle_heart(path)),
                   ("Im Dateimanager öffnen", lambda: reveal(path))]
        if self.marks.is_album(path) or self.marks.get(path):
            now = self.marks.get(path)
            entries += [(text, lambda to=to: self._mark(path, None if now == to else to)) for to, text in (
                (marks.OK, "Grün wegnehmen" if now == marks.OK else "Grün markieren: fertig"),
                (marks.TODO, "Rot wegnehmen" if now == marks.TODO else "Rot markieren: noch offen"))]
        chosen, below = self.marks.chosen_loose(path), self.marks.below(path)[0] > 0
        covered = chosen[1] if chosen else self.marks.is_loose(path, False)  # auch alles darunter?
        if below:
            entries.append(("Alles hierin als Alben prüfen" if covered else "Alles hierin als Einzeltitel prüfen",
                            lambda: self._set_loose(path, None if chosen == (True, True) else not covered, True)))
        if self.marks.is_album(path) and not (below and covered):
            entries.append(self._loose_entry(path))
        if self.link.sync:
            entries += [("Zu Playlist hinzufügen", None), self._again_entry(path)]
        self._fill_sorted(m, entries, lambda: scan_folder(path, True))
        m.popup(view.viewport().mapToGlobal(pos))

    # ---------- Titelliste ----------
    def _track_at(self, row):
        return self.proxy.track(row)

    def selected_tracks(self):
        """Nur in der sichtbaren Liste: sonst träfen Strg+1…5 eine unsichtbare Auswahl."""
        if self.pages.currentWidget() is not self.library:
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
        self._rate_tracks(self.selected_tracks(), stars)

    def _rate_tracks(self, tracks, stars):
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
        result = self.checks.results.get(album_folder(os.path.dirname(track["path"])))
        facts = result.files.get(track["path"]) if result else None
        if facts:  # schlaue Listen sehen neue Sterne sofort, nicht erst nach dem nächsten Durchlesen
            facts.update({k: track[k] for k in facts if k in track})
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
        clicked = self.table.indexAt(pos)
        cell = self.table.editable_index(clicked)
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
        actions = [rate.menuAction()] if cell.column() == GENRE_COL else [edit, rate.menuAction()]  # Genre hat unten sein Menü
        for text, slot in (("Abspielen", lambda: self.play_row(self.table.selected_rows()[0])),
                           (f"Eigenschaften …{n}", self._open_properties),
                           (f"Auto-Organize: umbenennen …{n}", self._open_organize),
                           (f"Groß- und Kleinschreibung …{n}", self._fix_spelling),
                           (f"Online nachschlagen …{n}", self._look_up_songs),
                           (f"Konvertieren …{n}", self._open_convert),
                           (f"Titel aus Dateiname übernehmen{n}", self._titles_from_filenames),
                           ("Im Dateimanager zeigen", lambda: reveal(tracks[0]["path"], select=True))):
            a = QAction(text, m)
            a.triggered.connect(lambda _=False, slot=slot: slot())
            actions.append(a)
        for col, what in CLEARABLE.items():
            if self._filled(tracks, col):
                a = QAction(f"{what} löschen{n}", m)
                a.triggered.connect(lambda _=False, col=col: self._clear_field(col, tracks))
                if COLUMN_IDS[clicked.column()] == col:
                    a.setShortcut(QKeySequence(Qt.Key_Delete))
                    a.setShortcutContext(Qt.WidgetShortcut)
                actions.append(a)
        for text, factor in (("BPM halbieren", 0.5), ("BPM verdoppeln", 2)):
            plan = self._bpm_plan(tracks, factor)
            if plan:
                shown_bpm = f" ({bpm_text(bpm_of(plan[0][0]))} → {plan[0][1].replace('.', ',')})" if len(tracks) == 1 else n
                a = QAction(text + shown_bpm, m)
                a.triggered.connect(lambda _=False, plan=plan: self._write_bpm(plan))
                actions.append(a)
        a = QAction("In den Mix-Plan" + n, m)
        a.triggered.connect(lambda: self._add_to_mix(tracks))
        actions.append(a)
        dj = self._dj_menu(tracks)
        dj.setAttribute(Qt.WA_DeleteOnClose, False)
        dj.setParent(m, dj.windowFlags())
        dj.setTitle("DJ-Tags" + n)
        actions.append(dj.menuAction())
        genre = self._genre_menu(tracks)
        genre.setParent(m, genre.windowFlags())
        genre.setTitle("Genre" + n)
        actions.append(genre.menuAction())
        if self.link.sync:
            paths = [t["path"] for t in tracks]
            sub = self._add_playlist_menu(m, lambda: paths)
            sub.setTitle(sub.title() + n)
            actions.append(sub.menuAction())
        if self.traktor.on and self.traktor.lists.all():
            sub = self._add_traktor_menu(m, [t["path"] for t in tracks])
            sub.setTitle(sub.title() + n)
            actions.append(sub.menuAction())
        if self._shown_traktor():
            a = QAction("Aus Traktor-Liste entfernen" + n, m)
            a.triggered.connect(self._take_from_traktor)
            a.setShortcut(QKeySequence(Qt.Key_Delete))
            a.setShortcutContext(Qt.WidgetShortcut)
            actions.append(a)
        if self._playlist and self._playlist.own:
            a = QAction("Aus Playlist entfernen" + n, m)
            a.triggered.connect(self._remove_from_playlist)
            actions.append(a)
        m.addActions(sorted(actions, key=lambda a: a.text().casefold()))  # alphabetisch (Nutzerwunsch)
        m.popup(self.table.viewport().mapToGlobal(pos))

    @staticmethod
    def _bpm_plan(tracks, factor):
        """[(Titel, neues Tempo)]: Programme erkennen bei Jungle oft 80 statt 160."""
        plan = [(t, parse_bpm(bpm_of(t) * factor)) for t in tracks if bpm_of(t) > 0]
        return [(t, new) for t, new in plan if new]

    def _write_bpm(self, plan):
        if len(plan) > 1 and not self._ask_changes("BPM", f"BPM bei {len(plan)} Titeln ändern?", [
                f"{t['title']}: {bpm_text(bpm_of(t))}  →  {new.replace('.', ',')}" for t, new in plan]):
            return
        done = sum(self.model.write_fields(t, {"bpm": new}) for t, new in plan)
        self.message(f"BPM geändert: {done} Titel" if len(plan) > 1 else f"BPM: {plan[0][1].replace('.', ',')}" if done else "", 7000)

    def _open_properties(self, tracks=None):
        tracks = tracks or self.selected_tracks()
        if tracks:
            folders = {album_folder(os.path.dirname(t["path"])) for t in tracks}
            make = (lambda: self._make_cover(next(iter(folders)))) if len(folders) == 1 else None
            with shown(PropertiesDialog(self, tracks, self.player.release_file, self.model.refresh_track, self._cover_changed,
                                        self.model.on_rated, make, self.state.get("own_genres") or [])) as dialog:
                dialog.exec()
            self._check_timer.start()

    def _open_organize(self, tracks=None):
        tracks = tracks or self.selected_tracks()
        if tracks:
            with shown(OrganizeDialog(self, tracks, self.player.release_file, self._reload)) as dialog:
                before = [(t, t["path"]) for t in tracks]
                done = dialog.exec()
                for track, old in before:
                    if track["path"] != old and track.get("rating"):
                        self.link.rate(track)  # für den Server ist es ein neuer Titel ohne Sterne
                self._files_moved({old: t["path"] for t, old in before if t["path"] != old})
                if done:
                    self.message(dialog.result_text.replace("\n", " "))

    def _open_convert(self):
        tracks = self.selected_tracks()
        if tracks:
            with shown(ConvertDialog(self, tracks, self._reload)) as dialog:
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

    # ---------- Spalten ----------
    def _fill_columns_menu(self, m):
        m.clear()
        for i, (cid, title, _w) in enumerate(COLUMNS):
            a = QAction(title, m, checkable=True, checked=self.table.column_on(i))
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

    # ---------- Filter über der Liste ----------
    def _focus_search(self):
        if self._mini_restore is not None:
            self._toggle_mini()
        if self.pages.currentWidget() is not self.library or self._album:
            self._open_search()
            return
        self.search.setFocus()
        self.search.selectAll()

    def _leave_search(self):
        if self.search.text():
            self.search.clear()
        else:
            self._focus_main()

    def _on_search(self, text):
        self.proxy.set_filter_text(text)
        self._update_view()

    # ---------- Anzeige ----------
    def _on_selection(self, *_):
        self._update_foot()
        self._update_dj_button()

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
            hint = "Dazu passt gerade kein Titel in deiner Sammlung" if self._playlist.id.startswith(SMART) else \
                "Kein Titel dieser Playlist liegt auf diesem Rechner" if self._playlist.entries \
                else "Diese Playlist ist leer"
        elif self._shown_traktor():
            hint = "Kein Titel dieser Liste liegt auf diesem Rechner" if self._traktor_paths else "Diese Liste ist leer"
        elif self._dj:
            hint = "Noch kein Titel mit diesem DJ-Tag. Setze ihn mit dem DJ-Knopf unten oder in der Spalte „DJ“."
        else:
            hint = "Links einen Ordner auswählen"
        self.table.set_hint(hint)
        self.top.collect_btn.setVisible(self.link.sync is not None and self._mini_restore is None)
        self._update_nav()
        self.library.title.setText(self._playlist.name if self._playlist else self._dj_name() if self._dj else
                                   display_name(self._folder) if self._folder else "")
        self.library.title.set_link(self._is_label(self._folder) or self._is_artist(self._folder))
        self._show_head()
        self._artist_beside()
        self._note_place()
        self._update_love()
        self._length = sum(t.get("duration") or 0 for t in self._visible_tracks()) if not self._loader else 0
        if self._head and not (self._loader and self._fresh and not self._album):
            name, target = self._album_artist(self._head)
            part = "" if same_path(self._folder, self._head) else display_name(self._folder)
            self.library.album.set_text(name, target is not None, self.model.rowCount(),
                                        format_time(self._length) if self._length else "", part)
            self.library.album.set_release(release_text(self.model.tracks))
            self._update_compared()
            self._update_mine()
            self._update_side(name, target)
            self._update_again()
            self._mark_album()
        self._update_foot()

    def _update_nav(self):
        """Welcher Eintrag links leuchtet. Albumseiten und Playlists gehören zu keinem, außer das Album läuft gerade."""
        page = self.pages.currentWidget()
        key = {self.home: "start", self.results: "search", self.saved: "saved", self.check: "check",
               self.again: "again", self.lost: "missing", self.stats: "stats", self.smart: "smart",
               self.facts: "facts"}.get(page)
        if page is self.library:
            key = "dj" if self._dj else "library" if not self._playlist else \
                "smart" if self._playlist.id.startswith(SMART) else None
            if self._album:
                key = "playing" if self._album_plays() else None
        self.nav.buttons["playing"].setEnabled(self.player.current is not None)
        self.nav.set_page(key)

    def _path_parts(self):
        if self._mini_restore is not None:
            return [("SePlayer", "")]
        page = self.pages.currentWidget()
        if page is not self.library:
            return [(page.name.text() if page in (self.artist, self.label) else
                     {self.home: "Start", self.saved: "Gemerkt", self.results: "Suche", self.check: "Prüfen",
                      self.again: "Neu bewerten", self.lost: "Fehlende Alben", self.stats: "Statistik",
                      self.smart: "Schlaue Listen", self.facts: "Jahre und Nummern"}[page], "")]
        if self._playlist:
            return [(f"{'Schlaue Liste' if self._playlist.id.startswith(SMART) else 'Playlist'}: {self._playlist.name}", "")]
        if self._dj:
            return [("DJ", "")]
        if not self._folder:
            return [("SePlayer", "")]
        parts, path = [], os.path.normpath(self._folder)
        while True:
            parts.insert(0, (display_name(path), path))
            parent = os.path.dirname(path)
            if parent == path:
                break
            path = parent
        return parts + [("Alle", self._folder)] if self._recursive and not self._whole_album() else parts

    def _update_foot(self):
        if self._foot_timer.isActive():
            return
        if self._loader:
            self.foot.setText(self._progress)
            return
        if self._home_shown():
            self.foot.setText("Klick auf ein Cover öffnet das Album, der Knopf darauf spielt es sofort")
            return
        page = self.pages.currentWidget()
        if page is self.check:
            self.foot.setText("Klick auf das Album öffnet es, dort behebst du die Fehler. Der Punkt links ist dein eigenes Häkchen: fertig oder noch offen")
            return
        if page is self.again:
            self.foot.setText("Klick öffnet das Album. Ein Strich unter einem Stern zeigt, wie viele es früher waren")
            return
        if page is self.lost:
            self.foot.setText("Klick zeigt, was du mit einem Album machen kannst. Das Kreuz rechts heißt: will ich nicht")
            return
        if page is self.stats:
            self.foot.setText("Gezählt wird ein Titel, wenn du ihn mindestens zur Hälfte oder vier Minuten gehört hast")
            return
        if page is self.facts:
            self.foot.setText("Klick öffnet das Album. SePlayer ändert hier nichts von selbst. „Passt so“ blendet den Hinweis aus")
            return
        if page is self.smart:
            self.foot.setText("Klick zeigt die Titel, der Knopf links spielt sie sofort. Rechtsklick: ändern")
            return
        if page is not self.library:
            view = self.saved.views[self.saved.tab] if page is self.saved else self.artist.view if page is self.artist else None
            what = {"artists": "Künstler", "folders": "Ordner"}.get(self.saved.tab, "Alben") if page is self.saved else "Alben"
            self.foot.setText(page.count.text() if page in (self.artist, self.label) else f"{view.count()} {what}" if view else "")
            return
        if self.library.shown_artist:
            self.foot.setText(self.library.shown_artist.count.text())
            return
        total, shown = self.model.rowCount(), self.proxy.rowCount()
        text = f"{shown} Titel" if shown == total else f"{shown} von {total} Titeln"
        if shown:
            text += f"  ·  {format_time(self._length)}"
        missing = len(self._playlist.entries) - len(self._entries) + self._playlist.hidden if self._playlist else 0
        if self._shown_traktor() and not self._loader:
            missing = len(self._traktor_paths) - total
        if missing:
            text += f"  ·  {missing} weitere nicht auf diesem Rechner"
        selected = self.selected_tracks()
        if selected:
            text += f"  ·  {len(selected)} ausgewählt"
            if len(selected) > 1:
                text += f" ({format_time(sum(t.get('duration') or 0 for t in selected))})"
        elif self._shown_traktor():
            text += "  ·  Ziehen ordnet um, Entf nimmt aus der Liste"
        elif self._dj:
            text += "  ·  Strg+A markiert alle, dann mit der Maus nach Traktor ziehen"
        self.foot.setText(text)

    def message(self, text, ms=4000):
        """Kurze Meldung in der Fußzeile."""
        self.foot.setText(text)
        self._foot_timer.start(ms)

    def _update_cover(self):
        """Cover des laufenden Titels, klein in der Player-Leiste."""
        track = self.player.current
        path = track["path"] if track else None
        if path != self._cover_path:
            self._cover_path = path
            self.cover.set_cover((taglib.read_cover(path) or check.folder_picture(os.path.dirname(path))) if path else None)

    def _cover_changed(self):
        self._cover_path = None
        self._update_cover()
        if self._head:
            self.library.album.load_cover()

    # ---------- Player ----------
    def _show_current(self, track):
        title = track.get("title") or track.get("filename") or ""
        self.now.set_text(title, track.get("artist") or "", track.get("album") or "")
        self.now_stars.setEnabled(True)
        self.now_stars.set_rating(self.model.shown_rating(track))
        self._update_dj_button()
        self.mix.set_playing(track["path"])
        self.now.setCursor(Qt.PointingHandCursor)
        self._update_nav()
        artist = f"{track['artist']} – " if track.get("artist") else ""
        self.setWindowTitle(f"{artist}{title} — SePlayer")
        if self.tray:
            self.tray.setToolTip(f"{artist}{title}"[:120])

    def _on_track_changed(self, track):
        new = not (self.model.playing_path and same_path(self.model.playing_path, track["path"]))
        self._show_current(track)
        self._mark_album()
        self._update_collect()
        self._update_love()
        self.slider.setEnabled(True)
        self.time_total.setText(format_time(track.get("duration") or 0))
        self.model.set_playing(track["path"])
        if new:
            self.state["recent_folders"] = remember_folder(self.state.get("recent_folders") or [],
                                                           os.path.dirname(track["path"]))
            self._played_here.add(os.path.normcase(os.path.normpath(os.path.dirname(track["path"]))))
            self.home.set_recent(self.state["recent_folders"])
            self._mark_album()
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
            for w in (self.find, self.top.side_btn, self.top.back_btn):
                w.hide()
            self.setMinimumSize(560, 0)
            self.setFixedHeight(TopBar.HEIGHT + PLAYBAR_H)
            self.resize(MINI_WIDTH, TopBar.HEIGHT + PLAYBAR_H)
            self.top.mini_btn.set_icon("mini", active=True)
        else:
            (maximized, geometry), self._mini_restore = self._mini_restore, None
            here = self.geometry().topLeft()
            self.setMaximumHeight(16777215)
            self.setMinimumSize(620, 320)
            self.main.show()
            for w in (self.find, self.top.side_btn, self.top.back_btn):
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
        with shown(PreferencesDialog(self, self.dark, self.state.get("autoload_last", True),
                                      self.state.get("resume_last", True), gonic.load_config(), self.state.get("traktor"),
                                      self.player.level, self.finder.token)) as dialog:
            dialog.gonic.attach(self.link)
            dialog.traktor.attach(self.traktor)
            accepted = dialog.exec()
            self.traktor.changed.disconnect(dialog.traktor._show)
            self.link.upload_changed.disconnect(dialog.gonic._show_upload)
            if accepted:
                if dialog.gonic.changed():
                    self.link.close()  # schreibt noch seinen letzten Stand in die alte Datei
                    cfg = dialog.gonic.config(gonic.load_config())
                    if not gonic.save_config(cfg):
                        QMessageBox.warning(self, "Einstellungen", "Die Einstellungen für gonic ließen sich nicht speichern.")
                    self.link.configure(cfg)
                    self.djsync.configure(self.link.sync)
                    self.inbox.configure(self.link.sync)
                    self.round.configure(self.link.sync)
                    self.message("Abgleich mit gonic ist " + ("eingeschaltet" if self.link.sync else "ausgeschaltet"))
                self.state["autoload_last"] = dialog.autoload.isChecked()
                self.state["resume_last"] = dialog.resume.isChecked()
                self.state["same_loudness"] = dialog.level.isChecked()
                self.player.set_level(dialog.level.isChecked())
                if dialog.traktor.changed():
                    self.state["traktor"] = dialog.traktor.config()
                    self._configure_traktor()
                    if self.traktor.fresh:
                        self.traktor.start()  # vergleicht nur und fragt dann
                token = dialog.discogs.token()
                if token != self.finder.token:
                    if not discogs.save_token(token):
                        QMessageBox.warning(self, "Einstellungen", "Der Schlüssel für Discogs ließ sich nicht speichern.")
                    self.finder.set_token(token)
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
                 "und die Maus kurz stillhalten)"), (f"{ctrl} + F", "offene Liste filtern"),
                (f"{ctrl} + Umschalt + F", "in der ganzen Sammlung suchen"), (f"{ctrl} + D", "offenen Ordner oder Künstler merken (Herz)"),
                (f"{ctrl} + L", "zum Album des laufenden Titels"), ("Alt + ←", "zurück"), (f"{ctrl} + G / {ctrl} + R", "Ordner grün (fertig) oder rot (offen) markieren, nochmal: Markierung weg"), ("Buchstaben", "zum passenden Ordner/Titel springen"),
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
        # „split_side“ statt des früheren „split_main“: die Leiste ist ohne Ordnerbaum schmaler
        if not (fits and self.main.restoreState(_unb64(s.get("split_side")))):
            self.main.setSizes([190, 990])
        self.library.restore(s.get("tree_width"), s.get("mix_width"))
        if fits and self.table.horizontalHeader().restoreState(_unb64(s.get("header"))):
            for i in range(int(_number(s.get("column_count"), 16)), len(COLUMNS)):
                self.table.setColumnHidden(i, True)  # Spalten, die es beim Speichern noch nicht gab
            self.table.take_widths()
        if not s.get("bpm_shown"):  # Nutzerwunsch: einmal einblenden, danach gilt, was er einstellt
            self.table.show_bpm()
        self.left.setVisible(not (fits and s.get("side_hidden")))
        self.top.theme_btn.set_icon("moon" if self.dark else "sun")
        favorites = s.get("favorites")
        self.favorites = list(dict.fromkeys(f for f in favorites if isinstance(f, str) and f)) \
            if isinstance(favorites, list) else []
        self.lists.closed = bool(s.get("playlists_closed"))
        folders = s.get("artist_folders")
        self.link.artist_folders = dict(folders) if isinstance(folders, dict) else {}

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
            self.state.update(last_track=cur["path"], last_position=round(self.player.resume_position(), 2),
                              last_playing=self.player.is_playing())
        if self._mini_restore is None:  # im Mini-Player gilt weiter die Größe des großen Fensters
            self.state.update(geometry=_b64(self.saveGeometry()), split_side=_b64(self.main.saveState()),
                              tree_width=self.library.wanted, mix_width=self.library.plan_width, side_hidden=self.left.isHidden(), layout=LAYOUT)
        self.state.update(column_count=len(COLUMNS), bpm_shown=True)
        header, compact = self.table.horizontalHeader(), self.table.compact
        self.table.set_compact(False)  # gemerkt werden die Spalten, wie der Nutzer sie eingestellt hat
        if self._folder_sort:  # Playlist offen: die Sortierung der Ordner merken
            shown = header.sortIndicatorSection(), header.sortIndicatorOrder()
            header.blockSignals(True)
            header.setSortIndicator(*self._folder_sort)
            saved = header.saveState()
            header.setSortIndicator(*shown)
            header.blockSignals(False)
        else:
            saved = header.saveState()
        self.table.set_compact(compact)
        self.state.update(header=_b64(saved), favorites=self.favorites,
                          last_folder=self._folder or self.state.get("last_folder") or "",
                          theme="dark" if self.dark else "light", volume=self.volume.value(),
                          loop_mode=self.player.loop_mode)
        save_state(self.state)

    def closeEvent(self, event):
        self._persist()
        self._save_timer.stop()
        self.watch.stop()
        self.home.stop()
        self.library.album.stop()
        self.library.album.more.strip.stop()
        self.pictures.stop()
        self.portraits.stop()
        self.infos.close()
        self.styles.stop()
        self.collection.stop()
        self.dj.stop()
        self.checks.stop()
        if self.tidy:
            self.tidy.halt()
        self.padder.close()
        for view in self._tile_views():
            view.stop()
        self._album_want = None
        if self._loader:
            self._loader.cancelled = True
        self.hide()  # das Melden an gonic darf kurz dauern
        self.djsync.stop()
        self.inbox.stop()
        self.round.stop()
        self.traktor.stop()
        self.link.close()
        self.player.stop()
        self.player.leveler.close()
        self.finder.close()
        self.labels.stop()
        self.history.close()
        if self.tray:
            self.tray.hide()  # kein Geister-Icon
        event.accept()
        QApplication.quit()


@contextlib.contextmanager
def shown(dialog):
    """Dialog verwenden und danach wirklich löschen. Als Kind des Fensters bliebe er sonst mit allen Bildern bis zum
    Beenden im Speicher."""
    try:
        yield dialog
    finally:
        dialog.deleteLater()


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
