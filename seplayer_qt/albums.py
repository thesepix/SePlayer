"""Cover als Kacheln für Alben und Künstler. Ein Klick (oder Enter) öffnet die Seite dazu, der Knopf auf dem
Cover spielt das Album, ohne die Ansicht zu verlassen. Künstler sind rund. Das Herz oben rechts merkt Album oder
Künstler; leer erscheint es nur unter der Maus."""
import os

from PySide6.QtCore import QObject, QRect, QRectF, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem, QStyledItemDelegate

from seplayer import check
from seplayer import tags as taglib

from . import theme
from .collection import ArtistTile, LostTile
from .jobs import send
from .library import same_path, subfolders
from .models import scan_folder

COVER, PAD, TEXT_H = 152, 12, 42
BUTTON = 40
HEART = 32
EDGE = 10     # Rand der Ansicht, siehe #albums in theme.py
ALBUM = Qt.UserRole + 1


class _Signals(QObject):
    loaded = Signal(str, QImage)


def cover_files(path, deep=True):
    """Dateien, in denen das Cover stecken kann; bei CD1/CD2 und Künstlern in den Ordnern darunter."""
    level = [path]
    for _ in range(3 if deep else 1):
        for folder in level[:6]:
            files = scan_folder(folder)[:3]
            if files:
                yield from files
        level = [d for folder in level[:3] for d in subfolders(folder)]


def trim(covers, shown, most=400):
    """Nach vielen besuchten Alben nur die gezeigten Cover behalten, sonst wächst der Speicher den ganzen Tag."""
    if len(covers) > most:
        keep = set(shown)
        for path in [p for p in covers if p not in keep]:
            del covers[path]


class _Covers(QRunnable):
    """Liest die Cover nacheinander im Hintergrund (aus der ersten Datei, die eines hat)."""

    def __init__(self, paths, size, flat=()):
        """`flat`: hier zählen nur die Titel im Ordner selbst."""
        super().__init__()
        self.flat = flat
        self.setAutoDelete(False)
        self.paths, self.size, self.cancelled = paths, size, False
        self.signals = _Signals()

    def run(self):
        for path in self.paths:
            image = QImage()
            for n, file in enumerate(cover_files(path, path not in self.flat)):
                if self.cancelled:
                    return
                if n >= 12:
                    break
                data = taglib.read_cover(file)
                if data and image.loadFromData(data):
                    image = image.scaled(self.size, self.size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    break
            if image.isNull():
                data = check.folder_picture(path)
                if data and image.loadFromData(data):
                    image = image.scaled(self.size, self.size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            send(self.signals, "loaded", path, image)


def button_rect(rect):
    """Platz des Wiedergabe-Knopfs in einer Kachel: unten rechts auf dem Cover."""
    end = PAD + COVER - BUTTON - 7
    return QRectF(rect.x() + end, rect.y() + end, BUTTON, BUTTON)


def heart_rect(rect):
    return QRectF(rect.x() + PAD + COVER - HEART - 7, rect.y() + PAD + 7, HEART, HEART)


class _Delegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(COVER + 2 * PAD, COVER + TEXT_H + 2 * PAD)

    def paint(self, p, option, index):
        view, album = self.parent(), index.data(ALBUM)
        r = option.rect
        box = QRectF(r.x() + PAD, r.y() + PAD, COVER, COVER)
        p.save()
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        selected = view.selectionModel().isSelected(index)
        if selected or view.hover == index.row():
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color(("sel" if view.hasFocus() else "sel_idle") if selected else "hover"))
            p.drawRoundedRect(QRectF(r).adjusted(3, 3, -3, -3), 7, 7)
        lost = isinstance(album, LostTile)
        image = view.pictures.get(album.path) or view.covers.get(album.id if lost else album.path)
        if not album.path and not lost:
            p.setOpacity(0.45)
        artist = isinstance(album, ArtistTile)
        if image is None or image.isNull():
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color("hover" if not selected else "line"))
            p.drawRoundedRect(box, *((COVER / 2,) * 2 if artist else (5, 5)))
            theme.draw_icon(p, "note", QRectF(box.center().x() - 22, box.center().y() - 22, 44, 44), theme.colors["off"])
        else:
            w, h = image.width() * COVER / max(image.width(), image.height()), \
                image.height() * COVER / max(image.width(), image.height())
            target = QRectF(box.x() + (COVER - w) / 2, box.y() + (COVER - h) / 2, w, h)
            clip = QPainterPath()
            if artist:
                side = min(target.width(), target.height())
                clip.addEllipse(QRectF(target.center().x() - side / 2, target.center().y() - side / 2, side, side))
            else:
                clip.addRoundedRect(target, 5, 5)
            p.setClipPath(clip)
            p.drawImage(target, image)
            p.setClipping(False)
        current = bool(album.path) and album.path == view.playing_path
        loved = view.is_loved(album)
        if view.can_love(album) and (loved or view.hover == index.row()):
            heart, on = heart_rect(r), view.on_heart == index.row()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 200 if on else 150))
            p.drawEllipse(heart)
            s = 20 if on else 18
            theme.draw_icon(p, "win_close" if lost else "heart_on" if loved else "heart",
                            QRectF(heart.center().x() - s / 2, heart.center().y() - s / 2 + 0.5, s, s),
                            "#ff5c7a" if loved else "#ffffff")
        if album.path and not artist:
            button, on = button_rect(r), view.on_button == index.row()
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color("acc") if on or current else QColor(0, 0, 0, 150))
            p.drawEllipse(button)
            inner = QRectF(button.center().x() - 11, button.center().y() - 11, 22, 22)
            theme.draw_icon(p, "pause" if current and view.playing else "play", inner, "#ffffff")
        line = QRect(r.x() + PAD, r.y() + PAD + COVER + 6, COVER, 19)
        bold = QFont(p.font())
        bold.setBold(True)
        for text, font, color in ((album.name, bold, "acc_sel" if current and selected else "acc" if current else "fg"), (album.artist, p.font(), "dim")):
            p.setFont(font)
            p.setPen(theme.color(color))
            p.drawText(line, Qt.AlignLeft | Qt.AlignVCenter, p.fontMetrics().elidedText(text, Qt.ElideRight, COVER))
            line.translate(0, 18)
        p.restore()


class AlbumView(QListWidget):
    opened = Signal(object)     # Kachel angeklickt
    play_here = Signal(object)  # Knopf auf dem Cover: spielen/pausieren, Ansicht bleibt
    love = Signal(object)       # Herz auf dem Cover
    menu = Signal(object, object)  # Rechtsklick: Kachel, Bildschirmposition
    focus_tree = Signal()
    toggle_play = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.covers, self.hover, self._job, self._words, self._hint = {}, -1, None, [], ""
        self.pictures, self.flat = {}, ()              # {Ordner: Bild statt des Covers}, Ordner ohne ihre Unterordner
        self.playing_path, self.playing = None, False  # Ordner des laufenden Titels
        self.on_button, self._pressed = -1, -1         # Zeile, deren Knopf unter der Maus/gedrückt ist
        self.on_heart, self._heart_pressed = -1, -1    # dasselbe für das Herz
        self.loved = lambda path: False                # setzt das Fenster
        self.setObjectName("albums")
        self.setItemDelegate(_Delegate(self))
        self.setViewMode(QListWidget.IconMode)
        self.setResizeMode(QListWidget.Adjust)
        self.setMovement(QListWidget.Static)
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QListWidget.NoFrame)
        self.setMouseTracking(True)
        self.setAccessibleName("Lieblingsalben")
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._ask_menu)

    def _ask_menu(self, pos):
        album = self.album_at(pos)
        if album:
            self.menu.emit(album, self.viewport().mapToGlobal(pos))

    @staticmethod
    def can_love(album):
        return bool(album.path or album.id)

    def is_loved(self, album):
        """Ohne Ordner auf diesem Rechner steht es nur hier, weil der Server ein Herz dafür kennt."""
        return bool(self.loved(album.path)) if album.path else True

    def set_albums(self, albums):
        if [self.item(i).data(ALBUM) for i in range(self.count())] == albums:
            return
        current = self.current()
        scroll = self.verticalScrollBar().value()
        self.clear()
        self.hover = self.on_button = self._pressed = self.on_heart = self._heart_pressed = -1
        for album in albums:
            item = QListWidgetItem()
            item.setData(ALBUM, album)
            item.setData(Qt.AccessibleTextRole, f"{album.name}, {album.artist}")
            tip = " – ".join(x for x in (album.artist, album.name) if x) + (f" ({album.year})" if album.year else "")
            item.setToolTip(f"{album.name}\nKlick: ansehen, bei Bandcamp suchen, ausblenden" if isinstance(album, LostTile) else
                            tip if album.path else tip + "\nLiegt nicht auf diesem Rechner")
            self.addItem(item)
            if current and album.id == current.id:
                self.setCurrentItem(item)
        self.set_filter(" ".join(self._words))
        self.verticalScrollBar().setValue(scroll)
        self.load_covers()

    def load_covers(self):
        """Nur solange die Ansicht sichtbar ist; schon gelesene bleiben im Speicher."""
        if not self.isVisible():
            return
        paths = [self.item(i).data(ALBUM).path for i in range(self.count())]
        trim(self.covers, paths)
        missing = [p for p in paths if p and p not in self.covers]
        self.stop()
        if missing:
            self._job = _Covers(missing, round(COVER * self.devicePixelRatioF()), self.flat)
            self._job.signals.loaded.connect(self._on_cover)
            QThreadPool.globalInstance().start(self._job)

    def _on_cover(self, path, image):
        self.covers[path] = image
        self.viewport().update()

    def forget_covers(self):
        self.covers.clear()
        self.load_covers()

    def stop(self):
        if self._job:
            self._job.cancelled = True
            self._job = None

    def current(self):
        item = self.currentItem()
        return item.data(ALBUM) if item and not item.isHidden() else None

    def album_at(self, pos):
        item = self.itemAt(pos)
        return item.data(ALBUM) if item else None

    def set_filter(self, text):
        self._words = (text or "").casefold().split()
        for i in range(self.count()):
            a = self.item(i).data(ALBUM)
            hay = f"{a.name} {a.artist} {a.year} {os.path.basename(a.path or '')}".casefold()
            self.item(i).setHidden(not all(w in hay for w in self._words))

    def visible_count(self):
        return sum(not self.item(i).isHidden() for i in range(self.count()))

    def take_focus(self):
        self.setFocus()
        if self.current() is None:
            item = next((self.item(i) for i in range(self.count()) if not self.item(i).isHidden()), None)
            if item:
                self.setCurrentItem(item)

    def set_hint(self, text):
        self._hint = text
        self.viewport().update()

    # ---------- Ereignisse ----------
    def showEvent(self, event):
        super().showEvent(event)
        self.load_covers()

    def keyPressEvent(self, event):
        key = event.key()
        if event.modifiers() & ~Qt.KeypadModifier == Qt.NoModifier:
            if key in (Qt.Key_Return, Qt.Key_Enter):
                if self.current():
                    self.opened.emit(self.current())
                return
            if key == Qt.Key_Space:
                self.toggle_play.emit()
                return
            if key == Qt.Key_Backspace or (key == Qt.Key_Left and self.currentRow() <= 0):
                self.focus_tree.emit()
                return
        super().keyPressEvent(event)

    def focusNextPrevChild(self, _next):
        self.focus_tree.emit()
        return True

    def set_playing(self, path, playing):
        """`path`: Ordner des laufenden Titels."""
        path = next((a.path for a in (self.item(i).data(ALBUM) for i in range(self.count()))
                     if a.path and path and same_path(a.path, path)), None)
        if (path, playing) != (self.playing_path, self.playing):
            self.playing_path, self.playing = path, playing
            self.viewport().update()

    def _button_at(self, pos):
        index = self.indexAt(pos.toPoint())
        if index.isValid() and index.data(ALBUM).path and not isinstance(index.data(ALBUM), ArtistTile) \
                and button_rect(self.visualRect(index)).contains(pos):
            return index.row()
        return -1

    def _heart_at(self, pos):
        index = self.indexAt(pos.toPoint())
        if index.isValid() and self.can_love(index.data(ALBUM)) and heart_rect(self.visualRect(index)).contains(pos):
            return index.row()
        return -1

    def mousePressEvent(self, event):
        left = event.button() == Qt.LeftButton
        self._pressed = self._button_at(event.position()) if left else -1
        self._heart_pressed = self._heart_at(event.position()) if left else -1
        self._tile_pressed = self.indexAt(event.position().toPoint()).row() if left else -1
        if self._pressed < 0 and self._heart_pressed < 0:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        pressed, self._pressed = self._pressed, -1
        heart, self._heart_pressed = self._heart_pressed, -1
        tile, self._tile_pressed = getattr(self, "_tile_pressed", -1), -1
        if heart >= 0:
            if self._heart_at(event.position()) == heart:
                self.love.emit(self.item(heart).data(ALBUM))
        elif pressed >= 0:
            if self._button_at(event.position()) == pressed:
                self.play_here.emit(self.item(pressed).data(ALBUM))
        else:
            super().mouseReleaseEvent(event)
            if tile >= 0 and tile == self.indexAt(event.position().toPoint()).row():
                self.opened.emit(self.item(tile).data(ALBUM))

    def mouseDoubleClickEvent(self, event):
        """Der erste Klick hat schon alles getan."""

    def mouseMoveEvent(self, event):
        if self._pressed < 0:
            super().mouseMoveEvent(event)
        on, heart = self._button_at(event.position()), self._heart_at(event.position())
        index = self.indexAt(event.position().toPoint())
        self.viewport().setCursor(Qt.PointingHandCursor if index.isValid() else Qt.ArrowCursor)
        if (on, heart) != (self.on_button, self.on_heart):
            self.on_button, self.on_heart = on, heart
            self.viewport().update()
        self._set_hover(index.row())

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.on_button = self.on_heart = -1
        self._set_hover(-1)

    def _set_hover(self, row):
        if row != self.hover:
            self.hover = row
            self.viewport().update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._hint and not self.visible_count():
            p = QPainter(self.viewport())
            p.setPen(theme.color("dim"))
            p.drawText(QRectF(self.viewport().rect()).adjusted(40, 0, -40, 0), Qt.AlignCenter | Qt.TextWordWrap,
                       self._hint)


class Grid(AlbumView):
    """Kacheln in voller Höhe auf einer Seite, die selbst rollt."""

    def __init__(self, name):
        super().__init__()
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setAccessibleName(name)
        self.fit()

    def fit(self):
        columns = max(1, (self.viewport().width() - 2 * EDGE) // (COVER + 2 * PAD))
        self.setFixedHeight(-(-self.count() // columns) * (COVER + TEXT_H + 2 * PAD) + 2 * EDGE)

    def set_albums(self, albums):
        super().set_albums(albums)
        self.fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def wheelEvent(self, event):
        event.ignore()


class LostGrid(Grid):
    """Platten, die hier fehlen. Ihre Cover kommen von außen, das Kreuz oben rechts heißt „Will ich nicht“."""

    def load_covers(self):
        pass

    def is_loved(self, album):
        return False
