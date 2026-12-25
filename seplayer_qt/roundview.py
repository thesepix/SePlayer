"""„Neu bewerten“ (seplayer.rounds): Abgleich mit dem Server und die Seite mit offenen und fertigen Alben."""
import os
import threading
from collections import namedtuple

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QListView, QPushButton, QStyledItemDelegate, QVBoxLayout,
                               QWidget)

from seplayer import gonic, rounds

from . import theme
from .collection import album_folder

EVERY = 120  # Sekunden
ROW = Qt.UserRole + 1
Row = namedtuple("Row", "path title total done day old")  # path "" = Überschrift


class RoundSync(QObject):
    changed = Signal()
    note = Signal(str)
    _back = Signal(object, object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.round = rounds.Round()
        self._sync = self._client = self._job = None
        self._again = False
        self._soon = QTimer(self, singleShot=True, interval=1200)
        self._soon.timeout.connect(self._start)
        self._tick = QTimer(self, interval=EVERY * 1000)
        self._tick.timeout.connect(self.kick)
        self._back.connect(self._on_back)

    def configure(self, sync):
        self.stop()
        if sync:
            self._sync, self._client = sync, sync.client.with_timeout(gonic.LIST_TIMEOUT)
            self._tick.start()
            self.kick()

    def stop(self):
        self._sync = self._client = self._job = None
        self._soon.stop()
        self._tick.stop()

    def set(self, changes):
        if changes:
            self.round.set(changes)
            self.changed.emit()
            self.kick()

    def moved(self, paths):
        if self.round.moved(paths):
            self.changed.emit()
            self.kick()

    def kick(self):
        if self._job:
            self._again = True
        elif self._client and not self._soon.isActive():
            self._soon.start()

    def _start(self):
        if self._job or not self._client:
            return
        self._again = False
        job = self._job = object()
        client, root = self._client, self._sync.library.root

        def run():
            try:
                result, error = self.round.exchange(client, gonic.Library(client, root)), None
            except Exception as exc:  # beim nächsten Mal wieder
                result, error = None, exc
            try:
                self._back.emit(job, result, error)
            except RuntimeError:
                pass  # Programm inzwischen beendet
        threading.Thread(target=run, name="round", daemon=True).start()

    def _on_back(self, job, result, error):
        if job is not self._job:
            return
        self._job = None
        if error is not None:
            if not (isinstance(error, gonic.GonicError) and error.kind == "offline"):
                self.note.emit(f"Neu bewerten: {error}")
        elif self.round.apply(result):
            self.changed.emit()
        if self._again:
            self.kick()

    def albums(self):
        """[Row] je Album: angefangene, offene, fertige (neueste zuerst)."""
        found = {}
        for path, entry in self.round.tracks.values():
            found.setdefault(album_folder(os.path.dirname(path)), []).append(entry)
        rows = []
        for folder, entries in sorted(found.items(), key=lambda f: f[0].casefold()):
            days, old = [e.done for e in entries if e.done], [e.old for e in entries if e.old]
            rows.append(Row(folder, os.path.basename(folder), len(entries), len(days),
                            max(days) if len(days) == len(entries) else "", sum(old) / len(old) if old else 0))
        return ([r for r in rows if 0 < r.done < r.total], [r for r in rows if not r.done],
                sorted((r for r in rows if r.day), key=lambda r: r.day, reverse=True))


def day_text(day):
    return f"{day[8:]}.{day[5:7]}.{day[:4]}"


class _Rows(QAbstractListModel):
    rows = ()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r = self.rows[index.row()]
        return {ROW: r, Qt.DisplayRole: r.title, Qt.ToolTipRole: r.path or None}.get(role)

    def flags(self, index):
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable if index.isValid() and self.rows[index.row()].path else Qt.NoItemFlags

    def show(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


class _Paint(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(100, 48 if index.data(ROW).path else 38)

    def paint(self, p, option, index):
        view, r = self.parent(), index.data(ROW)
        box = QRectF(option.rect)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        bold = QFont(option.font)
        bold.setBold(True)
        if not r.path:
            p.setFont(bold)
            p.setPen(theme.color("dim"))
            p.drawText(box.adjusted(18, 8, -18, 0), Qt.AlignVCenter, r.title)
            p.restore()
            return
        selected = view.selectionModel().isSelected(index)
        if selected or view.hover == index.row():
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color("sel" if selected else "hover"))
            p.drawRoundedRect(box.adjusted(6, 1, -6, -1), 5, 5)
        if r.day:
            theme.draw_icon(p, "check", QRectF(box.x() + 14, box.y() + 16, 16, 16), theme.colors["good"])
        x, w = box.x() + 40, box.width() - 240
        p.setFont(bold)
        p.setPen(theme.color("fg"))
        p.drawText(QRectF(x, box.y() + 5, w, 19), Qt.AlignVCenter, p.fontMetrics().elidedText(r.title, Qt.ElideRight, int(w)))
        p.setFont(option.font)
        p.setPen(theme.color("sel_dim" if selected else "dim"))
        p.drawText(QRectF(x, box.y() + 24, w, 19), Qt.AlignVCenter,
                   p.fontMetrics().elidedText(os.path.basename(os.path.dirname(r.path)), Qt.ElideRight, int(w)))
        right = QRectF(box.right() - 190, box.y() + 5, 172, 19)
        state = f"fertig am {day_text(r.day)}" if r.day else f"{r.done} von {r.total}" if r.done else f"{r.total} Titel"
        p.drawText(right, Qt.AlignVCenter | Qt.AlignRight, state)
        if r.done and not r.day:
            line = QRectF(right.x() + 52, box.y() + 32, 120, 4)
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color("off"))
            p.drawRoundedRect(line, 2, 2)
            line.setWidth(line.width() * r.done / r.total)
            p.setBrush(theme.color("star"))
            p.drawRoundedRect(line, 2, 2)
        p.restore()


class _List(QListView):
    opened = Signal(str)

    def __init__(self):
        super().__init__()
        self.hover = -1
        self.setObjectName("checklist")
        self.setModel(_Rows(self))
        self.setItemDelegate(_Paint(self))
        self.setFrameShape(QListView.NoFrame)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.setAccessibleName("Alben zum neu Bewerten")

    def mouseMoveEvent(self, event):
        self.hover = self.indexAt(event.position().toPoint()).row()
        self.viewport().update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.hover = -1
        self.viewport().update()
        super().leaveEvent(event)

    def _open(self, index):
        if index.isValid() and index.data(ROW).path:
            self.opened.emit(index.data(ROW).path)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.LeftButton:
            self._open(self.indexAt(event.position().toPoint()))

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self._open(self.currentIndex())
        else:
            super().keyPressEvent(event)


class RoundPage(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        title = QLabel("Neu bewerten")
        title.setObjectName("pagetitle")
        self.status = QLabel()
        self.status.setObjectName("hint")
        self.end = QPushButton("Runde beenden")
        self.end.setObjectName("homelink")
        self.end.setCursor(Qt.PointingHandCursor)
        head = QFrame()
        head.setObjectName("pagehead")
        top = QHBoxLayout(head)
        top.setContentsMargins(18, 14, 18, 10)
        top.addWidget(title)
        top.addSpacing(12)
        top.addWidget(self.status, 1)
        top.addWidget(self.end)
        self.list = _List()
        self.empty = QLabel("Hier kannst du alte Alben noch einmal hören und bewerten, ohne die früheren Sterne zu sehen.\n\n"
                            "Rechte Maustaste auf einen Künstler oder ein Album, dann „Neu bewerten“.\n"
                            "Die alten Sterne bleiben erhalten, und das Handy zeigt denselben Stand.")
        self.empty.setObjectName("hint")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(head)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.empty, 1)

    def fill(self, groups):
        begun, todo, done = groups
        rows = []
        for title, part in (("Angefangen", begun), ("Noch nicht gehört", todo), ("Fertig", done)):
            if part:
                rows += [Row("", f"{title} ({len(part)})", 0, 0, "", 0), *part]
        scroll = self.list.verticalScrollBar().value()
        self.list.model().show(rows)
        self.list.verticalScrollBar().setValue(scroll)
        self.list.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        self.end.setVisible(bool(rows))
        total = len(begun) + len(todo) + len(done)
        self.status.setText(f"{len(done)} von {total} {'Album' if total == 1 else 'Alben'} fertig" if rows else "")

    def take_focus(self):
        self.list.setFocus()
