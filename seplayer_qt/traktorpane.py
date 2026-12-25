"""Traktors Listen als Leiste auf der DJ-Seite: anklicken zeigt sie, Titel darauf ziehen fügt sie hinzu."""
import json

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout)

from . import theme
from .mixpanel import MIME

KEY = Qt.UserRole + 1


class _Tree(QTreeWidget):
    dropped = Signal(str, object)

    def __init__(self):
        super().__init__()
        self.setObjectName("traktorlists")
        self.setHeaderHidden(True)
        self.setColumnCount(2)
        self.setIndentation(14)
        self.setUniformRowHeights(True)
        self.setAcceptDrops(True)
        self.setAutoExpandDelay(600)      # beim Ziehen über einem Ordner stehen bleiben klappt ihn auf
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setAccessibleName("Traktor-Listen")
        self.over = None

    def _key_at(self, event):
        item = self.itemAt(event.position().toPoint())
        return item.data(0, KEY) if item else None

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(MIME):
            event.setDropAction(Qt.CopyAction)
            event.accept()

    def dragMoveEvent(self, event):
        super().dragMoveEvent(event)  # rollt am Rand weiter und klappt Ordner auf
        key = self._key_at(event) if event.mimeData().hasFormat(MIME) else None
        self._mark(key)
        event.setDropAction(Qt.CopyAction)
        event.setAccepted(bool(key))

    def dragLeaveEvent(self, event):
        super().dragLeaveEvent(event)
        self._mark(None)

    def dropEvent(self, event):
        key = self._key_at(event)
        self._mark(None)
        self.setState(QAbstractItemView.NoState)
        if key and event.mimeData().hasFormat(MIME):
            event.setDropAction(Qt.CopyAction)
            event.accept()
            self.dropped.emit(key, json.loads(bytes(event.mimeData().data(MIME)).decode("utf-8")))

    def _mark(self, key):
        if key != self.over:
            self.over = key
            self.viewport().update()

    def drawRow(self, painter, option, index):
        if self.over and index.siblingAtColumn(0).data(KEY) == self.over:
            painter.fillRect(option.rect, theme.color("sel"))
        super().drawRow(painter, option, index)


class TraktorPane(QFrame):
    chosen = Signal(str)
    menu = Signal(str, object)      # Kennung, Stelle am Bildschirm

    def __init__(self):
        super().__init__()
        self.setObjectName("traktorpane")
        self.setFixedWidth(250)
        self._open, self.current = set(), None
        title = QLabel("Traktor-Listen")
        title.setObjectName("homehead")
        self.new = QPushButton("Neue Liste …")
        self.new.setObjectName("homelink")
        self.new.setCursor(Qt.PointingHandCursor)
        self.new.setFocusPolicy(Qt.NoFocus)
        self.tree = _Tree()
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tree.itemClicked.connect(self._click)
        self.tree.itemActivated.connect(self._click)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._ask_menu)
        self.status = QLabel()
        self.status.setObjectName("hint")
        self.status.setWordWrap(True)
        self.status.setContentsMargins(12, 6, 10, 8)
        top = QHBoxLayout()
        top.setContentsMargins(12, 8, 8, 4)
        top.addWidget(title, 1)
        top.addWidget(self.new)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addLayout(top)
        lay.addWidget(self.tree, 1)
        lay.addWidget(self.status)

    def fill(self, lists, waiting):
        """`waiting(Kennung)`: Hat die Liste Änderungen, die noch nicht in Traktor stehen?"""
        tree, bar = self.tree, self.tree.verticalScrollBar().value()
        self._open = {tree.topLevelItem(n).text(0) for n in range(tree.topLevelItemCount()) if tree.topLevelItem(n).isExpanded()}
        tree.clear()
        folders = {}
        for p in lists:
            top = tree.invisibleRootItem()
            for n, name in enumerate(p.folder):
                place = p.folder[:n + 1]
                if place not in folders:
                    folders[place] = QTreeWidgetItem(top, [name])
                    folders[place].setFlags(Qt.ItemIsEnabled)
                    folders[place].setExpanded(name in self._open)
                top = folders[place]
            item = QTreeWidgetItem(top, [p.name, f"{'● ' if waiting(p.id) else ''}{len(p.paths)}"])
            item.setData(0, KEY, p.id)
            item.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
            item.setForeground(1, theme.color("dim"))
            item.setToolTip(0, p.name + ("\nGeändert, kommt nach Traktor, sobald es zu ist" if waiting(p.id) else ""))
        self.show_current(self.current)
        tree.verticalScrollBar().setValue(bar)

    def _items(self):
        todo = [self.tree.topLevelItem(n) for n in range(self.tree.topLevelItemCount())]
        while todo:
            item = todo.pop()
            yield item
            todo += [item.child(n) for n in range(item.childCount())]

    def show_current(self, key):
        self.current = key
        item = next((i for i in self._items() if key and i.data(0, KEY) == key), None)
        self.tree.setCurrentItem(item)
        if item and item.parent():
            item.parent().setExpanded(True)

    def _click(self, item, _column=0):
        if item.data(0, KEY):
            self.chosen.emit(item.data(0, KEY))
        else:
            item.setExpanded(not item.isExpanded())

    def _ask_menu(self, pos):
        item = self.tree.itemAt(pos)
        if item and item.data(0, KEY):
            self.menu.emit(item.data(0, KEY), self.tree.viewport().mapToGlobal(pos))
