"""Ansicht „Lieblingsalben“: Cover als Kacheln, Doppelklick oder Enter spielt das Album."""
import os

from PySide6.QtCore import QObject, QRect, QRectF, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QFont, QImage, QPainter, QPainterPath
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem, QStyledItemDelegate

from seplayer import tags as taglib

from . import theme
from .models import scan_folder

COVER, PAD, TEXT_H = 152, 12, 42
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
        line = QRect(r.x() + PAD, r.y() + PAD + COVER + 6, COVER, 19)
        bold = QFont(p.font())
        bold.setBold(True)
        for text, font, color in ((album.name, bold, "fg"), (album.artist, p.font(), "dim")):
            p.setFont(font)
            p.setPen(theme.color(color))
            p.drawText(line, Qt.AlignLeft | Qt.AlignVCenter, p.fontMetrics().elidedText(text, Qt.ElideRight, COVER))
            line.translate(0, 18)
        p.restore()


class AlbumView(QListWidget):
    play = Signal(object)       # gonic.Album
    focus_tree = Signal()
    toggle_play = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.covers, self.hover, self._job, self._words, self._hint = {}, -1, None, [], ""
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
        self.hover = -1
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

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        self._set_hover(self.indexAt(event.position().toPoint()).row())

    def leaveEvent(self, event):
        super().leaveEvent(event)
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
