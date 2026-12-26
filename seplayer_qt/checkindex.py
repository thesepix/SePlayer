"""Prüft Albumordner im Hintergrund: den offenen sofort, die ganze Sammlung für die Seite „Prüfen“. Gelesene Dateien
stehen in einer kleinen Datenbank neben den Einstellungen, beim nächsten Mal werden nur geänderte neu gelesen."""
import json
import os
import sqlite3
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import cached_property

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from seplayer import check, errorlog
from seplayer import state as statelib

from .collection import album_folder, is_cd
from .jobs import send
from .library import subfolders

DB_FILE = "check_index.sqlite"
VERSION = 2            # erhöhen, wenn `check.read` anderes liefert
STALE_AFTER = 900
CHUNK, THREADS = 200, 4


@dataclass
class Result:
    path: str
    findings: list
    sign: str
    count: int             # Titel im Album
    files: dict            # {Pfad: Angaben}
    fine: list = field(default_factory=list)  # Fehler, zu denen der Nutzer „Passt so“ gesagt hat
    loose: bool = False    # Einzeltitel, kein Album
    default: bool = False  # hier liegt das Standardbild des Nutzers statt eines Covers
    single: bool = False   # das sieht man nur am Inhalt: Der Ordner bekommt trotzdem seinen Kopf mit Bild und Knöpfen

    @cached_property
    def score(self):
        return check.score(self.findings, self.count, self.loose)

    def errors(self):
        return [f for f in self.findings if f.kind not in check.HINTS | check.STEPS]

    def todo(self):
        """Fehler und was sonst noch zu einem fertigen Album gehört."""
        return [f for f in self.findings if f.kind not in check.HINTS]


def _is_old(facts):
    """Von einer früheren Version gelesen, die noch nicht nach dem Online-Vergleich sah."""
    return "mb_group" not in facts


def _result(folder, files, others, verdict=("", ()), loose=lambda above: above, above=False, seen=lambda folder, tracks: True):
    single = not loose(above) and loose(above or check.looks_loose(folder, files))
    loose = bool(files) and (single or loose(above))
    covers = {d: check.read_cover_file(d) for d in {folder, *(os.path.dirname(p) for p in files)}}
    found = check.findings(folder, files, others, covers, verdict[0], loose, single,
                           loose or bool(seen(folder, list(files.values()))))
    default = not any(covers.values()) and not any(f["cover"] for f in files.values()) and any(map(check.default_cover, others.values()))
    return Result(folder, [f for f in found if f.kind not in verdict[1]], check.sign(files), len(files), files,
                  [f for f in found if f.kind in verdict[1]], loose, default, single)


def _albums_below(folder):
    """Liegt irgendwo darunter noch Musik, CD1/CD2 nicht mitgezählt?"""
    todo = [s for s in subfolders(folder) if not is_cd(s)]
    while todo:
        path = todo.pop()
        try:
            if check.list_folder(path)[0]:
                return True
        except OSError:
            continue
        todo.extend(subfolders(path))
    return False


def check_album(folder, known, verdict=("", ()), loose=lambda _folder, above: above, seen=lambda folder, tracks: True):
    """Ein Album frisch von der Platte; `known`: {Pfad: ((Zeit, Größe), Angaben)} spart das Lesen."""
    files, others = {}, {}
    for d in [folder, *(s for s in subfolders(folder) if is_cd(s))]:
        try:
            audio, others[d] = check.list_folder(d)
        except OSError:
            continue
        for path in sorted(audio, key=str.casefold):
            old = known.get(path)
            if not old or old[0] != audio[path] or _is_old(old[1]):
                old = known[path] = (audio[path], check.read(path))
            files[path] = old[1]
    return _result(folder, files, others, verdict, lambda above: loose(folder, above), _albums_below(folder), seen)


def _connect():
    db = sqlite3.connect(os.path.join(statelib.config_dir(), DB_FILE), timeout=0.3)
    if db.execute("PRAGMA user_version").fetchone()[0] != VERSION:
        with db:
            db.execute("DROP TABLE IF EXISTS files")
            db.execute(f"PRAGMA user_version={VERSION}")
    db.execute("CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, mtime INTEGER, size INTEGER, facts TEXT)")
    return db


class _Signals(QObject):
    progress = Signal(int, int)
    early = Signal(object)     # Ergebnisse, während ältere Angaben noch ergänzt werden
    done = Signal(object)


class _Album(QRunnable):
    def __init__(self, folder, known, verdict, loose, seen):
        super().__init__()
        self.setAutoDelete(False)
        self.folder, self.known, self.signals = folder, known, _Signals()
        self.verdict, self.loose, self.seen = verdict, loose, seen

    def run(self):
        try:
            result = check_album(self.folder, self.known, self.verdict, self.loose, self.seen)
        except Exception:  # sonst wartete die Prüfung für immer auf dieses Album
            errorlog.write(traceback.format_exc())
            result = Result(self.folder, [], "", 0, {})
        send(self.signals, "done", result)


class _Scan(QRunnable):
    def __init__(self, root, known, saved, stored, verdict, loose, seen):
        super().__init__()
        self.setAutoDelete(False)
        self.root, self.known, self.cancelled = os.path.normpath(root), known, False
        self.verdict, self.loose, self.seen = verdict, loose, seen
        self.saved = saved     # {Pfad: (Zeit, Größe)}, wie es in der Datenbank steht
        self.stored = stored   # Datenbank noch laden?
        self.signals = _Signals()

    def run(self):
        try:
            results = self._work()
        except Exception:
            errorlog.write(traceback.format_exc())
            results = {}
        if results is not None and not self.cancelled:
            send(self.signals, "done", results)

    def _folders(self):
        todo, out = [self.root], {}
        while todo and not self.cancelled:
            path = todo.pop()
            try:
                audio, others = check.list_folder(path)
            except OSError:
                continue
            out[path] = (audio, others)
            todo.extend(subfolders(path))
        return out

    def _work(self):
        try:
            db = _connect()
        except sqlite3.Error:
            db = None
        try:
            if db and self.stored:
                try:
                    for p, m, s, f in db.execute("SELECT * FROM files"):
                        self.saved[p] = (m, s)
                        self.known.setdefault(p, ((m, s), json.loads(f)))  # gerade Gelesenes ist neuer
                except (sqlite3.Error, ValueError):
                    pass
            folders = self._folders()
            if self.cancelled:
                return None
            stats = {p: st for audio, _o in folders.values() for p, st in audio.items()}
            if not stats:  # Laufwerk nicht da
                return {}
            inside = self.root.rstrip("\\/") + os.sep
            gone = [p for p in list(self.known) if p.startswith(inside) and p not in stats]
            for p in gone:
                self.known.pop(p, None)
                self.saved.pop(p, None)
            self._store(db, "DELETE FROM files WHERE path=?", [(p,) for p in gone])
            self._save(db, [p for p, st in stats.items() if self.known.get(p, (None,))[0] == st != self.saved.get(p)])
            todo = [p for p, st in stats.items() if p not in self.known or self.known[p][0] != st]
            if not self._read(db, todo, stats):
                return None
            old = [p for p in stats if _is_old(self.known[p][1])]
            if old:     # nach einer neuen Version: erst alles zeigen, dann in Ruhe ergänzen
                out = self._judge(folders)
                if out is None:
                    return None
                send(self.signals, "early", out)
                if not self._read(db, old, stats):
                    return None
            return self._judge(folders)
        finally:
            if db:
                db.close()

    def _read(self, db, todo, stats):
        """False: abgebrochen; das bisher Gelesene steht schon in der Datenbank."""
        with ThreadPoolExecutor(THREADS) as pool:
            for at in range(0, len(todo), CHUNK):
                if self.cancelled:
                    return False
                part = todo[at:at + CHUNK]
                read = list(zip(part, pool.map(check.read, part)))
                self.known.update((p, (stats[p], facts)) for p, facts in read)
                self._save(db, part)
                send(self.signals, "progress", min(at + CHUNK, len(todo)), len(todo))
        return True

    def _judge(self, folders):
        """{Album: Result}; None: abgebrochen."""
        albums = {}
        for d, (audio, _others) in folders.items():
            if audio:
                albums.setdefault(album_folder(d), []).append(d)
        above = set()  # Ordner, unter denen Alben liegen
        for folder in albums:
            at = os.path.dirname(folder)
            while at not in above and at != os.path.dirname(at):
                above.add(at)
                at = os.path.dirname(at)
        out = {}
        for folder, parts in albums.items():
            if self.cancelled:
                return None
            files = {p: self.known[p][1] for d in sorted(parts, key=str.casefold)
                     for p in sorted(folders[d][0], key=str.casefold)}
            out[folder] = _result(folder, files, {d: folders[d][1] for d in {folder, *parts} if d in folders}, self.verdict(folder),
                                  lambda above, folder=folder: self.loose(folder, above), folder in above, self.seen)
        return out

    def _save(self, db, paths):
        rows = [(p, self.known[p]) for p in paths]
        self._store(db, "INSERT OR REPLACE INTO files VALUES (?,?,?,?)",
                    [(p, *st, json.dumps(facts, ensure_ascii=False)) for p, (st, facts) in rows])
        self.saved.update((p, st) for p, (st, _facts) in rows)

    @staticmethod
    def _store(db, sql, rows):
        if not db or not rows:
            return
        try:
            with db:
                db.executemany(sql, rows)
        except sqlite3.Error:
            pass  # nur eine Kopie


class CheckIndex(QObject):
    changed = Signal()              # Ergebnis der ganzen Sammlung ist da
    progress = Signal(int, int)
    album = Signal(object)          # Result des angefragten Albums

    def __init__(self, parent=None):
        super().__init__(parent)
        self.results, self.ready, self.state = {}, False, (0, 0)
        self.verdict = lambda folder: ("", ())  # Marks.verdict; setzt das Fenster
        self.loose = lambda folder, above: above   # Marks.is_loose
        self.seen = lambda folder, tracks: True    # Compared.get
        self._known, self._saved, self._root, self._read_at = {}, {}, None, 0.0
        self._scan, self._job, self._next = None, None, None

    @property
    def scanning(self):
        return self._scan is not None

    def look(self, folder):
        """Ein Album prüfen; kommt währenddessen eine neue Anfrage, zählt nur die letzte."""
        if self._job:
            self._next = folder
            return
        self._job = _Album(folder, self._known, self.verdict(folder), self.loose, self.seen)
        self._job.signals.done.connect(self._on_album)
        QThreadPool.globalInstance().start(self._job)

    def _on_album(self, result):
        self._job = None
        if self.ready:
            if result.count:
                self.results[result.path] = result
            else:
                self.results.pop(result.path, None)
        self.album.emit(result)
        if self._next:
            folder, self._next = self._next, None
            self.look(folder)

    def padded(self, path):
        """Nummer wurde gerade zweistellig geschrieben: Angaben anpassen, statt die Datei neu zu lesen (auch im Hintergrund)."""
        known = self._known.get(path)
        if known:
            try:
                st = os.stat(path)
            except OSError:
                return
            facts = {**known[1], "track": check.taglib.tidy_track(str(known[1]["track"]))}
            self._known[path] = ((st.st_mtime_ns, st.st_size), facts)

    def refresh(self, root, force=False):
        if not root or not os.path.isdir(root) or (self._scan and self._root == root):
            return
        if self._root == root and self.ready and not force and time.monotonic() - self._read_at < STALE_AFTER:
            return
        self.stop()
        self._root, self.state = root, (0, 0)
        self._scan = _Scan(root, self._known, self._saved, not self.ready, self.verdict, self.loose, self.seen)
        self._scan.signals.early.connect(self._on_early)
        self._scan.signals.progress.connect(self._on_progress)
        self._scan.signals.done.connect(self._on_done)
        QThreadPool.globalInstance().start(self._scan)

    def _on_progress(self, done, total):
        self.state = (done, total)
        self.progress.emit(done, total)

    def _on_early(self, results):
        self.ready, self.results = True, results
        self.changed.emit()

    def _on_done(self, results):
        self._scan, self._read_at, self.ready, self.results = None, time.monotonic(), True, results
        self.changed.emit()

    def stop(self):
        if self._scan:
            self._scan.cancelled = True
            self._scan = None
        self._next = None
