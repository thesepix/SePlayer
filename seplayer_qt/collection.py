"""Verzeichnis der Sammlung im Speicher: Künstler, Alben und Dateien nach Ordnern. Grundlage der Suche, der
Künstlerseite und von „Wiederentdecken“. Liest nur Namen, keine Tags; ein Durchlauf im Hintergrund.

Künstler = Ordner direkt unter dem Musikordner (ohne „#…“), Album = Ordner mit Titeln. CD1/CD2 zählen
zusammen als ein Album, nämlich der Ordner darüber (Nutzerwunsch)."""
import os
import re
import time
import traceback
import unicodedata
from dataclasses import dataclass

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from seplayer import errorlog
from seplayer import tags as taglib
from seplayer.gonic import Album

FIND_MAX = 30000        # höchstens so viele Ordner sammeln
DEPTH = 5               # … und so tief unter dem Musikordner
STALE_AFTER = 600       # Sekunden, danach wird beim nächsten Anlass neu gelesen
MAX_ARTISTS, MAX_ALBUMS, MAX_TITLES = 12, 30, 60
_CD = re.compile(r"^(cd|disc|disk)[\s._-]*\d+\b", re.I)


@dataclass
class ArtistTile(Album):
    """Künstler als Kachel; `path` ist sein Ordner."""


@dataclass
class LostTile(Album):
    """Platte, die hier fehlt; `id` ist ihre Kennung in der Musikdatenbank."""
    release: object = None


def is_cd(path):
    return bool(_CD.match(os.path.basename(path)))


def album_folder(path):
    """Der Ordner, der als Album gilt: bei CD1/CD2 der darüber."""
    return os.path.dirname(path) if is_cd(path) else path


def _entries(path):
    """(Unterordner, Titel als (Name, Änderungszeit)); leer, wenn nicht lesbar."""
    dirs, files = [], []
    try:
        with os.scandir(path) as it:
            for e in it:
                try:
                    if e.is_dir(follow_symlinks=False):
                        if not e.name.startswith((".", "$")):
                            dirs.append(e.path)
                    elif taglib.is_audio_file(e.name):
                        files.append((e.name, e.stat().st_mtime))
                except OSError:
                    continue
    except OSError:
        pass
    return sorted(dirs, key=str.casefold), files


def cd_folders(path):
    """Die CD-Ordner eines Albums; leer, wenn es selbst Titel enthält oder keine hat."""
    dirs, files = _entries(path)
    return [] if files else [d for d in dirs if is_cd(d) and _entries(d)[1]]


def scan(roots, cancelled=lambda: False, limit=FIND_MAX, depth=DEPTH):
    """Ordner, die selbst Titel enthalten: [(Pfad, Zeit, [Dateinamen], angelegt)]. „Zeit“ ändert sich auch, wenn
    ein Titel bewertet wird; „angelegt“ sagt, seit wann der Ordner hier liegt."""
    found, seen = [], set()
    todo = [(os.path.normpath(r), 0) for r in roots if r and os.path.isdir(r)]
    while todo and len(found) < limit:
        if cancelled():
            return []
        path, level = todo.pop()
        if os.path.normcase(path) in seen:  # ein Musikordner liegt im anderen
            continue
        seen.add(os.path.normcase(path))
        dirs, files = _entries(path)
        if files:
            newest, born = max(t for _n, t in files), 0.0
            try:
                stat = os.stat(path)
                newest = max(newest, stat.st_ctime)
                born = getattr(stat, "st_birthtime", stat.st_mtime)
            except OSError:
                pass
            found.append((path, newest, sorted((n for n, _t in files), key=str.casefold), born))
        if level < depth:
            todo.extend((d, level + 1) for d in reversed(dirs))
    return found


def fold(text):
    """Zum Vergleichen: ohne Akzente, Groß/Klein und Satzzeichen; „µ-Ziq“ findet man auch mit „u-ziq“."""
    text = unicodedata.normalize("NFKD", text.replace("µ", "u").replace("μ", "u").replace("ß", "ss"))
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    return " ".join(re.sub(r"[\W_]+", " ", text).split())


def _rank(words, name):
    """0 = Name beginnt so, 1 = ein Wort beginnt so, 2 = kommt irgendwo vor, None = nicht im Namen."""
    if not all(w in name for w in words):
        return None
    query = " ".join(words)
    return 0 if name.startswith(query) else 1 if f" {query}" in f" {name}" else 2


class Index:
    def __init__(self, folders=(), roots=()):
        self.roots = [os.path.normpath(r) for r in roots]
        self.albums, self.artists, self._files = [], [], []
        artists, albums, born = {}, {}, {}
        for path, _time, names, when in folders:
            root = next((r for r in self.roots if os.path.normcase(path).startswith(
                os.path.normcase(r).rstrip("\\/") + os.sep)), None)
            parts = os.path.relpath(path, root).split(os.sep) if root else []
            if parts and not parts[0].startswith("#"):
                top = os.path.join(root, parts[0])
                artists.setdefault(os.path.normcase(top), [top, 0])[1] += len(parts) > 1
            album = album_folder(path)
            if os.path.normcase(album) not in albums:
                albums[os.path.normcase(album)] = album
            born[album] = max(born.get(album, 0.0), when)
            place = fold(" ".join(parts) or os.path.basename(path))
            self._files += [(fold(os.path.splitext(n)[0]), place, os.path.join(path, n)) for n in names]
        for path in albums.values():
            name, parent = os.path.basename(path), os.path.basename(os.path.dirname(path))
            self.albums.append((fold(name), fold(parent), Album(path, name, parent, 0, path)))
        for path, below in artists.values():
            if below:  # nur Titel und keine Alben darunter: das ist ein Album, kein Künstler
                name = os.path.basename(path)
                self.artists.append((fold(name), ArtistTile(path, name, "Künstler", 0, path)))
        self.artists.sort(key=lambda a: a[0])
        self.newest = sorted(albums.values(), key=lambda p: -born.get(p, 0.0))

    def albums_of(self, artist_path):
        """Alben eines Künstlers nach Ordnername (also nach [Jahr]); lose Titel zuletzt."""
        inside = os.path.normcase(artist_path).rstrip("\\/") + os.sep
        out = [a for _n, _p, a in self.albums if os.path.normcase(a.path).startswith(inside)]
        out.sort(key=lambda a: a.path[len(inside):].casefold())
        own = next((a for _n, _p, a in self.albums if os.path.normcase(a.path) + os.sep == inside), None)
        return out + ([Album(own.id, "Einzelne Titel", own.name, 0, own.path)] if own else [])

    def search(self, text):
        """(Künstler, Alben, Dateien). Alle Wörter müssen vorkommen; Treffer im Namen zuerst."""
        words = fold(text).split()
        if not words:
            return [], [], []
        artists = [(r, n, a) for n, a in self.artists for r in [_rank(words, n)] if r is not None]
        albums = []
        for name, parent, album in self.albums:
            rank = _rank(words, name)
            if rank is None and all(w in f"{parent} {name}" for w in words):
                rank = 3
            if rank is not None:
                albums.append((rank, parent, name, album))
        files = []
        for name, place, path in self._files:
            if all(w in name for w in words):
                files.append((0, name, path))
            elif all(w in name or w in place for w in words):
                files.append((1, name, path))
        return ([a for *_k, a in sorted(artists, key=lambda x: x[:2])[:MAX_ARTISTS]],
                [a for *_k, a in sorted(albums, key=lambda x: x[:3])[:MAX_ALBUMS]],
                [p for *_k, p in sorted(files)[:MAX_TITLES]])


class _Signals(QObject):
    done = Signal(object)
    failed = Signal()


class Job(QRunnable):
    """Führt `work(cancelled)` im Hintergrund aus und meldet das Ergebnis über `signals.done`, einen Fehler über `failed`."""

    def __init__(self, work):
        super().__init__()
        self.setAutoDelete(False)
        self.work, self.cancelled = work, False
        self.signals = _Signals()

    def run(self):
        try:
            answer, result = self.signals.done, (self.work(lambda: self.cancelled),)
        except Exception:
            errorlog.write(traceback.format_exc())
            answer, result = self.signals.failed, ()
        if not self.cancelled:
            try:
                answer.emit(*result)
            except RuntimeError:
                pass  # Programm inzwischen beendet


class Collection(QObject):
    """Hält den Index aktuell; `changed`, sobald ein neuer da ist."""
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.index, self.ready = Index(), False
        self._roots, self._read_at, self._job = None, float("-inf"), None

    def refresh(self, roots, force=False):
        """Neu lesen, wenn sich die Ordner geändert haben, der Stand alt ist oder `force`."""
        roots = tuple(r for r in roots if isinstance(r, str) and r)
        same = roots == self._roots
        if same and not force and (self._job or time.monotonic() - self._read_at < STALE_AFTER):
            return
        if not same:
            self.index, self.ready = Index(), False
        self.stop()
        self._roots = roots

        def work(cancelled):
            folders = scan(roots, cancelled)
            return Index(folders, roots)
        self._job = Job(work)
        self._job.signals.done.connect(self._on_done)
        self._job.signals.failed.connect(self.stop)  # beim nächsten Mal wieder versuchen
        QThreadPool.globalInstance().start(self._job)

    def _on_done(self, index):
        self._job, self._read_at = None, time.monotonic()
        self.index, self.ready = index, True
        self.changed.emit()

    def stop(self):
        if self._job:
            self._job.cancelled = True
            self._job = None
