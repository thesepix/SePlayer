"""Titelliste: zeichnet Zeilen und Sterne, Klick-Bewertung, Bearbeiten in der Zelle, Tasten."""
import time

from PySide6.QtCore import (QEvent, QItemSelection, QItemSelectionModel, QPersistentModelIndex, QPointF, QRect,
                            QRectF, Qt, QTimer, Signal)
from PySide6.QtGui import QFont, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QHeaderView, QLineEdit,
                               QStyledItemDelegate, QTableView)

from . import theme
from .models import (COLUMN_IDS, COLUMNS, DEFAULT_VISIBLE, DJ_COL, EDITABLE, GENRE_COL, OLD_STARS, RATING_COL,
                     RIGHT_ALIGNED, TITLE_COL)
from .stars import STAR_GAP, paint_stars, stars_from_x, stars_rect

ROW_H = 26
PAD = 10
DOUBLE_CLICK_SLACK = 16  # so weit darf die Maus zwischen zwei Klicks verrutschen (Qt erlaubt nur 4)
CLEARABLE = {"comment": "Kommentar", "dj": "DJ-Tags", "genre": "Genre"}  # lässt sich mit Entf löschen
EDIT_DELAY = 200         # ms Stillhalten nach einem Klick, dann wird das Feld bearbeitet: in der schon markierten Zeile …
EDIT_DELAY_NEW = 500     # … und in einer, die der Klick erst markiert hat (Durchklicken soll nichts öffnen)
EDIT_SLACK = 8           # so weit darf die Maus dabei zittern
SCROLL_MS = 30           # Takt des Mitscrollens, wenn man beim Markieren über den Rand zieht
FLEX_MIN = 70
ROOMY = 105              # so breit sollen Textspalten neben dem Mix-Plan mindestens sein
FLEX_COLS = [COLUMN_IDS.index(c) for c in ("title", "artist", "album", "comment", "genre", "filename", "path", "dj", "label")]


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
        if col == "title" and view.collected:
            r.setRight(view.plus_rect(index).left() - 4)
            self._paint_plus(p, view, index, row, selected and focused, hover)
            p.setPen(theme.color(name))
        text = " ".join(str(index.data() or "").split())  # mehrzeilige Kommentare in eine Zeile
        p.drawText(r, (Qt.AlignRight if col in RIGHT_ALIGNED else Qt.AlignLeft) | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(text, Qt.ElideRight, r.width()))
        p.restore()

    @staticmethod
    def _paint_plus(p, view, index, row, strong, hover):
        box = QRectF(view.plus_rect(index))
        box = QRectF(box.center().x() - 10, box.center().y() - 10, 20, 20)
        if view.collected(row):
            theme.draw_icon(p, "check", box, theme.colors["acc_sel" if strong else "acc"])
        else:
            theme.draw_icon(p, "plus", box, theme.colors["fg" if hover else "sel_dim" if strong else "dim"])

    def _paint_rating(self, p, index, selected, hover, focused):
        view = self.parent()
        rect = stars_rect(view.visualRect(index))
        rating = int(index.data(Qt.EditRole) or 0)
        off = theme.color(("sel_off" if focused else "idle_off") if selected else "off")
        if hover and view.hover_stars:
            paint_stars(p, rect, view.hover_stars, theme.color("star_hover"), off)
        elif rating or hover or selected:  # unbewertet: ruhig bleiben, bis man hinzeigt
            paint_stars(p, rect, rating, theme.color("star"), off)
        old = index.data(OLD_STARS)
        if old:  # Strich unter dem früheren Stern
            step = (rect.width() + STAR_GAP) / 5
            p.fillRect(QRectF(rect.x() + (old - 1) * step, rect.bottom() + 3, step - STAR_GAP, 2), theme.color("acc"))

    def createEditor(self, parent, option, index):
        if index.column() == RATING_COL:
            return None
        editor = QLineEdit(parent)
        editor.setObjectName("cell")
        return editor

    def eventFilter(self, editor, event):
        # Hat sich das Feld durch Stillhalten geöffnet, bleibt die Leertaste Wiedergabe/Pause, bis man tippt:
        # sonst würde sie den markierten Titel durch ein Leerzeichen ersetzen.
        view = self.parent()
        if view.edit_by_waiting and event.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick) \
                and event.button() == Qt.LeftButton and not editor.isModified() \
                and view.second_click_on_editor(QPointF(editor.mapToParent(event.position().toPoint()))):
            self.closeEditor.emit(editor, QStyledItemDelegate.NoHint)
            return True
        if view.edit_by_waiting and event.type() in (QEvent.KeyPress, QEvent.ShortcutOverride) \
                and event.key() == Qt.Key_Space and not editor.isModified():
            event.accept()
            if event.type() == QEvent.KeyPress:
                self.closeEditor.emit(editor, QStyledItemDelegate.NoHint)
                view.toggle_play.emit()
            return True
        return super().eventFilter(editor, event)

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
    dj_clicked = Signal(object)      # Bildschirmposition unter der Zelle; gilt für die markierten Titel
    genre_clicked = Signal(object)   # genauso für die Spalte „Genre“
    clear_asked = Signal(str)        # Entf in der Spalte Kommentar, DJ oder Genre; gilt für die markierten Titel
    take_out = Signal()        # Entf in einer Traktor-Liste
    collect_clicked = Signal(int)    # Plus/Häkchen einer Zeile
    focus_tree = Signal()
    toggle_play = Signal()

    def __init__(self, proxy, parent=None):
        super().__init__(parent)
        self.hover_row, self.hover_stars = -1, 0
        self.collected = None  # beim Sammeln: Zeile -> schon in der Playlist?
        self.arrange = None    # gesetzt: gezogene Zeilen lassen sich in der Liste fallen lassen: (Zeilen, vor welche Zeile)
        self._line = None      # dort landen sie
        self.setAcceptDrops(True)
        self.carry = None      # gesetzt: Ziehen an einem Titel trägt die markierten fort, statt zu markieren
        self._late_select = -1  # in mehrere markierte geklickt: erst beim Loslassen nur diese Zeile markieren
        self.compact, self._tucked = False, set()  # wenig Platz: diese Spalten sind vorübergehend weg
        self._on_plus = False  # dort gedrückt: bis zum Loslassen weder ziehen noch auswählen
        self._typed, self._typed_at = "", 0.0
        self._hint = ""
        self._fitting = False
        self._weights = {}
        self._press_row = self._clear_row = -1
        self._clear_timer = QTimer(self, singleShot=True)
        self._clear_timer.timeout.connect(lambda: self.rate_clicked.emit(self._clear_row, 0))
        self._click_row, self._click_pos, self._click_at = -1, QPointF(), 0.0
        self._active_at = 0.0
        self._edit_index, self._edit_pos, self._arm_edit = QPersistentModelIndex(), QPointF(), 0
        self.edit_by_waiting = False
        self._drag_from = None   # Zeile, in der die Maustaste gedrückt wurde; -1 = freie Fläche, None = kein Ziehen
        self._dragging, self._drag_pos = False, QPointF()
        self._drag_base, self._drag_range = QItemSelection(), None
        self._scroll_timer = QTimer(self, interval=SCROLL_MS)
        self._scroll_timer.timeout.connect(self._drag_scroll)
        self._edit_timer = QTimer(self, singleShot=True)
        self._edit_timer.timeout.connect(self._edit_after_wait)
        self.setModel(proxy)
        proxy.modelReset.connect(self._clear_timer.stop)
        proxy.layoutChanged.connect(self._clear_timer.stop)
        proxy.modelReset.connect(self._edit_timer.stop)
        proxy.layoutChanged.connect(self._edit_timer.stop)
        proxy.modelReset.connect(self._end_drag)
        proxy.layoutChanged.connect(self._end_drag)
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
        self._tucked.clear()
        self._fitting = True
        for i, (cid, _label, width) in enumerate(COLUMNS):
            hh.moveSection(hh.visualIndex(i), i)
            self.setColumnHidden(i, cid not in DEFAULT_VISIBLE)
            self.setColumnWidth(i, width)
        self._fitting = False
        self._weights = {i: float(COLUMNS[i][2]) for i in FLEX_COLS}
        self.show_bpm()
        self._tuck()

    def show_bpm(self):
        """Neben der Dauer, wo man es beim Durchsehen sucht."""
        hh, bpm, duration = self.horizontalHeader(), COLUMN_IDS.index("bpm"), COLUMN_IDS.index("duration")
        self.setColumnHidden(bpm, False)
        hh.moveSection(hh.visualIndex(bpm), hh.visualIndex(duration) + 1)
        self.fit_columns()

    def set_compact(self, on):
        """Neben dem Mix-Plan: was dort am wenigsten hilft, weicht, solange der Platz nicht reicht."""
        if on != self.compact:
            self.compact = on
            self._tuck()

    def _tuck(self):
        self._fitting = True
        for i in self._tucked:
            self.setColumnHidden(i, False)
        self._tucked.clear()
        for cid in ("bpm", "comment", "nr", "path", "filename", "bitrate", "size", "format", "catalog", "label", "genre", "disc", "year", "album"):
            shown = [i for i in range(len(COLUMNS)) if not self.isColumnHidden(i)]
            need = sum(ROOMY if i in FLEX_COLS else self.columnWidth(i) for i in shown)
            if not self.compact or need <= self.viewport().width():
                break
            i = COLUMN_IDS.index(cid)
            if i in shown:
                self.setColumnHidden(i, True)
                self._tucked.add(i)
        self._fitting = False
        self.fit_columns()

    def column_on(self, col):
        """So hat es der Nutzer eingestellt."""
        return not self.isColumnHidden(col) or col in self._tucked

    def take_widths(self):
        """Nach dem Wiederherstellen: aktuelle Breiten sind die neuen Verhältnisse."""
        for i in FLEX_COLS:
            if not self.isColumnHidden(i):
                self._weights[i] = float(self.columnWidth(i))
        self.fit_columns()

    def fit_columns(self):
        """Freie Breite nach Verhältnis verteilen."""
        visible = [i for i in range(len(COLUMNS)) if not self.isColumnHidden(i)]
        flex = [i for i in visible if i in self._weights]
        if self._fitting or not flex:
            return
        free = self.viewport().width() - sum(self.columnWidth(i) for i in visible if i not in flex)
        total = sum(self._weights[i] for i in flex)
        self._fitting = True
        # schmale zuerst: was sie wegen der Mindestbreite mehr bekommen, geben die breiten ab
        for n, i in enumerate(sorted(flex, key=self._weights.get)):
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
        """Der Rand folgt der Maus: den Platz gibt oder nimmt die nächste Spalte rechts, am rechten Ende links."""
        hh = self.horizontalHeader()
        shown = [i for i in map(hh.logicalIndex, range(hh.count())) if not self.isColumnHidden(i)]
        if section not in shown:
            return
        at = shown.index(section)
        order = [i for i in shown[at + 1:] + shown[:at][::-1] if i in self._weights] + [section]
        extra = sum(self.columnWidth(i) for i in shown) - self.viewport().width()
        self._fitting = True
        for i in order:
            width = self.columnWidth(i)
            new = max(FLEX_MIN if i in self._weights else hh.minimumSectionSize(), width - extra)
            if new < width or extra < 0:
                self.setColumnWidth(i, new)
                extra -= width - new
            if not extra:
                break
        self._fitting = False
        for i in FLEX_COLS:
            if not self.isColumnHidden(i):
                self._weights[i] = float(self.columnWidth(i))

    def set_column_visible(self, col, visible):
        self._fitting = True
        self._tucked.discard(col)
        self.setColumnHidden(col, not visible)
        if visible and self.columnWidth(col) < 20:
            self.setColumnWidth(col, COLUMNS[col][2])
        self._fitting = False
        self.fit_columns()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.compact:
            self._tuck()
        else:
            self.fit_columns()

    # ---------- Auswahl ----------
    def selected_rows(self):
        return sorted(i.row() for i in self.selectionModel().selectedRows())

    def select_only(self, row):
        idx = self.model().index(row, TITLE_COL)
        self.selectionModel().setCurrentIndex(idx, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        self.scrollTo(idx)

    def select_paths(self, paths, current, column):
        """Nach dem Austauschen der Liste dieselben Titel wieder markieren."""
        model, rows = self.model(), QItemSelection()
        for row in filter(lambda r: r >= 0, map(model.row_of_path, paths)):
            rows.merge(QItemSelection(model.index(row, 0), model.index(row, model.columnCount() - 1)),
                       QItemSelectionModel.Select)
        self.selectionModel().select(rows, QItemSelectionModel.ClearAndSelect)
        row = model.row_of_path(current) if current else -1
        if row >= 0:
            self.selectionModel().setCurrentIndex(model.index(row, column), QItemSelectionModel.NoUpdate)

    def edit_cell(self, index):
        """Zelle bearbeiten; in nicht änderbaren Spalten (Dauer, Pfad …) den Titel der Zeile."""
        self.edit_by_waiting = False
        if index.isValid():
            index = self.editable_index(index)
            self.scrollTo(index)
            self.selectionModel().setCurrentIndex(index, QItemSelectionModel.NoUpdate)
            if index.column() == GENRE_COL:
                self._ask_cell(index)
            else:
                self.edit(index)

    def _ask_cell(self, index):
        """DJ und Genre: Menü unter der Zelle, statt zu tippen. Mehrere markiert: gilt für alle."""
        if index.row() not in self.selected_rows():
            self.select_only(index.row())
        clicked = self.dj_clicked if index.column() == DJ_COL else self.genre_clicked
        clicked.emit(self.viewport().mapToGlobal(self.visualRect(index).bottomLeft()))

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
            if key == Qt.Key_Delete and self.arrange:
                self.take_out.emit()
                return
            if key == Qt.Key_Delete:
                column = self.currentIndex().column()
                if self.selected_rows() and COLUMN_IDS[column] in CLEARABLE and not self.isColumnHidden(column):
                    self.clear_asked.emit(COLUMN_IDS[column])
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

    def plus_rect(self, index):
        cell = self.visualRect(index.siblingAtColumn(TITLE_COL))
        return QRect(cell.right() - 33, cell.y(), 30, cell.height())

    def set_collected(self, collected):
        self.collected = collected
        self.viewport().update()

    def _plus_at(self, pos):
        idx = self.indexAt(pos.toPoint())
        if self.collected and idx.isValid() and idx.column() == TITLE_COL and self.plus_rect(idx).contains(pos.toPoint()):
            return idx.row()
        return -1

    def _set_hover(self, row, stars):
        if (row, stars) != (self.hover_row, self.hover_stars):
            old, self.hover_row, self.hover_stars = self.hover_row, row, stars
            for r in {old, row} - {-1}:
                self.viewport().update(QRect(0, self.rowViewportPosition(r), self.viewport().width(), ROW_H))

    def mouseMoveEvent(self, event):
        if self._on_plus and event.buttons() & Qt.LeftButton:
            return
        if self._drag_from is not None and event.buttons() & Qt.LeftButton:
            self._drag(event.position())
            return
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

    # ---------- Markieren durch Ziehen ----------
    # Selbst gemacht: Qt kann weder in der freien Fläche noch auf einem Stern anfangen, und beim
    # Mitscrollen am Rand bleibt seine Markierung stehen.
    def _drag(self, pos):
        if not self._dragging:
            moved = (pos - self._drag_pos).manhattanLength() >= QApplication.startDragDistance()
            if self._press_row >= 0:  # auf einem Stern gedrückt: erst in einer anderen Zeile ist es Markieren
                moved = self.rowAt(round(pos.y())) != self._press_row
            if not moved:
                return
            self._cancel_edit()
            if self.carry and self._drag_from >= 0:
                self._end_drag()
                self._press_row = self._click_row = self._late_select = -1
                self._set_hover(-1, 0)
                self.carry()
                return
            self._dragging, self._press_row, self._click_row = True, -1, -1
            self._set_hover(-1, 0)
            self.setState(QAbstractItemView.DragSelectingState)
            self._scroll_timer.start()
        self._drag_pos = pos
        self._drag_select()

    def _drag_select(self):
        """Alle Zeilen zwischen Anfang und Maus markieren (mit Strg zusätzlich zu den schon markierten)."""
        model, last = self.model(), self.model().rowCount() - 1
        row = self.rowAt(max(0, min(round(self._drag_pos.y()), self.viewport().height() - 1)))
        ends = [last + 1 if r < 0 else r for r in (self._drag_from, row)]
        first, until = min(ends), min(max(ends), last)
        if (first, until) == self._drag_range:
            return
        self._drag_range = first, until
        chosen = QItemSelection(self._drag_base)
        if first <= until:
            chosen.merge(QItemSelection(model.index(first, 0), model.index(until, model.columnCount() - 1)),
                         QItemSelectionModel.Select)
            self.selectionModel().setCurrentIndex(model.index(min(ends[1], last), TITLE_COL),
                                                  QItemSelectionModel.NoUpdate)
        self.selectionModel().select(chosen, QItemSelectionModel.ClearAndSelect)

    def _drag_scroll(self):
        y, height = self._drag_pos.y(), self.viewport().height()
        over = y if y < 0 else max(0, y - height + 4)
        if over:
            step = max(4, min(ROW_H * 3, abs(over) / 2))
            bar = self.verticalScrollBar()
            bar.setValue(bar.value() + round(step if over > 0 else -step))
            self._drag_select()

    def _end_drag(self):
        self._scroll_timer.stop()
        self._drag_from, self._dragging, self._drag_range = None, False, None

    def busy(self):
        """Gerade wird bearbeitet, gewartet oder gezogen: die Liste jetzt nicht austauschen."""
        return self.state() == QAbstractItemView.EditingState or self._drag_from is not None \
            or self._press_row >= 0 or self._edit_timer.isActive() or self._clear_timer.isActive()

    # Ein Klick und danach Stillhalten öffnet das angeklickte Feld. Jede echte Bewegung, jede Taste und
    # jeder weitere Klick bricht das ab; zügiges Durchklicken bearbeitet also nie.
    def _cancel_edit(self):
        self._arm_edit = 0
        self._edit_timer.stop()

    def _edit_after_wait(self):
        idx = self._edit_index
        if idx.isValid() and self.hasFocus() and self.selected_rows() == [idx.row()]:
            self.edit_cell(self.model().index(idx.row(), idx.column()))
            self.edit_by_waiting = True

    def _is_second_click(self, row, pos):
        """Eigene Doppelklick-Erkennung: Qt verliert ihn, wenn die Maus leicht verrutscht. Die Zeit zählt ab
        dem Ende der Verarbeitung des ersten Klicks, damit eine kurze Denkpause des Programms nicht stört."""
        return (row >= 0 and row == self._click_row
                and (pos - self._click_pos).manhattanLength() <= DOUBLE_CLICK_SLACK
                and (time.monotonic() - self._click_at) * 1000 <= QApplication.doubleClickInterval())

    def second_click_on_editor(self, pos):
        """Das Feld geht schneller auf, als ein langsamer Doppelklick dauert: Der zweite Klick trifft dann schon das Feld
        und heißt trotzdem Abspielen."""
        row = self.rowAt(round(pos.y()))
        if not self._is_second_click(row, pos):
            return False
        self._click_row = -1
        self.play_row.emit(row)
        return True

    def mousePressEvent(self, event):
        self._cancel_edit()
        plus = self._plus_at(event.position()) if event.button() == Qt.LeftButton else -1
        if plus >= 0:  # ändert die Markierung nicht, sonst gingen mehrere markierte Titel verloren
            self._click_row, self._on_plus = -1, True
            self.setFocus()
            self.collect_clicked.emit(plus)
            return
        row, stars = self._stars_at(event.position())
        if stars and event.button() == Qt.LeftButton and event.modifiers() == Qt.NoModifier:
            self.setFocus()
            self.select_only(row)
            self._press_row, self._click_row = row, -1
            self._begin_drag(row, event)
            return
        if event.button() == Qt.RightButton:
            row = self.indexAt(event.position().toPoint()).row()
            if row >= 0 and row not in self.selected_rows():
                self.select_only(row)
            return
        pos, idx = event.position(), self.indexAt(event.position().toPoint())
        row = idx.row()
        if (idx.isValid() and idx.column() in (DJ_COL, GENRE_COL) and event.button() == Qt.LeftButton
                and event.modifiers() == Qt.NoModifier):
            self.setFocus()
            self._click_row = -1
            self._ask_cell(idx)
            return
        plain = event.button() == Qt.LeftButton and event.modifiers() == Qt.NoModifier
        second = plain and self._is_second_click(row, pos)
        arm = (plain and not second and idx.isValid() and COLUMN_IDS[idx.column()] in EDITABLE
               and self.state() != QAbstractItemView.EditingState
               and time.monotonic() - self._active_at > 0.5)  # nicht beim Klick, der das Fenster nach vorn holt
        delay = EDIT_DELAY if self.selected_rows() == [row] and self.hasFocus() else EDIT_DELAY_NEW
        self._begin_drag(row, event)
        chosen = self.selected_rows()
        if self.carry and plain and not second and row in chosen and len(chosen) > 1:
            self.setFocus()
            self._late_select, arm = row, False
        else:
            super().mousePressEvent(event)
        self._arm_edit, self._edit_index, self._edit_pos = delay if arm else 0, QPersistentModelIndex(idx), pos
        self._click_row, self._click_pos = row if plain and not second else -1, pos
        self._click_at = time.monotonic()
        if second:
            self.play_row.emit(row)

    def _begin_drag(self, row, event):
        self._end_drag()
        if event.button() == Qt.LeftButton and not event.modifiers() & Qt.ShiftModifier:
            self._drag_from, self._drag_pos = row, event.position()
            add = event.modifiers() & Qt.ControlModifier
            self._drag_base = QItemSelection(self.selectionModel().selection()) if add else QItemSelection()

    def mouseReleaseEvent(self, event):
        self._end_drag()
        if self._on_plus:
            self._on_plus = False
            return
        late, self._late_select = self._late_select, -1
        if late >= 0:
            self.select_only(late)
            return
        pressed, self._press_row = self._press_row, -1
        if pressed < 0:
            super().mouseReleaseEvent(event)
            if self._arm_edit:
                delay, self._arm_edit = self._arm_edit, 0
                self._edit_timer.start(delay)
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
        if event.button() != Qt.LeftButton or self._plus_at(event.position()) >= 0:
            return
        if self.indexAt(event.position().toPoint()).column() in (DJ_COL, GENRE_COL):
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
        self.viewport().update()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.ActivationChange and self.isActiveWindow():
            self._active_at = time.monotonic()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self._cancel_edit()
        self.viewport().update()

    # ---------- Hinweis bei leerer Liste ----------
    # ---------- Umordnen (Traktor-Liste) ----------
    def _may_drop(self, event):
        return bool(self.arrange and event.source() is self and self.selected_rows())

    def dragEnterEvent(self, event):
        event.setDropAction(Qt.CopyAction)
        event.setAccepted(self._may_drop(event))

    def dragMoveEvent(self, event):
        if self._may_drop(event):
            pos, bar, edge = event.position().toPoint(), self.verticalScrollBar(), 28
            if pos.y() < edge or pos.y() > self.viewport().height() - edge:  # am Rand weiterrollen
                bar.setValue(bar.value() + (-ROW_H if pos.y() < edge else ROW_H) // 2)
            self._line = self._drop_row(pos)
            self.viewport().update()
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    def _drop_row(self, pos):
        row = self.rowAt(pos.y())
        return self.model().rowCount() if row < 0 else row + (pos.y() > self.rowViewportPosition(row) + ROW_H // 2)

    def dragLeaveEvent(self, _event):
        self._line = None
        self.viewport().update()

    def dropEvent(self, event):
        self._line = None
        self.viewport().update()
        if self._may_drop(event):
            event.setDropAction(Qt.CopyAction)
            event.accept()
            self.arrange(self.selected_rows(), self._drop_row(event.position().toPoint()))

    def set_hint(self, text):
        self._hint = text
        self.viewport().update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._hint and not self.model().rowCount():
            p = QPainter(self.viewport())
            p.setPen(theme.color("dim"))
            p.drawText(QRectF(self.viewport().rect()), Qt.AlignCenter | Qt.TextWordWrap, self._hint)
        elif self._line is not None:
            last = self._line >= self.model().rowCount()
            y = self.rowViewportPosition(self._line - last) + (ROW_H if last else 0)
            QPainter(self.viewport()).fillRect(QRect(0, max(0, y - 1), self.viewport().width(), 2), theme.color("acc"))
