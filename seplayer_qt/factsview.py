"""Seite „Jahre und Nummern“: wo die Tags anders sind als bei MusicBrainz (seplayer.compare). Geändert wird hier nichts."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from seplayer.compare import describe_numbers

from .rowlist import Row, RowList

TABS = (("year", "Jahre"), ("number", "Titelnummern"), ("fine", "Passt so"))


def _year_text(fact):
    return f"Bei dir {fact.mine or 'ohne Jahr'}, laut MusicBrainz {fact.year}"


class FactsPage(QWidget):
    toggled = Signal()

    def __init__(self, finder):
        super().__init__()
        self.setObjectName("page")
        self.finder, self.tab, self.ready, self.root = finder, "year", False, True
        title = QLabel("Jahre und Nummern")
        title.setObjectName("pagetitle")
        top = QHBoxLayout()
        top.addWidget(title)
        top.addSpacing(14)
        self.tabs, group = {}, QButtonGroup(self)
        for key, text in TABS:
            b = self.tabs[key] = QPushButton(text)
            b.setObjectName("tab")
            b.setCheckable(True)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, key=key: self.show_tab(key))
            group.addButton(b)
            top.addWidget(b)
        top.addStretch(1)
        self.status = QLabel()
        self.status.setObjectName("hint")
        head = QFrame()
        head.setObjectName("pagehead")
        head.setMinimumWidth(10)
        hl = QVBoxLayout(head)
        hl.setContentsMargins(18, 14, 18, 8)
        hl.addLayout(top)
        hl.addWidget(self.status)
        self.list = RowList("Jahre und Nummern")
        self.list.playable, self.list.link = False, True
        self.empty = QLabel()
        self.empty.setObjectName("hint")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setContentsMargins(40, 0, 40, 0)
        self.go = QPushButton("Suche starten")
        self.go.setDefault(True)
        self.go.clicked.connect(self.toggled)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(head)
        lay.addWidget(self.list, 1000)
        lay.addStretch(1)
        lay.addWidget(self.empty)
        lay.addSpacing(16)
        lay.addWidget(self.go, 0, Qt.AlignHCenter)
        lay.addStretch(1)
        finder.changed.connect(lambda: self.isVisible() and self.fill())
        self.tabs[self.tab].setChecked(True)

    def show_tab(self, key):
        self.tab = key
        self.tabs[key].setChecked(True)
        self.fill()
        self.list.scrollToTop()

    def _rows(self):
        out, open_ = [], {"year": 0, "number": 0}
        for fact in sorted(self.finder.facts.values(), key=lambda f: (f.artist.casefold(), f.year or f.mine, f.album.casefold())):
            for kind, text in (("year", _year_text(fact) if fact.year else ""), ("number", describe_numbers(fact))):
                if not text:
                    continue
                fine = f"{kind}:{fact.id}" in self.finder.choices
                open_[kind] += not fine
                if self.tab == ("fine" if fine else kind):
                    out.append(Row((kind, fact.folder), f"{fact.artist} – {fact.album}", text, "Wieder zeigen" if fine else "Passt so"))
        return out, open_

    def fill(self):
        f = self.finder
        rows, count = self._rows()
        for key, text in TABS:
            self.tabs[key].setText(f"{text} ({count[key]})" if count.get(key) else text)
        self.list.show_rows(rows)
        self.list.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        done, total = f.compared
        number = lambda n: f"{n:,}".replace(",", ".")
        busy = f.running and f.online
        self.status.setText(f.problem or (f"{number(done)} von {number(total)} erkannten Alben verglichen"
                                          + (" …" if busy and done < total else "") if total else
                                          "Zuerst werden deine Künstler nachgesehen, danach die Alben …" if busy else ""))
        ask = self.root and self.ready and not f.online
        self.go.setVisible(ask and not rows)
        if not self.root:
            text = "Trage zuerst in den Einstellungen beim Musikserver deinen Musikordner ein."
        elif not self.ready:
            text = "Deine Sammlung wird gerade eingelesen …"
        elif ask:
            text = ("SePlayer vergleicht Jahr und Titelnummern deiner Alben mit der freien Musikdatenbank MusicBrainz und zeigt dir, "
                    "was nicht passt. Er ändert dabei nichts.\n\nGenommen werden die Künstler, von denen du mindestens drei Titel mit "
                    "4 oder 5 Sternen hast.\nDas ist dieselbe Suche wie bei „Fehlende Alben“ und dauert beim ersten Mal ein paar Stunden.")
        else:
            text = {"year": "Kein falsches Jahr gefunden.", "number": "Keine falschen Titelnummern gefunden.",
                    "fine": "Hier landet, was du mit „Passt so“ ausblendest."}[self.tab]
            if self.tab != "fine" and busy:
                text += "\nDie Suche läuft noch."
        self.empty.setText(text)

    def take_focus(self):
        self.list.setFocus()
