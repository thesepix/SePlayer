"""Sterne: Zeichnen, Klick-Zonen und das Sterne-Feld der Player-Leiste."""
import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPolygonF
from PySide6.QtWidgets import QWidget

from . import theme

STAR_SIZE = 16
STAR_GAP = 2
BIG_SIZE = 21
BIG_GAP = 3


def _star_path(cx, cy, r_outer):
    pts = []
    for i in range(10):
        r = r_outer if i % 2 == 0 else r_outer * 0.45
        a = math.radians(-90 + i * 36)
        pts.append(QPointF(cx + r * math.cos(a), cy + r * math.sin(a)))
    path = QPainterPath()
    path.addPolygon(QPolygonF(pts))
    path.closeSubpath()
    return path


def stars_rect(cell, size=STAR_SIZE, gap=STAR_GAP, left=10):
    """Rechteck der 5 Sterne: linksbündig wie die Überschrift, senkrecht mittig."""
    return QRectF(cell.x() + left, cell.y() + (cell.height() - size) / 2.0, 5 * size + 4 * gap, size)


def stars_from_x(rect, x, size=STAR_SIZE, gap=STAR_GAP):
    """Klick-X -> 1..5 (links vom ersten Stern = 1, rechts vom letzten = 5)."""
    return max(1, min(5, int((x - rect.x() + gap / 2.0) // (size + gap)) + 1))


def paint_stars(painter, rect, rating, on, off=None, size=STAR_SIZE, gap=STAR_GAP):
    """Die ersten `rating` Sterne in Farbe `on`, der Rest in `off` (None = weglassen)."""
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    for i in range(5):
        col = on if i < rating else off
        if col is not None:
            cx = rect.x() + i * (size + gap) + size / 2.0
            painter.fillPath(_star_path(cx, rect.y() + size * 0.53, size * 0.52), col)
    painter.restore()


class StarBar(QWidget):
    """Bewertung des laufenden Titels. Klick auf den letzten goldenen Stern löscht sie."""

    rated = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rating = 0
        self._hover = 0
        self.setMouseTracking(True)
        self.setFixedSize(self.sizeHint())
        self.setToolTip("Laufenden Titel bewerten — Klick auf den letzten goldenen Stern entfernt die Bewertung")
        self.setAccessibleName("Bewertung des laufenden Titels")

    def sizeHint(self):
        return QSize(5 * BIG_SIZE + 4 * BIG_GAP + 4, 34)

    def _rect(self):
        return stars_rect(self.rect(), BIG_SIZE, BIG_GAP, left=2)

    def set_rating(self, rating):
        self.rating = int(rating or 0)
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        hover = self._hover if self.isEnabled() else 0
        paint_stars(p, self._rect(), hover or (self.rating if self.isEnabled() else 0),
                    theme.color("star_hover" if hover else "star"), theme.color("off"), BIG_SIZE, BIG_GAP)

    def mouseMoveEvent(self, event):
        self._hover = stars_from_x(self._rect(), event.position().x(), BIG_SIZE, BIG_GAP)
        self.update()

    def leaveEvent(self, _event):
        self._hover = 0
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            n = stars_from_x(self._rect(), event.position().x(), BIG_SIZE, BIG_GAP)
            self._hover = 0
            self.rated.emit(0 if n == self.rating else n)
