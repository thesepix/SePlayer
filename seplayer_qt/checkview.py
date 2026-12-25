"""Oberfläche der Prüfung: Leiste über der Titelliste (Ampel, Fehler, Beheben) und die Seite „Prüfen“."""
import html
import os
from collections import Counter

from PySide6.QtCore import QAbstractListModel, QModelIndex, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QCursor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel, QListView, QMenu, QPushButton, QSizePolicy,
                               QStyledItemDelegate, QVBoxLayout, QWidget)

from seplayer import check
from seplayer.marks import OK, TODO

from . import theme
from .djview import _chip

NEXT = {None: OK, OK: TODO, TODO: None}  # Reihenfolge beim Anklicken des Punkts


def draw_mark(p, center, mark, size=10, hollow=False, color=None):
    """Voller Punkt = selbst markiert, Ring = Zusammenfassung der Ordner darunter oder Platz zum Anklicken."""
    box = QRectF(center.x() - size / 2, center.y() - size / 2, size, size)
    col = theme.color(color or {OK: "good", TODO: "bad"}.get(mark, "dim"))
    if hollow or not mark:
        p.setPen(QPen(col, 1.7))  # nie den vorigen Stift übernehmen: er kann „kein Stift“ sein
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(box.adjusted(1, 1, -1, -1))
    else:
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawEllipse(box)


class MarkButton(QAbstractButton):
    def __init__(self, mark, text, tip):
        super().__init__()
        self.mark = mark
        self.setText(text)
        self.setToolTip(tip)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedHeight(26)

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 40, 26)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        col = theme.color("good" if self.mark == OK else "bad")
        if self.isChecked() or self.underMouse():
            back = theme.color("good" if self.mark == OK else "bad")
            back.setAlpha(70 if self.isChecked() else 28)
            p.setPen(Qt.NoPen)
            p.setBrush(back)
            p.drawRoundedRect(r, 13, 13)
        p.setPen(col if self.isChecked() else theme.color("line"))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, 13, 13)
        draw_mark(p, QRectF(8, 0, 12, self.height()).center(), self.mark, 10)
        p.setPen(theme.color("fg" if self.isChecked() else "dim"))
        p.drawText(self.rect().adjusted(26, 0, -10, 0), Qt.AlignVCenter | Qt.AlignLeft, self.text())


def score_color(points):
    return "good" if points == 100 else "fg" if points >= 80 else "warn" if points >= 50 else "bad"


def draw_score(p, box, points):
    """Kreis, der sich mit den Punkten füllt, die Zahl in der Mitte."""
    p.setBrush(Qt.NoBrush)
    pen = QPen(theme.color("line"), 2.6)
    p.setPen(pen)
    p.drawEllipse(box)
    pen.setColor(theme.color(score_color(points)))
    pen.setCapStyle(Qt.RoundCap)
    p.setPen(pen)
    if points:
        p.drawArc(box, 90 * 16, round(-points / 100 * 360 * 16))
    font = QFont(p.font())
    font.setBold(True)
    font.setPixelSize(round(box.height() * (0.36 if points == 100 else 0.42)))
    p.setFont(font)
    p.drawText(box, Qt.AlignCenter, str(points))


def score_text(result):
    points, parts = result.score
    lines = [f"{points} von 100 Punkten", ""]
    lines += [f"{'✓' if got == most else '✗'} {name}: {got} von {most}" for name, got, most in parts]
    return "\n".join(lines)


class ScoreRing(QWidget):
    def __init__(self):
        super().__init__()
        self.points = None
        self.setFixedSize(38, 38)

    def show_result(self, result):
        self.points = result.score[0] if result else None
        self.setToolTip(score_text(result) if result else "")
        self.setAccessibleName(f"{self.points} von 100 Punkten" if result else "Wird geprüft")
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.points is not None:
            draw_score(p, QRectF(self.rect()).adjusted(2, 2, -2, -2), self.points)


class CheckBar(QFrame):
    marked = Signal(object)        # OK, TODO oder None
    cover = Signal()
    repair = Signal(object, object)  # Hinweis angeklickt: Finding, Stelle am Bildschirm für ein Menü
    other = Signal(object, object)   # dasselbe mit der rechten Maustaste
    undo = Signal(str)               # doch wieder melden: Bereich

    def __init__(self):
        super().__init__()
        self.setObjectName("checkbar")
        self.result = None
        self.good = MarkButton(OK, "Fertig", "Ordner grün markieren (Strg+G)")
        self.bad = MarkButton(TODO, "Offen", "Ordner rot markieren (Strg+R)")
        self.good.clicked.connect(lambda on: self.marked.emit(OK if on else None))
        self.bad.clicked.connect(lambda on: self.marked.emit(TODO if on else None))
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.RichText)
        self.text.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.text.linkActivated.connect(self._on_link)
        self._link = ""
        self.text.linkHovered.connect(self._on_hover)
        self.text.setContextMenuPolicy(Qt.CustomContextMenu)
        self.text.customContextMenuRequested.connect(lambda _pos: self._on_link(self._link, True))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 6, 10, 6)
        lay.setSpacing(8)
        self.score = ScoreRing()
        lay.addWidget(self.score)
        lay.addWidget(self.good)
        lay.addWidget(self.bad)
        lay.addSpacing(6)
        lay.addWidget(self.text, 1)
        self.hide()

    def _on_hover(self, link):
        self._link = link

    def _on_link(self, link, right=False):
        if link.isdecimal():
            (self.other if right else self.repair).emit(self.result.findings[int(link)], QCursor.pos())
        elif link == "cover":
            self.cover.emit()
        elif link:
            self.undo.emit(link.removeprefix("fine:"))

    def show_mark(self, mark):
        self.good.setChecked(mark == OK)
        self.bad.setChecked(mark == TODO)

    def show_result(self, result):
        self.result = result
        self.score.show_result(result)
        if result is None:
            self.text.setText(f"<span style='color:{theme.colors['dim']}'>Wird geprüft …</span>")
            return
        parts = []
        for n, f in enumerate(result.findings):
            col = theme.colors["dim" if f.kind in check.HINTS else "warn"]
            text = html.escape(f.text).replace(" ", "&nbsp;")
            parts.append(f"<a href='{n}' title='Klick: beheben. Rechte Maustaste: „Passt so“' style='color:{col}'>{text}</a>")
        good = theme.colors["good"]
        fine = list(dict.fromkeys(f.kind for f in result.fine))
        for kind in fine:
            parts.append(f"<a href='fine:{kind}' title='Klick: doch wieder melden' style='color:{theme.colors['dim']}; "
                         f"text-decoration:none'>{check.KINDS.get(kind, 'Datum').replace(' ', '&nbsp;')}:&nbsp;passt&nbsp;so</a>")
        if result.loose:
            parts.insert(0, f"<span style='color:{theme.colors['dim']}'>Einzeltitel</span>")
        elif result.default:
            parts.insert(0, f"<a href='cover' title='Zu diesem Album gibt es kein Cover, im Ordner liegt dein Standardbild. Klick: doch eines "
                            f"machen' style='color:{theme.colors['dim']}; text-decoration:none'>Standardbild</a>")
        elif "cover" not in fine and not any(f.kind == "cover" for f in result.findings):  # der Nutzer will sehen, dass es passt
            parts.insert(0, f"<a href='cover' title='Cover.jpg mit 500×500 liegt im Ordner und steckt in jeder Datei. "
                            f"Klick: anderes Cover nehmen' style='color:{good}; text-decoration:none'>✓&nbsp;Cover&nbsp;passt</a>")
        if not result.errors():
            parts.insert(0, f"<span style='color:{good}'>Keine&nbsp;Fehler&nbsp;gefunden</span>")
        self.text.setText(" &nbsp;·&nbsp; ".join(parts))


def from_names(result):
    """{Pfad: Nummer} für Titel ohne Nummer, deren Dateiname mit einer beginnt. Nur wenn sie im selben Ordner noch
    niemand hat."""
    used, out = set(), {}
    for path, f in result.files.items():
        text = str(f["track"]).split("/")[0].strip()
        if text.isdecimal():
            used.add((os.path.dirname(path), int(text)))
    for path, f in result.files.items():
        number = None if str(f["track"]).strip() else check.number_in_name(os.path.basename(path))
        if number and (os.path.dirname(path), number) not in used:
            used.add((os.path.dirname(path), number))
            out[path] = number
    return out


# ---------- Seite „Prüfen“ ----------

RESULT = Qt.UserRole + 1
ORDERS = {"path": "nach Ordner", "best": "fast fertige zuerst", "worst": "wenigste Punkte zuerst"}


class _Rows(QAbstractListModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.rows = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r = self.rows[index.row()]
        if role == RESULT:
            return r
        if role in (Qt.DisplayRole, Qt.AccessibleTextRole):
            return os.path.basename(r.path)
        if role == Qt.ToolTipRole:
            return "\n".join([r.path, "", score_text(r), "", *(f.text for f in r.findings)])
        return None

    def show(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


class _RowDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(100, 48)

    def paint(self, p, option, index):
        view, r = self.parent(), index.data(RESULT)
        box = QRectF(option.rect)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        selected = view.selectionModel().isSelected(index)
        if selected or view.hover == index.row():
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color("sel" if selected else "hover"))
            p.drawRoundedRect(box.adjusted(6, 1, -6, -1), 5, 5)
        at, mark = QRectF(box.x() + 14, box.y(), 14, box.height()).center(), view.mark_of(r.path)
        if view.on_mark and view.hover == index.row():
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color("line"))
            p.drawEllipse(at, 11, 11)
        draw_mark(p, at, mark, 11, color="fg" if selected and not mark else None)
        points = r.score[0]
        p.save()
        draw_score(p, QRectF(box.right() - 50, box.y() + 7, 34, 34), points)
        p.restore()
        x, w = box.x() + 40, box.width() - 104
        fm = p.fontMetrics()
        bold = QFont(p.font())
        bold.setBold(True)
        p.setFont(bold)
        name = p.fontMetrics().elidedText(os.path.basename(r.path), Qt.ElideRight, int(w * 0.62))
        p.setPen(theme.color("fg"))
        p.drawText(QRectF(x, box.y() + 5, w, 19), Qt.AlignVCenter, name)
        used = p.fontMetrics().horizontalAdvance(name) + 12
        p.setFont(option.font)
        p.setPen(theme.color("sel_dim" if selected else "dim"))
        above = os.path.relpath(os.path.dirname(r.path), view.root) if view.root else os.path.dirname(r.path)
        if above != ".":
            p.drawText(QRectF(x + used, box.y() + 5, w - used, 19), Qt.AlignVCenter,
                       fm.elidedText(above, Qt.ElideMiddle, int(w - used)))
        errors = r.errors() if view.kind not in check.HINTS else [f for f in r.findings if f.kind == view.kind]
        p.setPen(theme.color("warn" if errors else "good"))
        text = "  ·  ".join(f.text for f in errors) or "Keine Fehler gefunden"
        p.drawText(QRectF(x, box.y() + 24, w, 19), Qt.AlignVCenter, fm.elidedText(text, Qt.ElideRight, int(w)))
        p.restore()


class _List(QListView):
    opened = Signal(str)
    mark = Signal(str, object)      # Punkt links angeklickt: Ordner, Stelle für das Menü
    menu = Signal(object, object)   # rechte Maustaste: Result, Stelle für das Menü

    def __init__(self):
        super().__init__()
        self.on_mark = False
        self.hover, self.root, self.kind, self.mark_of = -1, "", "", lambda path: None
        self.setObjectName("checklist")
        self.setModel(_Rows(self))
        self.setItemDelegate(_RowDelegate(self))
        self.setUniformItemSizes(True)
        self.setFrameShape(QListView.NoFrame)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.setAccessibleName("Geprüfte Alben")
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_menu)

    def _on_menu(self, pos):
        index = self.indexAt(pos)
        if index.isValid():
            self.menu.emit(index.data(RESULT), self.viewport().mapToGlobal(pos))

    def mouseMoveEvent(self, event):
        row = self.indexAt(event.position().toPoint()).row()
        on_mark = row >= 0 and event.position().x() < 36
        if (row, on_mark) != (self.hover, self.on_mark):
            self.hover, self.on_mark = row, on_mark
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
            path = index.data(RESULT).path
            if event.position().x() < 36:
                self.mark.emit(path, event.globalPosition().toPoint())
            else:
                self.opened.emit(path)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and self.currentIndex().isValid():
            self.opened.emit(self.currentIndex().data(RESULT).path)
        else:
            super().keyPressEvent(event)


class CheckPage(QWidget):
    again = Signal()
    tidy = Signal()                 # Kontrollliste „Überflüssige Einträge“
    pad = Signal()                  # alle einstelligen Nummern umschreiben, oder damit aufhören

    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        self.kind, self.state = "", "open"
        self._results, self.mark_of = {}, lambda path: None
        title = QLabel("Prüfen")
        title.setObjectName("pagetitle")
        self.status = QLabel()
        self.status.setObjectName("hint")
        self.redo = QPushButton("Neu prüfen")
        self.redo.setObjectName("homelink")
        self.redo.setCursor(Qt.PointingHandCursor)
        self.redo.clicked.connect(self.again)
        top = QHBoxLayout()
        top.addWidget(title)
        top.addSpacing(12)
        self.states = {}
        for key, text, tip in (("open", "Noch nicht fertig", "Alle Alben, die nicht grün sind"), (TODO, "Rot", "Von dir rot markiert"),
                               (OK, "Grün", "Von dir grün markiert"),
                               ("broken", "Grün mit Fehlern", "Grün markiert, aber die Prüfung findet etwas"), ("all", "Alle", ""),
                               ("loose", "Einzeltitel", "Intros und Titel, die lose bei einem Künstler oder Label liegen. "
                                "Hier zählen nur Sterne, Titel, Interpret und Genre")):
            chip = self.states[key] = _chip(text, lambda _=False, k=key: self._choose(state=k))
            chip.setToolTip(tip)
            top.addWidget(chip)
        top.addStretch(1)
        self.junk = QPushButton("Überflüssige Einträge …")
        self.junk.setToolTip("Doppelte Albumkünstler und uralte Traktor-Einträge in den Dateien suchen und aufräumen")
        self.junk.setObjectName("homelink")
        self.junk.setCursor(Qt.PointingHandCursor)
        self.junk.clicked.connect(self.tidy)
        top.addWidget(self.redo)
        self.pick = QPushButton()
        self.pick.setObjectName("homelink")
        self.pick.setCursor(Qt.PointingHandCursor)
        self.pick.setMenu(QMenu(self.pick))
        self.kinds = {}
        for key in ("", *check.KINDS):
            action = self.kinds[key] = self.pick.menu().addAction("", lambda k=key: self._choose(kind=k))
            action.setCheckable(True)
        self.order = QPushButton()
        self.order.setObjectName("homelink")
        self.order.setCursor(Qt.PointingHandCursor)
        self.order.setMenu(QMenu(self.order))
        for key, text in ORDERS.items():
            self.order.menu().addAction(text, lambda k=key: self.sort_by(k))
        below = QHBoxLayout()
        below.addWidget(self.status, 1)
        below.addWidget(self.junk)
        below.addSpacing(16)
        below.addWidget(self.pick)
        below.addSpacing(16)
        below.addWidget(self.order)
        head = QFrame()
        head.setObjectName("pagehead")
        hl = QVBoxLayout(head)
        hl.setContentsMargins(18, 14, 18, 6)
        hl.setSpacing(6)
        hl.addLayout(top)
        hl.addLayout(below)
        head.setMinimumWidth(10)  # ein schmales Fenster bleibt schmal
        self.numbers = QFrame()
        self.numbers.setObjectName("checkbar")
        nl = QHBoxLayout(self.numbers)
        nl.setContentsMargins(18, 6, 18, 6)
        self.numbers_text = QLabel()
        self.numbers_go = QPushButton()
        self.numbers_go.setObjectName("pill")
        self.numbers_go.setFocusPolicy(Qt.NoFocus)
        self.numbers_go.clicked.connect(self.pad)
        nl.addWidget(self.numbers_text)
        nl.addSpacing(8)
        nl.addWidget(self.numbers_go)
        nl.addStretch(1)
        self.numbers.hide()
        self.list = _List()
        self.empty = QLabel()
        self.empty.setObjectName("hint")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(head)
        lay.addWidget(self.numbers)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.empty, 1)
        self.sort_by("path")

    def sort_by(self, key):
        self.sorting = key
        self.order.setText(f"Sortiert: {ORDERS[key]}")
        self.fill()
        self.list.scrollToTop()

    def _choose(self, kind=None, state=None):
        self.kind = self.kind if kind is None else kind
        self.state = self.state if state is None else state
        self.fill()

    def set_results(self, results, root):
        self._results, self.list.root = results, root or ""
        self.fill()

    def set_numbers(self, short, running=None):
        """Zeile unter dem Kopf: wie viele Nummern einstellig sind, oder `running` = (fertig, alle)."""
        number = lambda n: f"{n:,}".replace(",", ".")
        self.numbers.setVisible(bool(short or running))
        self.numbers_text.setText(f"Schreibt Titelnummern: {number(running[0])} von {number(running[1])}" if running else
                                  f"{number(short)} Titelnummern sind einstellig" if short != 1 else "1 Titelnummer ist einstellig")
        self.numbers_go.setText("Anhalten" if running else "Alle zweistellig schreiben …")

    def set_status(self, text, empty=""):
        self.status.setText(text)
        self._empty = empty
        self._show_empty()

    _empty = ""

    def _show_empty(self):
        none = not self.list.model().rowCount()
        self.list.setVisible(not none)
        self.empty.setVisible(none)
        self.empty.setText(self._empty or "Hier ist nichts offen.")

    def _in_state(self, r):
        mark = self.mark_of(r.path)
        return {"open": mark != OK and not r.loose, "loose": mark != OK and r.loose, "all": True, "broken": mark == OK and bool(r.errors())}.get(self.state, mark == self.state)

    def fill(self):
        self.list.mark_of, self.list.kind = self.mark_of, self.kind
        shown = [r for r in self._results.values() if self._in_state(r)]
        count = Counter(k for r in shown for k in {f.kind for f in r.findings})
        count[""] = sum(bool(r.errors()) for r in shown)
        for key, action in self.kinds.items():
            name = check.KINDS.get(key, "Alle Fehler")
            action.setText(f"{name} ({count[key]:,})".replace(",", ".") if self._results else name)
            action.setChecked(key == self.kind)
        self.pick.setText(f"Zeigt: {self.kinds[self.kind].text()}")
        for key, chip in self.states.items():
            chip.setChecked(key == self.state)
        if self.kind:
            shown = [r for r in shown if any(f.kind == self.kind for f in r.findings)]
        elif self.state in ("open", "loose"):
            shown = [r for r in shown if r.errors()]
        current, scroll = self.list.currentIndex(), self.list.verticalScrollBar().value()
        path = current.data(RESULT).path if current.isValid() else None
        rows = sorted(shown, key=lambda r: r.path.casefold())
        if self.sorting != "path":
            rows.sort(key=lambda r: r.score[0], reverse=self.sorting == "best")
        self.list.model().show(rows)
        row = next((n for n, r in enumerate(rows) if r.path == path), -1)
        if row >= 0:
            self.list.setCurrentIndex(self.list.model().index(row, 0))
        self.list.verticalScrollBar().setValue(scroll)
        self._show_empty()

    def take_focus(self):
        self.list.setFocus()
