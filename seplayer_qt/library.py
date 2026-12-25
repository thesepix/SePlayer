"""Ordnerbaum (Bibliothek) mit A–Z-Leiste und die Playlists der Seitenleiste, mit derselben Bedienung.

Regeln (Nutzerwunsch, HANDOVER „Baum-Bedienung“): Navigieren ändert nie die Wiedergabe, Enter spielt
den Ordner, Rücktaste geht eine Ebene höher, immer alphabetisch, beim Durchlaufen mit Tasten wird nur
der Ordner geladen, bei dem man stehen bleibt.
"""
import os
import sys
import time
import unicodedata

from PySide6.QtCore import (QDir, QEvent, QItemSelectionModel, QModelIndex, QPersistentModelIndex, QPoint, QPointF, QRectF,
                            QSize, QStorageInfo, Qt, QTimer, Signal)
from PySide6.QtGui import QPainter, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QAbstractItemView, QStyledItemDelegate, QTreeView, QWidget

from . import theme
from .checkview import draw_mark

MARK_W = 26           # Platz für den Ampelpunkt rechts
KEY_DELAY_MS = 180   # Pfeiltasten: erst laden, wenn man stehen bleibt
ALL_DELAY_MS = 700   # „Alle“ lädt rekursiv — nicht beim bloßen Vorbeilaufen
TYPE_RESET_S = 0.9
INDENT = 15
ROW_H = 25

KIND = Qt.UserRole + 1   # head | playlist | dir | all
PATH = Qt.UserRole + 2
LIST_ID = Qt.UserRole + 3  # nur bei Playlists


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


def _order(path):
    return os.path.basename(path).casefold(), path


def list_subfolders(path):
    """Sichtbare Unterordner, alphabetisch ohne Groß-/Kleinschreibung. OSError, wenn nicht lesbar."""
    out = []
    with os.scandir(path) as it:
        for e in it:
            try:
                if e.is_dir() and not _hidden(e):
                    out.append(e.path)
            except OSError:
                continue
    return sorted(out, key=_order)


def subfolders(path):
    try:
        return list_subfolders(path)
    except OSError:
        return []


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


    def known_dirs(self):
        """Ordner, deren Unterordner der Baum schon kennt (aufgeklappt oder wegen des Pfeils nachgesehen)."""
        return list(self._has_sub)

    def _find(self, path):
        """Index eines schon eingelesenen Ordners, ohne etwas nachzuladen oder aufzuklappen."""
        for i in range(self.rowCount()):
            idx = self.index(i, 0)
            while idx.data(KIND) == "dir" and _inside(path, idx.data(PATH)):
                if same_path(idx.data(PATH), path):
                    return idx
                idx = next((c for c in (self.index(r, 0, idx) for r in range(1, super(FolderModel, self).rowCount(idx)))
                            if _inside(path, c.data(PATH))), QModelIndex())
        return QModelIndex()

    def sync(self, path, subs):
        """Unterordner eines eingelesenen Ordners angleichen; alles andere bleibt, wie es ist."""
        self._has_sub[path] = bool(subs)
        if path not in self._filled:
            return
        idx = self._find(path)
        if not idx.isValid():
            return
        item, want = self.itemFromIndex(idx), set(subs)
        names = {_norm(p) for p in subs}  # nur Groß-/Kleinschreibung geändert: alter Eintrag muss trotzdem weg
        have = [item.child(r).data(PATH) for r in range(1, item.rowCount())]
        for r in range(len(have), 0, -1):  # von hinten, Zeile 0 ist „Alle“
            gone = have[r - 1]
            if gone not in want and (_norm(gone) in names or not os.path.isdir(gone)):  # ausdrücklich gewählte versteckte bleiben
                for known in [k for k in self._has_sub if _inside(k, gone)]:
                    del self._has_sub[known]
                    self._filled.discard(known)
                item.removeRow(r)
        have = set(have)
        new = [p for p in subs if p not in have]
        if new and not item.rowCount():
            item.appendRow(make_item("Alle", "all", path))
        for p in new:
            r = next((r for r in range(1, item.rowCount()) if _order(item.child(r).data(PATH)) > _order(p)),
                     item.rowCount())
            item.insertRow(r, [make_item(display_name(p), "dir", p)])
        if item.rowCount() == 1:
            item.removeRow(0)
        self._has_sub[path] = item.rowCount() > 0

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


MOVES = {Qt.Key_Up: QAbstractItemView.MoveUp, Qt.Key_Down: QAbstractItemView.MoveDown,
         Qt.Key_PageUp: QAbstractItemView.MovePageUp, Qt.Key_PageDown: QAbstractItemView.MovePageDown,
         Qt.Key_Home: QAbstractItemView.MoveHome, Qt.Key_End: QAbstractItemView.MoveEnd}


class _Delegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(60, 27 if index.data(KIND) == "head" else ROW_H)


class FolderTree(QTreeView):
    chosen = Signal(str, bool)          # Pfad, rekursiv — Titel anzeigen
    play_requested = Signal(str, bool)  # Enter: Titel abspielen
    playlist_chosen = Signal(str, bool)  # Playlist-ID, True = abspielen
    focus_list = Signal()
    toggle_play = Signal()
    mark_clicked = Signal(str)          # Ampelpunkt angeklickt
    leave = Signal(int)                 # -1/+1: mit ↑/↓ über den Rand in den Nachbarbereich

    def __init__(self, parent=None):
        super().__init__(parent)
        self.folders = FolderModel(self)
        self.loved = lambda path: False  # ist dieser Ordner ein Lieblingsalbum? setzt das Fenster
        self.mark_of = lambda path: (None, False, False)  # Farbe, Ring statt Punkt, anklickbar; setzt das Fenster
        self._hover = QModelIndex()
        self._pressed = QPersistentModelIndex()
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

    def sync(self, changed):
        """Auf der Platte hat sich etwas geändert ({Ordner: Unterordner}): Baum angleichen, ohne dass er
        zuklappt oder springt. War der gewählte Ordner dabei und ist weg, geht es zum nächsten darüber."""
        cur = self.currentIndex()
        path, selected = cur.data(PATH), self.selectionModel().hasSelection()
        kept = QPersistentModelIndex(cur)
        bar, before = self.verticalScrollBar(), self.indexAt(QPoint(2, 2))
        top, offset = QPersistentModelIndex(before), self.visualRect(before).y()
        self._hover = QModelIndex()
        self._quiet = True
        for folder, subs in changed.items():
            self.folders.sync(folder, subs)
        self._quiet = False
        if top.isValid():  # oben dazugekommene Ordner sollen die sichtbaren nicht verschieben
            bar.setValue(bar.value() + self.visualRect(QModelIndex(top)).y() - offset)
        if path and not kept.isValid():
            while not os.path.isdir(path) and os.path.dirname(path) != path:
                path = os.path.dirname(path)
            if selected and os.path.isdir(path):
                self.select_path(path)
                self.chosen.emit(path, False)
            else:
                self._quiet = True
                self.selectionModel().clear()
                self._quiet = False
        self.viewport().update()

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

    def jump(self, letter, root=None):
        """Zum ersten Ordner mit diesem Buchstaben direkt unter `root` (sonst: neben dem markierten).
        Gibt es keinen, zum nächsten danach. Lädt nichts."""
        base = self.index_of(root) if root else self.currentIndex().parent()
        if base.isValid():
            self.folders.fetchMore(base)
            self.expand(base)
        rows = [self.folders.index(r, 0, base) for r in range(self.folders.rowCount(base))]
        rows = [i for i in rows if i.data(KIND) == "dir"]

        def first(idx):
            c = unicodedata.normalize("NFKD", idx.data())[:1].upper()
            return c if "A" <= c <= "Z" else "#" if not c.isalpha() else "Z~"
        target = next((i for i in rows if first(i) == letter or (letter != "#" and first(i) > letter and first(i) != "#")),
                      rows[-1] if rows else None)
        if target is not None:
            self._select_quietly(target)
            self.scrollTo(target, QAbstractItemView.PositionAtTop)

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
            self._timer.start(ALL_DELAY_MS if current.data(KIND) == "all" else KEY_DELAY_MS)
        else:
            self._timer.start(0)

    def load_current(self):
        self._timer.stop()
        idx = self.currentIndex()
        kind, path = idx.data(KIND), idx.data(PATH)
        if self._choose_special(idx, False):
            return
        if path:
            self.chosen.emit(path, kind == "all")

    def _choose_special(self, idx, enter):
        kind = idx.data(KIND)
        if kind == "playlist":
            self.playlist_chosen.emit(idx.data(LIST_ID), enter)
        else:
            return False
        return True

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

    def _unfold(self, idx):
        """Aufklappen; passen die Unterordner nicht mehr ins Fenster, rückt der Ordner nach oben."""
        if self.isExpanded(idx):
            return
        self.expand(idx)
        last = self.folders.index(self.folders.rowCount(idx) - 1, 0, idx)
        if last.isValid() and self.visualRect(last).bottom() > self.viewport().height():
            self.scrollTo(idx, QAbstractItemView.PositionAtTop)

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
                if not self._choose_special(cur, True) and cur.data(PATH):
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
                    self._unfold(cur)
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
            if key in MOVES:  # selbst bewegen: ist die Zeile weiter eingerückt als der Baum breit, verliert Qt die Auswahl
                self._move_to(self.moveCursor(MOVES[key], Qt.NoModifier))
                return
        self._by_key = True
        super().keyPressEvent(event)
        self._by_key = False

    def _row_above(self, idx):
        above = self.indexAbove(idx)
        while above.data(KIND) == "head":
            above = self.indexAbove(above)
        return above

    def enter_from(self, direction):
        """Fokus kommt mit ↓ (+1) von oben oder mit ↑ (-1) von unten."""
        rows = [r for r in range(self.folders.rowCount()) if self.folders.index(r, 0).data(KIND) != "head"]
        idx = self.folders.index(rows[0 if direction > 0 else -1], 0) if rows else QModelIndex()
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

    def _mark_hit(self, idx, pos):
        return idx.data(KIND) == "dir" and pos.x() > self.viewport().width() - MARK_W and self.mark_of(idx.data(PATH))[2]

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return  # Rechtsklick öffnet nur das Menü, er lädt keinen Ordner
        idx = self.indexAt(event.position().toPoint())
        if self._mark_hit(idx, event.position()):  # markiert nur, lädt keinen Ordner
            self._pressed = QPersistentModelIndex()
            self.mark_clicked.emit(idx.data(PATH))
            return
        self._pressed = QPersistentModelIndex(idx)
        if idx.isValid() and self._branch_hit(idx, event.position()):
            if self.isExpanded(idx):
                self.collapse(idx)
            elif self.folders.check_children(idx):
                self._unfold(idx)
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
        if event.button() != Qt.LeftButton or not idx.isValid() or QPersistentModelIndex(idx) != self._pressed:
            if event.button() == Qt.LeftButton and self._mark_hit(idx, event.position()):
                self.mark_clicked.emit(idx.data(PATH))  # schnell zweimal geklickt: zwei Schritte weiter
            return  # nach dem Aufklappen kann unter der Maus schon ein anderer Ordner liegen
        if self._branch_hit(idx, event.position()):
            self.mousePressEvent(event)
        elif self.folders.check_children(idx):
            self._unfold(idx)  # nur auf-, nie zuklappen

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
        theme.draw_icon(p, {"dir": "folder", "playlist": "playlist"}.get(kind, "all"), QRectF(x + 3, cy - 8, 16, 16), c["dim"])
        p.setPen(theme.color("dim" if kind == "all" and not selected else "fg"))
        text = QRectF(x + 25, row.y(), row.right() - x - 35, row.height())
        if kind == "dir":
            mark, ring, clickable = self.mark_of(index.data(PATH))
            hover = clickable and index == self._hover
            if mark or clickable:  # leerer Kreis: hier lässt sich markieren
                p.setOpacity(1 if mark or hover else 0.4)
                draw_mark(p, QPointF(row.right() - MARK_W / 2 - 1, cy), mark, 10, ring)
                p.setOpacity(1)
                p.setPen(theme.color("fg"))
                text.setWidth(text.width() - MARK_W + 8)
        loved = kind == "dir" and self.loved(index.data(PATH))
        if loved:
            text.setWidth(text.width() - 18)
        shown = p.fontMetrics().elidedText(index.data(), Qt.ElideRight, int(text.width()))
        p.drawText(text, Qt.AlignVCenter, shown)
        if loved:
            theme.draw_icon(p, "heart_on", QRectF(text.x() + p.fontMetrics().horizontalAdvance(shown) + 5, cy - 7, 14, 14),
                            c["heart"])
        p.restore()


class PlaylistList(FolderTree):
    """Playlists links in der Leiste, zum Auf- und Zuklappen; Bedienung wie im Baum, Höhe nach Inhalt."""

    folded = Signal(bool)

    def __init__(self, parent=None):
        self.playlists, self.closed = [], False
        super().__init__(parent)
        self.setAccessibleName("Playlists")

    def build(self):
        self._hover = QModelIndex()
        self.folders.forget()
        root = self.folders.invisibleRootItem()
        if self.playlists:
            root.appendRow(make_item(f"Playlists ({len(self.playlists)})  ▸" if self.closed else "Playlists  ▾", "head"))
        for p in [] if self.closed else self.playlists:
            item = make_item(p.name, "playlist")
            item.setData(p.id, LIST_ID)
            item.setToolTip(f"{p.name}: {p.count} Titel")
            root.appendRow(item)
        self.setVisible(root.rowCount() > 0)

    def set_playlists(self, playlists):
        if playlists != self.playlists:
            self.playlists = playlists
            self.refresh()

    def set_closed(self, closed):
        if closed != self.closed:
            self.closed = closed
            self.refresh()
            self.folded.emit(closed)

    def refresh(self):
        cur, scroll = self.currentIndex(), self.verticalScrollBar().value()
        list_id, selected = cur.data(LIST_ID), self.selectionModel().hasSelection()
        super().refresh()
        if selected and list_id:
            for i in range(self.folders.rowCount()):
                idx = self.folders.index(i, 0)
                if idx.data(LIST_ID) == list_id:
                    self._select_quietly(idx)
        self.verticalScrollBar().setValue(scroll)

    def mousePressEvent(self, event):
        idx = self.indexAt(event.position().toPoint())
        if event.button() == Qt.LeftButton and idx.data(KIND) == "head":
            self.set_closed(not self.closed)
        else:
            super().mousePressEvent(event)

    def index_of(self, _path):
        return QModelIndex()


class LetterBar(QWidget):
    """A–Z neben dem Baum: klicken oder ziehen springt zum ersten Ordner mit diesem Buchstaben."""

    jump = Signal(str)
    LETTERS = "#ABCDEFGHIJKLMNOPQRSTUVWXYZ"

    def __init__(self):
        super().__init__()
        self.setFixedWidth(20)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName("Zum Buchstaben springen")
        self._at = None

    def letter_at(self, y):
        return self.LETTERS[max(0, min(len(self.LETTERS) - 1, int(y * len(self.LETTERS) / max(1, self.height()))))]

    def _go(self, event):
        letter = self.letter_at(event.position().y())
        if letter != self._at:
            self._at = letter
            self.jump.emit(letter)
            self.update()

    def mousePressEvent(self, event):
        self._at = None
        self._go(event)

    def mouseMoveEvent(self, event):
        self._go(event)

    def paintEvent(self, _event):
        p = QPainter(self)
        step = self.height() / len(self.LETTERS)
        font = self.font()
        font.setPixelSize(max(7, min(11, int(step))))
        p.setFont(font)
        for i, letter in enumerate(self.LETTERS):
            p.setPen(theme.color("acc" if letter == self._at else "dim"))
            p.drawText(QRectF(0, i * step, self.width(), step), Qt.AlignCenter, letter)
