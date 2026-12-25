"""Verzeichnis der DJ-Tags aller Dateien. Die Wahrheit steht in den Dateien; hier liegt eine Kopie in einer
kleinen Datenbank neben den Einstellungen, damit nach dem ersten Mal nur geänderte Dateien gelesen werden."""
import os
import re
import sqlite3
import time
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from seplayer import djtags, errorlog
from seplayer import state as statelib
from seplayer import tags as taglib

from .jobs import send

DB_FILE = "dj_index.sqlite"
STALE_AFTER = 600
CHUNK, THREADS = 400, 4


def _connect():
    db = sqlite3.connect(os.path.join(statelib.config_dir(), DB_FILE), timeout=0.3)
    db.execute("CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, mtime INTEGER, size INTEGER, "
               "dj TEXT, comment TEXT)")
    return db


def _walk(root, cancelled):
    todo = [root]
    while todo and not cancelled():
        try:
            with os.scandir(todo.pop()) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if not e.name.startswith((".", "$")):
                                todo.append(e.path)
                        elif taglib.is_audio_file(e.name):
                            st = e.stat()
                            yield e.path, st.st_mtime_ns, st.st_size
                    except OSError:
                        continue
        except OSError:
            continue


class _Signals(QObject):
    progress = Signal(int, int)
    done = Signal(object)


class _Scan(QRunnable):
    def __init__(self, root):
        super().__init__()
        self.setAutoDelete(False)
        self.root, self.cancelled = os.path.normpath(root), False
        self.signals = _Signals()

    def run(self):
        try:
            entries = self._read()
        except Exception:  # sonst wartete die DJ-Seite für immer
            errorlog.write(traceback.format_exc())
            entries = {}
        if not self.cancelled:
            send(self.signals, "done", entries)

    def _read(self):
        try:
            db = _connect()
        except sqlite3.Error:
            db = None
        try:
            known = {}
            if db:
                try:
                    known = {p: (m, s, d, c) for p, m, s, d, c in db.execute("SELECT * FROM files")}
                except sqlite3.Error:
                    pass
            found = {p: (m, s) for p, m, s in _walk(self.root, lambda: self.cancelled)}
            if self.cancelled:
                return None
            if not found:  # Laufwerk gerade nicht da: den letzten Stand behalten
                return known
            inside = self.root.rstrip("\\/") + os.sep
            gone = [p for p in known if p.startswith(inside) and p not in found]
            for p in gone:
                del known[p]
            todo = [p for p, stat in found.items() if known.get(p, (None, None))[:2] != stat]
            if db and gone:
                self._store(db, "DELETE FROM files WHERE path=?", [(p,) for p in gone])
            with ThreadPoolExecutor(THREADS) as pool:
                for at in range(0, len(todo), CHUNK):
                    if self.cancelled:
                        return None  # das bisher Gelesene steht schon in der Datenbank
                    part = todo[at:at + CHUNK]
                    rows = [(p, *found[p], *tags) for p, tags in zip(part, pool.map(taglib.read_dj, part))]
                    known.update((r[0], r[1:]) for r in rows)
                    if db:
                        self._store(db, "INSERT OR REPLACE INTO files VALUES (?,?,?,?,?)", rows)
                    send(self.signals, "progress", min(at + CHUNK, len(todo)), len(todo))
            return known
        finally:
            if db:
                db.close()

    @staticmethod
    def _store(db, sql, rows):
        try:
            with db:
                db.executemany(sql, rows)
        except sqlite3.Error:
            pass  # nur eine Kopie: fehlt etwas, wird die Datei nächstes Mal neu gelesen


class DjIndex(QObject):
    changed = Signal(bool)       # True: nach dem Einlesen, False: gerade ein Tag geändert
    progress = Signal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entries, self.ready, self.state = {}, False, (0, 0)
        self._root, self._read_at, self._job, self._written = None, 0.0, None, {}

    @property
    def scanning(self):
        return self._job is not None

    def refresh(self, root, force=False):
        if not root or not os.path.isdir(root):
            return
        if self._job and self._root == root:
            return
        if self._root == root and self.ready and not force and time.monotonic() - self._read_at < STALE_AFTER:
            return
        self.stop()
        self._root, self.state, self._written = root, (0, 0), {}
        self._job = _Scan(root)
        self._job.signals.progress.connect(self._on_progress)
        self._job.signals.done.connect(self._on_done)
        QThreadPool.globalInstance().start(self._job)

    def _on_progress(self, done, total):
        self.state = (done, total)
        self.progress.emit(done, total)

    def _on_done(self, entries):
        self._job, self._read_at, self.ready = None, time.monotonic(), True
        self.entries = {**(entries or {}), **self._written}  # inzwischen Geändertes ist neuer
        self.changed.emit(True)

    def set(self, path, text, comment):
        """Nach dem Schreiben einer Datei."""
        path = os.path.normpath(path)
        try:
            st = os.stat(path)
        except OSError:
            return
        entry = (st.st_mtime_ns, st.st_size, text, comment)
        self.entries[path] = self._written[path] = entry
        if self.ready:  # sonst schreibt gerade das Einlesen in die Datenbank
            try:
                db = _connect()
                try:
                    with db:
                        db.execute("INSERT OR REPLACE INTO files VALUES (?,?,?,?,?)", (path, *entry))
                finally:
                    db.close()
            except sqlite3.Error:
                pass
        self.changed.emit(False)

    def _texts(self):
        return {djtags.effective(e[2], e[3]) for e in self.entries.values()}

    def paths(self, want):
        fits = {text for text in self._texts() if djtags.chosen(djtags.split(text), want)}
        return sorted((p for p, e in self.entries.items() if djtags.effective(e[2], e[3]) in fits),
                      key=str.casefold)

    def known(self):
        """Alle vergebenen Tags ohne die einzelnen Mixe."""
        out = {}
        for text in self._texts():
            for tag in djtags.split(text):
                if tag.count("/") < 2:
                    out.setdefault(tag.casefold(), tag)
        return sorted(out.values(), key=str.casefold)

    def mixes(self, group):
        """Namen der Mixe einer Gruppe, „Rundown 2“ vor „Rundown 10“."""
        start = group + "/Mixed/"
        names = {tag[len(start):] for text in self._texts()
                 for tag in djtags.split(text) if tag.startswith(start)}
        return sorted(names, key=lambda n: [(0, int(x), "") if x.isdigit() else (1, 0, x.casefold())
                                            for x in re.split(r"(\d+)", n) if x])

    def comments(self):
        """Alte Kommentare mit Anzahl der Dateien."""
        return Counter(" ".join(e[3].split()) for e in self.entries.values() if e[3].strip())

    def stop(self):
        if self._job:
            self._job.cancelled = True
            self._job = None
