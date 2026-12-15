"""Seitenleiste: Favoriten (fester Platz oben) und Ordnerbaum, beide mit derselben Bedienung.

Regeln (Nutzerwunsch, HANDOVER „Baum-Bedienung“): Navigieren ändert nie die Wiedergabe, Enter spielt
den Ordner, Rücktaste geht eine Ebene höher, immer alphabetisch, beim Durchlaufen mit Tasten wird nur
der Ordner geladen, bei dem man stehen bleibt.
"""
import os
import sys
import time

from PySide6.QtCore import (QDir, QEvent, QItemSelectionModel, QModelIndex, QRectF, QSize, QStorageInfo, Qt,
                            QTimer, Signal)
from PySide6.QtGui import QPainter, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QAbstractItemView, QStyledItemDelegate, QTreeView

from . import theme

KEY_DELAY_MS = 180   # Pfeiltasten: erst laden, wenn man stehen bleibt
ALL_DELAY_MS = 700   # „Alle“ lädt rekursiv — nicht beim bloßen Vorbeilaufen
TYPE_RESET_S = 0.9
INDENT = 15
ROW_H = 25

KIND = Qt.UserRole + 1   # head | fav | favall | dir | all
PATH = Qt.UserRole + 2


def _norm(path):
    return os.path.normcase(os.path.abspath(path))


def same_path(a, b):
    return _norm(a) == _norm(b)


def _inside(path, parent):
    path, parent = _norm(path), _norm(parent)
    return path == parent or path.startswith(parent.rstrip("\\/") + os.sep)


def display_name(path):
    return os.path.basename(path.rstrip("\\/")) or path.rstrip("\\/") or path


def _hidden(entry):
    if entry.name.startswith((".", "$")) or entry.name == "System Volume Information":
        return True
    if sys.platform == "win32":
        try:
            return bool(entry.stat(follow_symlinks=False).st_file_attributes & 0x2)
        except OSError:
            return True
    return False


def subfolders(path):
    """Sichtbare Unterordner, alphabetisch ohne Groß-/Kleinschreibung."""
    out = []
    try:
        with os.scandir(path) as it:
            for e in it:
                try:
                    if e.is_dir() and not _hidden(e):
                        out.append(e.path)
                except OSError:
                    continue
    except OSError:
        return []
    return sorted(out, key=lambda p: (os.path.basename(p).casefold(), p))


def has_subfolders(path):
    try:
        with os.scandir(path) as it:
            return any(e.is_dir() and not _hidden(e) for e in it)
    except OSError:
        return False


def root_folders():
    if sys.platform == "win32":
        return [QDir.toNativeSeparators(d.absolutePath()) for d in QDir.drives()]
    roots = [os.path.expanduser("~"), "/"]
    prefixes = ("/Volumes/", "/media/", "/run/media/", "/mnt/")
    roots += sorted({v.rootPath() for v in QStorageInfo.mountedVolumes() if v.rootPath().startswith(prefixes)})
    return roots


def make_item(text, kind, path=""):
    item = QStandardItem(text)
    item.setData(kind, KIND)
    item.setData(path, PATH)
    item.setFlags(Qt.NoItemFlags if kind == "head" else Qt.ItemIsEnabled | Qt.ItemIsSelectable)
    if path:
        item.setToolTip(f"Alle Titel unter {path}" if kind == "all" else path)
    return item


class FolderModel(QStandardItemModel):
    """Lädt Unterordner erst beim Aufklappen."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._filled = set()
        self._has_sub = {}

    def forget(self):
        self._filled.clear()
        self._has_sub.clear()
        self.clear()

    def _unfilled(self, index):
        return index.isValid() and index.data(KIND) == "dir" and index.data(PATH) not in self._filled

    def hasChildren(self, index=QModelIndex()):
        if self._unfilled(index):
            return self._has_sub.get(index.data(PATH), True)
        return super().hasChildren(index)

    def check_children(self, index):
        """Für sichtbare Zeilen: gibt es wirklich Unterordner? (Antwort wird gemerkt)"""
        if not self._unfilled(index):
            return super().hasChildren(index)
        path = index.data(PATH)
        if path not in self._has_sub:
            self._has_sub[path] = has_subfolders(path)
        return self._has_sub[path]

    def canFetchMore(self, index):
        return self._unfilled(index)

    def fetchMore(self, index):
        if not self._unfilled(index):
            return
        path = index.data(PATH)
        self._filled.add(path)
        subs = subfolders(path)
        self._has_sub[path] = bool(subs)
        if subs:
            self.itemFromIndex(index).appendRows(
                [make_item("Alle", "all", path)] + [make_item(display_name(p), "dir", p) for p in subs])


    def reveal(self, parent, path):
        """Versteckten Ordner auf dem Weg zu `path` einblenden: er wurde ausdrücklich gewählt
        (Ordner öffnen, Favorit, zuletzt gehört). Ungültiger Index, wenn es ihn nicht gibt."""
        above = parent.data(PATH)
        if not os.path.isdir(path):
            return QModelIndex()
        name = os.path.relpath(os.path.abspath(path), above).split(os.sep)[0]
        item = self.itemFromIndex(parent)
        if not item.rowCount():
            item.appendRow(make_item("Alle", "all", above))
        key = name.casefold()
        row = next((r for r in range(1, item.rowCount()) if item.child(r).text().casefold() > key), item.rowCount())
        self._has_sub[above] = True
        item.insertRow(row, [make_item(name, "dir", os.path.join(above, name))])  # als Liste: sonst räumt Python das Element weg
        return self.index(row, 0, parent)


class _Delegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(60, 27 if index.data(KIND) == "head" else ROW_H)


class FolderTree(QTreeView):
    chosen = Signal(str, bool)          # Pfad, rekursiv — Titel anzeigen
    play_requested = Signal(str, bool)  # Enter: Titel abspielen
    favorites_chosen = Signal(bool)     # „Alle Favoriten“ (True = abspielen)
    focus_list = Signal()
    toggle_play = Signal()
    leave = Signal(int)                 # -1/+1: mit ↑/↓ über den Rand in den Nachbarbereich

    def __init__(self, parent=None):
        super().__init__(parent)
        self.folders = FolderModel(self)
        self._hover = QModelIndex()
        self._by_key = False
        self._quiet = False
        self._typed, self._typed_at = "", 0.0
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self.load_current)
        self.setModel(self.folders)
        self.setItemDelegate(_Delegate(self))
        self.setHeaderHidden(True)
        self.setIndentation(INDENT)
        self.setExpandsOnDoubleClick(False)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setMouseTracking(True)
        self.setAccessibleName("Ordner")
        self.collapsed.connect(self._on_collapsed)
        self.build()

    # ---------- Aufbau ----------
    def build(self):
        self._hover = QModelIndex()
        self.folders.forget()
        root = self.folders.invisibleRootItem()
        root.appendRow(make_item("Ordner", "head"))
        for path in root_folders():
            root.appendRow(make_item(display_name(path), "dir", path))

    def refresh(self):
        """F5: Ordner neu einlesen, Auswahl behalten."""
        cur = self.currentIndex()
        kind, path, selected = cur.data(KIND), cur.data(PATH), self.selectionModel().hasSelection()
        self._quiet = True
        self.build()
        self._quiet = False
        if path and selected:
            self.select_path(path, all_node=kind == "all")

    # ---------- Auswahl ----------
    def index_of(self, path):
        """Index zum Pfad; klappt die Ebenen darüber auf. Ungültig, wenn er nicht im Baum steht."""
        best = QModelIndex()
        for i in range(self.folders.rowCount()):  # passendste Wurzel (z. B. /home/x vor /)
            idx = self.folders.index(i, 0)
            if idx.data(KIND) == "dir" and _inside(path, idx.data(PATH)) \
                    and (not best.isValid() or len(idx.data(PATH)) > len(best.data(PATH))):
                best = idx
        while best.isValid() and not same_path(best.data(PATH), path):
            self.folders.fetchMore(best)
            for r in range(self.folders.rowCount(best)):
                child = self.folders.index(r, 0, best)
                if child.data(KIND) == "dir" and _inside(path, child.data(PATH)):
                    self.expand(best)
                    best = child
                    break
            else:
                best = self.folders.reveal(best, path)
                if best.isValid():
                    self.expand(best.parent())
        return best

    def select_path(self, path, all_node=False):
        """Ordner im Baum markieren und zeigen, ohne ihn zu laden."""
        idx = self.index_of(path)
        if not idx.isValid():
            return False
        if all_node:
            self.folders.fetchMore(idx)
            if self.folders.rowCount(idx):
                self.expand(idx)
                idx = self.folders.index(0, 0, idx)
        self._select_quietly(idx)
        self.scrollTo(idx)
        return True

    def _select_quietly(self, idx):
        self._timer.stop()
        self._quiet = True
        self.selectionModel().setCurrentIndex(idx, QItemSelectionModel.ClearAndSelect)
        self._quiet = False

    def currentChanged(self, current, previous):
        super().currentChanged(current, previous)
        if self._quiet or not current.isValid():
            return
        if self._by_key:
            self._timer.start(ALL_DELAY_MS if current.data(KIND) in ("all", "favall") else KEY_DELAY_MS)
        else:
            self._timer.start(0)

    def load_current(self):
        self._timer.stop()
        idx = self.currentIndex()
        kind, path = idx.data(KIND), idx.data(PATH)
        if kind == "favall":
            self.favorites_chosen.emit(False)
        elif path:
            self.chosen.emit(path, kind == "all")

    def forget_pending(self):
        """Vorgemerktes Laden verwerfen: es wurde inzwischen etwas anderes gewählt."""
        self._timer.stop()

    def open_first_subfolder(self, path):
        """Enter auf einem Ordner ohne eigene Titel: eine Ebene hinein."""
        idx = self.index_of(path)
        if not idx.isValid():
            return False
        self.folders.fetchMore(idx)
        if self.folders.rowCount(idx) < 2:
            return False
        self.expand(idx)
        self._move_to(self.folders.index(1, 0, idx))
        return True

    def go_up(self):
        parent = self.currentIndex().parent()
        if parent.isValid():
            self._move_to(parent)
            self._fold_children(parent)
            self.scrollTo(parent)

    def _move_to(self, idx):
        if idx.isValid():
            self._by_key = True
            self.setCurrentIndex(idx)
            self._by_key = False

    def _fold_children(self, idx):
        for r in range(self.folders.rowCount(idx)):
            self.collapse(self.folders.index(r, 0, idx))

    @staticmethod
    def _is_above(idx, other):
        p = other.parent()
        while p.isValid():
            if p == idx:
                return True
            p = p.parent()
        return False

    def _on_collapsed(self, idx):
        if self._is_above(idx, self.currentIndex()) and self.selectionModel().hasSelection():
            self._select_quietly(idx)  # sonst wäre die Markierung unsichtbar

    # ---------- Tasten ----------
    def keyPressEvent(self, event):
        key, mods = event.key(), event.modifiers() & ~Qt.KeypadModifier
        cur = self.currentIndex()
        if mods == Qt.NoModifier:
            if key in (Qt.Key_Return, Qt.Key_Enter):
                self._timer.stop()
                if cur.data(KIND) == "favall":
                    self.favorites_chosen.emit(True)
                elif cur.data(PATH):
                    self.play_requested.emit(cur.data(PATH), cur.data(KIND) == "all")
                return
            if key == Qt.Key_Backspace:
                self.go_up()
                return
            if key == Qt.Key_Space and time.monotonic() - self._typed_at > TYPE_RESET_S:
                self.toggle_play.emit()
                return
            if key == Qt.Key_Right:
                if self.isExpanded(cur):
                    self._move_to(self.folders.index(0, 0, cur))
                elif self.folders.check_children(cur):
                    self.expand(cur)
                return
            if key == Qt.Key_Left:
                if self.isExpanded(cur):
                    self.collapse(cur)
                else:
                    self._move_to(cur.parent())
                return
            if key in (Qt.Key_Up, Qt.Key_Down):
                below = self.indexBelow(cur) if key == Qt.Key_Down else self._row_above(cur)
                if cur.isValid() and not below.isValid():
                    self.leave.emit(1 if key == Qt.Key_Down else -1)
                    return
        self._by_key = True
        super().keyPressEvent(event)
        self._by_key = False

    def _row_above(self, idx):
        above = self.indexAbove(idx)
        return QModelIndex() if above.data(KIND) == "head" else above

    def enter_from(self, direction):
        """Fokus kommt mit ↓ (+1) von oben oder mit ↑ (-1) von unten."""
        idx = self.folders.index(1, 0)
        if direction < 0:
            idx = self.folders.index(self.folders.rowCount() - 1, 0)
        if idx.isValid():
            self.setFocus()
            self.selectionModel().clear()
            self._move_to(idx)

    def focusNextPrevChild(self, _next):
        self.focus_list.emit()
        return True

    def keyboardSearch(self, text):
        """Buchstaben tippen springt: erst Unterordner des aktuellen, dann Geschwister, dann alles Offene."""
        now = time.monotonic()
        self._typed = (self._typed if now - self._typed_at <= TYPE_RESET_S else "") + text.casefold()
        self._typed_at = now
        target = self._find_typed(self._typed)
        if target is None and len(set(self._typed)) == 1:
            target = self._find_typed(self._typed[0])  # „r, r“ springt weiter
        if target is not None:
            self._move_to(target)

    def _find_typed(self, needle):
        m, cur = self.folders, self.currentIndex()

        def hit(idx):
            return idx.data(KIND) != "head" and (idx.data() or "").casefold().startswith(needle)
        if cur.isValid():
            if len(needle) > 1 and hit(cur):
                return cur
            if len(needle) == 1 or self.isExpanded(cur):
                m.fetchMore(cur)
                for r in range(m.rowCount(cur)):
                    if hit(m.index(r, 0, cur)):
                        return m.index(r, 0, cur)
            parent = cur.parent()
            n = m.rowCount(parent)
            for k in range(1, n):
                idx = m.index((cur.row() + k) % n, 0, parent)
                if hit(idx):
                    return idx
        idx = m.index(0, 0)
        while idx.isValid():
            if idx != cur and hit(idx):
                return idx
            idx = self.indexBelow(idx)
        return None

    # ---------- Maus ----------
    def _branch_hit(self, idx, pos):
        left = self.visualRect(idx).x()
        return left - INDENT <= pos.x() < left

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return  # Rechtsklick öffnet nur das Menü, er lädt keinen Ordner
        idx = self.indexAt(event.position().toPoint())
        if idx.isValid() and self._branch_hit(idx, event.position()):
            if self.folders.check_children(idx):
                self.setExpanded(idx, not self.isExpanded(idx))
            return
        was = self.currentIndex()
        above = idx.isValid() and self._is_above(idx, was)
        again = idx.isValid() and idx == was
        super().mousePressEvent(event)
        if above:
            self._fold_children(idx)
            self.scrollTo(idx)
        elif again:
            self._timer.start(0)  # nochmal anklicken zeigt den Ordner wieder

    def mouseDoubleClickEvent(self, event):
        idx = self.indexAt(event.position().toPoint())
        if event.button() != Qt.LeftButton or not idx.isValid():
            return
        if self._branch_hit(idx, event.position()):
            self.mousePressEvent(event)
        elif self.folders.check_children(idx):
            self.expand(idx)  # nur auf-, nie zuklappen

    def viewportEvent(self, event):
        if event.type() in (QEvent.HoverMove, QEvent.HoverEnter, QEvent.HoverLeave):
            idx = QModelIndex() if event.type() == QEvent.HoverLeave else self.indexAt(event.position().toPoint())
            if idx != self._hover:
                self._hover = idx
                self.viewport().update()
        return super().viewportEvent(event)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.viewport().update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.viewport().update()

    # ---------- Zeichnen ----------
    def drawBranches(self, painter, rect, index):
        pass  # zeichnet drawRow

    def drawRow(self, p, option, index):
        c, kind = theme.colors, index.data(KIND)
        row = QRectF(0, option.rect.y(), self.viewport().width(), option.rect.height())
        x = self.visualRect(index).x()
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if kind == "head":
            font = self.font()
            font.setPixelSize(max(9, self.fontInfo().pixelSize() - 1))
            p.setFont(font)
            p.setPen(theme.color("dim"))
            p.drawText(row.adjusted(13, 3, 0, 0), Qt.AlignVCenter, index.data())
            p.restore()
            return
        selected = self.selectionModel().isSelected(index)
        if selected or index == self._hover:
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color(("sel" if self.hasFocus() else "sel_idle") if selected else "hover"))
            p.drawRoundedRect(row.adjusted(5, 0.5, -5, -0.5), 5, 5)
        cy = row.center().y()
        if kind == "dir" and self.folders.check_children(index):
            theme.draw_icon(p, "open" if self.isExpanded(index) else "closed",
                            QRectF(x - 13, cy - 6.5, 13, 13), c["dim"])
        theme.draw_icon(p, {"fav": "pin", "dir": "folder"}.get(kind, "all"), QRectF(x + 3, cy - 8, 16, 16), c["dim"])
        p.setPen(theme.color("dim" if kind in ("all", "favall") and not selected else "fg"))
        text = QRectF(x + 25, row.y(), row.right() - x - 35, row.height())
        p.drawText(text, Qt.AlignVCenter, p.fontMetrics().elidedText(index.data(), Qt.ElideRight, int(text.width())))
        p.restore()


class FavoriteList(FolderTree):
    """Favoriten: gleiche Bedienung, fester Platz über den Ordnern, Höhe nach Inhalt."""

    up_requested = Signal(str)  # Rücktaste: zum Ordner über dem Favoriten

    def __init__(self, parent=None):
        self.favorites = []
        super().__init__(parent)
        self.setAccessibleName("Favoriten")

    def build(self):
        self._hover = QModelIndex()
        self.folders.forget()
        root = self.folders.invisibleRootItem()
        root.appendRow(make_item("Favoriten", "head"))
        for path in self.favorites:
            root.appendRow(make_item(display_name(path), "fav", path))
        if len(self.favorites) > 1:
            root.appendRow(make_item("Alle Favoriten", "favall"))
        rows = root.rowCount() - 1
        self.setVisible(rows > 0)
        self.setFixedHeight(27 + min(rows, 8) * ROW_H + 4)

    def set_favorites(self, paths):
        self.favorites = list(dict.fromkeys(p for p in paths if isinstance(p, str) and p))
        self.refresh()

    def index_of(self, path):
        for i in range(1, self.folders.rowCount()):
            idx = self.folders.index(i, 0)
            if idx.data(PATH) and same_path(idx.data(PATH), path):
                return idx
        return QModelIndex()

    def go_up(self):
        path = self.currentIndex().data(PATH)
        if path:
            self.up_requested.emit(os.path.dirname(path))
