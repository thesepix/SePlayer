"""Einfache zweizeilige Liste mit Balken und Abspielknopf, für „Statistik“ und „Schlaue Listen“."""
from collections import namedtuple

from PySide6.QtCore import QAbstractListModel, QModelIndex, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import QListView, QStyledItemDelegate

from . import theme

ROW = Qt.UserRole + 1
Row = namedtuple("Row", "key title sub right share", defaults=("", "", None))  # share: Länge des Balkens, 0 bis 1


class _Rows(QAbstractListModel):
    rows = ()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r = self.rows[index.row()]
        return {ROW: r, Qt.DisplayRole: ", ".join(filter(None, (r.title, r.sub, r.right)))}.get(role)

    def show(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


class _Paint(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(100, 54 if index.data(ROW).share is not None else 50)

    def paint(self, p, option, index):
        view, r = self.parent(), index.data(ROW)
        box = QRectF(option.rect)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        hover, selected = view.hover == index.row(), view.selectionModel().isSelected(index)
        if selected or hover:
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color("sel" if selected else "hover"))
            p.drawRoundedRect(box.adjusted(6, 1, -6, -1), 5, 5)
        dim = theme.color("sel_dim" if selected else "dim")
        p.setPen(dim)
        left = QRectF(box.x() + 12, box.y(), 34, box.height())
        if view.playable and (hover or selected):
            theme.draw_icon(p, "play", QRectF(left.center().x() - 11, left.center().y() - 11, 22, 22), theme.colors["fg"])
        elif r.share is not None:
            p.drawText(left, Qt.AlignCenter, str(index.row() + 1))
        right = p.fontMetrics().horizontalAdvance(r.right) + 30
        x, w = box.x() + 56, box.width() - 56 - right - 10
        p.drawText(box.adjusted(0, 0, -20, 0), Qt.AlignVCenter | Qt.AlignRight, r.right)
        cut = lambda t: p.fontMetrics().elidedText(t, Qt.ElideRight, int(w))
        p.drawText(QRectF(x, box.y() + 25, w, 19), Qt.AlignVCenter, cut(r.sub))
        bold = QFont(option.font)
        bold.setBold(True)
        p.setFont(bold)
        p.setPen(theme.color("fg"))
        alone = not r.sub
        p.drawText(QRectF(x, box.y() + (14 if alone else 6), w, 19), Qt.AlignVCenter, cut(r.title))
        if r.share is not None:
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color("acc"))
            p.drawRoundedRect(QRectF(x, box.bottom() - 6, max(3, w * r.share), 3), 1.5, 1.5)
        p.restore()


class RowList(QListView):
    opened = Signal(object)         # Row
    played = Signal(object)
    menu = Signal(object, object)   # Row, Stelle am Bildschirm

    def __init__(self, name):
        super().__init__()
        self.hover, self.playable = -1, True
        self.setObjectName("checklist")
        self.setModel(_Rows(self))
        self.setItemDelegate(_Paint(self))
        self.setFrameShape(QListView.NoFrame)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.setAccessibleName(name)
        self.customContextMenuRequested.connect(self._ask)

    def rows(self):
        return self.model().rows

    def show_rows(self, rows):
        at, scroll = self.currentIndex().row(), self.verticalScrollBar().value()
        key = self.rows()[at].key if 0 <= at < len(self.rows()) else None
        self.model().show(rows)
        row = next((n for n, r in enumerate(rows) if r.key == key), -1) if key is not None else -1
        if row >= 0:
            self.setCurrentIndex(self.model().index(row, 0))
        self.verticalScrollBar().setValue(scroll)

    def play_rect(self, index):
        box = self.visualRect(index)
        return QRectF(box.x() + 8, box.y(), 42, box.height())

    def _ask(self, pos):
        index = self.indexAt(pos)
        if index.isValid():
            self.menu.emit(index.data(ROW), self.viewport().mapToGlobal(pos))

    def mouseMoveEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        self.hover = index.row()
        on_play = self.playable and index.isValid() and self.play_rect(index).contains(event.position())
        self.viewport().setToolTip("Abspielen" if on_play else "")
        self.viewport().update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.hover = -1
        self.viewport().update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        index = self.indexAt(event.position().toPoint())
        if event.button() == Qt.LeftButton and index.isValid():
            on_play = self.playable and self.play_rect(index).contains(event.position())
            (self.played if on_play else self.opened).emit(index.data(ROW))

    def keyPressEvent(self, event):
        index = self.currentIndex()
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and index.isValid():
            self.opened.emit(index.data(ROW))
        else:
            super().keyPressEvent(event)
