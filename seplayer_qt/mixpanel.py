"""Mix-Plan neben der DJ-Liste: Titel hineinziehen, Reihenfolge schieben, als Playlist speichern."""
import json
import os

from PySide6.QtCore import QMimeData, QPoint, QRect, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDrag, QFont, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMenu, QPushButton, QStyle, QStyledItemDelegate, QVBoxLayout)

from . import theme
from .models import format_time
from .widgets import IconButton

MIME = "application/x-seplayer-titel"
PATH = Qt.UserRole
ROW = 44


def start_drag(source, tracks):
    """Titel mit der Maus tragen; der Name hängt am Zeiger."""
    if not tracks:
        return
    text = tracks[0].get("title") or tracks[0].get("filename") or os.path.basename(tracks[0]["path"])
    if len(tracks) > 1:
        text = f"{len(tracks)} Titel"
    metrics, scale = source.fontMetrics(), source.devicePixelRatioF()
    size = QSize(min(260, metrics.horizontalAdvance(text) + 24), 28)
    pix = QPixmap(size * scale)
    pix.setDevicePixelRatio(scale)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(theme.color("acc"))
    p.drawRoundedRect(0, 0, size.width(), size.height(), 6, 6)
    p.setPen(Qt.white)
    p.drawText(QRect(12, 0, size.width() - 24, size.height()), Qt.AlignVCenter,
               metrics.elidedText(text, Qt.ElideRight, size.width() - 24))
    p.end()
    drag = QDrag(source)
    drag.setMimeData(pack([t["path"] for t in tracks]))
    drag.setPixmap(pix)
    drag.setHotSpot(QPoint(-10, -6))
    drag.exec(Qt.CopyAction)


def pack(paths):
    mime = QMimeData()
    mime.setData(MIME, json.dumps(paths).encode("utf-8"))
    mime.setUrls([QUrl.fromLocalFile(p) for p in paths])  # damit nimmt auch Traktor die Titel an
    return mime


class _Row(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(100, ROW)

    def paint(self, p, option, index):
        view, r = self.parent(), option.rect
        n, title, artist, length, start, there = index.data(Qt.UserRole + 1)
        path = index.data(PATH)
        selected, hover = option.state & QStyle.State_Selected, index.row() == view.hover
        if selected or hover:
            p.fillRect(r, theme.color("sel_idle" if selected else "hover"))
        p.save()
        dim, playing = theme.color("dim"), path == view.playing
        p.setPen(dim)
        p.drawText(QRect(r.x(), r.y(), 30, ROW), Qt.AlignRight | Qt.AlignVCenter, str(n))
        right = r.right() - 32
        small = QFont(p.font())
        small.setPointSizeF(small.pointSizeF() * 0.88)
        left, width = r.x() + 40, right - r.x() - 40 - 70
        p.setPen(theme.color("acc" if playing else "fg" if there else "dim"))
        p.drawText(QRect(left, r.y() + 4, width, 19), Qt.AlignVCenter, p.fontMetrics().elidedText(title, Qt.ElideRight, width))
        p.setFont(small)
        p.setPen(dim)
        p.drawText(QRect(left, r.y() + 22, width, 17), Qt.AlignVCenter,
                   p.fontMetrics().elidedText(artist if there else "Datei nicht gefunden", Qt.ElideRight, width))
        if there:
            p.drawText(QRect(right - 66, r.y() + 4, 66, 19), Qt.AlignRight | Qt.AlignVCenter, length)
            p.drawText(QRect(right - 66, r.y() + 22, 66, 17), Qt.AlignRight | Qt.AlignVCenter, "ab " + start)
        if hover or selected:
            box = view.cross(index)
            theme.draw_icon(p, "win_close", box.adjusted(5, 5, -5, -5), theme.colors["dim"])
        p.restore()


class PlanList(QListWidget):
    dropped = Signal(object, int)   # Dateien, vor welche Stelle
    removed = Signal(object)        # Dateien
    moved = Signal(object, int)     # Dateien, Schritt -1/+1
    play = Signal(int)

    def __init__(self):
        super().__init__()
        self.setObjectName("plan")
        self.hover, self.playing, self.line = -1, None, None
        self.setItemDelegate(_Row(self))
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setMouseTracking(True)
        self.setAccessibleName("Titel im Mix-Plan")

    def cross(self, index):
        r = self.visualRect(index)
        return QRect(r.right() - 27, r.center().y() - 11, 22, 22)

    def chosen(self):
        return [self.item(i).data(PATH) for i in range(self.count()) if self.item(i).isSelected()]

    def _spot(self, pos):
        idx = self.indexAt(pos)
        if not idx.isValid():
            return self.count()
        return idx.row() + (pos.y() > self.visualRect(idx).center().y())

    # --- Ziehen ---
    def startDrag(self, _actions):
        names = {self.item(i).data(PATH): self.item(i).data(Qt.UserRole + 1)[1] for i in range(self.count())}
        start_drag(self, [{"path": p, "title": names[p]} for p in self.chosen()])

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(MIME):
            event.setDropAction(Qt.CopyAction)
            event.accept()

    def dragMoveEvent(self, event):
        if not event.mimeData().hasFormat(MIME):
            event.ignore()
            return
        pos, bar = event.position().toPoint(), self.verticalScrollBar()
        edge = 24
        if pos.y() < edge or pos.y() > self.viewport().height() - edge:  # am Rand weiterrollen
            bar.setValue(bar.value() + (-12 if pos.y() < edge else 12))
        self.line = self._spot(pos)
        self.viewport().update()
        event.setDropAction(Qt.CopyAction)
        event.accept()

    def dragLeaveEvent(self, _event):
        self.line = None
        self.viewport().update()

    def dropEvent(self, event):
        self.line = None
        self.viewport().update()
        if event.mimeData().hasFormat(MIME):
            event.setDropAction(Qt.CopyAction)
            event.accept()
            self.dropped.emit(json.loads(bytes(event.mimeData().data(MIME)).decode("utf-8")),
                              self._spot(event.position().toPoint()))

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self.viewport())
        if self.line is not None:
            last = self.line >= self.count()
            r = self.visualRect(self.model().index(self.count() - 1 if last else self.line, 0)) if self.count() else QRect()
            p.fillRect(QRect(0, max(0, r.bottom() if last else r.top() - 1), self.viewport().width(), 2), theme.color("acc"))
        elif not self.count():
            p.setPen(theme.color("dim"))
            p.drawText(self.viewport().rect().adjusted(20, 0, -20, 0), Qt.AlignCenter | Qt.TextWordWrap,
                       "Noch leer.\n\nKlick in der Liste auf das Plus\noder zieh Titel hierher.")

    # --- Maus und Tasten ---
    def mousePressEvent(self, event):
        idx = self.indexAt(event.position().toPoint())
        if event.button() == Qt.LeftButton and idx.isValid() and self.cross(idx).contains(event.position().toPoint()):
            self.removed.emit([idx.data(PATH)])
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        self._hover(self.indexAt(event.position().toPoint()).row())

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._hover(-1)

    def _hover(self, row):
        if row != self.hover:
            self.hover = row
            self.viewport().update()

    def mouseDoubleClickEvent(self, event):
        pos = event.position().toPoint()
        idx = self.indexAt(pos)
        if event.button() == Qt.LeftButton and idx.isValid() and not self.cross(idx).contains(pos):
            self.play.emit(idx.row())

    def keyPressEvent(self, event):
        key, chosen = event.key(), self.chosen()
        if key == Qt.Key_Delete and chosen:
            self.removed.emit(chosen)
        elif key in (Qt.Key_Up, Qt.Key_Down) and event.modifiers() & Qt.AltModifier and chosen:
            self.moved.emit(chosen, -1 if key == Qt.Key_Up else 1)
        elif key in (Qt.Key_Return, Qt.Key_Enter) and self.currentRow() >= 0:
            self.play.emit(self.currentRow())
        else:
            super().keyPressEvent(event)


class MixPanel(QFrame):
    """Zeigt immer `plans.current`. Was im Fenster passieren muss, meldet er nur."""
    changed = Signal()              # Inhalt des Plans oder anderer Plan
    play = Signal(object, int)      # Titel, Stelle
    save = Signal()
    finished = Signal()
    closed = Signal()

    def __init__(self, plans):
        super().__init__()
        self.setObjectName("mixpanel")
        self.setMinimumWidth(250)
        self.plans, self.tracks = plans, {}   # Datei -> Titel (Tags), soweit schon gelesen
        self.busy = False
        self.name = QLineEdit()
        self.name.setObjectName("planname")
        self.name.setAccessibleName("Name des Mixes")
        self.name.setToolTip("Name des Mixes, anklicken zum Ändern")
        self.name.editingFinished.connect(self._rename)
        self.pick = QPushButton("Pläne  ▾")
        self.pick.setObjectName("tab")
        self.pick.setFocusPolicy(Qt.NoFocus)
        self.pick.setMenu(QMenu(self.pick))
        self.pick.menu().aboutToShow.connect(self._fill_menu)
        close = IconButton("win_close", "Mix-Plan ausblenden", (28, 28))
        close.clicked.connect(self.closed)
        self.length = QLabel()
        self.length.setObjectName("dim")
        self.list = PlanList()
        self.save_btn = QPushButton()
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self.save)
        self.done_btn = QPushButton("Mix fertig …")
        self.done_btn.setToolTip("Allen Titeln den DJ-Tag „Mixed“ mit dem Namen dieses Mixes geben")
        self.done_btn.clicked.connect(self.finished)
        top = QHBoxLayout()
        top.setSpacing(2)
        top.addWidget(self.name, 1)
        top.addWidget(close)
        info = QHBoxLayout()
        info.setContentsMargins(9, 0, 0, 0)
        info.addWidget(self.length, 1)
        info.addWidget(self.pick)
        foot = QHBoxLayout()
        foot.setContentsMargins(10, 8, 10, 10)
        foot.setSpacing(8)
        foot.addWidget(self.save_btn, 1)
        foot.addWidget(self.done_btn)
        head = QVBoxLayout()
        head.setContentsMargins(6, 12, 6, 8)
        head.setSpacing(4)
        head.addLayout(top)
        head.addLayout(info)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addLayout(head)
        lay.addWidget(self.list, 1)
        lay.addLayout(foot)
        self.list.dropped.connect(self.add)
        self.list.removed.connect(self.remove)
        self.list.moved.connect(self._step)
        self.list.play.connect(self._play)
        self.refresh()

    # --- Inhalt ---
    def missing(self):
        """Dateien, deren Tags noch nicht gelesen sind."""
        return [p for p in self.plans.current.paths if p not in self.tracks]

    def ready_tracks(self):
        found = (self.tracks.get(p) for p in self.plans.current.paths)
        return [t for t in found if t]

    def refresh(self, select=()):
        plan, bar = self.plans.current, self.list.verticalScrollBar()
        scroll, at, select = bar.value(), 0.0, set(select)
        self.list.clear()
        current = None
        for n, path in enumerate(plan.paths, 1):
            t = self.tracks.get(path, {})
            item = QListWidgetItem()
            title = (t or {}).get("title") or os.path.splitext(os.path.basename(path))[0]
            item.setData(PATH, path)
            item.setData(Qt.UserRole + 1, (n, title, (t or {}).get("artist") or "", format_time((t or {}).get("duration")),
                                           format_time(at), t is not None))
            item.setData(Qt.AccessibleTextRole, f"{n}. {title}")
            self.list.addItem(item)
            if path in select:
                item.setSelected(True)
                current = current or item
            at += (t or {}).get("duration") or 0
        if current:
            self.list.setCurrentItem(current, self.list.selectionModel().SelectionFlag.NoUpdate)
        bar.setValue(scroll)
        self.length.setText(f"{len(plan.paths)} Titel  ·  {format_time(at)}")
        self.length.setToolTip("Gesamtlänge ohne Übergänge")
        if not self.name.hasFocus() or not self.name.isModified():
            self.name.setText(plan.name)
            self.name.setCursorPosition(0)  # lange Namen von vorn zeigen
        self.save_btn.setText("Gespeichert" if plan.playlist and not plan.unsaved else "Playlist speichern")
        self.save_btn.setEnabled(bool(plan.paths) and plan.unsaved and not self.busy)
        self.done_btn.setEnabled(bool(self.ready_tracks()))

    def _edited(self, select=()):
        self.plans.save()
        self.refresh(select)
        self.changed.emit()

    def add(self, paths, at=None):
        first = self.plans.current.add(paths, at)
        self._edited(paths)
        if self.list.item(first):
            self.list.scrollToItem(self.list.item(first if at is not None else self.list.count() - 1))

    def remove(self, paths):
        self.plans.current.remove(paths)
        self._edited()

    def _step(self, paths, step):
        order = self.plans.current.paths
        first, last = order.index(paths[0]), order.index(paths[-1])
        if (step < 0 and first) or (step > 0 and last + 1 < len(order)):
            self.add(paths, first - 1 if step < 0 else last + 2)

    def set_playing(self, path):
        if path != self.list.playing:
            self.list.playing = path
            self.list.viewport().update()

    def _play(self, row):
        path, tracks = self.plans.current.paths[row], self.ready_tracks()
        if self.tracks.get(path):
            self.play.emit(tracks, tracks.index(self.tracks[path]))

    def _rename(self):
        name = " ".join(self.name.text().split())
        self.name.setModified(False)
        if name and name != self.plans.current.name:
            self.plans.current.name = name
            self.plans.save()
        self.refresh(self.list.chosen())

    # --- Pläne ---
    def _fill_menu(self):
        m = self.pick.menu()
        m.clear()
        for plan in self.plans.plans:
            a = m.addAction(f"{plan.name} ({len(plan.paths)})".replace("&", "&&"), lambda p=plan: self._choose(p))
            a.setCheckable(True)
            a.setChecked(plan is self.plans.current)
        m.addSeparator()
        m.addAction("Neuer Plan", self.new_plan)
        m.addAction("Diesen Plan löschen …", self.delete_plan)

    def _choose(self, plan):
        self.plans.choose(plan)
        self._switched()

    def _switched(self):
        self.name.setModified(False)
        self.refresh()
        self.list.scrollToTop()
        self.changed.emit()

    suggest = staticmethod(lambda: "")      # Name für einen neuen Plan; setzt das Fenster
    confirm = staticmethod(lambda _text: True)

    def new_plan(self, plan=None):
        self.plans.new(plan)
        if plan is None:
            self.plans.current.name = self.suggest() or self.plans.current.name
            self.plans.save()
        self._switched()

    def delete_plan(self):
        plan = self.plans.current
        text = f"Plan „{plan.name}“ mit {len(plan.paths)} Titeln löschen?"
        if plan.playlist:
            text += " Die gespeicherte Playlist bleibt."
        if not plan.paths or self.confirm(text):
            self.plans.delete()
            self._switched()
