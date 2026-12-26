"""„Online vergleichen“ (seplayer.online): zeigt, was ein Album online hat und die Dateien nicht. Übernommen wird, was angehakt ist."""
import threading
import time

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from seplayer import online
from seplayer import tags as taglib

CHANGE = Qt.UserRole + 1
ASKING = "Fragt {} …\nGesendet werden nur Albumname und Künstler. Ist dort viel los, dauert es bis zu einer Minute."


class OnlineDialog(QDialog):
    _back = Signal(object, object, str)
    _asking = Signal(str)

    def __init__(self, parent, name, paths, token=""):
        super().__init__(parent)
        self.setWindowTitle(f"Online vergleichen: {name}")
        self.name, self.files, self.found, self._stopped, self._picked = name, [], [], False, False
        self.answered = False  # kam eine Antwort? Auch „nicht zu finden“ ist eine, eine Störung nicht
        self.status = QLabel(ASKING.format("MusicBrainz"))
        self.status.setWordWrap(True)
        self.pick = QComboBox()
        self.pick.setMinimumWidth(10)
        self.pick.activated.connect(self._on_pick)
        self.page = QPushButton("Im Browser ansehen")
        self.page.setAutoDefault(False)
        self.page.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.match.edition.link)))
        self.choice = QFrame()
        row = QHBoxLayout(self.choice)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel("Ausgabe"))
        row.addWidget(self.pick, 1)
        row.addWidget(self.page)
        self.tree = QTreeWidget()
        self.tree.setObjectName("online")
        self.tree.setHeaderLabels(["Angabe", "Bei dir", "Online"])
        self.tree.setSelectionMode(QTreeWidget.NoSelection)
        self.tree.setFocusPolicy(Qt.NoFocus)
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(14)
        self.tree.setTextElideMode(Qt.ElideRight)
        self.tree.header().setSectionResizeMode(QHeaderView.Interactive)
        self.tree.setColumnWidth(0, 230)
        self.tree.setColumnWidth(1, 290)
        self.tree.itemChanged.connect(lambda *_: self._count())
        self.tree.itemClicked.connect(self._on_click)
        box = QDialogButtonBox()
        self.ok = box.addButton("Angehakte übernehmen", QDialogButtonBox.AcceptRole)
        box.addButton("Schließen", QDialogButtonBox.RejectRole).setAutoDefault(False)
        self.ok.setDefault(True)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.status)
        lay.addWidget(self.choice)
        lay.addWidget(self.tree, 1)
        lay.addWidget(box)
        self.resize(900, 620)
        for w in (self.choice, self.tree):
            w.setEnabled(False)
        self.ok.setEnabled(False)
        self._back.connect(self._show)
        self._asking.connect(lambda who: self.status.setText(ASKING.format(who)))
        self.finished.connect(self._stop)

        def sleep(seconds):
            end = time.monotonic() + seconds
            while time.monotonic() < end and not self._stopped:
                time.sleep(0.05)

        self._asked_discogs = bool(token)

        def work():
            files, found, problem = [], [], ""
            try:
                for path in paths:
                    if self._stopped:
                        return
                    files.append(taglib.read_metadata(path))
                more = online.Discogs(token, lambda: self._stopped, sleep) if token else None
                found, problem = online.look_up(files, name, online.MusicBrainz(lambda: self._stopped, sleep), more, self._tell)
            except Exception as exc:  # unerwartete Antwort
                problem = f"Unerwartete Antwort ({type(exc).__name__}: {exc})."
            if not self._stopped:
                try:
                    self._back.emit(files, found, problem)
                except RuntimeError:
                    pass  # Fenster inzwischen zu
        threading.Thread(target=work, name="online", daemon=True).start()

    def _tell(self, who):
        try:
            self._asking.emit(who)
        except RuntimeError:
            pass

    def _stop(self):
        self._stopped = True

    @property
    def match(self):
        return self.found[self.pick.currentIndex()]

    def _show(self, files, found, problem):
        self.files, self.found, self.answered = files, found, bool(found or not problem)
        if not found:
            self.status.setText(f"{problem} Versuch es später noch einmal.".strip() if problem else
                                "Dieses Album ist online nicht zu finden, oder es passt keine Ausgabe sicher zu deinen Dateien."
                                + ("" if self._asked_discogs else " Discogs wurde nicht gefragt, dafür fehlt der Schlüssel in den "
                                   "Einstellungen."))
            return
        for w in (self.choice, self.tree):
            w.setEnabled(True)
        self.pick.addItems([m.edition.describe() for m in found])
        self._fill()

    def _on_click(self, item, column):
        """Auch ein Klick auf den Text rechts setzt das Häkchen."""
        if column and item.data(0, CHANGE):
            item.setCheckState(0, Qt.Unchecked if item.checkState(0) == Qt.Checked else Qt.Checked)

    def _on_pick(self, _index):
        self._picked = True  # der Nutzer weiß, welche Ausgabe er hat
        self._fill()

    def _fill(self):
        match, tree = self.match, self.tree
        sure = self._picked or online.is_sure(self.found, match)
        changes, notes = online.changes(self.files, match, sure), online.notes(self.files, match, self.found)
        tree.blockSignals(True)
        tree.clear()

        def head(text):
            item = QTreeWidgetItem([text])
            item.setFlags(Qt.ItemIsEnabled)
            font = item.font(0)
            font.setBold(True)
            item.setFont(0, font)
            tree.addTopLevelItem(item)
            item.setFirstColumnSpanned(True)
            item.setExpanded(True)
            return item
        for title, rows in (("Fehlt bei dir – nur anhaken, was auch für deine Fassung gilt" if match.other else "Fehlt bei dir", [c for c in changes if c.missing]),
                            ("Steht bei dir anders – nur anhaken, was wirklich falsch ist", [c for c in changes if not c.missing])):
            if rows:
                top = head(title)
                for c in rows:
                    item = QTreeWidgetItem(top, [c.name, c.mine, c.there])
                    item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                    item.setCheckState(0, Qt.Checked if c.missing and not match.other else Qt.Unchecked)
                    item.setData(0, CHANGE, c)
                    for n, text in enumerate((c.name, c.mine, c.there)):
                        item.setToolTip(n, text)
        if notes:
            top = head("Zum Nachsehen")
            for text in notes:
                item = QTreeWidgetItem(top, [text])
                item.setFlags(Qt.ItemIsEnabled)
                item.setToolTip(0, text)
                item.setFirstColumnSpanned(True)
        tree.expandAll()
        tree.blockSignals(False)
        text = f"Gefunden bei {match.edition.source}."
        if match.other:
            text = (f"Bei {match.edition.source} gibt es nur eine andere Fassung dieses Albums, die Titel sind dort anders lang. "
                    "Deshalb ist nichts angehakt.")
        elif not sure:
            text += (" Mehrere Ausgaben passen gleich gut. Wähle deine Ausgabe, dann kommt auch die "
                     "Katalognummer dazu.")
        if not changes and not notes:
            text += " Alles vollständig, es gibt nichts zu ergänzen."
        self.status.setText(text)
        self._count()

    def chosen(self):
        """{Datei: {Feld: Wert}} aus den angehakten Zeilen."""
        out = {}
        for n in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(n)
            for item in (top.child(i) for i in range(top.childCount())):
                change = item.data(0, CHANGE)
                if change and item.checkState(0) == Qt.Checked:
                    for path, fields in change.writes.items():
                        out.setdefault(path, {}).update(fields)
        return out

    def _count(self):
        files = len(self.chosen())
        self.ok.setText(f"Angehakte in {files} Dateien schreiben" if files != 1 else "Angehakte in 1 Datei schreiben")
        self.ok.setEnabled(files > 0)
