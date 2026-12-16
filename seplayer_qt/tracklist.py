"""Titelliste: zeichnet Zeilen und Sterne, Klick-Bewertung, Bearbeiten in der Zelle, Tasten."""
import time

from PySide6.QtCore import QEvent, QItemSelectionModel, QPersistentModelIndex, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QHeaderView, QLineEdit,
                               QStyledItemDelegate, QTableView)

from . import theme
from .models import COLUMN_IDS, COLUMNS, DEFAULT_VISIBLE, EDITABLE, RATING_COL, RIGHT_ALIGNED, TITLE_COL
from .stars import paint_stars, stars_from_x, stars_rect

ROW_H = 26
PAD = 10
DOUBLE_CLICK_SLACK = 16  # so weit darf die Maus zwischen zwei Klicks verrutschen (Qt erlaubt nur 4)
EDIT_DELAY = 900         # ms Stillhalten nach einem Klick auf die markierte Zeile, dann wird bearbeitet
EDIT_SLACK = 3
FLEX_MIN = 70
FLEX_COLS = [COLUMN_IDS.index(c) for c in ("title", "artist", "album", "comment", "filename", "path")]


class RowDelegate(QStyledItemDelegate):
    def paint(self, p, option, index):
        view, row, rect = self.parent(), index.row(), option.rect
        col = COLUMN_IDS[index.column()]
        selected = view.selectionModel().isRowSelected(row)
        focused = view.hasFocus() or view.state() == QAbstractItemView.EditingState
        hover = row == view.hover_row
        if selected:
            p.fillRect(rect, theme.color("sel" if focused else "sel_idle"))
        elif hover:
            p.fillRect(rect, theme.color("hover"))
        if col == "rating":
            self._paint_rating(p, index, selected, hover, focused)
            return
        playing = view.model().is_playing(row)
        if playing:
            name = "acc_sel" if selected and focused else "acc"
        elif col in ("title", "artist"):
            name = "fg"
        else:
            name = "sel_dim" if selected and focused else "dim"
        p.save()
        p.setPen(theme.color(name))
        if playing and col == "title":
            font = QFont(p.font())
            font.setBold(True)
            p.setFont(font)
        r = rect.adjusted(PAD, 0, -PAD, 0)
        text = " ".join(str(index.data() or "").split())  # mehrzeilige Kommentare in eine Zeile
        p.drawText(r, (Qt.AlignRight if col in RIGHT_ALIGNED else Qt.AlignLeft) | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(text, Qt.ElideRight, r.width()))
        p.restore()

    def _paint_rating(self, p, index, selected, hover, focused):
        view = self.parent()
        rect = stars_rect(view.visualRect(index))
        rating = int(index.data(Qt.EditRole) or 0)
        off = theme.color(("sel_off" if focused else "idle_off") if selected else "off")
        if hover and view.hover_stars:
            paint_stars(p, rect, view.hover_stars, theme.color("star_hover"), off)
        elif rating or hover or selected:  # unbewertet: ruhig bleiben, bis man hinzeigt
            paint_stars(p, rect, rating, theme.color("star"), off)

    def createEditor(self, parent, option, index):
        if index.column() == RATING_COL:
            return None
        editor = QLineEdit(parent)
        editor.setObjectName("cell")
        return editor

    def updateEditorGeometry(self, editor, option, index):
        editor.setGeometry(option.rect)


class Header(QHeaderView):
    """Spaltenköpfe mit kleinem Sortierpfeil über der Überschrift (verdeckt nie den Text)."""

    def __init__(self, parent):
        super().__init__(Qt.Horizontal, parent)
        self.setSectionsClickable(True)

    def paintSection(self, p, rect, section):
        super().paintSection(p, rect, section)
        if section == self.sortIndicatorSection():
            up = self.sortIndicatorOrder() == Qt.AscendingOrder
            x, y, d = rect.center().x(), rect.top() + 4.0, 1.5 if up else -1.5
            p.save()
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(theme.color("acc"), 1.4))
            p.drawPolyline([QPointF(x - 4, y + d), QPointF(x, y - d), QPointF(x + 4, y + d)])
            p.restore()


class TrackTable(QTableView):
    play_row = Signal(int)           # Zeile in der angezeigten Reihenfolge
    rate_clicked = Signal(int, int)  # Zeile, Sterne
    focus_tree = Signal()
    toggle_play = Signal()

    def __init__(self, proxy, parent=None):
        super().__init__(parent)
        self.hover_row, self.hover_stars = -1, 0
        self._typed, self._typed_at = "", 0.0
        self._hint = ""
        self._fitting = False
        self._weights = {}
        self._press_row = self._clear_row = -1
        self._clear_timer = QTimer(self, singleShot=True)
        self._clear_timer.timeout.connect(lambda: self.rate_clicked.emit(self._clear_row, 0))
        self._click_row, self._click_pos, self._click_at = -1, QPointF(), 0.0
        self._focus_at = 0.0
        self._edit_index, self._edit_pos, self._arm_edit = QPersistentModelIndex(), QPointF(), False
        self._edit_timer = QTimer(self, singleShot=True)
        self._edit_timer.timeout.connect(self._edit_after_wait)
        self.setModel(proxy)
        proxy.modelReset.connect(self._clear_timer.stop)
        proxy.layoutChanged.connect(self._clear_timer.stop)
        proxy.modelReset.connect(self._edit_timer.stop)
        proxy.layoutChanged.connect(self._edit_timer.stop)
        self.setItemDelegate(RowDelegate(self))
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        # Qt soll nie selbst bearbeiten: das machen F2, Rechtsklick und Klicken-und-Stillhalten (edit_cell)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setTabKeyNavigation(False)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setAccessibleName("Titelliste")
        vh = self.verticalHeader()
        vh.hide()
        vh.setMinimumSectionSize(ROW_H)
        vh.setDefaultSectionSize(ROW_H)
        hh = Header(self)
        self.setHorizontalHeader(hh)
        hh.setSectionsMovable(True)
        hh.setHighlightSections(False)
        hh.setMinimumSectionSize(40)
        hh.setSectionResizeMode(QHeaderView.Interactive)
        hh.setContextMenuPolicy(Qt.CustomContextMenu)
        hh.sectionResized.connect(self._on_section_resized)
        self.reset_columns()
        self.setSortingEnabled(True)
        self.sortByColumn(0, Qt.AscendingOrder)

    # ---------- Spalten: die Textspalten teilen sich immer die ganze Breite ----------
    def reset_columns(self):
        hh = self.horizontalHeader()
        self._fitting = True
        for i, (cid, _label, width) in enumerate(COLUMNS):
            hh.moveSection(hh.visualIndex(i), i)
            self.setColumnHidden(i, cid not in DEFAULT_VISIBLE)
            self.setColumnWidth(i, width)
        self._fitting = False
        self._weights = {i: float(COLUMNS[i][2]) for i in FLEX_COLS}
        self.fit_columns()

    def take_widths(self):
        """Nach dem Wiederherstellen: aktuelle Breiten sind die neuen Verhältnisse."""
        for i in FLEX_COLS:
            if not self.isColumnHidden(i):
                self._weights[i] = float(self.columnWidth(i))
        self.fit_columns()

    def fit_columns(self, keep=None):
        """Freie Breite nach Verhältnis verteilen; `keep` (gerade gezogene Spalte) bleibt, wie sie ist."""
        visible = [i for i in range(len(COLUMNS)) if not self.isColumnHidden(i)]
        flex = [i for i in visible if i in self._weights and i != keep]
        if self._fitting or not flex:
            return
        free = self.viewport().width() - sum(self.columnWidth(i) for i in visible if i not in flex)
        total = sum(self._weights[i] for i in flex)
        self._fitting = True
        for n, i in enumerate(flex):
            width = free if n == len(flex) - 1 else round(free * self._weights[i] / total)
            total -= self._weights[i]
            width = max(FLEX_MIN, width)
            free -= width
            self.setColumnWidth(i, width)
        self._fitting = False

    def _on_section_resized(self, section, old, new):
        if not self._fitting and old and new:
            QTimer.singleShot(0, lambda: self._user_resized(section))

    def _user_resized(self, section):
        self.fit_columns(keep=section)
        for i in FLEX_COLS:
            if not self.isColumnHidden(i):
                self._weights[i] = float(self.columnWidth(i))

    def set_column_visible(self, col, visible):
        self._fitting = True
        self.setColumnHidden(col, not visible)
        if visible and self.columnWidth(col) < 20:
            self.setColumnWidth(col, COLUMNS[col][2])
        self._fitting = False
        self.fit_columns()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_columns()

    # ---------- Auswahl ----------
    def selected_rows(self):
        return sorted(i.row() for i in self.selectionModel().selectedRows())

    def select_only(self, row):
        idx = self.model().index(row, TITLE_COL)
        self.selectionModel().setCurrentIndex(idx, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        self.scrollTo(idx)

    def edit_cell(self, index):
        """Zelle bearbeiten; in nicht änderbaren Spalten (Dauer, Pfad …) den Titel der Zeile."""
        if index.isValid():
            index = self.editable_index(index)
            self.scrollTo(index)
            self.selectionModel().setCurrentIndex(index, QItemSelectionModel.NoUpdate)
            self.edit(index)

    def editable_index(self, index):
        if COLUMN_IDS[index.column()] in EDITABLE and not self.isColumnHidden(index.column()):
            return index
        return index.siblingAtColumn(TITLE_COL)

    def take_focus(self):
        self.setFocus()
        if not self.selected_rows() and self.model().rowCount():
            self.select_only(0)

    # ---------- Tasten ----------
    def keyPressEvent(self, event):
        self._edit_timer.stop()
        key, mods = event.key(), event.modifiers() & ~Qt.KeypadModifier
        if self.state() != QAbstractItemView.EditingState and mods == Qt.NoModifier:
            if key == Qt.Key_F2:  # selbst behandelt: unter macOS kennt Qt F2 nicht als Bearbeiten-Taste
                self.edit_cell(self.currentIndex())
                return
            if key in (Qt.Key_Return, Qt.Key_Enter):
                rows = self.selected_rows()
                if rows:
                    self.play_row.emit(rows[0])
                return
            if key in (Qt.Key_Left, Qt.Key_Backspace):
                self.focus_tree.emit()
                return
            if key == Qt.Key_Right:
                return
            if key == Qt.Key_Space and time.monotonic() - self._typed_at > 0.9:
                self.toggle_play.emit()
                return
        super().keyPressEvent(event)

    def focusNextPrevChild(self, next_):
        if self.state() == QAbstractItemView.EditingState:
            return super().focusNextPrevChild(next_)
        self.focus_tree.emit()
        return True

    def keyboardSearch(self, text):
        """Buchstaben tippen springt zum nächsten Titel."""
        now = time.monotonic()
        self._typed = (self._typed if now - self._typed_at <= 0.9 else "") + text.casefold()
        self._typed_at = now
        needle = self._typed[0] if len(set(self._typed)) == 1 else self._typed
        model, n = self.model(), self.model().rowCount()
        rows = self.selected_rows()
        start = rows[0] + (len(needle) == 1) if rows else 0
        for k in range(n):
            row = (start + k) % n
            if str(model.index(row, TITLE_COL).data() or "").casefold().startswith(needle):
                self.select_only(row)
                return

    # ---------- Maus: Sterne und Zeilen-Hervorhebung ----------
    def _stars_at(self, pos):
        """(Zeile, Sterne) unter der Maus oder (-1, 0)."""
        idx = self.indexAt(pos.toPoint())
        if idx.isValid() and idx.column() == RATING_COL:
            rect = stars_rect(self.visualRect(idx))
            if rect.adjusted(-6, -5, 4, 5).contains(pos):
                return idx.row(), stars_from_x(rect, pos.x())
        return -1, 0

    def _set_hover(self, row, stars):
        if (row, stars) != (self.hover_row, self.hover_stars):
            old, self.hover_row, self.hover_stars = self.hover_row, row, stars
            for r in {old, row} - {-1}:
                self.viewport().update(QRect(0, self.rowViewportPosition(r), self.viewport().width(), ROW_H))

    def mouseMoveEvent(self, event):
        if self._press_row >= 0:
            return  # auf einem Stern gedrückt: keine Auswahl aufziehen
        if (event.position() - self._edit_pos).manhattanLength() > EDIT_SLACK:
            self._cancel_edit()
        self._set_hover(self.indexAt(event.position().toPoint()).row(), self._stars_at(event.position())[1])
        super().mouseMoveEvent(event)

    def viewportEvent(self, event):
        if event.type() == QEvent.Leave:
            self._set_hover(-1, 0)
            self._cancel_edit()
        return super().viewportEvent(event)

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self._edit_timer.stop()
        if dy and self.hover_row >= 0:
            self.hover_row, self.hover_stars = -1, 0
            self.viewport().update()

    # Ein Klick auf eine Zeile, die schon allein markiert ist, und danach Stillhalten öffnet das Feld.
    # Jede Bewegung, Taste oder jeder weitere Klick bricht das ab; Durchklicken bearbeitet also nie.
    def _cancel_edit(self):
        self._arm_edit = False
        self._edit_timer.stop()

    def _edit_after_wait(self):
        idx = self._edit_index
        if idx.isValid() and self.hasFocus() and self.selected_rows() == [idx.row()]:
            self.edit_cell(self.model().index(idx.row(), idx.column()))

    def _is_second_click(self, row, pos):
        """Eigene Doppelklick-Erkennung: Qt verliert ihn, wenn die Maus leicht verrutscht. Die Zeit zählt ab
        dem Ende der Verarbeitung des ersten Klicks, damit eine kurze Denkpause des Programms nicht stört."""
        return (row >= 0 and row == self._click_row
                and (pos - self._click_pos).manhattanLength() <= DOUBLE_CLICK_SLACK
                and (time.monotonic() - self._click_at) * 1000 <= QApplication.doubleClickInterval())

    def mousePressEvent(self, event):
        self._cancel_edit()
        row, stars = self._stars_at(event.position())
        if stars and event.button() == Qt.LeftButton and event.modifiers() == Qt.NoModifier:
            self.setFocus()
            self.select_only(row)
            self._press_row, self._click_row = row, -1
            return
        if event.button() == Qt.RightButton:
            row = self.indexAt(event.position().toPoint()).row()
            if row >= 0 and row not in self.selected_rows():
                self.select_only(row)
            return
        pos, idx = event.position(), self.indexAt(event.position().toPoint())
        row = idx.row()
        plain = event.button() == Qt.LeftButton and event.modifiers() == Qt.NoModifier
        second = plain and self._is_second_click(row, pos)
        arm = (plain and not second and idx.isValid() and COLUMN_IDS[idx.column()] in EDITABLE
               and self.state() != QAbstractItemView.EditingState and self.selected_rows() == [row]
               and self.hasFocus() and time.monotonic() - self._focus_at > 0.5)  # nicht beim Klick ins Fenster
        super().mousePressEvent(event)
        self._arm_edit, self._edit_index, self._edit_pos = arm, QPersistentModelIndex(idx), pos
        self._click_row, self._click_pos = row if plain and not second else -1, pos
        self._click_at = time.monotonic()
        if second:
            self.play_row.emit(row)

    def mouseReleaseEvent(self, event):
        pressed, self._press_row = self._press_row, -1
        if pressed < 0:
            super().mouseReleaseEvent(event)
            if self._arm_edit:
                self._arm_edit = False
                self._edit_timer.start(max(EDIT_DELAY, QApplication.doubleClickInterval() + 300))
            return
        row, stars = self._stars_at(event.position())
        if row != pressed:
            return
        if stars == int(self.model().index(row, RATING_COL).data(Qt.EditRole) or 0):
            # letzter goldener Stern: löschen — verzögert, damit ein Doppelklick nicht löscht
            self._clear_row = row
            self._clear_timer.start(min(400, QApplication.doubleClickInterval()))
        else:
            self.rate_clicked.emit(row, stars)

    def mouseDoubleClickEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        self._clear_timer.stop()
        self._cancel_edit()
        self._click_row = -1
        idx = self.indexAt(event.position().toPoint())
        if idx.column() != RATING_COL:
            super().mouseDoubleClickEvent(event)
        if idx.isValid():
            self.play_row.emit(idx.row())

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self._focus_at = time.monotonic()
        self.viewport().update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self._cancel_edit()
        self.viewport().update()

    # ---------- Hinweis bei leerer Liste ----------
    def set_hint(self, text):
        self._hint = text
        self.viewport().update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._hint and not self.model().rowCount():
            p = QPainter(self.viewport())
            p.setPen(theme.color("dim"))
            p.drawText(QRectF(self.viewport().rect()), Qt.AlignCenter | Qt.TextWordWrap, self._hint)
