"""Kontrollliste „Überflüssige Einträge“: sucht, zeigt alles zum An- und Abhaken und räumt erst auf Klick auf."""
import os
import time
from collections import defaultdict

from PySide6.QtCore import Qt, QThreadPool, Signal
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout)

from seplayer import tidy

from .collection import Job

PATHS = Qt.UserRole
NAMES = {"album artist": "album artist", "album_artist": "album_artist", "ensemble": "ensemble", "albumartist": "albumartist doppelt"}


def number(n):
    return f"{n:,}".replace(",", ".")


def files(n):
    return "1 Datei" if n == 1 else f"{number(n)} Dateien"


def music_files(root, stop):
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))  # .stversions und Ähnliches
        for name in sorted(names):
            if stop():
                return
            if name.lower().endswith((".flac", ".mp3")):
                yield os.path.join(folder, name)


class TidyDialog(QDialog):
    _step = Signal(int, int)

    def __init__(self, parent, root, playing=lambda: None):
        super().__init__(parent)
        self.root, self.playing, self._job, self._what, self._stop, self._told = root, playing, None, "", False, 0.0
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle("Überflüssige Einträge")
        self.resize(900, 620)
        about = QLabel("Hier stehen Einträge, die in deinen Dateien doppelt oder veraltet sind. Nimm das Häkchen weg, wo alles bleiben "
                       "soll. Kommentare, Sterne und der heutige Traktor-Eintrag mit Cue-Punkten werden nie geändert.")
        about.setWordWrap(True)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Album", "Das bleibt", "Das geht weg", "Dateien"])
        self.tree.setUniformRowHeights(True)
        hh = self.tree.header()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        for col, width in ((1, 200), (2, 240), (3, 80)):
            self.tree.setColumnWidth(col, width)
        self.tree.itemChanged.connect(self._count)
        self.back = QPushButton("Letztes Aufräumen zurückholen …")
        self.back.clicked.connect(self._restore)
        self.go = QPushButton("Angehakte aufräumen …")
        self.go.clicked.connect(self._clean)
        self.end = QPushButton("Schließen")
        self.end.clicked.connect(self.reject)
        for b in (self.back, self.go, self.end):
            b.setAutoDefault(False)
        row = QHBoxLayout()
        row.addWidget(self.back)
        row.addStretch(1)
        row.addWidget(self.go)
        row.addWidget(self.end)
        lay = QVBoxLayout(self)
        lay.addWidget(about)
        lay.addWidget(self.status)
        lay.addWidget(self.tree, 1)
        lay.addLayout(row)
        self._step.connect(self._on_step)
        self._look()

    # ---------- Hintergrund ----------
    def _start(self, what, work, done):
        self._what, self._stop = what, False
        self._job = Job(work)
        self._job.signals.done.connect(done)
        self._job.signals.failed.connect(self._on_failed)
        self._buttons()
        QThreadPool.globalInstance().start(self._job)

    def _tell(self, n, total):
        if time.monotonic() - self._told > 0.2:
            self._told = time.monotonic()
            self._step.emit(n, total)

    def _on_step(self, n, total):
        if self._job:
            self.status.setText(f"{self._what}: {files(n)}" + (f" von {number(total)}" if total else "") + " …")

    def _on_failed(self):
        self._job = None
        self.status.setText("Das ging nicht. Bitte noch einmal öffnen und versuchen.")
        self._buttons()

    def _buttons(self):
        busy = self._job is not None
        self.go.setEnabled(not busy and bool(self._checked()))
        self.back.setVisible(not busy and bool(tidy.last_run()))
        self.tree.setEnabled(not busy)
        self.end.setText("Anhalten" if busy and self._what != "Suche" else "Schließen")

    # ---------- Suchen ----------
    def _look(self):
        self.tree.clear()

        def work(cancelled):
            found = []
            for n, path in enumerate(music_files(self.root, lambda: self._stop or cancelled())):
                hit = tidy.look(path)
                if hit:
                    found.append(hit)
                self._tell(n + 1, 0)
            return found
        self.status.setText("Suche …")
        self._start("Suche", work, self._show)

    def _show(self, found):
        self._job = None
        groups = defaultdict(lambda: defaultdict(list))
        for f in found:
            groups[f.kind][os.path.dirname(f.path), f.keeps, f.gone].append(f.path)
        self.tree.blockSignals(True)
        self.tree.clear()
        for kind, title in tidy.KINDS.items():
            if not groups[kind]:
                continue
            top = QTreeWidgetItem(self.tree, [title, "", "", number(sum(map(len, groups[kind].values())))])
            top.setFlags(top.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsAutoTristate)
            for (folder, keeps, gone), paths in sorted(groups[kind].items(), key=lambda x: x[0][0].casefold()):
                item = QTreeWidgetItem(top, [os.path.relpath(folder, self.root), keeps, ", ".join(NAMES.get(g, g) for g in gone), str(len(paths))])
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(0, Qt.Checked)
                item.setData(0, PATHS, paths)
                item.setToolTip(0, "\n".join(os.path.basename(p) for p in paths[:30]))
            top.setExpanded(True)
        self.tree.blockSignals(False)
        self._count()

    def _checked(self):
        out = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for k in range(top.childCount()):
                if top.child(k).checkState(0) == Qt.Checked:
                    out += top.child(k).data(0, PATHS)
        return out

    def _count(self, *_):
        if self._job:
            return
        chosen = len(self._checked())
        self.status.setText(f"Angehakt: {files(chosen)}." if self.tree.topLevelItemCount() else "Nichts Überflüssiges gefunden.")
        self._buttons()

    # ---------- Schreiben ----------
    def _clean(self):
        paths = self._checked()
        if QMessageBox.question(self, "Überflüssige Einträge",
                                f"{files(len(paths))} aufräumen?\n\nBei vielen Dateien dauert das eine Weile. Du kannst inzwischen weiterhören "
                                "und jederzeit anhalten. Danach überträgt dein Abgleich die geänderten Dateien neu. Was weggeht, merkt sich "
                                "SePlayer und kann es zurückholen. Sieh trotzdem vorher nach, ob deine letzte Sicherung frisch ist.\n\n"
                                "Jetzt aufräumen?") == QMessageBox.Yes:
            run = time.strftime("%Y-%m-%d %H:%M:%S")
            self._write("Räume auf", paths, lambda p: tidy.clean(p, run), str, self._cleaned)

    def _write(self, what, items, call, path_of, done):
        def work(cancelled):
            ok, failed = 0, []
            for n, item in enumerate(items):
                if self._stop or cancelled():
                    break
                path = path_of(item)
                playing = self.playing()
                if playing and os.path.normcase(playing) == os.path.normcase(path):
                    failed.append(path)  # läuft gerade, die Datei gehört der Wiedergabe
                elif call(item):
                    ok += 1
                else:
                    failed.append(path)
                self._tell(n + 1, len(items))
            return ok, failed
        self._start(what, work, done)

    def _report(self, text, failed):
        if failed:
            QMessageBox.warning(self, "Überflüssige Einträge", f"{text}\n\nNicht geklappt, vielleicht weil die Datei gerade benutzt wird:\n"
                                + "\n".join(os.path.basename(p) for p in failed[:10])
                                + (f"\n… und {number(len(failed) - 10)} weitere" if len(failed) > 10 else ""))

    def _cleaned(self, result):
        self._job = None
        self._report(f"Aufgeräumt: {files(result[0])}.", result[1])
        self._look()

    def _restore(self):
        entries = tidy.last_run()
        if entries and QMessageBox.question(self, "Überflüssige Einträge", f"Das Aufräumen vom {entries[0]['run']} zurückholen? Es betrifft "
                                                                           f"{files(len(entries))}.") == QMessageBox.Yes:
            self._run = entries[0]["run"], len(entries)
            self._write("Hole zurück", entries, tidy.restore, lambda e: e["path"], self._restored)

    def _restored(self, result):
        self._job = None
        if result[0] == self._run[1]:
            tidy.restored(self._run[0])
        self._report(f"Zurückgeholt: {files(result[0])}.", result[1])
        self._look()

    def reject(self):
        """Auch für Esc und das X."""
        if self._job and self._what != "Suche":  # erst anhalten, der zweite Klick schließt
            self._stop = True
            return
        self.halt()
        super().reject()

    def halt(self):
        """Fenster zu oder Programmende: die laufende Datei wird noch fertig geschrieben."""
        self._stop = True
        if self._job:
            self._job.cancelled = True
            QThreadPool.globalInstance().waitForDone(10000)
            self._job = None
