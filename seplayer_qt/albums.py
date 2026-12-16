"""Ansicht „Lieblingsalben“: Cover als Kacheln. Der Knopf auf dem Cover spielt das Album, ohne die Ansicht
zu verlassen; Doppelklick oder Enter öffnet und spielt es."""
import os

from PySide6.QtCore import QObject, QRect, QRectF, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem, QStyledItemDelegate

from seplayer import tags as taglib

from . import theme
from .library import same_path
from .models import scan_folder

COVER, PAD, TEXT_H = 152, 12, 42
BUTTON = 40
ALBUM = Qt.UserRole + 1


class _Signals(QObject):
    loaded = Signal(str, QImage)


class _Covers(QRunnable):
    """Liest die Cover nacheinander im Hintergrund (aus der ersten Datei, die eines hat)."""

    def __init__(self, paths, size):
        super().__init__()
        self.setAutoDelete(False)
        self.paths, self.size, self.cancelled = paths, size, False
        self.signals = _Signals()

    def run(self):
        for path in self.paths:
            image = QImage()
            for file in scan_folder(path)[:3]:
                if self.cancelled:
                    return
                data = taglib.read_cover(file)
                if data and image.loadFromData(data):
                    image = image.scaled(self.size, self.size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    break
            self.signals.loaded.emit(path, image)


def button_rect(rect):
    """Platz des Wiedergabe-Knopfs in einer Kachel: unten rechts auf dem Cover."""
    end = PAD + COVER - BUTTON - 7
    return QRectF(rect.x() + end, rect.y() + end, BUTTON, BUTTON)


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
        image = view.covers.get(album.path)
        if not album.path:
            p.setOpacity(0.45)
        if image is None or image.isNull():
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color("hover" if not selected else "line"))
            p.drawRoundedRect(box, 5, 5)
            theme.draw_icon(p, "note", QRectF(box.center().x() - 22, box.center().y() - 22, 44, 44), theme.colors["off"])
        else:
            w, h = image.width() * COVER / max(image.width(), image.height()), \
                image.height() * COVER / max(image.width(), image.height())
            target = QRectF(box.x() + (COVER - w) / 2, box.y() + (COVER - h) / 2, w, h)
            clip = QPainterPath()
            clip.addRoundedRect(target, 5, 5)
            p.setClipPath(clip)
            p.drawImage(target, image)
            p.setClipping(False)
        current = bool(album.path) and album.path == view.playing_path
        if album.path:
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
    play = Signal(object)       # gonic.Album: öffnen und spielen
    play_here = Signal(object)  # Knopf auf dem Cover: spielen/pausieren, Ansicht bleibt
    focus_tree = Signal()
    toggle_play = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.covers, self.hover, self._job, self._words, self._hint = {}, -1, None, [], ""
        self.playing_path, self.playing = None, False  # Ordner des laufenden Titels
        self.on_button, self._pressed = -1, -1         # Zeile, deren Knopf unter der Maus/gedrückt ist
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
        self.itemDoubleClicked.connect(lambda item: self.play.emit(item.data(ALBUM)))

    def set_albums(self, albums):
        if [self.item(i).data(ALBUM) for i in range(self.count())] == albums:
            return
        current = self.current()
        scroll = self.verticalScrollBar().value()
        self.clear()
        self.hover = self.on_button = self._pressed = -1
        for album in albums:
            item = QListWidgetItem()
            item.setData(ALBUM, album)
            item.setData(Qt.AccessibleTextRole, f"{album.name}, {album.artist}")
            tip = " – ".join(x for x in (album.artist, album.name) if x) + (f" ({album.year})" if album.year else "")
            item.setToolTip(tip if album.path else tip + "\nLiegt nicht auf diesem Rechner")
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
        missing = [p for p in paths if p and p not in self.covers]
        self.stop()
        if missing:
            self._job = _Covers(missing, round(COVER * self.devicePixelRatioF()))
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
                    self.play.emit(self.current())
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
        if index.isValid() and index.data(ALBUM).path and button_rect(self.visualRect(index)).contains(pos):
            return index.row()
        return -1

    def mousePressEvent(self, event):
        self._pressed = self._button_at(event.position()) if event.button() == Qt.LeftButton else -1
        if self._pressed < 0:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        pressed, self._pressed = self._pressed, -1
        if pressed < 0:
            super().mouseReleaseEvent(event)
        elif self._button_at(event.position()) == pressed:
            self.play_here.emit(self.item(pressed).data(ALBUM))

    def mouseDoubleClickEvent(self, event):
        if self._button_at(event.position()) < 0:  # auf dem Knopf gilt schon der erste Klick
            super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event):
        if self._pressed < 0:
            super().mouseMoveEvent(event)
        on = self._button_at(event.position())
        if on != self.on_button:
            self.on_button = on
            self.viewport().setCursor(Qt.PointingHandCursor if on >= 0 else Qt.ArrowCursor)
            self.viewport().update()
        self._set_hover(self.indexAt(event.position().toPoint()).row())

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.on_button = -1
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
