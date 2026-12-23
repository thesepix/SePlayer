"""Seite „Schlaue Listen“: fertige und eigene Regeln, dazu „Mein Radio“."""
import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox,
                               QVBoxLayout, QWidget)

from seplayer import smart

from .dialogs import _buttons
from .rowlist import Row, RowList


class RuleDialog(QDialog):
    def __init__(self, parent, rule=None):
        super().__init__(parent)
        rule = rule or smart.Rule("")
        self.key = rule.key
        self.setWindowTitle("Liste ändern" if rule.key else "Neue Liste")
        self.name = QLineEdit(rule.name)
        self.stars, now = QComboBox(), (rule.low, rule.high)
        choices = {(0, 5): "egal", (0, 0): "unbewertet", **{(n, 5): f"{n} oder mehr" for n in (1, 2, 3, 4)}, (5, 5): "5",
                   **{(n, n): f"genau {n}" for n in (1, 2, 3, 4)}}
        choices.setdefault(now, f"{rule.low} bis {rule.high}")
        self.ranges = list(choices)  # Tupel findet findData nicht wieder
        self.stars.addItems(choices.values())
        self.stars.setCurrentIndex(self.ranges.index(now))
        self.words = QLineEdit(rule.words)
        self.words.setPlaceholderText("zum Beispiel Acid, Jungle (leer: alles)")
        self.first, self.last = QSpinBox(), QSpinBox()
        for box, value in ((self.first, rule.first), (self.last, rule.last)):
            box.setRange(1949, time.localtime().tm_year)
            box.setSpecialValueText("egal")
            box.setValue(value or 1949)
        years = QHBoxLayout()
        years.addWidget(self.first)
        years.addWidget(QLabel("bis"))
        years.addWidget(self.last)
        years.addStretch(1)
        self.heard, self.order = QComboBox(), QComboBox()
        for box, items, value in ((self.heard, smart.HEARD, rule.heard), (self.order, smart.ORDERS, rule.order)):
            for key, text in items.items():
                box.addItem(text, key)
            box.setCurrentIndex(max(0, box.findData(value)))
        self.limit = QSpinBox()
        self.limit.setRange(10, 1000)
        self.limit.setSingleStep(10)
        self.limit.setSuffix(" Titel")
        self.limit.setValue(rule.limit)
        form = QFormLayout()
        for text, field in (("Name", self.name), ("Sterne", self.stars), ("Genre oder DJ-Tag", self.words), ("Jahr", years),
                            ("Zuletzt gehört", self.heard), ("Reihenfolge", self.order), ("Höchstens", self.limit)):
            form.addRow(text, field)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        buttons, ok = _buttons(self, "Speichern", self.accept)
        self.ok = ok
        self.name.textChanged.connect(lambda t: ok.setEnabled(bool(t.strip())))
        ok.setEnabled(bool(rule.name))
        lay.addWidget(buttons)
        self.setMinimumWidth(420)

    def rule(self):
        low, high = self.ranges[self.stars.currentIndex()]
        first, last = (0 if b.value() == b.minimum() else b.value() for b in (self.first, self.last))
        return smart.Rule(self.name.text().strip(), low, high, self.words.text().strip(), first, last,
                          self.heard.currentData(), self.order.currentData(), self.limit.value(), self.key)


class SmartPage(QWidget):
    radio = Signal()
    new = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        self.own = smart.load()
        title = QLabel("Schlaue Listen")
        title.setObjectName("pagetitle")
        self.add = QPushButton("Neue Liste …")
        self.add.setObjectName("homelink")
        self.add.setCursor(Qt.PointingHandCursor)
        self.add.clicked.connect(self.new)
        top = QHBoxLayout()
        top.addWidget(title)
        top.addStretch(1)
        top.addWidget(self.add)
        self.start = QPushButton("Mein Radio starten")
        self.start.setDefault(True)
        self.start.clicked.connect(self.radio)
        about = QLabel("Spielt Titel mit 4 und 5 Sternen, die länger nicht dran waren.")
        about.setObjectName("hint")
        line = QHBoxLayout()
        line.addWidget(self.start)
        line.addSpacing(10)
        line.addWidget(about, 1)
        self.about = QLabel("Diese Listen füllen sich selbst und sind bei jedem Öffnen neu.")
        self.about.setObjectName("hint")
        self.about.setWordWrap(True)
        head = QFrame()
        head.setObjectName("pagehead")
        head.setMinimumWidth(10)
        hl = QVBoxLayout(head)
        hl.setContentsMargins(18, 14, 18, 8)
        hl.setSpacing(10)
        hl.addLayout(top)
        hl.addLayout(line)
        hl.addWidget(self.about)
        self.list = RowList("Schlaue Listen")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(head)
        lay.addWidget(self.list, 1)
        self.fill()

    def set_history(self, known):
        self.about.setText("Diese Listen füllen sich selbst und sind bei jedem Öffnen neu." + (
            "" if known else " Was du bisher gehört hast, weiß SePlayer noch nicht: verbinde dafür ListenBrainz unter „Statistik“."))

    def rules(self):
        return [*self.own, *smart.PRESETS]

    def rule(self, key):
        return next((r for r in self.rules() if r.key == key), None)

    def is_own(self, key):
        return any(r.key == key for r in self.own)

    def fill(self):
        self.list.show_rows([Row(r.key, r.name, smart.describe(r)) for r in self.rules()])

    def put(self, rule):
        """Neu oder geändert; False: ließ sich nicht speichern."""
        if rule.key:
            self.own = [rule if r.key == rule.key else r for r in self.own]
        else:
            rule.key = f"u:{time.time_ns()}"
            self.own = [*self.own, rule]
        self.fill()
        return smart.save(self.own)

    def remove(self, key):
        self.own = [r for r in self.own if r.key != key]
        self.fill()
        return smart.save(self.own)

    def take_focus(self):
        self.list.setFocus()
