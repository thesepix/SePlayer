"""Seiten im Hauptbereich: Bibliothek (Ordnerbaum + Titelliste, oder Albumkopf + Titelliste), Gemerkt, Künstler und Suche."""
import os
from collections import Counter
import re

from PySide6.QtCore import QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPushButton, QScrollArea, QSizePolicy, QSplitter, QStackedWidget, QVBoxLayout, QWidget)

from seplayer import check
from seplayer import tags as taglib

from .albums import AlbumView, cover_files
from .checkview import CheckBar
from .collection import ArtistTile, Job
from .djview import DjHead
from .headside import ArtistPicture, MoreAlbums
from .home import Section
from .library import LetterBar
from .models import scan_folder
from .traktorpane import TraktorPane
from .widgets import CoverView, IconButton


LIST_MIN = 604  # so breit braucht die Titelliste ihre üblichen Spalten


class HeartButton(IconButton):
    def __init__(self, size=(34, 28), icon=19):
        super().__init__("heart", "Merken", size)
        self.icon_size, self.color = icon, "heart"

    def set_loved(self, loved, what=""):
        self.set_icon("heart_on" if loved else "heart", active=loved)
        self.set_tip(f"{what} nicht mehr merken" if loved else f"{what} merken")


def split_name(folder):
    """„[2001] Labor Days“ -> („Labor Days“, „2001“)"""
    m = re.match(r"[\[(](\d{4})[^\])]*[\])]\s*(?:-\s*)?(.+)", folder)
    return (m[2], m[1]) if m else (folder, "")


TEXT_WIDTH = 400    # so viel behalten Name und Knöpfe neben dem Cover mindestens


class TitleLabel(QLabel):
    """Immer eine Zeile: Lange Namen werden erst kleiner geschrieben, dann gekürzt. Ist es der Name des Künstlers, führt
    ein Klick darauf zu seiner Seite."""
    SIZES = (26, 23, 20, 18)
    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.linked, self._hover, self._wide = False, False, 0
        self.setMouseTracking(True)

    def set_link(self, on):
        self.linked = on
        self._point(False)

    def _point(self, hover):
        """Nur der Name selbst ist anklickbar, nicht der leere Platz daneben."""
        if hover != self._hover:
            self._hover = hover
            self.setCursor(Qt.PointingHandCursor if hover else Qt.ArrowCursor)
            self.update()

    def mouseMoveEvent(self, event):
        self._point(self.linked and event.position().x() <= self._wide)

    def leaveEvent(self, _event):
        self._point(False)

    def mousePressEvent(self, event):
        event.setAccepted(self.linked and event.button() == Qt.LeftButton and event.position().x() <= self._wide)

    def mouseReleaseEvent(self, event):
        if self.linked and event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()) \
                and event.position().x() <= self._wide:
            self.clicked.emit()

    def sizeHint(self):
        return QSize(10, 36)

    minimumSizeHint = sizeHint

    def paintEvent(self, _event):
        p, font = QPainter(self), QFont(self.font())
        for size in self.SIZES:
            font.setPixelSize(size)
            metrics = QFontMetrics(font)
            if metrics.horizontalAdvance(self.text()) <= self.width():
                break
        self._wide = min(metrics.horizontalAdvance(self.text()), self.width())
        font.setUnderline(self._hover)
        p.setFont(font)
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(self.rect(), Qt.AlignLeft | Qt.AlignVCenter, metrics.elidedText(self.text(), Qt.ElideRight, self.width()))


class AlbumHead(QFrame):
    """Über den Titeln eines Albums: großes Cover, Name, Künstler, Abspielen, Zufall, Herz und „Neu bewerten“.
    Der Kopf ist bei jedem Album gleich hoch, Name und Knöpfe stehen immer an derselben Stelle."""

    COVER, SMALL = 192, 96
    TOP, BOTTOM = 16, 14
    SMALL_HIGH = 176        # Höhe mit kleinem Cover
    _compact = False

    def __init__(self):
        super().__init__()
        self.setObjectName("pagehead")
        self._path, self._job = None, None
        self.cover = CoverView(margin=0)
        self.badge = QPushButton(self.cover)  # sagt gleich am Bild, ob es passt; Klick: Cover machen
        self.badge.setObjectName("coverbadge")
        self.badge.setCursor(Qt.PointingHandCursor)
        self.badge.setFocusPolicy(Qt.NoFocus)
        self.badge.hide()
        self.name = TitleLabel()
        self.name.setObjectName("albumtitle")
        self.name.setTextFormat(Qt.PlainText)
        self.artist = QPushButton()
        self.artist.setObjectName("artistlink")
        self.artist.setCursor(Qt.PointingHandCursor)
        self.artist.setMinimumWidth(10)
        self.name.clicked.connect(self.artist.click)
        self.info = QLabel()
        self.info.setObjectName("hint")
        self.info.setMinimumWidth(10)
        self.release = QLabel()   # Label, Katalognummer und genaues Datum, soweit sie in den Dateien stehen
        self.release.setObjectName("hint")
        self.release.setTextFormat(Qt.PlainText)
        self.release.setMinimumWidth(10)
        self.release.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.release.hide()
        self.styles = QLabel()    # was Discogs als Stil nennt
        self.styles.setObjectName("hint")
        self.styles.setTextFormat(Qt.PlainText)
        self.styles.setMinimumWidth(10)
        self.styles.setToolTip("Nur zur Information, deine eigenen Genres bleiben, wie sie sind")
        self.styles.hide()
        self.mine = QLabel()      # wie oft gehört, Durchschnitt der Sterne
        self.mine.setObjectName("hint")
        self.mine.setMinimumWidth(10)
        self.mine.hide()
        self.more, self.picture = MoreAlbums(), ArtistPicture(self)
        self.again = QPushButton("Neu bewerten")
        self.again.setObjectName("pill")
        self.again.setCursor(Qt.PointingHandCursor)
        self.again.setFocusPolicy(Qt.NoFocus)
        self.again.hide()
        self.online = QPushButton("Online vergleichen")
        self.online.setObjectName("pill")
        self.online.setCursor(Qt.PointingHandCursor)
        self.online.setFocusPolicy(Qt.NoFocus)
        self.play = IconButton("play", "Album abspielen", (46, 46), round_=True)
        self.set_compared(None)
        self.shuffle = IconButton("shuffle", "In zufälliger Reihenfolge abspielen", (42, 40))
        self.shuffle.icon_size = 24
        self.heart = HeartButton((42, 40), 26)
        self.folder = QPushButton("In der Bibliothek zeigen")
        self.folder.setObjectName("homelink")
        self.folder.setCursor(Qt.PointingHandCursor)
        self.buttons = buttons = QHBoxLayout()
        buttons.setSpacing(8)
        for w in (self.play, self.shuffle, self.heart):
            buttons.addWidget(w)
        buttons.addStretch(1)
        buttons.addWidget(self.folder)
        facts = QHBoxLayout()
        facts.setSpacing(12)
        facts.addWidget(self.info)
        facts.addWidget(self.again)
        facts.addWidget(self.online)
        facts.addStretch(1)
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(self.name)
        text.addWidget(self.artist, 0, Qt.AlignLeft)
        text.addLayout(facts)
        text.addWidget(self.release)
        text.addWidget(self.styles)
        text.addWidget(self.mine)
        text.addStretch(1)
        text.addLayout(buttons)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, self.TOP, 18, self.BOTTOM)
        lay.setSpacing(20)
        lay.addWidget(self.cover, 0, Qt.AlignTop)
        lay.addLayout(text, 1)
        lay.addWidget(self.more)
        self.picture.lower()
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.setMinimumWidth(280)   # in kleinen Fenstern drückt der Kopf sonst die Leiste links zusammen
        self.set_compact(False)

    def set_picture(self, image):
        self.picture.set_image(image)
        self.arrange()

    def set_more(self, artist, albums):
        self.more.set_albums(artist, albums, self._path)
        self.arrange()

    def arrange(self):
        """Verteilt den Platz rechts: zuerst das Künstlerbild, dann die weiteren Alben, beides nur, wenn genug übrig ist."""
        # Einzelne Titel eines Künstlers haben kein Cover: dann steht dort sein Bild und nicht noch einmal rechts
        instead = not self.cover.has_cover() and self.artist.text() == self.name.text().replace("&", "&&") and not self.picture.image.isNull()
        self.cover.set_instead(self.picture.image if instead else None)
        free = 0 if self._compact else self.width() - self.COVER - 2 * 18 - 20 - TEXT_WIDTH
        wide = self.picture.wanted(self.height())
        wide = min(wide, free) if free >= 190 and not instead else 0
        self.picture.setVisible(wide > 0)
        self.picture.setGeometry(self.width() - wide, 0, wide, self.height())
        self.more.fit(free - wide - 20)
        left, top, _right, bottom = self.layout().getContentsMargins()
        self.layout().setContentsMargins(left, top, max(18, wide), bottom)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()

    def set_compact(self, compact):
        side, self._compact = self.SMALL if compact else self.COVER, compact
        if self.badge.property("bad"):
            self.badge.setText("Passt nicht" if compact else "Cover passt nicht")
        self.cover.setFixedSize(side, side)
        self.setFixedHeight(self.SMALL_HIGH if compact else self.COVER + self.TOP + self.BOTTOM)
        self._place_badge()
        self.mine.setVisible(not compact and bool(self.mine.text()))
        self.styles.setVisible(not compact and len(self.styles.text()) > len("Laut Discogs: "))
        self.arrange()

    def _place_badge(self):
        self.badge.adjustSize()
        self.badge.move(6, self.cover.height() - self.badge.height() - 6)

    def set_cover_state(self, problem):
        """None: noch nicht geprüft, "": passt, sonst was nicht passt."""
        self.badge.setVisible(problem is not None)
        self.badge.setText(("Passt nicht" if self._compact else "Cover passt nicht") if problem else "✓")
        self.badge.setToolTip(f"{problem}\nKlick: Cover machen" if problem else
                              "Das Cover passt: Cover.jpg mit 500×500 liegt im Ordner und steckt in jeder Datei")
        self.badge.setProperty("bad", bool(problem))
        self.badge.style().unpolish(self.badge)
        self.badge.style().polish(self.badge)
        self._place_badge()

    def show_album(self, path):
        self._path = path
        self.set_cover_state(None)
        self.cover.set_cover(None)
        self.load_cover()

    def load_cover(self):
        """Liest im Hintergrund; Netzlaufwerke dürfen das Fenster nicht aufhalten."""
        self.stop()
        path = self._path

        def work(cancelled):
            deep = not scan_folder(path)   # bei einzelnen Titeln eines Künstlers zählt kein Cover aus seinen Alben
            for n, file in enumerate(cover_files(path, deep)):
                if cancelled():
                    return None
                if n >= 12:
                    break
                data = taglib.read_cover(file)
                if data:
                    return data
            return check.folder_picture(path)
        self._job = Job(work)
        self._job.signals.done.connect(self._on_cover)
        QThreadPool.globalInstance().start(self._job)

    def _on_cover(self, data):
        self.cover.set_cover(data)
        self.arrange()

    def stop(self):
        if self._job:
            self._job.cancelled = True
            self._job = None

    def set_styles(self, names):
        self.styles.setText("Laut Discogs: " + ", ".join(names[:6]))
        self.styles.setVisible(bool(names) and not self._compact)

    def set_mine(self, text):
        self.mine.setText(text)
        self.mine.setVisible(bool(text) and not self._compact)

    def set_again(self, possible, running):
        self.again.setVisible(possible)
        self.again.setText("Wird neu bewertet" if running else "Neu bewerten")
        self.again.setToolTip("Klick: nicht mehr neu bewerten, die alten Sterne gelten wieder" if running else
                              "Noch einmal hören und bewerten, ohne die alten Sterne zu sehen")

    def set_compared(self, seen, single=False):
        """`seen`: (Tag, Quelle) aus seplayer.compared; None: noch nicht verglichen. `single`: lauter Einzeltitel."""
        self.play.setToolTip("Alle abspielen" if single else "Album abspielen")
        day, source = seen or ("", "")
        when = f" am {day[8:]}.{day[5:7]}.{day[:4]}" if day else ""
        if single:
            text, tip, seen, source = "Online nachschlagen", "Sucht zu jedem Titel, auf welcher Platte er erschienen ist", None, ""
        elif not seen:
            text, tip = "Online vergleichen", "Zeigt, was bei MusicBrainz über das Album steht und in deinen Dateien fehlt"
        elif not source:
            text, tip = "Online nicht gefunden", f"Gesucht{when}\nKlick: noch einmal suchen"
        elif day:
            text, tip = "✓ Online verglichen", f"Verglichen{when}, gefunden bei {source}\nKlick: noch einmal vergleichen"
        else:
            text, tip = "✓ Online verglichen", "Die Kennung von MusicBrainz steht in den Dateien\nKlick: noch einmal vergleichen"
        self.online.setText(text)
        self.online.setToolTip(tip)
        self.online.setProperty("state", "done" if source else "none" if seen else "")
        self.online.style().unpolish(self.online)
        self.online.style().polish(self.online)

    def set_release(self, text):
        self.release.setText(text)
        self.release.setVisible(bool(text))

    def set_text(self, artist, linked, tracks, length, part=""):
        """`part`: Name des CD-Ordners, wenn nur diese CD offen ist."""
        name, year = split_name(os.path.basename(self._path))
        self.name.setText(name)
        same = name == artist   # Ordner des Künstlers: sein Name steht nur einmal da
        self.name.setToolTip("Zur Künstlerseite" if same and linked else name)
        self.name.set_link(same and linked)
        self.artist.setText(artist.replace("&", "&&"))
        self.artist.setVisible(bool(artist) and not same)
        self.artist.setEnabled(linked)
        self.arrange()
        self.info.setText("  ·  ".join(x for x in (year, part, f"{tracks} Titel" if tracks else "", length) if x))


def release_text(tracks):
    """„Warp  ·  WARPCD123  ·  erschienen am 17.10.2005“ aus den Tags; nur, was bei den meisten Titeln gleich ist."""
    def common(key):
        value, count = Counter(str(t.get(key) or "").strip() for t in tracks).most_common(1)[0]
        return value if count * 2 > len(tracks) else ""
    if not tracks:
        return ""
    day = re.fullmatch(r"(\d{4})-(\d\d)(?:-(\d\d))?", common("date")[:10])
    when = "" if not day else f"erschienen am {day[3]}.{day[2]}.{day[1]}" if day[3] else f"erschienen {day[2]}/{day[1]}"
    return "  ·  ".join(filter(None, (common("label"), common("catalog"), when)))


class HeadLabel(QLabel):
    """Name über der Titelliste; bei einem Künstler führt ein Klick auf seine Seite."""
    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.linked = False
        self.setObjectName("homehead")
        self.setTextFormat(Qt.PlainText)
        self.setMinimumWidth(10)
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)

    def set_link(self, on):
        if on != self.linked:
            self.linked = on
            self.setProperty("link", on)
            self.style().unpolish(self)
            self.style().polish(self)
            self.setCursor(Qt.PointingHandCursor if on else Qt.ArrowCursor)
            self.setToolTip("Zur Künstlerseite: seine Alben und was dir fehlt" if on else "")

    def mousePressEvent(self, event):
        event.setAccepted(self.linked and event.button() == Qt.LeftButton)

    def mouseReleaseEvent(self, event):
        if self.linked and event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()


class LibraryPage(QWidget):
    """Links der Baum mit A–Z, rechts die Titel; darüber Herz des Ordners und das Filterfeld, bei
    einem Album der große Albumkopf. Die Albumseite ist dasselbe ohne Baum, damit Sterne, Menü und Bearbeiten
    überall gleich gehen."""

    def __init__(self, tree, table, plan):
        super().__init__()
        self.table, self.plan = table, plan
        self.letters = LetterBar()
        self.folders = QWidget()
        self.folders.setObjectName("side")
        fl = QHBoxLayout(self.folders)
        fl.setContentsMargins(0, 6, 2, 6)
        fl.setSpacing(0)
        fl.addWidget(tree, 1)
        fl.addWidget(self.letters)
        self.folders.setMinimumWidth(170)

        self.album = AlbumHead()
        self.album.hide()
        self.dj = DjHead()
        self.dj.hide()
        head = self.head = QFrame()
        head.setObjectName("pagehead")
        head.setFixedHeight(38)
        hl = self.head_row = QHBoxLayout(head)
        hl.setContentsMargins(8, 0, 10, 0)
        self.heart = HeartButton()
        self.title = HeadLabel()
        self.filter = QLineEdit(placeholderText="Diese Liste filtern")
        self.filter.setClearButtonEnabled(True)
        self.filter.setToolTip("Zeigt nur passende Titel dieser Liste (Strg+F)")
        self.filter.setAccessibleName("Diese Liste filtern")
        self.filter.setFixedHeight(26)
        self.filter.setMinimumWidth(90)
        self.filter.setMaximumWidth(230)
        hl.addWidget(self.heart)
        hl.addWidget(self.title)
        hl.addStretch(3)
        hl.addWidget(self.filter, 2)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rl.addWidget(self.album)
        rl.addWidget(self.dj)
        rl.addWidget(head)
        self.check = CheckBar()
        self.beside = QFrame()   # Filterfeld neben den Hinweisen, solange der große Albumkopf da ist
        self.beside.setObjectName("checkbar")
        self.beside_row = QHBoxLayout(self.beside)
        self.beside_row.setContentsMargins(6, 0, 14, 0)
        self.beside_row.addStretch(1)
        self.beside.setMinimumWidth(210)
        self.beside.hide()
        below = QHBoxLayout()
        below.setSpacing(0)
        below.addWidget(self.check, 1)
        below.addWidget(self.beside)
        rl.addLayout(below)
        self.traktor = TraktorPane()   # nur auf der DJ-Seite
        self.traktor.hide()
        self._traktor_on = False
        middle = QHBoxLayout()
        middle.setSpacing(0)
        middle.addWidget(self.traktor)
        middle.addWidget(table, 1)
        rl.addLayout(middle, 1)

        self.split = QSplitter(Qt.Horizontal)
        self.split.setHandleWidth(1)
        self.split.setChildrenCollapsible(False)
        self.split.addWidget(self.folders)
        self.deck, self._list = QStackedWidget(), right   # Titelliste oder Künstlerseite
        self.deck.addWidget(right)
        self.split.addWidget(self.deck)
        self.split.addWidget(plan)
        plan.hide()
        self.split.setStretchFactor(1, 1)
        self.plan_width = 310
        self.wanted = 300  # Breite des Baums, wenn genug Platz ist
        self.split.setSizes([self.wanted, 650, 0])
        self.split.splitterMoved.connect(self._moved)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.split)

    def show_artist(self, page):
        """Künstlerseite neben dem Baum statt der Titelliste, None: wieder die Liste."""
        if page and self.deck.indexOf(page) < 0:
            self.deck.addWidget(page)
        self.deck.setCurrentWidget(page or self._list)

    @property
    def shown_artist(self):
        page = self.deck.currentWidget()
        return page if page is not self._list else None

    def _moved(self, *_):
        tree, _list, plan = self.split.sizes()
        if not self.folders.isHidden():
            self.wanted = tree
        if not self.plan.isHidden():
            self.plan_width = plan
        self._fit_head()

    def show_plan(self, on):
        self.plan.setVisible(on)
        self.table.set_compact(on)
        self._fit_traktor()
        self._share()

    def set_mode(self, album, tree, dj=False):
        """Neben dem Baum bleibt der Kopf erst einmal, wie er ist: `set_head` folgt, sobald die Titel da sind."""
        self.dj.setVisible(dj)
        self._fit_traktor()
        self.folders.setVisible(tree)
        self.set_head(album or tree and self._wants_head)
        self._share()

    def show_traktor(self, on):
        self._traktor_on = on
        self._fit_traktor()

    def _fit_traktor(self):
        """In schmalen Fenstern bleibt der Platz für die Titel."""
        room = self.width() - (0 if self.plan.isHidden() else self.plan_width)
        self.traktor.setVisible(self._traktor_on and not self.dj.isHidden() and room >= 520)

    def set_head(self, album):
        """Großer Albumkopf statt der schmalen Zeile; neben dem Baum wandert das Filterfeld mit hinein."""
        self._wants_head, tree = album, not self.folders.isHidden()
        if tree and self.isVisible() and (self._right() < 400 or self.height() < 330):
            album = False  # winziges Fenster: lieber Titel zeigen
        self.album.setVisible(album)
        self.head.setVisible(not album)
        self.album.folder.setVisible(not tree)
        home = self.head if not (album and tree) else self.album if self._right() < 760 else self.beside
        self.beside.setVisible(home is self.beside)
        if self.filter.parentWidget() is not home:
            if home is self.beside:
                self.beside_row.addWidget(self.filter)
            elif home is self.album:
                self.album.buttons.addWidget(self.filter, 2)
            else:
                self.head_row.addWidget(self.filter, 2)
            self.filter.show()

    _wants_head = False

    def _right(self):
        return self.width() - (0 if self.folders.isHidden() else self.split.sizes()[0])

    def _fit_head(self):
        """Kleines Cover, wo wenig Platz ist."""
        self.album.set_compact(self.height() < 460 or self._right() < 620)
        self.set_head(self._wants_head)

    def restore(self, width, plan=None):
        self.plan_width = plan if isinstance(plan, int) and 200 < plan < 2000 else self.plan_width
        self.wanted = width if isinstance(width, int) and 100 < width < 2000 else self.wanted
        self._share()

    def _share(self):
        """In schmalen Fenstern gibt zuerst der Baum Platz ab, nicht die Titelliste."""
        if not self.folders.isHidden():
            total = self.width() - self.split.handleWidth()
            tree = max(self.folders.minimumWidth(), min(self.wanted, total - LIST_MIN))
            self.split.setSizes([tree, total - tree, 0])
        elif not self.plan.isHidden():
            total = self.width() - self.split.handleWidth()
            plan = max(self.plan.minimumWidth(), min(self.plan_width, round(total * 0.45)))
            self.split.setSizes([0, total - plan, plan])
        self._fit_head()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._share()
        self._fit_traktor()

    def take_focus(self):
        (self.shown_artist or self.table).take_focus()


class SavedPage(QWidget):
    """„Gemerkt“: alles mit Herz. Ordner, die weder Album noch Künstler sind, haben nur dann einen Reiter,
    wenn es welche gibt."""

    TABS = (("artists", "Künstler"), ("albums", "Alben"), ("folders", "Ordner"))
    tab_changed = Signal(str)

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QFrame()
        head.setObjectName("pagehead")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(18, 14, 18, 6)
        title = QLabel("Gemerkt")
        title.setObjectName("pagetitle")
        hl.addWidget(title)
        hl.addSpacing(14)
        self.views, self.buttons, self.stack, group = {}, {}, QStackedWidget(), QButtonGroup(self)
        for key, text in self.TABS:
            b = QPushButton(text)
            b.setObjectName("tab")
            b.setCheckable(True)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, key=key: self.show_tab(key))
            group.addButton(b)
            hl.addWidget(b)
            view = AlbumView()
            view.setAccessibleName(f"Gemerkt: {text}")
            self.stack.addWidget(view)
            self.views[key], self.buttons[key] = view, b
        hl.addStretch(1)
        lay.addWidget(head)
        lay.addWidget(self.stack, 1)
        self.views["artists"].set_hint("Noch keine Künstler gemerkt. Suche einen Künstler und klicke auf das Herz.")
        self.views["albums"].set_hint("Noch keine Alben gemerkt. Klicke auf das Herz eines Covers.")
        self.tab = "albums"
        self.show_tab("albums")

    def show_tab(self, key):
        key = key if key in self.views else "albums"
        changed, self.tab = key != self.tab, key
        self.buttons[key].setChecked(True)
        self.stack.setCurrentWidget(self.views[key])
        if changed:
            self.tab_changed.emit(key)

    def set_items(self, artists, albums, folders):
        for key, items in (("artists", artists), ("albums", albums), ("folders", folders)):
            self.views[key].set_albums(items)
            text = dict(self.TABS)[key]
            self.buttons[key].setText(f"{text} ({len(items)})" if items else text)
        self.buttons["folders"].setVisible(bool(folders))
        if self.tab == "folders" and not folders:
            self.show_tab("albums")

    def take_focus(self):
        self.views[self.tab].take_focus()


class _Titles(QListWidget):
    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and self.currentItem():   # selbst behandelt: macOS will sonst umbenennen
            self.itemActivated.emit(self.currentItem())
        else:
            super().keyPressEvent(event)


class SearchPage(QScrollArea):
    """Treffer beim Tippen, getrennt nach Künstlern, Alben und Titeln."""

    open_track = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("home")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("home")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 16, 0, 16)
        lay.setSpacing(12)
        self.hint = QLabel()
        self.hint.setObjectName("hint")
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setMinimumHeight(120)
        self.artists, self.albums = Section("Künstler", "Gefundene Künstler"), Section("Alben", "Gefundene Alben")
        self.titles_head = QLabel("Titel")
        self.titles_head.setObjectName("homehead")
        self.titles_head.setContentsMargins(18, 0, 0, 0)
        self.titles = _Titles()
        self.titles.setObjectName("titles")
        self.titles.setAccessibleName("Gefundene Titel")
        self.titles.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.titles.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.titles.setTextElideMode(Qt.ElideRight)
        self.titles.itemActivated.connect(lambda item: self.open_track.emit(item.data(Qt.UserRole)))
        for w in (self.hint, self.artists, self.albums, self.titles_head, self.titles):
            lay.addWidget(w)
        lay.addStretch(1)
        self.setWidget(body)
        self.show_results("", ([], [], []), True)

    def show_results(self, text, found, ready):
        artists, albums, files = found
        for section, items in ((self.artists, artists), (self.albums, albums)):
            section.show_albums(items, "")
            section.setVisible(bool(items))
        self.titles.clear()
        for path in files:
            folder = os.path.dirname(path)
            where = " / ".join((os.path.basename(os.path.dirname(folder)), os.path.basename(folder)))
            item = QListWidgetItem(f"{os.path.splitext(os.path.basename(path))[0]}      ·  {where}")
            item.setData(Qt.UserRole, path)
            item.setToolTip(f"{path}\nDoppelklick spielt den Titel in seinem Album")
            self.titles.addItem(item)
        if files:
            self.titles.setFixedHeight(self.titles.sizeHintForRow(0) * len(files) + 8)
        self.titles_head.setVisible(bool(files))
        self.titles.setVisible(bool(files))
        self.hint.setText("Die Sammlung wird noch eingelesen …" if not ready else
                          "Tippe oben einen Künstler, ein Album oder einen Titel." if not text.strip() else
                          f"Nichts gefunden zu „{text.strip()}“")
        self.hint.setVisible(not (artists or albums or files))
        self.verticalScrollBar().setValue(0)

    def rows(self):
        return [self.artists.row, self.albums.row]

    def take_focus(self):
        for w in (*self.rows(), self.titles):
            if w.count():
                w.setFocus()
                w.setCurrentItem(w.item(0))
                return


def folder_tile(path):
    """Gemerkter Ordner, der weder Album noch Künstler ist."""
    return ArtistTile(path, os.path.basename(path.rstrip("\\/")) or path, "Ordner", 0, path)
