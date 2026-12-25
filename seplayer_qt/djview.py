"""Oberfläche der DJ-Tags: Kopf der DJ-Seite und die Vorschau für alte Kommentare."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QMenu, QPushButton,
                               QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout)

from seplayer import djtags


def _chip(text, slot=None):
    b = QPushButton(text.replace("&", "&&"))
    b.setObjectName("tab")
    b.setCheckable(True)
    b.setFocusPolicy(Qt.NoFocus)
    if slot:
        b.clicked.connect(slot)
    return b


class DjHead(QFrame):
    """Oben die Gruppe, darunter die Untertags. Eigene Genres stecken in einem Menü, damit es übersichtlich
    bleibt."""

    chosen = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("pagehead")
        self.want = djtags.GROUPS[1]
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 6)
        lay.setSpacing(6)
        top, self.subs = QHBoxLayout(), QHBoxLayout()
        title = QLabel("DJ")
        title.setObjectName("pagetitle")
        top.addWidget(title)
        top.addSpacing(12)
        self.groups = top
        self.group_chips, self.sub_chips = {}, {}
        for group in (*djtags.GROUPS, djtags.REJECTED):
            self.group_chips[group] = _chip(group, lambda _=False, g=group: self.chosen.emit(g))
            top.addWidget(self.group_chips[group])
        self.more = _chip("Weitere")
        self.more.setMenu(QMenu(self.more))
        top.addWidget(self.more)
        top.addStretch(1)
        self.comments = QPushButton("Alte Kommentare …")
        self.comments.setObjectName("homelink")
        self.comments.setCursor(Qt.PointingHandCursor)
        top.addWidget(self.comments)
        top.addSpacing(8)
        self.traktor = _chip("Traktor-Listen")
        self.traktor.setToolTip("Traktors eigene Playlists zeigen und bearbeiten")
        self.traktor.hide()
        top.addWidget(self.traktor)
        self.plan = _chip("Mix-Plan")
        self.plan.setToolTip("Titel für einen Mix zusammenschieben")
        top.addWidget(self.plan)
        for sub in ("", *djtags.SUBS):
            self.sub_chips[sub] = _chip(sub or "Alle", lambda _=False, s=sub: self._sub(s))
            self.subs.addWidget(self.sub_chips[sub])
        self.genre = _chip("Genre")
        self.genre.setMenu(QMenu(self.genre))
        self.subs.addWidget(self.genre)
        self.mix = _chip("Alle Mixe")
        self.mix.setMenu(QMenu(self.mix))
        self.subs.addWidget(self.mix)
        self.subs.addStretch(1)
        self.status = QLabel()
        self.status.setObjectName("hint")
        self.subs.addWidget(self.status)
        self.phone = QPushButton("Am Handy …")
        self.phone.setObjectName("homelink")
        self.phone.setCursor(Qt.PointingHandCursor)
        self.phone.setToolTip("Welche DJ-Tags es am Handy als Playlist gibt")
        self.subs.addWidget(self.phone)
        lay.addLayout(top)
        lay.addLayout(self.subs)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.comments.setVisible(self.width() >= 660)  # sonst wären die Knöpfe daneben abgeschnitten

    def _sub(self, sub):
        group = self.want.split("/")[0]
        self.chosen.emit(f"{group}/{sub}" if sub else group)

    def show_tags(self, want, known, mixes=()):
        self.want = want
        group, _sep, sub = want.partition("/")
        for g, chip in self.group_chips.items():
            chip.setChecked(g == group)
        others = sorted({t.split("/")[0] for t in known} - set(self.group_chips), key=str.casefold)
        self._fill(self.more, "Weitere", others, group if group not in self.group_chips else "", "")
        plain = bool(group) and group not in djtags.ASIDE   # leer: eine Traktor-Liste ist offen
        for s, chip in self.sub_chips.items():
            chip.setChecked(s == sub.split("/")[0])
            chip.setVisible(plain)
        genres = [t.split("/")[1] for t in known if t.startswith(group + "/") and t.split("/")[1] not in djtags.SUBS]
        self._fill(self.genre, "Genre", genres, sub if sub in genres else "", group + "/")
        self.genre.setVisible(plain and bool(genres))
        part, _sep, mix = sub.partition("/")
        self._fill(self.mix, "Welcher Mix?", mixes if part == "Mixed" else [], mix, group + "/Mixed/")

    def _fill(self, button, text, names, current, prefix):
        button.menu().clear()
        for name in names:
            button.menu().addAction(name.replace("&", "&&"), lambda n=name: self.chosen.emit(prefix + n))
        button.setText((current or text).replace("&", "&&") + "  ▾")
        button.setChecked(bool(current))
        button.setVisible(bool(names))


class CommentsDialog(QDialog):
    """Vorschau: was aus den alten Kommentaren würde. Ändert nichts."""

    def __init__(self, parent, comments):
        super().__init__(parent)
        self.setWindowTitle("Alte Kommentare als DJ-Tags")
        self.resize(760, 620)
        hint = QLabel("So liest die DJ-Seite deine alten Kommentare. An deinen Dateien ändert sich dadurch nichts; erst "
                      "wenn du bei einem Titel selbst etwas änderst, kommen die Tags in die Datei. „Bitte prüfen“ sind Kommentare, "
                      "bei denen die Bedeutung nicht sicher ist.")
        hint.setWordWrap(True)
        rows = {"sure": [], "check": [], "stay": []}
        for text, count in comments.most_common():
            tags, sure = djtags.from_comment(text)
            rows["stay" if not tags and sure else "sure" if sure else "check"].append((text, count, tags))
        self.tabs, self.tables = QTabWidget(), {}
        for key, title in (("check", "Bitte prüfen"), ("sure", "Eindeutig"), ("stay", "Bleibt Kommentar")):
            table = self.tables[key] = QTableWidget(len(rows[key]), 3 if key != "stay" else 2)
            table.setHorizontalHeaderLabels(["Kommentar", "Titel", "wird zu"][:table.columnCount()])
            table.verticalHeader().hide()
            table.setEditTriggers(QTableWidget.NoEditTriggers)
            table.setSelectionBehavior(QTableWidget.SelectRows)
            table.setShowGrid(False)
            table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
            if key != "stay":
                table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
            for r, (text, count, tags) in enumerate(rows[key]):
                table.setItem(r, 0, QTableWidgetItem(text))
                number = QTableWidgetItem(str(count))
                number.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                table.setItem(r, 1, number)
                if key != "stay":
                    table.setItem(r, 2, QTableWidgetItem(djtags.short(djtags.join(tags)) or "kein Tag"))
            total = sum(c for _t, c, _g in rows[key])
            self.tabs.addTab(table, f"{title} ({total} Titel)")
        close = QPushButton("Schließen")
        close.clicked.connect(self.accept)
        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(close)
        lay = QVBoxLayout(self)
        lay.addWidget(hint)
        lay.addWidget(self.tabs, 1)
        lay.addLayout(foot)
