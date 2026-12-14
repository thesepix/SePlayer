"""Sterne-Bewertung in der Titelliste: eigene Zeichnung NUR in der Bewertungs-Spalte.

Das ist genau das, was unter tkinter nicht ging (v1.3.40–52): größere Sterne in einer
einzigen Spalte, exakte Klick-Hitbox, ohne den Rest der Liste zu verändern.
"""
from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPolygonF
from PySide6.QtWidgets import QStyle, QStyledItemDelegate

import math

STAR_SIZE = 17      # Kantenlänge eines Sterns in px (Rest der Liste bleibt Standard-Schrift)
STAR_GAP = 3
GOLD = QColor("#f5b301")
HOVER_GOLD = QColor("#ffd45a")


def _star_polygon(cx, cy, r_outer):
    r_inner = r_outer * 0.45
    pts = []
    for i in range(10):
        r = r_outer if i % 2 == 0 else r_inner
        a = math.radians(-90 + i * 36)
        pts.append(QPointF(cx + r * math.cos(a), cy + r * math.sin(a)))
    return QPolygonF(pts)


def stars_rect(cell):
    """Rechteck der 5 Sterne, zentriert in der Zelle."""
    w = 5 * STAR_SIZE + 4 * STAR_GAP
    x = cell.x() + (cell.width() - w) / 2.0
    y = cell.y() + (cell.height() - STAR_SIZE) / 2.0
    return QRectF(x, y, w, STAR_SIZE)


def stars_from_x(cell, x):
    """Klick-X -> 1..5 (links vom ersten Stern = 1, rechts vom letzten = 5); exakte Hitbox."""
    r = stars_rect(cell)
    step = STAR_SIZE + STAR_GAP
    n = int((x - r.x() + STAR_GAP / 2.0) // step) + 1
    return max(1, min(5, n))


def paint_stars(painter, cell, rating, empty_color, hover=0):
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    r = stars_rect(cell)
    half = STAR_SIZE / 2.0
    for i in range(5):
        cx = r.x() + i * (STAR_SIZE + STAR_GAP) + half
        poly = _star_polygon(cx, r.y() + half, half)
        path = QPainterPath()
        path.addPolygon(poly)
        if hover:
            filled, color = i < hover, HOVER_GOLD
        else:
            filled, color = i < rating, GOLD
        if filled:
            painter.fillPath(path, color)
        else:
            painter.setPen(empty_color)
            painter.drawPath(path)
    painter.restore()


class StarDelegate(QStyledItemDelegate):
    """Zeichnet 0–5 Sterne; Klick setzt die Bewertung (nur wenn die Zeile allein markiert ist,
    wie bisher), Hover zeigt eine Vorschau."""

    def __init__(self, view):
        super().__init__(view)
        self._view = view
        self._hover = (None, 0)  # (QPersistentModelIndex-Zeile, Sterne)
        view.setMouseTracking(True)

    def sizeHint(self, option, index):
        return QSize(5 * STAR_SIZE + 4 * STAR_GAP + 12, STAR_SIZE + 6)

    def paint(self, painter, option, index):
        # Hintergrund/Auswahl wie jede andere Zelle zeichnen, Text leer lassen
        self.initStyleOption(option, index)
        option.text = ""
        style = option.widget.style() if option.widget else None
        if style:
            style.drawControl(QStyle.CE_ItemViewItem, option, painter, option.widget)
        rating = int(index.data(Qt.EditRole) or 0)
        selected = bool(option.state & QStyle.State_Selected)
        empty = option.palette.highlightedText().color() if selected else option.palette.mid().color()
        hover_row, hover_n = self._hover
        hover = hover_n if hover_row == index.row() else 0
        paint_stars(painter, option.rect, rating, empty, hover)

    def editorEvent(self, event, model, option, index):
        et = event.type()
        if et == QEvent.MouseMove:
            inside = stars_rect(option.rect).adjusted(-STAR_GAP, -4, STAR_GAP, 4).contains(event.position())
            new = (index.row(), stars_from_x(option.rect, event.position().x())) if inside else (None, 0)
            if new != self._hover:
                self._hover = new
                self._view.viewport().update()
            return False
        if et == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            if not stars_rect(option.rect).adjusted(-STAR_GAP, -4, STAR_GAP, 4).contains(event.position()):
                return False
            sel = self._view.selectionModel().selectedRows()
            if len(sel) > 1:
                return False  # Mehrfachauswahl: Bewertung über Kontextmenü/Toolbar
            n = stars_from_x(option.rect, event.position().x())
            model.setData(index, n, Qt.EditRole)  # 0 Sterne wie bisher über das Kontextmenü
            return True
        return False

    def clear_hover(self):
        if self._hover != (None, 0):
            self._hover = (None, 0)
            self._view.viewport().update()

    def createEditor(self, parent, option, index):
        return None  # kein Editor-Widget, Klick reicht
